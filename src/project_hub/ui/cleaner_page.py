"""Cleaner page: see installed apps and the biggest files, then uninstall or delete for good.

Everything here is permanent (no Recycle Bin). Nothing is touched until the user ticks items,
presses the red button, reads the full list in a confirmation window, and ticks "I understand".
"""

from __future__ import annotations

from PySide6.QtGui import (
    QKeySequence,
    QShortcut,
)

import os
import string
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import cleaner_apps as apps_core
from ..core import cleaner_files as files_core
from ..core.filekinds import format_size
from .browsing import open_with_default_app, plural
from .widgets import (
    busy_bar,
    content_card,
    label,
    project_bar,
    set_status,
    setup_table,
    table_frame,
    when_on_screen,
)
from .motion import AnimatedButton

_ITEM_ROLE = Qt.ItemDataRole.UserRole
_KEY_ROLE = Qt.ItemDataRole.UserRole + 1
class _SortItem(QTableWidgetItem):
    """A table cell that sorts by a real value (bytes, timestamp) instead of its text."""

    def __init__(self, text: str, key: object) -> None:
        super().__init__(text)
        self.setData(_KEY_ROLE, key)

    def __lt__(self, other: QTableWidgetItem) -> bool:  # type: ignore[override]
        mine, theirs = self.data(_KEY_ROLE), other.data(_KEY_ROLE)
        try:
            return mine < theirs
        except TypeError:
            return super().__lt__(other)


class ConfirmDialog(QDialog):
    """Lists exactly what will be destroyed; the red button stays off until the box is ticked."""

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        heading: str,
        lines: list[str],
        warnings: list[str],
        action_text: str,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(720, 520)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        head = QLabel(heading)
        head.setWordWrap(True)
        head.setProperty("role", "emptyTitle")
        layout.addWidget(head)
        if warnings:
            warn = QLabel("\n".join(f"• {text}" for text in warnings))
            warn.setWordWrap(True)
            warn.setStyleSheet("color:#B42318;font-weight:600;")
            layout.addWidget(warn)
        self.listing = QPlainTextEdit()
        self.listing.setReadOnly(True)
        self.listing.setPlainText("\n".join(lines))  # every item: never delete what wasn't shown
        self.listing.setAccessibleName("Items that will be deleted")
        layout.addWidget(self.listing, 1)
        self.acknowledge = QCheckBox("I understand this is permanent: nothing goes to the Recycle Bin and it can't be undone.")
        self.acknowledge.setAccessibleName("Acknowledge permanent deletion")
        layout.addWidget(self.acknowledge)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_btn = AnimatedButton("Cancel")
        self.cancel_btn.setDefault(True)
        self.cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_btn)
        self.action_btn = AnimatedButton(action_text)
        self.action_btn.setProperty("role", "dangerSolid")
        self.action_btn.setEnabled(False)
        self.action_btn.setAutoDefault(False)
        self.action_btn.clicked.connect(self.accept)
        buttons.addWidget(self.action_btn)
        layout.addLayout(buttons)
        self.acknowledge.toggled.connect(self.action_btn.setEnabled)

    @staticmethod
    def ask(
        parent: QWidget | None,
        title: str,
        heading: str,
        lines: list[str],
        warnings: list[str],
        action_text: str,
    ) -> bool:
        dialog = ConfirmDialog(parent, title, heading, lines, warnings, action_text)
        return dialog.exec() == QDialog.DialogCode.Accepted


class _Signals(QObject):
    done = Signal(int, str, object)
    failed = Signal(int, str, str)
    progress = Signal(int, str)
    item = Signal(int, object)


