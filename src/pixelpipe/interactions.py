from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QLabel, QWidget


class QueueInteractions(QObject):
    """Route file drops from all queue surfaces and scope deletion to the table."""

    def __init__(
        self,
        panel: QWidget,
        table: QWidget,
        import_paths: Callable[[list[str]], object],
        remove_selected: Callable[[], None],
        is_busy: Callable[[], bool],
    ) -> None:
        super().__init__(panel)
        self.panel = panel
        self.import_paths = import_paths
        self.is_busy = is_busy
        for surface in (panel, *panel.findChildren(QWidget)):
            self.attach(surface)

        self.overlay = QLabel(panel)
        self.overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.overlay.setWordWrap(True)
        self.overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.overlay.hide()

        self.shortcuts = []
        for key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            shortcut = QShortcut(QKeySequence(key), table)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(remove_selected)
            self.shortcuts.append(shortcut)

    def attach(self, surface: QWidget) -> None:
        surface.setAcceptDrops(True)
        surface.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.Resize and watched is self.panel:
            self.overlay.setGeometry(self.panel.rect())
        if kind == QEvent.Type.DragLeave:
            self.overlay.hide()
            return True
        if kind not in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            return super().eventFilter(watched, event)

        mime = event.mimeData()
        paths = (
            [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
            if mime is not None
            else []
        )
        if not paths or not event.possibleActions() & Qt.DropAction.CopyAction:
            self.overlay.hide()
            event.ignore()
            return True

        busy = self.is_busy()
        if kind == QEvent.Type.Drop:
            self.overlay.hide()
            if busy:
                event.ignore()
            else:
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
                self.import_paths(paths)
            return True

        self.show_overlay(busy)
        # Track the gesture even when the requested drop is disallowed, so
        # Qt delivers the corresponding leave event and clears the overlay.
        event.setDropAction(Qt.DropAction.IgnoreAction if busy else Qt.DropAction.CopyAction)
        event.accept()
        return True

    def show_overlay(self, busy: bool) -> None:
        self.overlay.setGeometry(self.panel.rect())
        self.overlay.setText(
            "Encoding in progress. Add files after the queue stops."
            if busy
            else "Pipe intake · Drop videos or folders"
        )
        color = "#F3BC45" if busy else "#72E3B1"
        self.overlay.setStyleSheet(
            f"background: rgba(7, 20, 38, 228); color: {color}; "
            f"border: 2px dashed {color}; border-radius: 12px; "
            "font-size: 15pt; font-weight: 700; padding: 18px;"
        )
        self.overlay.raise_()
        self.overlay.show()
