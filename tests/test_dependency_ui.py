import os
from threading import Event

import pytest
from PySide6.QtCore import QElapsedTimer, QSettings, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from pixelpipe import ui, workers
from pixelpipe.dependencies import DependencyError, FFmpegInstallation, InstallationCancelled


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def _process_until(predicate, timeout=3000):
    elapsed = QElapsedTimer()
    elapsed.start()
    while not predicate() and elapsed.elapsed() < timeout:
        QTest.qWait(20)
    assert predicate()


def test_missing_ffmpeg_starts_automatic_setup_on_launch(app, monkeypatch, tmp_path):
    installation = FFmpegInstallation(
        tmp_path / "ffmpeg.exe", tmp_path / "ffprobe.exe", "ffmpeg version fixture", "test fixture"
    )
    starts = []

    def install(progress, cancel_event):
        starts.append(True)
        progress(100, "Ready")
        return installation

    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(ui, "QSettings", lambda *_args: settings)
    monkeypatch.setattr(ui, "locate_ffmpeg", lambda _path: None)
    monkeypatch.setattr(workers, "install_ffmpeg", install)
    window = ui.MainWindow()
    try:
        window.show()
        # If startup stopped at a manual dialog, reject it to fail the test
        # rather than hanging the nested event loop.
        timeout = QTimer(window)
        timeout.setSingleShot(True)
        timeout.timeout.connect(
            lambda: getattr(window, "_active_ffmpeg_dialog", None)
            and window._active_ffmpeg_dialog.reject()
        )
        timeout.start(2000)
        _process_until(lambda: window.installation is installation)
        assert starts == [True]
        assert settings.value("ffmpeg_directory") == str(installation.ffmpeg.parent)
    finally:
        window.close()


def test_offline_setup_reopens_retry_and_manual_choice(app, monkeypatch):
    def offline(**_kwargs):
        raise DependencyError("Network unavailable")

    monkeypatch.setattr(workers, "install_ffmpeg", offline)
    dialog = ui.FFmpegDialog(None)
    try:
        dialog.show()
        dialog._install_automatically()
        _process_until(lambda: dialog._install_thread is None)
        assert dialog.isVisible()
        assert dialog.install_button.text() == "Retry setup"
        assert dialog.choose_button.isEnabled()
        assert "Network unavailable" in dialog.message_label.text()
    finally:
        dialog.reject()


def test_setup_dialog_waits_for_worker_to_cancel_before_closing(app, monkeypatch):
    cancellation_seen = Event()
    cleanup_allowed = Event()

    def install(progress, cancel_event):
        if cancel_event.wait(2):
            cancellation_seen.set()
        cleanup_allowed.wait(2)
        raise InstallationCancelled("Cancelled")

    monkeypatch.setattr(workers, "install_ffmpeg", install)
    dialog = ui.FFmpegDialog(None)
    try:
        dialog.show()
        dialog._install_automatically()
        dialog.reject()
        assert dialog.isVisible()
        assert "Cancelling" in dialog.message_label.text()
        _process_until(cancellation_seen.is_set)
    finally:
        cleanup_allowed.set()
        _process_until(lambda: dialog._install_thread is None)
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert not dialog.isVisible()
