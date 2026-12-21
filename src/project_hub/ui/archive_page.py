"""Archive Manager page: create, browse, extract, and edit ZIP/TAR archives."""

from __future__ import annotations

import tempfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.archives import (
    ArchiveEntry,
    ArchiveError,
    ExtractResult,
    add_to_archive,
    archive_type,
    create_archive,
    delete_from_archive,
    extract_archive,
    is_editable,
    list_archive,
)
from ..core.filekinds import broad_file_type, format_size
from .browsing import open_with_default_app, plural
from .file_browser import FileBrowser
from .file_icons import file_icon, folder_icon, kind_color
from .widgets import PathField, label, offline_pill, page_icon, setup_table, table_frame, top_bar
from .motion import AnimatedButton, AnimatedStack

_MUTED = QColor("#6C7192")
_INK = QColor("#171A33")
_ACCENT = QColor("#2B2F52")
_ENTRY_ROLE = Qt.ItemDataRole.UserRole
_PATH_ROLE = Qt.ItemDataRole.UserRole + 1


class _ArchiveSignals(QObject):
    done = Signal(int, str, object)
    failed = Signal(int, str)


class _ArchiveTask(QRunnable):
    def __init__(
        self,
        generation: int,
        action: str,
        signals: _ArchiveSignals,
        *,
        archive: Path | None = None,
        sources: tuple[Path, ...] = (),
        names: tuple[str, ...] | None = None,
        destination: Path | None = None,
    ) -> None:
        super().__init__()
        self._generation = generation
        self._action = action
        self._signals = signals
        self._archive = archive
        self._sources = sources
        self._names = names
        self._destination = destination

    def run(self) -> None:
        try:
            if self._action == "list":
                result: object = list_archive(self._archive)  # type: ignore[arg-type]
            elif self._action == "create":
                result = create_archive(self._sources, self._destination)  # type: ignore[arg-type]
            elif self._action == "extract":
                result = extract_archive(self._archive, self._names, self._destination)  # type: ignore[arg-type]
            elif self._action == "add":
                result = add_to_archive(self._archive, self._sources)  # type: ignore[arg-type]
            elif self._action == "delete":
                result = delete_from_archive(self._archive, self._names or ())  # type: ignore[arg-type]
            else:
                raise ArchiveError("Unknown archive action.")
        except ArchiveError as exc:
            self._signals.failed.emit(self._generation, str(exc))
        except Exception as exc:  # worker boundary: report instead of crashing the thread
            self._signals.failed.emit(self._generation, f"Unexpected error: {exc}")
        else:
            self._signals.done.emit(self._generation, self._action, result)


def _set_status(target: QLabel, text: str, role: str) -> None:
    target.setProperty("role", role)
    target.setText(text)
    target.show()
    target.style().unpolish(target)
    target.style().polish(target)


