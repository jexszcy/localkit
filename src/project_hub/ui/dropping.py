"""Let a page take files or folders dragged from Explorer."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QWidget


class _DropFilter(QObject):
    def __init__(self, page: QWidget, take: Callable[[Path], None]) -> None:
        super().__init__(page)
        self._take = take

    def eventFilter(self, page, event) -> bool:  # noqa: N802 (Qt override)
        if event.type() not in (QEvent.Type.DragEnter, QEvent.Type.Drop) or getattr(page, "_busy", False):
            return False
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if not paths:
            return False
        event.setDropAction(Qt.DropAction.CopyAction)  # never let Explorer "move" the original
        event.accept()
        if event.type() == QEvent.Type.Drop:
            self._take(paths[0])
        return True


def accept_drop(page: QWidget, take: Callable[[Path], None]) -> None:
    page.setAcceptDrops(True)
    page.installEventFilter(_DropFilter(page, take))
