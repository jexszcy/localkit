"""Offscreen UI flow tests for the Archive Manager page."""

from __future__ import annotations

import io
import os
import shutil
import tarfile
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox, QTableWidgetSelectionRange  # noqa: E402

from project_hub.ui.archive_page import ArchivePage  # noqa: E402
from project_hub.ui.main_window import MainWindow  # noqa: E402
from project_hub.ui.theme import apply_theme  # noqa: E402


def wait_until(app: QApplication, predicate, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return predicate()


def select_rows(table, names: set[str]) -> None:
    table.clearSelection()
    for row in range(table.rowCount()):
        item = table.item(row, 0)
        if item is not None and item.text() in names:
            table.setRangeSelected(
                QTableWidgetSelectionRange(row, 0, row, table.columnCount() - 1), True
            )


class ArchiveUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        self.work = self.base / "work"
        self.work.mkdir()
        self.window = MainWindow(
            journal_dir=self.base / "journal",
            notes_db_path=self.base / "notes.db",
        )

    def tearDown(self) -> None:
        self.window.close()
        self.app.processEvents()
        self._temp.cleanup()

    def open_archives(self) -> ArchivePage:
        self.window.open_project("archive-manager")
        self.app.processEvents()
        page = self.window._stack.currentWidget()
        self.assertIsInstance(page, ArchivePage)
        return page

    def wait_idle(self, page: ArchivePage, message: str = "archive task did not finish in time") -> None:
        self.assertTrue(wait_until(self.app, lambda: not page._busy), message)
        self.app.processEvents()

    def test_home_lists_archive_manager_and_navigation_returns_home(self) -> None:
        ids = [card.project.id for card in self.window._home._cards]
        self.assertIn("archive-manager", ids)
        page = self.open_archives()
        self.assertIs(page._content_stack.currentWidget(), page._start_state)
        self.assertFalse(page._create_btn.isEnabled())
        self.assertFalse(page._extract_all_btn.isEnabled())
        page._back_btn.click()
        self.app.processEvents()
        self.assertIs(self.window._stack.currentWidget(), self.window._home)

    def test_create_zip_from_files_and_folder_then_extract_add_delete(self) -> None:
        (self.work / "photos").mkdir()
        (self.work / "photos" / "a.txt").write_text("alpha", encoding="utf-8")
        (self.work / "notes.txt").write_text("hello", encoding="utf-8")
        (self.work / "other.log").write_text("log line", encoding="utf-8")
        archive_path = self.work / "bundle.zip"

        page = self.open_archives()
        page._new_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._create_state)
        self.assertFalse(page._create_btn.isEnabled())
        self.assertFalse(page._clear_items_btn.isEnabled())

        # Add a folder and a file with the in-app multi-select browser.
        page._add_items_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._item_browser)
        browser = page._item_browser
        browser.open_folder(self.work)
        self.app.processEvents()
        self.assertEqual(browser._table.rowCount(), 3)
        select_rows(browser._table, {"photos", "notes.txt"})
        self.app.processEvents()
        self.assertEqual(browser._choose_btn.text(), "Add 2 items")
        self.assertTrue(browser._choose_btn.isEnabled())
        browser._choose_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._create_state)
        self.assertEqual(page._sources, [self.work / "photos", self.work / "notes.txt"])
        self.assertEqual(page._sources_table.rowCount(), 2)
        self.assertEqual(page._name_field.text(), "photos")
        self.assertTrue(page._create_btn.isEnabled())

        # Removing and clearing sources updates the table and disables Create.
        select_rows(page._sources_table, {"notes.txt"})
        self.app.processEvents()
        page._remove_items_btn.click()
        self.app.processEvents()
        self.assertEqual(page._sources, [self.work / "photos"])
        page._add_items_btn.click()
        self.app.processEvents()
        browser.open_folder(self.work)
        self.app.processEvents()
        select_rows(browser._table, {"notes.txt"})
        self.app.processEvents()
        browser._choose_btn.click()
        self.app.processEvents()
        self.assertEqual(page._sources, [self.work / "photos", self.work / "notes.txt"])
        page._clear_items_btn.click()
        self.app.processEvents()
        self.assertEqual(page._sources, [])
        self.assertEqual(page._sources_stack.currentIndex(), 1)
        self.assertFalse(page._create_btn.isEnabled())

        # Cancelling the add browser keeps the create state.
        page._add_items_btn.click()
        self.app.processEvents()
        browser._cancel_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._create_state)

        # Add both again, name the archive, and create it.
        page._add_items_btn.click()
        self.app.processEvents()
        browser.open_folder(self.work)
        self.app.processEvents()
        select_rows(browser._table, {"photos", "notes.txt"})
        self.app.processEvents()
        browser._choose_btn.click()
        self.app.processEvents()
        page._name_field.setText("bundle")
        page._create_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy
                and page._archive == archive_path
                and len(page._entries) == 3,
            ),
            page._create_status.text(),
        )
        self.assertIs(page._content_stack.currentWidget(), page._archive_state)
        self.assertTrue(archive_path.is_file())
        self.assertEqual(page._archive_name.text(), "bundle.zip")
        self.assertEqual(page._archive_status.text(), "Created bundle.zip.")
        self.assertEqual(page._archive_status.property("role"), "success")
        self.assertTrue(page._archive_meta.text().startswith("ZIP archive · 2 files · 1 folder"))
        self.assertFalse(page._archive_icon.pixmap().isNull())
        self.assertEqual(page._sources, [])
        with zipfile.ZipFile(archive_path) as handle:
            self.assertEqual(
                sorted(name for name in handle.namelist() if not name.endswith("/")),
                ["notes.txt", "photos/a.txt"],
            )
        self.assertTrue(page._extract_all_btn.isEnabled())
        self.assertTrue(page._add_files_btn.isEnabled())
        self.assertFalse(page._delete_btn.isEnabled())

        # Extract all creates a new folder next to the archive and reports it.
        page._extract_all_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy and page._archive_status.property("role") == "success",
            ),
            page._archive_status.text(),
        )
        extracted = self.work / "bundle"
        self.assertEqual(page._archive_status.text(), "Extracted 2 files to bundle.")
        self.assertEqual(page._extract_field.text(), str(extracted))
        self.assertFalse(page._extract_field.isHidden())
        self.assertEqual((extracted / "notes.txt").read_text(encoding="utf-8"), "hello")
        self.assertEqual((extracted / "photos" / "a.txt").read_text(encoding="utf-8"), "alpha")

        # Extract only the selected folder; it goes into a second new folder.
        select_rows(page._entries_table, {"photos/"})
        self.app.processEvents()
        self.assertTrue(page._extract_selected_btn.isEnabled())
        page._extract_selected_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy
                and page._archive_status.text() == "Extracted 1 file to bundle (2).",
            ),
            page._archive_status.text(),
        )
        self.assertEqual(
            (self.work / "bundle (2)" / "photos" / "a.txt").read_text(encoding="utf-8"), "alpha"
        )

        # Add a loose file to the existing ZIP.
        page._add_files_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._item_browser)
        self.assertEqual(browser._current, self.work)
        select_rows(browser._table, {"other.log"})
        self.app.processEvents()
        browser._choose_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy
                and page._archive_status.text() == "Added 1 file to bundle.zip.",
            ),
            page._archive_status.text(),
        )
        names = {page._entries_table.item(row, 0).text() for row in range(page._entries_table.rowCount())}
        self.assertIn("other.log", names)
        with zipfile.ZipFile(archive_path) as handle:
            self.assertIn("other.log", handle.namelist())

        # Declining the confirmation leaves the archive untouched.
        select_rows(page._entries_table, {"other.log"})
        self.app.processEvents()
        with mock.patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ) as asked:
            page._delete_btn.click()
            self.app.processEvents()
        asked.assert_called_once()
        self.assertNotIn("Removed", page._archive_status.text())
        self.assertIn("other.log", {page._entries_table.item(r, 0).text() for r in range(page._entries_table.rowCount())})

        # Confirming removes the selected entries from the ZIP.
        select_rows(page._entries_table, {"notes.txt", "other.log"})
        self.app.processEvents()
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            page._delete_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy
                and page._archive_status.text() == "Removed 2 items from bundle.zip.",
            ),
            page._archive_status.text(),
        )
        names = {page._entries_table.item(row, 0).text() for row in range(page._entries_table.rowCount())}
        self.assertEqual(names, {"photos/", "photos/a.txt"})
        with zipfile.ZipFile(archive_path) as handle:
            self.assertNotIn("notes.txt", handle.namelist())
            self.assertNotIn("other.log", handle.namelist())
            self.assertIn("photos/a.txt", handle.namelist())

        # Closing and leaving returns to a clean start state.
        page._close_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._start_state)
        self.assertIsNone(page._archive)

    def test_open_tar_gz_extracts_and_limits_editing(self) -> None:
        (self.work / "notes.txt").write_text("not an archive", encoding="utf-8")
        tar_path = self.work / "docs.tar.gz"
        payload = b"tar body"
        with tarfile.open(tar_path, "w:gz") as handle:
            member = tarfile.TarInfo("docs/readme.txt")
            member.size = len(payload)
            handle.addfile(member, io.BytesIO(payload))

        page = self.open_archives()
        page._open_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._open_browser)
        browser = page._open_browser
        browser.open_folder(self.work)
        self.app.processEvents()
        # Only archive files are listed; folders remain navigable.
        self.assertEqual(browser._table.rowCount(), 1)
        self.assertEqual(browser._table.item(0, 0).text(), "docs.tar.gz")
        browser._table.selectRow(0)
        self.app.processEvents()
        browser._choose_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy
                and page._archive == tar_path
                and len(page._entries) == 1,
            ),
            page._archive_status.text(),
        )
        self.assertIs(page._content_stack.currentWidget(), page._archive_state)
        self.assertEqual(page._archive_status.isHidden(), True)
        self.assertTrue(page._archive_meta.text().startswith("TAR.GZ archive · 1 file"))
        self.assertTrue(page._extract_all_btn.isEnabled())
        self.assertFalse(page._add_files_btn.isEnabled())
        self.assertFalse(page._delete_btn.isEnabled())
        self.assertFalse(page._extract_selected_btn.isEnabled())

        page._extract_all_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy and page._archive_status.property("role") == "success",
            ),
            page._archive_status.text(),
        )
        self.assertEqual(page._archive_status.text(), "Extracted 1 file to docs.")
        self.assertEqual((self.work / "docs" / "docs" / "readme.txt").read_bytes(), payload)

        page._close_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._start_state)

    def test_broken_archive_reports_error_and_browser_cancel_restores_state(self) -> None:
        broken = self.work / "broken.zip"
        broken.write_bytes(b"PK not a real archive")
        page = self.open_archives()
        page._open_btn.click()
        self.app.processEvents()
        browser = page._open_browser
        browser.open_folder(self.work)
        self.app.processEvents()
        self.assertEqual(browser._table.item(0, 0).text(), "broken.zip")
        browser._table.selectRow(0)
        self.app.processEvents()
        browser._choose_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy and page._archive_status.property("role") == "error",
            ),
            page._archive_status.text(),
        )
        self.assertIn("can't be read", page._archive_status.text())
        self.assertIs(page._content_stack.currentWidget(), page._archive_state)
        self.assertEqual(page._entries_stack.currentIndex(), 1)
        self.assertIn("couldn't be read", page._entries_message.text())
        self.assertFalse(page._extract_all_btn.isEnabled())
        self.assertTrue(page._archive_status.isVisibleTo(page))

        # Cancelling "Open another" returns to the current archive view.
        page._open_another_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._open_browser)
        self.assertEqual(page._open_browser._current, self.work)
        page._open_browser._cancel_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._archive_state)

    def test_double_click_opens_paths_sources_and_archive_entries(self) -> None:
        note = self.work / "note.txt"
        note.write_text("hello", encoding="utf-8")
        archive_path = self.work / "bundle.zip"
        with zipfile.ZipFile(archive_path, "w") as handle:
            handle.writestr("inside.txt", "packed text")

        page = self.open_archives()
        page._open_archive(archive_path)
        self.wait_idle(page)
        self.assertEqual(page._entries_table.rowCount(), 1)
        with mock.patch("project_hub.ui.browsing._startfile") as startfile:
            page._archive_path_field.open_requested.emit()
            startfile.assert_called_once_with(str(archive_path))

        with mock.patch("project_hub.ui.browsing._startfile") as startfile:
            page._open_entry_row(0, 0)
        opened = Path(startfile.call_args.args[0])
        try:
            self.assertEqual(opened.name, "inside.txt")
            self.assertEqual(opened.read_text(encoding="utf-8"), "packed text")
        finally:
            shutil.rmtree(opened.parent, ignore_errors=True)

        page._show_create_state(reset=True)
        page._sources = [note]
        page._populate_sources()
        with mock.patch("project_hub.ui.browsing._startfile") as startfile:
            page._open_source_row(0, 0)
            startfile.assert_called_once_with(str(note))

        page._open_archive(archive_path)
        self.wait_idle(page)
        page._extract_all_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy and page._archive_status.property("role") == "success",
            ),
            page._archive_status.text(),
        )
        with mock.patch("project_hub.ui.browsing._startfile") as startfile:
            page._extract_field.open_requested.emit()
            startfile.assert_called_once_with(str(self.work / "bundle"))

    def test_create_failure_shows_error_in_create_state(self) -> None:
        source = self.work / "gone.txt"
        source.write_text("soon gone", encoding="utf-8")
        page = self.open_archives()
        page._new_btn.click()
        self.app.processEvents()
        page._add_items_btn.click()
        self.app.processEvents()
        browser = page._item_browser
        browser.open_folder(self.work)
        self.app.processEvents()
        select_rows(browser._table, {"gone.txt"})
        self.app.processEvents()
        browser._choose_btn.click()
        self.app.processEvents()
        source.unlink()
        page._create_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy and page._create_status.property("role") == "error",
            ),
            page._create_status.text(),
        )
        self.assertIn("no longer exists", page._create_status.text())
        self.assertIs(page._content_stack.currentWidget(), page._create_state)
        self.assertTrue(page._create_btn.isEnabled())
        self.assertFalse((self.work / "gone.zip").exists())

        page._create_cancel_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._start_state)


if __name__ == "__main__":
    unittest.main()
