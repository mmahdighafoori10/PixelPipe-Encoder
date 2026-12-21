from __future__ import annotations

import os
import subprocess
from pathlib import Path

import psutil

from .media import format_frame_rate, oriented_resolution_bounds
from .models import (
    AudioMode,
    Container,
    EncodeSettings,
    EncoderPreference,
    FFmpegCapabilities,
    QualityProfile,
    ResolutionMode,
    VIDEO_FORMATS,
    VideoCodec,
    VideoMetadata,
)


MP4_COPY_AUDIO_CODECS = frozenset({"aac", "mp3", "ac3", "eac3", "alac"})
WEBM_COPY_AUDIO_CODECS = frozenset({"opus", "vorbis"})
MKV_COPY_AUDIO_CODECS = MP4_COPY_AUDIO_CODECS | WEBM_COPY_AUDIO_CODECS | frozenset({
    "dts", "flac", "truehd", "mp2", "wavpack",
    "pcm_u8", "pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_s24be", "pcm_s32le",
    "pcm_s32be", "pcm_f32le", "pcm_f64le",
})
CLASSIC_CPU_EXTENSIONS = frozenset({".webm", ".mts", ".m2ts", ".mkv", ".mov"})
MUXERS = {
    Container.MP4: "mp4",
    # M4V is an MP4-family filename here, not FFmpeg's raw MPEG-4 video muxer.
    Container.M4V: "mp4",
    Container.MKV: "matroska",
    Container.WEBM: "webm",
}
VIDEO_ENCODERS = {
    VideoCodec.H264: "libx264",
    VideoCodec.HEVC: "libx265",
    VideoCodec.AV1: "libsvtav1",
    VideoCodec.VP9: "libvpx-vp9",
    VideoCodec.VP8: "libvpx",
    VideoCodec.MPEG4: "mpeg4",
    VideoCodec.MPEG2: "mpeg2video",
    VideoCodec.THEORA: "libtheora",
    VideoCodec.FFV1: "ffv1",
}


def video_encoder_name(codec: VideoCodec) -> str:
    return VIDEO_ENCODERS[codec]


def audio_encoder(metadata: VideoMetadata, settings: EncodeSettings) -> str:
    """Resolve the actual audio action before choosing a bitrate budget."""
    if settings.audio == AudioMode.REMOVE or not metadata.has_audio:
        return "none"
    if settings.container == Container.WEBM:
        compatible, transcode = WEBM_COPY_AUDIO_CODECS, "libopus"
    elif settings.container == Container.MKV:
        compatible, transcode = MKV_COPY_AUDIO_CODECS, "aac"
    else:
        compatible, transcode = MP4_COPY_AUDIO_CODECS, "aac"
    classic_compatibility = settings.classic and metadata.path.suffix.lower() in CLASSIC_CPU_EXTENSIONS
    if settings.audio == AudioMode.KEEP and not classic_compatibility and metadata.audio_codec in compatible:
        return "copy"
    return transcode


def detect_capabilities(ffmpeg_path: Path) -> FFmpegCapabilities:
    command = [str(ffmpeg_path), "-hide_banner", "-encoders"]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    encoders: set[str] = set()
    if result.returncode == 0:
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2 and len(parts[0]) == 6:
                encoders.add(parts[1])
    return FFmpegCapabilities(frozenset(encoders))


def encoder_attempts(
    preference: EncoderPreference,
    capabilities: FFmpegCapabilities,
) -> list[EncoderPreference]:
    if preference == EncoderPreference.CPU:
        return [EncoderPreference.CPU]
    if preference == EncoderPreference.NVIDIA:
        return [EncoderPreference.NVIDIA, EncoderPreference.CPU] if capabilities.has_nvenc else [EncoderPreference.CPU]
    if capabilities.has_nvenc:
        return [EncoderPreference.NVIDIA, EncoderPreference.CPU]
    return [EncoderPreference.CPU]