class _Task(QRunnable):
    def __init__(
        self,
        generation: int,
        kind: str,
        work: Callable[[Callable[[], bool], Callable[[str], None], Callable[[object], None]], object],
        signals: _Signals,
        cancel: threading.Event,
    ) -> None:
        super().__init__()
        self._generation = generation
        self._kind = kind
        self._work = work
        self._signals = signals
        self._cancel = cancel

    def run(self) -> None:
        gen, kind = self._generation, self._kind
        try:
            result = self._work(
                self._cancel.is_set,
                lambda text: self._signals.progress.emit(gen, text),
                lambda obj: self._signals.item.emit(gen, obj),
            )
        except files_core.Cancelled:
            self._signals.failed.emit(gen, kind, "Stopped.")
        except Exception as exc:  # worker boundary: report instead of crashing the thread
            self._signals.failed.emit(gen, kind, str(exc) or "Something went wrong.")
        else:
            self._signals.done.emit(gen, kind, result)


def _when(value: datetime | float | None) -> tuple[str, float]:
    if value is None:
        return "Unknown", 0.0
    try:
        moment = value if isinstance(value, datetime) else datetime.fromtimestamp(value)
        key = moment.timestamp()
    except (OSError, OverflowError, ValueError):
        return "Unknown", 0.0
    return moment.strftime("%Y-%m-%d %H:%M" if isinstance(value, float) else "%Y-%m-%d"), key


