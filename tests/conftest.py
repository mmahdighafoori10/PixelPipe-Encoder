"""GUI tests must never mutate the installed application's settings or open Explorer."""
import pytest


@pytest.fixture(autouse=True)
def isolate_desktop(request, monkeypatch, tmp_path):
    if request.module.__name__.split(".")[-1] not in {
        "test_interactions", "test_mcp", "test_batch_ui", "test_dependency_ui",
    }:
        return
    from PySide6.QtCore import QSettings
    from pixelpipe import ui
    settings = QSettings(str(tmp_path / "test.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(ui, "QSettings", lambda *_args: settings)
    monkeypatch.setattr(ui.QDesktopServices, "openUrl", lambda url: True)
    monkeypatch.setenv("PIXELPIPE_DATA_DIR", str(tmp_path / "app-data"))
