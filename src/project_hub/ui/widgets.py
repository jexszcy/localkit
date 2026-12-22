"""Small shared widgets and helpers."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import (
    QEvent,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ..projects import PROJECTS
from .theme import asset_pixmap
from .motion import AnimatedButton


PRIVACY_NOTE = (
    "Everything runs on this PC. The only internet use is BIT's optional voice and local brain "
    "setup (after you approve each download) and the optional update check, which you can turn "
    "off on the home page."
)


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


def top_bar() -> tuple[QFrame, QHBoxLayout]:
    bar = QFrame()
    bar.setObjectName("topBar")
    layout = QHBoxLayout(bar)
    layout.setContentsMargins(26, 14, 26, 13)
    layout.setSpacing(12)
    return bar, layout


def set_status(target: QLabel, text: str, role: str = "hint") -> None:
    """Show status text in one of three looks: hint (working/neutral), success, or error."""
    target.setProperty("role", role)
    target.setText(text)
    target.style().unpolish(target)
    target.style().polish(target)
    QApplication.sendEvent(target, QEvent(QEvent.Type.StyleChange))  # re-measure the padded box


def busy_bar() -> QProgressBar:
    """A thin bar that animates while something runs; the caller shows it only then."""
    bar = QProgressBar()
    bar.setAccessibleName("Working")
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
    """Page header: title over a one-line summary. Page actions are added after it.

    The sidebar replaced the visible back button; it stays, hidden, for callers that trigger it.
    """
    bar, layout = top_bar()
    back = AnimatedButton("All tools", bar)
    back.hide()
    back.clicked.connect(lambda _checked=False: on_back())
    column = QVBoxLayout()
    column.setSpacing(1)
    column.addWidget(label(title, "pageTitle"))
    summary = next((item.summary for item in PROJECTS if (item.icon or f"{item.id}.png") == icon), "")
    if summary:
        column.addWidget(label(summary, "pageSummary"))
    layout.addLayout(column)
    layout.addStretch(1)
    return bar, back


def content_card(*, flat: bool = False) -> tuple[QFrame, QVBoxLayout]:
    """A white card with the same inner padding the other projects use, so nothing touches an edge."""
    card = QFrame()
    card.setObjectName("sheet" if flat else "card")  # flat: the page itself, no box
    layout = QVBoxLayout(card)
    if flat:
        layout.setContentsMargins(0, 0, 0, 0)
    else:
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
    table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    table.horizontalHeader().setMinimumSectionSize(44)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    table.setCornerButtonEnabled(False)
    table.setTabKeyNavigation(False)  # Tab leaves the table; arrow keys move inside it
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


def when_on_screen(page: QWidget, callback: Callable[[], None]) -> None:
    """Run callback now, or when the user returns to this page if another tool is showing."""
    stack = page.parentWidget()
    if not isinstance(stack, QStackedWidget) or stack.currentWidget() is page:
        callback()
        return

    def arrived(_index: int) -> None:
        if stack.currentWidget() is page:
            stack.currentChanged.disconnect(arrived)
            QTimer.singleShot(0, page, callback)

    stack.currentChanged.connect(arrived)
