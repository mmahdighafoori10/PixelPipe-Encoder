"""Source-aware rate budgeting. The byte limit is enforced after muxing, not guessed."""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite

from .commands import audio_encoder
from .media import oriented_resolution_bounds
from .models import EncodeSettings, QualityProfile, ResolutionMode, VIDEO_FORMATS, VideoCodec, VideoMetadata


@dataclass(frozen=True)
class SizePlan:
    source_size: int
    limit: int | None
    estimate: int | None
    video_rate: int
    audio_rate: int
    output_audio: int
    video_budget: int | None
    retry_budget: int | None
    lean: bool
    note: str
    keep_reason: str = ""

    def allows(self, size: int) -> bool:
        return size > 0 and (self.limit is None or size <= self.limit)


def resolve_settings(meta: VideoMetadata, settings: EncodeSettings) -> EncodeSettings:
    if settings.copy_video:
        if settings.frame_rate or settings.resolution != ResolutionMode.SOURCE or settings.target_reduction:
            raise ValueError("Video copy requires source resolution, source timing and no size target.")
        try:
            codec = VideoCodec(meta.video_codec)
        except ValueError:
            raise ValueError(f"Cannot copy {meta.video_codec} here. Select a video encoder.") from None
        settings = replace(settings, codec=codec, classic=False)
    if settings.codec not in VIDEO_FORMATS[settings.container]:
        raise ValueError(f"{settings.codec.value} is incompatible with {settings.container.value.upper()}.")
    if settings.codec == VideoCodec.FFV1 and settings.target_reduction:
        raise ValueError("FFV1 is lossless and has no target size. Select another codec.")
    if not 0 <= settings.target_reduction <= 90:
        raise ValueError("Choose a reduction between 0 and 90 percent.")
    return settings


def plan_size(meta: VideoMetadata, settings: EncodeSettings, size: int) -> SizePlan:
    settings = resolve_settings(meta, settings)
    seconds = meta.duration_seconds
    duration_known = isfinite(seconds) and seconds > 0
    total_rate = int(size * 8 / seconds) if size and duration_known else 0
    audio_in = 0
    if meta.has_audio:
        audio_in = meta.audio_bitrate or (max(0, total_rate - meta.video_bitrate) if meta.video_bitrate
                                          else min(128000, total_rate // 3)) or 128000
    video_in = meta.video_bitrate or max(0, total_rate - audio_in)
    sound = audio_encoder(meta, settings)
    audio_out = (0 if sound == "none" else audio_in if sound == "copy"
                 else (settings.audio_kbps or (128 if settings.classic else 192)) * 1000)
    fps = meta.fps if isfinite(meta.fps) and meta.fps > 0 else 25
    pixels = max(1, meta.width * meta.height)
    density = video_in / (fps * pixels)
    lean = bool(0 < density < (0.023 if meta.video_codec in {"av1", "hevc", "vp9"} else 0.035))
    bounds = oriented_resolution_bounds(settings.resolution, meta)
    scale = 1.0
    if bounds and min(meta.width, meta.height) > 0:
        scale = min(bounds[0] / meta.display_width, bounds[1] / meta.display_height)
        if settings.no_upscale:
            scale = min(1.0, scale)
    target = settings.target_reduction
    limit = (size * (100 - target) // 100 if target else size - 1 if settings.never_increase else None)
    # Reserve room for sample tables and muxing. Always check actual bytes later.
    overhead = max(2048, int(seconds * (40 + 0.65 * fps))) if duration_known else 0

    def budget(cap: int) -> int:
        return int(max(0, cap - overhead) * 8 / seconds) - audio_out if duration_known else 0

    rate = retry = estimate = None
    kept = ""
    unchanged = (meta.video_codec == settings.codec.value and scale == 1
                 and not settings.frame_rate and sound in {"none", "copy"}
                 and not (sound == "none" and meta.has_audio)
                 and meta.path.suffix.lower() == "." + settings.container.value)
    if target:
        estimate = limit
        if not duration_known or size <= 0:
            kept = "Duration or source size unavailable. Cannot calculate a size target."
        elif budget(limit) < 24000:
            kept = "Target leaves too few bits for video. Lower the target or reduce audio bitrate."
        else:
            rate = int(budget(limit) * 0.975)
    elif settings.copy_video:
        if duration_known and video_in:
            estimate = int((video_in + audio_out) * seconds / 8) + overhead
    elif settings.codec != VideoCodec.FFV1 and duration_known and video_in:
        if settings.smart and settings.never_increase and not settings.classic and lean and seconds >= 5:
            if unchanged and settings.quality != QualityProfile.SMALL:
                kept = "Already compact. Choose a size target or a different codec to compress further."
            elif settings.codec == VideoCodec.H264 and meta.video_codec == "h264" and scale <= 1:
                factor = {QualityProfile.HIGH: 0.96, QualityProfile.BALANCED: 0.90,
                          QualityProfile.SMALL: 0.81}[settings.quality]
                cap = budget(size)
                if cap >= 24000:
                    rate = max(24000, int(min(cap, video_in) * factor * scale ** 0.55))
        # Quality-mode estimate is a heuristic, not a byte ceiling.
        bpp = {QualityProfile.HIGH: 0.100, QualityProfile.BALANCED: 0.060,
               QualityProfile.SMALL: 0.036}[settings.quality]
        efficiency = {VideoCodec.HEVC: 0.72, VideoCodec.AV1: 0.60, VideoCodec.VP9: 0.80,
                      VideoCodec.MPEG2: 2.5, VideoCodec.MPEG4: 1.7}.get(settings.codec, 1)
        typical = bpp * efficiency * pixels * scale ** 2 * (settings.frame_rate or fps)
        if settings.codec == VideoCodec.AV1 and settings.av1_crf:
            typical *= 2 ** ((31 - settings.av1_crf) / 5)
        predicted = rate or int((typical * video_in) ** 0.5 * scale ** 0.5)
        estimate = int((predicted + audio_out) * seconds / 8) + overhead
    if (limit is not None and (settings.smart or target) and not settings.copy_video
            and settings.codec != VideoCodec.FFV1 and duration_known):
        reduced = int(min(budget(limit), rate or video_in or budget(limit)) * 0.88)
        if reduced >= 24000:
            retry = reduced
    note = f"Video {video_in // 1000} kb/s · audio {audio_in // 1000} kb/s"
    if lean:
        note += " · already compact"
    if target:
        note += f" · goal: {target}% smaller"
    if settings.av1_crf and not target:
        note += f" · AV1 CRF {settings.av1_crf}"
    if rate:
        note += f" · video budget {rate // 1000} kb/s"
    return SizePlan(size, limit, estimate, video_in, audio_in, audio_out, rate, retry, lean, note, kept)
