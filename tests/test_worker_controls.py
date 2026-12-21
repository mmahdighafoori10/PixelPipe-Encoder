import shutil
import subprocess
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from pixelpipe import workers
from pixelpipe.dependencies import FFmpegInstallation
from pixelpipe.media import probe_media
from pixelpipe.models import EncodeJob, EncodeSettings, EncoderPreference, JobStatus


def test_real_encoder_pause_resume_skip_cancel_preserves_completed(tmp_path, monkeypatch):
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg integration tools were not found on PATH")
    install = FFmpegInstallation(Path(ffmpeg), Path(ffprobe), "", "PATH")
    source = tmp_path / "fixture.mp4"
    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
            "testsrc2=size=128x72:rate=25", "-t", "1.5", "-c:v", "libx264",
            "-preset", "ultrafast", str(source),
        ],
        capture_output=True, check=True, timeout=15,
    )
    jobs = []
    for i in range(4):
        path = tmp_path / f"source-{i}.mp4"
        shutil.copyfile(source, path)
        jobs.append(EncodeJob(path, metadata=probe_media(install.ffprobe, path)))

    original_build = workers.build_ffmpeg_command

    def realtime_command(*args, **kwargs):
        command = original_build(*args, **kwargs)
        command.insert(command.index("-i"), "-re")
        return command

    monkeypatch.setattr(workers, "build_ffmpeg_command", realtime_command)
    thread = workers.EncoderThread(install, jobs, EncodeSettings(encoder=EncoderPreference.CPU))
    acted = set()
    pause_results = []
    queue_results = []

    def control(index, _percent):
        if index == 0 or index in acted:
            return
        acted.add(index)
        pause_results.append(thread.toggle_pause())
        if index == 1:
            pause_results.append(thread.toggle_pause())
            thread.skip_current()
        elif index == 2:
            thread.request_cancel()

    thread.job_progress_changed.connect(control, Qt.ConnectionType.DirectConnection)
    thread.queue_finished.connect(
        lambda ok, message: queue_results.append((ok, message)),
        Qt.ConnectionType.DirectConnection,
    )
    thread.start()
    if not thread.wait(15_000):
        thread.request_cancel()
        assert thread.wait(5000), "Encoder did not terminate after cancellation"
        pytest.fail("Encoder exceeded timeout")

    assert pause_results == [True, True, True]
    assert [job.status for job in jobs] == [
        JobStatus.DONE, JobStatus.SKIPPED, JobStatus.CANCELLED, JobStatus.CANCELLED,
    ]
    assert len(queue_results) == 1 and queue_results[0][0] is False
    assert jobs[0].output.is_file()
    assert not jobs[1].output.exists()
    assert not jobs[2].output.exists()
    assert jobs[3].output is None
    assert all(job.source.read_bytes() == source.read_bytes() for job in jobs)
