"""Bulk Renamer page: pick a folder, set the rules, check the preview, apply, undo."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIntValidator,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from ..core import renamer
from ..core.models import OrganizerError
from .browsing import plural
from .motion import AnimatedStack
from .tool_page import ToolPage, button, empty_card
from .widgets import label, setup_table, table_frame

_BAD = QColor("#B42318")


class RenamerPage(ToolPage):
    def __init__(self, journal: Path | None = None, parent: QWidget | None = None) -> None:
        super().__init__(
            "Bulk Renamer",
            "renamer.png",
            "Rename every file in one folder by a pattern. Nothing changes until you press Rename, "
            "file types are kept, and the last batch can be undone.",
            parent,
        )
        self.journal = journal
        self.folder: Path | None = None
        self.files: list[Path] = []
        self.renames: list[renamer.Rename] = []

        self.stack = AnimatedStack()
        self.body.addWidget(self.stack, 1)
        self.stack.addWidget(empty_card(
            "Choose a folder of files to rename", "Drop a folder here, or browse this PC. You see every new name first.",
            button("Choose folder…", lambda: self.pick_folder(self.load, self.folder), role="primary"),
        ))
        workspace = QWidget()
        self.stack.addWidget(workspace)
        inner = QVBoxLayout(workspace)
        inner.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.folder_label = label("", "hint", wrap=True)
        row.addWidget(self.folder_label, 1)
        row.addWidget(button("Change folder…", lambda: self.pick_folder(self.load, self.folder)))
        inner.addLayout(row)
        grid = QGridLayout()
        self.pattern = QLineEdit("{name}")
        self.find = QLineEdit()
        self.replace = QLineEdit()
        self.case = QComboBox()
        for text, key in zip(("Keep case", "lower case", "UPPER CASE", "Title Case"), renamer.CASES):
            self.case.addItem(text, key)
        self.start_at = QLineEdit("1")
        self.start_at.setValidator(QIntValidator(0, 999999, self))
        self.start_at.setMaximumWidth(90)
        for column, (text, widget) in enumerate((
            ("Pattern", self.pattern), ("Find", self.find), ("Replace with", self.replace),
            ("Letters", self.case), ("Count from", self.start_at),
        )):
            caption = label(text, "fieldLabel")
            caption.setBuddy(widget)
            widget.setAccessibleName(text)
            grid.addWidget(caption, 0, column)
            grid.addWidget(widget, 1, column)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        inner.addLayout(grid)
        inner.addWidget(label(
            "In the pattern: {name} is the old name, {date} the last-changed date, "
            "{n} a number ({nn} gives 01, {nnn} gives 001).", "hint", wrap=True,
        ))

        self.table = QTableWidget(0, 3)
        self.table.setAccessibleName("Rename preview")
        setup_table(
            self.table,
            ["Current name", "New name", "Note"],
            [QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.Stretch,
             QHeaderView.ResizeMode.ResizeToContents],
        )
        inner.addWidget(table_frame(self.table), 1)

        self.undo_btn = button("Undo last rename", self.undo, role="")
        self.apply_btn = button("Rename", self.apply, role="primary")
        self.finish_layout(self.undo_btn, self.apply_btn)
        for field in (self.pattern, self.find, self.replace, self.start_at):
            field.textChanged.connect(self.preview)
        self.case.currentIndexChanged.connect(self.preview)
        self.preview()
        QShortcut(QKeySequence("Ctrl+O"), self, lambda: self.pick_folder(self.load, self.folder))

    def load(self, folder: Path) -> None:
        self.folder = folder
        self.folder_label.setText(str(folder))
        self.stack.setCurrentIndex(1)
        try:
            self.files = renamer.list_files(folder)
        except OSError as exc:
            self.files = []
            self.preview()
            self.set_status(f"Couldn't read this folder: {exc.strerror or exc}", "error")
            return
        self.preview()

    def preview(self, *_args: object) -> None:
        rules = renamer.Rules(
            pattern=self.pattern.text(),
            find=self.find.text(),
            replace=self.replace.text(),
            case=self.case.currentData(),
            start=int(self.start_at.text() or 1),
        )
        try:
            self.renames = renamer.plan(self.files, rules)
        except OSError as exc:
            self.renames = []
            self.set_status(f"Couldn't read a file: {exc.strerror or exc}", "error")
        self.table.setRowCount(len(self.renames))
        for row, item in enumerate(self.renames):
            note = item.problem or ("" if item.changes else "unchanged")
            for column, text in enumerate((item.source.name, item.new_name, note)):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                if item.problem:
                    cell.setForeground(QBrush(_BAD))
                elif column == 1 and not item.changes:
                    cell.setForeground(QColor("#5C6184"))
                self.table.setItem(row, column, cell)
        ready = sum(item.changes and not item.problem for item in self.renames)
        blocked = sum(bool(item.problem) for item in self.renames)
        self.apply_btn.setText(f"Rename {plural(ready, 'file')}" if ready and not blocked else "Rename")
        self.apply_btn.setEnabled(ready > 0 and blocked == 0)
        undoable = renamer.can_undo(self.journal) is not None
        self.undo_btn.setEnabled(undoable)
        self.undo_btn.setVisible(undoable or self.folder is not None)
        self.apply_btn.setVisible(self.folder is not None)
        if blocked:
            self.set_status(f"Fix {plural(blocked, 'name')} marked in red before renaming.", "error")
        elif self.folder is not None:
            self.set_status(f"{plural(len(self.files), 'file')} in this folder, {ready} will change.")

    def droppable(self, paths: list[Path]) -> list[Path]:
        return [path for path in paths if path.is_dir() and path.parent != path][:1]

    def on_drop(self, paths: list[Path]) -> None:
        self.load(paths[0])

    def apply(self) -> None:
        if self.folder is None:
            return
        try:
            done, failures = renamer.apply(self.folder, self.renames, journal=self.journal)
        except OrganizerError as exc:
            self.set_status(str(exc), "error")
            return
        self.load(self.folder)
        self.set_status(f"Renamed {plural(done, 'file')}.", "success")
        if failures:
            QMessageBox.warning(
                self, "Some files were not renamed",
                "\n".join(f"{path.name}: {why}" for path, why in failures[:15]),
            )

    def undo(self) -> None:
        try:
            result = renamer.undo(self.journal)
        except OrganizerError as exc:
            self.set_status(str(exc), "error")
            return
        self.load(result.root)
        self.set_status(f"Put back {plural(result.restored, 'file name')}.", "success")
