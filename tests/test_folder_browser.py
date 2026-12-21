"""Offscreen tests for the inline folder browser."""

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

from project_hub.ui.folder_browser import FolderBrowser  # noqa: E402
from project_hub.ui.theme import apply_theme  # noqa: E402


class FolderBrowserTests(unittest.TestCase):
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
        (self.alpha / "alpha.txt").write_text("alpha", encoding="utf-8")
        self.nested = self.alpha / "Nested"
        self.nested.mkdir()
        (self.nested / "deep.txt").write_text("deep", encoding="utf-8")
        (self.root / "Beta").mkdir()
        (self.root / "root.txt").write_text("root", encoding="utf-8")

        self.chosen: list[Path] = []
        self.cancelled = 0
        self.browser = FolderBrowser()
        self.browser.folder_chosen.connect(self.chosen.append)
        self.browser.cancelled.connect(self._on_cancel)
        self.browser.resize(980, 560)
        self.browser.show()
        self.browser.reset(self.root)
        self.app.processEvents()

    def tearDown(self) -> None:
        self.browser.close()
        self.app.processEvents()
        self._temp.cleanup()

    def _on_cancel(self) -> None:
        self.cancelled += 1

    def preview_names(self) -> list[str]:
        table = self.browser._preview_table
        return [table.item(row, 0).text() for row in range(table.rowCount())]

    def test_lists_current_folder_and_previews_highlighted_folder(self) -> None:
        browser = self.browser
        self.assertEqual(browser._path_field.text(), str(self.root))
        self.assertEqual(
            [browser._folder_list.item(row).text() for row in range(browser._folder_list.count())],
            ["Alpha", "Beta"],
        )
        self.assertEqual(browser._folders_summary.text(), "2 folders")
        # Nothing highlighted: the contents of the current folder are listed.
        self.assertEqual(browser._preview_title.text(), "Inside this folder")
        self.assertEqual(browser._preview_summary.text(), "2 folders · 1 file")
        self.assertEqual(self.preview_names(), ["Alpha", "Beta", "root.txt"])
        self.assertEqual(browser._preview_stack.currentIndex(), 0)
        self.assertTrue(browser._choose_btn.isEnabled())
        self.assertEqual(browser._choose_btn.text(), 'Choose "work"')

        # Highlighting a subfolder previews its files and folders without leaving the current one.
        browser._folder_list.setCurrentRow(0)
        self.app.processEvents()
        self.assertEqual(browser._path_field.text(), str(self.root))
        self.assertEqual(browser._preview_title.text(), 'Inside "Alpha"')
        self.assertEqual(browser._preview_summary.text(), "1 folder · 1 file")
        self.assertEqual(self.preview_names(), ["Nested", "alpha.txt"])
        self.assertEqual(browser._choose_btn.text(), 'Choose "Alpha"')

        browser._folder_list.setCurrentRow(1)
        self.app.processEvents()
        self.assertEqual(browser._preview_title.text(), 'Inside "Beta"')
        self.assertEqual(browser._preview_summary.text(), "Empty folder")
        self.assertEqual(browser._preview_stack.currentIndex(), 1)
        self.assertIn("empty", browser._preview_message.text().lower())
        self.assertEqual(browser._choose_btn.text(), 'Choose "Beta"')

    def test_enter_double_click_up_and_choose(self) -> None:
        browser = self.browser
        browser._folder_list.setCurrentRow(0)
        self.app.processEvents()
        browser.focus_list()
        QTest.keyClick(browser._folder_list, Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertEqual(browser._current, self.alpha)
        self.assertEqual(browser._path_field.text(), str(self.alpha))
        self.assertEqual([browser._folder_list.item(r).text() for r in range(browser._folder_list.count())], ["Nested"])
        self.assertEqual(browser._folder_list.selectedItems(), [])
        self.assertEqual(self.preview_names(), ["Nested", "alpha.txt"])
        self.assertEqual(browser._choose_btn.text(), 'Choose "Alpha"')

        browser._item_double_clicked(browser._folder_list.item(0))
        self.app.processEvents()
        self.assertEqual(browser._current, self.nested)
        self.assertEqual(browser._folders_summary.text(), "")
        self.assertEqual(browser._folder_stack.currentIndex(), 1)
        self.assertEqual(self.preview_names(), ["deep.txt"])

        browser._up_btn.click()
        self.app.processEvents()
        self.assertEqual(browser._current, self.alpha)
        browser._up_btn.click()
        self.app.processEvents()
        self.assertEqual(browser._current, self.root)

        browser._folder_list.setCurrentRow(0)
        self.app.processEvents()
        browser._choose_btn.click()
        self.assertEqual(self.chosen, [self.alpha])

        browser.reset(self.root)
        self.app.processEvents()
        browser._folder_list.setCurrentRow(1)
        self.app.processEvents()
        browser._choose_btn.click()
        self.assertEqual(self.chosen, [self.alpha, self.root / "Beta"])

        browser._cancel_btn.click()
        self.assertEqual(self.cancelled, 1)

    def test_preview_double_click_opens_files_and_folders(self) -> None:
        browser = self.browser
        table = browser._preview_table
        self.assertEqual(self.preview_names(), ["Alpha", "Beta", "root.txt"])
        with mock.patch("project_hub.ui.browsing._startfile") as startfile:
            browser._preview_double_clicked(2, 0)
            startfile.assert_called_once_with(str(self.root / "root.txt"))
        browser._preview_double_clicked(0, 0)
        self.app.processEvents()
        self.assertEqual(browser._current, self.alpha)
        self.assertEqual(self.preview_names(), ["Nested", "alpha.txt"])
        with mock.patch("project_hub.ui.browsing._startfile") as startfile:
            browser._preview_double_clicked(1, 0)
            startfile.assert_called_once_with(str(self.alpha / "alpha.txt"))
        browser._preview_double_clicked(0, 0)
        self.app.processEvents()
        self.assertEqual(browser._current, self.nested)

    def test_drive_root_cannot_be_chosen_and_up_shows_drives(self) -> None:
        browser = self.browser
        drive_root = Path(self.root.anchor)
        browser.open_folder(drive_root)
        self.app.processEvents()
        self.assertFalse(browser._choose_btn.isEnabled())
        self.assertIn("Drives can't be organized directly", browser._choose_btn.toolTip())
        self.assertTrue(browser._up_btn.isEnabled())
        browser._up_btn.click()
        self.app.processEvents()
        self.assertIsNone(browser._current)
        self.assertEqual(browser._path_field.text(), "This PC — drives")
        self.assertFalse(browser._choose_btn.isEnabled())
        self.assertFalse(browser._up_btn.isEnabled())
        self.assertIn("Select a drive", browser._preview_message.text())

    def test_missing_highlighted_folder_shows_read_error(self) -> None:
        browser = self.browser
        os.rename(self.alpha, self.root / "Renamed")
        browser._folder_list.setCurrentRow(0)
        self.app.processEvents()
        self.assertEqual(browser._preview_title.text(), 'Inside "Alpha"')
        self.assertEqual(browser._preview_summary.text(), "Can't read folder")
        self.assertEqual(browser._preview_stack.currentIndex(), 1)
        self.assertIn("Couldn't read this folder", browser._preview_message.text())


if __name__ == "__main__":
    unittest.main()
