"""PDF tools, duplicate finder, bulk renamer, image tools, passwords, and their pages."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from pypdf import PdfReader, PdfWriter

from src.project_hub.core import cleaner_safety, duplicates, image_tools, passwords, pdf_tools, renamer
from src.project_hub.ui.cleaner_page import ConfirmDialog
from src.project_hub.ui.home_page import HomePage
from src.project_hub.ui.images_page import ImagesPage
from src.project_hub.ui.duplicates_page import DuplicatesPage
from src.project_hub.ui.passwords_page import PasswordsPage
from src.project_hub.ui.pdf_page import PdfPage
from src.project_hub.ui.renamer_page import RenamerPage


def app() -> QApplication:
    return QApplication.instance() or QApplication([])


def wait_for(page) -> None:
    end = time.monotonic() + 10
    while page._busy and time.monotonic() < end:
        app().processEvents()
        time.sleep(0.01)
    assert not page._busy, "job did not finish"


def make_pdf(path: Path, *widths: int) -> Path:
    """Blank pages, told apart by their width."""
    writer = PdfWriter()
    for width in widths:
        writer.add_blank_page(width=width, height=200)
    with path.open("wb") as handle:
        writer.write(handle)
    return path


def widths(path: Path) -> list[int]:
    return [int(page.mediabox.width) for page in PdfReader(str(path)).pages]


class TempCase(unittest.TestCase):
    def setUp(self) -> None:
        app()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        # %TEMP% may sit under a protected tree on some machines; these folders are ours to delete.
        cleaner_safety.refresh_cache()


class PdfTests(TempCase):
    def test_merge_extract_rotate_split_never_touch_sources(self) -> None:
        a = make_pdf(self.base / "a.pdf", 101, 102, 103)
        b = make_pdf(self.base / "b.pdf", 201)
        original = a.read_bytes()

        self.assertEqual(widths(pdf_tools.merge([b, a])), [201, 101, 102, 103])
        self.assertEqual(widths(pdf_tools.extract(a, "3, 1-2")), [103, 101, 102])
        rotated = pdf_tools.rotate(a, 90, "2")
        self.assertEqual([page.rotation for page in PdfReader(str(rotated)).pages], [0, 90, 0])
        folder = pdf_tools.split(a)
        self.assertEqual([widths(p) for p in sorted(folder.iterdir())], [[101], [102], [103]])
        self.assertEqual(a.read_bytes(), original)

    def test_second_result_gets_a_new_name(self) -> None:
        a = make_pdf(self.base / "a.pdf", 101, 102)
        first, second = pdf_tools.extract(a, "1"), pdf_tools.extract(a, "2")
        self.assertNotEqual(first, second)
        self.assertEqual(widths(first), [101])

    def test_bad_input_is_reported(self) -> None:
        a = make_pdf(self.base / "a.pdf", 101)
        for text in ("", "2", "0", "1-", "x"):
            with self.assertRaises(pdf_tools.PdfError, msg=text):
                pdf_tools.extract(a, text)
        with self.assertRaises(pdf_tools.PdfError):
            pdf_tools.merge([a])
        junk = self.base / "junk.pdf"
        junk.write_text("not a pdf", encoding="utf-8")
        with self.assertRaises(pdf_tools.PdfError):
            pdf_tools.page_count(junk)

    def test_page_runs_a_merge(self) -> None:
        page = PdfPage()
        self.assertFalse(page.run_btn.isEnabled())
        page.files.add([make_pdf(self.base / "a.pdf", 101), make_pdf(self.base / "b.pdf", 201)])
        self.assertTrue(page.run_btn.isEnabled())
        page.start()
        wait_for(page)
        self.assertEqual(widths(page.output), [101, 201])
        page.shutdown()


class DuplicateTests(TempCase):
    def _files(self) -> dict[str, Path]:
        (self.base / "sub").mkdir()
        files = {name: self.base / name for name in ("a.txt", "sub/b.txt", "c.txt", "d.txt", "empty1", "empty2")}
        files["a.txt"].write_text("same", encoding="utf-8")
        files["sub/b.txt"].write_text("same", encoding="utf-8")
        files["c.txt"].write_text("diff", encoding="utf-8")  # same size, other content
        files["d.txt"].write_text("longer text", encoding="utf-8")
        files["empty1"].touch()
        files["empty2"].touch()
        return files

    def test_groups_by_content_only(self) -> None:
        files = self._files()
        os.link(files["d.txt"], self.base / "d-link.txt")  # one file, two names: not a duplicate
        result = duplicates.find_duplicates(self.base)
        self.assertEqual([set(g.paths) for g in result.groups], [{files["a.txt"], files["sub/b.txt"]}])

    def test_the_last_copy_is_never_offered_for_deletion(self) -> None:
        files = self._files()
        groups = duplicates.find_duplicates(self.base).groups
        both = {files["a.txt"], files["sub/b.txt"]}
        ok, refused = duplicates.safe_to_delete(groups, both)
        self.assertEqual(ok, [])
        self.assertEqual(len(refused), 2)

    def test_a_kept_copy_that_changed_since_the_scan_protects_the_others(self) -> None:
        files = self._files()
        groups = duplicates.find_duplicates(self.base).groups
        files["a.txt"].write_text("edit", encoding="utf-8")
        ok, _refused = duplicates.safe_to_delete(groups, {files["sub/b.txt"]})
        self.assertEqual(ok, [])

    def test_page_deletes_only_after_confirmation(self) -> None:
        files = self._files()
        page = DuplicatesPage()
        page.scan(self.base)
        wait_for(page)
        page.tick_extras()
        with mock.patch("src.project_hub.ui.duplicates_page.ConfirmDialog.ask", return_value=False):
            page.delete()
            wait_for(page)
        self.assertTrue(files["a.txt"].exists() and files["sub/b.txt"].exists())
        with mock.patch("src.project_hub.ui.duplicates_page.ConfirmDialog.ask", return_value=True):
            page.delete()
            wait_for(page)  # check, then delete, then rescan
            wait_for(page)
            wait_for(page)
        self.assertEqual(sum(files[name].exists() for name in ("a.txt", "sub/b.txt")), 1)
        page.shutdown()


class ReviewFixTests(TempCase):
    """Behaviour from the UI critique: nothing hidden at delete time, keyboard, drop, filter."""

    def test_confirm_dialog_lists_every_item(self) -> None:
        dialog = ConfirmDialog(None, "t", "h", [f"file {n}" for n in range(1000)], [], "Delete")
        self.assertIn("file 999", dialog.listing.toPlainText())

    def test_dialog_names_the_kept_copy_and_hand_ticks_survive(self) -> None:
        for name in ("a.txt", "bb.txt", "ccc.txt"):
            (self.base / name).write_text("same", encoding="utf-8")
        page = DuplicatesPage()
        self.assertEqual(page.stack.currentIndex(), 0)
        page.on_drop(page.droppable([self.base]))
        wait_for(page)
        self.assertFalse(page.table.tabKeyNavigation())
        page.table.item(0, 0).setCheckState(Qt.CheckState.Checked)  # keep the others, drop a.txt
        page.tick_extras()
        self.assertEqual(page._ticked(), {self.base / "a.txt"})
        with mock.patch("src.project_hub.ui.duplicates_page.ConfirmDialog.ask", return_value=False) as ask:
            page.delete()
            wait_for(page)
        lines = ask.call_args.args[3]
        self.assertEqual([line.split()[0] for line in lines], ["KEEPS", "KEEPS", "delete"])
        page.shutdown()

    def test_drop_takes_only_what_the_tool_can_use(self) -> None:
        image = self.base / "p.png"
        image.write_bytes(b"x")
        note = self.base / "n.txt"
        note.write_text("x", encoding="utf-8")
        page = ImagesPage()
        self.assertEqual(page.droppable([image, note, self.base]), [image])
        page.on_drop([image])
        self.assertEqual((page.files.paths(), page.files.stack.currentIndex()), ([image], 1))
        self.assertEqual(DuplicatesPage().droppable([Path(self.base.anchor), note]), [])
        page.shutdown()

    def test_home_filter(self) -> None:
        home = HomePage()
        opened: list[str] = []
        home.open_project.connect(opened.append)
        home.search.setText("password")
        home.search.returnPressed.emit()
        self.assertEqual(opened, ["passwords"])
        home.search.setText("zzzz")
        self.assertTrue(all(card.isHidden() for card in home._cards))
        home.focus_first()
        self.assertFalse(any(card.isHidden() for card in home._cards))


class RenamerTests(TempCase):
    def _folder(self, *names: str) -> Path:
        folder = self.base / "in"
        folder.mkdir()
        for name in names:
            (folder / name).write_text(name, encoding="utf-8")
        return folder

    def _names(self, folder: Path) -> list[str]:
        return sorted(path.name for path in folder.iterdir())

    def test_pattern_apply_and_undo(self) -> None:
        folder = self._folder("IMG_2.jpg", "IMG_1.jpg")
        plan = renamer.plan(renamer.list_files(folder), renamer.Rules(pattern="trip {nn}"))
        self.assertEqual([item.new_name for item in plan], ["trip 01.jpg", "trip 02.jpg"])
        done, failures = renamer.apply(folder, plan, journal=self.base / "undo")
        self.assertEqual((done, failures), (2, []))
        self.assertEqual(self._names(folder), ["trip 01.jpg", "trip 02.jpg"])
        renamer.undo(self.base / "undo")
        self.assertEqual(self._names(folder), ["IMG_1.jpg", "IMG_2.jpg"])

    def test_case_only_rename_can_be_undone(self) -> None:
        folder = self._folder("Report.TXT")
        plan = renamer.plan(renamer.list_files(folder), renamer.Rules(case="lower"))
        renamer.apply(folder, plan, journal=self.base / "undo")
        self.assertEqual(self._names(folder), ["report.TXT"])
        renamer.undo(self.base / "undo")
        self.assertEqual(self._names(folder), ["Report.TXT"])

    def test_clashes_and_bad_names_are_blocked(self) -> None:
        folder = self._folder("a.txt", "b.txt")
        files = renamer.list_files(folder)
        for pattern in ("same", "", "  ", "x?y", "con", "end."):
            plan = renamer.plan(files, renamer.Rules(pattern=pattern or " "))
            self.assertTrue(all(item.problem for item in plan), pattern)
        taken = renamer.plan(files[:1], renamer.Rules(pattern="b"))
        self.assertTrue(taken[0].problem)
        self.assertEqual(renamer.apply(folder, taken, journal=self.base / "undo"), (0, []))
        self.assertEqual(self._names(folder), ["a.txt", "b.txt"])

    def test_sensitive_files_are_not_listed(self) -> None:
        folder = self._folder("id_rsa", "ok.txt")
        self.assertEqual([p.name for p in renamer.list_files(folder)], ["ok.txt"])

    def test_page_previews_and_renames(self) -> None:
        folder = self._folder("a.txt")
        page = RenamerPage(journal=self.base / "undo")
        page.load(folder)
        self.assertFalse(page.apply_btn.isEnabled())
        page.pattern.setText("new {name}")
        self.assertTrue(page.apply_btn.isEnabled())
        page.apply()
        self.assertEqual(self._names(folder), ["new a.txt"])
        page.undo()
        self.assertEqual(self._names(folder), ["a.txt"])


class ImageTests(TempCase):
    def test_resize_convert_and_strip_metadata(self) -> None:
        source = self.base / "photo.png"
        image = QImage(400, 200, QImage.Format.Format_RGB32)
        image.fill(0xFF336699)
        image.setText("Comment", "taken at home")
        self.assertTrue(image.save(str(source), "PNG"))
        original = source.read_bytes()
        self.assertIn(b"taken at home", original)

        small = image_tools.process(source, longest_side=100)
        result = QImage(str(small))
        self.assertEqual((result.width(), result.height()), (100, 50))
        self.assertNotIn(b"taken at home", small.read_bytes())
        jpg = image_tools.process(source, target="jpg", longest_side=4000)
        self.assertEqual(QImage(str(jpg)).width(), 400)  # never upscales
        self.assertNotEqual(image_tools.process(source), small)  # never overwrites
        self.assertEqual(source.read_bytes(), original)

    def test_unreadable_file_is_reported(self) -> None:
        junk = self.base / "junk.png"
        junk.write_bytes(b"nope")
        with self.assertRaises(image_tools.ImageError):
            image_tools.process(junk)


class PasswordTests(TempCase):
    def test_every_ticked_kind_is_present(self) -> None:
        for _ in range(50):
            value = passwords.password(8, ("lower", "upper", "digits", "symbols"), easy_to_read=True)
            self.assertEqual(len(value), 8)
            for pool in passwords.SETS.values():
                self.assertTrue(set(value) & set(pool), value)
            self.assertFalse(set(value) & set("Il1O0o|"), value)

    def test_passphrase_and_errors(self) -> None:
        self.assertEqual(len(passwords.passphrase(5).split("-")), 5)
        with self.assertRaises(ValueError):
            passwords.password(10, ())
        self.assertGreater(passwords.password_bits(20, ("lower", "digits")), 100)

    def test_page_clears_only_its_own_clipboard_text(self) -> None:
        page = PasswordsPage()
        clipboard = QApplication.clipboard()
        page.copy()
        self.assertEqual(clipboard.text(), page.result.text())
        clipboard.setText("something else")
        page.clear_clipboard()
        self.assertEqual(clipboard.text(), "something else")
        page.copy()
        page.clear_clipboard()
        self.assertEqual(clipboard.text(), "")
        page.shutdown()


class ConverterFidelityTests(unittest.TestCase):
    def test_word_is_used_when_installed_and_text_only_is_said_when_not(self):
        from unittest import mock

        from src.project_hub.core import converter, office

        with mock.patch.object(office, "available", return_value=False):
            plain = converter.conversions_for("a.docx")[0]
        self.assertIn("text only", plain.label)
        with mock.patch.object(office, "available", return_value=True), mock.patch.object(office, "convert") as word:
            rich = converter.conversions_for("a.docx")[0]
            self.assertNotIn("text only", rich.label)
            rich.handler(Path("a.docx"), Path("a.pdf"))
        word.assert_called_once_with(Path("a.docx"), Path("a.pdf"))

    def test_excel_dates_become_dates_in_csv(self):
        import tempfile
        import zipfile

        from src.project_hub.core import converter

        with tempfile.TemporaryDirectory() as folder:
            book = Path(folder) / "d.xlsx"
            with zipfile.ZipFile(book, "w") as archive:
                archive.writestr("xl/styles.xml", '<s><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></s>')
                archive.writestr(
                    "xl/worksheets/sheet1.xml",
                    '<w><sheetData><row><c r="A1" s="1"><v>46378</v></c><c r="B1"><v>5</v></c></row></sheetData></w>',
                )
            out = Path(folder) / "d.csv"
            converter._xlsx_to_csv(book, out)
            self.assertEqual(out.read_text(encoding="utf-8-sig").strip(), "2026-12-22,5")


class SidebarNavigationTests(unittest.TestCase):
    def test_sidebar_switches_tools_saves_notes_and_collapses(self):
        import os
        import tempfile

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication

        from src.project_hub.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            window = MainWindow(notes_db_path=Path(folder) / "n.db")
            window.resize(1240, 820)
            window.show()
            side = window._sidebar
            side._buttons["notes"].click()
            notes = window._stack.currentWidget()
            notes._new_note()
            notes._title_edit.setText("kept")
            side._buttons["passwords"].click()  # tool to tool, without going home
            self.assertIs(window._stack.currentWidget(), window._pages["passwords"])
            self.assertTrue(side._buttons["passwords"].isChecked())
            self.assertIn("kept", [note.title for note in notes._store.list_notes()])
            side._buttons[""].click()
            self.assertIs(window._stack.currentWidget(), window._home)
            QTest.keyClick(window._home._cards[0], Qt.Key.Key_Return)
            self.assertTrue(side._buttons["files-organizer"].isChecked())
            window.resize(1020, 700)
            app.processEvents()
            self.assertTrue(side.is_compact())
            self.assertEqual(side._buttons["notes"].toolTip(), "Rich Notes")
            notes.shutdown()
            window.close()


if __name__ == "__main__":
    unittest.main()


class SwitchingKeepsWorkTests(unittest.TestCase):
    def test_a_running_job_is_not_cancelled_by_switching_tools(self):
        import os
        from unittest import mock

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from src.project_hub.ui.main_window import MainWindow

        _app = QApplication.instance() or QApplication([])
        window = MainWindow()
        window.open_project("pdf-tools")
        page = window._pages["pdf-tools"]
        with mock.patch.object(page, "cancel_work") as cancel:
            page._busy = True
            window.open_project("passwords")
            cancel.assert_not_called()
            window.open_project("pdf-tools")
            page._busy = False
            window.show_home()
            cancel.assert_called_once_with()
        window.close()


class WaitForPageTests(unittest.TestCase):
    def test_a_result_waits_until_its_page_is_on_screen(self):
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QStackedWidget, QWidget

        from src.project_hub.ui.widgets import when_on_screen

        app = QApplication.instance() or QApplication([])
        stack, page, other, seen = QStackedWidget(), QWidget(), QWidget(), []
        stack.addWidget(page)
        stack.addWidget(other)
        stack.setCurrentWidget(other)
        when_on_screen(page, lambda: seen.append(1))
        app.processEvents()
        self.assertEqual(seen, [])
        stack.setCurrentWidget(page)
        app.processEvents()
        self.assertEqual(seen, [1])
