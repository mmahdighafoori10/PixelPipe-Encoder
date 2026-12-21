import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from pixelpipe import media
from pixelpipe.commands import audio_encoder, build_ffmpeg_command, detect_capabilities, video_encoder_name
from pixelpipe.media import discover_media, probe_media, validate_encoded_media
from pixelpipe.models import AudioMode, Container, EncodeSettings, EncoderPreference, ResolutionMode, VIDEO_FORMATS, VideoCodec


@pytest.fixture(scope="module")
def ffmpeg_tools() -> tuple[Path, Path, frozenset[str]]:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe were not found on PATH")
    ffmpeg_path = Path(ffmpeg)
    return ffmpeg_path, Path(ffprobe), detect_capabilities(ffmpeg_path).encoders


def _run(*command: str) -> str:
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.fixture(scope="module")
def reference_clip(ffmpeg_tools, tmp_path_factory: pytest.TempPathFactory):
    ffmpeg, ffprobe, encoders = ffmpeg_tools
    if "libx264" not in encoders:
        pytest.skip("libx264 was not found")
    source = tmp_path_factory.mktemp("formats") / "source.mp4"
    _run(
        str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
        "testsrc2=size=128x96:rate=25", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
        "-t", "0.64", "-c:v", "libx264", "-c:a", "aac", str(source),
    )
    metadata = probe_media(ffprobe, source)
    assert metadata.video_bitrate > 0
    assert metadata.audio_bitrate > 0
    assert metadata.size_bytes == source.stat().st_size
    return source, metadata


@pytest.mark.parametrize(
    ("container", "codec"),
    [(container, codec) for container, codecs in VIDEO_FORMATS.items() for codec in codecs],
)
def test_real_output_formats(ffmpeg_tools, reference_clip, tmp_path: Path, container: Container, codec: VideoCodec):
    ffmpeg, ffprobe, encoders = ffmpeg_tools
    aom = codec == VideoCodec.AV1 and "libsvtav1" not in encoders and "libaom-av1" in encoders
    if (video_encoder_name(codec) not in encoders and not aom) or (container == Container.WEBM and "libopus" not in encoders):
        pytest.skip("This FFmpeg build lacks the required encoders")
    source, metadata = reference_clip
    output = tmp_path / f"clip.{container.value}.partial"
    settings = EncodeSettings(container=container, codec=codec)
    command = build_ffmpeg_command(ffmpeg, source, output, metadata, settings, EncoderPreference.CPU, use_aom=aom)
    _run(*command)
    encoded = probe_media(ffprobe, output)
    assert validate_encoded_media(metadata, encoded, settings) == []
    assert encoded.audio_codec == ("opus" if container == Container.WEBM else "aac")
    if container in (Container.WEBM, Container.MKV):
        alternate = Container.MKV if container == Container.WEBM else Container.WEBM
        assert any("output, got" in error for error in validate_encoded_media(
            metadata, encoded, replace(settings, container=alternate),
        ))


@pytest.mark.parametrize("codec", list(VideoCodec))
def test_real_target_bitrate_or_lossless_muted(ffmpeg_tools, reference_clip, tmp_path: Path, codec: VideoCodec):
    ffmpeg, ffprobe, encoders = ffmpeg_tools
    aom = codec == VideoCodec.AV1 and "libsvtav1" not in encoders and "libaom-av1" in encoders
    if video_encoder_name(codec) not in encoders and not aom:
        pytest.skip("This FFmpeg build lacks the required encoder")
    source, metadata = reference_clip
    output = tmp_path / "clip.mkv.partial"
    settings = EncodeSettings(container=Container.MKV, codec=codec, audio=AudioMode.REMOVE)
    command = build_ffmpeg_command(ffmpeg, source, output, metadata, settings, EncoderPreference.CPU,
                                   video_bps=300_000, use_aom=aom)
    assert "-an" in command
    assert "-c:a" not in command
    if codec == VideoCodec.FFV1:
        assert "-b:v" not in command
    else:
        assert command[command.index("-b:v") + 1] == "300000"
        assert "-crf" not in command and "-q:v" not in command
    _run(*command)
    encoded = probe_media(ffprobe, output)
    assert validate_encoded_media(metadata, encoded, settings) == []
    assert not encoded.has_audio


def test_webm_audio_keep_transcodes_only_incompatible_tracks(ffmpeg_tools, reference_clip, tmp_path: Path):
    ffmpeg, ffprobe, encoders = ffmpeg_tools
    if not {"libvpx-vp9", "libopus"}.issubset(encoders):
        pytest.skip("This FFmpeg build lacks VP9 or Opus")
    source, metadata = reference_clip
    settings = EncodeSettings(container=Container.WEBM, codec=VideoCodec.VP9)
    output = tmp_path / "clip.webm.partial"
    assert audio_encoder(metadata, settings) == "libopus"
    command = build_ffmpeg_command(
        ffmpeg, source, output, metadata, settings, EncoderPreference.CPU, audio_bps=64_000,
    )
    assert command[command.index("-b:a") + 1] == "64000"
    _run(*command)
    encoded = probe_media(ffprobe, output)
    assert audio_encoder(encoded, settings) == "copy"
    assert audio_encoder(replace(metadata, audio_codec="flac"), EncodeSettings(container=Container.MKV)) == "copy"
    assert "-b:a" not in build_ffmpeg_command(
        ffmpeg, output, tmp_path / "second.webm.partial", encoded, settings, EncoderPreference.CPU, audio_bps=64_000,
    )