class ArchivePage(QWidget):
    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("archivePage")
        self._archive: Path | None = None
        self._extract_path: Path | None = None
        self._entries: list[ArchiveEntry] = []
        self._sources: list[Path] = []
        self._busy = False
        self._generation = 0
        self._fx_button: AnimatedButton | None = None
        self._browse_mode = ""
        self._stack_before_browse: QWidget | None = None
        self._after_list_status: tuple[str, str] | None = None

        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._signals = _ArchiveSignals(self)
        self._signals.done.connect(self._on_done)
        self._signals.failed.connect(self._on_failed)

        self._build_ui()
        self._reset()

    # ------------------------------------------------------------------ UI setup

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        bar, bar_layout = top_bar()
        bar_layout.setContentsMargins(24, 11, 24, 11)
        bar_layout.setSpacing(12)
        self._back_btn = AnimatedButton("←  All projects")
        self._back_btn.setProperty("role", "ghost")
        self._back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back_btn.setToolTip("Back to the project menu")
        self._back_btn.clicked.connect(self.back_requested.emit)
        bar_layout.addWidget(self._back_btn)
        divider = QFrame()
        divider.setObjectName("vDivider")
        divider.setFixedSize(1, 22)
        bar_layout.addWidget(divider)
        bar_layout.addWidget(page_icon("archive-manager.png"))
        bar_layout.addWidget(label("Archive Manager", "pageTitle"))
        bar_layout.addStretch(1)
        bar_layout.addWidget(offline_pill())
        outer.addWidget(bar)

        body = QVBoxLayout()
        body.setContentsMargins(26, 18, 26, 20)
        body.setSpacing(14)
        outer.addLayout(body, 1)

        self._content_stack = AnimatedStack()
        self._start_state = self._build_start_state()
        self._create_state = self._build_create_state()
        self._archive_state = self._build_archive_state()
        self._item_browser = FileBrowser(multi=True, allow_folders=True)
        self._item_browser.files_chosen.connect(self._items_chosen)
        self._item_browser.cancelled.connect(self._browse_cancelled)
        self._open_browser = FileBrowser(
            suffixes=("zip", "tar", "tar.gz", "tgz", "tar.bz2", "tbz2", "tar.xz", "txz"),
            empty_hint="No ZIP or TAR archives in this folder.\nOpen another folder to find one.",
        )
        self._open_browser.file_chosen.connect(self._archive_chosen)
        self._open_browser.cancelled.connect(self._browse_cancelled)
        for widget in (
            self._start_state,
            self._create_state,
            self._archive_state,
            self._item_browser,
            self._open_browser,
        ):
            self._content_stack.addWidget(widget)
        body.addWidget(self._content_stack, 1)

    def _build_start_state(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch(1)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        card = QFrame()
        card.setObjectName("card")
        card.setMaximumWidth(780)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(34, 30, 34, 32)
        card_layout.setSpacing(0)
        card_layout.addWidget(label("ZIP & ARCHIVE TOOLS", "eyebrow"))
        card_layout.addSpacing(8)
        card_layout.addWidget(label("Zip files, open archives", "emptyTitle"))
        card_layout.addSpacing(10)
        card_layout.addWidget(
            label(
                "Create ZIP archives from files and folders, look inside ZIP and TAR archives, "
                "extract what you need, and add or remove files. Everything happens on this PC.",
                "emptyBody",
                wrap=True,
            )
        )
        card_layout.addSpacing(18)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(10)
        self._new_btn = AnimatedButton("New archive…")
        self._new_btn.setProperty("role", "primary")
        self._new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_btn.setToolTip("Choose files and folders to zip")
        self._new_btn.clicked.connect(lambda: self._show_create_state(reset=True))
        buttons.addWidget(self._new_btn)
        self._open_btn = AnimatedButton("Open archive…")
        self._open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_btn.setToolTip("Browse folders and open a ZIP or TAR archive")
        self._open_btn.clicked.connect(self._browse_archive)
        buttons.addWidget(self._open_btn)
        buttons.addStretch(1)
        card_layout.addLayout(buttons)
        card_layout.addSpacing(22)
        card_layout.addWidget(label("WHAT YOU CAN DO", "sectionLabel"))
        card_layout.addSpacing(8)
        card_layout.addWidget(
            label(
                "Create ZIPs from files and folders  ·  Browse ZIP and TAR archives\n"
                "Extract everything or only what you select  ·  Add or remove items in ZIPs",
                "hint",
                wrap=True,
            )
        )
        card_layout.addSpacing(14)
        card_layout.addWidget(
            label(
                "RAR and 7z need external tools, so they aren't supported: this app stays self-contained. "
                "Passwords and encryption aren't supported either. Existing files are never overwritten.",
                "hint",
                wrap=True,
            )
        )
        row.addWidget(card, 1000)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        return page

    def _build_create_state(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 22, 24, 22)
        card_layout.setSpacing(0)
        card_layout.addWidget(label("NEW ZIP ARCHIVE", "eyebrow"))
        card_layout.addSpacing(8)
        card_layout.addWidget(label("Choose what to zip", "panelTitle"))
        card_layout.addSpacing(6)
        card_layout.addWidget(
            label(
                "Add files, whole folders, or both. Folders are zipped with everything inside them.",
                "hint",
                wrap=True,
            )
        )
        card_layout.addSpacing(14)

        self._sources_stack = AnimatedStack()
        self._sources_table = QTableWidget(0, 3)
        self._sources_table.setAccessibleName("Items to zip")
        self._sources_table.setIconSize(QSize(20, 20))
        self._sources_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        setup_table(
            self._sources_table,
            ["Name", "Kind", "Location"],
            [
                QHeaderView.ResizeMode.Stretch,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.Stretch,
            ],
        )
        self._sources_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._sources_table.itemSelectionChanged.connect(self._update_actions)
        self._sources_table.cellDoubleClicked.connect(self._open_source_row)
        self._sources_stack.addWidget(table_frame(self._sources_table))

        source_message = QFrame()
        source_message.setObjectName("tableFrame")
        source_layout = QVBoxLayout(source_message)
        source_layout.setContentsMargins(24, 28, 24, 28)
        source_layout.addStretch(1)
        self._sources_message = label(
            "No items yet.\nAdd files or folders — they are zipped together.", "muted", wrap=True
        )
        self._sources_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        source_layout.addWidget(self._sources_message)
        source_layout.addStretch(1)
        self._sources_stack.addWidget(source_message)
        self._sources_stack.setMinimumHeight(190)
        card_layout.addWidget(self._sources_stack, 1)
        card_layout.addSpacing(10)

        source_buttons = QHBoxLayout()
        source_buttons.setContentsMargins(0, 0, 0, 0)
        source_buttons.setSpacing(8)
        self._add_items_btn = AnimatedButton("Add files or folders…")
        self._add_items_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_items_btn.setToolTip("Browse this PC and add files or folders")
        self._add_items_btn.clicked.connect(self._browse_items)
        source_buttons.addWidget(self._add_items_btn)
        self._remove_items_btn = AnimatedButton("Remove selected")
        self._remove_items_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove_items_btn.clicked.connect(self._remove_sources)
        source_buttons.addWidget(self._remove_items_btn)
        self._clear_items_btn = AnimatedButton("Clear")
        self._clear_items_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_items_btn.clicked.connect(self._clear_sources)
        source_buttons.addWidget(self._clear_items_btn)
        source_buttons.addStretch(1)
        card_layout.addLayout(source_buttons)
        card_layout.addSpacing(18)

        card_layout.addWidget(label("ARCHIVE NAME", "eyebrow"))
        card_layout.addSpacing(8)
        self._name_field = QLineEdit()
        self._name_field.setPlaceholderText("Archive name")
        self._name_field.setAccessibleName("Archive name")
        self._name_field.setMaxLength(120)
        card_layout.addWidget(self._name_field)
        card_layout.addSpacing(8)
        self._name_hint = label("", "hint", wrap=True)
        card_layout.addWidget(self._name_hint)
        card_layout.addSpacing(16)

        create_row = QHBoxLayout()
        create_row.setContentsMargins(0, 0, 0, 0)
        create_row.setSpacing(10)
        self._create_btn = AnimatedButton("Create ZIP")
        self._create_btn.setProperty("role", "primary")
        self._create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._create_btn.clicked.connect(self._create_archive)
        create_row.addWidget(self._create_btn)
        self._create_cancel_btn = AnimatedButton("Cancel")
        self._create_cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._create_cancel_btn.clicked.connect(lambda: self._show_start_state())
        create_row.addWidget(self._create_cancel_btn)
        create_row.addStretch(1)
        card_layout.addLayout(create_row)
        card_layout.addSpacing(12)
        self._create_status = label("", "hint", wrap=True)
        self._create_status.hide()
        card_layout.addWidget(self._create_status)
        card_layout.addStretch(1)
        layout.addWidget(card, 1)
        return page

    def _build_archive_state(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 20, 22, 20)
        card_layout.setSpacing(0)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(12)
        self._archive_icon = QLabel()
        self._archive_icon.setFixedSize(44, 44)
        self._archive_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self._archive_icon, 0, Qt.AlignmentFlag.AlignTop)
        header_text = QVBoxLayout()
        header_text.setContentsMargins(0, 0, 0, 0)
        header_text.setSpacing(3)
        self._archive_name = label("", "panelTitle", wrap=True)
        self._archive_meta = label("", "hint", wrap=True)
        self._archive_path_field = PathField()
        self._archive_path_field.setObjectName("pathField")
        self._archive_path_field.setReadOnly(True)
        self._archive_path_field.setAccessibleName("Archive path")
        self._archive_path_field.open_requested.connect(self._open_archive_externally)
        header_text.addWidget(self._archive_name)
        header_text.addWidget(self._archive_meta)
        header_text.addWidget(self._archive_path_field)
        header.addLayout(header_text, 1)
        header_buttons = QHBoxLayout()
        header_buttons.setContentsMargins(0, 0, 0, 0)
        header_buttons.setSpacing(8)
        self._open_another_btn = AnimatedButton("Open another…")
        self._open_another_btn.setProperty("role", "small")
        self._open_another_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_another_btn.clicked.connect(self._browse_archive)
        header_buttons.addWidget(self._open_another_btn)
        self._close_btn = AnimatedButton("Close archive")
        self._close_btn.setProperty("role", "small")
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.clicked.connect(self._show_start_state)
        header_buttons.addWidget(self._close_btn)
        header.addLayout(header_buttons)
        card_layout.addLayout(header)
        card_layout.addSpacing(16)

        self._entries_stack = AnimatedStack()
        self._entries_table = QTableWidget(0, 5)
        self._entries_table.setAccessibleName("Files inside the archive")
        self._entries_table.setIconSize(QSize(20, 20))
        self._entries_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        setup_table(
            self._entries_table,
            ["Name", "Type", "Size", "Packed", "Modified"],
            [
                QHeaderView.ResizeMode.Stretch,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
            ],
        )
        self._entries_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._entries_table.itemSelectionChanged.connect(self._update_actions)
        self._entries_table.cellDoubleClicked.connect(self._open_entry_row)
        self._entries_stack.addWidget(table_frame(self._entries_table))

        entries_message = QFrame()
        entries_message.setObjectName("tableFrame")
        entries_layout = QVBoxLayout(entries_message)
        entries_layout.setContentsMargins(24, 28, 24, 28)
        entries_layout.addStretch(1)
        self._entries_message = label("", "muted", wrap=True)
        self._entries_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        entries_layout.addWidget(self._entries_message)
        entries_layout.addStretch(1)
        self._entries_stack.addWidget(entries_message)
        self._entries_stack.setMinimumHeight(220)
        card_layout.addWidget(self._entries_stack, 1)
        card_layout.addSpacing(12)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self._extract_all_btn = AnimatedButton("Extract all")
        self._extract_all_btn.setProperty("role", "primary")
        self._extract_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._extract_all_btn.setToolTip("Extract every file into a new folder next to the archive")
        self._extract_all_btn.clicked.connect(lambda: self._extract(all_items=True))
        actions.addWidget(self._extract_all_btn)
        self._extract_selected_btn = AnimatedButton("Extract selected")
        self._extract_selected_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._extract_selected_btn.setToolTip("Extract only the selected files or folders")
        self._extract_selected_btn.clicked.connect(lambda: self._extract(all_items=False))
        actions.addWidget(self._extract_selected_btn)
        self._add_files_btn = AnimatedButton("Add files…")
        self._add_files_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_files_btn.setToolTip("Add files or folders to this ZIP")
        self._add_files_btn.clicked.connect(self._browse_items)
        actions.addWidget(self._add_files_btn)
        self._delete_btn = AnimatedButton("Delete selected")
        self._delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delete_btn.setToolTip("Remove the selected items from this ZIP")
        self._delete_btn.clicked.connect(self._delete_selected)
        actions.addWidget(self._delete_btn)
        actions.addStretch(1)
        card_layout.addLayout(actions)
        card_layout.addSpacing(12)
        card_layout.addWidget(
            label(
                "Extraction always creates a new folder next to the archive. Existing files are never overwritten.",
                "hint",
                wrap=True,
            )
        )
        card_layout.addSpacing(10)
        self._archive_status = label("", "hint", wrap=True)
        self._archive_status.hide()
        card_layout.addWidget(self._archive_status)
        card_layout.addSpacing(8)
        self._extract_field = PathField()
        self._extract_field.setObjectName("pathField")
        self._extract_field.setReadOnly(True)
        self._extract_field.setAccessibleName("Extracted folder path")
        self._extract_field.open_requested.connect(self._open_extract_folder)
        self._extract_field.hide()
        card_layout.addWidget(self._extract_field)
        card_layout.addStretch(1)
        layout.addWidget(card, 1)
        return page

    # -------------------------------------------------------------------- public

    def prepare(self) -> None:
        self._generation += 1
        self._busy = False
        self._reset()

    def cancel_work(self) -> None:
        self._generation += 1
        self._busy = False
        self._item_browser.cancel_work()
        self._open_browser.cancel_work()

    def shutdown(self) -> None:
        self._generation += 1
        self._item_browser.shutdown()
        self._open_browser.shutdown()
        self._pool.waitForDone(5000)

    # ------------------------------------------------------------------- states

    def _reset(self) -> None:
        self._archive = None
        self._entries = []
        self._sources = []
        self._after_list_status = None
        self._entries_table.setRowCount(0)
        self._sources_table.setRowCount(0)
        self._name_field.clear()
        self._create_status.hide()
        self._archive_status.hide()
        self._extract_path = None
        self._extract_field.hide()
        self._populate_sources()
        self._show_start_state()

    def _show_start_state(self) -> None:
        if self._busy:
            return
        self._archive = None
        self._entries = []
        self._sources = []
        self._entries_table.setRowCount(0)
        self._sources_table.setRowCount(0)
        self._name_field.clear()
        self._create_status.hide()
        self._archive_status.hide()
        self._extract_path = None
        self._extract_field.hide()
        self._populate_sources()
        self._content_stack.setCurrentWidget(self._start_state)
        self._update_actions()

    def _show_create_state(self, *, reset: bool) -> None:
        if self._busy:
            return
        if reset:
            self._sources = []
            self._name_field.clear()
            self._create_status.hide()
            self._populate_sources()
        self._content_stack.setCurrentWidget(self._create_state)
        self._suggest_name()
        self._update_actions()
        self._name_field.setFocus()

    def _show_archive_state(self) -> None:
        self._content_stack.setCurrentWidget(self._archive_state)
        self._update_actions()

    # ------------------------------------------------------------------ browsing

    def _browse_items(self) -> None:
        if self._busy:
            return
        self._browse_mode = "add" if self._content_stack.currentWidget() is self._archive_state else "create"
        self._stack_before_browse = self._content_stack.currentWidget()
        if self._browse_mode == "add" and self._archive is not None:
            start = self._archive.parent
        elif self._sources:
            start = self._sources[-1].parent
        else:
            start = None
        self._item_browser.reset(start)
        self._content_stack.setCurrentWidget(self._item_browser)
        self._item_browser.focus_table()

    def _browse_archive(self) -> None:
        if self._busy:
            return
        self._stack_before_browse = self._content_stack.currentWidget()
        start = self._archive.parent if self._archive is not None else None
        self._open_browser.reset(start)
        self._content_stack.setCurrentWidget(self._open_browser)
        self._open_browser.focus_table()

    def _items_chosen(self, paths: object) -> None:
        if not isinstance(paths, list):
            return
        mode = self._browse_mode
        self._browse_mode = ""
        self._restore_after_browse()
        chosen = [path for path in paths if isinstance(path, Path)]
        if not chosen:
            return
        if mode == "add":
            if self._archive is not None:
                self._run("add", sources=tuple(chosen))
            return
        seen = {str(path) for path in self._sources}
        for path in chosen:
            if str(path) not in seen:
                seen.add(str(path))
                self._sources.append(path)
        self._show_create_state(reset=False)
        self._populate_sources()

    def _archive_chosen(self, path: object) -> None:
        if not isinstance(path, Path):
            return
        self._restore_after_browse()
        self._open_archive(path)

    def _browse_cancelled(self) -> None:
        self._browse_mode = ""
        self._restore_after_browse()

    def _restore_after_browse(self) -> None:
        previous = self._stack_before_browse
        self._stack_before_browse = None
        if previous is not None and previous not in (self._item_browser, self._open_browser):
            self._content_stack.setCurrentWidget(previous)
        else:
            self._content_stack.setCurrentWidget(self._start_state)

    # ------------------------------------------------------------------- create

    def _populate_sources(self) -> None:
        table = self._sources_table
        table.setUpdatesEnabled(False)
        table.blockSignals(True)
        try:
            table.clearContents()
            table.setRowCount(len(self._sources))
            for row, path in enumerate(self._sources):
                name_item = QTableWidgetItem(path.name)
                name_item.setData(_PATH_ROLE, path)
                name_item.setIcon(folder_icon() if path.is_dir() else file_icon(path))
                name_item.setForeground(QBrush(_INK))
                name_item.setToolTip(
                    f"{path}\nDouble-click to open this folder"
                    if path.is_dir()
                    else f"{path}\nDouble-click to open in its app"
                )
                if path.is_dir():
                    kind_item = QTableWidgetItem("Folder")
                    kind_item.setForeground(QBrush(_ACCENT))
                else:
                    kind_item = QTableWidgetItem(broad_file_type(path))
                    kind_item.setForeground(QBrush(kind_color(path)))
                location_item = QTableWidgetItem(str(path.parent))
                location_item.setForeground(QBrush(_MUTED))
                location_item.setToolTip(str(path.parent))
                for column, item in enumerate((name_item, kind_item, location_item)):
                    table.setItem(row, column, item)
        finally:
            table.blockSignals(False)
            table.setUpdatesEnabled(True)
        table.clearSelection()
        self._sources_stack.setCurrentIndex(0 if self._sources else 1)
        self._update_actions()

    def _remove_sources(self) -> None:
        rows = sorted({item.row() for item in self._sources_table.selectedItems()}, reverse=True)
        for row in rows:
            if 0 <= row < len(self._sources):
                del self._sources[row]
        self._populate_sources()
        self._suggest_name()

    def _clear_sources(self) -> None:
        self._sources = []
        self._populate_sources()
        self._suggest_name()

    def _suggest_name(self) -> None:
        if self._sources and not self._name_field.text().strip():
            first = self._sources[0]
            self._name_field.setText(first.name if first.is_dir() else first.stem)
        if self._sources:
            folder = self._sources[0].parent
            self._name_hint.setText(
                f'The .zip is saved in "{folder}". Existing archives are never overwritten.'
            )
            self._name_hint.setToolTip(str(folder))
        else:
            self._name_hint.setText(
                "Add items first, then name the archive. The .zip is saved next to the first item."
            )

    def _create_archive(self) -> None:
        if self._busy or not self._sources:
            return
        name = self._name_field.text().strip() or self._suggest_name_value()
        destination = self._sources[0].parent / f"{name}.zip"
        self._fx_button = self._create_btn
        self._run("create", sources=tuple(self._sources), destination=destination)

    def _suggest_name_value(self) -> str:
        first = self._sources[0]
        return first.name if first.is_dir() else first.stem

    # ------------------------------------------------------------------ archive

    def _open_archive(self, path: Path, note: str = "") -> None:
        if self._busy:
            return
        self._archive = path
        self._entries = []
        self._archive_icon.setPixmap(file_icon(path).pixmap(40, 40))
        self._archive_name.setText(path.name)
        self._archive_name.setToolTip(str(path))
        self._archive_meta.setText(f"{archive_type(path)} archive")
        self._archive_path_field.setText(str(path))
        self._archive_path_field.setToolTip(f"{path}\nDouble-click to open in its default app")
        self._archive_path_field.setCursorPosition(0)
        self._entries_table.setRowCount(0)
        self._entries_message.setText("Reading archive…")
        self._entries_stack.setCurrentIndex(1)
        self._archive_status.hide()
        self._extract_path = None
        self._extract_field.hide()
        self._after_list_status = (note, "success") if note else None
        self._show_archive_state()
        self._run("list")

    def _refresh_entries(self, text: str, role: str) -> None:
        self._after_list_status = (text, role)
        self._run("list")

    def _populate_entries(self) -> None:
        table = self._entries_table
        table.setUpdatesEnabled(False)
        table.blockSignals(True)
        try:
            table.clearContents()
            table.setRowCount(len(self._entries))
            for row, entry in enumerate(self._entries):
                path = Path(entry.name)
                name_item = QTableWidgetItem(entry.name)
                name_item.setData(_ENTRY_ROLE, entry)
                name_item.setIcon(folder_icon() if entry.is_dir else file_icon(path))
                name_item.setForeground(QBrush(_INK))
                name_item.setToolTip(
                    entry.name
                    if entry.is_dir
                    else f"{entry.name}\nDouble-click to open a temporary copy in its app"
                )
                if entry.is_dir:
                    kind_item = QTableWidgetItem("Folder")
                    kind_item.setForeground(QBrush(_ACCENT))
                else:
                    kind_item = QTableWidgetItem(broad_file_type(path))
                    kind_item.setForeground(QBrush(kind_color(path)))
                size_item = QTableWidgetItem("—" if entry.is_dir else format_size(entry.size))
                size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                size_item.setForeground(QBrush(_MUTED))
                if not entry.is_dir:
                    size_item.setToolTip(f"{entry.size:,} bytes")
                packed_text = "—"
                if entry.packed is not None and not entry.is_dir:
                    packed_text = format_size(entry.packed)
                packed_item = QTableWidgetItem(packed_text)
                packed_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                packed_item.setForeground(QBrush(_MUTED))
                if entry.modified > 0:
                    modified = datetime.fromtimestamp(entry.modified)
                    modified_item = QTableWidgetItem(modified.strftime("%Y-%m-%d"))
                    modified_item.setToolTip(modified.strftime("%Y-%m-%d %H:%M:%S"))
                else:
                    modified_item = QTableWidgetItem("—")
                modified_item.setForeground(QBrush(_MUTED))
                for column, item in enumerate(
                    (name_item, kind_item, size_item, packed_item, modified_item)
                ):
                    table.setItem(row, column, item)
        finally:
            table.blockSignals(False)
            table.setUpdatesEnabled(True)
        table.clearSelection()
        table.scrollToTop()
        self._entries_stack.setCurrentIndex(0 if self._entries else 1)
        if not self._entries:
            self._entries_message.setText("This archive is empty.")
        self._update_actions()

    def _update_archive_header(self) -> None:
        if self._archive is None:
            return
        files = sum(1 for entry in self._entries if not entry.is_dir)
        folders = len(self._entries) - files
        parts = [f"{archive_type(self._archive)} archive", plural(files, "file")]
        if folders:
            parts.append(plural(folders, "folder"))
        parts.append(format_size(sum(entry.size for entry in self._entries if not entry.is_dir)))
        self._archive_meta.setText(" · ".join(parts))
        editable = is_editable(self._archive)
        self._add_files_btn.setToolTip(
            "Add files or folders to this ZIP"
            if editable
            else "Adding files is only available for ZIP archives"
        )
        self._delete_btn.setToolTip(
            "Remove the selected items from this ZIP"
            if editable
            else "Deleting items is only available for ZIP archives"
        )

    def _open_source_row(self, row: int, _column: int) -> None:
        item = self._sources_table.item(row, 0)
        path = item.data(_PATH_ROLE) if item is not None else None
        if isinstance(path, Path):
            open_with_default_app(self, path)

    def _open_entry_row(self, row: int, _column: int) -> None:
        item = self._entries_table.item(row, 0)
        entry = item.data(_ENTRY_ROLE) if item is not None else None
        if self._busy or self._archive is None or not isinstance(entry, ArchiveEntry) or entry.is_dir:
            return
        # shortcut: opened entries stay in the Windows temp folder (the opening app may still need them), clean up when LocalKit manages temp previews
        try:
            folder = Path(tempfile.mkdtemp(prefix="LocalKit-open-"))
            result = extract_archive(self._archive, [entry.name], folder)
        except (ArchiveError, OSError) as exc:
            QMessageBox.warning(
                self, "Couldn't open", f'Couldn\'t open "{entry.name}" from this archive:\n{exc}'
            )
            return
        if not result.files:
            QMessageBox.warning(self, "Couldn't open", f'Nothing could be extracted from "{entry.name}".')
            return
        open_with_default_app(self, result.files[0])

    def _open_archive_externally(self) -> None:
        if self._archive is not None:
            open_with_default_app(self, self._archive)

    def _open_extract_folder(self) -> None:
        if self._extract_path is not None:
            open_with_default_app(self, self._extract_path)

    def _selected_entries(self) -> list[ArchiveEntry]:
        rows = sorted({item.row() for item in self._entries_table.selectedItems()})
        entries: list[ArchiveEntry] = []
        for row in rows:
            item = self._entries_table.item(row, 0)
            entry = item.data(_ENTRY_ROLE) if item is not None else None
            if isinstance(entry, ArchiveEntry):
                entries.append(entry)
        return entries

    def _selected_names(self) -> tuple[str, ...]:
        return tuple(entry.name for entry in self._selected_entries())

    def _extract(self, *, all_items: bool) -> None:
        if self._busy or self._archive is None:
            return
        names = None if all_items else self._selected_names()
        if names is not None and not names:
            return
        self._extract_path = None
        self._extract_field.hide()
        self._fx_button = self._extract_all_btn if all_items else self._extract_selected_btn
        self._run("extract", names=names)

    def _delete_selected(self) -> None:
        names = self._selected_names()
        if self._busy or self._archive is None or not names:
            return
        answer = QMessageBox.question(
            self,
            "Remove from archive",
            f"Remove {plural(len(names), 'item')} from {self._archive.name}?\n\n"
            "The archive is rewritten, and folders are removed with everything inside them. "
            "This can't be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._run("delete", names=names)

    # --------------------------------------------------------------------- tasks

    def _run(
        self,
        action: str,
        *,
        sources: tuple[Path, ...] = (),
        names: tuple[str, ...] | None = None,
        destination: Path | None = None,
    ) -> None:
        if self._busy:
            return
        self._busy = True
        self._generation += 1
        if action == "create":
            _set_status(self._create_status, "Creating ZIP…", "hint")
        elif action == "list":
            _set_status(self._archive_status, "Reading archive…", "hint")
        elif action == "extract":
            _set_status(self._archive_status, "Extracting…", "hint")
        elif action == "add":
            _set_status(self._archive_status, "Adding items…", "hint")
        elif action == "delete":
            _set_status(self._archive_status, "Removing items…", "hint")
        if self._fx_button is not None and action in {"create", "extract"}:
            self._fx_button.begin()
        self._update_actions()
        self._pool.start(
            _ArchiveTask(
                self._generation,
                action,
                self._signals,
                archive=self._archive,
                sources=sources,
                names=names,
                destination=destination,
            )
        )

    def _end_feedback(self, ok: bool) -> None:
        if self._fx_button is not None:
            self._fx_button.finish(ok)
            self._fx_button = None

    def _on_done(self, generation: int, action: str, result: object) -> None:
        if generation != self._generation:
            return
        self._busy = False
        if action in {"create", "extract"}:
            self._end_feedback(True)
        if action == "list":
            self._entries = result if isinstance(result, list) else []
            self._populate_entries()
            self._update_archive_header()
            note = self._after_list_status
            self._after_list_status = None
            if note and note[0]:
                _set_status(self._archive_status, note[0], note[1])
            else:
                self._archive_status.hide()
            self._update_actions()
            return
        if action == "create":
            if isinstance(result, Path):
                self._sources = []
                self._populate_sources()
                self._open_archive(result, f"Created {result.name}.")
            return
        if action == "extract":
            if isinstance(result, ExtractResult):
                if result.files:
                    text = f"Extracted {plural(len(result.files), 'file')} to {result.destination.name}."
                    if result.skipped:
                        text += f" {plural(result.skipped, 'special item')} skipped."
                    _set_status(self._archive_status, text, "success")
                    self._extract_path = result.destination
                    self._extract_field.setText(str(result.destination))
                    self._extract_field.setToolTip(
                        f"{result.destination}\nDouble-click to open this folder"
                    )
                    self._extract_field.setCursorPosition(0)
                    self._extract_field.show()
                elif result.skipped:
                    _set_status(
                        self._archive_status,
                        f"No files were extracted. {plural(result.skipped, 'special item')} skipped.",
                        "hint",
                    )
                else:
                    _set_status(self._archive_status, "There were no files to extract.", "hint")
            self._update_actions()
            return
        if action == "add":
            count = result if isinstance(result, int) else 0
            self._refresh_entries(
                f"Added {plural(count, 'file')} to {self._archive.name}." if self._archive else "",
                "success",
            )
            return
        if action == "delete":
            count = result if isinstance(result, int) else 0
            self._refresh_entries(
                f"Removed {plural(count, 'item')} from {self._archive.name}."
                if self._archive
                else "",
                "success",
            )
            return

    def _on_failed(self, generation: int, message: str) -> None:
        if generation != self._generation:
            return
        self._busy = False
        self._end_feedback(False)
        self._after_list_status = None
        if self._content_stack.currentWidget() is self._create_state:
            _set_status(self._create_status, message, "error")
        else:
            _set_status(self._archive_status, message, "error")
            if not self._entries:
                self._entries_message.setText("This archive couldn't be read.")
                self._entries_stack.setCurrentIndex(1)
        self._update_actions()

    def _update_actions(self) -> None:
        busy = self._busy
        has_archive = self._archive is not None and self._archive.is_file()
        editable = has_archive and self._archive is not None and is_editable(self._archive)
        selected = bool(self._entries_table.selectedItems())
        has_files = any(not entry.is_dir for entry in self._entries)
        source_selection = bool(self._sources_table.selectedItems())

        self._new_btn.setEnabled(not busy)
        self._open_btn.setEnabled(not busy)
        self._add_items_btn.setEnabled(not busy)
        self._remove_items_btn.setEnabled(source_selection and not busy)
        self._clear_items_btn.setEnabled(bool(self._sources) and not busy)
        self._create_btn.setEnabled(bool(self._sources) and not busy)
        self._create_cancel_btn.setEnabled(not busy)
        self._name_field.setEnabled(not busy)
        self._open_another_btn.setEnabled(not busy)
        self._close_btn.setEnabled(not busy)
        self._extract_all_btn.setEnabled(has_archive and has_files and not busy)
        self._extract_selected_btn.setEnabled(has_archive and selected and not busy)
        self._add_files_btn.setEnabled(editable and not busy)
        self._delete_btn.setEnabled(editable and selected and not busy)
