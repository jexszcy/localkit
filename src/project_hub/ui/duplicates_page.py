"""Duplicate Finder page: scan a folder, tick extra copies, delete them for good."""

from __future__ import annotations

from PySide6.QtGui import (
    QKeySequence,
    QShortcut,
)

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from ..core import cleaner_files, duplicates
from ..core.filekinds import format_size
from .browsing import open_with_default_app, plural
from .cleaner_page import ConfirmDialog
from .motion import AnimatedStack
from .tool_page import ToolPage, button, empty_card
from .widgets import label, setup_table, table_frame

_PATH_ROLE = Qt.ItemDataRole.UserRole
_MAX_ROWS = 3000
_SET_COLUMN = 4


def _changed_on(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return "Unknown"


def _is_drive(folder: Path) -> bool:
    return folder.parent == folder


class DuplicatesPage(ToolPage):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            "Duplicate Finder",
            "duplicates.png",
            "Finds files with identical content, whatever they are called. Deleting is permanent (no Recycle "
            "Bin), one copy of each set always stays, and system, key, and login files are never listed.",
            parent,
        )
        self.folder: Path | None = None
        self.groups: tuple[duplicates.Group, ...] = ()

        self.stack = AnimatedStack()
        self.body.addWidget(self.stack, 1)
        self.stack.addWidget(empty_card(
            "Choose a folder to scan", "Drop a folder here, or browse this PC. Nothing is deleted by scanning.",
            button("Choose folder…", lambda: self.pick_folder(self.scan, self.folder), role="primary"),
        ))
        workspace = QWidget()
        self.stack.addWidget(workspace)
        inner = QVBoxLayout(workspace)
        inner.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.folder_label = label("", "hint", wrap=True)
        row.addWidget(self.folder_label, 1)
        self.choose_btn = button("Change folder…", lambda: self.pick_folder(self.scan, self.folder))
        row.addWidget(self.choose_btn)
        inner.addLayout(row)
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName("Sets of identical files")
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        setup_table(
            self.table,
            ["Name", "Folder", "Modified", "Size", "Set"],
            [QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.Stretch,
             QHeaderView.ResizeMode.ResizeToContents, QHeaderView.ResizeMode.ResizeToContents,
             QHeaderView.ResizeMode.ResizeToContents],
        )
        self.table.itemChanged.connect(lambda _item: self._update())
        self.table.cellDoubleClicked.connect(self._open_row)
        inner.addWidget(table_frame(self.table), 1)

        self.extras_btn = button("Tick all extra copies", self.tick_extras, role="",
                                 tip="In sets you haven't ticked yet, ticks every copy except the first")
        self.delete_btn = button("Delete ticked…", self.delete, role="")
        self.delete_btn.setProperty("role", "danger")
        self.finish_layout(self.extras_btn, self.delete_btn)
        self._update()
        QShortcut(QKeySequence("Ctrl+O"), self, lambda: self.pick_folder(self.scan, self.folder))

    def _ticked(self) -> set[Path]:
        chosen = set()
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item.checkState() == Qt.CheckState.Checked:
                chosen.add(item.data(_PATH_ROLE))
        return chosen

    def _update(self) -> None:
        chosen = self.folder is not None
        self.extras_btn.setVisible(chosen)
        self.delete_btn.setVisible(chosen)
        if self._busy:
            return
        self.extras_btn.setEnabled(bool(self.groups))
        self.delete_btn.setEnabled(bool(self._ticked()))

    def busy_changed(self, busy: bool) -> None:
        super().busy_changed(busy)
        for widget in (self.choose_btn, self.extras_btn, self.delete_btn, self.table):
            widget.setEnabled(not busy)
        self._update()

    def scan(self, folder: Path, note: str = "") -> None:
        if _is_drive(folder):
            self.set_status("A whole drive can't be scanned. Choose a folder inside it.", "error")
            return
        self.folder = folder
        self.folder_label.setText(str(folder))
        self.stack.setCurrentIndex(1)
        self.groups = ()
        self.table.setRowCount(0)
        self.run_job(
            self.choose_btn,
            lambda cancelled, say: duplicates.find_duplicates(folder, cancelled, say),
            lambda result: self._show(result, note),
            f"Scanning {folder}…",
        )

    def _show(self, result: duplicates.ScanResult, note: str) -> None:
        self.groups = result.groups
        rows = 0
        self.table.blockSignals(True)
        for number, group in enumerate(result.groups, start=1):
            if rows + len(group.paths) > _MAX_ROWS:
                break
            for path in group.paths:
                self.table.insertRow(rows)
                cell = QTableWidgetItem(path.name)
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                cell.setCheckState(Qt.CheckState.Unchecked)
                cell.setData(_PATH_ROLE, path)
                cell.setToolTip(str(path))
                self.table.setItem(rows, 0, cell)
                for column, text in enumerate(
                    (self._relative(path.parent), _changed_on(path), format_size(group.size), str(number)), start=1
                ):
                    other = QTableWidgetItem(text)
                    other.setToolTip(str(path))
                    self.table.setItem(rows, column, other)
                rows += 1
        self.table.blockSignals(False)
        wasted = sum(group.wasted for group in result.groups)
        text = (
            f"{plural(len(result.groups), 'set')} of duplicates, {format_size(wasted)} in extra copies."
            if result.groups else f"No duplicates among {result.looked_at:,} files."
        )
        if result.skipped:
            text += f" {plural(result.skipped, 'item')} skipped (unreadable or online-only)."
        if rows < sum(len(group.paths) for group in result.groups):
            text += " Showing the biggest sets only."
        self.set_status(f"{note} {text}".strip(), "success")
        self._update()

    def _relative(self, parent: Path) -> str:
        try:
            text = str(parent.relative_to(self.folder))
        except (TypeError, ValueError):
            return str(parent)
        return "(this folder)" if text == "." else text

    def tick_extras(self) -> None:
        """Sets with any tick already are left alone: that choice was made by hand."""
        rows = range(self.table.rowCount())
        number = [self.table.item(row, _SET_COLUMN).text() for row in rows]
        touched = {number[row] for row in rows if self.table.item(row, 0).checkState() == Qt.CheckState.Checked}
        seen: set[str] = set()
        self.table.blockSignals(True)
        for row in rows:
            if number[row] in seen and number[row] not in touched:
                self.table.item(row, 0).setCheckState(Qt.CheckState.Checked)
            seen.add(number[row])
        self.table.blockSignals(False)
        self._update()

    def droppable(self, paths: list[Path]) -> list[Path]:
        return [path for path in paths if path.is_dir() and not _is_drive(path)][:1]

    def on_drop(self, paths: list[Path]) -> None:
        self.scan(paths[0])

    def delete(self) -> None:
        chosen, groups = self._ticked(), self.groups
        if not chosen:
            return

        def check(cancelled, say):
            say("Re-checking that an identical copy stays…")
            paths, refused = duplicates.safe_to_delete(groups, chosen, cancelled)
            preview = cleaner_files.preview_delete(paths, cancelled)
            preview.refused += refused
            return preview

        self.run_job(self.delete_btn, check, self._confirm, "Checking the ticked files…")

    def _confirm(self, preview: cleaner_files.DeletePreview) -> None:
        if not preview.entries:
            why = preview.refused[0][1] if preview.refused else "nothing is ticked"
            self.set_status(f"Nothing was deleted: {why}. Keep at least one copy unticked.", "error")
            return
        warnings = []
        if preview.refused:
            warnings.append(f"{plural(len(preview.refused), 'file')} will be kept (protected, changed, or last copy).")
        if preview.cloud:
            warnings.append("Some files are in OneDrive: deleting them also removes the cloud copy.")
        paths = [path for path, *_rest in preview.entries]
        doomed, lines = set(paths), []
        for group in self.groups:
            gone = [path for path in group.paths if path in doomed]
            if gone:
                lines += [f"KEEPS    {path}" for path in group.paths if path not in doomed]
                lines += [f"    delete  {path}" for path in gone]
        if not ConfirmDialog.ask(
            self, "Confirm permanent delete",
            f"Permanently delete {plural(len(paths), 'file')} ({format_size(preview.total_bytes)})?",
            lines, warnings, "Delete forever",
        ):
            self.set_status("Cancelled. Nothing was deleted.")
            return
        self.run_job(
            self.delete_btn,
            lambda cancelled, say: cleaner_files.hard_delete(paths, cancelled, say),
            self._deleted,
            "Deleting…",
        )

    def _deleted(self, result: cleaner_files.DeleteResult) -> None:
        note = f"Deleted {plural(len(result.deleted), 'file')}, freed {format_size(result.freed)}."
        if result.failed:
            note += f" {len(result.failed)} could not be removed."
        if self.folder is not None:
            self.scan(self.folder, note)

    def _open_row(self, row: int, _column: int) -> None:
        open_with_default_app(self, self.table.item(row, 0).data(_PATH_ROLE))
