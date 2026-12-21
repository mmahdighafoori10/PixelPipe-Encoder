from __future__ import annotations

import io
import shutil
import subprocess
import time
import wave
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from pixelpipe import ui
from pixelpipe.batch import RunReport, previous_output, row_numbers
from pixelpipe.dependencies import FFmpegInstallation
from pixelpipe.feedback import TUNES, render_tone
from pixelpipe.media import discover_media, probe_media
from pixelpipe.models import EncodeJob, EncodeSettings, JobStatus, VideoMetadata


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui.MainWindow, "_initial_dependency_check", lambda *_: None)
    view = ui.MainWindow()
    view.show()
    app.processEvents()
    view.heard = []
    view.revealed = []
    monkeypatch.setattr(view.feedback.board, "play", lambda key, volume: view.heard.append(key))
    monkeypatch.setattr(view, "_reveal", view.revealed.append)
    yield view
    if view._encoder_thread and view._encoder_thread.isRunning():
        view._encoder_thread.request_cancel()
        view._encoder_thread.wait(15000)
    if view._probe_thread:
        view._probe_thread.wait(15000)
    app.processEvents()
    view.close()
    view.deleteLater()
    app.processEvents()


def wait_until(predicate):
    timeout = time.monotonic() + 25
    while time.monotonic() < timeout:
        QTest.qWait(20)
        if predicate():
            return
    pytest.fail("Desktop workflow timed out")


def ready_job(view, path):
    path.write_bytes(b"A" * 1000)
    metadata = VideoMetadata(path, 3840, 2160, 5, 25, "25", "h264", "yuv420p", None, False)
    job = EncodeJob(path, metadata)
    view.jobs.append(job)
    view._append_job_row(job)
    view._on_probed(str(path), metadata)
    return job


def test_tones_are_audible_distinct_pcm_and_respect_zero_volume():
    payloads = {render_tone(name, 60) for name in TUNES}
    assert len(payloads) == len(TUNES)
    for payload in payloads:
        with wave.open(io.BytesIO(payload)) as sound:
            assert sound.getnchannels() == 1 and sound.getsampwidth() == 2
            assert 0.1 < sound.getnframes() / sound.getframerate() < 1
            assert any(sound.readframes(sound.getnframes()))
    with wave.open(io.BytesIO(render_tone("file", 0))) as sound:
        assert not any(sound.readframes(sound.getnframes()))


def test_midpoint_once_even_on_retry_and_preferences_roundtrip(window):
    f = window.feedback
    for progress in (0, 49.9, 50, 67, 1, 53, 100):
        f.progress(0, progress)
    f.progress(1, 82)
    f.checks["half"].setChecked(False)
    f.progress(2, 60)
    assert window.heard == ["half", "half"]
    f.master.setChecked(False)
    assert not window.settings_panel.app_sounds_check.isChecked()
    f.cue("batch")
    f.volume.setValue(39)
    f.motion.setCurrentIndex(f.motion.findData("off"))
    f.open_folder.setChecked(False)
    f.save(window.settings)
    restored = ui.FeedbackDialog(window, window.settings)
    assert not restored.master.isChecked() and restored.volume.value() == 39
    assert not restored.checks["half"].isChecked() and not restored.open_folder.isChecked()
    assert restored.motion.currentData() == "off" and window.hero.motion._mode == "off"
    assert window.heard == ["half", "half"]


def test_report_preserves_source_pairing_and_protects_changed_files(tmp_path):
    a, b = tmp_path / "failed.mov", tmp_path / "فیلم.mp4"
    a.write_bytes(bytes(301))
    b.write_bytes(bytes(1000))
    good = EncodeJob(b, status=JobStatus.DONE, output=tmp_path / "فیلم_compress.mp4")
    report = RunReport([EncodeJob(a, status=JobStatus.FAILED), good], EncodeSettings(classic=True))
    (tmp_path / "old_files").mkdir()
    good.archived_source = b.rename(tmp_path / "old_files" / b.name)
    good.output.write_bytes(bytes(350))
    report.finish()
    report.save(tmp_path)
    assert "-65.0%" in report.summary and "1 failed" in report.summary
    assert report.path.read_text(encoding="utf-8").strip() == report.text
    assert report.folders == [tmp_path]
    entry, = report.archives
    assert entry.source == good.archived_source and entry.safe_to_recycle()
    good.output.write_bytes(b"replaced")
    assert not entry.safe_to_recycle()
    assert entry.source.is_file()
    with pytest.raises(FileExistsError):
        report.save(tmp_path)


