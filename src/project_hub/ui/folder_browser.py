"""Inline folder browser used by the Files Organizer."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFocusEvent, QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.filekinds import broad_file_type, format_size
from .browsing import (
    Entry as _Entry,
    list_entries as _list_entries,
    locations as _locations,
    open_with_default_app as _open_with_default_app,
    plural as _plural,
    system_roots as _system_roots,
)
from .file_icons import file_icon, folder_icon, kind_color
from .widgets import label, setup_table, table_frame
from .motion import AnimatedButton, AnimatedStack

_MUTED = QColor("#5C6184")
_INK = QColor("#171A33")
_ACCENT = QColor("#2B2F52")
_PATH_ROLE = Qt.ItemDataRole.UserRole
_ENTRY_ROLE = Qt.ItemDataRole.UserRole + 1


class _FolderList(QListWidget):
    open_requested = Signal()

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        # Qt auto-focuses the first row when the list receives focus; keep "nothing highlighted"
        # as the initial state so the current folder stays the default choice.
        if not self.selectedItems():
            self.setCurrentRow(-1)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.open_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class FolderBrowser(QWidget):
    """In-app folder picker with a live contents preview for the highlighted folder."""

    folder_chosen = Signal(object)
    cancelled = Signal()

    def __init__(
        self, parent: QWidget | None = None, *, choose_hint: str = "Organize the files directly inside"
    ) -> None:
        super().__init__(parent)
        self._choose_hint = choose_hint
        self.setObjectName("folderBrowser")
        self._current: Path | None = None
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
        nav_head.addWidget(label("Folders on this PC", "sectionTitle"))
        nav_head.addStretch(1)
        for key, text, location in _locations():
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

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(14)
        splitter.setChildrenCollapsible(False)

        left = QFrame()
        left.setObjectName("card")
        left.setMinimumWidth(250)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(16, 14, 16, 16)
        left_layout.setSpacing(8)
        left_head = QHBoxLayout()
        left_head.setContentsMargins(0, 0, 0, 0)
        left_head.setSpacing(8)
        left_head.addWidget(label("Folders", "panelTitle"))
        left_head.addStretch(1)
        self._folders_summary = label("", "hint")
        left_head.addWidget(self._folders_summary)
        left_layout.addLayout(left_head)

        self._folder_stack = AnimatedStack()
        self._folder_list = _FolderList()
        self._folder_list.setObjectName("folderList")
        self._folder_list.setAccessibleName("Folders")
        self._folder_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._folder_list.setIconSize(QSize(18, 18))
        self._folder_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._folder_list.setUniformItemSizes(True)
        self._folder_list.itemSelectionChanged.connect(self._selection_changed)
        self._folder_list.itemDoubleClicked.connect(self._item_double_clicked)
        self._folder_list.open_requested.connect(self._enter_selected)
        self._folder_stack.addWidget(self._folder_list)

        folders_message_frame = QFrame()
        folders_message_frame.setObjectName("tableFrame")
        folders_message_layout = QVBoxLayout(folders_message_frame)
        folders_message_layout.setContentsMargins(18, 18, 18, 18)
        folders_message_layout.addStretch(1)
        self._folders_message = label("", "muted", wrap=True)
        self._folders_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        folders_message_layout.addWidget(self._folders_message)
        folders_message_layout.addStretch(1)
        self._folder_stack.addWidget(folders_message_frame)
        left_layout.addWidget(self._folder_stack, 1)
        splitter.addWidget(left)

        right = QFrame()
        right.setObjectName("card")
        right.setMinimumWidth(360)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(16, 14, 16, 16)
        right_layout.setSpacing(8)
        right_head = QHBoxLayout()
        right_head.setContentsMargins(0, 0, 0, 0)
        right_head.setSpacing(8)
        self._preview_title = label("", "panelTitle")
        right_head.addWidget(self._preview_title)
        right_head.addStretch(1)
        self._preview_summary = label("", "hint")
        right_head.addWidget(self._preview_summary)
        right_layout.addLayout(right_head)

        self._preview_stack = AnimatedStack()
        self._preview_table = QTableWidget(0, 4)
        self._preview_table.setAccessibleName("Folder contents preview")
        self._preview_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._preview_table.setIconSize(QSize(20, 20))
        setup_table(
            self._preview_table,
            ["Name", "Kind", "Size", "Modified"],
            [
                QHeaderView.ResizeMode.Stretch,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
            ],
        )
        self._preview_table.cellDoubleClicked.connect(self._preview_double_clicked)
        self._preview_stack.addWidget(table_frame(self._preview_table))

        preview_message_frame = QFrame()
        preview_message_frame.setObjectName("tableFrame")
        preview_message_layout = QVBoxLayout(preview_message_frame)
        preview_message_layout.setContentsMargins(24, 20, 24, 20)
        preview_message_layout.addStretch(1)
        self._preview_message = label("", "muted", wrap=True)
        self._preview_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_message_layout.addWidget(self._preview_message)
        preview_message_layout.addStretch(1)
        self._preview_stack.addWidget(preview_message_frame)
        right_layout.addWidget(self._preview_stack, 1)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 6)
        splitter.setSizes([300, 640])
        outer.addWidget(splitter, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)
        footer.setSpacing(10)
        footer.addWidget(
            label(
                "Click a folder to preview it. Double-click or press Enter to open a folder; double-click "
                "a file on the right to open it in its app. Nothing moves while browsing.",
                "hint",
                wrap=True,
            ),
            1,
        )
        self._cancel_btn = AnimatedButton("Cancel")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.clicked.connect(self.cancelled.emit)
        footer.addWidget(self._cancel_btn)
        self._choose_btn = AnimatedButton("Choose folder")
        self._choose_btn.setProperty("role", "primary")
        self._choose_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._choose_btn.setEnabled(False)
        self._choose_btn.clicked.connect(self._choose)
        footer.addWidget(self._choose_btn)
        outer.addLayout(footer)

    # -------------------------------------------------------------------- public

    def reset(self, start: Path | str | None = None) -> None:
        """Open the browser at start (or Documents/Home) with no folder highlighted."""
        target: Path | None = None
        if start is not None:
            candidate = Path(start)
            if candidate.is_dir():
                target = candidate
        if target is None:
            for _key, _text, location in _locations():
                if location and Path(location).is_dir():
                    target = Path(location)
                    break
        self.open_folder(target)
        self.focus_list()

    def open_folder(self, folder: Path | None) -> None:
        """Show a folder (or the drive list when folder is None) in the browser."""
        self._current = folder
        path_text = "This PC — drives" if folder is None else str(folder)
        self._path_field.setText(path_text)
        self._path_field.setToolTip(path_text)
        self._path_field.setCursorPosition(0)
        self._up_btn.setEnabled(folder is not None)

        error: OSError | None = None
        folders: list[_Entry] = []
        try:
            if folder is None:
                folders = [_Entry(root, str(root), True, 0, 0.0) for root in _system_roots()]
            else:
                folders = [entry for entry in _list_entries(folder) if entry.is_dir]
        except OSError as exc:
            error = exc

        self._folder_list.blockSignals(True)
        try:
            self._folder_list.clear()
            if error is None:
                for entry in folders:
                    item = QListWidgetItem(entry.name)
                    item.setIcon(folder_icon())
                    item.setData(_PATH_ROLE, entry.path)
                    item.setSizeHint(QSize(0, 36))
                    item.setToolTip(str(entry.path))
                    self._folder_list.addItem(item)
                self._folder_list.setCurrentRow(-1)
        finally:
            self._folder_list.blockSignals(False)

        if error is not None:
            self._folders_summary.setText("")
            self._folders_message.setText(f"Couldn't read this folder:\n{error.strerror or error}")
            self._folder_stack.setCurrentIndex(1)
        elif folders:
            self._folders_summary.setText("Drives" if folder is None else _plural(len(folders), "folder"))
            self._folder_stack.setCurrentIndex(0)
        else:
            self._folders_summary.setText("")
            self._folders_message.setText(
                "No drives found."
                if folder is None
                else "No subfolders here.\nThe files in this folder are listed on the right."
            )
            self._folder_stack.setCurrentIndex(1)
        self._update_preview()

    def focus_list(self) -> None:
        self._folder_list.setFocus()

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

    def _enter_selected(self) -> None:
        path = self._selected_path()
        if path is not None and path.is_dir():
            self.open_folder(path)

    def _item_double_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(_PATH_ROLE)
        if isinstance(data, Path) and data.is_dir():
            self.open_folder(data)

    def _preview_double_clicked(self, row: int, _column: int) -> None:
        item = self._preview_table.item(row, 0)
        entry = item.data(_ENTRY_ROLE) if item is not None else None
        if not isinstance(entry, _Entry):
            return
        if entry.is_dir:
            self.open_folder(entry.path)
        else:
            _open_with_default_app(self, entry.path)

    def _selection_changed(self, *_args: object) -> None:
        self._update_preview()

    def _selected_path(self) -> Path | None:
        selected = self._folder_list.selectedItems()
        if not selected:
            return None
        data = selected[0].data(_PATH_ROLE)
        return data if isinstance(data, Path) else None

    # -------------------------------------------------------------------- preview

    def _update_preview(self) -> None:
        selected = self._selected_path()
        target = selected if selected is not None else self._current
        self._update_choose_button(target)

        if target is None:
            self._set_preview_header("This PC", "No drive selected")
            self._show_preview_message(
                "Select a drive on the left to see what is inside it.\n"
                "Double-click or press Enter to open a drive."
            )
            return

        if selected is not None:
            title = f'Inside "{selected.name or str(selected)}"'
        else:
            title = "Inside this folder"
        try:
            entries = _list_entries(target)
        except OSError as exc:
            self._set_preview_header(title, "Can't read folder")
            self._show_preview_message(
                f"Couldn't read this folder:\n{target}\n\n{exc.strerror or exc}"
            )
            return

        folders = sum(1 for entry in entries if entry.is_dir)
        files = len(entries) - folders
        summary = "Empty folder" if not entries else f"{_plural(folders, 'folder')} · {_plural(files, 'file')}"
        self._set_preview_header(title, summary)
        if not entries:
            self._show_preview_message(
                "This folder is empty.\nThere are no files or subfolders directly inside it."
            )
            return
        self._populate_preview(entries)

    def _set_preview_header(self, title: str, summary: str) -> None:
        shown = self._preview_title.fontMetrics().elidedText(title, Qt.TextElideMode.ElideMiddle, 380)
        self._preview_title.setText(shown)
        self._preview_title.setToolTip(title)
        self._preview_summary.setText(summary)

    def _show_preview_message(self, message: str) -> None:
        self._preview_message.setText(message)
        self._preview_stack.setCurrentIndex(1)

    def _populate_preview(self, entries: list[_Entry]) -> None:
        table = self._preview_table
        table.setUpdatesEnabled(False)
        table.clearContents()
        table.setRowCount(len(entries))
        muted_brush = QBrush(_MUTED)
        ink_brush = QBrush(_INK)
        accent_brush = QBrush(_ACCENT)
        for row, entry in enumerate(entries):
            name_item = QTableWidgetItem(entry.name)
            name_item.setData(_ENTRY_ROLE, entry)
            name_item.setIcon(folder_icon() if entry.is_dir else file_icon(entry.path))
            name_item.setForeground(ink_brush)
            name_item.setToolTip(
                f"{entry.path}\nDouble-click to open this folder"
                if entry.is_dir
                else f"{entry.path}\nDouble-click to open in its app"
            )
            if entry.is_dir:
                kind_item = QTableWidgetItem("Folder")
                kind_item.setForeground(accent_brush)
                size_item = QTableWidgetItem("—")
                size_item.setForeground(muted_brush)
            else:
                kind_item = QTableWidgetItem(broad_file_type(entry.path))
                kind_item.setForeground(QBrush(kind_color(entry.path)))
                size_item = QTableWidgetItem(format_size(entry.size))
                size_item.setForeground(muted_brush)
                size_item.setToolTip(f"{entry.size:,} bytes")
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            modified = datetime.fromtimestamp(entry.modified)
            modified_item = QTableWidgetItem(modified.strftime("%Y-%m-%d"))
            modified_item.setForeground(muted_brush)
            modified_item.setToolTip(modified.strftime("%Y-%m-%d %H:%M:%S"))
            for column, item in enumerate((name_item, kind_item, size_item, modified_item)):
                table.setItem(row, column, item)
        table.setUpdatesEnabled(True)
        table.scrollToTop()
        self._preview_stack.setCurrentIndex(0)

    def _update_choose_button(self, target: Path | None) -> None:
        if target is None:
            self._choose_btn.setText("Choose folder")
            self._choose_btn.setEnabled(False)
            self._choose_btn.setToolTip("Open a drive first, then pick a folder inside it.")
            return
        if target.parent == target:
            self._choose_btn.setText("Choose folder")
            self._choose_btn.setEnabled(False)
            self._choose_btn.setToolTip(
                "A whole drive can't be chosen. Open the drive and choose a folder inside it."
            )
            return
        name = target.name or str(target)
        text = self._choose_btn.fontMetrics().elidedText(
            f'Choose "{name}"', Qt.TextElideMode.ElideMiddle, 230
        )
        self._choose_btn.setText(text)
        self._choose_btn.setEnabled(True)
        self._choose_btn.setToolTip(f"{self._choose_hint}:\n{target}")

    def _choose(self) -> None:
        target = self._selected_path() or self._current
        if target is None or target.parent == target:
            return
        self.folder_chosen.emit(target)
