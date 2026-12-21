"""Short original cues. Rendering and playback stay off the encoder and UI threads."""
from __future__ import annotations

import io
import math
import queue
import struct
import subprocess
import sys
import tempfile
import threading
import wave
from functools import lru_cache

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel,
    QPushButton, QSlider, QVBoxLayout, QWidget,
)

# Frequencies in Hz, durations in milliseconds. Use a short decay on every note.
TUNES = {
    "start": ((349, 60), (523, 85)),
    "half": ((740, 65), (988, 115)),
    "file": ((523, 70), (659, 75), (880, 150)),
    "batch": ((440, 100), (587, 95), (740, 135), (659, 105), (988, 260)),
    "error": ((392, 110), (277, 170)),
    "pause": ((587, 70), (392, 95)),
    "resume": ((392, 70), (587, 95)),
    "import": ((622, 60), (830, 65)),
    "skip": ((415, 65), (311, 72)),
}
OPTIONS = {
    "half": "Halfway through each video",
    "file": "Video verified",
    "batch": "Queue complete",
    "error": "Errors or incomplete queue",
    "controls": "Import, start, pause and skip",
}


@lru_cache(maxsize=32)
def render_tone(event: str, volume: int) -> bytes:
    rate = 22050
    audio = io.BytesIO()
    pcm = bytearray()
    with wave.open(audio, "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", ""))
        for hz, duration in TUNES[event]:
            count = rate * duration // 1000
            for index in range(count):
                phase = math.tau * hz * index / rate
                envelope = min(1.0, index / 90, (count - index) / 280) * (1 - 0.6 * index / count)
                sample = math.sin(phase) + 0.2 * math.sin(phase * 3)
                pcm.extend(struct.pack("<h", round(145 * volume * envelope * sample)))
            pcm.extend(bytes(600))
        stream.writeframes(pcm)
    return audio.getvalue()


def _play(data: bytes) -> None:
    if sys.platform == "win32":
        import winsound
        winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
    elif sys.platform == "darwin":
        with tempfile.NamedTemporaryFile(suffix=".wav") as sound:
            sound.write(data)
            sound.flush()
            subprocess.run(["/usr/bin/afplay", sound.name], timeout=4, check=False)


class SoundBoard:
    def __init__(self) -> None:
        self._events: queue.Queue = queue.Queue(maxsize=6)
        self._thread = None

    def play(self, event: str, volume: int) -> None:
        if volume <= 0:
            return
        if not self._thread or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, daemon=True, name="PixelPipe cues")
            self._thread.start()
        if self._events.full():
            try:
                self._events.get_nowait()
            except queue.Empty:
                pass
        self._events.put_nowait((event, volume))

    def clear_pending(self) -> None:
        while True:
            try:
                self._events.get_nowait()
            except queue.Empty:
                break

    def stop(self) -> None:
        if self._thread:
            self.clear_pending()
            self._events.put_nowait(None)

    def _run(self) -> None:
        while item := self._events.get():
            try:
                _play(render_tone(*item))
            except (OSError, RuntimeError, subprocess.SubprocessError):
                continue


class FeedbackDialog(QDialog):
    def __init__(self, parent: QWidget, settings: QSettings) -> None:
        super().__init__(parent)
        self.setWindowTitle("Sound & motion")
        self.setMinimumWidth(420)
        self.board = SoundBoard()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        self.master = QCheckBox("Play PixelPipe sounds")
        self.master.setChecked(settings.value("app_sounds", True, type=bool))
        self.master.toggled.connect(lambda enabled: None if enabled else self.board.clear_pending())
        layout.addWidget(self.master)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(settings.value("cue_volume", 52, type=int))
        self.volume.setAccessibleName("Sound volume")
        level = QLabel()
        self.volume.valueChanged.connect(lambda value: level.setText(f"{value}%"))
        level.setText(f"{self.volume.value()}%")
        volume_row = QHBoxLayout()
        volume_row.addWidget(self.volume, 1)
        volume_row.addWidget(level)
        layout.addLayout(volume_row)
        self.checks = {}
        for key, label in OPTIONS.items():
            row = QHBoxLayout()
            check = QCheckBox(label)
            check.setChecked(settings.value("cue_" + key, key != "controls", type=bool))
            self.checks[key] = check
            row.addWidget(check, 1)
            preview = QPushButton("Test")
            preview.setAccessibleName("Test " + label.lower())
            preview.clicked.connect(lambda _, k=key: self.board.play(
                "start" if k == "controls" else k, self.volume.value()))
            row.addWidget(preview)
            layout.addLayout(row)
        self.motion = QComboBox()
        for text, mode in (("Auto · adapt to load", "auto"), ("On", "on"), ("Static", "off")):
            self.motion.addItem(text, mode)
        self.motion.setCurrentIndex(max(0, self.motion.findData(settings.value("motion", "auto"))))
        form = QFormLayout()
        form.addRow("Header animation", self.motion)
        layout.addLayout(form)
        self.open_folder = QCheckBox("Open destination after all videos succeed")
        self.open_folder.setChecked(settings.value("reveal_output", True, type=bool))
        layout.addWidget(self.open_folder)
        close = QPushButton("Done")
        close.setObjectName("primaryButton")
        close.clicked.connect(self.accept)
        layout.addWidget(close)
        self.finished.connect(lambda: self.save(settings))
        self.halfway: set[int] = set()

    def save(self, settings: QSettings) -> None:
        settings.setValue("app_sounds", self.master.isChecked())
        settings.setValue("motion", self.motion.currentData())
        settings.setValue("cue_volume", self.volume.value())
        settings.setValue("reveal_output", self.open_folder.isChecked())
        for key, check in self.checks.items():
            settings.setValue("cue_" + key, check.isChecked())

    def progress(self, index: int, percent: float) -> None:
        if percent >= 50 and index not in self.halfway:
            self.halfway.add(index)
            self.cue("half")

    def cue(self, event: str) -> None:
        if self.master.isChecked() and self.checks.get(event, self.checks["controls"]).isChecked():
            self.board.play(event, self.volume.value())