def test_folder_discovery_and_explicit_import(tmp_path):
    (tmp_path / "old_files").mkdir()
    for name in ["a.rmvb", "b.RM", "c.DIVX", "d.XVID", "a_compress.mp4", "a_encoded_2.mp4",
                 "old_files/x.mp4", "clip_hq.mp4", "b_compressed.MP4"]:
        (tmp_path / name).write_bytes(b"data")
    assert [p.name for p in discover_media([tmp_path])] == ["a.rmvb", "b.RM", "c.DIVX", "d.XVID"]
    explicit = tmp_path / "a_compress.mp4"
    assert discover_media([explicit]) == [explicit] and previous_output(tmp_path / "a.rmvb", None) == explicit


def test_selection_scopes_and_legacy_ranges(window, tmp_path, monkeypatch):
    assert row_numbers("first, ۴–۲،last", 7) == {0, 1, 2, 3, 6}
    for bad in ["0", "1-8", "a", "1-2-3", ""]:
        with pytest.raises(ValueError):
            row_numbers(bad, 7)
    a, b, c = [ready_job(window, tmp_path / name) for name in ("a.MTS", "b.m2ts", "c.mov")]
    (tmp_path / "a_compress.mp4").write_bytes(b"old")
    window._refresh_history()
    for name, expected in [("new", [b, c]), ("previous", [a]), ("ext:.mts,.m2ts", [a, b])]:
        window.scope.setCurrentIndex(window.scope.findData(name))
        assert [j for i, j in window.eligible_jobs()] == expected
    monkeypatch.setattr(ui.QInputDialog, "getText", lambda *_: ("1,3", True))
    window._select_range()
    assert [j for i, j in window.eligible_jobs()] == [a, c]
    b.status = JobStatus.SKIPPED
    window.scope.setCurrentIndex(window.scope.findData("retry"))
    assert [j for i, j in window.eligible_jobs()] == [b]


def test_mixed_result_does_not_play_success_or_open_folder(window, tmp_path):
    jobs = [ready_job(window, tmp_path / name) for name in ("a.mp4", "b.mp4")]
    window._running_report = RunReport(jobs, EncodeSettings())
    window._active_rows = [0, 1]
    jobs[0].status = JobStatus.DONE
    jobs[0].output = tmp_path / "a_encoded.mp4"
    jobs[0].output.write_bytes(b"verified")
    jobs[1].status = JobStatus.SKIPPED
    window._on_queue_finished(True, "Finished 1 of 2.")
    assert window.heard == ["error"]
    assert window.revealed == []
    assert window.report_button.isEnabled() and window._report.path.is_file()


def test_ui_real_classic_encode_after_delayed_dependency_discovery(window, tmp_path):
    ffmpeg, probe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not probe:
        pytest.skip("FFmpeg tools unavailable")
    source = tmp_path / "ویدیو 01.mov"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=480x270:r=24000/1001",
                    "-f", "lavfi", "-i", "sine=frequency=600", "-t", "2.5", "-c:v", "libx264",
                    "-threads:v", "2", "-c:a", "aac", str(source)], check=True, timeout=15)
    window._ffmpeg_lookup = object()
    assert window.add_paths([str(source)]) == 0
    window._ffmpeg_lookup = None
    window._apply_installation(FFmpegInstallation(Path(ffmpeg), Path(probe), "test", "test"))
    wait_until(lambda: window.start_button.isEnabled())
    assert len(window.jobs) == 1 and not window._waiting_paths
    panel = window.settings_panel
    panel._apply_preset(4)
    panel.output_edit.setText(str(tmp_path / "نتیجه"))
    panel.audio_combo.setCurrentIndex(2)
    panel.move_originals_check.setChecked(True)
    assert panel.collect().classic
    assert window.start_encoding()
    wait_until(lambda: not window._queue_busy)
    job, = window.jobs
    assert job.status == JobStatus.DONE, job.message
    assert job.archived_source.is_file() and job.output.name == "ویدیو 01_compress.mp4"
    output = probe_media(Path(probe), job.output)
    assert output.fps == pytest.approx(24000 / 1001, abs=0.01) and not output.has_audio
    assert window.heard == ["half", "file", "batch"]
    assert window.revealed == [job.output.parent]
    assert window._report.path.is_file() and "Classic 10.5" in window._report.text
    assert window._report.archives[0].safe_to_recycle()
    assert window.hero.title.text() == "Queue complete!"
    QTimer.singleShot(100, lambda: QApplication.activeModalWidget().reject()
                      if isinstance(QApplication.activeModalWidget(), QDialog) else None)
    window._show_report()
    assert job.archived_source.is_file()


