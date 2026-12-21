"""File Converter page."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.converter import Conversion, ConversionError, conversions_for, convert_file
from ..core.filekinds import broad_file_type, file_extension, format_size
from .browsing import open_with_default_app
from .file_browser import FileBrowser
from .file_icons import file_icon
from .widgets import PathField, label, offline_pill, page_icon, top_bar
from .motion import AnimatedButton, AnimatedStack


class _ConvertSignals(QObject):
    done = Signal(int, object)
    failed = Signal(int, str)


class _ConvertTask(QRunnable):
    def __init__(
        self,
        generation: int,
        source: Path,
        conversion: Conversion,
        signals: _ConvertSignals,
    ) -> None:
        super().__init__()
        self._generation = generation
        self._source = source
        self._conversion = conversion
        self._signals = signals

    def run(self) -> None:
        try:
            output = convert_file(self._source, self._conversion)
        except ConversionError as exc:
            self._signals.failed.emit(self._generation, str(exc))
        except Exception as exc:  # worker boundary: report instead of crashing the thread
            self._signals.failed.emit(self._generation, f"Unexpected error: {exc}")
        else:
            self._signals.done.emit(self._generation, output)


class ConverterPage(QWidget):
    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("converterPage")
        self._source: Path | None = None
        self._output: Path | None = None
        self._conversion: Conversion | None = None
        self._busy = False
        self._generation = 0
        self._stack_before_browse: QWidget | None = None

        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._signals = _ConvertSignals(self)
        self._signals.done.connect(self._on_done)
        self._signals.failed.connect(self._on_failed)

        self._build_ui()
        self._show_start()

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
        bar_layout.addWidget(page_icon("file-converter.png"))
        bar_layout.addWidget(label("File Converter", "pageTitle"))
        bar_layout.addStretch(1)
        bar_layout.addWidget(offline_pill())
        outer.addWidget(bar)

        body = QVBoxLayout()
        body.setContentsMargins(26, 18, 26, 20)
        body.setSpacing(14)
        outer.addLayout(body, 1)

        self._content_stack = AnimatedStack()
        self._start_state = self._build_start_state()
        self._workspace = self._build_workspace()
        self._browser = FileBrowser()
        self._browser.file_chosen.connect(self._file_chosen)
        self._browser.cancelled.connect(self._browse_cancelled)
        self._content_stack.addWidget(self._start_state)
        self._content_stack.addWidget(self._workspace)
        self._content_stack.addWidget(self._browser)
        body.addWidget(self._content_stack, 1)

        open_shortcut = QShortcut(QKeySequence("Ctrl+O"), self)
        open_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        open_shortcut.activated.connect(self._browse_files)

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
        card.setMaximumWidth(760)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(34, 30, 34, 32)
        card_layout.setSpacing(0)
        card_layout.addWidget(label("CONVERT A FILE", "eyebrow"))
        card_layout.addSpacing(8)
        card_layout.addWidget(label("Pick a file, choose a format", "emptyTitle"))
        card_layout.addSpacing(10)
        card_layout.addWidget(
            label(
                "Convert documents, spreadsheets, and images on this PC. Nothing is uploaded, "
                "and your original file is never changed.",
                "emptyBody",
                wrap=True,
            )
        )
        card_layout.addSpacing(18)
        self._start_browse_btn = AnimatedButton("Browse files…")
        self._start_browse_btn.setProperty("role", "primary")
        self._start_browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._start_browse_btn.setToolTip("Browse folders and choose a file in this app (Ctrl+O)")
        self._start_browse_btn.clicked.connect(self._browse_files)
        card_layout.addWidget(self._start_browse_btn, 0, Qt.AlignmentFlag.AlignLeft)
        card_layout.addSpacing(22)
        card_layout.addWidget(label("WHAT YOU CAN CONVERT", "sectionLabel"))
        card_layout.addSpacing(8)
        card_layout.addWidget(
            label(
                "CSV ↔ Excel workbook  ·  Word → PDF  ·  PDF → Word / text\n"
                "Text → PDF / Word  ·  PNG ↔ JPG ↔ BMP ↔ WebP",
                "hint",
                wrap=True,
            )
        )
        card_layout.addSpacing(14)
        card_layout.addWidget(
            label(
                "Output is saved next to the original file. Existing files are never overwritten.",
                "hint",
                wrap=True,
            )
        )
        row.addWidget(card, 1000)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        return page

    def _build_workspace(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        source_card = QFrame()
        source_card.setObjectName("card")
        source_layout = QVBoxLayout(source_card)
        source_layout.setContentsMargins(22, 20, 22, 20)
        source_layout.setSpacing(0)
        source_layout.addWidget(label("SOURCE FILE", "eyebrow"))
        source_layout.addSpacing(14)
        source_row = QHBoxLayout()
        source_row.setContentsMargins(0, 0, 0, 0)
        source_row.setSpacing(14)
        self._source_icon = QLabel()
        self._source_icon.setFixedSize(56, 56)
        self._source_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        source_row.addWidget(self._source_icon, 0, Qt.AlignmentFlag.AlignTop)
        source_text = QVBoxLayout()
        source_text.setContentsMargins(0, 0, 0, 0)
        source_text.setSpacing(4)
        self._source_name = label("", "panelTitle", wrap=True)
        self._source_meta = label("", "hint", wrap=True)
        self._source_folder = label("", "hint", wrap=True)
        source_text.addWidget(self._source_name)
        source_text.addWidget(self._source_meta)
        source_text.addWidget(self._source_folder)
        source_text.addStretch(1)
        source_row.addLayout(source_text, 1)
        source_layout.addLayout(source_row)
        source_layout.addSpacing(20)
        self._change_btn = AnimatedButton("Choose another file")
        self._change_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._change_btn.setToolTip("Browse folders and choose a different file")
        self._change_btn.clicked.connect(self._browse_files)
        source_layout.addWidget(self._change_btn, 0, Qt.AlignmentFlag.AlignLeft)
        source_layout.addStretch(1)
        layout.addWidget(source_card, 1)

        convert_card = QFrame()
        convert_card.setObjectName("card")
        convert_layout = QVBoxLayout(convert_card)
        convert_layout.setContentsMargins(22, 20, 22, 20)
        convert_layout.setSpacing(0)
        convert_layout.addWidget(label("CONVERT TO", "eyebrow"))
        convert_layout.addSpacing(10)
        self._target_combo = QComboBox()
        self._target_combo.setAccessibleName("Conversion format")
        self._target_combo.setToolTip("Choose the format to convert this file into")
        self._target_combo.currentIndexChanged.connect(self._target_changed)
        convert_layout.addWidget(self._target_combo)
        convert_layout.addSpacing(12)
        self._convert_btn = AnimatedButton("Convert")
        self._convert_btn.setProperty("role", "primary")
        self._convert_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._convert_btn.setEnabled(False)
        self._convert_btn.clicked.connect(self._start_conversion)
        convert_layout.addWidget(self._convert_btn)
        convert_layout.addSpacing(10)
        convert_layout.addWidget(
            label(
                "Output is saved next to the original file. Existing files are never overwritten.",
                "hint",
                wrap=True,
            )
        )
        convert_layout.addSpacing(14)
        self._status = label("", "hint", wrap=True)
        self._status.hide()
        convert_layout.addWidget(self._status)
        convert_layout.addSpacing(8)
        self._output_field = PathField()
        self._output_field.setObjectName("pathField")
        self._output_field.setReadOnly(True)
        self._output_field.setAccessibleName("Saved file path")
        self._output_field.open_requested.connect(self._open_output)
        self._output_field.hide()
        convert_layout.addWidget(self._output_field)
        convert_layout.addStretch(1)
        layout.addWidget(convert_card, 1)

        return page

    # -------------------------------------------------------------------- public

    def prepare(self) -> None:
        self._generation += 1
        self._busy = False
        self._show_start()

    def cancel_work(self) -> None:
        self._generation += 1
        self._busy = False
        self._browser.cancel_work()

    def shutdown(self) -> None:
        self._generation += 1
        self._browser.shutdown()
        self._pool.waitForDone(5000)

    # ------------------------------------------------------------------- states

    def _show_start(self) -> None:
        self._source = None
        self._output = None
        self._conversion = None
        self._target_combo.blockSignals(True)
        self._target_combo.clear()
        self._target_combo.blockSignals(False)
        self._target_combo.setEnabled(True)
        self._convert_btn.setEnabled(False)
        self._convert_btn.setText("Convert")
        self._status.hide()
        self._output_field.hide()
        self._content_stack.setCurrentWidget(self._start_state)

    def _show_workspace(self) -> None:
        self._content_stack.setCurrentWidget(self._workspace)
        self._target_combo.setFocus()

    # ------------------------------------------------------------------ browsing

    def _browse_files(self) -> None:
        if self._busy:
            return
        start = None
        if self._source is not None and self._source.parent.is_dir():
            start = self._source.parent
        if self._content_stack.currentWidget() is not self._browser:
            self._stack_before_browse = self._content_stack.currentWidget()
        self._browser.reset(start)
        self._content_stack.setCurrentWidget(self._browser)
        self._browser.focus_table()

    def _file_chosen(self, path: object) -> None:
        if not isinstance(path, Path):
            return
        self._restore_after_browse()
        self._load_source(path)

    def _browse_cancelled(self) -> None:
        self._restore_after_browse()

    def _restore_after_browse(self) -> None:
        previous = self._stack_before_browse
        self._stack_before_browse = None
        if previous is not None and previous is not self._browser:
            self._content_stack.setCurrentWidget(previous)
        else:
            self._content_stack.setCurrentWidget(
                self._workspace if self._source is not None else self._start_state
            )

    def _load_source(self, path: Path) -> None:
        self._source = path
        self._output = None
        self._conversion = None
        self._output_field.hide()
        self._status.hide()
        self._convert_btn.setText("Convert")
        self._convert_btn.setEnabled(False)

        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        self._source_icon.setPixmap(file_icon(path).pixmap(52, 52))
        self._source_name.setText(path.name)
        self._source_name.setToolTip(str(path))
        self._source_meta.setText(f"{broad_file_type(path)} · {format_size(size)}")
        self._source_folder.setText(f"In {path.parent}")
        self._source_folder.setToolTip(str(path.parent))

        conversions = conversions_for(path)
        self._target_combo.blockSignals(True)
        self._target_combo.clear()
        if not conversions:
            self._target_combo.addItem("No conversions available for this file type")
        else:
            for conversion in conversions:
                self._target_combo.addItem(conversion.label, conversion)
        self._target_combo.blockSignals(False)

        if not conversions:
            self._target_combo.setEnabled(False)
            extension = file_extension(path)
            detail = f".{extension} files" if extension else "this file type"
            self._set_status(f"No conversions are available for {detail} yet. Choose another file.", "error")
            self._show_workspace()
            return

        self._target_combo.setEnabled(True)
        self._target_combo.setCurrentIndex(0)
        self._conversion = conversions[0]
        self._convert_btn.setEnabled(True)
        self._show_workspace()

    # --------------------------------------------------------------- conversion

    def _target_changed(self, _index: int) -> None:
        self._conversion = self._target_combo.currentData()
        self._output = None
        self._output_field.hide()
        self._status.hide()
        if not self._busy:
            self._convert_btn.setEnabled(isinstance(self._conversion, Conversion))

    def _start_conversion(self) -> None:
        if self._busy or self._source is None or not isinstance(self._conversion, Conversion):
            return
        self._busy = True
        self._generation += 1
        self._convert_btn.begin()
        self._convert_btn.setEnabled(False)
        self._change_btn.setEnabled(False)
        self._target_combo.setEnabled(False)
        self._output = None
        self._output_field.hide()
        self._set_status("Converting…", "hint")
        self._pool.start(_ConvertTask(self._generation, self._source, self._conversion, self._signals))

    def _on_done(self, generation: int, output: object) -> None:
        if generation != self._generation or not isinstance(output, Path):
            return
        self._busy = False
        self._convert_btn.finish(True)
        self._change_btn.setEnabled(True)
        self._target_combo.setEnabled(True)
        self._convert_btn.setEnabled(isinstance(self._conversion, Conversion))
        self._convert_btn.setText("Convert again")
        self._set_status(f"Converted to {output.name}.", "success")
        self._output = output
        self._output_field.setText(str(output))
        self._output_field.setToolTip(f"{output}\nDouble-click to open in its default app")
        self._output_field.setCursorPosition(0)
        self._output_field.show()

    def _on_failed(self, generation: int, message: str) -> None:
        if generation != self._generation:
            return
        self._busy = False
        self._convert_btn.finish(False)
        self._change_btn.setEnabled(True)
        self._target_combo.setEnabled(True)
        self._convert_btn.setEnabled(isinstance(self._conversion, Conversion))
        self._set_status(message, "error")

    def _open_output(self) -> None:
        if self._output is not None:
            open_with_default_app(self, self._output)

    def _set_status(self, text: str, role: str) -> None:
        self._status.setProperty("role", role)
        self._status.setText(text)
        self._status.show()
        self._status.style().unpolish(self._status)
        self._status.style().polish(self._status)
