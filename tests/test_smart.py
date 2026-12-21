from dataclasses import replace
from pathlib import Path

import pytest

from pixelpipe import workers
from pixelpipe.batch import previous_output
from pixelpipe.dependencies import FFmpegInstallation
from pixelpipe.models import (
    AudioMode, Container, EncodeJob, EncodeSettings, EncoderPreference, JobStatus, QualityProfile,
    ResolutionMode, VideoCodec, VideoMetadata,
)
from pixelpipe.smart import plan_size


def teaser(path):
    return VideoMetadata(path, 1918, 1080, 145.0, 25.0, "25", "h264", "yuv420p",
                         "aac", True, format_name="mp4", video_bitrate=376197, audio_bitrate=159725,
                         size_bytes=9829739)


def test_tiny_low_rate_source_kept_unless_user_requests_a_transform():
    m = teaser(Path("a.mp4"))
    default = EncodeSettings()
    plan = plan_size(m, default, m.size_bytes)
    assert plan.lean and plan.keep_reason and not plan.allows(m.size_bytes)
    assert plan.allows(m.size_bytes - 1)
    for change in (dict(resolution=ResolutionMode.HD_720), dict(audio=AudioMode.REMOVE),
                   dict(quality=QualityProfile.SMALL), dict(target_reduction=20),
                   dict(codec=VideoCodec.AV1), dict(container=Container.MKV), dict(frame_rate=24)):
        assert not plan_size(m, replace(default, **change), m.size_bytes).keep_reason
    scaled = plan_size(m, replace(default, resolution=ResolutionMode.HD_720,
                                  quality=QualityProfile.SMALL), m.size_bytes)
    assert 220000 < scaled.video_budget < 265000
    assert scaled.estimate < m.size_bytes
    assert scaled.estimate != m.size_bytes * 0.35


@pytest.mark.parametrize("target", [10, 15, 20, 25, 30, 40, 50, 60])
def test_size_includes_copied_audio_and_container_overhead(target):
    m = teaser(Path("a.mp4"))
    settings = EncodeSettings(target_reduction=target)
    p = plan_size(m, settings, m.size_bytes)
    muted = plan_size(m, replace(settings, audio=AudioMode.REMOVE), m.size_bytes)
    assert p.limit == m.size_bytes * (100 - target) // 100
    assert p.output_audio == m.audio_bitrate
    assert 0 < p.video_budget < muted.video_budget
    assert (p.output_audio + p.video_budget) * m.duration_seconds / 8 < p.limit
    assert p.allows(p.limit) and not p.allows(p.limit + 1)


def test_unachievable_size_and_copy_mismatch_are_explicit():
    m = teaser(Path("a.mp4"))
    assert plan_size(m, EncodeSettings(target_reduction=80), m.size_bytes).keep_reason
    assert plan_size(replace(m, duration_seconds=0), EncodeSettings(target_reduction=20), m.size_bytes).keep_reason
    with pytest.raises(ValueError):
        plan_size(m, EncodeSettings(copy_video=True, container=Container.WEBM), m.size_bytes)
    with pytest.raises(ValueError):
        plan_size(m, EncodeSettings(copy_video=True, target_reduction=20), m.size_bytes)
    assert plan_size(m, EncodeSettings(copy_video=True, audio=AudioMode.AAC, audio_kbps=96),
                     m.size_bytes).output_audio == 96000


@pytest.mark.parametrize("sizes,goal,guard,expected,archive", [
    ([1000000, 1000001], 0, True, JobStatus.KEPT, False),
    ([1100000, 900000], 0, True, JobStatus.DONE, True),
    ([810000, 800001], 20, True, JobStatus.KEPT, False),
    ([810000, 800000], 20, True, JobStatus.DONE, True),
    ([1100000], 0, False, JobStatus.DONE, False),
])
def test_final_size_gate_before_publication_and_archival(monkeypatch, tmp_path, sizes, goal, guard, expected, archive):
    source = tmp_path / "short.mp4"
    source.write_bytes(bytes(1000000))
    meta = replace(teaser(source), duration_seconds=10.0, width=320, height=180,
                   size_bytes=1000000, video_bitrate=600000)
    settings = EncodeSettings(encoder=EncoderPreference.CPU, move_originals=True,
                              target_reduction=goal, never_increase=guard)
    job = EncodeJob(source, meta)
    fake = FFmpegInstallation(Path("ffmpeg"), Path("ffprobe"), "test", "test")
    thread = workers.EncoderThread(fake, [job], settings)
    commands = []

    def encode(_i, command, _d):
        assert Path(command[command.index("-i") + 1]) == source
        assert source.exists() and not (tmp_path / "short_encoded.mp4").exists()
        Path(command[-1]).write_bytes(bytes(sizes[len(commands)]))
        commands.append(command)
        return 0, ""

    monkeypatch.setattr(thread, "_run_process", encode)
    monkeypatch.setattr(workers, "probe_media", lambda *_: meta)
    thread.run()
    assert job.status == expected and job.attempts == len(sizes)
    assert not list(tmp_path.glob("*.partial"))
    assert bool(job.archived_source) == archive and source.exists() != archive
    if len(commands) > 1:
        assert "-b:v" in commands[1]
    if expected == JobStatus.KEPT:
        assert job.output is None and not list(tmp_path.glob("*encoded*"))
    else:
        assert job.output.stat().st_size == sizes[-1]


def test_format_specific_history(tmp_path):
    source = tmp_path / "sample.mov"
    webm = tmp_path / "sample_encoded.webm"
    webm.write_bytes(b"fixture")
    assert previous_output(source, None) is None
    assert previous_output(source, None, Container.WEBM) == webm
