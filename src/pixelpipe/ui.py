from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

from PySide6.QtCore import QFile, QItemSelection, QItemSelectionModel, QSettings, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QCloseEvent,
    QDesktopServices,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .agent_drawer import AgentDrawer
from .banner_motion import BannerMotion
from .batch import RunReport, file_size, matches_scope, previous_output, row_numbers, size_text
from .feedback import FeedbackDialog
from .dependencies import (
    FFMPEG_BUILD_URL,
    FFMPEG_GUIDE_URL,
    HOMEBREW_GUIDE_URL,
    FFmpegInstallation,
    locate_ffmpeg,
    locate_selected_ffmpeg,
)
from .interactions import QueueInteractions
from .media import SUPPORTED_EXTENSIONS, discover_media
from .models import (
    AudioMode,
    Container,
    EncodeJob,
    EncodeSettings,
    EncoderPreference,
    JobStatus,
    QualityProfile,
    ResolutionMode,
    VIDEO_FORMATS,
    VideoCodec,
    VideoMetadata,
)
from .paths import APP_NAME, logs_directory, resource_path
from .smart import plan_size
from .styles import APP_STYLE_SHEET, DARK
from .workers import DependencyInstallThread, EncoderThread, ProbeThread


STATUS_COLORS = {
    JobStatus.PENDING.value: QColor(DARK["secondary"]),
    JobStatus.ANALYZING.value: QColor(DARK["focus"]),
    JobStatus.ENCODING.value: QColor(DARK["primary"]),
    JobStatus.PAUSED.value: QColor(DARK["warning"]),
    JobStatus.VERIFYING.value: QColor(DARK["primary"]),
    "Ready": QColor(DARK["success"]),
    "Has output": QColor(DARK["warning"]),
    JobStatus.DONE.value: QColor(DARK["success"]),
    JobStatus.KEPT.value: QColor(DARK["warning"]),
    JobStatus.FAILED.value: QColor(DARK["error"]),
    JobStatus.SKIPPED.value: QColor(DARK["secondary"]),
    JobStatus.CANCELLED.value: QColor(DARK["secondary"]),
}


class HeroBanner(QFrame):
    dependency_clicked = Signal()

    def __init__(self) -> None:
        from .styles import SPACE

        super().__init__()
        self.setFixedHeight(148)
        self._background = QPixmap(str(resource_path("assets/splash.png")))
        self.motion = BannerMotion(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[3], SPACE[4], SPACE[4])
        layout.setSpacing(SPACE[1])

        top_row = QHBoxLayout()
        top_row.setSpacing(SPACE[2])
        mark = QLabel()
        mark.setPixmap(self._make_mark())
        top_row.addWidget(mark)
        wordmark = QLabel("PixelPipe")
        wordmark.setObjectName("heroBrand")
        top_row.addWidget(wordmark)
        edition = QLabel("ENCODER")
        edition.setObjectName("heroBrandDetail")
        top_row.addWidget(edition)
        top_row.addStretch()
        self._dependency_status = QLabel("Checking FFmpeg...")
        self._dependency_status.setObjectName("statusMissing")
        top_row.addWidget(self._dependency_status)
        self._dependency_button = QToolButton()
        self._dependency_button.setObjectName("heroAction")
        self._dependency_button.setText("Manage")
        self._dependency_button.setAccessibleName("Manage FFmpeg")
        self._dependency_button.setToolTip("Manage FFmpeg installation")
        self._dependency_button.clicked.connect(self.dependency_clicked)
        top_row.addWidget(self._dependency_button)
        self.quiet_button = QToolButton()
        self.quiet_button.setObjectName("heroAction")
        self.quiet_button.setText("Mute alerts")
        self.quiet_button.setCheckable(True)
        self.quiet_button.setToolTip("Toggle PixelPipe sounds without changing the video's audio")
        self.quiet_button.toggled.connect(
            lambda muted: self.quiet_button.setText("Unmute alerts" if muted else "Mute alerts"))
        top_row.addWidget(self.quiet_button)
        self.feedback_button = QToolButton()
        self.feedback_button.setObjectName("heroAction")
        self.feedback_button.setText("Sound && motion")
        self.feedback_button.setAccessibleName("Sound and motion")
        top_row.addWidget(self.feedback_button)
        help_button = QToolButton()
        help_button.setObjectName("heroAction")
        help_button.setText("Help")
        help_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        help_menu = QMenu(help_button)
        project_url = "https://github.com/mmahdighafoori10/PixelPipe-Encoder"
        help_menu.addAction("Project guide", lambda: QDesktopServices.openUrl(QUrl(project_url)))
        help_menu.addAction(
            "Contact", lambda: QDesktopServices.openUrl(QUrl(project_url + "#contact"))
        )
        help_button.setMenu(help_menu)
        top_row.addWidget(help_button)
        self.mcp_button = QToolButton()
        self.mcp_button.setObjectName("mcpButton")
        self.mcp_button.setText("MCP: Off")
        top_row.addWidget(self.mcp_button)
        layout.addLayout(top_row)

        layout.addStretch()
        self.title = QLabel("Ready for your videos")
        self.title.setObjectName("titleLabel")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.title)
        self.subtitle = QLabel("Drop videos or folders to build your queue.")
        self.subtitle.setTextFormat(Qt.TextFormat.PlainText)
        self.subtitle.setObjectName("heroSubtitle")
        self.subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.subtitle)

    @staticmethod
    def _make_mark() -> QPixmap:
        from .styles import DARK

        # A stepped P, bent like a pipe, with a square video packet on the outlet.
        pixmap = QPixmap(72, 72)
        pixmap.setDevicePixelRatio(3)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        amber, mint = QColor(DARK["primary"]), QColor(DARK["focus"])
        painter.fillRect(2, 2, 13, 4, amber)
        painter.fillRect(2, 6, 4, 16, amber)
        painter.fillRect(15, 6, 4, 5, amber)
        painter.fillRect(6, 11, 9, 4, amber)
        painter.fillRect(17, 15, 5, 5, mint)
        painter.end()
        return pixmap

    def set_dependency(self, installation: FFmpegInstallation | None) -> None:
        if installation:
            self._dependency_status.setText("FFmpeg ready")
            self._dependency_status.setObjectName("statusReady")
            self._dependency_status.setToolTip(installation.version)
        else:
            self._dependency_status.setText("FFmpeg required")
            self._dependency_status.setObjectName("statusMissing")
            self._dependency_status.setToolTip("FFmpeg and ffprobe were not found")
        self._dependency_status.style().unpolish(self._dependency_status)
        self._dependency_status.style().polish(self._dependency_status)

    def paintEvent(self, event: object) -> None:
        from .styles import DARK, RADIUS

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip_path = QPainterPath()
        radius = RADIUS["hero"]
        clip_path.addRoundedRect(self.rect().adjusted(0, 0, -1, -1), radius, radius)
        painter.setClipPath(clip_path)

        self.motion.paint_background(painter, self._background)
        self.motion.paint(painter)
        painter.setClipping(False)
        painter.setPen(QColor(DARK["line"]))
        painter.drawPath(clip_path)
        painter.end()
        super().paintEvent(event)  # type: ignore[arg-type]


class DropArea(QFrame):
    clicked = Signal()

    def __init__(self) -> None:
        from .styles import SPACE

        super().__init__()
        self.setObjectName("dropArea")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setContentsMargins(SPACE[3], SPACE[3], SPACE[3], SPACE[3])
        layout.setSpacing(SPACE[2])
        intake = QLabel()
        intake.setPixmap(self._make_intake())
        layout.addWidget(intake, alignment=Qt.AlignmentFlag.AlignHCenter)
        title = QLabel("Drop videos or folders")
        title.setObjectName("sectionTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        subtitle = QLabel("MP4, MKV, MOV, WebM, MTS and more")
        subtitle.setObjectName("mutedLabel")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(subtitle)
        browse = QPushButton("Browse videos")
        browse.setAccessibleName("Browse for videos")
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        browse.clicked.connect(self.clicked)
        layout.addWidget(browse, alignment=Qt.AlignmentFlag.AlignHCenter)

    @staticmethod
    def _make_intake() -> QPixmap:
        from .styles import DARK

        pixmap = QPixmap(168, 132)
        pixmap.setDevicePixelRatio(3)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        mint = QColor(DARK["success"])
        amber = QColor(DARK["primary"])
        panel = QColor(DARK["raised"])
        # Pixel packet and downward indicator above an open, collared pipe.
        for x, y, width, height in ((24, 1, 8, 8), (26, 13, 4, 5), (23, 18, 10, 3), (26, 21, 4, 3)):
            painter.fillRect(x, y, width, height, amber)
        painter.fillRect(7, 27, 42, 8, mint)
        painter.fillRect(10, 29, 36, 4, panel)
        painter.fillRect(13, 35, 3, 8, mint)
        painter.fillRect(40, 35, 3, 8, mint)
        painter.fillRect(16, 35, 24, 8, panel)
        painter.fillRect(19, 36, 3, 6, QColor(DARK["control"]))
        painter.end()
        return pixmap

    def mousePressEvent(self, event: object) -> None:
        if event.button() == Qt.MouseButton.LeftButton:  # type: ignore[attr-defined]
            self.clicked.emit()
        super().mousePressEvent(event)  # type: ignore[arg-type]

class DropTable(QTableWidget):
    def __init__(self) -> None:
        super().__init__(0, 8)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().setDefaultSectionSize(38)
        self.verticalHeader().setMinimumWidth(32)
        self.setHorizontalHeaderLabels(
            ["File", "Size", "Resolution", "FPS", "Duration", "Video", "Audio", "Status"]
        )
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, 8):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)

    def resizeEvent(self, event: object) -> None:
        super().resizeEvent(event)
        compact = self.width() < 720
        for column in (1, 4, 5, 6):
            self.setColumnHidden(column, compact)

