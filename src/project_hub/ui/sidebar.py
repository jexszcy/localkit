"""The persistent navigation rail: every tool is one click away."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from .. import __version__
from ..projects import ProjectInfo
from .motion import AnimatedButton
from .theme import app_icon, asset_path
from .widgets import PRIVACY_NOTE, label


class _NavButton(AnimatedButton):
    REST = HOVER = 1.0  # rows in a list should not grow on hover
    PRESS = 0.98

    def keyPressEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.focusNextPrevChild(event.key() == Qt.Key.Key_Down)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)


class Sidebar(QFrame):
    selected = Signal(str)  # project id, or "" for the home page

    WIDE = 232
    RAIL = 62

    def __init__(self, projects: tuple[ProjectInfo, ...], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setFixedWidth(self.WIDE)
        self._compact = False
        self._buttons: dict[str, _NavButton] = {}
        self._headings: list[QLabel] = []
        self._breaks: list[QFrame] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 12, 9, 10)
        outer.setSpacing(0)
        self._brand = label("ToolKits", "wordmark")
        outer.addWidget(self._brand)

        content = QWidget()
        items = QVBoxLayout(content)
        items.setContentsMargins(0, 0, 0, 0)
        items.setSpacing(1)
        items.addWidget(self._button("", "All tools", app_icon()))
        group = ""
        for project in projects:
            if project.group and project.group != group:
                group = project.group
                heading = label(group, "navGroup")
                self._headings.append(heading)
                items.addWidget(heading)
                line = QFrame()
                line.setObjectName("topDivider")
                line.hide()
                self._breaks.append(line)
                items.addWidget(line)
            icon = str(asset_path(project.icon or f"{project.id}.png"))
            items.addWidget(self._button(project.id, project.nav or project.name, icon))
        items.addStretch(1)

        scroll = QScrollArea()

        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setObjectName("navScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        self._foot = label(f"Runs on this PC  ·  v{__version__}", "navFoot", wrap=True)
        self._foot.setToolTip(PRIVACY_NOTE)
        outer.addWidget(self._foot)
        self.set_current("")

    def _button(self, key: str, text: str, icon) -> _NavButton:
        from PySide6.QtGui import QIcon

        button = _NavButton(text)
        button.setProperty("role", "nav")
        button.setProperty("navText", text)
        button.setIcon(icon if isinstance(icon, QIcon) else QIcon(icon))
        button.setIconSize(QSize(20, 20))
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAccessibleName(text)
        button.clicked.connect(lambda _checked=False, k=key: self.selected.emit(k))
        self._buttons[key] = button
        return button

    def set_current(self, key: str) -> None:
        for name, button in self._buttons.items():
            button.setChecked(name == key)

    def is_compact(self) -> bool:
        return self._compact

    def set_compact(self, compact: bool) -> None:
        if compact == self._compact:
            return
        self._compact = compact
        self.setFixedWidth(self.RAIL if compact else self.WIDE)
        for widget in (self._brand, self._foot, *self._headings):
            widget.setVisible(not compact)
        for line in self._breaks:
            line.setVisible(compact)
        for button in self._buttons.values():
            text = button.property("navText")
            button.setText("" if compact else text)
            button.setToolTip(text if compact else "")
