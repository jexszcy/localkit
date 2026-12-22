"""Offscreen UI flow tests: navigation, planning, organize, undo, and errors."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from project_hub.core.operations import latest_undo  # noqa: E402
from project_hub.ui.converter_page import ConverterPage  # noqa: E402
from project_hub.ui.main_window import MainWindow  # noqa: E402
from project_hub.ui.monitor_page import MonitorPage  # noqa: E402
from project_hub.ui.organizer_page import OrganizerPage  # noqa: E402
from project_hub.ui.theme import apply_theme  # noqa: E402

from .helpers import write_pdf  # noqa: E402

INVOICE = "INVOICE Invoice Number: 1042 Bill To: Acme Corp Amount Due: $1,240.00 Subtotal $1,100 Tax $140 Payment Terms Net 30"


def wait_until(app: QApplication, predicate, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return predicate()


class UiFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        base = Path(self._temp.name)
        self.root = base / "work"
        self.root.mkdir()
        self.journal_dir = base / "journal"
        self.window = MainWindow(journal_dir=self.journal_dir)
        self.clicks: list[tuple[str, str]] = []

    def tearDown(self) -> None:
        self.window.close()
        self.app.processEvents()
        self._temp.cleanup()

    def open_organizer(self) -> OrganizerPage:
        self.window.open_project("files-organizer")
        page = self.window._stack.currentWidget()
        self.assertIsInstance(page, OrganizerPage)
        return page

    def wait_plan(self, page: OrganizerPage) -> None:
        self.assertTrue(wait_until(self.app, lambda: not page._busy), "planner thread did not finish in time")

    def dialogs_clicking(self, role_name: str):
        from contextlib import ExitStack

        def fake_exec(box: QMessageBox) -> int:
            wanted = (
                QMessageBox.ButtonRole.AcceptRole if role_name == "accept" else QMessageBox.ButtonRole.RejectRole
            )
            label = ""
            for button in box.buttons():
                if box.buttonRole(button) == wanted:
                    label = button.text()
                    button.click()
                    break
            self.clicks.append((box.windowTitle(), label))
            return 0

        def fake_static(parent, title, text, *args, **kwargs):
            self.clicks.append((title, text))
            return QMessageBox.StandardButton.Ok

        stack = ExitStack()
        stack.enter_context(mock.patch.object(QMessageBox, "exec", fake_exec))
        for name in ("warning", "information", "critical"):
            stack.enter_context(mock.patch.object(QMessageBox, name, fake_static))
        return stack

    def test_home_menu_lists_projects_and_navigation_works(self) -> None:
        self.assertGreaterEqual(len(self.window._home._cards), 1)
        self.assertEqual(self.window._home._cards[0].project.id, "files-organizer")
        self.assertEqual(self.window._home._cards[0].project.name, "Files Organizer")
        page = self.open_organizer()
        self.assertIs(page._content_stack.currentWidget(), page._empty_state)
        self.assertFalse(page._organize_btn.isEnabled())
        self.assertFalse(page._undo_btn.isEnabled())
        page._back_btn.click()
        self.assertIs(self.window._stack.currentWidget(), self.window._home)

    def test_plan_preview_updates_for_content_filetype_and_empty_folders(self) -> None:
        (self.root / "bill.txt").write_text(INVOICE, encoding="utf-8")
        (self.root / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
        (self.root / "memo.txt").write_text("hello there friend", encoding="utf-8")
        (self.root / ".hidden.txt").write_text("secret", encoding="utf-8")

        page = self.open_organizer()
        page.load_folder(self.root)
        self.wait_plan(page)

        self.assertEqual(page._contents_table.rowCount(), 3)
        self.assertIn("3 files", page._contents_summary.text())
        self.assertTrue(page._organize_btn.isEnabled())
        self.assertEqual(page._organize_btn.text(), "Organize 3 files")
        preview = page._preview_table
        self.assertEqual(preview.rowCount(), 3)
        self.assertIs(page._preview_stack.currentIndex(), 1)
        folders = {preview.item(row, 0).text(): preview.item(row, 1).text() for row in range(3)}
        self.assertEqual(
            folders,
            {"bill.txt": "Invoices & Receipts", "photo.png": "Images", "memo.txt": "Documents"},
        )
        contents_row = next(
            row
            for row in range(page._contents_table.rowCount())
            if page._contents_table.item(row, 0).text() == "bill.txt"
        )
        with mock.patch("project_hub.ui.browsing._startfile") as startfile:
            page._open_contents_row(contents_row, 0)
            page._open_preview_row(0, 0)
            self.assertEqual(
                startfile.call_args_list,
                [mock.call(str(self.root / "bill.txt")), mock.call(str(page._plan.moves[0].source))],
            )

        index = page._mode_combo.findData("file_type")
        self.assertGreaterEqual(index, 0)
        page._mode_combo.setCurrentIndex(index)
        self.wait_plan(page)
        self.assertEqual(page._plan.mode.value, "file_type")
        folders = {preview.item(row, 0).text(): preview.item(row, 1).text() for row in range(preview.rowCount())}
        self.assertEqual(folders, {"bill.txt": "Documents", "photo.png": "Images", "memo.txt": "Documents"})

        empty = self.root.parent / "empty"
        empty.mkdir()
        page.load_folder(empty)
        self.wait_plan(page)
        self.assertIsNotNone(page._plan)
        self.assertEqual(page._plan.file_count, 0)
        self.assertFalse(page._organize_btn.isEnabled())
        self.assertIs(page._preview_stack.currentIndex(), 0)
        self.assertIn("no loose files", page._placeholder.text().lower())
        self.assertEqual(page._contents_summary.text(), "Empty folder")

        page.load_folder(self.root.parent / "does-not-exist")
        self.assertTrue(page._error_banner.isVisibleTo(page))
        self.assertIn("no longer exists", page._error_banner.text())
        self.assertFalse(page._organize_btn.isEnabled())

        page.load_folder(self.root)
        self.wait_plan(page)
        self.assertFalse(page._error_banner.isVisibleTo(page))
        self.assertTrue(page._organize_btn.isEnabled())

    def test_inline_browser_lists_contents_and_loads_chosen_folder(self) -> None:
        sub = self.root / "sub"
        sub.mkdir()
        (sub / "note.txt").write_text("hello from sub", encoding="utf-8")
        (self.root / "loose.txt").write_text("loose", encoding="utf-8")

        page = self.open_organizer()
        page._browse_btn.click()
        self.app.processEvents()
        browser = page._browser
        self.assertIs(page._content_stack.currentWidget(), browser)
        browser._cancel_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._empty_state)

        page._browse_btn.click()
        self.app.processEvents()
        browser.open_folder(self.root.parent)
        self.app.processEvents()
        browser._folder_list.setCurrentRow(0)
        self.app.processEvents()
        self.assertEqual(browser._preview_title.text(), 'Inside "work"')
        self.assertEqual(
            [browser._preview_table.item(r, 0).text() for r in range(browser._preview_table.rowCount())],
            ["sub", "loose.txt"],
        )

        browser._enter_selected()
        self.app.processEvents()
        self.assertEqual(browser._current, self.root)
        browser._folder_list.setCurrentRow(0)
        self.app.processEvents()
        self.assertEqual(browser._preview_title.text(), 'Inside "sub"')
        self.assertEqual(browser._preview_table.rowCount(), 1)
        self.assertEqual(browser._preview_table.item(0, 0).text(), "note.txt")

        browser._choose_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._workspace)
        self.wait_plan(page)
        self.assertEqual(page._root, sub.resolve())
        self.assertEqual(page._contents_table.rowCount(), 1)

        # Browsing again starts at the loaded folder and Cancel returns to the workspace.
        page._browse_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), browser)
        self.assertEqual(browser._current, sub.resolve())
        browser._cancel_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._workspace)

    def test_organize_cancel_then_confirm_then_undo(self) -> None:
        (self.root / "report.pdf").write_bytes(b"%PDF-1.4 fake")
        (self.root / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
        page = self.open_organizer()
        page.load_folder(self.root)
        self.wait_plan(page)
        page._mode_combo.setCurrentIndex(page._mode_combo.findData("file_type"))
        self.wait_plan(page)

        # Cancelling the confirmation must leave everything where it is.
        with self.dialogs_clicking("reject"):
            page._organize()
        self.assertTrue((self.root / "report.pdf").is_file())
        self.assertTrue((self.root / "photo.png").is_file())
        self.assertIsNone(latest_undo(self.journal_dir))
        self.assertEqual(self.clicks[-1][0], "Organize files")

        # Confirming moves the files and records undo.
        with self.dialogs_clicking("accept"):
            page._organize()
        self.wait_plan(page)
        self.assertTrue((self.root / "Documents" / "report.pdf").is_file())
        self.assertTrue((self.root / "Images" / "photo.png").is_file())
        self.assertFalse((self.root / "report.pdf").exists())
        self.assertIsNotNone(latest_undo(self.journal_dir))
        self.assertTrue(page._undo_btn.isEnabled())
        self.assertTrue(page._undo_btn.text().startswith("Undo last (2)"))
        self.assertEqual(page._preview_table.rowCount(), 0)
        self.assertFalse(page._organize_btn.isEnabled())
        self.assertIn("Organization complete", [title for title, _ in self.clicks])
        self.assertEqual(page._contents_table.rowCount(), 2)

        # Undo restores originals and removes folders the app created.
        with self.dialogs_clicking("accept"):
            page._undo_last()
        self.wait_plan(page)
        self.assertTrue((self.root / "report.pdf").is_file())
        self.assertTrue((self.root / "photo.png").is_file())
        self.assertFalse((self.root / "Documents").exists())
        self.assertFalse((self.root / "Images").exists())
        self.assertIsNone(latest_undo(self.journal_dir))
        self.assertFalse(page._undo_btn.isEnabled())
        self.assertIn("Undo complete", [title for title, _ in self.clicks])

    def test_undo_conflict_shows_warning_and_keeps_batch(self) -> None:
        (self.root / "report.pdf").write_bytes(b"%PDF-1.4 fake")
        page = self.open_organizer()
        page.load_folder(self.root)
        self.wait_plan(page)
        page._mode_combo.setCurrentIndex(page._mode_combo.findData("file_type"))
        self.wait_plan(page)
        with self.dialogs_clicking("accept"):
            page._organize()
        self.wait_plan(page)
        (self.root / "report.pdf").write_bytes(b"new file with the same name")

        with self.dialogs_clicking("accept"):
            page._undo_last()
        self.assertTrue((self.root / "Documents" / "report.pdf").is_file())
        self.assertIsNotNone(latest_undo(self.journal_dir))
        self.assertTrue(page._undo_btn.isEnabled())
        self.assertIn("Could not undo", [title for title, _ in self.clicks])
        self.wait_plan(page)

    def test_converter_inline_browser_converts_files_and_reports_errors(self) -> None:
        csv_path = self.root / "people.csv"
        csv_path.write_text("Name,Amount\nAcme,1200\n", encoding="utf-8")
        txt_path = self.root / "letter.txt"
        txt_path.write_text("Hello from Project Hub.", encoding="utf-8")
        blank_pdf = self.root / "blank.pdf"
        write_pdf(blank_pdf, "")
        (self.root / "archive.zip").write_bytes(b"PK")

        self.window.open_project("file-converter")
        page = self.window._stack.currentWidget()
        self.assertIsInstance(page, ConverterPage)
        self.assertIs(page._content_stack.currentWidget(), page._start_state)

        page._start_browse_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._browser)
        page._browser._cancel_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._start_state)

        def choose_in_browser(name: str) -> None:
            browser = page._browser
            browser.open_folder(self.root)
            self.app.processEvents()
            table = browser._table
            row = next(index for index in range(table.rowCount()) if table.item(index, 0).text() == name)
            table.selectRow(row)
            self.app.processEvents()
            browser._choose_btn.click()
            self.app.processEvents()

        # CSV -> XLSX runs in the background and reports the saved path.
        page._start_browse_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._browser)
        choose_in_browser("people.csv")
        self.assertIs(page._content_stack.currentWidget(), page._workspace)
        self.assertEqual(page._source_name.text(), "people.csv")
        self.assertTrue(page._source_meta.text().startswith("Spreadsheets · "))
        self.assertEqual(page._target_combo.currentText(), "Excel workbook (.xlsx)")
        self.assertTrue(page._convert_btn.isEnabled())
        page._convert_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy and page._status.property("role") == "success",
            ),
            page._status.text(),
        )
        xlsx_path = self.root / "people.xlsx"
        self.assertTrue(xlsx_path.is_file())
        self.assertEqual(page._status.text(), "Converted to people.xlsx.")
        self.assertEqual(page._output_field.text(), str(xlsx_path))
        self.assertFalse(page._output_field.isHidden())
        with mock.patch("project_hub.ui.browsing._startfile") as startfile:
            page._output_field.open_requested.emit()
            startfile.assert_called_once_with(str(xlsx_path))
        self.assertEqual(page._convert_btn.text(), "Convert again")
        self.assertTrue(page._convert_btn.isEnabled())
        self.assertEqual(csv_path.read_text(encoding="utf-8"), "Name,Amount\nAcme,1200\n")

        # Choosing another file opens the inline browser at the source folder; Cancel keeps it.
        page._change_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._browser)
        self.assertEqual(page._browser._current, self.root)
        page._browser._cancel_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._workspace)
        self.assertEqual(page._source_name.text(), "people.csv")

        # Text file offers PDF and Word; convert to PDF.
        page._change_btn.click()
        self.app.processEvents()
        choose_in_browser("letter.txt")
        self.assertEqual(
            [page._target_combo.itemText(index) for index in range(page._target_combo.count())],
            ["PDF document (.pdf), basic characters only", "Word document (.docx)"],
        )
        # The popup must show the full list of targets, not a clipped/scrolling view.
        page._target_combo.showPopup()
        self.app.processEvents()
        view = page._target_combo.view()
        needed = sum(view.sizeHintForRow(index) for index in range(page._target_combo.count()))
        self.assertGreaterEqual(view.viewport().height(), needed)
        self.assertEqual(view.verticalScrollBar().maximum(), 0)
        page._target_combo.hidePopup()
        self.app.processEvents()
        page._convert_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy and page._status.property("role") == "success",
            ),
            page._status.text(),
        )
        self.assertTrue((self.root / "letter.pdf").is_file())
        self.assertEqual(page._status.text(), "Converted to letter.pdf.")

        # A blank PDF fails cleanly with a clear message and writes nothing.
        page._change_btn.click()
        self.app.processEvents()
        choose_in_browser("blank.pdf")
        page._convert_btn.click()
        self.assertTrue(
            wait_until(
                self.app,
                lambda: not page._busy and page._status.property("role") == "error",
            ),
            page._status.text(),
        )
        self.assertIn("No selectable text", page._status.text())
        self.assertEqual(sorted(path.name for path in self.root.glob("blank*")), ["blank.pdf"])
        self.assertTrue(page._output_field.isHidden())
        self.assertTrue(page._change_btn.isEnabled())
        self.assertTrue(page._convert_btn.isEnabled())

        # Unsupported types stay local and explain what is available.
        page._change_btn.click()
        self.app.processEvents()
        choose_in_browser("archive.zip")
        self.assertIs(page._content_stack.currentWidget(), page._workspace)
        self.assertIn("No conversions are available for .zip files yet.", page._status.text())
        self.assertFalse(page._target_combo.isEnabled())
        self.assertFalse(page._convert_btn.isEnabled())

        # Switching tools and coming back keeps the chosen file.
        chosen = page._source
        page._back_btn.click()
        self.app.processEvents()
        self.assertIs(self.window._stack.currentWidget(), self.window._home)
        self.window.open_project("file-converter")
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._workspace)
        self.assertEqual(page._source, chosen)
        self.assertTrue(txt_path.is_file())

    def test_monitor_page_shows_live_readings_and_stops_its_timer(self) -> None:
        self.window.open_project("monitor")
        page = self.window._stack.currentWidget()
        self.assertIsInstance(page, MonitorPage)
        self.assertTrue(page._timer.isActive())
        self.assertIn("logical cores", page._cpu_gauge._detail)
        self.assertIn(" of ", page._ram_gauge._detail)
        self.assertTrue(page._disk_rows)
        self.assertGreater(page.table.rowCount(), 0)
        self.assertTrue(page._processes_value.text().isdigit())
        self.assertRegex(page._uptime_value.text(), r"^\d+[dhm]")

        page._refresh()  # a second sample fills the activity chart
        self.assertEqual(len(page._chart._cpu), 2)

        page._back_btn.click()
        self.app.processEvents()
        self.assertIs(self.window._stack.currentWidget(), self.window._home)
        self.assertFalse(page._timer.isActive())

        self.window.open_project("monitor")
        self.app.processEvents()
        self.assertTrue(page._timer.isActive())
        self.assertGreaterEqual(len(page._chart._cpu), 2)
        self.assertIs(self.window._stack.currentWidget(), page)

    def test_contents_search_filters_through_the_folder_tree_and_clears_on_change(self) -> None:
        (self.root / "Invoice March.txt").write_text("hello", encoding="utf-8")
        (self.root / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
        sub = self.root / "Invoices"
        (sub / "2026").mkdir(parents=True)
        (sub / "2026" / "receipt.pdf").write_bytes(b"%PDF-1.4 fake")
        old = self.root / "Archive" / "Old"
        old.mkdir(parents=True)
        (old / "invoice-scan.pdf").write_bytes(b"%PDF-1.4 fake")

        page = self.open_organizer()
        page.load_folder(self.root)
        self.wait_plan(page)
        table = page._contents_table
        names = lambda: [table.item(row, 0).text() for row in range(table.rowCount())]
        self.assertEqual(names(), ["Archive", "Invoices", "Invoice March.txt", "photo.png"])
        self.assertEqual(page._contents_summary.text(), "2 files · 2 folders")
        self.assertEqual(page._plan.file_count, 2)

        page._contents_search.setText("invoice")
        self.assertTrue(page._tree_loading)
        self.assertEqual(page._contents_summary.text(), "Searching subfolders…")
        self.assertEqual(page._contents_stack.currentIndex(), 1)
        self.assertIn("Keep typing", page._contents_no_match.text())
        page._contents_search.setText("invoice march")
        self.assertEqual(page._contents_search.text(), "invoice march")
        self.assertTrue(page._tree_loading)
        self.assertEqual(page._contents_summary.text(), "Searching subfolders…")
        self.assertTrue(
            wait_until(
                self.app, lambda: not page._tree_loading and page._tree_rows is not None
            )
        )
        self.assertEqual(names(), ["Invoice March.txt"])
        self.assertEqual(page._contents_summary.text(), "1 of 8 shown")
        self.assertEqual(page._contents_stack.currentIndex(), 0)
        self.assertEqual(page._contents_delegate.query, "invoice march")

        page._contents_search.setText("invoice")
        self.app.processEvents()
        self.assertEqual(
            names(),
            [
                r"Archive\Old\invoice-scan.pdf",
                "Invoice March.txt",
                "Invoices",
                r"Invoices\2026",
                r"Invoices\2026\receipt.pdf",
            ],
        )
        self.assertEqual(page._contents_summary.text(), "5 of 8 shown")
        self.assertEqual(page._contents_stack.currentIndex(), 0)
        self.assertEqual(page._contents_delegate.query, "invoice")
        self.assertFalse(table.grab().isNull())
        self.assertEqual(page._plan.file_count, 2)

        page._contents_search.setText("receipt")
        self.app.processEvents()
        self.assertEqual(names(), [r"Invoices\2026\receipt.pdf"])
        self.assertEqual(page._contents_summary.text(), "1 of 8 shown")

        page._contents_search.setText("march txt")
        self.app.processEvents()
        self.assertEqual(names(), ["Invoice March.txt"])

        page._contents_search.setText("images")
        self.app.processEvents()
        self.assertEqual(names(), ["photo.png"])

        page._contents_search.setText("no such thing")
        self.app.processEvents()
        self.assertEqual(table.rowCount(), 0)
        self.assertEqual(page._contents_stack.currentIndex(), 1)
        self.assertEqual(page._contents_summary.text(), "0 of 8 shown")
        self.assertIn("subfolders", page._contents_no_match.text())

        page._contents_search.clear()
        self.app.processEvents()
        self.assertEqual(page._contents_stack.currentIndex(), 0)
        self.assertEqual(names(), ["Archive", "Invoices", "Invoice March.txt", "photo.png"])
        self.assertEqual(page._contents_summary.text(), "2 files · 2 folders")
        self.assertEqual(page._contents_delegate.query, "")

        page._contents_search.setText("invoice")
        self.app.processEvents()
        page.load_folder(sub / "2026")
        self.wait_plan(page)
        self.assertEqual(page._contents_search.text(), "")
        self.assertEqual(names(), ["receipt.pdf"])
        self.assertEqual(page._contents_stack.currentIndex(), 0)

    def test_contents_search_inflight_scan_is_discarded_on_folder_change(self) -> None:
        (self.root / "top.txt").write_text("top", encoding="utf-8")
        sub = self.root / "sub"
        sub.mkdir()
        (sub / "inside.txt").write_text("inside", encoding="utf-8")
        page = self.open_organizer()
        page.load_folder(self.root)
        self.wait_plan(page)

        page._contents_search.setText("top")
        self.assertTrue(page._tree_loading)
        page.load_folder(sub)
        self.wait_plan(page)
        page._tree_pool.waitForDone(5000)
        self.app.processEvents()

        self.assertFalse(page._tree_loading)
        self.assertIsNone(page._tree_rows)
        self.assertEqual(page._contents_search.text(), "")
        table = page._contents_table
        self.assertEqual(
            [table.item(row, 0).text() for row in range(table.rowCount())],
            ["inside.txt"],
        )
        self.assertEqual(page._contents_stack.currentIndex(), 0)

    def test_leaving_page_mid_plan_pauses_and_resumes_on_return(self) -> None:
        for index in range(4):
            (self.root / f"note-{index}.txt").write_text(f"hello number {index}", encoding="utf-8")
        page = self.open_organizer()
        page.load_folder(self.root)
        page._back_btn.click()
        self.assertIs(self.window._stack.currentWidget(), self.window._home)
        self.wait_plan(page)
        self.assertIsNone(page._plan)
        self.assertIn("paused", page._placeholder.text().lower())
        self.window.open_project("files-organizer")
        self.wait_plan(page)
        self.assertIsNotNone(page._plan)
        self.assertEqual(page._plan.file_count, 4)


if __name__ == "__main__":
    unittest.main()
