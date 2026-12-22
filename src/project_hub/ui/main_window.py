"""Main window and page navigation for Project Hub."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QKeySequence, QResizeEvent, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QMainWindow, QWidget

from ..core import updater
from ..projects import PROJECTS
from .archive_page import ArchivePage
from .cleaner_page import CleanerPage
from .converter_page import ConverterPage
from .duplicates_page import DuplicatesPage
from .home_page import HomePage
from .images_page import ImagesPage
from .jexter_page import JexterPage
from .monitor_page import MonitorPage
from .notes_page import NotesPage
from .optimizer_page import OptimizerPage
from .organizer_page import OrganizerPage
from .passwords_page import PasswordsPage
from .pdf_page import PdfPage
from .renamer_page import RenamerPage
from .sidebar import Sidebar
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

        self.setWindowTitle("ToolKits")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(1020, 700)
        self.resize(1240, 820)

        root = QWidget()
        root.setObjectName("appRoot")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._sidebar = Sidebar(PROJECTS)
        self._sidebar.selected.connect(self._navigate)
        layout.addWidget(self._sidebar)
        self._stack = AnimatedStack(vertical=True)
        layout.addWidget(self._stack, 1)
        self.setCentralWidget(root)

        self._home = HomePage(PROJECTS)
        self._stack.addWidget(self._home)
        self._home.open_project.connect(self.open_project)
        self._stack.setCurrentWidget(self._home)
        for keys, slot in (("Ctrl+K", self.show_home), ("Alt+Left", self.show_home)):
            QShortcut(QKeySequence(keys), self).activated.connect(slot)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt override)
        self._sidebar.set_compact(event.size().width() < 1180)
        super().resizeEvent(event)

    def _navigate(self, project_id: str) -> None:
        if project_id:
            self.open_project(project_id)
        else:
            self.show_home()

    def _leave(self) -> bool:
        """Save and stop the current tool before showing another. False keeps it on screen."""
        page = self._stack.currentWidget()
        if page is self._home:
            return True
        flush = getattr(page, "_flush_save", None)
        if callable(flush) and not flush():
            return False
        cancel = getattr(page, "cancel_work", None)
        if callable(cancel) and not getattr(page, "_busy", False):
            cancel()  # idle pages only: a running job carries on while you use another tool
        return True

    def _current_id(self) -> str:
        page = self._stack.currentWidget()
        return next((key for key, value in self._pages.items() if value is page), "")

    def open_project(self, project_id: str) -> None:
        if project_id == self._current_id():
            self._sidebar.set_current(project_id)
            return
        if project_id not in self._projects or not self._leave():
            self._sidebar.set_current(self._current_id())
            return
        page = self._pages.get(project_id)
        if page is None:
            page = self._create_page(project_id)
            if page is None:
                return
            self._pages[project_id] = page
            self._stack.addWidget(page)
        self._stack.setCurrentWidget(page)
        self._sidebar.set_current(project_id)
        prepare = getattr(page, "prepare", None)
        if callable(prepare) and not getattr(page, "_busy", False):
            prepare()

    def start_update_check(self) -> None:
        """Optional: one GitHub release lookup; the banner appears only if a newer verified build exists."""
        if updater.can_self_update():
            updater.cleanup_leftovers()  # remove the previous exe left by the last update
        if updater.enabled():
            self._home.updates.check()

    def show_home(self) -> None:
        if not self._leave():
            self._sidebar.set_current(self._current_id())
            return
        self._stack.setCurrentWidget(self._home)
        self._sidebar.set_current("")
        self._home.focus_first()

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
        tools = {
            "pdf-tools": PdfPage,
            "duplicates": DuplicatesPage,
            "renamer": RenamerPage,
            "images": ImagesPage,
            "passwords": PasswordsPage,
        }
        if project_id in tools:
            page = tools[project_id]()
            page.back_requested.connect(self.show_home)
            return page
        return None

    def closeEvent(self, event: QCloseEvent) -> None:
        for page in self._pages.values():
            shutdown = getattr(page, "shutdown", None)
            if callable(shutdown):
                shutdown()
        event.accept()
