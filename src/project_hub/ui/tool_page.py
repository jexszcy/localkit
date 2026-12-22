"""Shared frame for the smaller tools: top bar, card, in-app pickers, background job, status."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core.cleaner_files import Cancelled
from .file_browser import FileBrowser
from .folder_browser import FolderBrowser
from .motion import AnimatedButton, AnimatedStack
from .widgets import (
    busy_bar,
    content_card,
    label,
    project_bar,
    set_status,
    table_frame,
    when_on_screen,
)

_PATH_ROLE = Qt.ItemDataRole.UserRole

Work = Callable[[Callable[[], bool], Callable[[str], None]], object]


def button(text: str, slot: Callable[[], None], role: str = "small", tip: str = "") -> QPushButton:
    widget = AnimatedButton(text)
    widget.setProperty("role", role)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setToolTip(tip)
    widget.clicked.connect(lambda _checked=False: slot())
    return widget


def empty_card(title: str, body: str, action: QPushButton) -> QFrame:
    """The first step, in the middle of the page: what to do and one button that does it."""
    card = QFrame()
    card.setObjectName("emptyCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(32, 28, 32, 28)
    layout.setSpacing(10)
    layout.addStretch(1)
    for widget in (label(title, "emptyTitle"), label(body, "emptyBody", wrap=True)):
        widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(widget)
    layout.addSpacing(6)
    layout.addWidget(action, 0, Qt.AlignmentFlag.AlignCenter)
    layout.addStretch(1)
    return card


def _local_paths(event: QDragEnterEvent | QDropEvent) -> list[Path]:
    return [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]


class _Signals(QObject):
    done = Signal(int, object)
    failed = Signal(int, str)
    progress = Signal(int, str)


class _Job(QRunnable):
    def __init__(self, generation: int, work: Work, signals: _Signals, cancel: threading.Event) -> None:
        super().__init__()
        self._generation, self._work, self._signals, self._cancel = generation, work, signals, cancel

    def run(self) -> None:
        generation = self._generation
        try:
            result = self._work(self._cancel.is_set, lambda text: self._signals.progress.emit(generation, text))
        except Cancelled:
            self._signals.failed.emit(generation, "Stopped.")
        except Exception as exc:  # worker boundary: report instead of crashing the thread
            self._signals.failed.emit(generation, str(exc) or "Something went wrong.")
        else:
            self._signals.done.emit(generation, result)


class ToolPage(QWidget):
    """Subclasses fill self.body, then call finish_layout() with their main button."""

    back_requested = Signal()

    def __init__(self, title: str, icon: str, intro: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._busy = False
        self._generation = 0
        self._cancel = threading.Event()
        self._on_result: Callable[[object], None] | None = None
        self._job_button: QPushButton | None = None
        self._file_browser: FileBrowser | None = None
        self._folder_browser: FolderBrowser | None = None
        self._picked: Callable[[object], None] | None = None
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self.setAcceptDrops(True)
        self._signals = _Signals(self)
        self._signals.done.connect(self._job_done)
        self._signals.failed.connect(self._job_failed)
        self._signals.progress.connect(self._job_progress)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        bar, _back = project_bar(title, self.back_requested.emit, icon=icon)
        outer.addWidget(bar)
        wrap = QVBoxLayout()
        wrap.setContentsMargins(26, 18, 26, 20)
        outer.addLayout(wrap, 1)
        self.views = AnimatedStack()
        wrap.addWidget(self.views)
        card, self.body = content_card(flat=True)
        self.views.addWidget(card)
        self.body.addWidget(label(intro, "hint", wrap=True))

    def finish_layout(self, *buttons: QPushButton) -> None:
        """Busy bar, status line, Stop, and the page's action buttons along the bottom."""
        self._busy_bar = busy_bar()
        self.body.addWidget(self._busy_bar)
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.status = label("", "hint", wrap=True)
        foot.addWidget(self.status, 1)
        self._stop_btn = button("Stop", self.stop)
        self._stop_btn.hide()
        foot.addWidget(self._stop_btn)
        for widget in buttons:
            foot.addWidget(widget)
        self.body.addLayout(foot)

    def set_status(self, text: str, role: str = "hint") -> None:
        set_status(self.status, text, role)

    # ------------------------------------------------------------------ drag and drop

    def droppable(self, paths: list[Path]) -> list[Path]:
        """Which dragged items this tool takes. None unless a subclass says so."""
        return []

    def on_drop(self, paths: list[Path]) -> None:
        pass

    def _drop_targets(self, event: QDragEnterEvent | QDropEvent) -> list[Path]:
        if self._busy or self.views.currentIndex() != 0:
            return []
        return self.droppable(_local_paths(event))

    def _take(self, event: QDragEnterEvent | QDropEvent) -> None:
        # Always a copy: accepting a "move" would let Explorer delete the dragged original.
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._drop_targets(event):
            self._take(event)

    def dropEvent(self, event: QDropEvent) -> None:
        paths = self._drop_targets(event)
        if paths:
            self._take(event)
            self.on_drop(paths)

    # ------------------------------------------------------------------ pickers

    def pick_files(self, suffixes: tuple[str, ...], on_files: Callable[[list[Path]], None]) -> None:
        if self._file_browser is None:
            self._file_browser = FileBrowser(multi=True, suffixes=suffixes)
            self._file_browser.files_chosen.connect(self._chosen)
            self._file_browser.cancelled.connect(self._close_picker)
            self.views.addWidget(self._file_browser)
        self._picked = on_files
        self._file_browser.reset()
        self.views.setCurrentWidget(self._file_browser)
        self._file_browser.focus_table()

    def pick_folder(self, on_folder: Callable[[Path], None], start: Path | None = None) -> None:
        if self._folder_browser is None:
            self._folder_browser = FolderBrowser(choose_hint="Use this folder")
            self._folder_browser.folder_chosen.connect(self._chosen)
            self._folder_browser.cancelled.connect(self._close_picker)
            self.views.addWidget(self._folder_browser)
        self._picked = on_folder
        self._folder_browser.reset(start)
        self.views.setCurrentWidget(self._folder_browser)
        self._folder_browser.focus_list()

    def _chosen(self, value: object) -> None:
        callback = self._picked
        self._close_picker()
        if callback is not None:
            callback(value)

    def _close_picker(self) -> None:
        self._picked = None
        if self._file_browser is not None:
            self._file_browser.cancel_work()
        self.views.setCurrentIndex(0)

    # ------------------------------------------------------------------ jobs

    def run_job(self, trigger: QPushButton, work: Work, done: Callable[[object], None], message: str) -> bool:
        if self._busy:
            return False
        self._busy = True
        self._generation += 1
        self._cancel = threading.Event()
        self._on_result, self._job_button = done, trigger
        self.set_status(message)
        trigger.begin()
        self.busy_changed(True)
        self._pool.start(_Job(self._generation, work, self._signals, self._cancel))
        return True

    def stop(self) -> None:
        self._cancel.set()
        self.set_status("Stopping…")

    def busy_changed(self, busy: bool) -> None:
        """Override to enable and disable inputs; call super()."""
        self._busy_bar.setVisible(busy)
        self._stop_btn.setVisible(busy)

    def _job_progress(self, generation: int, text: str) -> None:
        if generation == self._generation:
            self.set_status(text)

    def _job_end(self, ok: bool) -> None:
        self._busy = False
        if self._job_button is not None:
            self._job_button.finish(ok)
        self.busy_changed(False)

    def _job_done(self, generation: int, result: object) -> None:
        if generation != self._generation:
            return
        self._job_end(True)
        if self._on_result is not None:
            handler = self._on_result
            when_on_screen(self, lambda: handler(result))

    def _job_failed(self, generation: int, message: str) -> None:
        if generation != self._generation:
            return
        self._job_end(False)
        self.set_status(message, "hint" if message == "Stopped." else "error")

    # ------------------------------------------------------------------ lifecycle

    def prepare(self) -> None:
        """Start the keyboard inside the tool, not on the sidebar."""
        self.focusNextChild()

    def cancel_work(self) -> None:
        """Leaving the page asks a running job to stop; its result still arrives here."""
        self._cancel.set()
        if self._file_browser is not None:
            self._file_browser.cancel_work()

    def shutdown(self) -> None:
        self._cancel.set()
        if self._file_browser is not None:
            self._file_browser.shutdown()
        self._pool.waitForDone(5000)


