"""Files Organizer page."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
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
from ..core.models import (
    MODE_DESCRIPTIONS,
    MODE_LABELS,
    DirectoryListing,
    OrganizationMode,
    OrganizationPlan,
    OrganizerError,
    PlanCancelled,
    TreeEntry,
)
from ..core.operations import (
    ApplyResult,
    MoveFailure,
    UndoInfo,
    UndoResult,
    apply_plan,
    latest_undo,
    undo_latest,
)
from ..core.planner import TREE_SCAN_LIMIT, build_plan, scan_directory
from ..core.search import tokens
from .browsing import open_with_default_app
from .file_icons import file_icon, folder_icon, kind_color
from .folder_browser import FolderBrowser
from .searching import HighlightDelegate
from .theme import asset_pixmap
from .tree_scan import TreeScanSignals, TreeScanTask
from .widgets import label, offline_pill, page_icon, setup_table, table_frame, top_bar
from .motion import AnimatedButton, AnimatedStack

_MUTED = QColor("#6C7192")
_INK = QColor("#171A33")
_ACCENT = QColor("#4A44D6")
_PATH_ROLE = Qt.ItemDataRole.UserRole
_MODES_IN_ORDER = (
    OrganizationMode.CONTENT,
    OrganizationMode.FILE_TYPE,
    OrganizationMode.EXTENSION,
    OrganizationMode.NAME,
    OrganizationMode.MODIFIED,
    OrganizationMode.SIZE,
)


@dataclass(frozen=True)
class _ContentRow:
    path: Path
    relative: str
    name: str
    is_dir: bool
    kind: str
    size: str
    size_tip: str
    modified: str
    modified_tip: str
    search_folded: str


_TREE_LOADING_MESSAGE = (
    "Searching this folder and its subfolders…\n"
    "Keep typing — results will appear as soon as the tree is ready."
)


def _content_row(entry: TreeEntry) -> _ContentRow:
    modified = datetime.fromtimestamp(entry.modified)
    if entry.is_dir:
        search = f"{entry.relative} folder {modified:%Y-%m-%d}"
        return _ContentRow(
            entry.path, entry.relative, entry.name, True, "Folder", "—", "",
            modified.strftime("%Y-%m-%d"), modified.strftime("%Y-%m-%d %H:%M:%S"),
            search.casefold(),
        )
    kind = broad_file_type(entry.path)
    size = format_size(entry.size)
    search = f"{entry.relative} {kind} {size} {modified:%Y-%m-%d %H:%M} {entry.path.suffix}"
    return _ContentRow(
        entry.path, entry.relative, entry.name, False, kind, size,
        f"{entry.size:,} bytes",
        modified.strftime("%Y-%m-%d"), modified.strftime("%Y-%m-%d %H:%M:%S"),
        search.casefold(),
    )


def _prepare_tree(entries: tuple[TreeEntry, ...], truncated: bool) -> tuple[list[_ContentRow], bool]:
    rows = [_content_row(entry) for entry in entries]
    rows.sort(key=lambda row: row.relative.casefold())
    return rows, truncated


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    return f"{count} {singular if count == 1 else (plural or singular + 's')}"


def _failure_lines(failures: tuple[MoveFailure, ...], limit: int = 5) -> str:
    lines = [f"• {item.source.name}: {item.reason}" for item in failures[:limit]]
    if len(failures) > limit:
        lines.append(f"…and {len(failures) - limit} more")
    return "\n".join(lines)


class _PlanSignals(QObject):
    progress = Signal(int, int, int, str)
    completed = Signal(int, object)
    failed = Signal(int, str)


class _PlanTask(QRunnable):
    def __init__(
        self,
        generation: int,
        root: Path,
        mode: OrganizationMode,
        cancel_event: threading.Event,
        signals: _PlanSignals,
    ) -> None:
        super().__init__()
        self._generation = generation
        self._root = root
        self._mode = mode
        self._cancel_event = cancel_event
        self._signals = signals

    def run(self) -> None:
        last_emitted = 0

        def report(done: int, total: int, name: str) -> None:
            nonlocal last_emitted
            if done in (1, total) or done - last_emitted >= 4:
                last_emitted = done
                self._signals.progress.emit(self._generation, done, total, name)

        try:
            plan = build_plan(
                self._root,
                self._mode,
                cancel_event=self._cancel_event,
                progress=report,
            )
        except PlanCancelled:
            return
        except Exception as exc:  # worker boundary: report instead of crashing the thread
            if not self._cancel_event.is_set():
                self._signals.failed.emit(self._generation, str(exc) or exc.__class__.__name__)
            return
        if not self._cancel_event.is_set():
            self._signals.completed.emit(self._generation, plan)


class OrganizerPage(QWidget):
    back_requested = Signal()

    def __init__(self, journal_dir: Path | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("organizerPage")
        self._journal_dir = journal_dir
        self._root: Path | None = None
        self._listing: DirectoryListing | None = None
        self._plan: OrganizationPlan | None = None
        self._pending_undo: UndoInfo | None = None
        self._content_rows: list[_ContentRow] = []
        self._tree_rows: list[_ContentRow] | None = None
        self._tree_truncated = False
        self._tree_loading = False
        self._tree_error = ""
        self._tree_generation = 0
        self._tree_cancel_event: threading.Event | None = None
        self._contents_base_summary = ""
        self._contents_base_tooltip = ""
        self._busy = False
        self._generation = 0
        self._cancel_event: threading.Event | None = None
        self._stack_before_browse: QWidget | None = None

        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._signals = _PlanSignals(self)
        self._signals.progress.connect(self._on_progress)
        self._signals.completed.connect(self._on_plan_ready)
        self._signals.failed.connect(self._on_plan_failed)
        self._tree_pool = QThreadPool(self)
        self._tree_pool.setMaxThreadCount(1)
        self._tree_signals = TreeScanSignals(self)
        self._tree_signals.completed.connect(self._on_tree_ready)
        self._tree_signals.failed.connect(self._on_tree_failed)

        self._build_ui()
        self._update_mode_description()
        self._update_undo_button()
        self._update_actions()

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
        self._back_btn.clicked.connect(self._go_back)
        bar_layout.addWidget(self._back_btn)
        divider = QFrame()
        divider.setObjectName("vDivider")
        divider.setFixedSize(1, 22)
        bar_layout.addWidget(divider)
        bar_layout.addWidget(page_icon("files-organizer.png"))
        bar_layout.addWidget(label("Files Organizer", "pageTitle"))
        bar_layout.addStretch(1)
        self._undo_btn = AnimatedButton("Undo last")
        self._undo_btn.setProperty("role", "small")
        self._undo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._undo_btn.setShortcut("Ctrl+Z")
        self._undo_btn.clicked.connect(self._undo_last)
        bar_layout.addWidget(self._undo_btn)
        bar_layout.addWidget(offline_pill())
        outer.addWidget(bar)

        body = QVBoxLayout()
        body.setContentsMargins(26, 18, 26, 20)
        body.setSpacing(14)
        outer.addLayout(body, 1)

        # Folder picker
        picker = QFrame()
        picker.setObjectName("card")
        picker_layout = QVBoxLayout(picker)
        picker_layout.setContentsMargins(20, 14, 20, 16)
        picker_layout.setSpacing(9)
        picker_head = QHBoxLayout()
        picker_head.setContentsMargins(0, 0, 0, 0)
        picker_head.setSpacing(12)
        picker_head.addWidget(label("ORGANIZE A FOLDER", "eyebrow"))
        picker_head.addStretch(1)
        picker_head.addWidget(
            label("Only loose files inside the folder move. Existing subfolders stay put.", "hint")
        )
        picker_layout.addLayout(picker_head)

        path_row = QHBoxLayout()
        path_row.setContentsMargins(0, 0, 0, 0)
        path_row.setSpacing(10)
        self._path_field = QLineEdit()
        self._path_field.setObjectName("pathField")
        self._path_field.setReadOnly(True)
        self._path_field.setPlaceholderText("No folder selected yet")
        self._path_field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._path_field.setAccessibleName("Selected folder")
        path_row.addWidget(self._path_field, 1)
        self._browse_btn = AnimatedButton("Browse folder…")
        self._browse_btn.setProperty("role", "primary")
        self._browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._browse_btn.setShortcut("Ctrl+O")
        self._browse_btn.setToolTip("Choose the folder to organize (Ctrl+O)")
        self._browse_btn.clicked.connect(self._choose_folder)
        path_row.addWidget(self._browse_btn)
        self._refresh_btn = AnimatedButton("Refresh")
        self._refresh_btn.set_feedback("auto")
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.setShortcut("F5")
        self._refresh_btn.setToolTip("Rescan this folder and rebuild the preview (F5)")
        self._refresh_btn.setEnabled(False)
        self._refresh_btn.clicked.connect(self._refresh)
        path_row.addWidget(self._refresh_btn)
        picker_layout.addLayout(path_row)

        self._error_banner = label("", "error", wrap=True)
        self._error_banner.hide()
        picker_layout.addWidget(self._error_banner)
        body.addWidget(picker)

        self._content_stack = AnimatedStack()
        self._empty_state = self._build_empty_state()
        self._workspace = self._build_workspace()
        self._browser = FolderBrowser()
        self._browser.folder_chosen.connect(self._folder_chosen)
        self._browser.cancelled.connect(self._browse_cancelled)
        self._content_stack.addWidget(self._empty_state)
        self._content_stack.addWidget(self._workspace)
        self._content_stack.addWidget(self._browser)
        self._content_stack.setCurrentWidget(self._empty_state)
        body.addWidget(self._content_stack, 1)

    def _build_empty_state(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("emptyCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(0)
        layout.addStretch(1)
        icon = QLabel()
        icon.setObjectName("iconTile")
        icon.setFixedSize(84, 84)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setPixmap(
            asset_pixmap("app.png").scaled(
                58, 58, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(18)
        layout.addWidget(label("Choose a folder to get started", "emptyTitle"), 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(8)
        body = label(
            "Pick a folder above and this page will list what is inside, show exactly where "
            "each file would go,\nand wait for your go-ahead before moving anything.",
            "emptyBody",
            wrap=True,
        )
        body.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(body)
        layout.addSpacing(20)
        button = AnimatedButton("Browse folder…")
        button.setProperty("role", "primary")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(self._choose_folder)
        layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        return frame

    def _build_workspace(self) -> QSplitter:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(14)
        splitter.setChildrenCollapsible(False)
        splitter.setObjectName("workspaceSplitter")

        left = QFrame()
        left.setObjectName("card")
        left.setMinimumWidth(330)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(18, 15, 18, 16)
        left_layout.setSpacing(10)
        left_head = QHBoxLayout()
        left_head.setContentsMargins(0, 0, 0, 0)
        left_head.setSpacing(8)
        left_head.addWidget(label("Folder contents", "panelTitle"))
        left_head.addStretch(1)
        self._contents_summary = label("", "hint")
        self._contents_summary.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        left_head.addWidget(self._contents_summary)
        left_layout.addLayout(left_head)

        self._contents_search = QLineEdit()
        self._contents_search.setObjectName("tableSearch")
        self._contents_search.setPlaceholderText("Search this folder and subfolders…")
        self._contents_search.setClearButtonEnabled(True)
        self._contents_search.setAccessibleName("Search folder tree")
        self._contents_search.setToolTip(
            "Search this folder and all subfolders by name, folder path, kind, size, or date. "
            "Every word must match (Ctrl+F)."
        )
        self._contents_search.textChanged.connect(self._contents_changed)
        left_layout.addWidget(self._contents_search)
        find = QShortcut(QKeySequence("Ctrl+F"), self)
        find.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        find.activated.connect(self._focus_search)

        self._contents_table = QTableWidget(0, 4)
        self._contents_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._contents_table.setIconSize(QSize(20, 20))
        self._contents_table.setAccessibleName("Folder contents")
        setup_table(
            self._contents_table,
            ["Name", "Kind", "Size", "Modified"],
            [
                QHeaderView.ResizeMode.Stretch,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeToContents,
            ],
        )
        self._contents_table.cellDoubleClicked.connect(self._open_contents_row)
        self._contents_delegate = HighlightDelegate(self._contents_table)
        self._contents_table.setItemDelegate(self._contents_delegate)
        self._contents_stack = AnimatedStack()
        self._contents_stack.addWidget(table_frame(self._contents_table))
        no_match_frame = QFrame()
        no_match_frame.setObjectName("tableFrame")
        no_match_layout = QVBoxLayout(no_match_frame)
        no_match_layout.setContentsMargins(18, 18, 18, 18)
        self._contents_no_match = label("", "muted", wrap=True)
        self._contents_no_match.setAlignment(Qt.AlignmentFlag.AlignCenter)
        no_match_layout.addWidget(self._contents_no_match, 1)
        self._contents_stack.addWidget(no_match_frame)
        left_layout.addWidget(self._contents_stack, 1)
        splitter.addWidget(left)

        right = QFrame()
        right.setObjectName("card")
        right.setMinimumWidth(430)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(18, 15, 18, 16)
        right_layout.setSpacing(0)
        right_head = QHBoxLayout()
        right_head.setContentsMargins(0, 0, 0, 0)
        right_head.addWidget(label("Organization plan", "panelTitle"))
        right_head.addStretch(1)
        right_layout.addLayout(right_head)
        right_layout.addSpacing(10)

        right_layout.addWidget(label("GROUPING METHOD", "eyebrow"))
        right_layout.addSpacing(5)
        self._mode_combo = QComboBox()
        self._mode_combo.setObjectName("modeCombo")
        self._mode_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._mode_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mode_combo.setAccessibleName("Grouping method")
        for mode in _MODES_IN_ORDER:
            self._mode_combo.addItem(MODE_LABELS[mode], mode.value)
        self._mode_combo.currentIndexChanged.connect(self._mode_changed)
        right_layout.addWidget(self._mode_combo)
        right_layout.addSpacing(6)
        self._mode_description = label("", "muted", wrap=True)
        self._mode_description.setMinimumHeight(36)
        self._mode_description.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        right_layout.addWidget(self._mode_description)
        right_layout.addSpacing(6)

        self._progress = QProgressBar()
        self._progress.setTextVisible(False)
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        self._progress.hide()
        right_layout.addWidget(self._progress)
        self._status = label("", "hint", wrap=False)
        self._status.hide()
        right_layout.addWidget(self._status)
        right_layout.addSpacing(6)

        self._plan_summary = label("", "summary", wrap=False)
        right_layout.addWidget(self._plan_summary)
        right_layout.addSpacing(2)
        self._plan_note = label("", "hint", wrap=False)
        right_layout.addWidget(self._plan_note)
        right_layout.addSpacing(8)

        self._preview_stack = AnimatedStack()
        placeholder_frame = QFrame()
        placeholder_frame.setObjectName("tableFrame")
        placeholder_layout = QVBoxLayout(placeholder_frame)
        placeholder_layout.setContentsMargins(24, 20, 24, 20)
        self._placeholder = label("", "muted", wrap=True)
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(self._placeholder, 1)
        self._preview_stack.addWidget(placeholder_frame)

        self._preview_table = QTableWidget(0, 3)
        self._preview_table.setIconSize(QSize(20, 20))
        self._preview_table.setAccessibleName("Planned file moves")
        setup_table(
            self._preview_table,
            ["File", "Destination folder", "Why this group"],
            [
                QHeaderView.ResizeMode.Interactive,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.Stretch,
            ],
        )
        self._preview_table.setColumnWidth(0, 190)
        self._preview_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._preview_table.cellDoubleClicked.connect(self._open_preview_row)
        self._preview_stack.addWidget(table_frame(self._preview_table))
        right_layout.addWidget(self._preview_stack, 1)
        right_layout.addSpacing(10)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(12)
        hint = label(
            "Preview first. Only files directly inside this folder move, and the last batch can be undone.",
            "hint",
            wrap=True,
        )
        hint.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        footer.addWidget(hint, 1)
        self._organize_btn = AnimatedButton("Organize")
        self._organize_btn.setProperty("role", "primary")
        self._organize_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._organize_btn.setMinimumWidth(148)
        self._organize_btn.clicked.connect(self._organize)
        footer.addWidget(self._organize_btn, 0, Qt.AlignmentFlag.AlignBottom)
        right_layout.addLayout(footer)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 6)
        splitter.setSizes([410, 610])
        return splitter

    # ------------------------------------------------------------- page lifecycle

    def prepare(self) -> None:
        """Called whenever the page is shown from the home menu."""
        self._update_undo_button()
        if self._root is not None and self._contents_search.text().strip() and self._tree_rows is None:
            self._render_contents()
        if self._root is None:
            self._browse_btn.setFocus()
        if self._root is not None and not self._busy and self._plan is None:
            self._start_plan_for_current()

    def cancel_work(self) -> None:
        """Cancel background work when leaving the page."""
        self._cancel_active()
        self._stop_tree_scan()
        if self._busy:
            self._busy = False
            self._progress.hide()
            self._status.hide()
            self._show_placeholder(
                "Planning was paused. Open the project again to continue.",
                summary="Plan paused",
            )
            self._update_actions()

    def shutdown(self) -> None:
        """Stop background work on application exit."""
        self._cancel_active()
        self._stop_tree_scan()
        self._pool.clear()
        self._pool.waitForDone(5000)
        self._tree_pool.clear()
        self._tree_pool.waitForDone(5000)
        self._busy = False

    def _go_back(self) -> None:
        self.cancel_work()
        self.back_requested.emit()

    def _cancel_active(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self._cancel_event = None
        self._generation += 1

    # --------------------------------------------------------------- folder actions

    def _choose_folder(self) -> None:
        start = self._root if self._root is not None and self._root.is_dir() else None
        if self._content_stack.currentWidget() is not self._browser:
            self._stack_before_browse = self._content_stack.currentWidget()
        self._browser.reset(start)
        self._content_stack.setCurrentWidget(self._browser)
        self._browser.focus_list()

    def _folder_chosen(self, folder: object) -> None:
        if not isinstance(folder, Path):
            return
        self._restore_after_browse()
        self.load_folder(folder)

    def _browse_cancelled(self) -> None:
        self._restore_after_browse()

    def _restore_after_browse(self) -> None:
        previous = self._stack_before_browse
        self._stack_before_browse = None
        if previous is not None and previous is not self._browser:
            self._content_stack.setCurrentWidget(previous)
        else:
            self._content_stack.setCurrentWidget(
                self._workspace if self._root is not None else self._empty_state
            )

    def load_folder(self, folder: str | Path) -> None:
        """Select a folder, list its contents, and start building a plan."""
        was_busy = self._busy
        self._cancel_active()
        self._busy = False
        try:
            listing = scan_directory(folder)
        except OrganizerError as exc:
            if was_busy and self._root is not None:
                self._progress.hide()
                self._status.hide()
                self._plan = None
                self._show_placeholder(
                    "The previous plan was paused because another folder could not be opened. "
                    "Press Refresh to rebuild it.",
                    summary="Plan paused",
                )
            self._show_error(str(exc))
            self._update_actions()
            return
        self._hide_error()
        self._listing = listing
        self._root = listing.root
        self._plan = None
        self._path_field.setText(str(listing.root))
        self._path_field.setToolTip(str(listing.root))
        self._path_field.setCursorPosition(0)
        self._contents_search.blockSignals(True)
        self._contents_search.clear()
        self._contents_search.blockSignals(False)
        self._contents_delegate.set_query("")
        self._populate_contents(listing)
        self._refresh_btn.setEnabled(True)
        self._content_stack.setCurrentWidget(self._workspace)
        self._mode_combo.setFocus()
        self._start_plan_for_current()

    def _refresh(self) -> None:
        if self._root is None:
            return
        self.load_folder(self._root)

    def _show_error(self, message: str) -> None:
        self._error_banner.setText(message)
        self._error_banner.show()

    def _hide_error(self) -> None:
        self._error_banner.hide()
        self._error_banner.clear()

    def _populate_contents(self, listing: DirectoryListing) -> None:
        file_count = len(listing.files)
        folder_count = len(listing.folders)
        skipped_count = len(listing.skipped)
        if not file_count and not folder_count and not skipped_count:
            summary = "Empty folder"
        else:
            summary = f"{_plural(file_count, 'file')} · {_plural(folder_count, 'folder')}"
            compact = f"{summary} · {skipped_count} skipped"
            if skipped_count and len(compact) <= 38:
                summary = compact
        tooltip = f"{_plural(file_count, 'file')} and {_plural(folder_count, 'folder')} directly inside this folder."
        if skipped_count:
            examples = ", ".join(f"{item.name} ({item.reason.lower()})" for item in listing.skipped[:6])
            more = "…" if skipped_count > 6 else ""
            tooltip += f"\nSkipped {_plural(skipped_count, 'item')}: {examples}{more}"
            tooltip += "\nHidden files, system files, links, and special items are never moved."
        self._contents_base_summary = summary
        self._contents_base_tooltip = tooltip

        rows: list[_ContentRow] = []
        for entry in listing.folders:
            rows.append(
                _content_row(TreeEntry(entry.path, entry.name, entry.name, True, 0, entry.modified))
            )
        for entry in listing.files:
            rows.append(
                _content_row(
                    TreeEntry(entry.path, entry.name, entry.name, False, entry.size, entry.modified)
                )
            )
        self._stop_tree_scan()
        self._content_rows = rows
        self._tree_rows = None
        self._tree_truncated = False
        self._tree_error = ""
        self._render_contents()

    def _start_tree_scan(self) -> None:
        if self._listing is None:
            return
        self._stop_tree_scan()
        self._tree_error = ""
        generation = self._tree_generation
        cancel_event = threading.Event()
        self._tree_cancel_event = cancel_event
        self._tree_loading = True
        self._tree_pool.start(
            TreeScanTask(generation, self._listing.root, cancel_event, self._tree_signals, _prepare_tree)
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
        if self._listing is not None and self._contents_search.text().strip():
            self._render_contents()

    @Slot(int, str)
    def _on_tree_failed(self, generation: int, message: str) -> None:
        if generation != self._tree_generation:
            return
        self._tree_loading = False
        self._tree_cancel_event = None
        self._tree_error = message
        if self._listing is not None and self._contents_search.text().strip():
            self._render_contents()

    def _show_contents_message(self, summary: str, tooltip: str, message: str, query: str) -> None:
        self._contents_summary.setText(summary)
        self._contents_summary.setToolTip(tooltip)
        self._contents_delegate.set_query(query)
        table = self._contents_table
        table.setUpdatesEnabled(False)
        table.clearContents()
        table.setRowCount(0)
        table.setUpdatesEnabled(True)
        self._contents_no_match.setText(message)
        self._contents_stack.setCurrentIndex(1)

    def _render_contents(self) -> None:
        query = self._contents_search.text().strip()
        if query and self._listing is not None:
            if self._tree_rows is None:
                if self._tree_error:
                    self._show_contents_message(
                        "Search unavailable",
                        f"Couldn't scan this folder's subfolders: {self._tree_error}",
                        f"Couldn't search this folder's subfolders:\n{self._tree_error}\n"
                        "Clear the search, or press Refresh and try again.",
                        query,
                    )
                    return
                if self._tree_loading and self._contents_stack.currentIndex() == 1:
                    return
                if not self._tree_loading:
                    self._start_tree_scan()
                self._show_contents_message(
                    "Searching subfolders…",
                    "Scanning this folder and all subfolders in the background. "
                    "Keep typing — results will appear as soon as the tree is ready.",
                    _TREE_LOADING_MESSAGE,
                    query,
                )
                return
            candidates = self._tree_rows
        else:
            candidates = self._content_rows
        words = tokens(query)
        total = len(candidates)
        shown = (
            [row for row in candidates if all(word in row.search_folded for word in words)]
            if words
            else candidates
        )
        if query:
            summary = f"{len(shown)} of {total} shown"
            scope = "Searched this folder and all subfolders"
            if self._tree_truncated:
                scope += f" (stopped after {TREE_SCAN_LIMIT:,} items)"
            tooltip = (
                self._contents_base_tooltip
                + f"\n{scope}. Every word must match the name, folder path, kind, size, or date."
            )
        else:
            summary = self._contents_base_summary
            tooltip = self._contents_base_tooltip
        self._contents_summary.setText(summary)
        self._contents_summary.setToolTip(tooltip)
        self._contents_delegate.set_query(query)

        table = self._contents_table
        table.setUpdatesEnabled(False)
        table.clearContents()
        table.setRowCount(len(shown))
        muted_brush = QBrush(_MUTED)
        ink_brush = QBrush(_INK)
        caption_brush = QBrush(_ACCENT)
        for row, entry in enumerate(shown):
            name_item = QTableWidgetItem(entry.relative)
            name_item.setData(_PATH_ROLE, entry.path)
            name_item.setIcon(folder_icon() if entry.is_dir else file_icon(entry.path))
            name_item.setForeground(ink_brush)
            name_item.setToolTip(
                f"{entry.path}\nDouble-click to open this folder"
                if entry.is_dir
                else f"{entry.path}\nDouble-click to open in its app"
            )
            kind_item = QTableWidgetItem(entry.kind)
            kind_item.setForeground(caption_brush if entry.is_dir else QBrush(kind_color(entry.path)))
            size_item = QTableWidgetItem(entry.size)
            size_item.setForeground(muted_brush)
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if entry.size_tip:
                size_item.setToolTip(entry.size_tip)
            modified_item = QTableWidgetItem(entry.modified)
            modified_item.setForeground(muted_brush)
            modified_item.setToolTip(entry.modified_tip)
            for column, item in enumerate((name_item, kind_item, size_item, modified_item)):
                table.setItem(row, column, item)
        table.setUpdatesEnabled(True)
        if query and not shown:
            self._contents_no_match.setText(
                f"No files or folders match “{query}” in this folder or its subfolders.\n"
                "Try another word, or clear the search."
            )
            self._contents_stack.setCurrentIndex(1)
        else:
            self._contents_stack.setCurrentIndex(0)

    def _contents_changed(self, _text: str) -> None:
        if self._listing is None:
            return
        self._render_contents()
        self._contents_table.scrollToTop()

    def _focus_search(self) -> None:
        if self._root is not None and self._content_stack.currentWidget() is self._workspace:
            self._contents_search.setFocus()
            self._contents_search.selectAll()

    def _open_contents_row(self, row: int, _column: int) -> None:
        item = self._contents_table.item(row, 0)
        path = item.data(_PATH_ROLE) if item is not None else None
        if isinstance(path, Path):
            open_with_default_app(self, path)

    def _open_preview_row(self, row: int, _column: int) -> None:
        item = self._preview_table.item(row, 0)
        path = item.data(_PATH_ROLE) if item is not None else None
        if isinstance(path, Path):
            open_with_default_app(self, path)

    # ------------------------------------------------------------------ planning

    def _update_mode_description(self) -> None:
        mode = self._current_mode()
        self._mode_description.setText(MODE_DESCRIPTIONS[mode])

    def _current_mode(self) -> OrganizationMode:
        try:
            return OrganizationMode(self._mode_combo.currentData())
        except ValueError:
            return OrganizationMode.CONTENT

    def _mode_changed(self, _index: int) -> None:
        self._update_mode_description()
        if self._root is not None:
            self._start_plan_for_current()

    def _start_plan_for_current(self) -> None:
        if self._root is None:
            return
        self._cancel_active()
        mode = self._current_mode()
        generation = self._generation
        cancel_event = threading.Event()
        self._cancel_event = cancel_event
        self._busy = True
        self._plan = None

        total = len(self._listing.files) if self._listing is not None else 0
        analyzing = "Reading file contents on this PC and matching topics…" if mode is OrganizationMode.CONTENT else "Sorting files into groups…"
        if total:
            summary = f"Analyzing {_plural(total, 'file')}…" if mode is OrganizationMode.CONTENT else f"Preparing a plan for {_plural(total, 'file')}…"
            status = analyzing
        else:
            summary = "Checking folder…"
            status = analyzing
        self._plan_summary.setText(summary)
        self._plan_summary.show()
        self._plan_note.hide()
        self._clear_preview_table()
        self._placeholder.setText(
            "This folder has no loose files at the top level, so there is nothing to sort."
            if total == 0
            else "Building your preview. Nothing is moved until you click Organize."
        )
        self._preview_stack.setCurrentIndex(0)
        self._progress.setRange(0, max(1, total))
        self._progress.setValue(0)
        self._progress.show()
        self._status.setText(status)
        self._status.show()
        self._update_actions()

        task = _PlanTask(generation, self._root, mode, cancel_event, self._signals)
        self._pool.start(task)

    @Slot(int, int, int, str)
    def _on_progress(self, generation: int, done: int, total: int, name: str) -> None:
        if generation != self._generation or not self._busy:
            return
        self._progress.setRange(0, max(1, total))
        self._progress.setValue(done)
        mode = self._current_mode()
        if mode is OrganizationMode.CONTENT:
            shown = self._status.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, 210)
            self._status.setText(f"Reading contents… {done} of {total} · {shown}")
        else:
            self._status.setText(f"Preparing plan… {done} of {total}")
        self._placeholder.setText(
            "Reading file contents locally. Nothing is uploaded or sent anywhere."
            if mode is OrganizationMode.CONTENT
            else "Grouping files. Nothing is moved until you click Organize."
        )

    @Slot(int, object)
    def _on_plan_ready(self, generation: int, plan: object) -> None:
        if generation != self._generation or not self._busy or not isinstance(plan, OrganizationPlan):
            return
        self._busy = False
        self._cancel_event = None
        self._progress.hide()
        self._status.hide()
        self._set_plan(plan)
        self._update_actions()

    @Slot(int, str)
    def _on_plan_failed(self, generation: int, message: str) -> None:
        if generation != self._generation or not self._busy:
            return
        self._busy = False
        self._cancel_event = None
        self._plan = None
        self._progress.hide()
        self._status.hide()
        self._clear_preview_table()
        self._plan_summary.setText("The plan could not be prepared")
        self._plan_summary.show()
        self._plan_note.hide()
        self._placeholder.setText(f"Something went wrong while reading this folder:\n{message}")
        self._preview_stack.setCurrentIndex(0)
        self._update_actions()

    def _clear_preview_table(self) -> None:
        self._preview_table.clearContents()
        self._preview_table.setRowCount(0)

    def _show_placeholder(self, message: str, summary: str) -> None:
        self._clear_preview_table()
        self._placeholder.setText(message)
        self._preview_stack.setCurrentIndex(0)
        self._plan_summary.setText(summary)
        self._plan_summary.show()
        self._plan_note.hide()

    def _set_plan(self, plan: OrganizationPlan) -> None:
        self._plan = plan
        self._clear_preview_table()
        moves = plan.moves
        if not moves:
            self._plan_summary.setText("No loose files to organize" if self._listing and not self._listing.files else "Nothing to move")
            self._plan_summary.show()
            self._plan_note.hide()
            if self._listing is not None and not self._listing.files:
                message = (
                    "There are no loose files in this folder. Files inside existing subfolders are left "
                    "untouched — choose another folder, or add files here and press Refresh."
                )
            else:
                message = "There is nothing to move with this method. Try another grouping method or folder."
            self._placeholder.setText(message)
            self._preview_stack.setCurrentIndex(0)
            return

        table = self._preview_table
        table.setUpdatesEnabled(False)
        table.setRowCount(len(moves))
        ink_brush = QBrush(_INK)
        accent_brush = QBrush(_ACCENT)
        muted_brush = QBrush(_MUTED)
        folder_font = QFont(table.font())
        folder_font.setBold(True)
        for row, move in enumerate(moves):
            file_item = QTableWidgetItem(move.source.name)
            file_item.setData(_PATH_ROLE, move.source)
            file_item.setIcon(file_icon(move.source))
            file_item.setForeground(ink_brush)
            file_item.setToolTip(f"{move.source}\n→ {move.target}\nDouble-click to open in its app")
            folder_item = QTableWidgetItem(move.target.parent.name)
            folder_item.setIcon(folder_icon())
            folder_item.setForeground(accent_brush)
            folder_item.setFont(folder_font)
            folder_item.setToolTip(str(move.target.parent))
            reason_item = QTableWidgetItem(move.reason)
            reason_item.setForeground(muted_brush)
            reason_item.setToolTip(move.reason)
            table.setItem(row, 0, file_item)
            table.setItem(row, 1, folder_item)
            table.setItem(row, 2, reason_item)
        table.setUpdatesEnabled(True)
        table.scrollToTop()

        self._plan_summary.setText(
            f"{_plural(plan.file_count, 'file')}  →  {_plural(plan.folder_count, 'folder')}"
        )
        self._plan_summary.show()
        self._plan_note.setText("Preview only — nothing has been moved yet.")
        self._plan_note.show()
        self._preview_stack.setCurrentIndex(1)
        self._organize_btn.setText(f"Organize {_plural(plan.file_count, 'file')}")
        self._organize_btn.setToolTip("Move these files into the folders shown in the preview. You can undo afterwards.")

    def _update_actions(self) -> None:
        can_organize = bool(not self._busy and self._plan is not None and self._plan.moves)
        self._organize_btn.setEnabled(can_organize)
        if not can_organize:
            self._organize_btn.setText("Organize")
        self._refresh_btn.setEnabled(self._root is not None and not self._busy)
        self._undo_btn.setEnabled(self._pending_undo is not None and not self._busy)

    # ------------------------------------------------------------------- applying

    def _organize(self) -> None:
        if self._busy or self._plan is None or not self._plan.moves:
            return
        plan = self._plan
        confirm = QMessageBox(self)
        confirm.setIcon(QMessageBox.Icon.Question)
        confirm.setWindowTitle("Organize files")
        confirm.setText(
            f"Move {_plural(plan.file_count, 'file')} into {_plural(plan.folder_count, 'folder')}?"
        )
        confirm.setInformativeText(
            f"In: {plan.root}\n\n"
            "You can restore this batch afterwards with Undo last. Files with the same name "
            "as an existing file will be given a numbered name instead of being overwritten."
        )
        organize_button = confirm.addButton("Organize", QMessageBox.ButtonRole.AcceptRole)
        organize_button.setProperty("role", "primary")
        cancel_button = confirm.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        confirm.setDefaultButton(cancel_button)
        confirm.exec()
        if confirm.clickedButton() is not organize_button:
            return

        self._organize_btn.begin()
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                result = apply_plan(plan, journal_dir=self._journal_dir)
            finally:
                QApplication.restoreOverrideCursor()
        except OrganizerError as exc:
            self._organize_btn.finish(False)
            QMessageBox.warning(self, "Could not organize files", str(exc))
            self._update_undo_button()
            self._update_actions()
            return

        self._organize_btn.finish(result.moved > 0)
        self._show_apply_result(result, plan.folder_count)
        self._update_undo_button()
        if self._root == plan.root:
            self.load_folder(plan.root)
        else:
            self._update_actions()

    def _show_apply_result(self, result: ApplyResult, planned_folders: int) -> None:
        if result.moved == 0:
            message = "No files were moved."
            if result.failures:
                message += "\n\n" + _failure_lines(result.failures)
            QMessageBox.warning(self, "Nothing was moved", message)
            return
        if result.failures:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Organization partly complete")
            box.setText(
                f"Moved {_plural(result.moved, 'file')}, but {_plural(len(result.failures), 'file')} could not be moved."
            )
            box.setInformativeText(
                f"{_failure_lines(result.failures)}\n\n"
                "The files that moved can be restored with Undo last."
            )
            box.exec()
            return
        folders = max(planned_folders, len(result.folders_touched))
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Organization complete")
        box.setText(f"Moved {_plural(result.moved, 'file')} into {_plural(folders, 'folder')}.")
        box.setInformativeText("Changed your mind? Use Undo last in the top-right corner to put everything back.")
        box.exec()

    def _update_undo_button(self) -> None:
        try:
            info = latest_undo(self._journal_dir)
        except Exception:
            info = None
        self._pending_undo = info
        if info is None:
            self._undo_btn.setText("Undo last")
            self._undo_btn.setToolTip("There is no organization batch to undo.")
        else:
            self._undo_btn.setText(f"Undo last ({info.file_count})")
            when = info.created[:19].replace("T", " ") if info.created else ""
            self._undo_btn.setToolTip(
                f"Restore {_plural(info.file_count, 'file')} moved from:\n{info.root}"
                + (f"\n{when}" if when else "")
            )
        self._undo_btn.setEnabled(info is not None and not self._busy)

    def _undo_last(self) -> None:
        if self._busy:
            return
        info = self._pending_undo
        if info is None:
            self._update_undo_button()
            return
        confirm = QMessageBox(self)
        confirm.setIcon(QMessageBox.Icon.Question)
        confirm.setWindowTitle("Undo last organization")
        confirm.setText(f"Restore {_plural(info.file_count, 'file')} to their original folder?")
        confirm.setInformativeText(
            f"Folder: {info.root}\n\n"
            "Files go back to their original names. Folders created by this app are removed if they are empty."
        )
        restore_button = confirm.addButton("Restore files", QMessageBox.ButtonRole.AcceptRole)
        restore_button.setProperty("role", "primary")
        cancel_button = confirm.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        confirm.setDefaultButton(cancel_button)
        confirm.exec()
        if confirm.clickedButton() is not restore_button:
            return

        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                result = undo_latest(self._journal_dir)
            finally:
                QApplication.restoreOverrideCursor()
        except OrganizerError as exc:
            QMessageBox.warning(self, "Could not undo", str(exc))
            self._update_undo_button()
            self._update_actions()
            return

        self._show_undo_result(result)
        self._update_undo_button()
        if self._root is not None and self._root == result.root:
            self.load_folder(self._root)
        else:
            self._update_actions()

    def _show_undo_result(self, result: UndoResult) -> None:
        if result.failures:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Undo partly complete")
            box.setText(
                f"Restored {_plural(result.restored, 'file')}, but {_plural(len(result.failures), 'file')} could not be restored."
            )
            box.setInformativeText(
                f"{_failure_lines(result.failures)}\n\nThe remaining files are still recorded for another undo attempt."
            )
            box.exec()
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Undo complete")
        box.setText(f"Restored {_plural(result.restored, 'file')} to {result.root.name or result.root}.")
        box.setInformativeText("They are back in their original folder with their original names.")
        box.exec()
