"""Low-cost artwork feedback for the hero banner."""
from __future__ import annotations

import ctypes
import os
import sys
from math import isfinite
from time import monotonic

import psutil
from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QStyle, QWidget


# The centre lines of the two visible transparent tubes in splash.png.
_PIPES = (((1068, 467), (1289, 392)), ((1203, 566), (1390, 504)))
_ART_WIDTH, _ART_HEIGHT = 1672, 941
_FRAME_INTERVAL_MS = 44
_LOAD_CHECK_INTERVAL = 1.4
_PULSE_SECONDS = {"start": 0.92, "verify": 0.24, "done": 0.28, "failed": 0.24}
_PARTICLE_COLORS = {
    "start": QColor("#94DCFF"),
    "encoding": QColor("#FFC961"),
    "verify": QColor("#9EE7FF"),
    "done": QColor("#8FF5B9"),
    "failed": QColor("#FFA193"),
}


def _system_reduces_motion(widget: QWidget) -> bool:
    if os.environ.get("PIXELPIPE_REDUCE_MOTION", "").lower() in {"1", "true", "yes"}:
        return True
    if not widget.style().styleHint(QStyle.StyleHint.SH_Widget_Animate):
        return True
    accessibility = getattr(QApplication.styleHints(), "accessibility", None)
    if accessibility is not None and hasattr(Qt, "MotionPreference"):
        if accessibility().motionPreference() == Qt.MotionPreference.ReducedMotion:
            return True
    if sys.platform == "win32":
        enabled = ctypes.c_int()
        try:
            # SPI_GETCLIENTAREAANIMATION reflects the Windows animation effects setting.
            if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
                return not enabled.value
        except AttributeError:
            pass
    return False


def _has_animation_headroom() -> bool:
    try:
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        return (
            (psutil.cpu_count() or 1) >= 4
            and psutil.virtual_memory().total >= 6 * 1024**3
            and (battery is None or battery.power_plugged)
        )
    except (OSError, psutil.Error):
        return False


