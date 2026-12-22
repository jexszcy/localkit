"""Machine Optimizer page: one click runs routine, safe maintenance and shows what each step did."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import optimizer as core
from ..core.filekinds import format_size
from .widgets import content_card, label, project_bar, set_status, setup_table, table_frame
from .motion import AnimatedButton

_STATUS_COL = 3



class _Bridge(QObject):
    event = Signal(str, str, object)
    estimate = Signal(str, object)
    finished = Signal(object)
    failed = Signal(str)


class OptimizerPage(QWidget):
    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("optimizerPage")
        self._busy = False
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._est_cancel = threading.Event()
        self._est_thread: threading.Thread | None = None
        self._queue: list[str] = []
        self._done_count = 0
        self._rows: dict[str, int] = {}
        self._bridge = _Bridge()
        self._bridge.event.connect(self._on_event)
        self._bridge.estimate.connect(self._on_estimate)
        self._bridge.finished.connect(self._on_finished)
        self._bridge.failed.connect(self._on_failed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        bar, self._back_btn = project_bar("Machine Optimizer", self.back_requested.emit, icon="optimizer.png")
        outer.addWidget(bar)

        body = QVBoxLayout()
        body.setContentsMargins(26, 18, 26, 20)
        body.setSpacing(14)
        outer.addLayout(body, 1)
        card, inner = content_card(flat=True)
        body.addWidget(card, 1)

        intro = label(
            "Clears junk caches and runs Windows' own repair and tune-up tools. Only cache files are "
            "deleted (never documents, passwords, or settings), and every task is safe to repeat. "
            "Steps that need administrator rights are done together after one Windows permission prompt.",
            "hint",
            wrap=True,
        )
        inner.addWidget(intro)

        self.table = QTableWidget(0, 4)
        self.table.setAccessibleName("Optimization tasks")
        fit, stretch = QHeaderView.ResizeMode.ResizeToContents, QHeaderView.ResizeMode.Stretch
        setup_table(self.table, ["Task", "What it does", "Could free", "Status"], [fit, stretch, fit, fit])
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setWordWrap(True)
        for row, task in enumerate(core.TASKS):
            self.table.insertRow(row)
            title = QTableWidgetItem(task.title)
            title.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            title.setCheckState(Qt.CheckState.Checked)
            title.setData(Qt.ItemDataRole.UserRole, task.id)
            self.table.setItem(row, 0, title)
            self.table.setItem(row, 1, self._cell(task.description))
            self.table.setItem(row, 2, self._cell("Measuring…" if task.clean else "—"))
            note = "Ready" + (" · slow" if task.slow else "") + (" · needs admin" if task.admin else "")
            self.table.setItem(row, _STATUS_COL, self._cell(note))
            self._rows[task.id] = row
        self.table.verticalHeader().setDefaultSectionSize(56)  # room for up to three lines
        for row in range(self.table.rowCount()):
            self.table.setRowHeight(row, 56)
        inner.addWidget(table_frame(self.table), 1)

        self.progress = QProgressBar()

        self.progress.setAccessibleName("Optimization progress")
        self.progress.setTextVisible(False)
        self.progress.hide()
        inner.addWidget(self.progress)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setProperty("role", "hint")
        inner.addWidget(self.summary)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 4, 0, 0)
        buttons.setSpacing(10)
        self.run_btn = AnimatedButton("Optimize my machine")
        self.run_btn.setProperty("role", "primary")
        self.run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_btn.clicked.connect(self.start)
        self.stop_btn = AnimatedButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_clicked)
        buttons.addWidget(self.run_btn)
        buttons.addWidget(self.stop_btn)
        buttons.addStretch(1)
        inner.addLayout(buttons)

    @staticmethod
    def _cell(text: str) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        return item

    # ------------------------------------------------------------------ lifecycle

    def prepare(self) -> None:
        """Measure what each clean task could free (reads only, deletes nothing)."""
        if self._busy or (self._est_thread is not None and self._est_thread.is_alive()):
            return
        self._est_cancel = threading.Event()
        cancel = self._est_cancel
        for task in core.TASKS:
            if task.clean:
                self.table.item(self._rows[task.id], 2).setText("Measuring…")

        def work() -> None:
            for task in core.TASKS:
                if task.clean:
                    size = None if cancel.is_set() else core.estimate(task.id, cancel.is_set)
                    self._bridge.estimate.emit(task.id, size)  # always answers, so nothing stays "Measuring…"

        self._est_thread = threading.Thread(target=work, daemon=True)
        self._est_thread.start()

    def cancel_work(self) -> None:
        self._est_cancel.set()
        self._cancel.set()

    def shutdown(self) -> None:
        self.cancel_work()
        for thread in (self._thread, self._est_thread):
            if thread is not None:
                thread.join(3)

    # ------------------------------------------------------------------ run

    def selected_ids(self) -> list[str]:
        return [
            self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            for r in range(self.table.rowCount())
            if self.table.item(r, 0).checkState() == Qt.CheckState.Checked
        ]

    def _stop_clicked(self) -> None:
        self._cancel.set()
        self.stop_btn.setEnabled(False)
        set_status(self.summary, "Stopping after the current step finishes…")

    def start(self) -> None:
        ids = self.selected_ids()
        if self._busy:
            return
        if not ids:
            set_status(self.summary, "Tick at least one task.")
            return
        self._busy = True
        self._cancel = threading.Event()
        self._queue = [t.id for t in core.TASKS if t.id in ids]
        self._done_count = 0
        self.run_btn.begin()
        self.run_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.progress.setRange(0, len(self._queue))
        self.progress.setValue(0)
        self.progress.show()
        set_status(self.summary, f"Starting {len(self._queue)} tasks. Windows may ask for administrator permission once.")
        for task in core.TASKS:
            self.table.item(self._rows[task.id], _STATUS_COL).setText(
                "Waiting" if task.id in ids else "Not selected"
            )
        cancel = self._cancel

        def work() -> None:
            try:
                summary = core.optimize(ids, lambda e, i, p: self._bridge.event.emit(e, i, p), cancel.is_set)
                self._bridge.finished.emit(summary)
            except Exception as exc:  # keep the UI usable whatever happens
                self._bridge.failed.emit(str(exc))

        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def _on_estimate(self, task_id: str, size: object) -> None:
        row = self._rows.get(task_id)
        if row is None:
            return
        text = format_size(size) if isinstance(size, int) and size else ("0 B" if size == 0 else "Unknown")
        self.table.item(row, 2).setText(text)

    def _show_result(self, row: int, result: core.TaskResult) -> None:
        freed = f" · freed {format_size(result.freed)}" if result.freed else ""
        mark = "✓ Done" if result.ok else ("Skipped" if result.skipped else "✗ Problem")
        self.table.item(row, _STATUS_COL).setText(f"{mark}: {result.message}{freed}")
        self.table.resizeRowToContents(row)

    def _next_title(self) -> str | None:
        for task_id in self._queue:
            if self.table.item(self._rows[task_id], _STATUS_COL).text() == "Waiting":
                return core._BY_ID[task_id].title
        return None

    def _on_event(self, kind: str, task_id: str, payload: object) -> None:
        row = self._rows.get(task_id)
        if row is None:
            return
        total = len(self._queue)
        if kind == "start":
            self.table.item(row, _STATUS_COL).setText("Running…")
            set_status(self.summary, f"Running {self._done_count + 1} of {total}: {core._BY_ID[task_id].title}")
        elif isinstance(payload, core.TaskResult):
            self._show_result(row, payload)
            self._done_count += 1
            self.progress.setValue(self._done_count)
            upcoming = self._next_title()
            if upcoming:
                set_status(self.summary, f"{self._done_count} of {total} done. Next: {upcoming}")

    def _finish(self, ok: bool = True) -> None:
        self._busy = False
        self.run_btn.finish(ok)
        self.run_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.progress.hide()

    def _on_finished(self, summary: object) -> None:
        self._finish()
        if not isinstance(summary, core.Summary):
            return
        total = len(summary.results)
        for result in summary.results:  # make sure no row is left on "Running…" or "Waiting"
            self._show_result(self._rows[result.id], result)
        stopped = [r for r in summary.results if r.skipped and r.message == "Stopped."]
        problems = [r for r in summary.results if not r.ok and not r.skipped]
        gained = max(0, summary.free_after - summary.free_before)
        extra = f" Cache cleanup freed {format_size(summary.freed)}"
        if gained:
            extra += f"; free space on the system drive grew by {format_size(gained)}"
        extra += "."
        if stopped:
            set_status(self.summary, f"Stopped: {summary.done} of {total} tasks were done.{extra}")
        elif problems:
            set_status(
                self.summary,
                f"✗ Finished with problems: {summary.done} of {total} tasks done, "
                f"{len(problems)} reported a problem (see Status).{extra}",
                "error",
            )
        else:
            skipped = total - summary.done
            note = f" {skipped} skipped (see Status)." if skipped else ""
            set_status(self.summary, f"✓ All done: {summary.done} of {total} tasks completed.{extra}{note}", "success")
        self.prepare()

    def _on_failed(self, message: str) -> None:
        self._finish(False)
        for task_id in self._queue:
            item = self.table.item(self._rows[task_id], _STATUS_COL)
            if item.text() in {"Waiting", "Running…"}:
                item.setText("Not run")
        set_status(self.summary, f"✗ Stopped by an error: {message}", "error")