class SettingsPanel(QScrollArea):
    plan_changed = Signal()

    def __init__(self, settings: QSettings) -> None:
        super().__init__()
        self._settings = settings
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("settingsContent")
        self.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(10)

        self.preset_combo = QComboBox()
        self.preset_combo.setAccessibleName("Output preset")
        self.preset_combo.addItems(["Custom settings", "Web Balanced", "Small 720p", "Source Quality",
                                    "Classic 10.5 · Auto", "Keep picture · AAC 96k", "Compact AV1", "WebM · VP9"])
        layout.addWidget(self.preset_combo)

        compression = QGroupBox("SMART COMPRESSION")
        size_layout = QVBoxLayout(compression)
        size_layout.setSpacing(8)
        self.target_combo = QComboBox()
        self.target_combo.setAccessibleName("Target file size reduction")
        self.target_combo.addItem("Auto · source aware", 0)
        for value in (10, 15, 20, 25, 30, 40, 50, 60, 70, 80):
            self.target_combo.addItem(f"At least {value}% smaller", value)
        self.target_combo.addItem("Quality only · no size retry", -1)
        self.target_combo.setToolTip("Targets include audio and container overhead. Unmet targets keep the original.")
        size_layout.addWidget(self.target_combo)
        self.guard_check = QCheckBox("Never increase file size")
        self.guard_check.setChecked(True)
        self.guard_check.setToolTip("Check final bytes before saving. Unchanged or larger results stay unpublished.")
        size_layout.addWidget(self.guard_check)
        self.size_hint = QLabel()
        self.size_hint.setObjectName("mutedLabel")
        self.size_hint.setWordWrap(True)
        size_layout.addWidget(self.size_hint)
        layout.addWidget(compression)

        output_group = QGroupBox("VIDEO")
        output_form = QFormLayout(output_group)
        output_form.setVerticalSpacing(7)
        self.container_combo = QComboBox()
        for fmt in Container:
            self.container_combo.addItem("WebM" if fmt == Container.WEBM else fmt.value.upper(), fmt.value)
        self.codec_combo = QComboBox()
        self._populate_codecs()
        self.container_combo.currentIndexChanged.connect(self._populate_codecs)
        output_form.addRow("Format", self.container_combo)
        output_form.addRow("Video", self.codec_combo)

        self.resolution_combo = QComboBox()
        self.resolution_combo.addItem("Keep source", ResolutionMode.SOURCE.value)
        self.resolution_combo.addItem("4K / 2160p", ResolutionMode.UHD_2160.value)
        self.resolution_combo.addItem("1080p", ResolutionMode.FULL_HD_1080.value)
        self.resolution_combo.addItem("720p", ResolutionMode.HD_720.value)
        output_form.addRow("Resolution", self.resolution_combo)

        self.fps_combo = QComboBox()
        self.fps_combo.setEditable(True)
        self.fps_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.fps_combo.addItem("Keep source timing", None)
        for label, value in (
            ("23.976", 23.976),
            ("24", 24.0),
            ("25", 25.0),
            ("29.97", 29.97),
            ("30", 30.0),
            ("50", 50.0),
            ("59.94", 59.94),
            ("60", 60.0),
        ):
            self.fps_combo.addItem(label, value)
        self.fps_combo.setToolTip("Choose a preset or type a custom frame rate")
        output_form.addRow("Frame rate", self.fps_combo)

        self.quality_combo = QComboBox()
        self.quality_combo.addItem("High quality", QualityProfile.HIGH.value)
        self.quality_combo.addItem("Balanced", QualityProfile.BALANCED.value)
        self.quality_combo.addItem("Smaller file", QualityProfile.SMALL.value)
        self.quality_combo.setCurrentIndex(1)
        output_form.addRow("Quality", self.quality_combo)

        self.encoder_combo = QComboBox()
        self.encoder_combo.addItem(
            "Auto · CPU x264" if sys.platform == "darwin" else "Auto · GPU then CPU",
            EncoderPreference.AUTO.value,
        )
        if sys.platform != "darwin":
            self.encoder_combo.addItem("NVIDIA NVENC", EncoderPreference.NVIDIA.value)
        self.encoder_combo.addItem("CPU · software", EncoderPreference.CPU.value)
        layout.addWidget(output_group)

        audio_group = QGroupBox("AUDIO")
        audio_layout = QVBoxLayout(audio_group)
        self.audio_combo = QComboBox()
        self.audio_combo.addItem("Keep compatible audio", AudioMode.KEEP.value)
        self.audio_combo.addItem("Convert audio to AAC", AudioMode.AAC.value)
        self.audio_combo.addItem("Remove audio · mute output", AudioMode.REMOVE.value)
        self._last_audio = 0
        self.mute_button = QPushButton("Mute video")
        self.mute_button.setObjectName("muteButton")
        self.mute_button.setCheckable(True)
        self.mute_button.setAccessibleName("Remove audio track from output video")
        self.mute_button.setToolTip("Remove the audio track from the exported file. Click again to restore.")
        self.mute_button.clicked.connect(lambda muted: self.audio_combo.setCurrentIndex(2 if muted else self._last_audio))
        self.audio_combo.currentIndexChanged.connect(self._sync_mute)
        self.audio_rate = QComboBox()
        self.audio_rate.setAccessibleName("Converted audio bitrate")
        self.audio_rate.addItem("Default rate", 0)
        for kbps in (64, 80, 96, 128, 160, 192, 256, 320):
            self.audio_rate.addItem(f"{kbps} kb/s", kbps)
        audio_layout.addWidget(self.audio_combo)
        audio_layout.addWidget(self.audio_rate)
        self._sync_mute()
        layout.insertWidget(1, self.mute_button)
        layout.addWidget(audio_group)

        files_group = QGroupBox("FILES")
        files_layout = QVBoxLayout(files_group)
        output_row = QHBoxLayout()
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("Same folder as each source")
        self.output_edit.setReadOnly(True)
        output_row.addWidget(self.output_edit)
        browse_output = QToolButton()
        browse_output.setText("…")
        browse_output.setToolTip("Choose output folder")
        browse_output.clicked.connect(self._browse_output)
        output_row.addWidget(browse_output)
        files_layout.addLayout(output_row)
        self.reset_folder = QPushButton("Use source folders")
        self.reset_folder.clicked.connect(self.output_edit.clear)
        self.output_edit.textChanged.connect(lambda text: self.reset_folder.setVisible(bool(text)))
        self.reset_folder.hide()
        files_layout.addWidget(self.reset_folder)
        layout.addWidget(files_group)

        power_toggle = QPushButton("Show advanced settings")
        power_toggle.setCheckable(True)
        layout.addWidget(power_toggle)
        power_content = QWidget()
        power_layout = QVBoxLayout(power_content)
        power_layout.setContentsMargins(0, 0, 0, 0)
        encoder_form = QFormLayout()
        encoder_form.addRow("Encoder", self.encoder_combo)
        self.av1_crf = QComboBox()
        self.av1_crf.setAccessibleName("AV1 compression factor")
        self.av1_crf.addItem("AV1 · profile default", 0)
        for crf in (24, 28, 32, 36, 40, 44, 46, 48, 51):
            self.av1_crf.addItem(f"AV1 · CRF {crf}", crf)
        self.av1_crf.setToolTip("Lower values favor quality. Size targets override CRF.")
        power_layout.addWidget(self.av1_crf)
        power_layout.addLayout(encoder_form)
        power_content.hide()
        power_toggle.toggled.connect(power_content.setVisible)
        power_toggle.toggled.connect(
            lambda opened: power_toggle.setText("Hide advanced settings" if opened else "Show advanced settings")
        )
        layout.addWidget(power_content)

        self.no_upscale_check = QCheckBox("Never upscale smaller videos")
        self.no_upscale_check.setChecked(True)
        power_layout.addWidget(self.no_upscale_check)
        self.move_originals_check = QCheckBox("Archive only if smaller")
        self.move_originals_check.setToolTip("Moves sources into an old_files folder only after verification")
        power_layout.addWidget(self.move_originals_check)
        self.classic = QCheckBox("Classic 10.5 conversion")
        self.classic.setToolTip("MP4 · NVENC p4, CPU fallback. MOV, MKV, WebM and MTS · x264 with AAC.")
        power_layout.addWidget(self.classic)
        self.app_sounds_check = QCheckBox("Play PixelPipe sounds")
        self.app_sounds_check.setChecked(True)
        self.app_sounds_check.setToolTip("Mute this to keep PixelPipe completely quiet")
        power_layout.addWidget(self.app_sounds_check)

        self.preview = QLabel()
        self.preview.setAccessibleName("Pipe preview")
        self.preview.setWordWrap(True)
        self.preview.setObjectName("mutedLabel")
        layout.addWidget(self.preview)
        layout.addStretch()
        self._load()
        self.preset_combo.activated.connect(self._apply_preset)
        for combo in (self.resolution_combo, self.fps_combo, self.quality_combo, self.audio_combo,
                      self.audio_rate, self.target_combo, self.container_combo, self.codec_combo, self.av1_crf):
            combo.currentTextChanged.connect(self._on_plan_changed)
        self.guard_check.toggled.connect(self._on_plan_changed)
        self.no_upscale_check.toggled.connect(self._on_plan_changed)
        self.classic.toggled.connect(self._on_plan_changed)
        self.encoder_combo.currentIndexChanged.connect(self._on_plan_changed)
        self._refresh_preview()

    def _populate_codecs(self) -> None:
        selected = self.codec_combo.currentData()
        container = Container(self.container_combo.currentData())
        labels = {"h264": "H.264 / AVC", "hevc": "H.265 / HEVC", "mpeg2video": "MPEG-2",
                  "mpeg4": "MPEG-4", "theora": "Theora", "ffv1": "FFV1 · lossless"}
        self.codec_combo.blockSignals(True)
        self.codec_combo.clear()
        for codec in VIDEO_FORMATS[container]:
            self.codec_combo.addItem(labels.get(codec.value, codec.value.upper()), codec.value)
        self.codec_combo.addItem("Copy picture", "copy")
        _select_data(self.codec_combo, selected)
        self.codec_combo.blockSignals(False)

    def _sync_mute(self) -> None:
        muted = self.audio_combo.currentData() == AudioMode.REMOVE.value
        if not muted:
            self._last_audio = self.audio_combo.currentIndex()
        self.mute_button.setChecked(muted)
        self.mute_button.setText("Muted  ·  Restore audio" if muted else "Mute video")
        self.audio_rate.setVisible(self.audio_combo.currentData() == AudioMode.AAC.value)

    def _apply_preset(self, index: int) -> None:
        presets = {
            1: (ResolutionMode.FULL_HD_1080, QualityProfile.BALANCED, AudioMode.AAC),
            2: (ResolutionMode.HD_720, QualityProfile.SMALL, AudioMode.AAC),
            3: (ResolutionMode.SOURCE, QualityProfile.HIGH, AudioMode.KEEP),
            4: (ResolutionMode.SOURCE, QualityProfile.BALANCED, AudioMode.KEEP),
            5: (ResolutionMode.SOURCE, QualityProfile.HIGH, AudioMode.AAC),
            6: (ResolutionMode.SOURCE, QualityProfile.HIGH, AudioMode.KEEP),
            7: (ResolutionMode.SOURCE, QualityProfile.BALANCED, AudioMode.KEEP),
        }
        if index not in presets:
            return
        resolution, quality, audio = presets[index]
        _select_data(self.container_combo, "webm" if index == 7 else "mp4")
        _select_data(self.codec_combo, {5: "copy", 6: "av1", 7: "vp9"}.get(index, "h264"))
        _select_data(self.target_combo, 0)
        _select_data(self.av1_crf, 48 if index == 6 else 0)
        _select_data(self.audio_rate, 96 if index == 5 else 0)
        self.guard_check.setChecked(True)
        self.classic.setChecked(index == 4)
        if index == 4:
            _select_data(self.encoder_combo, EncoderPreference.AUTO)
        _select_data(self.resolution_combo, resolution)
        self.fps_combo.setCurrentIndex(0)
        self.fps_combo.setEditText(self.fps_combo.itemText(0))
        _select_data(self.quality_combo, quality)
        _select_data(self.audio_combo, audio)
        self.no_upscale_check.setChecked(True)
        self.preset_combo.setCurrentIndex(index)
        self._refresh_preview()

    def _on_plan_changed(self, *_change: object) -> None:
        self.preset_combo.setCurrentIndex(0)
        self._refresh_preview()
        self.plan_changed.emit()

    def _refresh_preview(self) -> None:
        codec = self.codec_combo.currentData()
        copying = codec == "copy"
        lossless = codec == "ffv1"
        if copying or lossless:
            self.target_combo.setCurrentIndex(0)
        if copying:
            self.resolution_combo.setCurrentIndex(0)
            self.fps_combo.setCurrentIndex(0)
            if self.fps_combo.currentText() != self.fps_combo.itemText(0):
                self.fps_combo.setEditText(self.fps_combo.itemText(0))
        if codec != "h264":
            self.classic.setChecked(False)
        self.classic.setEnabled(codec == "h264")
        self.encoder_combo.setEnabled(codec == "h264")
        self.resolution_combo.setEnabled(not copying)
        self.fps_combo.setEnabled(not copying)
        self.no_upscale_check.setEnabled(not copying)
        self.target_combo.setEnabled(not (copying or lossless))
        self.quality_combo.setEnabled(not (copying or lossless))
        goal = self.target_combo.currentData()
        self.av1_crf.setVisible(codec == "av1" and goal <= 0)
        self.guard_check.setEnabled(goal <= 0)
        if goal > 0:
            self.guard_check.setChecked(True)
        self.size_hint.setText(
            "Original video stream. Only audio and format can change." if copying else
            "Lossless encoding may grow. Disable the size guard to allow larger files." if lossless else
            "High reduction can visibly soften detail, especially on compact videos." if goal >= 40 else
            "Includes audio. If the target cannot be met, the original stays in place." if goal > 0 else
            f"AV1 · CRF {self.av1_crf.currentData()} · CPU. Check playback on older devices."
            if codec == "av1" and self.av1_crf.currentData() else
            "Larger output allowed. Originals stay in place if there is no saving." if not self.guard_check.isChecked() else
            "Only smaller files are saved. No size retry." if goal < 0 else
            "Already compact? PixelPipe can keep the original or retry once.")
        webm = self.container_combo.currentData() == "webm"
        audio_label = "Convert audio to Opus" if webm else "Convert audio to AAC"
        if self.audio_combo.itemText(1) != audio_label:
            self.audio_combo.setItemText(1, audio_label)
        resolution = self.resolution_combo.currentText()
        if self.resolution_combo.currentIndex() > 0 and self.no_upscale_check.isChecked():
            resolution += " max"
        profile = "Classic 10.5" if self.classic.isChecked() else self.container_combo.currentText()
        self.preview.setText(
            f"{profile} · {self.codec_combo.currentText()} · {resolution}\n"
            f"{self.fps_combo.currentText()} · {self.audio_combo.currentText()}"
        )

    def collect(self) -> EncodeSettings:
        fps: float | None
        fps_text = self.fps_combo.currentText().strip()
        if fps_text == self.fps_combo.itemText(0):
            fps = None
        else:
            try:
                fps = float(fps_text)
            except (TypeError, ValueError) as error:
                raise ValueError("Frame rate must be a number such as 25, 29.97, or 60.") from error
            if not 1 <= fps <= 240:
                raise ValueError("Frame rate must be between 1 and 240 fps.")

        output_text = self.output_edit.text().strip()
        return EncodeSettings(
            resolution=ResolutionMode(self.resolution_combo.currentData()),
            frame_rate=fps,
            quality=QualityProfile(self.quality_combo.currentData()),
            encoder=(EncoderPreference(self.encoder_combo.currentData())
                     if self.codec_combo.currentData() == "h264" else EncoderPreference.CPU),
            audio=AudioMode(self.audio_combo.currentData()),
            output_directory=Path(output_text) if output_text else None,
            no_upscale=self.no_upscale_check.isChecked(),
            move_originals=self.move_originals_check.isChecked(),
            app_sounds=self.app_sounds_check.isChecked(),
            classic=self.classic.isChecked(),
            container=Container(self.container_combo.currentData()),
            codec=VideoCodec.H264 if self.codec_combo.currentData() == "copy" else VideoCodec(self.codec_combo.currentData()),
            copy_video=self.codec_combo.currentData() == "copy",
            audio_kbps=self.audio_rate.currentData() if self.audio_combo.currentIndex() == 1 else 0,
            smart=self.target_combo.currentData() >= 0,
            target_reduction=max(0, self.target_combo.currentData()),
            never_increase=self.guard_check.isChecked(),
            av1_crf=self.av1_crf.currentData() if self.codec_combo.currentData() == "av1"
            and self.target_combo.currentData() <= 0 else 0,
        )

    def save(self) -> None:
        self._settings.setValue("resolution", self.resolution_combo.currentData())
        self._settings.setValue("fps_index", self.fps_combo.currentIndex())
        self._settings.setValue("fps_text", self.fps_combo.currentText())
        self._settings.setValue("quality", self.quality_combo.currentData())
        self._settings.setValue("encoder", self.encoder_combo.currentData())
        self._settings.setValue("audio", self.audio_combo.currentData())
        self._settings.setValue("output_directory", self.output_edit.text())
        self._settings.setValue("no_upscale", self.no_upscale_check.isChecked())
        self._settings.setValue("move_originals", self.move_originals_check.isChecked())
        self._settings.setValue("app_sounds", self.app_sounds_check.isChecked())
        self._settings.setValue("classic", self.classic.isChecked())
        self._settings.setValue("format", self.container_combo.currentData())
        self._settings.setValue("codec", self.codec_combo.currentData())
        self._settings.setValue("audio_kbps", self.audio_rate.currentData())
        self._settings.setValue("target_reduction", self.target_combo.currentData())
        self._settings.setValue("never_increase", self.guard_check.isChecked())
        self._settings.setValue("av1_crf", self.av1_crf.currentData())

    def _load(self) -> None:
        _select_data(
            self.resolution_combo,
            _safe_enum(ResolutionMode, self._settings.value("resolution", "source"), ResolutionMode.SOURCE),
        )
        fps_index = self._settings.value("fps_index", 0, type=int)
        self.fps_combo.setCurrentIndex(max(0, min(fps_index, self.fps_combo.count() - 1)))
        if (fps_text := self._settings.value("fps_text", "", type=str)):
            self.fps_combo.setEditText(fps_text)
        _select_data(
            self.quality_combo,
            _safe_enum(QualityProfile, self._settings.value("quality", "balanced"), QualityProfile.BALANCED),
        )
        _select_data(
            self.encoder_combo,
            _safe_enum(EncoderPreference, self._settings.value("encoder", "auto"), EncoderPreference.AUTO),
        )
        _select_data(
            self.audio_combo,
            _safe_enum(AudioMode, self._settings.value("audio", "keep"), AudioMode.KEEP),
        )
        self.output_edit.setText(str(self._settings.value("output_directory", "")))
        self.no_upscale_check.setChecked(_as_bool(self._settings.value("no_upscale", True)))
        self.move_originals_check.setChecked(_as_bool(self._settings.value("move_originals", False)))
        self.app_sounds_check.setChecked(_as_bool(self._settings.value("app_sounds", True)))
        self.classic.setChecked(_as_bool(self._settings.value("classic", False)))
        _select_data(self.container_combo, self._settings.value("format", "mp4"))
        _select_data(self.codec_combo, self._settings.value("codec", "h264"))
        _select_data(self.audio_rate, self._settings.value("audio_kbps", 0, type=int))
        _select_data(self.target_combo, self._settings.value("target_reduction", 0, type=int))
        self.guard_check.setChecked(_as_bool(self._settings.value("never_increase", True)))
        _select_data(self.av1_crf, self._settings.value("av1_crf", 0, type=int))
        self._sync_mute()

    def _browse_output(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self,
            "Choose output folder",
            self.output_edit.text() or str(Path.home()),
        )
        if directory:
            self.output_edit.setText(directory)


