"""Offscreen tests for the inline File Converter file browser."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from project_hub.ui.file_browser import FileBrowser  # noqa: E402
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


class FileBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        base = Path(self._temp.name)
        self.root = base / "work"
        self.root.mkdir()
        self.alpha = self.root / "Alpha"
        self.alpha.mkdir()
        (self.alpha / "inside.txt").write_text("inside", encoding="utf-8")
        self.beta = self.root / "beta.txt"
        self.beta.write_text("beta", encoding="utf-8")
        self.photo = self.root / "photo.png"
        self.photo.write_bytes(b"\x89PNG\r\n\x1a\n-not-real")
        (self.root / "mystery.xyz").write_bytes(b"unknown")

        self.chosen: list[Path] = []
        self.cancelled = 0
        self.browser = FileBrowser()
        self.browser.file_chosen.connect(self.chosen.append)
        self.browser.cancelled.connect(self._on_cancel)
        self.browser.resize(900, 560)
        self.browser.show()
        self.browser.reset(self.root)
        self.app.processEvents()

    def tearDown(self) -> None:
        self.browser.close()
        self.app.processEvents()
        self._temp.cleanup()

    def _on_cancel(self) -> None:
        self.cancelled += 1

    def names(self) -> list[str]:
        table = self.browser._table
        return [table.item(row, 0).text() for row in range(table.rowCount())]

    def test_lists_folders_and_files_with_icons_and_chooses_file(self) -> None:
        browser = self.browser
        table = browser._table
        self.assertEqual(browser._path_field.text(), str(self.root))
        self.assertEqual(self.names(), ["Alpha", "beta.txt", "mystery.xyz", "photo.png"])
        self.assertEqual(browser._summary.text(), "1 folder · 3 files")
        self.assertEqual(
            [table.item(row, 1).text() for row in range(table.rowCount())],
            ["Folder", "Documents", "Other Files", "Images"],
        )
        for row in range(table.rowCount()):
            self.assertFalse(table.item(row, 0).icon().isNull())
        self.assertTrue(table.item(0, 0).icon().cacheKey() != table.item(1, 0).icon().cacheKey())
        self.assertTrue(table.item(2, 0).icon().cacheKey() != table.item(3, 0).icon().cacheKey())
        self.assertFalse(browser._choose_btn.isEnabled())
        self.assertEqual(browser._choose_btn.text(), "Choose file")

        table.selectRow(0)
        self.app.processEvents()
        self.assertFalse(browser._choose_btn.isEnabled())
        self.assertIn("Open the folder", browser._choose_btn.toolTip())

        table.selectRow(1)
        self.app.processEvents()
        self.assertTrue(browser._choose_btn.isEnabled())
        self.assertIn("beta.txt", browser._choose_btn.text())
        self.assertIn(str(self.beta), browser._choose_btn.toolTip())
        browser._choose_btn.click()
        self.assertEqual(self.chosen, [self.beta])

    def test_enter_chooses_files_and_double_click_opens_folders_and_files(self) -> None:
        browser = self.browser
        table = browser._table
        table.selectRow(0)
        self.app.processEvents()
        browser.focus_table()
        QTest.keyClick(table, Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertEqual(browser._current, self.alpha)
        self.assertEqual(browser._path_field.text(), str(self.alpha))
        self.assertEqual(self.names(), ["inside.txt"])
        self.assertEqual(browser._summary.text(), "0 folders · 1 file")
        self.assertFalse(browser._choose_btn.isEnabled())

        browser._up_btn.click()
        self.app.processEvents()
        self.assertEqual(browser._current, self.root)
        self.assertEqual(self.names(), ["Alpha", "beta.txt", "mystery.xyz", "photo.png"])

        table.selectRow(3)
        self.app.processEvents()
        browser.focus_table()
        QTest.keyClick(table, Qt.Key.Key_Return)
        self.assertEqual(self.chosen, [self.photo])

        with mock.patch("project_hub.ui.browsing._startfile") as startfile:
            browser._double_clicked(0, 0)
            self.app.processEvents()
            self.assertEqual(browser._current, self.alpha)
            browser._double_clicked(0, 0)
            startfile.assert_called_once_with(str(self.alpha / "inside.txt"))
        self.assertEqual(self.chosen, [self.photo])

        browser._this_pc_btn.click()
        self.app.processEvents()
        self.assertIsNone(browser._current)
        self.assertEqual(browser._path_field.text(), "This PC — drives")
        self.assertFalse(browser._up_btn.isEnabled())
        self.assertGreater(table.rowCount(), 0)
        self.assertEqual(table.item(0, 1).text(), "Drive")
        self.assertFalse(browser._choose_btn.isEnabled())

        browser._cancel_btn.click()
        self.assertEqual(self.cancelled, 1)

    def test_search_filters_by_name_kind_date_extension_and_clears_on_navigation(self) -> None:
        from datetime import datetime

        browser = self.browser
        table = browser._table
        stamp = datetime(2024, 1, 15, 12, 0).timestamp()
        os.utime(self.beta, (stamp, stamp))
        nested = self.root / "Projects" / "2026"
        nested.mkdir(parents=True)
        gamma = nested / "gamma.pdf"
        gamma.write_bytes(b"%PDF-1.4 fake")
        rel = lambda *parts: str(Path(*parts))
        browser.open_folder(self.root)
        self.app.processEvents()

        browser._search.setText("BETA")
        self.assertTrue(browser._tree_loading)
        self.assertEqual(browser._search.text(), "BETA")
        self.assertEqual(browser._summary.text(), "Searching subfolders…")
        self.assertEqual(browser._stack.currentIndex(), 1)
        self.assertIn("Keep typing", browser._message.text())
        self.assertTrue(
            wait_until(
                self.app, lambda: not browser._tree_loading and browser._tree_rows is not None
            )
        )
        self.assertEqual(self.names(), ["beta.txt"])
        self.assertEqual(browser._summary.text(), "1 of 8 shown · 0 folders · 1 file")
        self.assertEqual(browser._delegate.query, "BETA")
        self.assertFalse(table.grab().isNull())

        browser._search.setText("documents txt")
        self.app.processEvents()
        self.assertEqual(self.names(), [rel("Alpha", "inside.txt"), "beta.txt"])

        browser._search.setText("images png")
        self.app.processEvents()
        self.assertEqual(self.names(), ["photo.png"])

        browser._search.setText("projects")
        self.app.processEvents()
        self.assertEqual(
            self.names(),
            [rel("Projects"), rel("Projects", "2026"), rel("Projects", "2026", "gamma.pdf")],
        )
        self.assertEqual(browser._summary.text(), "3 of 8 shown · 2 folders · 1 file")

        browser._search.setText("gamma")
        self.app.processEvents()
        self.assertEqual(self.names(), [rel("Projects", "2026", "gamma.pdf")])
        table.selectRow(0)
        self.app.processEvents()
        self.assertIsNotNone(browser._selected_entry())
        self.assertEqual(browser._selected_entry().path, gamma)
        self.assertTrue(browser._choose_btn.isEnabled())
        browser._choose_btn.click()
        self.assertEqual(self.chosen, [gamma])

        browser._search.setText("2024-01-15")
        self.app.processEvents()
        self.assertEqual(self.names(), ["beta.txt"])

        table.selectRow(0)
        self.app.processEvents()
        self.assertTrue(browser._choose_btn.isEnabled())
        browser._choose_btn.click()
        self.assertEqual(self.chosen, [gamma, self.beta])

        browser._search.setText("no such thing")
        self.app.processEvents()
        self.assertEqual(browser._stack.currentIndex(), 1)
        self.assertEqual(browser._summary.text(), "0 of 8 shown")
        self.assertIn("No files or folders match", browser._message.text())
        self.assertIn("subfolders", browser._message.text())
        self.assertFalse(browser._choose_btn.isEnabled())

        browser._search.clear()
        self.app.processEvents()
        self.assertEqual(browser._stack.currentIndex(), 0)
        self.assertEqual(
            self.names(), ["Alpha", "Projects", "beta.txt", "mystery.xyz", "photo.png"]
        )
        self.assertEqual(browser._summary.text(), "2 folders · 3 files")
        self.assertEqual(browser._delegate.query, "")

        browser._search.setText("photo")
        browser.open_folder(self.alpha)
        self.app.processEvents()
        self.assertEqual(browser._search.text(), "")
        self.assertEqual(self.names(), ["inside.txt"])

        empty = self.root / "Empty"
        empty.mkdir()
        browser.open_folder(empty)
        browser._search.setText("anything")
        self.app.processEvents()
        self.assertEqual(browser._stack.currentIndex(), 1)
        self.assertIn("This folder is empty", browser._message.text())

    def test_missing_and_empty_folders_show_messages(self) -> None:
        browser = self.browser
        browser.open_folder(self.root / "missing")
        self.app.processEvents()
        self.assertEqual(browser._stack.currentIndex(), 1)
        self.assertEqual(browser._summary.text(), "")
        self.assertIn("Couldn't read this folder", browser._message.text())
        self.assertFalse(browser._choose_btn.isEnabled())

        empty = self.root / "Empty"
        empty.mkdir()
        browser.open_folder(empty)
        self.app.processEvents()
        self.assertEqual(browser._stack.currentIndex(), 1)
        self.assertIn("This folder is empty", browser._message.text())
        self.assertFalse(browser._choose_btn.isEnabled())


if __name__ == "__main__":
    unittest.main()