def test_real_audio_conversion_preserves_copied_h264_packets(ffmpeg_tools, reference_clip, tmp_path: Path):
    ffmpeg, ffprobe, _ = ffmpeg_tools
    source, metadata = reference_clip
    output = tmp_path / "copied.mp4.partial"
    settings = EncodeSettings(audio=AudioMode.AAC)
    command = build_ffmpeg_command(
        ffmpeg, source, output, metadata, settings, EncoderPreference.CPU, audio_bps=96_000, copy_video=True,
    )
    assert command[command.index("-c:v") + 1] == "copy"
    assert command[command.index("-b:a") + 1] == "96000"
    assert not {"-vf", "-fps_mode:v", "-r:v", "-pix_fmt", "-b:v"}.intersection(command)
    _run(*command)
    assert validate_encoded_media(metadata, probe_media(ffprobe, output), settings) == []

    def video_hash(path: Path) -> str:
        return _run(str(ffmpeg), "-v", "error", "-i", str(path), "-map", "0:V:0", "-c", "copy",
                    "-f", "streamhash", "-").strip()

    assert video_hash(source) == video_hash(output)


def test_real_rotated_portrait_uses_portrait_bounds(ffmpeg_tools, tmp_path: Path):
    ffmpeg, ffprobe, encoders = ffmpeg_tools
    if "libx264" not in encoders:
        pytest.skip("libx264 was not found")
    source = tmp_path / "landscape.mp4"
    rotated = tmp_path / "portrait.mp4"
    output = tmp_path / "output.mp4.partial"
    _run(str(ffmpeg), "-v", "error", "-f", "lavfi", "-i", "color=size=1024x544:rate=25",
         "-t", "0.24", "-c:v", "libx264", str(source))
    _run(str(ffmpeg), "-v", "error", "-display_rotation", "90", "-i", str(source), "-c", "copy", str(rotated))
    metadata = probe_media(ffprobe, rotated)
    settings = EncodeSettings(resolution=ResolutionMode.HD_720)
    assert (metadata.display_width, metadata.display_height) == (544, 1024)
    _run(*build_ffmpeg_command(ffmpeg, rotated, output, metadata, settings, EncoderPreference.CPU))
    encoded = probe_media(ffprobe, output)
    assert (encoded.display_width, encoded.display_height) == (544, 1024)
    assert validate_encoded_media(metadata, encoded, settings) == []


def test_probe_skips_attached_cover_and_parses_stream_statistics(monkeypatch, tmp_path: Path):
    payload = {
        "streams": [
            {"codec_type": "video", "codec_name": "mjpeg", "disposition": {"attached_pic": 1}},
            {"codec_type": "video", "codec_name": "h264", "width": 640, "height": 480,
             "tags": {"BPS-eng": "250000"}},
            {"codec_type": "audio", "codec_name": "aac", "bit_rate": "80000"},
        ],
        "format": {"duration": "10", "size": "421000", "format_name": "matroska,webm"},
    }
    monkeypatch.setattr(media.subprocess, "run", lambda *_args, **_kw: subprocess.CompletedProcess(
        args=[], returncode=0, stdout=json.dumps(payload),
    ))
    source = tmp_path / "test.mkv"
    metadata = probe_media(Path("ffprobe"), source)
    assert (metadata.video_codec, metadata.width) == ("h264", 640)
    assert (metadata.video_bitrate, metadata.audio_bitrate, metadata.size_bytes) == (250000, 80000, 421000)
    command = build_ffmpeg_command(Path("ffmpeg"), source, Path("clip.mp4"), metadata, EncodeSettings(), EncoderPreference.CPU)
    assert command[command.index("-map") + 1] == "0:V:0"
    with pytest.raises(ValueError, match="not supported"):
        build_ffmpeg_command(
            Path("ffmpeg"), source, Path("clip.webm"), metadata, EncodeSettings(container=Container.WEBM),
            EncoderPreference.CPU,
        )


def test_discovery_recognizes_more_video_filetypes(tmp_path: Path):
    accepted = {tmp_path / name for name in ("A.MXF", "B.3g2", "C.dv", "D.wtv", "E.qt", "F.m2t")}
    for path in (*accepted, tmp_path / "audio.mka", tmp_path / "clip_encoded.mxf"):
        path.touch()
    assert set(discover_media([tmp_path])) == accepted
