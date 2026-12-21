"""Home menu listing every project in the hub."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core import updater
from ..projects import PROJECTS, ProjectInfo
from .theme import asset_pixmap
from .update_banner import UpdateBanner
from .widgets import label, offline_pill, top_bar
from .motion import AnimatedButton, stagger


class ProjectCard(QFrame):
    """One row of the project list: icon, name, summary, feature line, and an Open button.

    The whole row is clickable. (Name kept as ProjectCard so tests and callers keep working.)
    """

    open_requested = Signal(str)

    def __init__(self, project: ProjectInfo, number: int = 0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.setObjectName("listRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setAccessibleName(f"{project.name}. {project.description}")

        row = QHBoxLayout(self)
        row.setContentsMargins(20, 16, 20, 16)
        row.setSpacing(18)

        icon = QLabel()
        icon.setObjectName("iconTile")
        icon.setFixedSize(56, 56)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setPixmap(
            asset_pixmap(project.icon or f"{project.id}.png").scaled(
                38, 38, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)

        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(4)
        heading = QHBoxLayout()
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(10)
        if number:
            heading.addWidget(label(f"{number:02d}", "rowNumber"))
        heading.addWidget(label(project.name, "rowTitle"))
        if project.status:
            badge = QLabel(project.status.upper())
            badge.setObjectName("protoPill")
            heading.addWidget(badge)
        heading.addStretch(1)
        text.addLayout(heading)
        description = label(project.description, "rowBody", wrap=True)
        description.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        text.addWidget(description)
        text.addSpacing(2)
        text.addWidget(label("  ·  ".join(project.features), "hint", wrap=True))
        row.addLayout(text, 1)

        side = QVBoxLayout()
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(6)
        side.addStretch(1)
        self.open_button = AnimatedButton("Open  →")
        self.open_button.setProperty("role", "primary")
        self.open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.setToolTip(f"Open {project.name}")
        self.open_button.clicked.connect(lambda: self.open_requested.emit(self.project.id))
        side.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignRight)
        side.addWidget(label("Runs on this PC", "hint"), 0, Qt.AlignmentFlag.AlignRight)
        side.addStretch(1)
        row.addLayout(side)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.open_requested.emit(self.project.id)
        super().mouseReleaseEvent(event)


class HomePage(QWidget):
    open_project = Signal(str)

    def __init__(self, projects: tuple[ProjectInfo, ...] = PROJECTS, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("homePage")
        self._cards: list[ProjectCard] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        bar, bar_layout = top_bar()
        bar_layout.setContentsMargins(32, 15, 32, 15)
        brand_icon = QLabel()
        brand_icon.setFixedSize(30, 30)
        brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_icon.setPixmap(
            asset_pixmap("app.png").scaled(
                28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        brand_icon.setToolTip(f"LocalKit v{__version__} · built by Jexter")
        bar_layout.addWidget(brand_icon)
        bar_layout.addWidget(label("LocalKit", "wordmark"))
        bar_layout.addStretch(1)
        bar_layout.addWidget(offline_pill())
        outer.addWidget(bar)
        self.updates = UpdateBanner()
        outer.addWidget(self.updates)

        scroll = QScrollArea()
        scroll.setObjectName("homeScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("homeContent")
        body = QVBoxLayout(content)
        body.setContentsMargins(36, 40, 36, 28)
        body.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)

        inner = QWidget()
        inner.setMaximumWidth(1080)
        inner.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        column = QVBoxLayout(inner)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)

        hero = QVBoxLayout()
        hero.setContentsMargins(2, 0, 2, 0)
        hero.setSpacing(0)
        hero.addWidget(label("YOUR LOCAL TOOLBOX", "eyebrow"))
        hero.addSpacing(8)
        hero.addWidget(label("Projects", "heroTitle"))
        hero.addSpacing(8)
        subtitle = label(
            "Private desktop tools that run entirely on this computer. "
            "Nothing is uploaded, synced, or sent anywhere.",
            "heroSubtitle",
            wrap=True,
        )
        hero.addWidget(subtitle)
        column.addLayout(hero)
        column.addSpacing(34)

        section_row = QHBoxLayout()
        section_row.setContentsMargins(2, 0, 2, 0)
        section_row.setSpacing(10)
        section_row.addWidget(label("AVAILABLE PROJECTS", "eyebrow"))
        count = len(projects)
        count_pill = QLabel(f"{count} project" + ("" if count == 1 else "s"))
        count_pill.setObjectName("countPill")
        section_row.addWidget(count_pill)
        section_row.addStretch(1)
        column.addLayout(section_row)
        column.addSpacing(14)

        rows = QVBoxLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(10)
        for index, project in enumerate(projects, start=1):
            card = ProjectCard(project, index)
            card.open_requested.connect(self.open_project)
            self._cards.append(card)
            rows.addWidget(card)
        column.addLayout(rows)
        column.addStretch(1)
        column.addSpacing(18)
        column.addWidget(
            label("More projects will be added to this menu as the hub grows.", "muted", wrap=True)
        )
        column.addSpacing(26)
        credit = label(f"Built by Jexter  ·  v{__version__}", "credit")
        credit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(credit)
        self.update_check = QCheckBox("Check for updates when online (contacts GitHub only for this)")
        self.update_check.setChecked(updater.enabled())
        self.update_check.toggled.connect(updater.set_enabled)
        column.addWidget(self.update_check, 0, Qt.AlignmentFlag.AlignCenter)

        row.addWidget(inner, 1000)
        row.addStretch(1)
        body.addLayout(row, 1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

    def play_intro(self) -> None:
        stagger(list(self._cards))

    def focus_first(self) -> None:
        if self._cards:
            self._cards[0].open_button.setFocus()
