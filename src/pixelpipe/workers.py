from __future__ import annotations

import math
import os
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from time import monotonic

import psutil
from PySide6.QtCore import QThread, Signal

from .commands import (
    CLASSIC_CPU_EXTENSIONS,
    build_ffmpeg_command,
    detect_capabilities,
    encoder_attempts,
    usable_nvenc,
)
from .dependencies import (
    FFmpegInstallation,
    InstallationCancelled,
    install_ffmpeg,
)
from .media import MediaProbeError, probe_media, validate_encoded_media
from .smart import SizePlan, plan_size, resolve_settings
from .models import (
    EncodeJob,
    EncodeSettings,
    EncoderPreference,
    FFmpegCapabilities,
    JobStatus,
    VideoCodec,
    VideoMetadata,
)


class ProbeThread(QThread):
    probed = Signal(str, object)
    failed = Signal(str, str)

    def __init__(self, ffprobe_path: Path, paths: list[Path]) -> None:
        super().__init__()
        self._ffprobe_path = ffprobe_path
        self._paths = paths

    def run(self) -> None:
        for path in self._paths:
            if self.isInterruptionRequested():
                return
            try:
                metadata = probe_media(self._ffprobe_path, path)
                self.probed.emit(str(path), metadata)
            except MediaProbeError as error:
                self.failed.emit(str(path), str(error))


class DependencyInstallThread(QThread):
    progress_changed = Signal(int, str)
    installed = Signal(object)
    failed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            installation = install_ffmpeg(
                progress=lambda percent, message: self.progress_changed.emit(percent, message),
                cancel_event=self._cancel_event,
            )
            self.installed.emit(installation)
        except InstallationCancelled:
            self.failed.emit("FFmpeg installation was cancelled.")
        except Exception as error:
            self.failed.emit(str(error))


