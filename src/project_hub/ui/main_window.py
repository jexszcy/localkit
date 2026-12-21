"""Main window and page navigation for Project Hub."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from ..core import updater
from ..projects import PROJECTS
from .archive_page import ArchivePage
from .cleaner_page import CleanerPage
from .converter_page import ConverterPage
from .home_page import HomePage
from .jexter_page import JexterPage
from .monitor_page import MonitorPage
from .notes_page import NotesPage
from .optimizer_page import OptimizerPage
from .organizer_page import OrganizerPage
from .theme import app_icon
from .motion import AnimatedStack


class MainWindow(QMainWindow):
    def __init__(
        self,
        journal_dir: Path | None = None,
        notes_db_path: Path | str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._journal_dir = journal_dir
        self._notes_db_path = notes_db_path
        self._projects = {project.id: project for project in PROJECTS}
        self._pages: dict[str, QWidget] = {}

        self.setWindowTitle("LocalKit")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(1020, 700)
        self.resize(1240, 820)

        root = QWidget()
        root.setObjectName("appRoot")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._stack = AnimatedStack()
        layout.addWidget(self._stack)
        self.setCentralWidget(root)

        self._home = HomePage(PROJECTS)
        self._stack.addWidget(self._home)
        self._home.open_project.connect(self.open_project)
        self._stack.setCurrentWidget(self._home)

    def open_project(self, project_id: str) -> None:
        if project_id not in self._projects:
            return
        page = self._pages.get(project_id)
        if page is None:
            page = self._create_page(project_id)
            if page is None:
                return
            self._pages[project_id] = page
            self._stack.addWidget(page)
        self._stack.setCurrentWidget(page)
        prepare = getattr(page, "prepare", None)
        if callable(prepare):
            prepare()

    def start_intro(self) -> None:
        self._home.play_intro()

    def start_update_check(self) -> None:
        """Optional: one GitHub release lookup; the banner appears only if a newer verified build exists."""
        if updater.can_self_update():
            updater.cleanup_leftovers()  # remove the previous exe left by the last update
        if updater.enabled():
            self._home.updates.check()

    def show_home(self) -> None:
        page = self._stack.currentWidget()
        if page is not self._home:
            cancel = getattr(page, "cancel_work", None)
            if callable(cancel):
                cancel()
            self._stack.setCurrentWidget(self._home)
            self._home.focus_first()
            self._home.play_intro()

    def _create_page(self, project_id: str) -> QWidget | None:
        if project_id == "files-organizer":
            page = OrganizerPage(journal_dir=self._journal_dir)
            page.back_requested.connect(self.show_home)
            return page
        if project_id == "notes":
            page = NotesPage(db_path=self._notes_db_path)
            page.back_requested.connect(self.show_home)
            return page
        if project_id == "file-converter":
            page = ConverterPage()
            page.back_requested.connect(self.show_home)
            return page
        if project_id == "archive-manager":
            page = ArchivePage()
            page.back_requested.connect(self.show_home)
            return page
        if project_id == "cleaner":
            page = CleanerPage()
            page.back_requested.connect(self.show_home)
            return page
        if project_id == "optimizer":
            page = OptimizerPage()
            page.back_requested.connect(self.show_home)
            return page
        if project_id == "monitor":
            page = MonitorPage()
            page.back_requested.connect(self.show_home)
            return page
        if project_id == "jexter":
            page = JexterPage()
            page.back_requested.connect(self.show_home)
            return page
        return None

    def closeEvent(self, event: QCloseEvent) -> None:
        for page in self._pages.values():
            shutdown = getattr(page, "shutdown", None)
            if callable(shutdown):
                shutdown()
        event.accept()
