"""Home page: find a tool and open it."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..core import updater
from ..core.search import matches
from ..projects import PROJECTS, ProjectInfo
from .theme import asset_pixmap
from .update_banner import UpdateBanner
from .widgets import label

_COLUMNS = 2


class ProjectCard(QFrame):
    """One launcher row: icon, name, and what it does. The whole row opens the tool.

    (Name kept as ProjectCard so tests and callers keep working.)
    """

    open_requested = Signal(str)

    def __init__(self, project: ProjectInfo, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.matched = True  # does it pass the current search?
        self.setObjectName("listRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(f"Open {project.name}. {project.summary}")
        self.setToolTip(project.description)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 12, 6)
        row.setSpacing(14)

        icon = QLabel()
        icon.setObjectName("iconTile")
        icon.setFixedSize(44, 44)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setPixmap(
            asset_pixmap(project.icon or f"{project.id}.png").scaled(
                28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        row.addWidget(icon)

        text = QVBoxLayout()
        text.setSpacing(1)
        heading = QHBoxLayout()
        heading.setSpacing(8)
        heading.addWidget(label(project.name, "rowTitle"))
        if project.status:
            badge = QLabel(project.status.upper())
            badge.setObjectName("protoPill")
            heading.addWidget(badge)
        heading.addStretch(1)
        text.addLayout(heading)
        text.addWidget(label(project.summary, "rowBody", wrap=True))
        row.addLayout(text, 1)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.open_requested.emit(self.project.id)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.open_requested.emit(self.project.id)
            return
        super().keyPressEvent(event)


class HomePage(QWidget):
    open_project = Signal(str)

    def __init__(self, projects: tuple[ProjectInfo, ...] = PROJECTS, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("homePage")
        self._cards: list[ProjectCard] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.updates = UpdateBanner()
        outer.addWidget(self.updates)

        scroll = QScrollArea()

        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setObjectName("homeScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        body = QHBoxLayout(content)
        body.setContentsMargins(28, 24, 28, 16)
        inner = QWidget()
        inner.setMaximumWidth(960)
        column = QVBoxLayout(inner)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        body.addStretch(1)
        body.addWidget(inner, 1000)
        body.addStretch(1)

        column.addWidget(label("All tools", "heroTitle"))
        column.addSpacing(4)
        column.addWidget(
            label("Everything runs on this computer. Your files are not uploaded.", "heroSubtitle", wrap=True)
        )
        column.addSpacing(18)

        self.search = QLineEdit()
        self.search.setObjectName("homeSearch")
        self.search.setPlaceholderText("Find a tool, then press Enter  (Ctrl+K)")
        self.search.setAccessibleName("Find a tool")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._open_first)
        column.addWidget(self.search)
        column.addSpacing(8)

        self._groups: list[tuple[QLabel, QGridLayout, list[ProjectCard]]] = []
        current = None
        for project in projects:
            if project.group != current:
                current = project.group
                heading = label(current or "Tools", "sectionLabel")
                heading.setContentsMargins(12, 12, 0, 4)
                grid = QGridLayout()
                grid.setHorizontalSpacing(12)
                grid.setVerticalSpacing(2)
                for index in range(_COLUMNS):
                    grid.setColumnStretch(index, 1)
                column.addWidget(heading)
                column.addLayout(grid)
                self._groups.append((heading, grid, []))
            card = ProjectCard(project)
            card.open_requested.connect(self.open_project)
            self._cards.append(card)
            self._groups[-1][2].append(card)
        self._arrange()

        self.no_match = label("No tool matches that. Try another word.", "muted", wrap=True)
        self.no_match.setContentsMargins(12, 16, 0, 0)
        self.no_match.hide()
        column.addWidget(self.no_match)
        column.addStretch(1)
        column.addSpacing(12)
        self.update_check = QCheckBox("Check for updates when online (contacts GitHub only for this)")
        self.update_check.setChecked(updater.enabled())
        self.update_check.toggled.connect(updater.set_enabled)
        column.addWidget(self.update_check, 0, Qt.AlignmentFlag.AlignLeft)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        for keys, slot in (("Ctrl+F", self.search.setFocus), ("Esc", self.search.clear)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)

    def _arrange(self) -> None:
        """Pack the visible rows so filtering leaves no holes."""
        for heading, grid, cards in self._groups:
            shown = [card for card in cards if card.matched]
            for card in cards:
                grid.removeWidget(card)
            for index, card in enumerate(shown):
                grid.addWidget(card, index // _COLUMNS, index % _COLUMNS)

    def _filter(self, text: str) -> None:
        for card in self._cards:
            project = card.project
            words = " ".join((project.name, project.group, project.summary, project.description, *project.features))
            card.matched = matches(words, text)
            card.setVisible(card.matched)
        for heading, _grid, cards in self._groups:
            heading.setVisible(any(not card.isHidden() for card in cards))
        self._arrange()
        self.no_match.setVisible(all(card.isHidden() for card in self._cards))

    def _open_first(self) -> None:
        if not self.search.text().strip():
            return
        for card in self._cards:
            if not card.isHidden():
                self.open_project.emit(card.project.id)
                return

    def focus_first(self) -> None:
        """Back on the launcher: full list again, ready to type a tool's name."""
        self.search.clear()
        self.search.setFocus()