class CleanerPage(QWidget):
    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("cleanerPage")
        self._busy = False
        self._generation = 0
        self._cancel = threading.Event()
        self._apps_loaded = False
        self._note = ""
        self._root: Path | None = None
        self._folder: Path | None = None
        self._streaming = False
        self._picked: dict[str, files_core.Item] = {}  # what is ticked, kept while browsing folders
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._signals = _Signals(self)
        self._signals.done.connect(self._on_done)
        self._signals.failed.connect(self._on_failed)
        self._signals.progress.connect(self._on_progress)
        self._signals.item.connect(self._on_item)
        self._build_ui()
        self._update_state()
        QShortcut(QKeySequence("Ctrl+F"), self, lambda: self._apps_search.setFocus())

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        bar, self._back_btn = project_bar("Storage Cleaner", self.back_requested.emit, icon="cleaner.png")
        outer.addWidget(bar)

        body = QVBoxLayout()
        body.setContentsMargins(26, 18, 26, 20)
        body.setSpacing(14)
        outer.addLayout(body, 1)
        card, inner = content_card(flat=True)
        body.addWidget(card, 1)
        inner.addWidget(
            label(
                "Deleting here is permanent: nothing goes to the Recycle Bin. Windows, drivers, runtimes, "
                "security tools, system files, and anything holding keys or passwords are never listed.",
                "hint",
                wrap=True,
            )
        )
        self._tabs = QTabWidget()
        self._tabs.setDocumentMode(True)
        self._tabs.addTab(self._build_apps_tab(), "Installed apps")
        self._tabs.addTab(self._build_files_tab(), "Files && folders")
        self._tabs.currentChanged.connect(self._tab_changed)
        inner.addWidget(self._tabs, 1)

        self._busy_bar = busy_bar()
        inner.addWidget(self._busy_bar)
        status = QHBoxLayout()
        status.setContentsMargins(0, 2, 0, 0)
        status.setSpacing(10)
        self._status = label("", "hint", wrap=True)
        status.addWidget(self._status, 1)
        self._cancel_btn = AnimatedButton("Stop")
        self._cancel_btn.setProperty("role", "small")
        self._cancel_btn.clicked.connect(self._cancel_clicked)
        status.addWidget(self._cancel_btn)
        inner.addLayout(status)

    def _bar_button(self, text: str, slot: Callable[[], None], tip: str = "") -> QPushButton:
        button = AnimatedButton(text)
        button.setProperty("role", "small")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if tip:
            button.setToolTip(tip)
        button.clicked.connect(lambda _checked=False: slot())
        return button

    def _build_apps_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(8)
        row = QHBoxLayout()
        self._apps_refresh = self._bar_button("Refresh", self._load_apps, "Read the installed apps again")
        row.addWidget(self._apps_refresh)
        self._apps_search = QLineEdit()
        self._apps_search.setPlaceholderText("Filter apps by name or publisher")
        self._apps_search.setAccessibleName("Filter apps")
        self._apps_search.setClearButtonEnabled(True)
        self._apps_search.textChanged.connect(self._filter_apps)
        row.addWidget(self._apps_search, 1)
        self._apps_all = self._bar_button("Select all shown", lambda: self._set_checks(self._apps_table, True))
        self._apps_none = self._bar_button("Clear selection", lambda: self._set_checks(self._apps_table, False))
        row.addWidget(self._apps_all)
        row.addWidget(self._apps_none)
        layout.addLayout(row)

        self._apps_table = QTableWidget(0, 5)
        self._apps_table.setAccessibleName("Installed apps")
        setup_table(
            self._apps_table,
            ["Name", "Publisher", "Version", "Size", "Installed"],
            [QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.Stretch,
             QHeaderView.ResizeMode.ResizeToContents, QHeaderView.ResizeMode.ResizeToContents,
             QHeaderView.ResizeMode.ResizeToContents],
        )
        self._apps_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._apps_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._apps_table.setSortingEnabled(True)
        self._apps_table.itemChanged.connect(lambda _item: self._update_state())
        layout.addWidget(table_frame(self._apps_table), 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 4, 0, 0)
        foot.setSpacing(10)
        self._apps_summary = label("", "hint")
        foot.addWidget(self._apps_summary, 1)
        self._uninstall_btn = AnimatedButton("Uninstall selected…")
        self._uninstall_btn.setProperty("role", "danger")
        self._uninstall_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._uninstall_btn.clicked.connect(self._uninstall_clicked)
        foot.addWidget(self._uninstall_btn)
        layout.addLayout(foot)
        return page

    def _build_files_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(8)
        row = QHBoxLayout()
        self._location = QComboBox()
        self._location.setAccessibleName("Location to scan")
        for name, path in self._locations():
            self._location.addItem(name, str(path))
        self._location.setCurrentIndex(-1)
        self._location.activated.connect(self._location_chosen)
        row.addWidget(self._location)
        self._mode = QComboBox()
        self._mode.setAccessibleName("What to list")
        self._mode.addItem("Items in this folder", "items")
        self._mode.addItem("Biggest files inside, all levels", "largest")
        self._mode.activated.connect(lambda _index: self._scan_files())
        row.addWidget(self._mode)
        self._up_btn = self._bar_button("Up", self._go_up, "Go to the parent folder")
        row.addWidget(self._up_btn)
        self._rescan_btn = self._bar_button("Rescan", self._scan_files)
        row.addWidget(self._rescan_btn)
        row.addStretch(1)
        self._files_all = self._bar_button("Select all", lambda: self._set_checks(self._files_table, True))
        self._files_none = self._bar_button("Clear selection", lambda: self._set_checks(self._files_table, False))
        row.addWidget(self._files_all)
        row.addWidget(self._files_none)
        layout.addLayout(row)
        self._path_label = label("Choose a location to scan.", "hint")
        layout.addWidget(self._path_label)

        self._files_table = QTableWidget(0, 5)
        self._files_table.setAccessibleName("Files and folders by size")
        self._files_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        setup_table(
            self._files_table,
            ["Name", "Type", "Size", "Modified", "Folder"],
            [QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.ResizeToContents,
             QHeaderView.ResizeMode.ResizeToContents, QHeaderView.ResizeMode.ResizeToContents,
             QHeaderView.ResizeMode.Stretch],
        )
        self._files_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._files_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._files_table.setSortingEnabled(True)
        self._files_table.itemChanged.connect(self._file_check_changed)
        self._files_table.cellDoubleClicked.connect(self._open_row)
        layout.addWidget(table_frame(self._files_table), 1)

        tray_head = QHBoxLayout()
        tray_head.setContentsMargins(0, 4, 0, 0)
        tray_head.setSpacing(8)
        self._tray_title = label("Selected for deletion: nothing yet", "panelTitle")
        tray_head.addWidget(self._tray_title, 1)
        self._tray_remove = self._bar_button("Remove from list", self._tray_remove_clicked,
                                             "Take the highlighted entries off the list (the files stay)")
        self._tray_clear = self._bar_button("Clear all", self._tray_clear_clicked, "Empty the whole list")
        tray_head.addWidget(self._tray_remove)
        tray_head.addWidget(self._tray_clear)
        layout.addLayout(tray_head)
        self._tray = QListWidget()
        self._tray.setAccessibleName("Items selected for deletion")
        self._tray.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._tray.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._tray.setFrameShape(QFrame.Shape.NoFrame)
        self._tray.setMaximumHeight(120)
        self._tray.setMinimumHeight(70)
        self._tray.itemSelectionChanged.connect(self._update_tray_buttons)
        self._tray.itemDoubleClicked.connect(self._open_tray_item)
        layout.addWidget(table_frame(self._tray))
        for widget in (self._tray_title, self._tray_remove, self._tray_clear, self._tray.parentWidget()):
            widget.hide()

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 4, 0, 0)
        foot.setSpacing(10)
        self._files_summary = label("", "hint")
        foot.addWidget(self._files_summary, 1)
        self._delete_btn = AnimatedButton("Delete selected…")
        self._delete_btn.setProperty("role", "danger")
        self._delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delete_btn.clicked.connect(self._delete_clicked)
        foot.addWidget(self._delete_btn)
        layout.addLayout(foot)
        return page

    @staticmethod
    def _locations() -> list[tuple[str, Path]]:
        home = Path.home()
        out: list[tuple[str, Path]] = []
        for name in ("Downloads", "Documents", "Desktop", "Pictures", "Videos", "Music"):
            if (home / name).is_dir():
                out.append((name, home / name))
        temp = os.environ.get("TEMP")
        if temp and Path(temp).is_dir():
            out.append(("Temporary files", Path(temp)))
        for letter in string.ascii_uppercase:
            if os.path.exists(f"{letter}:\\"):
                out.append((f"Drive {letter}:", Path(f"{letter}:\\")))
        return out

    # ------------------------------------------------------------------ plumbing

    def prepare(self) -> None:
        if not self._apps_loaded and not self._busy:
            self._load_apps()

    def cancel_work(self) -> None:
        self._cancel.set()

    def shutdown(self) -> None:
        self._cancel.set()
        self._pool.waitForDone(3000)

    def _start(self, kind: str, work: Callable, message: str) -> bool:
        if self._busy:
            return False
        self._busy = True
        self._generation += 1
        self._cancel = threading.Event()
        self._set_status(message)
        self._update_state()
        self._pool.start(_Task(self._generation, kind, work, self._signals, self._cancel))
        return True

    def _set_status(self, text: str, role: str = "hint") -> None:
        """role: hint = working or neutral, success = finished fine, error = something failed."""
        set_status(self._status, text, role)

    def _finish_status(self, text: str) -> None:
        """Final line of a scan, keeping the result of the delete/uninstall that triggered it."""
        note, self._note = self._note, ""
        self._set_status(f"✓ {note} {text}".replace("✓  ", "✓ ").strip(), "success")

    def _cancel_clicked(self) -> None:
        self._cancel.set()
        self._set_status("Stopping…")

    def _tab_changed(self, index: int) -> None:
        if index == 1 and self._folder is None and self._location.count() and not self._busy:
            self._location.setCurrentIndex(0)
            self._location_chosen(0)

    def _update_state(self) -> None:
        idle = not self._busy
        self._cancel_btn.setVisible(self._busy)
        self._busy_bar.setVisible(self._busy)
        for widget in (
            self._apps_refresh, self._apps_all, self._apps_none, self._files_all, self._files_none,
            self._location, self._mode, self._rescan_btn,
        ):
            widget.setEnabled(idle)
        self._up_btn.setEnabled(idle and self._folder is not None and self._folder != self._root)
        picked_apps = self._checked(self._apps_table)
        picked_files = list(self._picked.values())
        self._uninstall_btn.setEnabled(idle and bool(picked_apps))
        self._delete_btn.setEnabled(idle and bool(picked_files))
        self._tray_clear.setEnabled(idle and bool(picked_files))
        self._refresh_tray(picked_files)
        total_apps = sum(getattr(a, "size", 0) or 0 for a in picked_apps)
        total_files = sum(getattr(i, "size", 0) or 0 for i in picked_files)
        self._apps_summary.setText(
            f"{plural(len(picked_apps), 'app')} selected · {format_size(total_apps)}"
            if picked_apps else f"{plural(self._apps_table.rowCount(), 'app')} listed"
        )
        self._files_summary.setText(
            f"{plural(len(picked_files), 'item')} selected · {format_size(total_files)}"
            if picked_files else f"{plural(self._files_table.rowCount(), 'item')} listed"
        )

    @staticmethod
    def _checked(table: QTableWidget) -> list:
        out = []
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            if item is not None and item.checkState() == Qt.CheckState.Checked and not table.isRowHidden(row):
                out.append(item.data(_ITEM_ROLE))
        return out

    def _set_checks(self, table: QTableWidget, on: bool) -> None:
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        table.blockSignals(True)
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            if item is not None and not table.isRowHidden(row):
                item.setCheckState(state)
                if table is self._files_table:
                    self._remember(item)
        table.blockSignals(False)
        self._update_state()

    # --- the selection list that follows you from folder to folder

    def _remember(self, cell: QTableWidgetItem) -> None:
        data = cell.data(_ITEM_ROLE)
        if not isinstance(data, files_core.Item):
            return
        key = str(data.path)
        if cell.checkState() == Qt.CheckState.Checked:
            self._picked[key] = data
        else:
            self._picked.pop(key, None)

    def _file_check_changed(self, cell: QTableWidgetItem) -> None:
        if cell.column() == 0:
            self._remember(cell)
        self._update_state()

    def _refresh_tray(self, picked: list) -> None:
        total = sum(item.size for item in picked)
        self._tray_title.setText(
            f"Selected for deletion: {plural(len(picked), 'item')} · {format_size(total)}"
            if picked else "Selected for deletion: nothing yet. Tick items in any folder and they stay here."
        )
        keep = {self._tray.item(r).data(_ITEM_ROLE) for r in range(self._tray.count()) if self._tray.item(r).isSelected()}
        for widget in (self._tray_title, self._tray_remove, self._tray_clear, self._tray.parentWidget()):
            widget.setVisible(bool(picked))
        self._tray.blockSignals(True)
        self._tray.clear()
        for item in sorted(picked, key=lambda i: i.size, reverse=True):
            entry = QListWidgetItem(f"{format_size(item.size):>10}   {item.path}")
            entry.setData(_ITEM_ROLE, str(item.path))
            entry.setToolTip(str(item.path))
            self._tray.addItem(entry)
            if str(item.path) in keep:
                entry.setSelected(True)
        self._tray.blockSignals(False)
        self._update_tray_buttons()

    def _update_tray_buttons(self) -> None:
        self._tray_remove.setEnabled(not self._busy and bool(self._tray.selectedItems()))

    def _uncheck_row_for(self, key: str) -> None:
        table = self._files_table
        table.blockSignals(True)
        for row in range(table.rowCount()):
            cell = table.item(row, 0)
            data = cell.data(_ITEM_ROLE) if cell is not None else None
            if isinstance(data, files_core.Item) and str(data.path) == key:
                cell.setCheckState(Qt.CheckState.Unchecked)
        table.blockSignals(False)

    def _tray_remove_clicked(self) -> None:
        for entry in self._tray.selectedItems():
            key = entry.data(_ITEM_ROLE)
            self._picked.pop(key, None)
            self._uncheck_row_for(key)
        self._update_state()

    def _tray_clear_clicked(self) -> None:
        for key in list(self._picked):
            self._uncheck_row_for(key)
        self._picked.clear()
        self._update_state()

    def _name_cell(self, text: str, obj: object) -> QTableWidgetItem:
        cell = _SortItem(text, text.casefold())
        cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
        cell.setCheckState(Qt.CheckState.Unchecked)
        cell.setData(_ITEM_ROLE, obj)
        return cell

    # ------------------------------------------------------------------ apps

    def _load_apps(self) -> None:
        self._start("apps", lambda cancelled, say, emit: apps_core.list_apps(cancelled), "Reading installed apps…")

    def _fill_apps(self, found: list) -> None:
        table = self._apps_table
        table.setSortingEnabled(False)
        table.blockSignals(True)
        table.setRowCount(0)
        for app in found:
            row = table.rowCount()
            table.insertRow(row)
            table.setItem(row, 0, self._name_cell(app.name, app))
            table.setItem(row, 1, _SortItem(app.publisher, app.publisher.casefold()))
            table.setItem(row, 2, _SortItem(app.version, app.version))
            size_text = "Unknown" if app.size is None else ("~" if app.size_is_estimate else "") + format_size(app.size)
            table.setItem(row, 3, _SortItem(size_text, app.size if app.size is not None else -1))
            text, key = _when(app.installed)
            table.setItem(row, 4, _SortItem(text, key))
        table.blockSignals(False)
        table.setSortingEnabled(True)
        table.sortByColumn(3, Qt.SortOrder.DescendingOrder)
        self._apps_loaded = True
        self._filter_apps()
        total = sum(app.size or 0 for app in found)
        self._finish_status(f"{plural(len(found), 'app')}, about {format_size(total)}. Click a column title to sort.")

    def _filter_apps(self) -> None:
        needle = self._apps_search.text().strip().casefold()
        for row in range(self._apps_table.rowCount()):
            app = self._apps_table.item(row, 0).data(_ITEM_ROLE)
            hide = bool(needle) and needle not in f"{app.name} {app.publisher}".casefold()
            self._apps_table.setRowHidden(row, hide)
        self._update_state()

    def _uninstall_clicked(self) -> None:
        chosen = self._checked(self._apps_table)
        if not chosen:
            return

        def preview(cancelled, say, emit):
            out = []
            for app in chosen:
                spots = []
                for path in apps_core.find_leftovers(app):
                    spots.append((path, files_core.tree_size(path, cancelled)[0]))
                out.append((app, spots))
            return out

        self._start("preview_apps", preview, "Looking for each app's leftover files…")

    def _confirm_uninstall(self, preview: list) -> None:
        lines: list[str] = []
        for app, spots in preview:
            size = format_size(app.size) if app.size else "size unknown"
            lines.append(f"UNINSTALL  {app.name}  ({size})")
            for path, nbytes in spots:
                lines.append(f"    then delete  {path}  ({format_size(nbytes)})")
            if not spots:
                lines.append("    (no leftover folders found)")
        warnings = ["Each app's own uninstaller runs first. Its leftover folders are deleted only if that succeeded."]
        if not ConfirmDialog.ask(
            self, "Confirm uninstall",
            f"Uninstall {plural(len(preview), 'app')} and permanently delete their leftover files?",
            lines, warnings, "Uninstall and delete",
        ):
            self._set_status("Cancelled. Nothing was changed.")
            return
        plan = [(app, [path for path, _ in spots]) for app, spots in preview]

        def run(cancelled, say, emit):
            results = []
            for app, leftovers in plan:
                if cancelled():
                    break
                results.append(apps_core.uninstall_app(app, cancelled, say, leftovers))
            return results

        self._start("uninstall", run, "Uninstalling…")

    def _after_uninstall(self, results: list) -> None:
        ok = [r for r in results if r.ok]
        bad = [r for r in results if not r.ok]
        freed = sum(r.freed for r in ok)
        leftovers_failed = [(p, why) for r in ok for p, why in r.failed]
        self._note = (
            f"Uninstalled {plural(len(ok), 'app')}, freed about {format_size(freed)} of leftovers."
            + (f" {len(bad)} could not be uninstalled." if bad else "")
        )
        problems = [f"{r.app.name}: {r.message}" for r in bad] + [f"{p}: {why}" for p, why in leftovers_failed]
        if problems:
            QMessageBox.warning(self, "Some things were not removed", "\n".join(problems[:15]))
        self._load_apps_later()

    def _load_apps_later(self) -> None:
        self._busy = False
        self._load_apps()

    # ------------------------------------------------------------------ files

    def _location_chosen(self, index: int) -> None:
        data = self._location.itemData(index)
        if not data:
            return
        self._root = self._folder = Path(data)
        self._scan_files()

    def _go_up(self) -> None:
        if self._folder is not None and self._root is not None and self._folder != self._root:
            self._folder = self._folder.parent
            self._scan_files()

    def _open_row(self, row: int, _column: int) -> None:
        item = self._files_table.item(row, 0)
        data = item.data(_ITEM_ROLE) if item is not None else None
        if self._busy or not isinstance(data, files_core.Item):
            return
        if data.is_dir:
            if self._mode.currentData() == "items":
                self._folder = data.path
                self._scan_files()
            return
        open_with_default_app(self, data.path)

    def _open_tray_item(self, item: QListWidgetItem) -> None:
        data = item.data(_ITEM_ROLE)
        if isinstance(data, str) and data:
            open_with_default_app(self, Path(data))

    def _scan_files(self) -> None:
        folder = self._folder
        if folder is None or self._busy:
            return
        largest = self._mode.currentData() == "largest"
        self._path_label.setText(str(folder))
        table = self._files_table
        table.setSortingEnabled(False)
        table.blockSignals(True)
        table.setRowCount(0)
        table.blockSignals(False)
        self._streaming = not largest
        if largest:
            work = lambda cancelled, say, emit: files_core.largest_files(  # noqa: E731
                folder, cancel=cancelled, progress=lambda n: say(f"Looked at {n:,} files…")
            )
            kind = "largest"
        else:
            work = lambda cancelled, say, emit: files_core.list_items(folder, cancelled, emit)  # noqa: E731
            kind = "items"
        self._start(kind, work, f"Measuring {folder}…")

    def _add_file_row(self, item: files_core.Item) -> None:
        table = self._files_table
        row = table.rowCount()
        table.insertRow(row)
        table.blockSignals(True)
        name_cell = self._name_cell(item.name, item)
        if str(item.path) in self._picked:
            name_cell.setCheckState(Qt.CheckState.Checked)  # ticked earlier, maybe in another folder
        table.setItem(row, 0, name_cell)
        kind = "Folder" if item.is_dir else (item.path.suffix.lstrip(".").upper() + " file" if item.path.suffix else "File")
        table.setItem(row, 1, _SortItem(kind, kind.casefold()))
        table.setItem(row, 2, _SortItem(format_size(item.size), item.size))
        text, key = _when(item.modified)
        table.setItem(row, 3, _SortItem(text, key))
        table.setItem(row, 4, _SortItem(str(item.path.parent), str(item.path.parent).casefold()))
        table.blockSignals(False)

    def _finish_files(self, found: list) -> None:
        table = self._files_table
        if not self._streaming:
            for item in found:
                self._add_file_row(item)
        table.setColumnHidden(4, self._mode.currentData() != "largest")
        table.setSortingEnabled(True)
        table.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        total = sum(item.size for item in found)
        self._finish_status(
            f"{plural(len(found), 'item')}, {format_size(total)}. Double-click a folder to open it, "
            "a file to open it in its app; click a column title to sort."
        )

    def _delete_clicked(self) -> None:
        chosen = list(self._picked.values())
        if not chosen:
            return
        paths = [item.path for item in chosen]
        self._start(
            "preview_files",
            lambda cancelled, say, emit: files_core.preview_delete(paths, cancelled),
            "Counting what would be deleted…",
        )

    def _confirm_delete(self, preview: files_core.DeletePreview) -> None:
        if not preview.entries:
            QMessageBox.information(
                self, "Nothing to delete",
                "None of the selected items can be deleted:\n"
                + "\n".join(f"{p}: {why}" for p, why in preview.refused[:10]),
            )
            self._set_status("Nothing was deleted.")
            return
        lines = [
            f"{format_size(size):>10}  {path}  " + (f"(folder, {plural(count, 'file')})" if is_dir else "")
            for path, size, count, is_dir in preview.entries
        ]
        warnings: list[str] = []
        if preview.refused:
            warnings.append(f"{plural(len(preview.refused), 'item')} will be skipped (protected or gone).")
        if preview.sensitive_files:
            warnings.append(
                f"{plural(preview.sensitive_files, 'file')} inside look like keys, passwords, or logins."
            )
        if preview.cloud:
            warnings.append("Some items are in OneDrive: deleting them also removes the cloud copy.")
        paths = [path for path, *_rest in preview.entries]
        if not ConfirmDialog.ask(
            self, "Confirm permanent delete",
            f"Permanently delete {plural(len(paths), 'item')} ({plural(preview.total_files, 'file')}, "
            f"{format_size(preview.total_bytes)})?",
            lines, warnings, "Delete forever",
        ):
            self._set_status("Cancelled. Nothing was deleted.")
            return
        self._start(
            "delete",
            lambda cancelled, say, emit: files_core.hard_delete(paths, cancelled, say),
            "Deleting…",
        )

    def _after_delete(self, result: files_core.DeleteResult) -> None:
        self._note = (
            f"Deleted {plural(len(result.deleted), 'item')}, freed about {format_size(result.freed)}."
            + (f" {len(result.failed)} could not be removed." if result.failed else "")
        )
        for gone in result.deleted:  # deleted items (and anything inside them) leave the list
            base = str(gone)
            for key in [k for k in self._picked if k == base or k.startswith(base.rstrip("\\/") + os.sep)]:
                del self._picked[key]
        if result.failed:
            QMessageBox.warning(
                self, "Some items were not deleted",
                "\n".join(f"{path}: {why}" for path, why in result.failed[:15]),
            )
        self._busy = False
        if self._folder is None:
            self._finish_status("")
            self._update_state()
        else:
            self._scan_files()  # shows the result above once the rescan is done

    # ------------------------------------------------------------------ results

    def _on_item(self, generation: int, item: object) -> None:
        if generation == self._generation and self._streaming and isinstance(item, files_core.Item):
            self._add_file_row(item)

    def _on_progress(self, generation: int, text: str) -> None:
        if generation == self._generation:
            self._set_status(text)

    def _on_failed(self, generation: int, kind: str, message: str) -> None:
        if generation != self._generation:
            return
        self._busy = False
        if kind in {"items", "largest"}:
            self._files_table.setSortingEnabled(True)
        note, self._note = self._note, ""
        stopped = message == "Stopped."
        text = f"{note} {message}".strip()
        self._set_status(text if stopped else f"✗ {text}", "hint" if stopped else "error")
        self._update_state()

    def _on_done(self, generation: int, kind: str, result: object) -> None:
        if generation != self._generation:
            return
        when_on_screen(self, lambda: self._show_result(generation, kind, result))

    def _show_result(self, generation: int, kind: str, result: object) -> None:
        if generation != self._generation:
            return
        self._busy = False
        if kind == "apps":
            self._fill_apps(result)  # type: ignore[arg-type]
        elif kind in {"items", "largest"}:
            self._finish_files(result)  # type: ignore[arg-type]
        elif kind == "preview_files":
            self._set_status("Review the list and confirm to continue.")
            self._update_state()
            self._confirm_delete(result)  # type: ignore[arg-type]
        elif kind == "preview_apps":
            self._set_status("Review the list and confirm to continue.")
            self._update_state()
            self._confirm_uninstall(result)  # type: ignore[arg-type]
        elif kind == "delete":
            self._after_delete(result)  # type: ignore[arg-type]
        elif kind == "uninstall":
            self._after_uninstall(result)  # type: ignore[arg-type]
        self._update_state()
