from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from pixelpipe import commands, workers
from pixelpipe.dependencies import FFmpegInstallation
from pixelpipe.media import probe_media
from pixelpipe.models import (
    AudioMode, EncodeJob, EncodeSettings, EncoderPreference, FFmpegCapabilities, JobStatus,
)


@pytest.fixture(scope="module")
def ffmpeg_installation() -> FFmpegInstallation:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg integration tools were not found on PATH")
    return FFmpegInstallation(Path(ffmpeg), Path(ffprobe), "", "PATH")


def _create_video(installation: FFmpegInstallation, path: Path, size: str) -> EncodeJob:
    subprocess.run(
        [
            str(installation.ffmpeg), "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25",
            "-f", "lavfi", "-i", "sine=frequency=600",
            "-t", "1.25", "-c:v", "libx264", "-threads:v", "2", "-c:a", "aac",
            str(path),
        ],
        capture_output=True, check=True, timeout=15,
    )
    return EncodeJob(path, metadata=probe_media(installation.ffprobe, path))


def _run_worker(thread: workers.EncoderThread) -> None:
    thread.start()
    if not thread.wait(30_000):
        thread.request_cancel()
        assert thread.wait(10_000), "Encoder did not terminate after cancellation"
        pytest.fail("Encoder exceeded timeout")


def test_classic_commands_and_real_verified_archive(ffmpeg_installation, tmp_path: Path) -> None:
    job = _create_video(ffmpeg_installation, tmp_path / "source.MOV", "320x240")
    settings = EncodeSettings(classic=True, move_originals=True)
    thread = workers.EncoderThread(ffmpeg_installation, [job], settings)
    status_messages = []
    metrics = []
    thread.job_status_changed.connect(
        lambda i, status, message: status_messages.append(status),
        Qt.ConnectionType.DirectConnection,
    )
    thread.metrics_changed.connect(
        lambda i, speed, eta: metrics.append((speed, eta)), Qt.ConnectionType.DirectConnection,
    )

    existing = tmp_path / "source_compress.mp4"
    existing.write_bytes(b"do not replace")
    original = job.source.read_bytes()
    _run_worker(thread)
    assert job.status == JobStatus.DONE
    assert job.encoder_used == "libx264"
    assert job.output == tmp_path / "source_compress_2.mp4"
    assert existing.read_bytes() == b"do not replace"
    assert not list(tmp_path.glob("*.partial"))
    assert not job.source.exists()
    assert job.archived_source == tmp_path / "old_files" / "source.MOV"
    assert job.archived_source.read_bytes() == original
    assert JobStatus.VERIFYING.value in status_messages
    assert any(speed > 0 and eta >= 0 for speed, eta in metrics)
    cpu = commands.build_ffmpeg_command(
        ffmpeg_installation.ffmpeg, job.source, job.output, job.metadata, settings,
        EncoderPreference.CPU,
    )
    for key, value in {"-preset": "medium", "-crf": "23", "-c:a": "aac", "-b:a": "128k"}.items():
        assert cpu[cpu.index(key) + 1] == value


def test_publication_collision_cancellation_and_missing_input(
    ffmpeg_installation, tmp_path: Path,
) -> None:
    missing = _create_video(ffmpeg_installation, tmp_path / "missing.mp4", "320x240")
    collision = _create_video(ffmpeg_installation, tmp_path / "collision.mp4", "320x240")
    cancelled = _create_video(ffmpeg_installation, tmp_path / "cancelled.mp4", "320x240")
    missing.source.unlink()
    settings = EncodeSettings(encoder=EncoderPreference.CPU)
    thread = workers.EncoderThread(ffmpeg_installation, [missing, collision, cancelled], settings)

    def interrupt(index, status, _message):
        if status != JobStatus.VERIFYING.value:
            return
        if index == 1:
            collision.output.write_bytes(b"created during encoding")
        elif index == 2:
            thread.request_cancel()

    thread.job_status_changed.connect(interrupt, Qt.ConnectionType.DirectConnection)
    _run_worker(thread)
    assert [job.status for job in (missing, collision, cancelled)] == [
        JobStatus.FAILED, JobStatus.DONE, JobStatus.CANCELLED,
    ]
    assert (tmp_path / "collision_encoded.mp4").read_bytes() == b"created during encoding"
    assert collision.output == tmp_path / "collision_encoded_2.mp4"
    assert collision.output.is_file()
    assert not cancelled.output.exists()
    assert cancelled.source.is_file()
    assert not list(tmp_path.glob("*.partial"))


def test_auto_adapts_to_real_encode_failure(
    ffmpeg_installation, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Force a capability report mismatch without relying on what GPU CI has.
    reported = FFmpegCapabilities(frozenset({"h264_nvenc", "libx264"}))
    monkeypatch.setattr(workers, "detect_capabilities", lambda _ffmpeg: reported)
    monkeypatch.setattr(workers, "usable_nvenc", lambda _ffmpeg: True)
    job = _create_video(ffmpeg_installation, tmp_path / "fallback.mp4", "320x240")
    thread = workers.EncoderThread(
        ffmpeg_installation, [job], EncodeSettings(classic=True, audio=AudioMode.REMOVE),
    )
    original_build = workers.build_ffmpeg_command

    def fail_gpu_setup(*args, **kwargs):
        command = original_build(*args, **kwargs)
        if command[command.index("-c:v") + 1] == "h264_nvenc":
            # An unknown GPU index cannot be used even on an NVENC-capable host.
            command[-1:-1] = ["-gpu", "2048"]
        return command

    monkeypatch.setattr(workers, "build_ffmpeg_command", fail_gpu_setup)
    logs = []
    thread.log_message.connect(logs.append, Qt.ConnectionType.DirectConnection)
    _run_worker(thread)
    assert any("retrying" in message for message in logs)
    assert job.status == JobStatus.DONE
    assert job.encoder_used == "libx264"
    assert not probe_media(ffmpeg_installation.ffprobe, job.output).has_audio
    assert not list(tmp_path.glob("*.partial"))


def test_real_nvenc_classic_when_available(ffmpeg_installation, tmp_path: Path):
    if not commands.usable_nvenc(ffmpeg_installation.ffmpeg):
        pytest.skip("This FFmpeg and system cannot initialize NVENC")
    job = _create_video(ffmpeg_installation, tmp_path / "nvenc_source.mp4", "640x360")
    # This test isolates NVENC selection. An oversized sample may otherwise
    # correctly trigger a separate CPU size retry.
    settings = EncodeSettings(classic=True, never_increase=False)
    thread = workers.EncoderThread(ffmpeg_installation, [job], settings)
    _run_worker(thread)
    assert job.status == JobStatus.DONE, job.message
    assert job.encoder_used == "h264_nvenc"
    assert probe_media(ffmpeg_installation.ffprobe, job.output).has_audio
    command = commands.build_ffmpeg_command(
        ffmpeg_installation.ffmpeg, job.source, job.output, job.metadata, settings,
        EncoderPreference.NVIDIA,
    )
    for key, value in {"-preset": "p4", "-rc": "constqp", "-qp": "23", "-c:a": "copy"}.items():
        assert command[command.index(key) + 1] == value
