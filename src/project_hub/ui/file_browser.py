"""In-app file browser used by the File Converter."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QKeyEvent, QKeySequence, QShortcut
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
from .browsing import Entry, list_entries, locations, open_with_default_app, plural, system_roots
from .file_icons import file_icon, folder_icon, kind_color
from .widgets import label, setup_table, table_frame

_MUTED = QColor("#857E6D")
_INK = QColor("#1E1B12")
_ACCENT = QColor("#8A5A00")
_ENTRY_ROLE = Qt.ItemDataRole.UserRole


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
        self._multi = multi
        self._allow_folders = allow_folders
        self._suffixes = tuple(suffix.lower().lstrip(".") for suffix in suffixes)
        self._empty_hint = empty_hint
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
        nav_head.addWidget(label("BROWSE FILES ON THIS PC", "eyebrow"))
        nav_head.addStretch(1)
        for key, text, location in locations():
            button = QPushButton(text)
            button.setProperty("role", "small")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setEnabled(bool(location) and Path(location).is_dir())
            if location:
                button.setToolTip(location)
                button.clicked.connect(lambda _checked=False, target=location: self._open_place(target))
            nav_head.addWidget(button)
            setattr(self, f"_{key}_btn", button)
        self._this_pc_btn = QPushButton("This PC")
        self._this_pc_btn.setProperty("role", "small")
        self._this_pc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._this_pc_btn.setToolTip("Show drives and locations")
        self._this_pc_btn.clicked.connect(lambda: self.open_folder(None))
        nav_head.addWidget(self._this_pc_btn)
        nav_layout.addLayout(nav_head)

        path_row = QHBoxLayout()
        path_row.setContentsMargins(0, 0, 0, 0)
        path_row.setSpacing(10)
        self._up_btn = QPushButton("↑  Up")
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

        self._stack = QStackedWidget()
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
        footer.addWidget(label(hint, "hint"), 1)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.clicked.connect(self.cancelled.emit)
        footer.addWidget(self._cancel_btn)
        self._choose_btn = QPushButton("Add items" if self._multi else "Choose file")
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

        folders = sum(1 for entry in entries if entry.is_dir)
        files = len(entries) - folders
        self._summary.setText(f"{plural(folders, 'folder')} · {plural(files, 'file')}")
        self._populate(entries, drives=folder is None)
        self._stack.setCurrentIndex(0)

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

    # -------------------------------------------------------------------- listing

    def _populate(self, entries: list[Entry], *, drives: bool) -> None:
        table = self._table
        table.setUpdatesEnabled(False)
        table.blockSignals(True)
        try:
            table.clearContents()
            table.setRowCount(len(entries))
            for row, entry in enumerate(entries):
                name_item = QTableWidgetItem(entry.name)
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
