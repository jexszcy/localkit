"""Background folder-tree scan so search typing stays responsive."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, Signal

from ..core.planner import scan_tree


class TreeScanSignals(QObject):
    completed = Signal(int, object)
    failed = Signal(int, str)


class TreeScanTask(QRunnable):
    """Scans a folder tree off the UI thread and prepares the searchable index there too."""

    def __init__(
        self,
        generation: int,
        root: Path,
        cancel_event: threading.Event,
        signals: TreeScanSignals,
        prepare: Callable[[tuple, bool], object],
    ) -> None:
        super().__init__()
        self._generation = generation
        self._root = root
        self._cancel_event = cancel_event
        self._signals = signals
        self._prepare = prepare

    def run(self) -> None:
        try:
            entries, truncated = scan_tree(self._root, cancel_event=self._cancel_event)
            if self._cancel_event.is_set():
                return
            payload = self._prepare(entries, truncated)
        except Exception as exc:  # worker boundary: report instead of crashing the thread
            if not self._cancel_event.is_set():
                self._signals.failed.emit(self._generation, str(exc) or exc.__class__.__name__)
            return
        if not self._cancel_event.is_set():
            self._signals.completed.emit(self._generation, payload)
