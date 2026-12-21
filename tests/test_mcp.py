import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from pixelpipe.dependencies import FFmpegInstallation
from pixelpipe.models import EncodeJob, JobStatus
from pixelpipe.ui import MainWindow


@pytest.fixture(scope="module")
def application():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(application, monkeypatch):
    monkeypatch.setattr(MainWindow, "_initial_dependency_check", lambda self: None)
    window = MainWindow()
    monkeypatch.setattr(window.settings_panel, "save", lambda: None)
    yield window
    window.close()
    window.deleteLater()
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


def test_stdio_helper_connects_to_gui_and_tools_have_real_results(window, application, tmp_path):
    drawer = window.agent_drawer
    assert drawer.server.endpoint == ""
    drawer.toggle_server()
    drawer.copy_config()
    config = json.loads(application.clipboard().text())["mcpServers"]["pixelpipe"]
    messages = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
        {"id": 3, "method": "tools/call", "params": {"name": "pipe_get_status"}},
        {"id": 4, "method": "tools/call", "params": {"name": "pipe_start_queue"}},
    ]
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    with subprocess.Popen(
        [config["command"], *config["args"]],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=tmp_path, env=env,
    ) as helper:
        try:
            data = "".join(json.dumps({"jsonrpc": "2.0", **msg}) + "\n" for msg in messages)
            helper.stdin.write(data.encode())
            helper.stdin.close()
            deadline = time.monotonic() + 10
            while helper.poll() is None and time.monotonic() < deadline:
                application.processEvents()
                time.sleep(0.01)
            assert helper.poll() == 0
            replies = [json.loads(line) for line in helper.stdout.read().splitlines()]
            assert helper.stderr.read() == b""
        finally:
            if helper.poll() is None:
                helper.kill()
    assert [reply["id"] for reply in replies] == [1, 2, 3, 4]
    assert replies[0]["result"]["protocolVersion"] == "2025-11-25"
    assert len(replies[1]["result"]["tools"]) == 5
    assert json.loads(replies[2]["result"]["content"][0]["text"])["jobs"] == []
    assert replies[3]["result"]["isError"]


def test_agent_start_requires_approval_and_rechecks_queue(window, monkeypatch):
    drawer = window.agent_drawer
    drawer.toggle_server()
    window.installation = object()
    job = EncodeJob(source=Path("example.mp4"), metadata=object(), agent_added=True)
    window.jobs.append(job)
    calls = []
    monkeypatch.setattr(window, "start_encoding", lambda *, agent: calls.append(agent) or True)
    assert drawer.handle_tool("pipe_start_queue", {})["status"] == "awaiting_approval"
    assert calls == []
    assert drawer.handle_tool("pipe_get_status", {})["jobs"][0]["agent_added"]
    drawer.reject()
    drawer.approve()
    assert calls == []
    assert drawer.handle_tool("pipe_start_queue", {})["status"] == "awaiting_approval"
    job.source = Path("changed.mp4")
    drawer.approve()
    assert calls == []
    assert drawer.handle_tool("pipe_start_queue", {})["status"] == "awaiting_approval"
    drawer.approve()
    assert calls == [True]


def test_config_rejects_invalid_values_without_partial_changes(window):
    drawer = window.agent_drawer
    drawer.toggle_server()
    original = window.settings_panel.resolution_combo.currentData()
    invalid = drawer.handle_tool("pipe_set_config", {"resolution": "720p", "fps": True})
    assert "error" in invalid
    assert window.settings_panel.resolution_combo.currentData() == original
    assert "error" not in drawer.handle_tool("pipe_set_config", {"resolution": "720p", "fps": 37.5})
    config = window.settings_panel.collect()
    assert config.resolution.value == "720p"
    assert config.frame_rate == 37.5


def _process_until(application, predicate):
    deadline = time.monotonic() + 10
    while not predicate() and time.monotonic() < deadline:
        application.processEvents()
        time.sleep(0.01)
    application.processEvents()
    assert predicate()


def test_real_agent_video_is_labeled_and_encoded_only_after_approval(window, application, tmp_path):
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("This integration test requires ffmpeg and ffprobe on PATH.")
    window.installation = FFmpegInstallation(Path(ffmpeg), Path(ffprobe), "test", "test")
    source = tmp_path / "agent source.mp4"
    subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
         "color=size=64x64:rate=25", "-t", "1", "-c:v", "libx264", str(source)],
        check=True, timeout=10,
    )
    panel = window.settings_panel
    panel.move_originals_check.setChecked(False)
    panel.app_sounds_check.setChecked(False)
    # This 1s black frame fixture has virtually nothing left to compress.
    panel.guard_check.setChecked(False)
    panel.output_edit.clear()
    drawer = window.agent_drawer
    drawer.toggle_server()
    assert drawer.handle_tool("pipe_set_config", {"encoder": "cpu"})["message"].startswith("Updated")
    assert drawer.handle_tool("pipe_add_files", {"paths": [str(source)]})["added"] == 1
    _process_until(application, lambda: not window._probe_thread.isRunning())
    assert window.jobs[0].agent_added
    assert "[MCP]" in window.table.item(0, 0).text()
    assert drawer.handle_tool("pipe_start_queue", {})["status"] == "awaiting_approval"
    assert not window._queue_busy
    drawer.approve()
    assert window._queue_busy
    _process_until(application, lambda: not window._encoder_thread.isRunning())
    job = window.jobs[0]
    assert job.status == JobStatus.DONE
    assert job.output.is_file()
    assert source.is_file()
    assert drawer.handle_tool("pipe_get_status", {})["jobs"][0]["progress"] == 100
    status = drawer.handle_tool("pipe_get_status", {})["jobs"][0]
    assert status["input_bytes"] == source.stat().st_size
    assert status["output_bytes"] == job.output.stat().st_size


def test_mcp_format_constraints_and_no_guard_override(window):
    drawer = window.agent_drawer
    drawer.toggle_server()
    before = window.settings_panel.collect()
    for bad in ({"format": "webm", "codec": "h264"}, {"size_guard": False},
                {"format": "mkv", "codec": "copy", "fps": 30},
                {"target_reduction": 70, "audio_kbps": False}):
        assert "error" in drawer.handle_tool("pipe_set_config", bad)
        assert window.settings_panel.collect() == before
    result = drawer.handle_tool("pipe_set_config", {"format": "webm", "codec": "vp9",
                                                   "target_reduction": 20, "audio": "remove"})
    assert "error" not in result
    plan = window.settings_panel.collect()
    assert plan.never_increase and plan.target_reduction == 20
    assert plan.audio.value == "remove" and plan.codec.value == "vp9"
