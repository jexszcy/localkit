"""In-app file browser used by the File Converter."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QBrush, QCloseEvent, QColor, QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.filekinds import broad_file_type, file_extension, format_size
from ..core.planner import TREE_SCAN_LIMIT
from ..core.search import tokens
from .browsing import Entry, list_entries, locations, open_with_default_app, plural, system_roots
from .file_icons import file_icon, folder_icon, kind_color
from .searching import HighlightDelegate
from .tree_scan import TreeScanSignals, TreeScanTask
from .widgets import label, setup_table, table_frame
from .motion import AnimatedButton, AnimatedStack

_MUTED = QColor("#5C6184")
_INK = QColor("#171A33")
_ACCENT = QColor("#2B2F52")
_ENTRY_ROLE = Qt.ItemDataRole.UserRole
_TREE_LOADING_MESSAGE = (
    "Searching this folder and its subfolders…\n"
    "Keep typing — results will appear as soon as the tree is ready."
)


@dataclass(frozen=True)
class _FileRow:
    entry: Entry
    label: str
    search_folded: str


def _entry_search_text(entry: Entry, relative: str = "", *, drives: bool = False) -> str:
    label = relative or entry.name
    if entry.is_dir:
        parts = [label, entry.name, "drive" if drives else "folder"]
    else:
        parts = [
            label,
            entry.name,
            broad_file_type(entry.path),
            format_size(entry.size),
            entry.path.suffix,
        ]
    if entry.modified > 0:
        parts.append(datetime.fromtimestamp(entry.modified).strftime("%Y-%m-%d"))
    return " ".join(parts).casefold()


def _prepare_tree(
    entries: tuple,
    truncated: bool,
    *,
    suffixes: tuple[str, ...],
) -> tuple[list[_FileRow], bool]:
    rows: list[_FileRow] = []
    for item in entries:
        if not item.is_dir and suffixes and file_extension(item.path) not in suffixes:
            continue
        entry = Entry(item.path, item.name, item.is_dir, item.size, item.modified)
        rows.append(_FileRow(entry, item.relative, _entry_search_text(entry, item.relative)))
    rows.sort(key=lambda row: row.label.casefold())
    return rows, truncated


class _FileTable(QTableWidget):
    open_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.open_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class FileBrowser(QWidget):
    """In-app file picker: navigate folders and choose a file without leaving the app."""

    file_chosen = Signal(object)
    files_chosen = Signal(object)
    cancelled = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        multi: bool = False,
        allow_folders: bool = False,
        suffixes: tuple[str, ...] = (),
        empty_hint: str = "",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("fileBrowser")
        self._current: Path | None = None
        self._entries: list[Entry] = []
        self._direct_rows: list[_FileRow] = []
        self._multi = multi
        self._allow_folders = allow_folders
        self._suffixes = tuple(suffix.lower().lstrip(".") for suffix in suffixes)
        self._empty_hint = empty_hint
        self._drives = False
        self._tree_rows: list[_FileRow] | None = None
        self._tree_truncated = False
        self._tree_loading = False
        self._tree_error = ""
        self._tree_generation = 0
        self._tree_cancel_event: threading.Event | None = None
        self._tree_pool = QThreadPool(self)
        self._tree_pool.setMaxThreadCount(1)
        self._tree_signals = TreeScanSignals(self)
        self._tree_signals.completed.connect(self._on_tree_ready)
        self._tree_signals.failed.connect(self._on_tree_failed)
        self._build_ui()
        escape = QShortcut(QKeySequence("Esc"), self)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        escape.activated.connect(self.cancelled.emit)

    # ------------------------------------------------------------------ UI setup

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        nav = QFrame()
        nav.setObjectName("card")
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(18, 12, 18, 13)
        nav_layout.setSpacing(8)

        nav_head = QHBoxLayout()
        nav_head.setContentsMargins(0, 0, 0, 0)
        nav_head.setSpacing(6)
        nav_head.addWidget(label("Files on this PC", "sectionTitle"))
        nav_head.addStretch(1)
        for key, text, location in locations():
            button = AnimatedButton(text)
            button.setProperty("role", "small")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setEnabled(bool(location) and Path(location).is_dir())
            if location:
                button.setToolTip(location)
                button.clicked.connect(lambda _checked=False, target=location: self._open_place(target))
            nav_head.addWidget(button)
            setattr(self, f"_{key}_btn", button)
        self._this_pc_btn = AnimatedButton("This PC")
        self._this_pc_btn.setProperty("role", "small")
        self._this_pc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._this_pc_btn.setToolTip("Show drives and locations")
        self._this_pc_btn.clicked.connect(lambda: self.open_folder(None))
        nav_head.addWidget(self._this_pc_btn)
        nav_layout.addLayout(nav_head)

        path_row = QHBoxLayout()
        path_row.setContentsMargins(0, 0, 0, 0)
        path_row.setSpacing(10)
        self._up_btn = AnimatedButton("Up")
        self._up_btn.setProperty("role", "small")
        self._up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._up_btn.setToolTip("Go up to the parent folder")
        self._up_btn.setEnabled(False)
        self._up_btn.clicked.connect(self._go_up)
        path_row.addWidget(self._up_btn)
        self._path_field = QLineEdit()
        self._path_field.setObjectName("pathField")
        self._path_field.setReadOnly(True)
        self._path_field.setAccessibleName("Browsing path")
        self._path_field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        path_row.addWidget(self._path_field, 1)
        nav_layout.addLayout(path_row)
        outer.addWidget(nav)

        contents = QFrame()
        contents.setObjectName("card")
        contents_layout = QVBoxLayout(contents)
        contents_layout.setContentsMargins(16, 14, 16, 16)
        contents_layout.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        head.addWidget(label("Files", "panelTitle"))
        head.addStretch(1)
        self._summary = label("", "hint")
        head.addWidget(self._summary)
        contents_layout.addLayout(head)

        self._search = QLineEdit()
        self._search.setObjectName("tableSearch")
        self._search.setPlaceholderText("Search this folder and subfolders…")
        self._search.setClearButtonEnabled(True)
        self._search.setAccessibleName("Search folder tree")
        self._search.setToolTip(
            "Search this folder and all subfolders by name, folder path, kind, size, or date. "
            "Every word must match."
        )
        self._search.textChanged.connect(self._search_changed)
        contents_layout.addWidget(self._search)

        self._stack = AnimatedStack()
        self._table = _FileTable(0, 4)
        self._table.setAccessibleName("Files in this folder")
        self._table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._table.setIconSize(QSize(20, 20))
        setup_table(
            self._table,
            ["Name", "Kind", "Size", "Modified"],
            [
                QHeaderView.ResizeMode.Stretch,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
            ],
        )
        if self._multi:
            self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.itemSelectionChanged.connect(self._selection_changed)
        self._table.cellDoubleClicked.connect(self._double_clicked)
        self._table.open_requested.connect(self._activate)
        self._delegate = HighlightDelegate(self._table)
        self._table.setItemDelegate(self._delegate)
        self._stack.addWidget(table_frame(self._table))

        message_frame = QFrame()
        message_frame.setObjectName("tableFrame")
        message_layout = QVBoxLayout(message_frame)
        message_layout.setContentsMargins(24, 20, 24, 20)
        message_layout.addStretch(1)
        self._message = label("", "muted", wrap=True)
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        message_layout.addWidget(self._message)
        message_layout.addStretch(1)
        self._stack.addWidget(message_frame)
        contents_layout.addWidget(self._stack, 1)
        outer.addWidget(contents, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)
        footer.setSpacing(10)
        if self._multi:
            hint = (
                "Double-click a folder to open it. Double-click a file to open it in its app. "
                "Select files or folders and click Add items to add them. Nothing is changed while browsing."
                if self._allow_folders
                else "Double-click a folder to open it. Double-click a file to open it in its app. "
                "Select files and click Add items to add them. Nothing is changed while browsing."
            )
        else:
            hint = (
                "Double-click a folder to open it. Double-click a file to open it in its app, or "
                "select a file and press Enter or click Choose to use it here. Nothing is changed while browsing."
            )
        footer.addWidget(label(hint, "hint", wrap=True), 1)
        self._cancel_btn = AnimatedButton("Cancel")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.clicked.connect(self.cancelled.emit)
        footer.addWidget(self._cancel_btn)
        self._choose_btn = AnimatedButton("Add items" if self._multi else "Choose file")
        self._choose_btn.setProperty("role", "primary")
        self._choose_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._choose_btn.setEnabled(False)
        self._choose_btn.clicked.connect(self._choose)
        footer.addWidget(self._choose_btn)
        outer.addLayout(footer)

    # -------------------------------------------------------------------- public

    def reset(self, start: Path | str | None = None) -> None:
        """Open the browser at start (or Documents/Home) with no file selected."""
        target: Path | None = None
        if start is not None:
            candidate = Path(start)
            if candidate.is_dir():
                target = candidate
        if target is None:
            for _key, _text, location in locations():
                if location and Path(location).is_dir():
                    target = Path(location)
                    break
        self.open_folder(target)
        self.focus_table()

    def open_folder(self, folder: Path | None) -> None:
        """Show a folder (or the drive list when folder is None) in the browser."""
        self._stop_tree_scan()
        self._tree_rows = None
        self._tree_truncated = False
        self._tree_error = ""
        self._current = folder
        path_text = "This PC — drives" if folder is None else str(folder)
        self._path_field.setText(path_text)
        self._path_field.setToolTip(path_text)
        self._path_field.setCursorPosition(0)
        self._up_btn.setEnabled(folder is not None)

        error: OSError | None = None
        entries: list[Entry] = []
        try:
            if folder is None:
                entries = [Entry(root, str(root), True, 0, 0.0) for root in system_roots()]
            else:
                entries = list_entries(folder)
                if self._suffixes:
                    entries = [
                        entry
                        for entry in entries
                        if entry.is_dir or file_extension(entry.path) in self._suffixes
                    ]
        except OSError as exc:
            error = exc
        self._entries = entries
        self._drives = folder is None
        self._direct_rows = [
            _FileRow(entry, entry.name, _entry_search_text(entry, drives=self._drives))
            for entry in entries
        ]
        self._clear_search()

        if error is not None:
            self._summary.setText("")
            self._message.setText(f"Couldn't read this folder:\n{error.strerror or error}")
            self._stack.setCurrentIndex(1)
            self._update_choose(None)
            return
        if not entries:
            self._summary.setText("")
            if folder is None:
                text = "No drives found."
            elif self._empty_hint:
                text = self._empty_hint
            else:
                text = "This folder is empty.\nOpen another folder or choose a different location."
            self._message.setText(text)
            self._stack.setCurrentIndex(1)
            self._update_choose(None)
            return

        self._render_entries()

    def focus_table(self) -> None:
        self._table.setFocus()

    # ---------------------------------------------------------------- navigation

    def _go_up(self) -> None:
        if self._current is None:
            return
        parent = self._current.parent
        self.open_folder(None if parent == self._current else parent)

    def _open_place(self, location: str) -> None:
        target = Path(location)
        if target.is_dir():
            self.open_folder(target)

    def _activate(self) -> None:
        entries = self._selected_entries()
        if not entries:
            return
        if len(entries) == 1 and entries[0].is_dir:
            self.open_folder(entries[0].path)
        else:
            self._choose()

    def _double_clicked(self, row: int, _column: int) -> None:
        item = self._table.item(row, 0)
        entry = item.data(_ENTRY_ROLE) if item is not None else None
        if not isinstance(entry, Entry):
            return
        if entry.is_dir:
            self.open_folder(entry.path)
        else:
            open_with_default_app(self, entry.path)

    def _selection_changed(self) -> None:
        self._update_choose(self._selected_entry())

    def _selected_entries(self) -> list[Entry]:
        rows = sorted({item.row() for item in self._table.selectedItems()})
        entries: list[Entry] = []
        for row in rows:
            item = self._table.item(row, 0)
            entry = item.data(_ENTRY_ROLE) if item is not None else None
            if isinstance(entry, Entry):
                entries.append(entry)
        return entries

    def _selected_entry(self) -> Entry | None:
        entries = self._selected_entries()
        return entries[0] if entries else None

    def cancel_work(self) -> None:
        """Stop any background tree scan when leaving the page."""
        self._stop_tree_scan()

    def shutdown(self) -> None:
        """Stop background scans before the widget is destroyed."""
        self._stop_tree_scan()
        self._tree_pool.clear()
        self._tree_pool.waitForDone(5000)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.shutdown()
        super().closeEvent(event)

    # -------------------------------------------------------------------- listing

    def _clear_search(self) -> None:
        self._search.blockSignals(True)
        self._search.clear()
        self._search.blockSignals(False)
        self._delegate.set_query("")

    def _start_tree_scan(self) -> None:
        if self._current is None:
            return
        self._stop_tree_scan()
        self._tree_error = ""
        generation = self._tree_generation
        cancel_event = threading.Event()
        self._tree_cancel_event = cancel_event
        self._tree_loading = True
        prepare = partial(_prepare_tree, suffixes=self._suffixes)
        self._tree_pool.start(
            TreeScanTask(generation, self._current, cancel_event, self._tree_signals, prepare)
        )

    def _stop_tree_scan(self) -> None:
        self._tree_generation += 1
        if self._tree_cancel_event is not None:
            self._tree_cancel_event.set()
            self._tree_cancel_event = None
        self._tree_loading = False

    @Slot(int, object)
    def _on_tree_ready(self, generation: int, payload: object) -> None:
        if generation != self._tree_generation:
            return
        self._tree_loading = False
        self._tree_cancel_event = None
        rows, truncated = payload
        self._tree_rows = rows
        self._tree_truncated = truncated
        if self._current is not None and self._search.text().strip():
            self._render_entries()

    @Slot(int, str)
    def _on_tree_failed(self, generation: int, message: str) -> None:
        if generation != self._tree_generation:
            return
        self._tree_loading = False
        self._tree_cancel_event = None
        self._tree_error = message
        if self._current is not None and self._search.text().strip():
            self._render_entries()

    def _show_message(self, summary: str, message: str, query: str = "", *, tooltip: str = "") -> None:
        self._summary.setText(summary)
        self._summary.setToolTip(tooltip)
        self._delegate.set_query(query)
        self._populate([], drives=self._drives)
        self._message.setText(message)
        self._stack.setCurrentIndex(1)

    def _render_entries(self) -> None:
        query = self._search.text().strip()
        if query and self._current is not None:
            if self._tree_rows is None:
                if self._tree_error:
                    self._show_message(
                        "Search unavailable",
                        f"Couldn't search this folder's subfolders:\n{self._tree_error}\n"
                        "Clear the search to list this folder again.",
                        query,
                        tooltip=f"Couldn't scan this folder's subfolders: {self._tree_error}",
                    )
                    return
                if self._tree_loading and self._stack.currentIndex() == 1:
                    return
                if not self._tree_loading:
                    self._start_tree_scan()
                self._show_message(
                    "Searching subfolders…",
                    _TREE_LOADING_MESSAGE,
                    query,
                    tooltip="Scanning this folder and all subfolders in the background. "
                    "Keep typing — results will appear as soon as the tree is ready.",
                )
                return
            candidates = self._tree_rows
        else:
            candidates = self._direct_rows
        words = tokens(query)
        total = len(candidates)
        rows = (
            [row for row in candidates if all(word in row.search_folded for word in words)]
            if words
            else candidates
        )
        shown = [row.entry for row in rows]
        self._delegate.set_query(query)
        if query and not shown:
            self._summary.setText(f"0 of {total} shown")
            self._summary.setToolTip("")
            self._message.setText(
                f"No files or folders match “{query}” in this folder or its subfolders.\n"
                "Try another word, or clear the search."
            )
            self._populate([], drives=self._drives)
            self._stack.setCurrentIndex(1)
            return
        folders = sum(1 for entry in shown if entry.is_dir)
        files = len(shown) - folders
        summary = f"{plural(folders, 'folder')} · {plural(files, 'file')}"
        if query:
            summary = f"{len(shown)} of {total} shown · {summary}"
            scope = "Searched this folder and all subfolders"
            if self._tree_truncated:
                scope += f" (stopped after {TREE_SCAN_LIMIT:,} items)"
            self._summary.setToolTip(
                f"{scope}. Every word must match the name, folder path, kind, size, or date."
            )
        else:
            self._summary.setToolTip("")
        self._summary.setText(summary)
        self._populate(rows, drives=self._drives)
        self._stack.setCurrentIndex(0)

    def _search_changed(self, _text: str) -> None:
        if not self._entries:
            return
        self._render_entries()

    def _populate(self, rows: list[_FileRow], *, drives: bool) -> None:
        table = self._table
        table.setUpdatesEnabled(False)
        table.blockSignals(True)
        try:
            table.clearContents()
            table.setRowCount(len(rows))
            for row, item in enumerate(rows):
                entry = item.entry
                label = item.label
                name_item = QTableWidgetItem(label)
                name_item.setData(_ENTRY_ROLE, entry)
                name_item.setIcon(folder_icon() if entry.is_dir else file_icon(entry.path))
                name_item.setForeground(QBrush(_INK))
                name_item.setToolTip(
                    f"{entry.path}\nDouble-click to open this folder"
                    if entry.is_dir
                    else f"{entry.path}\nDouble-click to open in its app"
                )
                if entry.is_dir:
                    kind_item = QTableWidgetItem("Drive" if drives else "Folder")
                    kind_item.setForeground(QBrush(_ACCENT))
                    size_item = QTableWidgetItem("—")
                    size_item.setForeground(QBrush(_MUTED))
                else:
                    kind_item = QTableWidgetItem(broad_file_type(entry.path))
                    kind_item.setForeground(QBrush(kind_color(entry.path)))
                    size_item = QTableWidgetItem(format_size(entry.size))
                    size_item.setForeground(QBrush(_MUTED))
                    size_item.setToolTip(f"{entry.size:,} bytes")
                size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if entry.modified > 0:
                    modified = datetime.fromtimestamp(entry.modified)
                    modified_item = QTableWidgetItem(modified.strftime("%Y-%m-%d"))
                    modified_item.setToolTip(modified.strftime("%Y-%m-%d %H:%M:%S"))
                else:
                    modified_item = QTableWidgetItem("—")
                modified_item.setForeground(QBrush(_MUTED))
                for column, item in enumerate((name_item, kind_item, size_item, modified_item)):
                    table.setItem(row, column, item)
        finally:
            table.blockSignals(False)
            table.setUpdatesEnabled(True)
        table.clearSelection()
        table.scrollToTop()
        self._update_choose(None)

    def _update_choose(self, entry: Entry | None) -> None:
        if self._multi:
            entries = self._selected_entries()
            usable = entries if self._allow_folders else [item for item in entries if not item.is_dir]
            if not usable:
                self._choose_btn.setText("Add items")
                self._choose_btn.setEnabled(False)
                self._choose_btn.setToolTip(
                    "Select files or folders to add them."
                    if self._allow_folders
                    else "Open a folder and select the files to add."
                )
                return
            self._choose_btn.setText(f"Add {plural(len(usable), 'item')}")
            self._choose_btn.setEnabled(True)
            self._choose_btn.setToolTip(
                "Add the selected items:\n" + "\n".join(str(item.path) for item in usable)
            )
            return
        if entry is None:
            self._choose_btn.setText("Choose file")
            self._choose_btn.setEnabled(False)
            self._choose_btn.setToolTip("Select a file to choose it.")
            return
        if entry.is_dir:
            self._choose_btn.setText("Choose file")
            self._choose_btn.setEnabled(False)
            self._choose_btn.setToolTip("Open the folder and choose a file inside it.")
            return
        name = self._choose_btn.fontMetrics().elidedText(
            entry.name, Qt.TextElideMode.ElideMiddle, 220
        )
        self._choose_btn.setText(f'Choose "{name}"')
        self._choose_btn.setEnabled(True)
        self._choose_btn.setToolTip(f"Choose this file:\n{entry.path}")

    def _choose(self) -> None:
        if self._multi:
            entries = self._selected_entries()
            usable = entries if self._allow_folders else [item for item in entries if not item.is_dir]
            if usable:
                self.files_chosen.emit([item.path for item in usable])
            return
        entry = self._selected_entry()
        if entry is not None and not entry.is_dir:
            self.file_chosen.emit(entry.path)
