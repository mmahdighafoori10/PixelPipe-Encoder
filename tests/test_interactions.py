from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pixelpipe.models import EncodeJob
from pixelpipe.ui import MainWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, monkeypatch):
    monkeypatch.setattr(MainWindow, "_initial_dependency_check", lambda self: None)
    window = MainWindow()
    window.show()
    window.activateWindow()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


def add_rows(window, *sources):
    for source in sources:
        job = EncodeJob(Path(source))
        window.jobs.append(job)
        window._append_job_row(job)
    window.queue_stack.setCurrentWidget(window.table)


@pytest.mark.parametrize("surface", ["drop_area", "viewport", "header", "central", "window"])
def test_drop_routed_to_same_import_handler(window, tmp_path, surface):
    calls = []
    window.add_paths = calls.append
    if surface == "drop_area":
        target = window.drop_area
    elif surface == "central":
        target = window.centralWidget()
    elif surface == "window":
        target = window
    elif surface == "header":
        add_rows(window, "queued.mp4")
        target = window.table.horizontalHeader().viewport()
    else:
        add_rows(window, *(f"queued-{i}.mp4" for i in range(60)))
        window.table.scrollToBottom()
        assert window.table.verticalScrollBar().value() > 0
        target = window.table.viewport()

    media = QMimeData()
    paths = [tmp_path / "with spaces.mp4", tmp_path]
    media.setUrls([*(QUrl.fromLocalFile(str(path)) for path in paths), QUrl("https://example.com/video.mp4")])
    arguments = (Qt.DropAction.CopyAction, media, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    enter = QDragEnterEvent(QPoint(2, 2), *arguments)
    QApplication.sendEvent(target, enter)
    assert enter.isAccepted()
    assert window.queue_interactions.overlay.isVisible()
    move = QDragMoveEvent(QPoint(2, 2), *arguments)
    QApplication.sendEvent(target, move)
    assert move.isAccepted()
    drop = QDropEvent(QPointF(2, 2), *arguments)
    QApplication.sendEvent(target, drop)
    assert drop.isAccepted()
    assert len(calls) == 1
    assert [Path(path) for path in calls[0]] == paths
    assert window.queue_interactions.overlay.isHidden()


@pytest.mark.parametrize("key", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
def test_remove_selected_rows_with_queue_shortcut(window, key):
    add_rows(window, "a.mp4", "b.mp4", "c.mp4")
    selection = window.table.selectionModel()
    flags = selection.SelectionFlag.Select | selection.SelectionFlag.Rows
    for row in (0, 2):
        selection.select(window.table.model().index(row, 0), flags)
    window.table.setFocus()
    QApplication.processEvents()
    QTest.keyClick(window.table, key)
    assert [job.source.name for job in window.jobs] == ["b.mp4"]
    assert window.table.rowCount() == 1


def test_delete_in_fps_field_does_not_remove_queue_row(window):
    add_rows(window, "a.mp4")
    window.table.selectRow(0)
    field = window.settings_panel.fps_combo.lineEdit()
    field.setText("123")
    field.setCursorPosition(0)
    field.setFocus()
    QTest.keyClick(field, Qt.Key.Key_Delete)
    assert len(window.jobs) == 1
    assert field.text() == "23"


def test_running_queue_rejects_drop_and_deletion(window, tmp_path):
    add_rows(window, "queued.mp4")
    window.table.selectRow(0)
    window.table.setFocus()
    window._set_busy(True)
    calls = []
    window.add_paths = calls.append
    target = window.table.viewport()
    media = QMimeData()
    media.setUrls([QUrl.fromLocalFile(str(tmp_path / "new.mp4"))])
    arguments = (Qt.DropAction.CopyAction, media, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    enter = QDragEnterEvent(QPoint(2, 2), *arguments)
    QApplication.sendEvent(target, enter)
    assert enter.dropAction() == Qt.DropAction.IgnoreAction
    assert "after the queue stops" in window.queue_interactions.overlay.text()
    drop = QDropEvent(QPointF(2, 2), *arguments)
    QApplication.sendEvent(target, drop)
    assert not drop.isAccepted()
    assert calls == []
    assert window.queue_interactions.overlay.isHidden()
    QTest.keyClick(window.table, Qt.Key.Key_Delete)
    assert len(window.jobs) == 1
    assert "Skip current" in window.statusBar().currentMessage()
