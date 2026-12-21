"""Offscreen UI tests for the Cleaner page. Nothing real is deleted or uninstalled."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from project_hub.core import cleaner_apps as apps  # noqa: E402
from project_hub.core import cleaner_files as files  # noqa: E402
from project_hub.ui.cleaner_page import CleanerPage, ConfirmDialog  # noqa: E402
from project_hub.ui.main_window import MainWindow  # noqa: E402
from project_hub.ui.theme import apply_theme  # noqa: E402

APPS = [
    apps.InstalledApp("HKLM\\1", "Small Tool", "Acme", "1.0", 10_000_000, False, datetime(2026, 3, 1), uninstall="x"),
    apps.InstalledApp("HKLM\\2", "Huge Game", "Games Ltd", "9.1", 5_000_000_000, False, datetime(2025, 6, 9), uninstall="x"),
    apps.InstalledApp("HKLM\\3", "Middle App", "Zeta", "2.0", 300_000_000, True, None, uninstall="x"),
]


class CleanerUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        self.window = MainWindow(journal_dir=self.base / "journal", notes_db_path=self.base / "notes.db")

    def tearDown(self) -> None:
        self.window.close()
        self.app.processEvents()
        self._temp.cleanup()

    def open_cleaner(self) -> CleanerPage:
        with mock.patch.object(apps, "list_apps", return_value=list(APPS)):
            self.window.open_project("cleaner")
            page = self.window._stack.currentWidget()
            self.assertIsInstance(page, CleanerPage)
            self.wait(page)
        return page

    def wait(self, page: CleanerPage) -> None:
        deadline = time.monotonic() + 8
        while page._busy and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        self.assertFalse(page._busy, "the Cleaner task did not finish in time")

    def names(self, page: CleanerPage) -> list[str]:
        table = page._apps_table
        return [table.item(r, 0).text() for r in range(table.rowCount()) if not table.isRowHidden(r)]

    def check_row(self, table, row: int) -> None:
        table.item(row, 0).setCheckState(Qt.CheckState.Checked)

    # ------------------------------------------------------------------ apps

    def test_apps_are_listed_biggest_first_and_can_be_resorted_and_filtered(self) -> None:
        page = self.open_cleaner()
        self.assertEqual(self.names(page), ["Huge Game", "Middle App", "Small Tool"])
        self.assertEqual(page._apps_table.item(0, 3).text(), "4.7 GB")
        self.assertTrue(page._apps_table.item(1, 3).text().startswith("~"))  # a measured size is marked
        page._apps_table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.assertEqual(self.names(page), ["Huge Game", "Middle App", "Small Tool"])
        page._apps_table.sortByColumn(0, Qt.SortOrder.DescendingOrder)
        self.assertEqual(self.names(page)[0], "Small Tool")
        page._apps_table.sortByColumn(4, Qt.SortOrder.AscendingOrder)  # install date; unknown sorts first
        self.assertEqual(self.names(page), ["Middle App", "Huge Game", "Small Tool"])
        page._apps_search.setText("zeta")  # matches the publisher
        self.assertEqual(self.names(page), ["Middle App"])

    def test_uninstall_needs_a_selection_and_a_confirmation(self) -> None:
        page = self.open_cleaner()
        self.assertFalse(page._uninstall_btn.isEnabled())
        self.check_row(page._apps_table, 0)
        self.assertTrue(page._uninstall_btn.isEnabled())
        self.assertIn("1 app selected", page._apps_summary.text())

        with mock.patch.object(apps, "find_leftovers", return_value=[]), \
                mock.patch.object(apps, "uninstall_app") as uninstall, \
                mock.patch.object(ConfirmDialog, "ask", return_value=False) as ask:
            page._uninstall_btn.click()
            self.wait(page)
        ask.assert_called_once()
        uninstall.assert_not_called()  # declined: nothing happens
        self.assertIn("Nothing was changed", page._status.text())

    def test_confirmed_uninstall_runs_each_app_with_the_shown_leftovers(self) -> None:
        page = self.open_cleaner()
        self.check_row(page._apps_table, 0)  # Huge Game
        self.check_row(page._apps_table, 1)  # Middle App
        leftover = self.base / "left"
        leftover.mkdir()
        calls: list[tuple[str, list[Path]]] = []

        def fake_uninstall(app, cancelled=None, say=None, leftovers=None):
            calls.append((app.name, leftovers))
            return apps.UninstallResult(app, True, "Uninstalled.", list(leftovers or []), [], 123)

        shown: list[str] = []

        def fake_ask(parent, title, heading, lines, warnings, action):
            shown.extend(lines)
            return True

        with mock.patch.object(apps, "find_leftovers", return_value=[leftover]), \
                mock.patch.object(apps, "uninstall_app", side_effect=fake_uninstall), \
                mock.patch.object(apps, "list_apps", return_value=[APPS[0]]), \
                mock.patch.object(ConfirmDialog, "ask", side_effect=fake_ask):
            page._uninstall_btn.click()
            self.wait(page)  # preview
            self.wait(page)  # uninstall + refresh
        self.assertEqual(sorted(name for name, _ in calls), ["Huge Game", "Middle App"])
        self.assertTrue(all(left == [leftover] for _, left in calls))
        self.assertTrue(any("then delete" in line and str(leftover) in line for line in shown))
        self.assertTrue(any(line.startswith("UNINSTALL  Huge Game") for line in shown))
        self.assertIn("Uninstalled 2 apps", page._status.text())

    def test_failed_uninstall_is_reported(self) -> None:
        page = self.open_cleaner()
        self.check_row(page._apps_table, 0)
        warned: list[str] = []
        result = apps.UninstallResult(APPS[1], False, "The uninstaller reported a problem.")
        with mock.patch.object(apps, "find_leftovers", return_value=[]), \
                mock.patch.object(apps, "uninstall_app", return_value=result), \
                mock.patch.object(apps, "list_apps", return_value=list(APPS)), \
                mock.patch.object(ConfirmDialog, "ask", return_value=True), \
                mock.patch.object(QMessageBox, "warning", side_effect=lambda *a: warned.append(a[2])):
            page._uninstall_btn.click()
            self.wait(page)
            self.wait(page)
        self.assertTrue(any("reported a problem" in text for text in warned))
        self.assertIn("could not be uninstalled", page._status.text())

    # ------------------------------------------------------------------ files

    def scan(self, page: CleanerPage, folder: Path, mode: str = "items") -> None:
        page._root = page._folder = folder  # set first: opening the tab must not auto-scan Downloads
        page._tabs.setCurrentIndex(1)
        page._mode.setCurrentIndex(0 if mode == "items" else 1)
        page._scan_files()
        self.wait(page)

    def test_files_are_listed_biggest_first_with_protected_ones_hidden(self) -> None:
        page = self.open_cleaner()
        folder = self.base / "scan"
        (folder / "dir").mkdir(parents=True)
        (folder / "dir" / "a.bin").write_bytes(b"x" * 3000)
        (folder / "small.txt").write_bytes(b"x" * 10)
        (folder / "big.iso").write_bytes(b"x" * 9000)
        (folder / "id_rsa").write_bytes(b"secret")
        self.scan(page, folder)
        table = page._files_table
        self.assertEqual([table.item(r, 0).text() for r in range(table.rowCount())], ["big.iso", "dir", "small.txt"])
        self.assertEqual(table.item(1, 1).text(), "Folder")
        table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.assertEqual(table.item(0, 0).text(), "big.iso")
        table.sortByColumn(2, Qt.SortOrder.AscendingOrder)
        self.assertEqual(table.item(0, 0).text(), "small.txt")

    def test_largest_mode_lists_files_from_every_level(self) -> None:
        page = self.open_cleaner()
        folder = self.base / "deep"
        (folder / "a" / "b").mkdir(parents=True)
        (folder / "a" / "b" / "huge.bin").write_bytes(b"x" * 8000)
        (folder / "top.bin").write_bytes(b"x" * 100)
        self.scan(page, folder, "largest")
        table = page._files_table
        self.assertEqual(table.item(0, 0).text(), "huge.bin")
        self.assertFalse(table.isColumnHidden(4))

    def test_declined_delete_keeps_every_file(self) -> None:
        page = self.open_cleaner()
        folder = self.base / "keep"
        folder.mkdir()
        target = folder / "a.bin"
        target.write_bytes(b"x" * 50)
        self.scan(page, folder)
        self.check_row(page._files_table, 0)
        self.assertTrue(page._delete_btn.isEnabled())
        with mock.patch.object(ConfirmDialog, "ask", return_value=False) as ask:
            page._delete_btn.click()
            self.wait(page)
        ask.assert_called_once()
        self.assertTrue(target.exists())
        self.assertIn("Nothing was deleted", page._status.text())

    def test_confirmed_delete_removes_files_for_good_and_shows_the_list_first(self) -> None:
        page = self.open_cleaner()
        folder = self.base / "gone"
        (folder / "sub").mkdir(parents=True)
        (folder / "sub" / "x.bin").write_bytes(b"x" * 4000)
        loose = folder / "loose.bin"
        loose.write_bytes(b"x" * 100)
        survivor = folder / "survivor.txt"
        survivor.write_bytes(b"x" * 5)
        self.scan(page, folder)
        table = page._files_table
        for row in range(table.rowCount()):
            if table.item(row, 0).text() in {"sub", "loose.bin"}:
                self.check_row(table, row)
        asked: dict = {}

        def fake_ask(parent, title, heading, lines, warnings, action):
            asked.update(heading=heading, lines=lines, action=action)
            return True

        with mock.patch.object(ConfirmDialog, "ask", side_effect=fake_ask):
            page._delete_btn.click()
            self.wait(page)  # preview
            self.wait(page)  # delete + rescan
        self.assertIn("Permanently delete 2 items", asked["heading"])
        self.assertTrue(any(str(loose) in line for line in asked["lines"]))
        self.assertFalse((folder / "sub").exists() or loose.exists())
        self.assertTrue(survivor.exists())
        self.assertIn("Deleted 2 items", page._status.text())
        self.assertEqual([table.item(r, 0).text() for r in range(table.rowCount())], ["survivor.txt"])

    def test_double_click_opens_a_folder_and_up_goes_back(self) -> None:
        page = self.open_cleaner()
        folder = self.base / "nav"
        (folder / "inner").mkdir(parents=True)
        (folder / "inner" / "f.bin").write_bytes(b"x" * 10)
        self.scan(page, folder)
        page._open_row(0, 0)
        self.wait(page)
        self.assertEqual(page._folder, folder / "inner")
        self.assertTrue(page._up_btn.isEnabled())
        page._up_btn.click()
        self.wait(page)
        self.assertEqual(page._folder, folder)
        self.assertFalse(page._up_btn.isEnabled())

    def test_double_click_opens_files_and_tray_items(self) -> None:
        page = self.open_cleaner()
        folder = self.base / "openable"
        folder.mkdir()
        doc = folder / "notes.txt"
        doc.write_text("hello", encoding="utf-8")
        self.scan(page, folder)
        table = page._files_table
        row = next(r for r in range(table.rowCount()) if table.item(r, 0).text() == "notes.txt")
        with mock.patch("project_hub.ui.browsing._startfile") as startfile:
            page._open_row(row, 0)
            startfile.assert_called_once_with(str(doc))
            self.check_row(table, row)
            page._open_tray_item(page._tray.item(0))
            self.assertEqual(startfile.call_count, 2)
            self.assertEqual(startfile.call_args.args[0], str(doc))

    def test_selection_list_follows_you_across_folders(self) -> None:
        page = self.open_cleaner()
        folder = self.base / "nav2"
        (folder / "inner").mkdir(parents=True)
        (folder / "inner" / "deep.bin").write_bytes(b"x" * 500)
        (folder / "top.bin").write_bytes(b"x" * 100)
        self.scan(page, folder)
        names = lambda: [page._files_table.item(r, 0).text() for r in range(page._files_table.rowCount())]  # noqa: E731
        self.check_row(page._files_table, names().index("top.bin"))
        self.assertEqual(page._tray.count(), 1)
        page._open_row(names().index("inner"), 0)  # go into a folder: top.bin is no longer on screen
        self.wait(page)
        self.assertEqual(page._tray.count(), 1, "the list keeps what was ticked in the other folder")
        self.assertIn("top.bin", page._tray.item(0).text())
        self.check_row(page._files_table, 0)  # deep.bin
        self.assertEqual(page._tray.count(), 2)
        self.assertIn("2 items", page._tray_title.text())
        page._up_btn.click()
        self.wait(page)
        top_row = names().index("top.bin")
        self.assertEqual(page._files_table.item(top_row, 0).checkState(), Qt.CheckState.Checked)
        # take one off the list from the tray: the row unticks too
        page._tray.item(0).setSelected(True)
        key = page._tray.item(0).data(Qt.ItemDataRole.UserRole)
        page._tray_remove.click()
        self.assertNotIn(key, page._picked)
        self.assertEqual(page._tray.count(), 1)
        if key.endswith("top.bin"):
            self.assertEqual(page._files_table.item(names().index("top.bin"), 0).checkState(), Qt.CheckState.Unchecked)
        page._tray_clear.click()
        self.assertEqual((page._tray.count(), len(page._picked)), (0, 0))
        self.assertFalse(page._delete_btn.isEnabled())

    def test_delete_uses_the_whole_list_and_clears_what_was_deleted(self) -> None:
        page = self.open_cleaner()
        folder = self.base / "multi"
        (folder / "a").mkdir(parents=True)
        (folder / "a" / "x.bin").write_bytes(b"x" * 40)
        (folder / "b.bin").write_bytes(b"x" * 30)
        self.scan(page, folder)
        names = lambda: [page._files_table.item(r, 0).text() for r in range(page._files_table.rowCount())]  # noqa: E731
        self.check_row(page._files_table, names().index("b.bin"))
        page._open_row(names().index("a"), 0)
        self.wait(page)
        self.check_row(page._files_table, 0)  # x.bin
        asked: list[str] = []
        with mock.patch.object(ConfirmDialog, "ask", side_effect=lambda p, t, h, lines, w, a: asked.extend(lines) or True):
            page._delete_btn.click()
            self.wait(page)
            self.wait(page)
        self.assertEqual(len(asked), 2, "both folders' items are in one confirmation")
        self.assertFalse((folder / "b.bin").exists() or (folder / "a" / "x.bin").exists())
        self.assertEqual(len(page._picked), 0)

    def test_status_never_stays_on_a_working_message(self) -> None:
        page = self.open_cleaner()
        self.assertTrue(page._busy_bar.isHidden() and page._cancel_btn.isHidden())
        self.assertEqual(page._status.property("role"), "success")
        self.assertTrue(page._status.text().startswith("✓"))
        folder = self.base / "states"
        folder.mkdir()
        (folder / "s.bin").write_bytes(b"x" * 9)
        self.scan(page, folder)
        self.assertFalse(page._status.text().endswith("…"))
        self.check_row(page._files_table, 0)
        seen: list[str] = []
        with mock.patch.object(
            ConfirmDialog, "ask", side_effect=lambda *a: seen.append(page._status.text()) or False
        ):
            page._delete_btn.click()
            self.wait(page)
        self.assertEqual(seen, ["Review the list and confirm to continue."])  # not "Counting…" while the window is open
        self.assertEqual(page._status.text(), "Cancelled. Nothing was deleted.")
        self.assertTrue(page._busy_bar.isHidden())

    def test_failed_work_shows_an_error_and_a_stopped_scan_is_neutral(self) -> None:
        page = self.open_cleaner()
        page._on_failed(page._generation, "items", "Access is denied.")
        self.assertEqual(page._status.property("role"), "error")
        self.assertTrue(page._status.text().startswith("✗"))
        page._on_failed(page._generation, "items", "Stopped.")
        self.assertEqual(page._status.property("role"), "hint")
        self.assertEqual(page._status.text(), "Stopped.")

    def test_delete_without_a_folder_still_ends_with_a_result(self) -> None:
        page = self.open_cleaner()
        page._folder = None
        page._after_delete(files.DeleteResult([], [], 0))
        self.assertEqual(page._status.property("role"), "success")
        self.assertIn("Deleted 0 items", page._status.text())
        self.assertTrue(page._busy_bar.isHidden())

    def test_declined_delete_keeps_the_list(self) -> None:
        page = self.open_cleaner()
        folder = self.base / "keep2"
        folder.mkdir()
        (folder / "k.bin").write_bytes(b"x" * 9)
        self.scan(page, folder)
        self.check_row(page._files_table, 0)
        with mock.patch.object(ConfirmDialog, "ask", return_value=False):
            page._delete_btn.click()
            self.wait(page)
        self.assertEqual(page._tray.count(), 1)

    def test_protected_selection_is_refused_at_the_last_step(self) -> None:
        page = self.open_cleaner()
        folder = self.base / "mix"
        folder.mkdir()
        (folder / "ok.bin").write_bytes(b"x" * 5)
        self.scan(page, folder)
        # a protected path smuggled into the selection must still be refused by the core
        with mock.patch.object(files, "preview_delete", wraps=files.preview_delete):
            result = files.hard_delete([Path(os.environ["SystemRoot"])])
        self.assertTrue(result.failed and not result.deleted)

    # ------------------------------------------------------------------ dialog

    def test_confirm_button_stays_off_until_the_box_is_ticked(self) -> None:
        dialog = ConfirmDialog(None, "Confirm", "Delete things?", ["a", "b"], ["careful"], "Delete forever")
        self.assertFalse(dialog.action_btn.isEnabled())
        self.assertTrue(dialog.cancel_btn.isDefault())
        dialog.acknowledge.setChecked(True)
        self.assertTrue(dialog.action_btn.isEnabled())
        dialog.acknowledge.setChecked(False)
        self.assertFalse(dialog.action_btn.isEnabled())
        self.assertEqual(dialog.listing.toPlainText(), "a\nb")


if __name__ == "__main__":
    unittest.main()
