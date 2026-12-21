from __future__ import annotations

import sys

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from .paths import APP_NAME, resource_path
from .styles import APP_STYLE_SHEET, dark_palette
from .ui import MainWindow


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("PixelPipe")
    app.setWindowIcon(QIcon(str(resource_path("assets/app_icon.png"))))
    app.setStyle("Fusion")
    app.setPalette(dark_palette(app.palette()))
    app.setStyleSheet(APP_STYLE_SHEET)
    window = MainWindow()
    window.show()
    if "--smoke-test" in sys.argv:
        from .diagnostics import run_smoke_test

        result = run_smoke_test(app, window)
    else:
        result = app.exec()
    window.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return result


if __name__ == "__main__":
    raise SystemExit(main())

