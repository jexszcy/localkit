"""Hardware Monitor page: live CPU/memory gauges, activity chart, drives, and top processes."""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import hardware
from ..core.filekinds import format_size
from .widgets import content_card, label, project_bar, setup_table, table_frame


def _format_uptime(seconds: int) -> str:
    minutes = seconds // 60
    days, minutes = divmod(minutes, 1440)
    hours, minutes = divmod(minutes, 60)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


class Gauge(QWidget):
    """A round donut gauge with the percentage and a caption in the middle."""

    def __init__(self, title: str, color: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title = title
        self._color = QColor(color)
        self._value = 0.0
        self._detail = ""
        self.setFixedHeight(158)
        self.setMinimumWidth(170)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title)

    def set_value(self, percent: float, detail: str) -> None:
        self._value = max(0.0, min(100.0, percent))
        self._detail = detail
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width() - 8, self.height() - 30)
        rect = QRectF((self.width() - side) / 2, 2, side, side)
        thickness = max(10.0, side * 0.13)
        inset = thickness / 2
        arc = rect.adjusted(inset, inset, -inset, -inset)

        pen = QPen(QColor("#EDE5CE"), thickness)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(arc, 90 * 16, -360 * 16)

        if self._value > 0:
            color = QColor("#D64545") if self._value >= 90 else self._color
            pen = QPen(color, thickness)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(arc, 90 * 16, int(-360 * 16 * self._value / 100.0))

        font = QFont("Segoe UI")
        font.setPixelSize(max(18, int(side * 0.23)))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#1A1710"))
        center = arc.center()
        painter.drawText(
            QRectF(arc.left(), center.y() - side * 0.20, arc.width(), side * 0.25),
            Qt.AlignmentFlag.AlignCenter,
            f"{self._value:.0f}%",
        )
        font.setPixelSize(max(10, int(side * 0.09)))
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor("#7A715C"))
        painter.drawText(
            QRectF(arc.left(), center.y() + side * 0.06, arc.width(), side * 0.15),
            Qt.AlignmentFlag.AlignCenter,
            self._title,
        )
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor("#857E6D"))
        painter.drawText(
            QRectF(0, rect.bottom() + 2, self.width(), 22),
            Qt.AlignmentFlag.AlignCenter,
            self._detail,
        )
        painter.end()


class HistoryChart(QWidget):
    """Rolling 60-second line chart for CPU and memory percentages (0-100)."""

    MAX_SAMPLES = 60
    _CPU_COLOR = QColor("#D9A600")
    _RAM_COLOR = QColor("#5B7FE8")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cpu: deque[float] = deque(maxlen=self.MAX_SAMPLES)
        self._ram: deque[float] = deque(maxlen=self.MAX_SAMPLES)
        self.setMinimumHeight(130)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Activity over the last 60 seconds")

    def push(self, cpu: float, ram: float) -> None:
        self._cpu.append(max(0.0, min(100.0, cpu)))
        self._ram.append(max(0.0, min(100.0, ram)))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor("#EFE6CE"), 1))
        painter.setBrush(QColor("#FFFDF6"))
        painter.drawRoundedRect(bounds, 12, 12)

        left, top = 38.0, 12.0
        right, bottom = self.width() - 14.0, self.height() - 12.0
        font = QFont("Segoe UI")
        font.setPixelSize(10)
        painter.setFont(font)
        for percent in (0, 25, 50, 75, 100):
            y = bottom - (bottom - top) * percent / 100.0
            painter.setPen(QPen(QColor("#DFD5BC" if percent == 0 else "#EFE6CE"), 1))
            painter.drawLine(QPointF(left, y), QPointF(right, y))
            if percent in (0, 50, 100):
                painter.setPen(QColor("#A39A82"))
                painter.drawText(
                    QRectF(2, y - 7, left - 8, 14),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    f"{percent}%",
                )

        step = (right - left) / (self.MAX_SAMPLES - 1)
        for series, color in ((self._cpu, self._CPU_COLOR), (self._ram, self._RAM_COLOR)):
            count = len(series)
            if not count:
                continue
            points = [
                QPointF(
                    right - (count - 1 - index) * step,
                    bottom - (bottom - top) * value / 100.0,
                )
                for index, value in enumerate(series)
            ]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            if count > 1:
                pen = QPen(color, 2.4)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolyline(QPolygonF(points))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(points[-1], 3.5, 3.5)
        painter.end()


