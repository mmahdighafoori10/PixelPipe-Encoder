import os
from pathlib import Path

import pytest
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from pixelpipe import banner_motion
from pixelpipe.banner_motion import BannerMotion


@pytest.fixture(scope="module")
def application():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


@pytest.fixture
def animation(application, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(banner_motion, "monotonic", lambda: clock[0])
    monkeypatch.setattr(banner_motion, "_has_animation_headroom", lambda: True)
    monkeypatch.setattr(banner_motion, "_system_reduces_motion", lambda _widget: False)
    monkeypatch.setattr(banner_motion.psutil, "cpu_percent", lambda: 5)
    window = QWidget()
    banner = QWidget(window)
    window.resize(980, 500)
    banner.resize(944, 172)
    motion = BannerMotion(banner)
    window.show()
    application.processEvents()
    yield motion, window, clock
    window.close()
    application.processEvents()


def test_motion_pauses_and_releases_timer_when_hidden(animation):
    motion, window, _ = animation
    assert not motion._timer.isActive()
    motion.set_state("encoding", 30)
    assert motion._timer.isActive()
    motion.set_state("paused")
    assert not motion._timer.isActive()
    motion.set_state("encoding", 30)
    window.hide()
    assert not motion._timer.isActive()
    window.show()
    assert motion._timer.isActive()
    window.showMinimized()
    assert not motion._timer.isActive()


def test_start_and_completion_pulses_stop(animation):
    motion, _, clock = animation
    for state in ("start", "verify", "done", "failed"):
        motion.set_state(state)
        assert motion._timer.isActive()
        clock[0] += 1.0 if state == "start" else 0.3
        motion._step()
        assert not motion._timer.isActive()


def test_start_pulse_waits_for_first_visible_frame(animation):
    motion, window, clock = animation
    window.hide()
    motion.set_state("start")
    clock[0] += 1
    window.show()
    assert motion._timer.isActive()
    clock[0] += 1
    window.hide()
    window.show()
    assert not motion._timer.isActive()


def test_automatic_throttling_and_recovery(animation, monkeypatch):
    motion, _, clock = animation
    motion.set_state("encoding")
    assert motion._timer.interval() == 44
    monkeypatch.setattr(banner_motion.psutil, "cpu_percent", lambda: 92)
    clock[0] += 2
    motion._step()
    assert motion._under_load
    assert motion._timer.interval() > 1000
    monkeypatch.setattr(banner_motion.psutil, "cpu_percent", lambda: 58)
    clock[0] += 2
    motion._step()
    assert not motion._under_load
    assert motion._timer.interval() == 44


def test_disabled_and_reduced_motion_leave_art_static(animation):
    motion, _, _ = animation
    motion._headroom = False
    motion.set_state("encoding")
    assert not motion._timer.isActive()
    motion.set_mode("on")
    assert motion._timer.isActive()
    motion.set_mode("off")
    assert not motion._timer.isActive()
    motion._motion_reduced = True
    motion.set_mode("on")
    assert not motion._timer.isActive()


def test_animation_draws_pixels_on_cached_banner(animation):
    motion, _, clock = animation
    art = QPixmap(str(Path(__file__).resolve().parents[1] / "assets" / "splash.png"))

    def render():
        frame = QImage(motion._banner.size(), QImage.Format.Format_RGB32)
        frame.fill(0)
        painter = QPainter(frame)
        try:
            motion.paint_background(painter, art)
            motion.paint(painter)
        finally:
            painter.end()
        return frame

    background = render()
    cache_id = motion._background.cacheKey()
    motion.set_state("encoding", 65)
    first = render()
    clock[0] += 0.19
    second = render()
    assert first != background
    assert second != first
    assert motion._background.cacheKey() == cache_id
    motion.set_mode("off")
    assert render() == background