def usable_nvenc(ffmpeg_path: Path) -> bool:
    """The encoder list alone cannot tell whether an NVIDIA device can encode."""
    command = [
        str(ffmpeg_path), "-hide_banner", "-nostdin", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=size=320x240:rate=30",
        "-frames:v", "1", "-c:v", "h264_nvenc", "-f", "null", "-",
    ]
    try:
        result = subprocess.run(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            check=False, timeout=8,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def build_ffmpeg_command(
    ffmpeg_path: Path,
    source: Path,
    output: Path,
    metadata: VideoMetadata,
    settings: EncodeSettings,
    encoder: EncoderPreference,
    *,
    classic_fallback: bool = False,
    video_bps: int | None = None,
    audio_bps: int | None = None,
    copy_video: bool = False,
    use_aom: bool = False,
) -> list[str]:
    if settings.codec not in VIDEO_FORMATS[settings.container]:
        raise ValueError(f"{settings.codec.value} is not supported in {settings.container.value.upper()}.")
    classic_compatibility = settings.classic and source.suffix.lower() in CLASSIC_CPU_EXTENSIONS
    thread_budget = _thread_budget()
    command = [
        str(ffmpeg_path),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-filter_threads",
        str(min(thread_budget, 4)),
        "-threads",
        str(min(thread_budget, 8)),
        "-i",
        str(source),
        "-map",
        "0:V:0",
    ]

    audio = audio_encoder(metadata, settings)
    command.extend(["-an"] if audio == "none" else ["-map", "0:a:0?"])
    command.extend(["-map_metadata", "0", "-map_chapters", "0"])

    if copy_video:
        command.extend(["-c:v", "copy"])
    else:
        video_filter = build_scale_filter(settings, metadata)
        if video_filter:
            command.extend(["-vf", video_filter])

        if settings.frame_rate is None:
            command.extend(["-fps_mode:v", "passthrough"])
        else:
            command.extend(["-r:v", format_frame_rate(settings.frame_rate), "-fps_mode:v", "cfr"])

        video_args = _video_encoder_args(
            encoder, settings.quality, codec=settings.codec, classic=settings.classic,
            classic_fallback=classic_fallback or not classic_compatibility,
            video_bps=video_bps, thread_budget=thread_budget,
        )
        if settings.codec == VideoCodec.AV1 and settings.av1_crf and video_bps is None:
            video_args[video_args.index("-crf") + 1] = str(settings.av1_crf)
        if settings.codec == VideoCodec.AV1 and use_aom:
            rate_control = (["-b:v", str(video_bps)] if video_bps is not None else
                            ["-b:v", "0", "-crf", video_args[video_args.index("-crf") + 1]])
            video_args = ["-c:v", "libaom-av1", "-pix_fmt", "yuv420p", "-row-mt", "1",
                          "-cpu-used", "6" if settings.quality == QualityProfile.HIGH else "8", *rate_control]
        command.extend(video_args)
        if encoder != EncoderPreference.NVIDIA or settings.codec != VideoCodec.H264:
            command.extend(["-threads:v", str(thread_budget)])
    if audio != "none":
        command.extend(["-c:a", audio])
        if audio != "copy":
            bitrate = str(audio_bps) if audio_bps is not None else "128k" if settings.classic else "192k"
            command.extend(["-b:a", bitrate])
    if settings.container in (Container.MP4, Container.M4V):
        if settings.codec == VideoCodec.HEVC and not copy_video:
            command.extend(["-tag:v", "hvc1"])
        command.extend(["-movflags", "+faststart"])
    command.extend(
        [
            "-progress",
            "pipe:1",
            "-nostats",
            "-f",
            MUXERS[settings.container],
            str(output),
        ]
    )
    return command


def build_scale_filter(settings: EncodeSettings, metadata: VideoMetadata | None = None) -> str:
    target = oriented_resolution_bounds(settings.resolution, metadata)
    if settings.resolution == ResolutionMode.SOURCE or target is None:
        return "scale=trunc(iw/2)*2:trunc(ih/2)*2"

    max_width, max_height = target
    if settings.no_upscale:
        width = f"min(iw\\,{max_width})"
        height = f"min(ih\\,{max_height})"
    else:
        width = str(max_width)
        height = str(max_height)
    return (
        f"scale=w='{width}':h='{height}':"
        "force_original_aspect_ratio=decrease:force_divisible_by=2"
    )


def _video_encoder_args(
    encoder: EncoderPreference,
    quality: QualityProfile,
    *,
    codec: VideoCodec = VideoCodec.H264,
    classic: bool = False,
    classic_fallback: bool = False,
    video_bps: int | None = None,
    thread_budget: int = 4,
) -> list[str]:
    if codec != VideoCodec.H264:
        return _software_video_args(codec, quality, video_bps, thread_budget)
    if encoder == EncoderPreference.NVIDIA:
        if classic and video_bps is None:
            qp = _classic_quantizer(quality)
            return [
                "-c:v", "h264_nvenc", "-preset", "p4", "-rc", "constqp", "-qp", qp,
                "-profile:v", "high", "-pix_fmt", "yuv420p",
            ]
        quality_map = {
            QualityProfile.HIGH: ("p6", "19"),
            QualityProfile.BALANCED: ("p5", "23"),
            QualityProfile.SMALL: ("p4", "28"),
        }
        preset, cq = quality_map[quality]
        rate = ["-cq", cq, "-b:v", "0"] if video_bps is None else ["-b:v", str(video_bps)]
        return ["-c:v", "h264_nvenc", "-preset", preset, "-tune", "hq", "-rc", "vbr",
                *rate, "-profile:v", "high", "-pix_fmt", "yuv420p"]

    quality_map = {
        QualityProfile.HIGH: ("medium", "18"),
        QualityProfile.BALANCED: ("medium", "22"),
        QualityProfile.SMALL: ("fast", "27"),
    }
    preset, crf = quality_map[quality]
    if classic:
        preset = "fast" if classic_fallback else "medium"
        crf = _classic_quantizer(quality)
    rate = ["-crf", crf] if video_bps is None else ["-b:v", str(video_bps)]
    return ["-c:v", "libx264", "-preset", preset, *rate, "-profile:v", "high", "-pix_fmt", "yuv420p"]


def _software_video_args(
    codec: VideoCodec, quality: QualityProfile, video_bps: int | None, thread_budget: int,
) -> list[str]:
    args = ["-c:v", video_encoder_name(codec)]
    if codec == VideoCodec.FFV1:
        # FFV1 is lossless; rate control would be misleading, and forcing 8-bit
        # would discard precision even when the input pixel format is supported.
        return args
    args.extend(["-pix_fmt", "yuv420p"])
    high, balanced, small = QualityProfile.HIGH, QualityProfile.BALANCED, QualityProfile.SMALL
    if codec == VideoCodec.HEVC:
        args.extend(["-preset", "medium" if quality != small else "fast",
                     "-x265-params", f"pools={min(4, thread_budget)}:log-level=error"])
        quality_args = ["-crf", {high: "20", balanced: "25", small: "30"}[quality]]
    elif codec == VideoCodec.AV1:
        args.extend(["-preset", {high: "6", balanced: "8", small: "9"}[quality],
                     "-svtav1-params", f"lp={min(4, thread_budget)}"])
        quality_args = ["-crf", {high: "23", balanced: "31", small: "37"}[quality]]
    elif codec in (VideoCodec.VP9, VideoCodec.VP8):
        args.extend(["-deadline", "good", "-cpu-used", {high: "2", balanced: "4", small: "5"}[quality]])
        if codec == VideoCodec.VP9:
            quality_args = ["-crf", {high: "22", balanced: "31", small: "37"}[quality], "-b:v", "0"]
        else:
            # VP8's constrained-quality mode requires a nonzero bitrate ceiling.
            quality_args = ["-crf", {high: "10", balanced: "18", small: "28"}[quality], "-b:v", "8M"]
    elif codec == VideoCodec.THEORA:
        quality_args = ["-q:v", {high: "9", balanced: "7", small: "5"}[quality]]
    else:
        quality_args = ["-q:v", {high: "2", balanced: "5", small: "8"}[quality]]
    return args + (quality_args if video_bps is None else ["-b:v", str(video_bps)])


def _classic_quantizer(quality: QualityProfile) -> str:
    return {
        QualityProfile.HIGH: "18",
        QualityProfile.BALANCED: "23",
        QualityProfile.SMALL: "28",
    }[quality]


def _thread_budget() -> int:
    logical_count = os.cpu_count() or 1
    try:
        logical_count = len(psutil.Process().cpu_affinity()) or logical_count
    except (AttributeError, OSError, psutil.Error):
        pass
    # Leave capacity for the desktop and bound codec memory on large machines.
    return max(1, min(16, logical_count - 1))