class _DiskRow(QWidget):
    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(label(name, "sectionLabel"))
        head.addStretch(1)
        self.detail = label("", "hint")
        head.addWidget(self.detail)
        box.addLayout(head)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        box.addWidget(self.bar)
        self.setAccessibleName(f"{name} disk usage")

    def set_usage(self, disk: hardware.DiskUsage) -> None:
        percent = disk.percent
        self.detail.setText(
            f"{format_size(disk.total - disk.free)} used of {format_size(disk.total)} · "
            f"{format_size(disk.free)} free"
        )
        self.bar.setValue(round(percent))
        color = "#D64545" if percent >= 90 else ("#E8A400" if percent >= 75 else "#3C9A5F")
        self.bar.setStyleSheet(f"QProgressBar::chunk {{ background-color: {color}; border-radius: 3px; }}")


class MonitorPage(QWidget):
    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("monitorPage")
        self._sampler = hardware.Sampler()
        self._disk_rows: list[tuple[str, _DiskRow]] = []
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._refresh)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        bar, self._back_btn = project_bar("Hardware Monitor", self.back_requested.emit, icon="monitor.png")
        outer.addWidget(bar)

        scroll = QScrollArea()
        scroll.setObjectName("monitorScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(26, 16, 26, 20)
        body.setSpacing(14)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        body.addWidget(
            label(
                "Live readings from this PC, refreshed every second. Everything is measured locally; "
                "nothing is sent anywhere.",
                "hint",
                wrap=True,
            )
        )

        # Summary row: CPU gauge, memory gauge, and this PC's details.
        row = QHBoxLayout()
        row.setSpacing(14)
        cpu_card, cpu_inner = content_card()
        self._cpu_gauge = Gauge("CPU load", "#E8B400")
        cpu_inner.addWidget(self._cpu_gauge)
        row.addWidget(cpu_card, 1)
        ram_card, ram_inner = content_card()
        self._ram_gauge = Gauge("Memory", "#5B7FE8")
        ram_inner.addWidget(self._ram_gauge)
        row.addWidget(ram_card, 1)
        sys_card, sys_inner = content_card()
        sys_inner.addWidget(label("This PC", "panelTitle"))
        grid = QGridLayout()
        grid.setContentsMargins(0, 2, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        sys_inner.addLayout(grid)
        self._device_value = label("", "rowBody")
        self._os_value = label("", "rowBody", wrap=True)
        self._cpu_value = label("", "rowBody", wrap=True)
        self._cores_value = label("", "rowBody")
        self._commit_value = label("", "rowBody")
        self._uptime_value = label("", "rowBody")
        self._processes_value = label("", "rowBody")
        for index, (key, value) in enumerate(
            (
                ("Device", self._device_value),
                ("System", self._os_value),
                ("Processor", self._cpu_value),
                ("Cores", self._cores_value),
                ("Commit", self._commit_value),
                ("Uptime", self._uptime_value),
                ("Processes", self._processes_value),
            )
        ):
            grid.addWidget(label(key, "fieldLabel"), index, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(value, index, 1)
        row.addWidget(sys_card, 1)
        body.addLayout(row)

        # Activity chart.
        chart_card, chart_inner = content_card()
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        head.addWidget(label("Activity", "panelTitle"))
        head.addWidget(label("last 60 seconds", "hint"))
        head.addStretch(1)
        for text, color in (("● CPU", "#B88A00"), ("● Memory", "#4A6ED8")):
            key = QLabel(text)
            key.setStyleSheet(f"color: {color}; font-size: 12px; font-weight: 600;")
            head.addWidget(key)
        chart_inner.addLayout(head)
        self._chart = HistoryChart()
        chart_inner.addWidget(self._chart, 1)
        body.addWidget(chart_card)

        # Drives and top processes.
        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        disk_card, disk_inner = content_card()
        disk_inner.addWidget(label("Drives", "panelTitle"))
        disk_inner.addWidget(label("Used space on each fixed drive", "hint"))
        self._disk_box = QVBoxLayout()
        self._disk_box.setContentsMargins(0, 4, 0, 0)
        self._disk_box.setSpacing(10)
        disk_inner.addLayout(self._disk_box)
        disk_inner.addStretch(1)
        bottom.addWidget(disk_card, 1)

        proc_card, proc_inner = content_card()
        proc_inner.addWidget(label("Top processes by memory", "panelTitle"))
        proc_inner.addWidget(label("Programs grouped by name", "hint"))
        self.table = QTableWidget(0, 2)
        setup_table(
            self.table,
            ["Program", "Memory"],
            [QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.ResizeToContents],
        )
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setMinimumHeight(36 + hardware.TOP_PROCESSES * 34)
        proc_inner.addWidget(table_frame(self.table), 1)
        bottom.addWidget(proc_card, 1)
        body.addLayout(bottom)

        info = self._sampler.info
        self._device_value.setText(info.hostname or "—")
        self._os_value.setText(info.os_name)
        self._cpu_value.setText(info.cpu_name)
        self._cores_value.setText(f"{info.cores} logical")

    # ------------------------------------------------------------------ lifecycle

    def prepare(self) -> None:
        if not self._timer.isActive():
            self._timer.start()
        self._refresh()

    def cancel_work(self) -> None:
        self._timer.stop()

    def shutdown(self) -> None:
        self._timer.stop()

    # ------------------------------------------------------------------ readings

    def _refresh(self) -> None:
        try:
            snap = self._sampler.snapshot()
        except Exception:  # a failed reading must never break navigation
            return
        info = self._sampler.info
        self._cpu_gauge.set_value(snap.cpu_percent, f"{info.cores} logical cores")
        self._ram_gauge.set_value(
            snap.ram_percent,
            f"{format_size(snap.ram_used)} of {format_size(snap.ram_total)}",
        )
        self._chart.push(snap.cpu_percent, snap.ram_percent)
        if snap.commit_total:
            self._commit_value.setText(
                f"{format_size(snap.commit_used)} / {format_size(snap.commit_total)} "
                f"({snap.commit_percent:.0f}%)"
            )
        self._uptime_value.setText(_format_uptime(snap.uptime_seconds))
        self._processes_value.setText(str(snap.process_count))
        self._render_disks(snap.disks)
        self._render_processes(snap.processes)

    def _render_disks(self, disks: tuple[hardware.DiskUsage, ...]) -> None:
        if [name for name, _ in self._disk_rows] != [disk.name for disk in disks]:
            while self._disk_box.count():
                item = self._disk_box.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
            self._disk_rows = []
            for disk in disks:
                row = _DiskRow(disk.name)
                self._disk_box.addWidget(row)
                self._disk_rows.append((disk.name, row))
            if not disks:
                self._disk_box.addWidget(label("No fixed drives found.", "hint"))
        for disk in disks:
            for name, row in self._disk_rows:
                if name == disk.name:
                    row.set_usage(disk)
                    break

    def _render_processes(self, processes: tuple[hardware.ProcessUsage, ...]) -> None:
        self.table.setRowCount(len(processes))
        for row, process in enumerate(processes):
            name = QTableWidgetItem(process.name)
            name.setFlags(Qt.ItemFlag.ItemIsEnabled)
            memory = QTableWidgetItem(format_size(process.memory))
            memory.setFlags(Qt.ItemFlag.ItemIsEnabled)
            memory.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 0, name)
            self.table.setItem(row, 1, memory)
