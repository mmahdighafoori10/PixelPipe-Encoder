from __future__ import annotations

import json
import math
import os
import re
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Iterable

from .models import AudioMode, Container, EncodeSettings, ResolutionMode, VideoMetadata


SUPPORTED_EXTENSIONS = frozenset(
    {
        ".mp4",
        ".mov",
        ".avi",
        ".mkv",
        ".wmv",
        ".flv",
        ".webm",
        ".m4v",
        ".3gp",
        ".mpg",
        ".mpeg",
        ".m2v",
        ".ts",
        ".mts",
        ".m2ts",
        ".vob",
        ".asf",
        ".f4v",
        ".ogv",
        ".rm",
        ".rmvb",
        ".divx",
        ".xvid",
        ".3g2",
        ".amv",
        ".dv",
        ".dvr-ms",
        ".ivf",
        ".m1v",
        ".m2t",
        ".m2p",
        ".mjpeg",
        ".mjpg",
        ".mod",
        ".mp2v",
        ".mpv",
        ".mxf",
        ".nsv",
        ".nut",
        ".ogm",
        ".qt",
        ".tod",
        ".trp",
        ".wtv",
    }
)


class MediaProbeError(RuntimeError):
    pass


def _creation_flags() -> int:
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def parse_frame_rate(value: str | None) -> float:
    if not value or value in {"0/0", "N/A"}:
        return 0.0
    try:
        return float(Fraction(value))
    except (ValueError, ZeroDivisionError):
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0


def format_frame_rate(value: float) -> str:
    if value <= 0:
        return "Unknown"
    common_rates = {
        23.976: "23.976",
        29.97: "29.97",
        59.94: "59.94",
    }
    for rate, label in common_rates.items():
        if math.isclose(value, rate, abs_tol=0.01):
            return label
    if math.isclose(value, round(value), abs_tol=0.001):
        return str(int(round(value)))
    return f"{value:.3f}".rstrip("0").rstrip(".")


OUTPUT_NAME = re.compile(r"_(?:encoded|compress(?:ed)?|hq)(?:_\d+)?$", re.IGNORECASE)


def discover_media(paths: Iterable[Path]) -> list[Path]:
    discovered: set[Path] = set()
    for candidate in paths:
        candidate = candidate.expanduser().resolve()
        if candidate.is_file() and candidate.suffix.lower() in SUPPORTED_EXTENSIONS:
            discovered.add(candidate)
        elif candidate.is_dir():
            for root, folders, files in os.walk(candidate):
                folders[:] = [name for name in folders if name.casefold() != "old_files"]
                for name in files:
                    file_path = Path(root) / name
                    if file_path.suffix.lower() in SUPPORTED_EXTENSIONS and not OUTPUT_NAME.search(file_path.stem):
                        discovered.add(file_path.resolve())
    return sorted(discovered, key=lambda path: (path.name.casefold(), str(path)))


