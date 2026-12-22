"""Image Tools page: batch resize, compress, convert, and strip metadata."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QComboBox, QHBoxLayout, QWidget

from ..core import image_tools
from ..core.cleaner_files import Cancelled
from .browsing import plural
from .tool_page import FileList, ToolPage, button
from .widgets import label


class ImagesPage(ToolPage):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            "Image Tools",
            "images.png",
            "Makes a smaller, clean copy of each picture next to the original. Copies carry no location, "
            "camera, or date details. Originals are never changed.",
            parent,
        )
        row = QHBoxLayout()
        self.size = self._combo(row, "Longest side", (
            ("Keep size", 0), ("3840 px", 3840), ("1920 px", 1920), ("1280 px", 1280), ("800 px", 800),
        ))
        self.format = self._combo(row, "Format", (
            ("Keep format", "keep"), ("JPG", "jpg"), ("PNG", "png"), ("WebP", "webp"),
        ))
        self.quality = self._combo(row, "JPG / WebP quality", (("High", 92), ("Balanced", 82), ("Small file", 65)))
        self.quality.setCurrentIndex(1)
        row.addStretch(1)
        self.body.addLayout(row)

        self.files = FileList(self, image_tools.INPUT_SUFFIXES, title="Add pictures")
        self.body.addWidget(self.files, 1)
        self.run_btn = button("Make copies", self.start, role="primary")
        self.finish_layout(self.run_btn)
        self.files.changed.connect(self._refresh)
        self._refresh()

    @staticmethod
    def _combo(row: QHBoxLayout, caption: str, choices: tuple) -> QComboBox:
        combo = QComboBox()
        combo.setAccessibleName(caption)
        for text, value in choices:
            combo.addItem(text, value)
        row.addWidget(label(caption, "fieldLabel"))
        row.addWidget(combo)
        row.addSpacing(10)
        return combo

    def _refresh(self) -> None:
        if self._busy:
            return
        count = len(self.files.paths())
        self.run_btn.setEnabled(count > 0)
        self.run_btn.setVisible(count > 0)
        self.set_status(f"{plural(count, 'picture')} listed." if count else "")

    def droppable(self, paths: list[Path]) -> list[Path]:
        return self.files.accepted(paths)

    def on_drop(self, paths: list[Path]) -> None:
        self.files.add(paths)

    def busy_changed(self, busy: bool) -> None:
        super().busy_changed(busy)
        for widget in (self.size, self.format, self.quality, self.files):
            widget.setEnabled(not busy)
        self.run_btn.setEnabled(not busy and bool(self.files.paths()))

    def start(self) -> None:
        sources = self.files.paths()
        side, target, quality = self.size.currentData(), self.format.currentData(), self.quality.currentData()

        def work(cancelled, say):
            made: list[tuple[Path, Path]] = []
            failed: list[str] = []
            for index, source in enumerate(sources, start=1):
                if cancelled():
                    raise Cancelled
                say(f"{index} of {len(sources)}: {source.name}")
                try:
                    made.append((source, image_tools.process(source, longest_side=side, target=target, quality=quality)))
                except (image_tools.ImageError, OSError) as exc:
                    failed.append(f"{source.name}: {exc}")
            return made, failed

        self.run_job(self.run_btn, work, self._done, "Working…")

    def _done(self, result: object) -> None:
        made, failed = result
        before = sum(source.stat().st_size for source, _ in made if source.is_file())
        after = sum(output.stat().st_size for _, output in made if output.is_file())
        text = f"Made {len(made)} {'copy' if len(made) == 1 else 'copies'} next to the originals"
        if made:
            text += f" ({before / 1_048_576:.1f} MB → {after / 1_048_576:.1f} MB)"
        if failed:
            text += f". Failed: {'; '.join(failed[:3])}"
        self.set_status(text + ".", "error" if failed else "success")
