"""PDF Tools page: merge, split, extract or reorder, and rotate."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QWidget

from ..core import pdf_tools
from .browsing import open_with_default_app
from .tool_page import FileList, ToolPage, button


class PdfPage(ToolPage):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            "PDF Tools",
            "pdf-tools.png",
            "Work on PDF files on this PC. Originals are never changed; every result is a new file next to them.",
            parent,
        )
        self.output: Path | None = None

        row = QHBoxLayout()
        self.operation = QComboBox()
        self.operation.setAccessibleName("What to do")
        for text, key in (
            ("Merge into one PDF (in list order)", "merge"),
            ("Split into one file per page", "split"),
            ("Keep or reorder pages", "extract"),
            ("Rotate pages", "rotate"),
        ):
            self.operation.addItem(text, key)
        row.addWidget(self.operation)
        self.pages = QLineEdit()
        self.pages.setAccessibleName("Pages")
        row.addWidget(self.pages, 1)
        self.pages.returnPressed.connect(lambda: self.run_btn.click())
        self.angle = QComboBox()
        self.angle.setAccessibleName("Rotation")
        for text, degrees in (("90° right", 90), ("90° left", 270), ("180°", 180)):
            self.angle.addItem(text, degrees)
        row.addWidget(self.angle)
        row.addStretch(0)
        self.body.addLayout(row)

        self.files = FileList(self, ("pdf",), title="Add PDF files", ordered=True)
        self.body.addWidget(self.files, 1)

        self.open_btn = button("Open result", self._open_result, role="")
        self.open_btn.hide()
        self.run_btn = button("Create PDF", self.start, role="primary")
        self.finish_layout(self.open_btn, self.run_btn)

        self.operation.currentIndexChanged.connect(self._refresh)
        self.files.changed.connect(self._refresh)
        self._refresh()

    def _refresh(self, *_args: object) -> None:
        kind = self.operation.currentData()
        self.pages.setVisible(kind in {"extract", "rotate"})
        self.pages.setPlaceholderText(
            "Pages in the order you want, for example 3, 1, 5-7" if kind == "extract"
            else "Pages to turn, for example 2, 4-6. Leave empty for all."
        )
        self.angle.setVisible(kind == "rotate")
        if self._busy:
            return
        self.run_btn.setVisible(bool(self.files.paths()))
        if not self.files.paths():
            self.run_btn.setEnabled(False)
            self.set_status("")
        elif kind == "merge":
            count = len(self.files.paths())
            self.run_btn.setEnabled(count >= 2)
            self.set_status(f"{count} files, merged top to bottom." if count >= 2 else "Add at least two PDFs.")
        else:
            target = self.files.current()
            self.run_btn.setEnabled(target is not None)
            self.set_status(f"Applies to {target.name}." if target else "Add a PDF, or highlight one in the list.")

    def droppable(self, paths: list[Path]) -> list[Path]:
        return self.files.accepted(paths)

    def on_drop(self, paths: list[Path]) -> None:
        self.files.add(paths)

    def busy_changed(self, busy: bool) -> None:
        super().busy_changed(busy)
        for widget in (self.operation, self.pages, self.angle, self.files):
            widget.setEnabled(not busy)
        self.run_btn.setEnabled(not busy)

    def start(self) -> None:
        kind = self.operation.currentData()
        files, target = self.files.paths(), self.files.current()
        pages, angle = self.pages.text(), self.angle.currentData()
        if kind != "merge" and target is None:
            return
        self.output = None
        self.open_btn.hide()
        work = {
            "merge": lambda cancelled, say: pdf_tools.merge(files, say),
            "split": lambda cancelled, say: pdf_tools.split(target, say),
            "extract": lambda cancelled, say: pdf_tools.extract(target, pages),
            "rotate": lambda cancelled, say: pdf_tools.rotate(target, angle, pages),
        }[kind]
        self.run_job(self.run_btn, work, self._done, "Working…")
        self._stop_btn.hide()  # these finish in one step

    def _done(self, output: object) -> None:
        self.output = output
        self.open_btn.show()
        self.set_status(f"Saved {output.name} in {output.parent}", "success")

    def _open_result(self) -> None:
        if self.output is not None:
            open_with_default_app(self, self.output)