def probe_media(ffprobe_path: Path, media_path: Path, timeout_seconds: int = 30) -> VideoMetadata:
    command = [
        str(ffprobe_path),
        "-v",
        "error",
        "-show_streams",
        "-show_format",
        "-of",
        "json",
        str(media_path),
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
            creationflags=_creation_flags(),
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise MediaProbeError(f"Could not inspect {media_path.name}: {error}") from error

    if result.returncode != 0:
        detail = result.stderr.strip() or "ffprobe returned an unknown error"
        raise MediaProbeError(f"Could not inspect {media_path.name}: {detail}")

    try:
        payload = json.loads(result.stdout)
        streams = payload.get("streams", [])
        video_stream = next(stream for stream in streams if _is_video_content(stream))
    except (json.JSONDecodeError, StopIteration, TypeError) as error:
        raise MediaProbeError(f"No readable video stream was found in {media_path.name}") from error

    audio_stream = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    average_rate = parse_frame_rate(video_stream.get("avg_frame_rate"))
    nominal_rate = parse_frame_rate(video_stream.get("r_frame_rate"))
    selected_rate = average_rate or nominal_rate
    container_info = payload.get("format", {})
    duration = _first_float(video_stream.get("duration"), container_info.get("duration"))
    rotation = _extract_rotation(video_stream)
    variable_rate = bool(average_rate and nominal_rate and not math.isclose(average_rate, nominal_rate, abs_tol=0.02))

    return VideoMetadata(
        path=media_path,
        width=int(video_stream.get("width") or 0),
        height=int(video_stream.get("height") or 0),
        duration_seconds=duration,
        fps=selected_rate,
        fps_text=format_frame_rate(selected_rate),
        video_codec=str(video_stream.get("codec_name") or "unknown"),
        pixel_format=str(video_stream.get("pix_fmt") or "unknown"),
        audio_codec=str(audio_stream.get("codec_name")) if audio_stream else None,
        has_audio=audio_stream is not None,
        rotation=rotation,
        is_variable_frame_rate=variable_rate,
        format_name=_container_format(media_path, container_info),
        video_bitrate=_stream_bitrate(video_stream) or 0,
        audio_bitrate=_stream_bitrate(audio_stream) or 0,
        size_bytes=_positive_int(container_info.get("size")) or 0,
    )


def validate_encoded_media(
    source: VideoMetadata,
    output: VideoMetadata,
    settings: EncodeSettings,
) -> list[str]:
    errors: list[str] = []
    formats = set(output.format_name.split(","))
    compatible_formats = {
        Container.MP4: {"mp4", "m4v"},
        Container.M4V: {"mp4", "m4v"},
        Container.MKV: {"matroska"},
        Container.WEBM: {"webm"},
    }
    if formats.isdisjoint(compatible_formats[settings.container]):
        errors.append(f"Expected {settings.container.value.upper()} output, got {output.format_name or 'unknown'}.")
    if output.video_codec != settings.codec.value:
        errors.append(f"Expected {settings.codec.value} video, got {output.video_codec}.")
    if settings.audio == AudioMode.REMOVE and output.has_audio:
        errors.append("The muted output still has an audio track.")
    if settings.audio != AudioMode.REMOVE and source.has_audio and not output.has_audio:
        errors.append("The output is missing the source audio track.")
    if settings.no_upscale and (output.display_width > source.display_width + 2
                                or output.display_height > source.display_height + 2):
        errors.append("A smaller video was upscaled.")
    if output.width <= 0 or output.height <= 0:
        errors.append("The output has invalid dimensions.")
    if output.duration_seconds <= 0:
        errors.append("The output duration is invalid.")
    elif source.duration_seconds > 0:
        allowed_delta = max(1.5, source.duration_seconds * 0.02)
        if abs(output.duration_seconds - source.duration_seconds) > allowed_delta:
            errors.append("The output duration differs too much from the source.")

    if settings.frame_rate and output.fps:
        if not math.isclose(output.fps, settings.frame_rate, abs_tol=0.06):
            errors.append(
                f"Expected {format_frame_rate(settings.frame_rate)} fps, got {output.fps_text} fps."
            )

    target = oriented_resolution_bounds(settings.resolution, source)
    if target:
        max_width, max_height = target
        if output.display_width > max_width + 2 or output.display_height > max_height + 2:
            errors.append("The output exceeds the selected resolution bounds.")
    elif settings.resolution == ResolutionMode.SOURCE:
        if abs(output.display_width - source.display_width) > 2 or abs(output.display_height - source.display_height) > 2:
            errors.append("The source resolution was not preserved.")
    return errors


def resolution_bounds(mode: ResolutionMode) -> tuple[int, int] | None:
    return {
        ResolutionMode.UHD_2160: (3840, 2160),
        ResolutionMode.FULL_HD_1080: (1920, 1080),
        ResolutionMode.HD_720: (1280, 720),
    }.get(mode)


def oriented_resolution_bounds(
    mode: ResolutionMode, source: VideoMetadata | None,
) -> tuple[int, int] | None:
    target = resolution_bounds(mode)
    if target is not None and source is not None and source.display_height > source.display_width:
        return target[1], target[0]
    return target


def _is_video_content(stream: dict[str, object]) -> bool:
    if stream.get("codec_type") != "video":
        return False
    disposition = stream.get("disposition", {})
    return not isinstance(disposition, dict) or not any(
        _positive_int(disposition.get(flag)) for flag in ("attached_pic", "timed_thumbnails")
    )


def _stream_bitrate(stream: dict[str, object] | None) -> int | None:
    if stream:
        bitrate = _positive_int(stream.get("bit_rate"))
        if bitrate:
            return bitrate
        # Matroska may only store this as a stream statistics tag.
        tags = stream.get("tags", {})
        if isinstance(tags, dict):
            for name, value in tags.items():
                if name.upper() in ("BPS", "BPS-ENG") and (statistic := _positive_int(value)):
                    return statistic
    return None


def _positive_int(value: object) -> int | None:
    try:
        parsed = int(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _container_format(path: Path, info: dict[str, object]) -> str:
    format_name = str(info.get("format_name") or "")
    if {"matroska", "webm"}.issubset(format_name.split(",")):
        # FFprobe reports the same demuxer name for both; EBML DocType identifies
        # the file independently of its extension (including temporary outputs).
        try:
            with path.open("rb") as media_file:
                header = media_file.read(256)
        except OSError:
            return format_name
        if header.startswith(b"\x1a\x45\xdf\xa3"):
            if b"\x42\x82\x84webm" in header:
                return "webm"
            if b"\x42\x82\x88matroska" in header:
                return "matroska"
    elif "mp4" in format_name.split(","):
        tags = info.get("tags", {})
        brand = str(tags.get("major_brand", "")).strip().lower() if isinstance(tags, dict) else ""
        if brand == "qt":
            return "mov"
        if brand.startswith(("3gp", "3g2")):
            return brand[:3]
    return format_name


def _first_float(*values: object) -> float:
    for value in values:
        try:
            if value not in {None, "N/A"}:
                return float(value)
        except (TypeError, ValueError):
            continue
    return 0.0


def _extract_rotation(video_stream: dict[str, object]) -> int:
    tags = video_stream.get("tags")
    if isinstance(tags, dict) and "rotate" in tags:
        try:
            return int(float(str(tags["rotate"]))) % 360
        except (TypeError, ValueError):
            pass
    side_data = video_stream.get("side_data_list")
    if isinstance(side_data, list):
        for item in side_data:
            if isinstance(item, dict) and "rotation" in item:
                try:
                    return int(float(str(item["rotation"]))) % 360
                except (TypeError, ValueError):
                    continue
    return 0