class EncoderThread(QThread):
    job_status_changed = Signal(int, str, str)
    job_progress_changed = Signal(int, float)
    metrics_changed = Signal(int, float, float)
    overall_progress_changed = Signal(float)
    log_message = Signal(str)
    pause_changed = Signal(bool)
    queue_finished = Signal(bool, str)

    def __init__(
        self,
        installation: FFmpegInstallation,
        jobs: list[EncodeJob],
        settings: EncodeSettings,
    ) -> None:
        super().__init__()
        self._installation = installation
        self._jobs = jobs
        self._settings = settings
        self._cancel_event = threading.Event()
        self._skip_event = threading.Event()
        self._process_lock = threading.Lock()
        self._current_process: subprocess.Popen[str] | None = None
        self._is_paused = False
        self._active_job = False
        self._paused_since = 0.0
        self._paused_total = 0.0

    def request_cancel(self) -> None:
        with self._process_lock:
            self._cancel_event.set()
            self._kill_current_locked()

    def skip_current(self) -> bool:
        with self._process_lock:
            if not self._active_job or self._skip_event.is_set() or self._cancel_event.is_set():
                return False
            self._skip_event.set()
            self._kill_current_locked()
            return True

    def toggle_pause(self) -> bool:
        with self._process_lock:
            process = self._current_process
            if not process or process.poll() is not None:
                return False
            try:
                psutil_process = psutil.Process(process.pid)
                if self._is_paused:
                    psutil_process.resume()
                    self._is_paused = False
                    self._paused_total += monotonic() - self._paused_since
                else:
                    psutil_process.suspend()
                    self._is_paused = True
                    self._paused_since = monotonic()
                paused = self._is_paused
            except (psutil.Error, OSError) as error:
                self.log_message.emit(f"Pause/resume failed: {error}")
                return False
        self.pause_changed.emit(paused)
        return True

    def run(self) -> None:
        capabilities = self._capabilities()
        successful = 0
        kept = 0

        for index, job in enumerate(self._jobs):
            if self._cancel_event.is_set():
                self._mark_remaining_cancelled(index)
                break
            status, message = self._run_job(index, job, capabilities)
            self._set_status(index, status, message)
            if status == JobStatus.CANCELLED:
                self._mark_remaining_cancelled(index + 1)
                break
            if status == JobStatus.DONE:
                successful += 1
            elif status == JobStatus.KEPT:
                kept += 1
            self.overall_progress_changed.emit((index + 1) / max(len(self._jobs), 1) * 100)

        if self._cancel_event.is_set():
            self.queue_finished.emit(False, "Encoding was cancelled.")
        else:
            self.queue_finished.emit(
                successful > 0,
                f"Finished {successful} of {len(self._jobs)} file(s)." + (f" Kept {kept} original(s)." if kept else ""),
            )

    def _capabilities(self) -> FFmpegCapabilities:
        if self._settings.copy_video:
            return FFmpegCapabilities(frozenset())
        if self._settings.codec not in {VideoCodec.H264, VideoCodec.AV1}:
            return FFmpegCapabilities(frozenset())
        if self._settings.codec == VideoCodec.H264 and (self._settings.encoder == EncoderPreference.CPU or (
            self._settings.classic and self._settings.encoder == EncoderPreference.AUTO
            and all(job.source.suffix.lower() in CLASSIC_CPU_EXTENSIONS for job in self._jobs)
        )):
            return FFmpegCapabilities(frozenset())
        try:
            capabilities = detect_capabilities(self._installation.ffmpeg)
        except (OSError, subprocess.SubprocessError) as error:
            self.log_message.emit(f"Could not inspect FFmpeg encoders: {error}")
            return FFmpegCapabilities(frozenset())
        if self._settings.codec == VideoCodec.AV1:
            return capabilities
        if (
            capabilities.has_nvenc
            and not self._cancel_event.is_set()
            and usable_nvenc(self._installation.ffmpeg)
        ):
            self.log_message.emit("NVIDIA NVENC passed a hardware encode test.")
            return capabilities
        self.log_message.emit("NVENC is unavailable. Using CPU x264.")
        return FFmpegCapabilities(capabilities.encoders - {"h264_nvenc"})

    def _run_job(
        self, index: int, job: EncodeJob, capabilities: FFmpegCapabilities,
    ) -> tuple[JobStatus, str]:
        partial: Path | None = None
        job.output = None
        job.archived_source = None
        job.encoder_used = ""
        job.attempts = 0
        job.plan_note = ""
        if not job.metadata:
            return JobStatus.FAILED, "Missing source metadata"

        with self._process_lock:
            self._skip_event.clear()
            self._active_job = True
        try:
            source_state = _file_state(job.source)
            settings = resolve_settings(job.metadata, self._settings)
            plan = plan_size(job.metadata, settings, source_state[2])
            job.plan_note = plan.note
            if plan.keep_reason:
                return JobStatus.KEPT, plan.keep_reason
            destination = self._settings.output_directory or job.source.parent
            destination.mkdir(parents=True, exist_ok=True)
            candidate = self._output_candidates(job.source, destination)
            job.output = next(path for path in candidate if not _path_occupied(path))
            handle, name = tempfile.mkstemp(prefix=".pixelpipe-", suffix=".partial", dir=destination)
            partial = Path(name)
            os.close(handle)
            self._set_status(index, JobStatus.ENCODING, "Starting encode")
            succeeded = self._encode_job(index, job, partial, capabilities, settings, plan)

            # A skip or cancellation accepted before publication wins over a valid encode.
            with self._process_lock:
                self._active_job = False
                if self._cancel_event.is_set():
                    return JobStatus.CANCELLED, "Cancelled"
                if self._skip_event.is_set():
                    return JobStatus.SKIPPED, "Skipped by user"
                if not succeeded:
                    return JobStatus.FAILED, job.message or "Encoding failed"
                if _file_state(job.source) != source_state:
                    return JobStatus.FAILED, "The original changed during encoding. Run it again."
                final_size = partial.stat().st_size
                if not plan.allows(final_size):
                    job.output = None
                    return JobStatus.KEPT, (
                        f"Size limit not met after {job.attempts} attempt(s): "
                        f"{final_size:,} bytes vs limit {plan.limit:,}. Original unchanged.")
                job.output = self._publish(partial, job.output, candidate)
            message = f"Saved to {job.output.name}"
            if self._settings.move_originals and final_size < source_state[2]:
                try:
                    if _file_state(job.source) != source_state:
                        raise OSError("the original changed during encoding")
                    job.archived_source = self._move_original(job.source)
                except OSError as error:
                    message += f". Original kept in place: {error}"
            elif self._settings.move_originals:
                message += ". No savings; original kept in place."
            return JobStatus.DONE, message
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if self._cancel_event.is_set():
                return JobStatus.CANCELLED, "Cancelled"
            if self._skip_event.is_set():
                return JobStatus.SKIPPED, "Skipped by user"
            return JobStatus.FAILED, f"Could not encode {job.source.name}: {error}"
        finally:
            with self._process_lock:
                self._active_job = False
            if partial is not None:
                self._remove_partial(partial)

    def _encode_job(
        self,
        index: int,
        job: EncodeJob,
        output_path: Path,
        capabilities: FFmpegCapabilities,
        settings: EncodeSettings,
        plan: SizePlan,
    ) -> bool:
        assert job.metadata is not None
        preference = self._settings.encoder
        if settings.codec != VideoCodec.H264 or settings.copy_video:
            preference = EncoderPreference.CPU
        if (
            self._settings.classic and preference == EncoderPreference.AUTO
            and job.source.suffix.lower() in CLASSIC_CPU_EXTENSIONS
        ):
            preference = EncoderPreference.CPU
        attempts = encoder_attempts(preference, capabilities)
        video_rate = plan.video_budget
        size_retry = False
        last_error = ""

        for attempt_number, encoder in enumerate(attempts):
            if self._cancel_event.is_set() or self._skip_event.is_set():
                return False
            if attempt_number > 0 and not size_retry:
                self.log_message.emit("GPU encoding failed; retrying safely with CPU x264.")
                self._set_status(index, JobStatus.ENCODING, "GPU unavailable. Retrying with CPU.")
                self.metrics_changed.emit(index, 0.0, -1.0)

            command = build_ffmpeg_command(
                self._installation.ffmpeg,
                job.source,
                output_path,
                job.metadata,
                settings,
                encoder,
                classic_fallback=attempt_number > 0,
                video_bps=video_rate,
                audio_bps=settings.audio_kbps * 1000 or None,
                copy_video=settings.copy_video,
                use_aom=("libsvtav1" not in capabilities.encoders and "libaom-av1" in capabilities.encoders),
            )
            codec = command[command.index("-c:v") + 1]
            job.attempts += 1
            label = ("NVIDIA NVENC" if encoder == EncoderPreference.NVIDIA else
                     "stream copy" if codec == "copy" else f"CPU {codec.removeprefix('lib')}")
            if size_retry:
                label += " · size retry"
            self.log_message.emit(f"Encoding {job.source.name} with {label}")
            self._set_status(index, JobStatus.ENCODING, f"Encoding with {label}")
            return_code, error_text = self._run_process(index, command, job.metadata.duration_seconds)
            if self._cancel_event.is_set() or self._skip_event.is_set():
                return False
            if return_code == 0 and output_path.is_file() and output_path.stat().st_size > 0:
                self._set_status(index, JobStatus.VERIFYING, "Checking the encoded output")
                try:
                    output_metadata = probe_media(self._installation.ffprobe, output_path)
                    validation_errors = validate_encoded_media(job.metadata, output_metadata, settings)
                    if not validation_errors:
                        job.encoder_used = codec
                        actual = output_path.stat().st_size
                        if not plan.allows(actual) and plan.retry_budget and not size_retry:
                            # Re-encode the input, never a lossy first attempt.
                            size_retry = True
                            video_rate = plan.retry_budget
                            if plan.limit and plan.video_budget:
                                video_rate = max(24000, min(video_rate, int(plan.video_budget * plan.limit / actual * 0.94)))
                            attempts[attempt_number + 1:] = [EncoderPreference.CPU]
                            job.plan_note += f" · retry {video_rate // 1000} kb/s"
                            self.log_message.emit("Size exceeded the limit. Retrying once from the original.")
                            self.metrics_changed.emit(index, 0.0, -1.0)
                            continue
                        return True
                    last_error = " ".join(validation_errors)
                except MediaProbeError as error:
                    last_error = f"Output verification failed: {error}"
            else:
                last_error = error_text.strip() or f"FFmpeg exited with code {return_code}."

        job.message = _concise_error(last_error)
        return False

    def _run_process(
        self,
        index: int,
        command: list[str],
        duration_seconds: float,
    ) -> tuple[int, str]:
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        # A file-backed stderr avoids a full stderr pipe blocking progress and cancellation.
        with tempfile.TemporaryFile(dir=Path(command[-1]).parent) as errors:
            with self._process_lock:
                if self._cancel_event.is_set() or self._skip_event.is_set():
                    return -1, ""
                started = monotonic()
                process = subprocess.Popen(
                    command, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=errors,
                    text=True, encoding="utf-8", errors="replace", bufsize=1,
                    creationflags=creation_flags,
                )
                self._current_process = process
                self._is_paused = False
                self._paused_total = 0.0
            try:
                assert process.stdout is not None
                fields: dict[str, str] = {}
                for raw_line in process.stdout:
                    if self._cancel_event.is_set() or self._skip_event.is_set():
                        break
                    key, separator, value = raw_line.strip().partition("=")
                    if not separator:
                        continue
                    if key == "progress":
                        self._report_progress(index, duration_seconds, started, fields)
                        fields.clear()
                    else:
                        fields[key] = value
                return_code = process.wait()
                length = errors.seek(0, os.SEEK_END)
                errors.seek(max(length - 8192, 0))
                error_text = errors.read().decode("utf-8", errors="replace")
                if "Unknown encoder" in error_text or "Encoder not found" in error_text:
                    error_text = ("This FFmpeg build lacks a required encoder. Choose a different codec "
                                  "or use Manage to select a full FFmpeg build. " + error_text.strip()[:160])
                return return_code, error_text
            finally:
                with self._process_lock:
                    self._kill_current_locked()
                    self._current_process = None
                    was_paused = self._is_paused
                    self._is_paused = False
                process.wait()
                if process.stdout is not None:
                    process.stdout.close()
                if was_paused:
                    self.pause_changed.emit(False)

    def _report_progress(
        self, index: int, duration_seconds: float, started: float, fields: dict[str, str],
    ) -> None:
        seconds = None
        for key in ("out_time_us", "out_time_ms", "out_time"):
            seconds = _progress_seconds(key, fields.get(key, ""))
            if seconds is not None and math.isfinite(seconds):
                break
        if seconds is None or not math.isfinite(seconds) or duration_seconds <= 0:
            return
        percent = min(max(seconds / duration_seconds * 100, 0.0), 99.5)
        with self._process_lock:
            now = monotonic()
            paused = self._paused_total
            if self._is_paused:
                paused += now - self._paused_since
        elapsed = now - started - paused
        speed = seconds / elapsed if seconds > 0 and elapsed > 0 else 0.0
        eta = max(duration_seconds - seconds, 0.0) / speed if speed > 0 else -1.0
        self.job_progress_changed.emit(index, percent)
        if not self._skip_event.is_set() and not self._cancel_event.is_set():
            self.metrics_changed.emit(index, speed, eta)

    def _kill_current_locked(self) -> None:
        process = self._current_process
        if not process or process.poll() is not None:
            return
        try:
            psutil.Process(process.pid).kill()
        except (psutil.Error, OSError):
            try:
                process.kill()
            except OSError:
                pass

    def _output_candidates(self, source: Path, destination: Path) -> Iterator[Path]:
        label = "compress" if self._settings.classic else "encoded"
        extension = self._settings.container.value
        yield destination / f"{source.stem}_{label}.{extension}"
        index = 2
        while True:
            yield destination / f"{source.stem}_{label}_{index}.{extension}"
            index += 1

    @staticmethod
    def _publish(partial: Path, first: Path, candidates: Iterator[Path]) -> Path:
        candidate = first
        while True:
            try:
                if os.name == "nt":
                    # Windows rename fails when the destination already exists.
                    partial.rename(candidate)
                else:
                    # POSIX rename can overwrite an existing destination.
                    os.link(partial, candidate)
                return candidate
            except FileExistsError:
                candidate = next(candidates)

    def _set_status(self, index: int, status: JobStatus, message: str) -> None:
        job = self._jobs[index]
        job.status = status
        job.message = message
        self.job_status_changed.emit(index, status.value, message)

    def _mark_remaining_cancelled(self, start_index: int) -> None:
        for index in range(start_index, len(self._jobs)):
            self._set_status(index, JobStatus.CANCELLED, "Queue cancelled")

    def _move_original(self, source: Path) -> Path:
        old_directory = source.parent / "old_files"
        old_directory.mkdir(parents=True, exist_ok=True)
        destination = old_directory / source.name
        suffix = 2
        while True:
            try:
                if os.name == "nt":
                    source.rename(destination)
                else:
                    os.link(source, destination)
                    source.unlink()
                return destination
            except FileExistsError:
                destination = old_directory / f"{source.stem}_{suffix}{source.suffix}"
                suffix += 1

    @staticmethod
    def _remove_partial(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def _progress_seconds(key: str, value: str) -> float | None:
    if key in {"out_time_us", "out_time_ms"}:
        try:
            return int(value) / 1_000_000
        except ValueError:
            return None
    if key == "out_time":
        try:
            hours, minutes, seconds = value.split(":")
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
        except (ValueError, TypeError):
            return None
    return None


def _file_state(path: Path) -> tuple[int, int, int, int]:
    state = path.stat()
    return state.st_dev, state.st_ino, state.st_size, state.st_mtime_ns


def _path_occupied(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _concise_error(error_text: str) -> str:
    lines = [line.strip() for line in error_text.splitlines() if line.strip()]
    if not lines:
        return "FFmpeg could not encode this file."
    return " ".join(lines[-3:])[:600]
