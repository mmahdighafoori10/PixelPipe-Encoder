"""PixelPipe's opt-in local MCP controls."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from .mcp_server import LocalAgentServer
from .models import Container, JobStatus, VIDEO_FORMATS, VideoCodec
from .batch import file_size
from .paths import project_root

if TYPE_CHECKING:
    from .ui import MainWindow


class AgentDrawer(QFrame):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window.centralWidget())
        self.window = window
        self.server = LocalAgentServer(self.handle_tool, self)
        self.bridge = QSettings("PixelPipe", "CodexBridge") if getattr(sys, "frozen", False) else None
        self._pending_run: tuple | None = None
        self._agent_thread = None
        self.setObjectName("surface")
        self.setAccessibleName("Agent and MCP Hub")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        title = QLabel("Agent & MCP Hub")
        title.setObjectName("sectionTitle")
        header.addWidget(title, 1)
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.toggle)
        header.addWidget(close_button)
        layout.addLayout(header)

        self.enable_button = QPushButton("Enable MCP")
        self.enable_button.clicked.connect(self.toggle_server)
        layout.addWidget(self.enable_button)
        self.transport_label = QLabel("Local stdio · Off")
        layout.addWidget(self.transport_label)
        self.copy_button = QPushButton("Copy MCP Config JSON")
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self.copy_config)
        layout.addWidget(self.copy_button)
        instructions = QLabel(
            "The local Codex bridge follows the last enabled window. Other clients can use "
            "Copy MCP Config JSON again after a restart."
        )
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        self.auto_start = QCheckBox("Auto-start agent requests")
        self.auto_start.setToolTip("Allow a connected agent to start the current queue without asking each time.")
        layout.addWidget(self.auto_start)

        self.approval = QLabel()
        self.approval.setWordWrap(True)
        layout.addWidget(self.approval)
        approval_controls = QHBoxLayout()
        self.approve_button = QPushButton("Approve & Run")
        self.approve_button.clicked.connect(self.approve)
        approval_controls.addWidget(self.approve_button)
        self.reject_button = QPushButton("Reject")
        self.reject_button.clicked.connect(self.reject)
        approval_controls.addWidget(self.reject_button)
        layout.addLayout(approval_controls)
        self.clear_pending()

        layout.addWidget(QLabel("Agent activity"))
        self.activity = QPlainTextEdit()
        self.activity.setAccessibleName("Recent agent activity")
        self.activity.setReadOnly(True)
        self.activity.setMaximumBlockCount(100)
        layout.addWidget(self.activity, 1)
        self.hide()
        window.centralWidget().installEventFilter(self)
        window.hero.mcp_button.clicked.connect(self.toggle)
        self._shortcut = QShortcut(QKeySequence("Ctrl+M"), window, activated=self.toggle)

    def eventFilter(self, watched: object, event: QEvent) -> bool:
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._place()
        return super().eventFilter(watched, event)

    def _place(self) -> None:
        parent = self.parentWidget()
        width = min(388, parent.width() - 24)
        self.setGeometry(parent.width() - width - 18, self.window.hero.height() + 24, width,
                         parent.height() - self.window.hero.height() - 110)

    def toggle(self) -> None:
        if self.isHidden():
            self._place()
            self.show()
            self.raise_()
            self.enable_button.setFocus()
        else:
            self.hide()
            self.window.hero.mcp_button.setFocus()

    def log(self, message: str) -> None:
        self.activity.appendPlainText(f"{datetime.now():%H:%M:%S}  {message}")

    def toggle_server(self) -> None:
        if self.server.endpoint:
            self.stop()
            self.log("MCP disabled.")
            return
        try:
            self.server.start()
        except OSError as exc:
            self.log(f"Could not enable MCP: {exc}")
            self.transport_label.setText("Local stdio · Could not start")
            return
        self.window.hero.mcp_button.setText("MCP: Ready")
        if self.bridge is not None:
            self.bridge.setValue("endpoint", self.server.endpoint)
            self.bridge.sync()
        self.enable_button.setText("Disable MCP")
        self.copy_button.setEnabled(True)
        self.transport_label.setText("Local stdio · Ready")
        self.log("MCP enabled.")

    def stop(self) -> None:
        if self.bridge is not None and self.server.endpoint:
            self.bridge.sync()
            if self.bridge.value("endpoint") == self.server.endpoint:
                self.bridge.remove("endpoint")
                self.bridge.sync()
        self.server.stop()
        self.clear_pending()
        self.auto_start.setChecked(False)
        self.window.hero.mcp_button.setText("MCP: Off")
        self.enable_button.setText("Enable MCP")
        self.copy_button.setEnabled(False)
        self.transport_label.setText("Local stdio · Off")

    def copy_config(self) -> None:
        if not self.server.endpoint:
            return
        executable = Path(sys.executable)
        args = ["--socket", self.server.endpoint]
        if getattr(sys, "frozen", False):
            executable = executable.with_name("PixelPipeMCP.exe" if sys.platform == "win32" else "PixelPipeMCP")
            if not executable.is_file():
                self.log("MCP helper is missing. Reinstall PixelPipe or extract the full portable ZIP.")
                return
        else:
            script = project_root() / "run_pixelpipe_mcp.py"
            if script.is_file():
                args.insert(0, str(script))
            else:
                args[:0] = ["-m", "pixelpipe.mcp_server"]
            if executable.name.lower() == "pythonw.exe":
                executable = executable.with_name("python.exe")
        config = {"mcpServers": {"pixelpipe": {"command": str(executable), "args": args}}}
        QApplication.clipboard().setText(json.dumps(config, indent=2))
        self.log("Copied MCP client configuration.")

    def handle_tool(self, name: str, arguments: dict) -> dict:
        if not self.server.endpoint:
            return {"error": "MCP is disabled."}
        if name == "pipe_set_config":
            result = self._set_config(arguments)
        elif name == "pipe_add_files":
            result = self._add_files(arguments)
        elif arguments:
            result = {"error": "This tool takes no arguments."}
        elif name == "pipe_get_status":
            return self._status()
        elif name == "pipe_start_queue":
            result = self._request_run()
        elif name == "pipe_cancel_queue":
            result = self._cancel()
        else:
            result = {"error": "Unknown tool."}
        self.log(f"{name} · {result.get('error', result.get('message', 'Accepted'))}")
        return result

    def _status(self) -> dict:
        return {
            "window": self.window.windowTitle(),
            "format": self.window.settings_panel.container_combo.currentData(),
            "codec": self.window.settings_panel.codec_combo.currentData(),
            "size_guard": self.window.settings_panel.guard_check.isChecked(),
            "target_reduction": max(0, self.window.settings_panel.target_combo.currentData()),
            "audio": self.window.settings_panel.audio_combo.currentData(),
            "ffmpeg_ready": self.window.installation is not None,
            "encoding": self.window._queue_busy,
            "approval_pending": self._pending_run is not None,
            "overall_progress": self.window.overall_progress.value(),
            "jobs": [
                {
                    "path": str(job.source),
                    "status": "Ready" if job.status == JobStatus.PENDING and job.metadata
                    and not self.window._queue_busy else job.status.value,
                    "progress": job.progress,
                    "message": job.message,
                    "agent_added": job.agent_added,
                    "input_bytes": self.window._input_sizes.get(job.source),
                    "output_bytes": file_size(job.output) if job.status == JobStatus.DONE else None,
                    "video_bps": getattr(job.metadata, "video_bitrate", 0),
                    "audio_bps": getattr(job.metadata, "audio_bitrate", 0),
                    "attempts": job.attempts,
                    "plan": job.plan_note,
                    "output": str(job.output) if job.output and job.status == JobStatus.DONE else None,
                }
                for job in self.window.jobs
            ],
        }

    def _add_files(self, arguments: dict) -> dict:
        paths = arguments.get("paths")
        if set(arguments) != {"paths"} or not isinstance(paths, list) or not 1 <= len(paths) <= 100:
            return {"error": "Provide between 1 and 100 paths."}
        if any(not isinstance(path, str) or "\0" in path or not Path(path).is_absolute()
               or path.startswith(("\\\\", "//")) for path in paths):
            return {"error": "Use absolute local paths to files or folders."}
        if self.window._queue_busy:
            return {"error": "The queue is running. Add files after it stops."}
        if not self.window.installation:
            return {"error": "Set up FFmpeg before adding files."}
        if self.window._probe_thread and self.window._probe_thread.isRunning():
            return {"error": "Wait for analysis to finish before adding files."}
        try:
            added = self.window.add_paths(paths, agent=True)
        except (OSError, ValueError) as exc:
            return {"error": str(exc)}
        return {"added": added, "message": f"Added {added} file(s)."}

    def _set_config(self, arguments: dict) -> dict:
        if self.window._queue_busy:
            return {"error": "Change settings after the queue stops."}
        panel = self.window.settings_panel
        combos = {
            "resolution": panel.resolution_combo,
            "quality": panel.quality_combo,
            "audio": panel.audio_combo,
            "encoder": panel.encoder_combo,
        }
        if set(arguments) - {*combos, "fps", "format", "codec", "target_reduction", "audio_kbps"} or not arguments:
            return {"error": "Provide one or more known encoding options."}
        try:
            fmt = Container(arguments.get("format", panel.container_combo.currentData()))
            codec = arguments.get("codec", panel.codec_combo.currentData())
            if codec != "copy" and VideoCodec(codec) not in VIDEO_FORMATS[fmt]:
                raise ValueError
        except (ValueError, TypeError):
            return {"error": "Select a compatible format and codec together."}
        for key, combo in (("target_reduction", panel.target_combo), ("audio_kbps", panel.audio_rate)):
            if key in arguments and (type(arguments[key]) is not int or combo.findData(arguments[key]) < 0):
                return {"error": f"Invalid {key}."}
        if codec in ("copy", "ffv1") and arguments.get("target_reduction", 0) > 0:
            return {"error": "Copy and lossless video cannot use a size target."}
        if codec == "copy" and (arguments.get("fps", "source") != "source"
                                or arguments.get("resolution", "source") != "source"):
            return {"error": "Copy requires source timing and resolution."}
        if codec != "h264" and arguments.get("encoder") == "nvidia":
            return {"error": "NVENC is available for H.264 only."}
        if "audio_kbps" in arguments and arguments.get("audio", panel.audio_combo.currentData()) != "aac":
            return {"error": "Choose audio conversion with audio='aac' to set a bitrate."}
        changes = []
        for key, combo in combos.items():
            if key not in arguments:
                continue
            value = arguments[key]
            index = combo.findData(value) if isinstance(value, str) else -1
            if index < 0:
                return {"error": f"Unsupported {key} value on this system."}
            changes.append((combo, index))
        if "fps" in arguments:
            fps = arguments["fps"]
            if fps != "source" and not (type(fps) in (float, int) and 1 <= fps <= 240):
                return {"error": "Set fps to 'source' or a number between 1 and 240."}
        panel.container_combo.setCurrentIndex(panel.container_combo.findData(fmt.value))
        panel.codec_combo.setCurrentIndex(panel.codec_combo.findData(codec))
        if "target_reduction" in arguments:
            panel.target_combo.setCurrentIndex(panel.target_combo.findData(arguments["target_reduction"]))
        if "audio_kbps" in arguments:
            panel.audio_rate.setCurrentIndex(panel.audio_rate.findData(arguments["audio_kbps"]))
        if "fps" in arguments:
            if fps == "source":
                changes.append((panel.fps_combo, 0))
            else:
                index = panel.fps_combo.findData(float(fps))
                if index >= 0:
                    changes.append((panel.fps_combo, index))
                else:
                    panel.fps_combo.setEditText(str(fps))
        for combo, index in changes:
            combo.setCurrentIndex(index)
            if combo is panel.fps_combo:
                combo.setEditText(combo.itemText(index))
        return {"message": "Updated: " + json.dumps(arguments, ensure_ascii=False)}

    def _snapshot(self) -> tuple:
        if self.window._queue_busy or not self.window.installation:
            raise ValueError("The queue is busy or FFmpeg is unavailable.")
        if self.window._probe_thread and self.window._probe_thread.isRunning():
            raise ValueError("Wait for file analysis before starting.")
        jobs = tuple((id(job), job.source, job.agent_added) for _, job in self.window.eligible_jobs())
        if not jobs:
            raise ValueError("Add at least one ready video.")
        settings = self.window.settings_panel.collect()
        if settings.move_originals:
            raise ValueError("Turn off Move originals before an agent run, or start the queue manually.")
        return jobs, settings

    def _request_run(self) -> dict:
        try:
            snapshot = self._snapshot()
        except ValueError as exc:
            return {"error": str(exc)}
        if self._pending_run is not None:
            return {"status": "awaiting_approval", "message": "An approval request is already open."}
        if self.auto_start.isChecked():
            return self._start()
        self._pending_run = snapshot
        jobs, settings = snapshot
        self.approval.setText(
            f"Start {len(jobs)} file(s)? Review the queue and output settings before approving.\n"
            f"{settings.container.value} / {'copy' if settings.copy_video else settings.codec.value} · "
            f"{settings.resolution.value} · {settings.quality.value} · audio: {settings.audio.value}"
            + (f" · {settings.target_reduction}% smaller" if settings.target_reduction else "")
        )
        self.approval.show()
        self.approve_button.show()
        self.reject_button.show()
        if self.isHidden():
            self._place()
            self.show()
            self.raise_()
        return {"status": "awaiting_approval", "message": "Waiting for approval in PixelPipe."}

    def _start(self) -> dict:
        if self.window.start_encoding(agent=True):
            self._agent_thread = self.window._encoder_thread
            return {"status": "started", "message": "Encoding started."}
        return {"error": self.window.statusBar().currentMessage() or "Encoding could not start."}

    def approve(self) -> None:
        if self._pending_run is None or not self.server.endpoint:
            return
        requested = self._pending_run
        self.clear_pending()
        try:
            if requested != self._snapshot():
                raise ValueError("The queue or settings changed. Ask the agent to request approval again.")
        except ValueError as exc:
            self.log(str(exc))
            return
        result = self._start()
        self.log(result.get("message") or result["error"])

    def clear_pending(self) -> None:
        self._pending_run = None
        self.approval.hide()
        self.approve_button.hide()
        self.reject_button.hide()

    def reject(self) -> None:
        self.clear_pending()
        self.log("Start request rejected.")

    def _cancel(self) -> dict:
        if self._pending_run is not None:
            self.clear_pending()
            return {"message": "Approval request withdrawn."}
        if not self.window._queue_busy or not self.window._encoder_thread:
            return {"error": "No encoding is running."}
        if self.window._encoder_thread is not self._agent_thread:
            return {"error": "Use Cancel in PixelPipe to stop a manually started queue."}
        self.window._encoder_thread.request_cancel()
        return {"message": "Cancellation requested."}
