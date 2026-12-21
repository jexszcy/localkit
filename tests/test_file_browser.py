"""Offscreen tests for the inline File Converter file browser."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from project_hub.ui.file_browser import FileBrowser  # noqa: E402
from project_hub.ui.theme import apply_theme  # noqa: E402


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