class FFmpegLookupThread(QThread):
    """Keep installed version checks off the UI thread."""

    def __init__(self, path: Path | None, parent: QWidget) -> None:
        super().__init__(parent)
        self.path = path
        self.installation: FFmpegInstallation | None = None
        self.error = ""

    def run(self) -> None:
        try:
            self.installation = locate_ffmpeg(self.path)
        except (OSError, ValueError) as error:
            self.error = str(error)


class FFmpegDialog(QDialog):
    def __init__(
        self,
        existing: FFmpegInstallation | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.installation = existing
        self._install_thread: DependencyInstallThread | None = None
        self._close_when_stopped = False
        self._installed_this_run = False
        self._last_error = ""
        self.setWindowTitle("FFmpeg setup")
        self.setMinimumWidth(560)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        title = QLabel("FFmpeg is the engine behind PixelPipe")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        self.description = QLabel()
        self.description.setWordWrap(True)
        self.description.setObjectName("mutedLabel")
        layout.addWidget(self.description)
        self._update_description()

        self.message_label = QLabel("")
        self.message_label.setWordWrap(True)
        self.message_label.hide()
        layout.addWidget(self.message_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        primary_row = QHBoxLayout()
        self.install_button = QPushButton("Install automatically" if not existing else "Update automatically")
        self.install_button.setObjectName("primaryButton")
        self.install_button.clicked.connect(self._install_automatically)
        primary_row.addWidget(self.install_button)
        self.choose_button = QPushButton("Choose existing folder")
        self.choose_button.clicked.connect(self._choose_existing)
        primary_row.addWidget(self.choose_button)
        layout.addLayout(primary_row)

        links_row = QHBoxLayout()
        guide_button = QPushButton("Open official guide")
        guide_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(FFMPEG_GUIDE_URL)))
        links_row.addWidget(guide_button)
        builds_button = QPushButton("Open macOS setup" if sys.platform == "darwin" else "Open Windows builds")
        builds_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(FFMPEG_BUILD_URL)))
        links_row.addWidget(builds_button)
        diagnostics_button = QPushButton("Copy diagnostics")
        diagnostics_button.clicked.connect(self._copy_diagnostics)
        links_row.addWidget(diagnostics_button)
        layout.addLayout(links_row)
        if sys.platform == "darwin":
            homebrew_button = QPushButton("Get Homebrew")
            homebrew_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(HOMEBREW_GUIDE_URL)))
            layout.addWidget(homebrew_button)

        footer = QHBoxLayout()
        footer.addStretch()
        self.close_button = QPushButton("Continue" if existing else "Close")
        self.close_button.clicked.connect(self._close_or_continue)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

    def _close_or_continue(self) -> None:
        if self.installation and self._install_thread is None:
            self.accept()
        else:
            self.reject()

    def reject(self) -> None:
        if self._install_thread is not None:
            # Keep the dialog (and its worker) alive through the cancellation.
            self._close_when_stopped = True
            self._install_thread.cancel()
            self.close_button.setEnabled(False)
            self.message_label.setText("Cancelling setup and cleaning up temporary files...")
            return
        super().reject()

    def _update_description(self) -> None:
        if self.installation:
            self.description.setText(
                f"Ready via {self.installation.source}.\n{self.installation.version}"
            )
        else:
            if sys.platform == "darwin":
                self.description.setText(
                    "FFmpeg and ffprobe were not found. PixelPipe can install them with Homebrew "
                    "if Homebrew is already installed. Otherwise, use Get Homebrew first, or "
                    "choose a folder containing both tools. No Python installation is required."
                )
            else:
                self.description.setText(
                    "FFmpeg and ffprobe were not found. PixelPipe can download a verified Windows build "
                    "into your local app-data folder. Administrator access is not required and the system PATH is not changed."
                )

    def _install_automatically(self) -> None:
        if not self.isVisible() or self._install_thread is not None:
            return
        self._close_when_stopped = False
        self._installed_this_run = False
        self._last_error = ""
        self.install_button.setEnabled(False)
        self.choose_button.setEnabled(False)
        self.close_button.setText("Cancel setup")
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.message_label.setText("Starting FFmpeg setup...")
        self.message_label.setStyleSheet("color:#9CC9E8;")
        self.message_label.show()
        self._install_thread = DependencyInstallThread()
        self._install_thread.progress_changed.connect(self._on_progress)
        self._install_thread.installed.connect(self._on_installed)
        self._install_thread.failed.connect(self._on_install_failed)
        self._install_thread.finished.connect(self._on_thread_finished)
        self._install_thread.start()

    def _choose_existing(self) -> None:
        executable = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        directory = QFileDialog.getExistingDirectory(self, f"Choose the folder containing {executable}")
        if not directory:
            return
        try:
            installation = locate_selected_ffmpeg(Path(directory))
        except (OSError, ValueError) as error:
            self._show_error(f"The selected folder could not be read.\n\n{error}")
            return
        if not installation:
            self._show_error(
                "That folder does not contain working FFmpeg and ffprobe executables. "
                "Choose the bin folder that contains both files."
            )
            return
        self.installation = installation
        self.accept()

    def _on_progress(self, percent: int, message: str) -> None:
        if self._close_when_stopped:
            return
        self.progress_bar.setValue(percent)
        self.message_label.setText(message)

    def _on_installed(self, installation: FFmpegInstallation) -> None:
        self.installation = installation
        self._installed_this_run = True
        self.progress_bar.setValue(100)
        self.message_label.setText("FFmpeg and ffprobe are ready.")

    def _on_install_failed(self, message: str) -> None:
        self._last_error = message
        if self._close_when_stopped:
            return
        self._show_error(
            f"Automatic setup could not finish.\n\n{message}\n\n"
            "Check your Internet connection and select 'Retry setup', or choose an existing FFmpeg bin "
            "folder. See 'Open official guide' for manual installation."
        )

    def _on_thread_finished(self) -> None:
        thread = self._install_thread
        if thread is not None:
            thread.wait()
            self._install_thread = None
            thread.deleteLater()
        if self._installed_this_run:
            self.accept()
        elif self._close_when_stopped:
            super().reject()
        else:
            self.install_button.setText("Retry setup")
            self.install_button.setEnabled(True)
            self.choose_button.setEnabled(True)
            self.close_button.setText("Continue" if self.installation else "Close")
            self.close_button.setEnabled(True)

    def _show_error(self, message: str) -> None:
        self.message_label.setText(message)
        self.message_label.setStyleSheet("color:#FF9D8D;")
        self.message_label.show()

    def _copy_diagnostics(self) -> None:
        diagnostics = (
            f"{APP_NAME} FFmpeg diagnostics\n"
            f"OS: {platform.platform()}\n"
            f"Architecture: {platform.machine()}\n"
            f"FFmpeg detected: {'yes' if self.installation else 'no'}\n"
            f"Source: {self.installation.source if self.installation else 'none'}\n"
            f"Version: {self.installation.version if self.installation else 'unknown'}\n"
            f"Last setup error: {self._last_error or 'none'}"
        )
        QApplication.clipboard().setText(diagnostics)
        self.message_label.setText("Diagnostics copied to the clipboard.")
        self.message_label.setStyleSheet("color:#72E3B1;")
        self.message_label.show()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME}   {__version__}")
        self.setWindowIcon(QIcon(str(resource_path("assets/app_icon.png"))))
        self.resize(1240, 790)
        self.setMinimumSize(980, 680)
        self.setStyleSheet(APP_STYLE_SHEET)

        self.settings = QSettings("PixelPipe", APP_NAME)
        self.installation: FFmpegInstallation | None = None
        self.jobs: list[EncodeJob] = []
        self._active_rows: list[int] = []
        self._probe_thread: ProbeThread | None = None
        self._encoder_thread: EncoderThread | None = None
        self._queue_busy = False
        self._previous: dict[Path, Path] = {}
        self._input_sizes: dict[Path, int] = {}
        self._report: RunReport | None = None
        self._running_report: RunReport | None = None
        self._paused = False
        self._closing = False
        self._waiting_paths: list[str] = []
        self._show_result = False
        self._active_number = 0

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 18, 18, 12)
        root.setSpacing(14)

        self.hero = HeroBanner()
        self.feedback = FeedbackDialog(self, self.settings)
        self.hero.feedback_button.clicked.connect(self.feedback.exec)
        self.hero.quiet_button.setChecked(not self.feedback.master.isChecked())
        self.hero.quiet_button.clicked.connect(lambda muted: self.feedback.master.setChecked(not muted))
        self.feedback.master.toggled.connect(lambda enabled: self.hero.quiet_button.setChecked(not enabled))
        self.hero.motion.set_mode(self.feedback.motion.currentData())
        self.hero.motion.set_state("start")
        self.feedback.motion.currentIndexChanged.connect(
            lambda: self.hero.motion.set_mode(self.feedback.motion.currentData()))
        self.hero.dependency_clicked.connect(self.show_dependency_dialog)
        root.addWidget(self.hero)

        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._build_queue_panel(), 3)
        self.queue_interactions.attach(central)
        self.queue_interactions.attach(self)
        self.settings_panel = SettingsPanel(self.settings)
        self.feedback.master.toggled.connect(self.settings_panel.app_sounds_check.setChecked)
        self.settings_panel.app_sounds_check.toggled.connect(self.feedback.master.setChecked)
        self.settings_panel.output_edit.textChanged.connect(self._refresh_history)
        self.settings_panel.setMinimumWidth(315)
        self.settings_panel.setMaximumWidth(360)
        body.addWidget(self.settings_panel, 1)
        root.addLayout(body, 1)
        root.addWidget(self._build_control_bar())

        status_bar = QStatusBar()
        self.setStatusBar(status_bar)
        self.agent_drawer = AgentDrawer(self)
        self.scope.currentIndexChanged.connect(self._scope_changed)
        self.settings_panel.plan_changed.connect(self._scope_changed)
        self.settings_panel.container_combo.currentIndexChanged.connect(self._refresh_history)
        self.table.itemSelectionChanged.connect(self._update_controls)
        QShortcut(QKeySequence("F9"), self, activated=self.open_output_button.click)
        QShortcut(QKeySequence("F10"), self, activated=self.pause_button.click)
        self.open_output_button.setToolTip("Open the output folder (F9)")
        self.pause_button.setToolTip("Pause or resume the active encode (F10)")
        status_bar.showMessage("Ready. Add videos to begin.")

        self._tray = QSystemTrayIcon(self.windowIcon(), self)
        self._tray.setToolTip(APP_NAME)
        self._tray.show()
        self._set_busy(False)
        self._startup_timer = QTimer(self)
        self._startup_timer.setSingleShot(True)
        self._startup_timer.timeout.connect(self._initial_dependency_check)
        self._startup_timer.start(250)

    def _build_queue_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("surface")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Video queue")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        header.addStretch()
        self.add_files_button = QPushButton("Add videos")
        self.add_files_button.clicked.connect(self.add_files)
        open_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Open), self)
        open_shortcut.activated.connect(self.add_files_button.click)
        header.addWidget(self.add_files_button)
        self.add_folder_button = QPushButton("Add folder")
        self.add_folder_button.clicked.connect(self.add_folder)
        header.addWidget(self.add_folder_button)
        self.remove_button = QPushButton("Remove")
        self.remove_button.setToolTip("Remove selected rows from the queue (Delete or Backspace)")
        self.remove_button.clicked.connect(self.remove_selected)
        header.addWidget(self.remove_button)
        layout.addLayout(header)

        self.queue_stack = QStackedWidget()
        self.drop_area = DropArea()
        self.drop_area.clicked.connect(self.add_files)
        self.table = DropTable()
        self.queue_stack.addWidget(self.drop_area)
        self.queue_stack.addWidget(self.table)
        layout.addWidget(self.queue_stack, 1)
        batch_bar = QHBoxLayout()
        batch_bar.setSpacing(6)
        self.scope = QComboBox()
        self.scope.setAccessibleName("Which videos to encode")
        for caption, mode in (
            ("All ready", "all"), ("New only", "new"), ("Existing outputs", "previous"),
            ("Selected rows", "selected"), ("Retry unfinished", "retry"),
        ):
            self.scope.addItem(caption, mode)
        self.scope.setToolTip("Choose files for the next run. Existing outputs are kept.")
        self.scope.setMinimumWidth(140)
        self.scope.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        batch_bar.addWidget(self.scope, 1)
        self.range_button = QPushButton("Select…")
        self.range_button.setToolTip("Choose row numbers, e.g. 1,3-5 or last")
        self.range_button.clicked.connect(self._select_range)
        batch_bar.addWidget(self.range_button)
        self.open_file_button = QPushButton("Open file")
        self.open_file_button.setEnabled(False)
        self.open_file_button.clicked.connect(self._open_selected_file)
        self.table.itemSelectionChanged.connect(self._update_open_file_button)
        batch_bar.addWidget(self.open_file_button)
        self.report_button = QPushButton("Report")
        self.report_button.clicked.connect(self._show_report)
        self.report_button.setEnabled(False)
        batch_bar.addWidget(self.report_button)
        layout.addLayout(batch_bar)
        self.queue_interactions = QueueInteractions(
            panel, self.table, lambda paths: self.add_paths(paths),
            self.remove_selected, lambda: self._queue_busy,
        )
        self.remove_button.setToolTip("Remove selected queue rows (Delete or Backspace)")
        return panel

    def _build_control_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("surface")
        bar.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        bar.setAccessibleName("Run controls")
        pause_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Space), bar)
        pause_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(8)
        self.overall_progress = QProgressBar()
        self.overall_progress.setRange(0, 100)
        self.overall_progress.setValue(0)
        self.overall_progress.setObjectName("pipeFlow")
        self.overall_progress.setAccessibleName("Overall encoding progress")
        self.overall_progress.setMinimumWidth(140)
        progress_layout = QVBoxLayout()
        progress_layout.setSpacing(3)
        self.pipe_caption = QLabel("Ready for a new run")
        self.pipe_caption.setTextFormat(Qt.TextFormat.PlainText)
        self.pipe_caption.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.pipe_caption.setObjectName("mutedLabel")
        progress_layout.addWidget(self.pipe_caption)
        progress_layout.addWidget(self.overall_progress)
        layout.addLayout(progress_layout, 1)
        self.open_output_button = QPushButton("Open output")
        self.open_output_button.clicked.connect(self.open_output_folder)
        layout.addWidget(self.open_output_button)
        self.pause_button = QPushButton("Pause")
        self.pause_button.clicked.connect(self.toggle_pause)
        self.pause_button.setToolTip("Press Space when the run bar itself has focus")
        pause_shortcut.activated.connect(self.pause_button.click)
        layout.addWidget(self.pause_button)
        self.skip_button = QPushButton("Skip current")
        self.skip_button.setToolTip("Stop this file and continue with the next one")
        self.skip_button.clicked.connect(self.skip_current)
        layout.addWidget(self.skip_button)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("dangerButton")
        self.cancel_button.clicked.connect(self.cancel_encoding)
        layout.addWidget(self.cancel_button)
        self.start_button = QPushButton("Start encode")
        self.start_button.setAccessibleName("Start encoding")
        self.start_button.setObjectName("primaryButton")
        self.start_button.clicked.connect(self.start_encoding)
        layout.addWidget(self.start_button)
        return bar

    def _initial_dependency_check(self) -> None:
        if (
            not self.isVisible()
            or self.installation
            or getattr(self, "_ffmpeg_lookup", None) is not None
            or getattr(self, "_ffmpeg_dialog_open", False)
        ):
            return
        stored_path = self.settings.value("ffmpeg_directory", "", type=str)
        self._ffmpeg_lookup = FFmpegLookupThread(Path(stored_path) if stored_path else None, self)
        self._ffmpeg_lookup.finished.connect(self._dependency_lookup_finished)
        self.statusBar().showMessage("Checking for FFmpeg and ffprobe...")
        self._ffmpeg_lookup.start()

    def _dependency_lookup_finished(self) -> None:
        lookup = self._ffmpeg_lookup
        lookup.wait()
        self._ffmpeg_lookup = None
        lookup.deleteLater()
        if getattr(self, "_close_after_ffmpeg_lookup", False):
            self.close()
            return
        self._apply_installation(lookup.installation)
        if not self.installation and self.isVisible():
            dialog = FFmpegDialog(None, self)
            if lookup.error:
                dialog._show_error(
                    f"FFmpeg detection could not read a local folder.\n\n{lookup.error}\n\n"
                    "Check folder permissions, or choose an existing FFmpeg bin folder."
                )
            else:
                QTimer.singleShot(0, dialog._install_automatically)
            self._exec_dependency_dialog(dialog)

    def show_dependency_dialog(self) -> None:
        if getattr(self, "_ffmpeg_lookup", None) is not None:
            self.statusBar().showMessage("Checking for FFmpeg and ffprobe...")
            return
        if getattr(self, "_ffmpeg_dialog_open", False):
            return
        dialog = FFmpegDialog(self.installation, self)
        self._exec_dependency_dialog(dialog)

    def _exec_dependency_dialog(self, dialog: FFmpegDialog) -> None:
        if getattr(self, "_ffmpeg_dialog_open", False):
            dialog.deleteLater()
            return
        self._ffmpeg_dialog_open = True
        self._active_ffmpeg_dialog = dialog
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.installation:
                self._apply_installation(dialog.installation)
        finally:
            self._ffmpeg_dialog_open = False
            self._active_ffmpeg_dialog = None
            dialog.deleteLater()
            if getattr(self, "_close_after_ffmpeg_lookup", False):
                QTimer.singleShot(0, self.close)

    def _apply_installation(self, installation: FFmpegInstallation | None) -> None:
        self.installation = installation
        self.hero.set_dependency(installation)
        if installation:
            self.settings.setValue("ffmpeg_directory", str(installation.ffmpeg.parent))
            self.statusBar().showMessage(f"FFmpeg ready via {installation.source}", 5000)
            if self._waiting_paths:
                pending, self._waiting_paths = self._waiting_paths, []
                QTimer.singleShot(0, lambda: self.add_paths(pending))
        else:
            self.statusBar().showMessage("FFmpeg is required before files can be analyzed or encoded.")
        self._update_controls()

    def add_files(self) -> None:
        extensions = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED_EXTENSIONS))
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Choose videos",
            str(Path.home()),
            f"Video files ({extensions});;All files (*.*)",
        )
        if paths:
            self.add_paths(paths)

    def add_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Choose a folder", str(Path.home()))
        if directory:
            self.add_paths([directory])

    def add_paths(self, raw_paths: list[str], *, agent: bool = False) -> int:
        if self._queue_busy or self._closing:
            self.statusBar().showMessage("Add files after the queue stops.", 5000)
            return 0
        if not self.installation:
            if not agent and not getattr(self, "_ffmpeg_lookup", None) and self.isVisible():
                self._initial_dependency_check()
            if not agent and getattr(self, "_ffmpeg_lookup", None) is not None:
                self._waiting_paths.extend(raw_paths)
                self.statusBar().showMessage("Files queued for import after FFmpeg setup.")
                return 0
            if agent:
                self.statusBar().showMessage("Set up FFmpeg before adding agent files.", 5000)
                return 0
            self.show_dependency_dialog()
            if not self.installation:
                return 0
        if self._probe_thread and self._probe_thread.isRunning():
            if not agent:
                self._waiting_paths.extend(raw_paths)
                self.statusBar().showMessage("More videos queued for analysis.")
            return 0

        try:
            discovered = discover_media(Path(raw_path) for raw_path in raw_paths)
        except (OSError, RuntimeError) as error:
            self.statusBar().showMessage(f"Could not scan this folder: {error}", 8000)
            return 0
        existing = {job.source for job in self.jobs}
        new_paths = [path for path in discovered if path not in existing]
        if not new_paths:
            self.statusBar().showMessage("No new supported video files were found.", 5000)
            return 0

        self._show_result = False
        for path in new_paths:
            job = EncodeJob(source=path, status=JobStatus.ANALYZING, agent_added=agent)
            self.jobs.append(job)
            self._append_job_row(job)
        self.queue_stack.setCurrentWidget(self.table)
        self._refresh_history()
        if self._previous and not existing and not agent:
            self.scope.setCurrentIndex(self.scope.findData("new"))
        self.feedback.cue("import")
        self.hero.title.setText(f"Analyzing {len(new_paths)} video(s)")
        self.hero.subtitle.setText("Reading video, audio and timing information…")
        self.statusBar().showMessage(f"Analyzing {len(new_paths)} file(s)...")
        self._probe_thread = ProbeThread(self.installation.ffprobe, new_paths)
        self._probe_thread.probed.connect(self._on_probed)
        self._probe_thread.failed.connect(self._on_probe_failed)
        self._probe_thread.finished.connect(self._on_probe_finished)
        self._probe_thread.start()
        self._update_controls()
        return len(new_paths)

    def _append_job_row(self, job: EncodeJob) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        size = file_size(job.source)
        self._input_sizes[job.source] = size
        filename = f"[MCP] {job.source.name}" if job.agent_added else job.source.name
        values = [filename, size_text(size), "…", "…", "…", "…", "…", job.status.value]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 0:
                item.setToolTip(str(job.source))
            self.table.setItem(row, column, item)
        self._paint_status(row, job.status.value)

    def _on_probed(self, path_text: str, metadata: VideoMetadata) -> None:
        row = self._row_for_path(Path(path_text))
        if row is None:
            return
        job = self.jobs[row]
        job.metadata = metadata
        job.status = JobStatus.PENDING
        self.table.item(row, 2).setText(f"{metadata.resolution_label} · {metadata.display_width}×{metadata.display_height}")
        fps_suffix = " VFR" if metadata.is_variable_frame_rate else ""
        self.table.item(row, 3).setText(f"{metadata.fps_text}{fps_suffix}")
        self.table.item(row, 4).setText(_duration_text(metadata.duration_seconds))
        self.table.item(row, 5).setText(metadata.video_codec.upper())
        self.table.item(row, 6).setText(metadata.audio_codec.upper() if metadata.audio_codec else "No audio")
        self.table.item(row, 0).setToolTip(
            f"{path_text}\n"
            f"{self.table.item(row, 1).text()} · {_duration_text(metadata.duration_seconds)} · "
            f"{metadata.video_codec.upper()} · {self.table.item(row, 6).text()}"
        )
        self._mark_ready(row)

    def _on_probe_failed(self, path_text: str, message: str) -> None:
        row = self._row_for_path(Path(path_text))
        if row is None:
            return
        self.jobs[row].status = JobStatus.FAILED
        self.jobs[row].message = message
        self._set_table_status(row, JobStatus.FAILED.value, message)

    def _on_probe_finished(self) -> None:
        if self._closing:
            return
        if self._waiting_paths:
            pending, self._waiting_paths = self._waiting_paths, []
            if self.add_paths(pending):
                return
        ready = sum(1 for job in self.jobs if job.metadata)
        self.statusBar().showMessage(f"{ready} file(s) ready.")
        self._update_controls()

    def remove_selected(self) -> None:
        if self._queue_busy:
            self.statusBar().showMessage("Use Skip current to skip the active file.", 5000)
            return
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()}, reverse=True)
        if rows:
            self._show_result = False
        for row in rows:
            self.table.removeRow(row)
            removed = self.jobs.pop(row)
            self._input_sizes.pop(removed.source, None)
        if not self.jobs:
            self.queue_stack.setCurrentWidget(self.drop_area)
            self.scope.setCurrentIndex(0)
        self._refresh_history()

    def _select_range(self) -> None:
        expression, ok = QInputDialog.getText(
            self, "Select videos", f"Rows 1–{len(self.jobs)}   ·   Examples: 1,3-5   first   last")
        if not ok:
            return
        try:
            rows = row_numbers(expression, len(self.jobs))
        except ValueError:
            self.statusBar().showMessage("Use valid row numbers or ranges, for example 1,3-5.", 7000)
            return
        selection = QItemSelection()
        model = self.table.model()
        for row in sorted(rows):
            selection.select(model.index(row, 0), model.index(row, 7))
        self.table.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self.scope.setCurrentIndex(self.scope.findData("selected"))
        self.table.setFocus()

    def _refresh_history(self) -> None:
        folder = self.settings_panel.output_edit.text()
        destination = Path(folder) if folder else None
        self._previous.clear()
        extensions = set()
        for row, job in enumerate(self.jobs):
            found = previous_output(job.source, destination, Container(self.settings_panel.container_combo.currentData()))
            if found:
                self._previous[job.source] = found
            if job.metadata and job.status == JobStatus.PENDING:
                self._mark_ready(row)
            extensions.add(job.source.suffix.casefold())
        mode = self.scope.currentData()
        self.scope.blockSignals(True)
        while self.scope.count() > 5:
            self.scope.removeItem(5)
        for extension in sorted(extensions):
            if extension in {".mts", ".m2ts"}:
                if self.scope.findData("ext:.mts,.m2ts") < 0:
                    self.scope.addItem("MTS / M2TS", "ext:.mts,.m2ts")
            elif extension:
                self.scope.addItem(extension[1:].upper() + " only", "ext:" + extension)
        self.scope.setCurrentIndex(max(0, self.scope.findData(mode)))
        self.scope.blockSignals(False)
        self._update_controls()

    def _mark_ready(self, row: int) -> None:
        job = self.jobs[row]
        old = self._previous.get(job.source)
        if old:
            self._set_table_status(row, "Has output", f"Existing file: {old}\nChoose New only to skip it.")
        else:
            self._set_table_status(row, "Ready", "Ready")
        if old:
            self.table.item(row, 1).setToolTip(f"Previous output: {size_text(file_size(old))}")

    def eligible_jobs(self) -> list[tuple[int, EncodeJob]]:
        mode = self.scope.currentData()
        selected = {i.row() for i in self.table.selectionModel().selectedRows()} if mode == "selected" else set()
        return [
            (index, job)
            for index, job in enumerate(self.jobs)
            if matches_scope(job, mode, job.source in self._previous, index in selected)
        ]

    def _start_error(self, message: str, agent: bool) -> bool:
        if agent:
            self.statusBar().showMessage(message, 5000)
        else:
            QMessageBox.warning(self, "Could not start encoding", message)
        return False

    def start_encoding(self, *, agent: bool = False) -> bool:
        if self._queue_busy or self._closing:
            return self._start_error("Encoding is already running.", agent)
        if not self.installation:
            if agent:
                return self._start_error("Set up FFmpeg before starting.", agent)
            self.show_dependency_dialog()
            if not self.installation:
                return False
        if self._waiting_paths or (self._probe_thread and self._probe_thread.isRunning()):
            return self._start_error("Please wait until file analysis finishes.", agent)
        eligible = self.eligible_jobs()
        if not eligible:
            return self._start_error("No ready videos match this filter. Check the selection or choose All ready.", agent)
        try:
            encode_settings = self.settings_panel.collect()
        except ValueError as error:
            return self._start_error(str(error), agent)

        if encode_settings.output_directory:
            try:
                encode_settings.output_directory.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                return self._start_error(f"Could not use the output folder:\n{error}", agent)

        self.agent_drawer.clear_pending()
        self.settings_panel.save()
        self._active_rows = [index for index, _job in eligible]
        active_jobs = [job for _index, job in eligible]
        self._running_report = RunReport(active_jobs, encode_settings)
        self._show_result = False
        self._paused = False
        self.feedback.halfway.clear()
        self.feedback.cue("start")
        self.hero.title.setText("Preparing your run")
        self.hero.subtitle.setText("Checking the encoder…")
        self.hero.subtitle.setToolTip("")
        self.hero.motion.set_state("start")
        for row in self._active_rows:
            self.jobs[row].status = JobStatus.PENDING
            self.jobs[row].progress = 0.0
            self.jobs[row].message = "Queued"
            self._set_table_status(row, JobStatus.PENDING.value, "Queued")
        self.overall_progress.setValue(0)
        self._encoder_thread = EncoderThread(self.installation, active_jobs, encode_settings)
        self._encoder_thread.job_status_changed.connect(self._on_job_status)
        self._encoder_thread.job_progress_changed.connect(self._on_job_progress)
        self._encoder_thread.metrics_changed.connect(self._on_metrics)
        self._encoder_thread.overall_progress_changed.connect(
            lambda value: self.overall_progress.setValue(round(value))
        )
        self._encoder_thread.log_message.connect(lambda message: self.statusBar().showMessage(message, 8000))
        self._encoder_thread.pause_changed.connect(self._on_pause_changed)
        self._encoder_thread.queue_finished.connect(self._on_queue_finished)
        self._set_busy(True)
        self.statusBar().showMessage("Encoding started.")
        self._encoder_thread.start()
        return True

    def _on_job_status(self, worker_index: int, status: str, message: str) -> None:
        if worker_index >= len(self._active_rows):
            return
        row = self._active_rows[worker_index]
        job = self.jobs[row]
        self._active_number = worker_index + 1
        position = f"{self._active_number} / {len(self._active_rows)}"
        if status == JobStatus.ENCODING.value:
            self.hero.title.setText(f"Encoding   {position}")
            self.hero.subtitle.setText(message)
            self.hero.motion.set_state("encoding")
        elif status == JobStatus.VERIFYING.value:
            self.hero.title.setText(f"Verifying   {position}")
            self.hero.subtitle.setText("Checking video, timing and audio…")
            self.hero.motion.set_state("verify")
        elif status == JobStatus.FAILED.value:
            self.hero.motion.set_state("failed")
            self.feedback.cue("error")
        elif status == JobStatus.SKIPPED.value:
            self.feedback.cue("skip")
        elif status == JobStatus.KEPT.value:
            self.table.item(row, 1).setText(size_text(self._input_sizes[job.source]))
            self.table.item(row, 1).setToolTip(message)
        if status == JobStatus.DONE.value:
            job.progress = 100.0
            self.feedback.cue("file")
            self.hero.motion.set_state("done")
            size_item = self.table.item(row, 1)
            final = size_text(file_size(job.output))
            size_item.setText(final)
            size_item.setToolTip(f"{size_text(self._input_sizes[job.source])} → {final} · {job.encoder_used}")
        self._set_table_status(row, status, message)
        stages = {
            JobStatus.ENCODING.value: "In pipe",
            JobStatus.VERIFYING.value: "Verifying",
            JobStatus.DONE.value: "Clear",
        }
        if status in stages:
            filename = self.jobs[row].source.name
            short_name = filename if len(filename) <= 24 else f"{filename[:21]}…"
            engine = " · GPU" if "NVIDIA NVENC" in message else " · CPU" if "CPU " in message else ""
            if "size retry" in message:
                engine += " · retry"
            self.pipe_caption.setText(
                f"{stages[status]}{engine} · {short_name} ({worker_index + 1}/{len(self._active_rows)})"
            )
            self.pipe_caption.setToolTip(f"{filename}\n{message}")
        self._update_open_file_button()

    def _on_job_progress(self, worker_index: int, progress: float) -> None:
        if worker_index >= len(self._active_rows):
            return
        row = self._active_rows[worker_index]
        item = self.table.item(row, 7)
        if item.data(Qt.ItemDataRole.UserRole) != JobStatus.ENCODING.value:
            return
        file_percent = min(int(progress), 99)
        self.feedback.progress(worker_index, progress)
        if not self._paused:
            self.hero.motion.set_state("encoding", file_percent)
        self.jobs[row].progress = float(file_percent)
        item.setText(f"In pipe · {file_percent}%")
        self._paint_status(row, JobStatus.ENCODING.value)
        overall = int((worker_index + file_percent / 100) * 100 / len(self._active_rows))
        self.overall_progress.setValue(overall)

    def _on_metrics(self, worker_index: int, speed: float, eta: float) -> None:
        if self._paused or worker_index + 1 != self._active_number:
            return
        job = self.jobs[self._active_rows[worker_index]]
        parts = [f"Video {job.progress:.0f}%"]
        if speed > 0:
            parts.append(f"{speed:.2f}× speed")
        if eta >= 0:
            parts.append(f"{_duration_text(eta)} left")
        self.hero.subtitle.setText("   ·   ".join(parts))

    def _on_pause_changed(self, paused: bool) -> None:
        self._paused = paused
        self.feedback.cue("pause" if paused else "resume")
        self.hero.motion.set_state("paused" if paused else "encoding")
        stage = "Paused" if paused else "Encoding"
        self.hero.title.setText(f"{stage}   {self._active_number} / {len(self._active_rows)}")
        self.pause_button.setText("Resume" if paused else "Pause")
        self.statusBar().showMessage("Encoding paused." if paused else "Encoding resumed.")

    def _on_queue_finished(self, success: bool, message: str) -> None:
        self._paused = False
        self._show_result = True
        self._set_busy(False)
        self.pause_button.setText("Pause")
        self.statusBar().showMessage(message)
        status_by_row = [self.jobs[row].status for row in self._active_rows]
        summary = " · ".join(
            f"{status_by_row.count(state)} {label}"
            for state, label in (
                (JobStatus.DONE, "clear"),
                (JobStatus.KEPT, "original kept"),
                (JobStatus.FAILED, "failed"),
                (JobStatus.SKIPPED, "skipped"),
                (JobStatus.CANCELLED, "cancelled"),
            )
            if state in status_by_row
        )
        self.pipe_caption.setText(summary or "Run ended")
        self.pipe_caption.setToolTip(message)
        report, self._running_report = self._running_report, None
        if report is None:
            return
        report.finish()
        self._report = report
        self.report_button.setEnabled(True)
        try:
            report.save(report.folders[0] if report.folders else logs_directory())
        except OSError:
            try:
                report.save(logs_directory())
            except OSError:
                self.statusBar().showMessage("Report could not be saved. Use Report to copy it.")
        self._refresh_history()
        complete = all(state in {JobStatus.DONE, JobStatus.KEPT} for state in status_by_row)
        title = "Queue complete!" if complete else "Queue ended"
        if complete and JobStatus.DONE not in status_by_row:
            title = "Original kept" if len(status_by_row) == 1 else "Originals kept"
            self.statusBar().showMessage(report.jobs[0].message)
        self.hero.title.setText(title)
        self.hero.subtitle.setText(report.summary)
        self.hero.subtitle.setToolTip(report.summary)
        self.hero.motion.set_state("done" if complete else "failed")
        if self._closing:
            return
        if complete:
            self.feedback.cue("batch")
            if self.feedback.open_folder.isChecked() and report.folders:
                self._reveal(report.folders[-1])
        elif JobStatus.FAILED not in status_by_row:
            self.feedback.cue("error")
        if (self.isMinimized() and self.feedback.master.isChecked() and self.feedback.volume.value()
                and self.feedback.checks["batch" if complete else "error"].isChecked()
                and QSystemTrayIcon.isSystemTrayAvailable()):
            self._tray.showMessage(
                "PixelPipe finished" if complete else "PixelPipe stopped",
                message,
                QSystemTrayIcon.MessageIcon.Information if complete else QSystemTrayIcon.MessageIcon.Warning,
                7000,
            )

    def _show_report(self) -> None:
        report = self._report
        if not report:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Run report")
        dialog.resize(780, 500)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit(report.text)
        text.setReadOnly(True)
        layout.addWidget(text)
        if report.path:
            path = QLabel(f"Saved to {report.path}")
            path.setTextFormat(Qt.TextFormat.PlainText)
            path.setWordWrap(True)
            path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(path)
        if report.folders:
            destinations = QHBoxLayout()
            folders = QComboBox()
            folders.addItems([str(folder) for folder in report.folders])
            folders.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            destinations.addWidget(folders, 1)
            reveal = QPushButton("Open folder")
            reveal.clicked.connect(lambda: self._reveal(Path(folders.currentText())))
            destinations.addWidget(reveal)
            layout.addLayout(destinations)
        controls = QHBoxLayout()
        copy = QPushButton("Copy report")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(report.text))
        controls.addWidget(copy)
        if report.archives and getattr(QFile, "supportsMoveToTrash", lambda: False)():
            recycle = QPushButton("Recycle archived originals…")
            recycle.clicked.connect(lambda: self._recycle_archives(dialog, report))
            controls.addWidget(recycle)
        controls.addStretch()
        close = QPushButton("Done")
        close.clicked.connect(dialog.accept)
        close.setObjectName("primaryButton")
        controls.addWidget(close)
        layout.addLayout(controls)
        dialog.exec()
        dialog.deleteLater()

    @staticmethod
    def _recycle_archives(parent: QDialog, report: RunReport) -> None:
        entries = [item for item in report.archives if item.safe_to_recycle()]
        if not entries:
            QMessageBox.information(parent, "No matching originals", "No unchanged archived files remain.")
            return
        confirm = QMessageBox(parent)
        confirm.setWindowTitle("Recycle originals?")
        confirm.setText(f"Send {len(entries)} archived original(s) from this run to the Recycle Bin?")
        confirm.setInformativeText("Check the encoded videos first. Expand Details to review the paths.")
        confirm.setDetailedText("\n".join(str(item.source) for item in entries))
        confirm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        confirm.setDefaultButton(QMessageBox.StandardButton.No)
        if confirm.exec() != QMessageBox.StandardButton.Yes:
            return
        moved = sum(1 for entry in entries if entry.safe_to_recycle() and QFile(str(entry.source)).moveToTrash())
        QMessageBox.information(parent, "Archived originals", f"Recycled {moved} of {len(entries)} originals.")

    def toggle_pause(self) -> None:
        if self._encoder_thread:
            self._encoder_thread.toggle_pause()

    def skip_current(self) -> None:
        if self._encoder_thread and self._encoder_thread.isRunning():
            if self._encoder_thread.skip_current():
                self.statusBar().showMessage("Skipping the current file...")

    def cancel_encoding(self) -> None:
        if not self._encoder_thread or not self._encoder_thread.isRunning():
            return
        answer = QMessageBox.question(
            self,
            "Cancel encoding?",
            "The current partial output will be removed. Completed files will be kept.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._encoder_thread.request_cancel()

    def open_output_folder(self) -> None:
        output_text = self.settings_panel.output_edit.text().strip()
        if output_text:
            destination = Path(output_text)
        else:
            completed = next((job.output for job in reversed(self.jobs)
                              if job.status == JobStatus.DONE and job.output), None)
            destination = completed.parent if completed else (self.jobs[0].source.parent if self.jobs else Path.home())
        self._reveal(destination)

    def _reveal(self, destination: Path) -> None:
        if not destination.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(destination))):
            self.statusBar().showMessage(f"Could not open folder: {destination}", 7000)

    def closeEvent(self, event: QCloseEvent) -> None:
        if dialog := getattr(self, "_active_ffmpeg_dialog", None):
            self._close_after_ffmpeg_lookup = True
            dialog.reject()
            event.ignore()
            return
        if getattr(self, "_ffmpeg_lookup", None) is not None:
            self._close_after_ffmpeg_lookup = True
            self.statusBar().showMessage("Waiting for FFmpeg detection to finish...")
            event.ignore()
            return
        if not self._closing and self._encoder_thread and self._encoder_thread.isRunning():
            answer = QMessageBox.question(
                self,
                "Exit PixelPipe?",
                "Encoding is still running. Exit and cancel the queue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._encoder_thread.request_cancel()
        self._closing = True
        self._startup_timer.stop()
        if self._probe_thread and self._probe_thread.isRunning():
            self._probe_thread.requestInterruption()
        if self._queue_busy or any(t and t.isRunning() for t in (self._probe_thread, self._encoder_thread)):
            self.setEnabled(False)
            self.statusBar().showMessage("Stopping safely…")
            event.ignore()
            QTimer.singleShot(100, self.close)
            return
        if "--smoke-test" not in sys.argv:
            self.settings_panel.save()
            self.feedback.save(self.settings)
        self.feedback.board.stop()
        self._tray.hide()
        self.agent_drawer.stop()
        event.accept()

    def _set_busy(self, busy: bool) -> None:
        self._queue_busy = busy
        for widget in (
            self.add_files_button,
            self.add_folder_button,
            self.remove_button,
            self.settings_panel,
            self.start_button,
            self.scope,
            self.range_button,
            self.hero._dependency_button,
        ):
            widget.setEnabled(not busy)
        self.pause_button.setEnabled(busy)
        self.skip_button.setEnabled(busy)
        self.cancel_button.setEnabled(busy)
        self.open_output_button.setEnabled(bool(self.jobs))
        self.report_button.setEnabled(not busy and self._report is not None)
        if not busy:
            self._update_controls()

    def _scope_changed(self) -> None:
        self._show_result = False
        self._update_controls()

    def _plan_summary(self, eligible: list[tuple[int, EncodeJob]]) -> str:
        settings = self.settings_panel.collect()
        estimates = []
        compact = protected = 0
        guard_likely = False
        for row, job in eligible:
            size = self._input_sizes.get(job.source, 0)
            plan = plan_size(job.metadata, settings, size)
            compact += plan.lean
            protected += bool(plan.keep_reason)
            label = "Target" if settings.target_reduction else "Estimate"
            forecast = f"{label}: {size_text(plan.estimate)}" if plan.estimate else "Size unknown"
            if plan.keep_reason:
                forecast = plan.keep_reason
            elif settings.never_increase and plan.estimate and plan.estimate >= size > 0:
                guard_likely = True
                forecast = f"First pass: {size_text(plan.estimate)} · only smaller files will be saved"
            estimates.append(plan.estimate)
            item = self.table.item(row, 1)
            if item is not None:
                item.setToolTip(f"{plan.note}\n{forecast}")
        details = []
        if protected:
            details.append(f"{protected} will keep original")
        elif guard_likely:
            details.append("Only smaller files will be saved")
        elif all(estimates):
            estimate = size_text(sum(estimates))
            details.append(f"Target ≤ {estimate}" if settings.target_reduction else f"Est. ~{estimate}")
        if compact:
            details.append(f"{compact} already compact")
        if settings.target_reduction >= 40 and compact:
            details.append("Quality at risk")
        return "   ·   ".join(details)

    def _update_controls(self) -> None:
        if self._queue_busy:
            return
        analyzing = bool(self._waiting_paths or (self._probe_thread and self._probe_thread.isRunning()))
        eligible = self.eligible_jobs()
        self.start_button.setEnabled(bool(self.installation and eligible and not analyzing))
        self.scope.setEnabled(bool(self.jobs))
        self.range_button.setEnabled(bool(self.jobs))
        if not analyzing and not self._show_result:
            count = len(eligible)
            total = sum(self._input_sizes.get(job.source, 0) for _, job in eligible)
            if not self.jobs:
                self.hero.title.setText("Ready for your videos")
                self.hero.subtitle.setText("Drop videos or folders to build your queue.")
                self.overall_progress.setValue(0)
                self.pipe_caption.setText("Ready for a new run")
            else:
                self.hero.title.setText(f"{count} video{'s' if count != 1 else ''} ready")
                summary = size_text(total)
                try:
                    if eligible and (detail := self._plan_summary(eligible)):
                        summary += f"   ·   {detail}"
                except ValueError as error:
                    summary = str(error)
                    self.start_button.setEnabled(False)
                if self._previous:
                    summary += f"   ·   {len(self._previous)} with output"
                if not count:
                    summary = ("Select rows or change the queue filter." if any(job.metadata for job in self.jobs)
                               else "No readable video. Check the status column for details.")
                self.hero.subtitle.setText(summary)
            self.hero.subtitle.setToolTip(self.hero.subtitle.text())
        self.remove_button.setEnabled(bool(self.jobs))
        self.open_output_button.setEnabled(bool(self.jobs))
        self.pause_button.setEnabled(False)
        self.skip_button.setEnabled(False)
        self.cancel_button.setEnabled(False)

    def _selected_output(self) -> Path | None:
        rows = self.table.selectionModel().selectedRows()
        if len(rows) != 1 or rows[0].row() >= len(self.jobs):
            return None
        job = self.jobs[rows[0].row()]
        return job.output if job.status == JobStatus.DONE else None

    def _update_open_file_button(self) -> None:
        self.open_file_button.setEnabled(self._selected_output() is not None)

    def _open_selected_file(self) -> None:
        output = self._selected_output()
        if output is not None and (
            not output.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(output)))
        ):
            self.statusBar().showMessage("The selected output could not be opened.", 6000)

    def _row_for_path(self, path: Path) -> int | None:
        resolved = path.resolve()
        return next((index for index, job in enumerate(self.jobs) if job.source == resolved), None)

    def _set_table_status(self, row: int, status: str, message: str) -> None:
        item = self.table.item(row, 7)
        item.setData(Qt.ItemDataRole.UserRole, status)
        item.setText(status)
        item.setToolTip(message)
        self._paint_status(row, status)

    def _paint_status(self, row: int, status: str) -> None:
        item = self.table.item(row, 7)
        item.setForeground(STATUS_COLORS.get(status, QColor(DARK["secondary"])))


def _select_data(combo: QComboBox, value: object) -> None:
    index = combo.findData(getattr(value, "value", value))
    if index >= 0:
        combo.setCurrentIndex(index)


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).lower() in {"1", "true", "yes"}


def _safe_enum(enum_type: type, value: object, default: object) -> object:
    try:
        return enum_type(value)
    except (TypeError, ValueError):
        return default


def _duration_text(seconds: float) -> str:
    total = max(int(round(seconds)), 0)
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:d}:{seconds:02d}"