class BannerMotion(QObject):
    """Paint a few pixel sprites inside the artwork, without moving the UI."""

    def __init__(self, banner: QWidget) -> None:
        super().__init__(banner)
        self._banner = banner
        self._window: QWidget | None = None
        self._state = "idle"
        self._mode = "auto"
        self._progress = 0.0
        self._started = monotonic()
        self._startup_pending = False
        self._last_sample = 0.0
        self._under_load = False
        self._headroom = _has_animation_headroom()
        self._motion_reduced = _system_reduces_motion(banner)
        self._background = QPixmap()
        self._background_key: tuple[int, int, float, int] | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(_FRAME_INTERVAL_MS)
        self._timer.timeout.connect(self._step)
        banner.installEventFilter(self)
        accessibility = getattr(QApplication.styleHints(), "accessibility", None)
        if accessibility is not None:
            changed = getattr(accessibility(), "motionPreferenceChanged", None)
            if changed is not None:
                changed.connect(self._preferences_changed)

    def set_mode(self, mode: str) -> None:
        if mode not in {"auto", "off", "on"}:
            raise ValueError(f"Unknown motion mode: {mode}")
        if mode != self._mode:
            self._mode = mode
            self._refresh(force=True)

    def set_state(self, state: str, progress: float = 0) -> None:
        if state not in {"idle", "paused", *_PARTICLE_COLORS}:
            raise ValueError(f"Unknown banner state: {state}")
        self._progress = min(max(progress, 0.0), 100.0) if isfinite(progress) else 0.0
        if self._state != state:
            self._state = state
            self._started = monotonic()
            self._startup_pending = state == "start" and not self._banner.isVisible()
            self._refresh(force=True)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        kind = event.type()
        if watched is self._banner and kind == QEvent.Type.Show:
            if self._startup_pending:
                self._started = monotonic()
                self._startup_pending = False
            window = self._banner.window()
            if window is not self._window:
                if self._window is not None and self._window is not self._banner:
                    self._window.removeEventFilter(self)
                self._window = window
                if window is not self._banner:
                    window.installEventFilter(self)
            self._refresh_preferences()
            self._refresh(force=True)
        elif kind == QEvent.Type.Hide:
            self._timer.stop()
        elif kind in (QEvent.Type.WindowActivate, QEvent.Type.StyleChange, QEvent.Type.WindowStateChange):
            self._refresh_preferences()
            self._refresh(force=True)
        return super().eventFilter(watched, event)

    def _refresh_preferences(self) -> None:
        self._motion_reduced = _system_reduces_motion(self._banner)
        self._headroom = _has_animation_headroom()

    def _preferences_changed(self, *_change: object) -> None:
        self._refresh_preferences()
        self._refresh(force=True)

    def _can_animate(self, now: float) -> bool:
        if (
            self._mode == "off"
            or self._motion_reduced
            or not self._banner.isVisible()
            or self._banner.window().isMinimized()
            or (self._mode == "auto" and not self._headroom)
        ):
            return False
        if self._state == "encoding":
            return True
        return now - self._started < _PULSE_SECONDS.get(self._state, 0.0)

    def _step(self) -> None:
        self._refresh()

    def _refresh(self, *, force: bool = False) -> None:
        now = monotonic()
        can_animate = self._can_animate(now)
        was_running = self._timer.isActive()
        was_under_load = self._under_load
        if can_animate:
            if self._mode == "auto" and now - self._last_sample >= _LOAD_CHECK_INTERVAL:
                try:
                    cpu_load = psutil.cpu_percent()
                    # Hysteresis prevents flicker as load fluctuates near the limit.
                    self._under_load = cpu_load >= (75 if self._under_load else 87)
                except (OSError, psutil.Error):
                    self._under_load = True
                self._last_sample = now
            throttled = self._mode == "auto" and self._under_load
            interval = (
                round(_LOAD_CHECK_INTERVAL * 1000)
                if throttled and self._state == "encoding"
                else _FRAME_INTERVAL_MS
            )
            if self._timer.interval() != interval:
                self._timer.setInterval(interval)
            if not was_running:
                self._timer.start()
            if not throttled or force or not was_under_load:
                self._banner.update(self._paint_region())
        else:
            self._timer.stop()
            if was_running or force:
                self._banner.update(self._paint_region())

    def _paint_region(self) -> QRect:
        first = self._map_point(1038, 375)
        last = self._map_point(1422, 587)
        region = QRectF(first, last).adjusted(-10, -10, 10, 10)
        return region.toAlignedRect().intersected(self._banner.rect())

    def _map_point(self, x: float, y: float) -> QPointF:
        width, height = self._banner.width(), self._banner.height()
        scale = max(width / _ART_WIDTH, height / _ART_HEIGHT)
        return QPointF(
            (x - _ART_WIDTH / 2) * scale + width / 2,
            (y - _ART_HEIGHT / 2) * scale + height / 2,
        )

    def paint_background(self, painter: QPainter, artwork: QPixmap) -> None:
        """Render the static crop and gradients once per size or DPI change."""
        width, height = self._banner.width(), self._banner.height()
        pixel_ratio = self._banner.devicePixelRatioF()
        key = (width, height, pixel_ratio, artwork.cacheKey())
        if key != self._background_key:
            pixel_size = QSize(round(width * pixel_ratio), round(height * pixel_ratio))
            self._background = QPixmap(pixel_size)
            self._background.setDevicePixelRatio(pixel_ratio)
            self._background.fill(QColor("#041023"))
            cache_painter = QPainter(self._background)
            try:
                if not artwork.isNull():
                    scale = max(width / artwork.width(), height / artwork.height())
                    drawn_width, drawn_height = artwork.width() * scale, artwork.height() * scale
                    target = QRectF(
                        (width - drawn_width) / 2, (height - drawn_height) / 2,
                        drawn_width, drawn_height,
                    )
                    cache_painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                    cache_painter.drawPixmap(target, artwork, QRectF(artwork.rect()))
                gradient = QLinearGradient(0, 0, width, 0)
                gradient.setColorAt(0.0, QColor(4, 16, 35, 245))
                gradient.setColorAt(0.58, QColor(4, 16, 35, 215))
                gradient.setColorAt(1.0, QColor(4, 16, 35, 75))
                cache_painter.fillRect(QRect(0, 0, width, height), gradient)
            finally:
                cache_painter.end()
            self._background_key = key
        painter.drawPixmap(0, 0, self._background)

    def paint(self, painter: QPainter) -> None:
        now = monotonic()
        if not self._can_animate(now) or (self._mode == "auto" and self._under_load):
            return
        elapsed = now - self._started
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            if self._state == "encoding":
                self._paint_stream(painter, elapsed)
            else:
                self._paint_pulse(painter, elapsed / _PULSE_SECONDS[self._state])
        finally:
            painter.restore()

    def _paint_stream(self, painter: QPainter, elapsed: float) -> None:
        for lane, ((x0, y0), (x1, y1)) in enumerate(_PIPES):
            phase = (elapsed / 1.1 + lane * 0.31) % 1.0
            for index in range(5):
                position = (phase - index * 0.060) % 1.0
                envelope = min(position * 9, (1.0 - position) * 9, 1.0)
                offset = 4 * (index % 3 - 1)
                point = self._map_point(
                    x0 + (x1 - x0) * position,
                    y0 + (y1 - y0) * position + offset,
                )
                self._paint_pixel(
                    painter, point, size=4 if index == 0 else 3,
                    color=_PARTICLE_COLORS["encoding"],
                    opacity=envelope * (0.78 - index * 0.09 + self._progress * 0.001),
                )

    def _paint_pulse(self, painter: QPainter, phase: float) -> None:
        color = _PARTICLE_COLORS[self._state]
        for lane, ((x0, y0), (x1, y1)) in enumerate(_PIPES):
            x, y = x1, y1
            if self._state == "start":
                # One packet travels along each pipe on launch, then disappears.
                travel = 1 - (1 - phase) ** 2
                x, y = x0 + (x1 - x0) * travel, y0 + (y1 - y0) * travel
                for tail in range(1, 5):
                    fraction = travel - tail * 0.05
                    if fraction > 0:
                        trail = self._map_point(x0 + (x1 - x0) * fraction, y0 + (y1 - y0) * fraction)
                        self._paint_pixel(painter, trail, size=4, color=color,
                                          opacity=(1 - phase) * (1 - tail / 5))
            # A brief arcade-style glint on the pipe lip signals the state change.
            for dx, dy in ((13, 0), (0, 13), (-13, 0), (0, -13), (0, 0)):
                point = self._map_point(x + dx * phase, y + dy * phase)
                self._paint_pixel(
                    painter, point, size=4 if dx == dy else 2, color=color,
                    opacity=(1.0 - phase) * (0.96 - lane * 0.15),
                )

    @staticmethod
    def _paint_pixel(
        painter: QPainter, point: QPointF, *, size: int, color: QColor, opacity: float,
    ) -> None:
        center = point.toPoint()
        x, y = center.x() - size // 2, center.y() - size // 2
        painter.setOpacity(opacity * 0.19)
        painter.fillRect(x - 2, y - 2, size + 4, size + 4, color)
        painter.setOpacity(opacity)
        painter.fillRect(x, y, size, size, color)