class FileList(QWidget):
    """The files a tool will work on: add with the in-app browser, reorder, remove."""

    changed = Signal()

    def __init__(
        self, page: ToolPage, suffixes: tuple[str, ...], *, title: str, ordered: bool = False
    ) -> None:
        super().__init__(page)
        self._ordered = ordered
        self.suffixes = tuple(suffix.lower() for suffix in suffixes)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = AnimatedStack()
        outer.addWidget(self.stack)
        self.stack.addWidget(empty_card(
            title, "Drop them here, or browse this PC.",
            button("Add files…", lambda: page.pick_files(suffixes, self.add), role="primary"),
        ))
        filled = QWidget()
        self.stack.addWidget(filled)
        self.changed.connect(lambda: self.stack.setCurrentIndex(1 if self.list.count() else 0))
        layout = QVBoxLayout(filled)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(button("Add files…", lambda: page.pick_files(suffixes, self.add)))
        row.addStretch(1)
        if ordered:
            row.addWidget(button("Move up", lambda: self._move(-1)))
            row.addWidget(button("Move down", lambda: self._move(1)))
        row.addWidget(button("Remove", self._remove, tip="Take the highlighted files off the list"))
        row.addWidget(button("Clear", self.clear))
        layout.addLayout(row)
        self.list = QListWidget()
        self.list.setAccessibleName("Files to work on")
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setFrameShape(QFrame.Shape.NoFrame)  # table_frame already draws the border
        self.list.itemSelectionChanged.connect(self.changed)
        for keys, where, slot in (
            ("Delete", self.list, self._remove),
            ("Ctrl+O", page, lambda: page.pick_files(suffixes, self.add)),
        ):
            shortcut = QShortcut(QKeySequence(keys), where)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)
        layout.addWidget(table_frame(self.list), 1)

    def accepted(self, paths: list[Path]) -> list[Path]:
        return [path for path in paths if path.suffix.lower().lstrip(".") in self.suffixes and path.is_file()]

    def paths(self) -> list[Path]:
        return [self.list.item(row).data(_PATH_ROLE) for row in range(self.list.count())]

    def current(self) -> Path | None:
        """The highlighted file, or the only one."""
        selected = self.list.selectedItems()
        if selected:
            return selected[0].data(_PATH_ROLE)
        return self.paths()[0] if self.list.count() == 1 else None

    def add(self, paths: list[Path]) -> None:
        have = set(self.paths())
        for path in paths:
            if path not in have:
                item = QListWidgetItem(str(path))
                item.setData(_PATH_ROLE, path)
                item.setToolTip(str(path))
                self.list.addItem(item)
        if self._ordered and self.list.count() and not self.list.selectedItems():
            self.list.setCurrentRow(0)  # single-file actions have a target straight away
        self.changed.emit()

    def clear(self) -> None:
        self.list.clear()
        self.changed.emit()

    def _remove(self) -> None:
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))
        self.changed.emit()

    def _move(self, step: int) -> None:
        row = self.list.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < self.list.count():
            return
        self.list.insertItem(target, self.list.takeItem(row))
        self.list.setCurrentRow(target)
        self.changed.emit()
