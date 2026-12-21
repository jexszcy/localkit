"""Small shared widgets and helpers."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from .theme import asset_pixmap
from .motion import AnimatedButton


class PathField(QLineEdit):
    """Read-only path field that opens its path in the default app on double-click."""

    open_requested = Signal()

    def mouseDoubleClickEvent(self, event) -> None:
        self.open_requested.emit()
        event.accept()


def label(text: str, role: str | None = None, *, wrap: bool = False, parent: QWidget | None = None) -> QLabel:
    widget = QLabel(text, parent)
    if role:
        widget.setProperty("role", role)
    widget.setWordWrap(wrap)
    return widget


def offline_pill() -> QLabel:
    pill = QLabel("●  Local-first · No accounts")
    pill.setObjectName("pillLocal")
    pill.setToolTip(
        "Everything runs on this PC. The only internet use is BIT's optional voice "
        "and local brain setup (after you approve each download) and the optional "
        "update check, which you can turn off on the home page."
    )
    return pill


def top_bar() -> tuple[QFrame, QHBoxLayout]:
    bar = QFrame()
    bar.setObjectName("topBar")
    layout = QHBoxLayout(bar)
    layout.setContentsMargins(28, 14, 28, 14)
    layout.setSpacing(12)
    return bar, layout


def set_status(target: QLabel, text: str, role: str = "hint") -> None:
    """Show status text in one of three looks: hint (working/neutral), success, or error."""
    target.setProperty("role", role)
    target.setText(text)
    target.style().unpolish(target)
    target.style().polish(target)


def busy_bar() -> QProgressBar:
    """A thin bar that animates while something runs; the caller shows it only then."""
    bar = QProgressBar()
    bar.setRange(0, 0)
    bar.setTextVisible(False)
    bar.setFixedHeight(6)
    bar.hide()
    return bar


def page_icon(asset: str, size: int = 24) -> QLabel:
    """Small project logo shown in a page top bar."""
    icon = QLabel()
    icon.setFixedSize(size, size)
    icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
    icon.setPixmap(
        asset_pixmap(asset).scaled(
            size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
    )
    return icon


def project_bar(
    title: str, on_back: Callable[[], None], icon: str = ""
) -> tuple[QFrame, QPushButton]:
    """The standard project top bar (same margins, divider, and pill as Archive Manager etc.)."""
    bar, layout = top_bar()
    layout.setContentsMargins(24, 11, 24, 11)
    back = AnimatedButton("←  All projects")
    back.setProperty("role", "ghost")
    back.setCursor(Qt.CursorShape.PointingHandCursor)
    back.setToolTip("Back to the project menu")
    back.clicked.connect(lambda _checked=False: on_back())
    layout.addWidget(back)
    divider = QFrame()
    divider.setObjectName("vDivider")
    divider.setFixedSize(1, 22)
    layout.addWidget(divider)
    if icon:
        layout.addWidget(page_icon(icon))
    layout.addWidget(label(title, "pageTitle"))
    layout.addStretch(1)
    layout.addWidget(offline_pill())
    return bar, back


def content_card() -> tuple[QFrame, QVBoxLayout]:
    """A white card with the same inner padding the other projects use, so nothing touches an edge."""
    card = QFrame()
    card.setObjectName("card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(10)
    return card, layout


def set_column_modes(
    table: QTableWidget,
    modes: list[QHeaderView.ResizeMode],
    widths: list[int] | None = None,
) -> None:
    header = table.horizontalHeader()
    for index, mode in enumerate(modes):
        header.setSectionResizeMode(index, mode)
        if widths and mode == QHeaderView.ResizeMode.Interactive:
            table.setColumnWidth(index, widths[index])


def setup_table(table: QTableWidget, headers: list[str], modes: list[QHeaderView.ResizeMode]) -> None:
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(34)
    table.horizontalHeader().setFixedHeight(36)
    table.horizontalHeader().setHighlightSections(False)
    table.horizontalHeader().setMinimumSectionSize(44)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    table.setCornerButtonEnabled(False)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    set_column_modes(table, modes)


def table_frame(table: QTableWidget) -> QFrame:
    frame = QFrame()
    frame.setObjectName("tableFrame")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(1, 1, 1, 1)
    layout.setSpacing(0)
    layout.addWidget(table)
    return frame