def test_rapid_imports_merge_without_duplicates(window, tmp_path, monkeypatch):
    from pixelpipe import workers
    from threading import Event

    allow = Event()

    def probe(_tool, path):
        assert allow.wait(5)
        return VideoMetadata(path, 320, 240, 2, 25, "25", "h264", "yuv420p", None, False)

    monkeypatch.setattr(workers, "probe_media", probe)
    window.installation = FFmpegInstallation(Path("a"), Path("b"), "test", "test")
    a, b = tmp_path / "a.mp4", tmp_path / "b.mov"
    a.touch()
    b.touch()
    assert window.add_paths([str(a)]) == 1
    assert window.add_paths([str(a), str(b)]) == 0
    assert not window.start_button.isEnabled()
    allow.set()
    wait_until(lambda: window.start_button.isEnabled())
    assert [job.source for job in window.jobs if job.metadata] == [a, b]
    assert not window._waiting_paths


def test_alert_mute_works_while_encoding_without_changing_media(window):
    p = window.settings_panel
    before = p.collect().audio
    window._set_busy(True)
    window.hero.quiet_button.click()
    window.feedback.cue("file")
    assert not window.heard and not window.feedback.master.isChecked()
    assert p.collect().audio == before and not p.app_sounds_check.isChecked()
    window.feedback.master.setChecked(True)
    assert not window.hero.quiet_button.isChecked()
    window.feedback.cue("file")
    assert window.heard == ["file"]
    window._set_busy(False)


def test_smart_presets_mute_and_guard_persist(window):
    p = window.settings_panel
    assert p.guard_check.isChecked() and p.collect().smart
    p._apply_preset(5)
    assert p.collect().copy_video and p.collect().audio_kbps == 96
    assert not p.fps_combo.isEnabled() and not p.target_combo.isEnabled()
    p.mute_button.click()
    assert p.collect().audio.value == "remove" and window.feedback.master.isChecked()
    p.mute_button.click()
    assert p.collect().audio.value == "aac" and p.collect().audio_kbps == 96
    p._apply_preset(6)
    assert p.collect().av1_crf == 48 and p.collect().codec.value == "av1"
    p._apply_preset(7)
    assert p.collect().codec.value == "vp9" and p.collect().container.value == "webm"
    assert p.codec_combo.findData("h264") == -1
    p.guard_check.setChecked(False)
    p.target_combo.setCurrentIndex(p.target_combo.findData(40))
    assert p.collect().never_increase and not p.guard_check.isEnabled()
    p.save()
    restored = ui.SettingsPanel(window.settings)
    assert restored.collect() == p.collect()
    restored.deleteLater()


def test_kept_original_is_not_presented_as_published(window, tmp_path):
    job = ready_job(window, tmp_path / "source.mp4")
    window._running_report = RunReport([job], EncodeSettings())
    window._active_rows = [0]
    job.status, job.message = JobStatus.KEPT, "No savings"
    window._on_job_status(0, job.status.value, job.message)
    window._on_queue_finished(False, "Kept 1 original")
    assert window.revealed == []
    assert not window._report.archives and not window._report.folders
    assert window.hero.title.text() == "Original kept"
    assert "No savings" in window._report.text
