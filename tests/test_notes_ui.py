"""Offscreen UI tests for the Notes rich-text editor and its SQLite backing store."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QFont, QTextCharFormat, QTextCursor, QTextListFormat  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox  # noqa: E402

from project_hub.core.notes_store import NotesStore  # noqa: E402
from project_hub.ui.main_window import MainWindow  # noqa: E402
from project_hub.ui.notes_page import CHECK_DONE, CHECK_OPEN, NotesPage  # noqa: E402
from project_hub.ui.theme import apply_theme  # noqa: E402


def wait_until(app: QApplication, predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return predicate()


def fragment_format(editor, needle: str) -> QTextCharFormat:
    text = editor.toPlainText()
    index = text.index(needle)
    block = editor.document().findBlock(index)
    iterator = block.begin()
    while not iterator.atEnd():
        fragment = iterator.fragment()
        if fragment.position() <= index < fragment.position() + fragment.length():
            return fragment.charFormat()
        iterator += 1
    raise AssertionError(f"no text fragment found for {needle!r}")


class NotesUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        self.db_path = self.base / "notes.db"
        self.clicks: list[tuple[str, str]] = []
        self.window = MainWindow(notes_db_path=self.db_path)
        self.window.resize(1240, 820)
        self.window.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.app.processEvents()
        self._temp.cleanup()

    # ------------------------------------------------------------------ helpers

    def open_notes(self) -> NotesPage:
        self.window.open_project("notes")
        page = self.window._stack.currentWidget()
        self.assertIsInstance(page, NotesPage)
        self.app.processEvents()
        return page

    def make_note(self, page: NotesPage, title: str = "", body: str = "") -> None:
        page._new_btn.click()
        self.app.processEvents()
        if title:
            page._title_edit.setText(title)
        if body:
            page._editor.setPlainText(body)
        self.app.processEvents()

    def wait_saved(self, page: NotesPage) -> None:
        self.assertTrue(wait_until(self.app, lambda: not page._dirty), "autosave did not finish in time")

    def select_text(self, editor, needle: str) -> None:
        index = editor.toPlainText().index(needle)
        cursor = editor.textCursor()
        cursor.setPosition(index)
        cursor.setPosition(index + len(needle), QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)

    def select_block(self, editor, needle: str) -> None:
        block = editor.document().findBlock(editor.toPlainText().index(needle))
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)

    def stored_notes(self) -> list:
        store = NotesStore(self.db_path)
        try:
            return store.list_notes()
        finally:
            store.close()

    def dialogs_clicking(self, *, accept: bool):
        def fake_exec(box: QMessageBox) -> int:
            wanted = (
                QMessageBox.ButtonRole.AcceptRole if accept else QMessageBox.ButtonRole.RejectRole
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

    # -------------------------------------------------------------------- tests

    def test_home_menu_lists_notes_and_navigation_works(self) -> None:
        self.assertEqual(
            [card.project.id for card in self.window._home._cards],
            [
                "files-organizer", "renamer", "duplicates", "archive-manager", "notes", "file-converter",
                "pdf-tools", "images", "cleaner", "optimizer", "monitor", "passwords", "jexter",
            ],
        )
        self.assertEqual(self.window._home.findChildren(type(self.window._home._cards[0]))[0].objectName(), "listRow")
        names = {c.project.id: c.project.name for c in self.window._home._cards}
        self.assertEqual(names["notes"], "Rich Notes")
        self.assertEqual(names["cleaner"], "Storage Cleaner")
        self.assertEqual(names["monitor"], "Hardware Monitor")
        self.assertEqual(names["jexter"], "Local AI Assistant BIT")
        badges = [b.text() for b in self.window._home.findChildren(QLabel) if b.objectName() == "protoPill"]
        self.assertEqual(badges, ["PROTOTYPE"])
        page = self.open_notes()
        self.assertIs(page._editor_stack.currentWidget(), page._empty_state)
        self.assertEqual(page._empty_title.text(), "No notes yet")
        self.assertEqual(page._empty_action_btn.text(), "New note")
        self.assertTrue(page._new_btn.isEnabled())
        self.assertTrue(page._search.isEnabled())
        page._back_btn.click()
        self.app.processEvents()
        self.assertIs(self.window._stack.currentWidget(), self.window._home)
        self.window.open_project("notes")
        self.assertIs(self.window._stack.currentWidget(), page)

    def test_create_format_and_autosave_roundtrip(self) -> None:
        page = self.open_notes()
        self.make_note(page, title="Weekend plans", body="Saturday\nBuy milk\nPack bags")
        self.assertTrue(page._dirty)

        self.select_block(page._editor, "Saturday")
        page._heading_combo.setCurrentIndex(page._heading_combo.findData(1))
        first = page._editor.document().firstBlock()
        self.assertEqual(first.blockFormat().headingLevel(), 1)
        self.assertEqual(fragment_format(page._editor, "Saturday").fontPointSize(), 20.0)
        self.assertEqual(fragment_format(page._editor, "Saturday").fontWeight(), QFont.Weight.Bold)

        self.select_text(page._editor, "Buy milk")
        page._bold_btn.click()
        page._highlight_btn.click()
        fmt = fragment_format(page._editor, "Buy milk")
        self.assertGreaterEqual(fmt.fontWeight(), QFont.Weight.Bold)
        self.assertEqual(fmt.background().color().name(), "#fff1a8")
        self.assertTrue(page._bold_btn.isChecked())
        self.assertTrue(page._highlight_btn.isChecked())

        page._highlight_btn.click()
        self.assertEqual(fragment_format(page._editor, "Buy milk").background().style(), Qt.BrushStyle.NoBrush)
        page._highlight_btn.click()

        self.select_text(page._editor, "Pack bags")
        page._italic_btn.click()
        page._underline_btn.click()
        page._strike_btn.click()
        fmt = fragment_format(page._editor, "Pack bags")
        self.assertTrue(fmt.fontItalic() and fmt.fontUnderline() and fmt.fontStrikeOut())

        page._bullet_btn.click()
        block = page._editor.document().findBlock(page._editor.toPlainText().index("Pack bags"))
        self.assertEqual(block.textList().format().style(), QTextListFormat.Style.ListDisc)
        self.assertTrue(page._bullet_btn.isChecked())
        page._bullet_btn.click()
        self.assertIsNone(block.textList())
        self.assertEqual(block.blockFormat().indent(), 0)
        page._numbered_btn.click()
        self.assertEqual(block.textList().format().style(), QTextListFormat.Style.ListDecimal)
        page._numbered_btn.click()
        self.assertIsNone(block.textList())
        page._bullet_btn.click()
        self.assertEqual(block.textList().format().style(), QTextListFormat.Style.ListDisc)

        self.wait_saved(page)
        self.assertEqual(page._save_status.text(), "Saved")
        self.assertEqual(page._counts_label.text(), "5 words · 27 characters")
        notes = self.stored_notes()
        self.assertEqual(len(notes), 1)
        stored = notes[0]
        self.assertEqual(stored.title, "Weekend plans")
        self.assertIn("<h1", stored.body_html)
        self.assertIn("<ul", stored.body_html)
        self.assertIn("#fff1a8", stored.body_html.lower())
        self.assertIn("line-through", stored.body_html)
        self.assertEqual(stored.body_text, page._editor.toPlainText())
        self.assertIn("Buy milk", stored.body_text)

    def test_checklist_toolbar_click_toggle_and_enter_continuation(self) -> None:
        page = self.open_notes()
        self.make_note(page, title="Checklist", body="☐ Milk\n☑ Eggs\nplain line")
        editor = page._editor
        self.app.processEvents()

        def glyph_point(block) -> QPoint:
            left = editor.cursorRect(QTextCursor(block)).left()
            after = QTextCursor(block)
            after.setPosition(block.position() + 1)
            right = editor.cursorRect(after).left()
            rect = editor.cursorRect(QTextCursor(block))
            return QPoint((left + right) // 2, rect.center().y())

        first = editor.document().firstBlock()
        second = first.next()
        QTest.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, glyph_point(first))
        self.assertEqual(first.text(), "☑ Milk")
        QTest.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, glyph_point(second))
        self.assertEqual(second.text(), "☐ Eggs")

        # Clicking the text (not the box) does not toggle it.
        rect = editor.cursorRect(QTextCursor(first))
        QTest.mouseClick(
            editor.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(rect.left() + 70, rect.center().y()),
        )
        self.assertEqual(first.text(), "☑ Milk")

        self.wait_saved(page)
        self.assertTrue(self.stored_notes()[0].body_text.startswith("☑ Milk\n☐ Eggs"))

        cursor = QTextCursor(editor.document().firstBlock())
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        editor.setTextCursor(cursor)
        editor.setFocus()
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(editor.toPlainText().split("\n"), ["☑ Milk", "☐ ", "☐ Eggs", "plain line"])
        self.assertEqual(editor.textCursor().block().text(), "☐ ")

        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(editor.toPlainText().split("\n"), ["☑ Milk", "", "☐ Eggs", "plain line"])
        self.assertEqual(editor.textCursor().block().text(), "")
        self.assertEqual(editor.textCursor().block().blockNumber(), 1)

        QTest.keyClicks(editor, "Water")
        page._check_btn.click()
        self.assertEqual(editor.textCursor().block().text(), "☐ Water")
        page._check_btn.click()
        self.assertEqual(editor.textCursor().block().text(), "Water")

        # Ctrl+I from inside the body toggles italic on the selected word.
        self.select_text(editor, "Milk")
        QTest.keyClick(editor, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
        fmt = fragment_format(editor, "Milk")
        self.assertTrue(fmt.fontItalic())
        self.assertEqual(CHECK_OPEN, "☐")
        self.assertEqual(CHECK_DONE, "☑")

    def test_switching_notes_flushes_search_and_delete(self) -> None:
        page = self.open_notes()
        self.make_note(page, title="Alpha", body="first note body")
        self.wait_saved(page)
        self.make_note(page, title="Beta", body="second note body")
        self.assertTrue(page._dirty)

        # Switching rows before autosave fires still saves Beta first.
        self.assertEqual(page._title_edit.text(), "Beta")
        page._list.setCurrentRow(1)
        self.app.processEvents()
        self.assertEqual(page._title_edit.text(), "Alpha")
        self.assertEqual(page._editor.toPlainText(), "first note body")
        by_title = {note.title: note for note in self.stored_notes()}
        self.assertEqual(set(by_title), {"Alpha", "Beta"})
        self.assertEqual(by_title["Beta"].body_text, "second note body")

        page._search.setText("second")
        self.app.processEvents()
        self.assertEqual(page._list.count(), 1)
        self.assertEqual(page._title_edit.text(), "Beta")
        self.assertEqual(page._editor.toPlainText(), "second note body")

        page._search.setText("no such thing")
        self.app.processEvents()
        self.assertEqual(page._list.count(), 0)
        self.assertIs(page._list_stack.currentWidget(), page._list_empty_holder)
        self.assertIs(page._editor_stack.currentWidget(), page._empty_state)
        self.assertEqual(page._empty_title.text(), "No notes match your search")
        self.assertEqual(page._empty_action_btn.text(), "Clear search")

        page._empty_action_btn.click()
        self.app.processEvents()
        self.assertEqual(page._search.text(), "")
        self.assertEqual(page._list.count(), 2)
        self.assertIs(page._editor_stack.currentWidget(), page._editor_card)

        first_title = page._title_edit.text()
        self.assertIn(first_title, {"Alpha", "Beta"})
        with self.dialogs_clicking(accept=False):
            page._delete_btn.click()
        self.assertEqual(page._list.count(), 2)
        self.assertEqual(self.clicks[-1], ("Delete note", "Cancel"))

        with self.dialogs_clicking(accept=True):
            page._delete_btn.click()
        self.app.processEvents()
        self.assertEqual(page._list.count(), 1)
        self.assertNotEqual(page._title_edit.text(), first_title)
        remaining_title = page._title_edit.text()
        self.assertEqual([note.title for note in self.stored_notes()], [remaining_title])
        self.assertEqual(self.clicks[-1], ("Delete note", "Delete"))

        with self.dialogs_clicking(accept=True):
            page._delete_btn.click()
        self.app.processEvents()
        self.assertEqual(page._list.count(), 0)
        self.assertIs(page._editor_stack.currentWidget(), page._empty_state)
        self.assertEqual(page._empty_title.text(), "No notes yet")
        self.assertEqual(page._empty_action_btn.text(), "New note")
        self.assertEqual(self.stored_notes(), [])

    def test_search_highlights_matches_in_list_and_editor(self) -> None:
        page = self.open_notes()
        self.make_note(page, title="Shopping", body="Buy Apples and more apples")
        self.wait_saved(page)

        page._search.setText("apple")
        self.app.processEvents()
        marks = [(s.cursor.selectedText(), s.format.background().color().name()) for s in page._editor.extraSelections()]
        self.assertEqual([m[0] for m in marks], ["Apple", "apple"])
        self.assertTrue(all(m[1].lower() == "#ffd84d" for m in marks))
        snippet = page._list.itemWidget(page._list.item(0)).findChild(QLabel, "noteRowSnippet")
        self.assertIn("background-color:#FFD84D", snippet.text())
        self.assertEqual(page._editor.toPlainText(), "Buy Apples and more apples")  # display only
        self.assertNotIn("FFD84D", page._editor.toHtml().upper())

        page._search.setText("")
        self.app.processEvents()
        self.assertEqual(page._editor.extraSelections(), [])

    def test_rich_content_persists_and_reloads_after_reopen(self) -> None:
        page = self.open_notes()
        body = "Title line\nBody with highlight\nTodo item\nBullet line"
        self.make_note(page, title="Rich note", body=body)

        self.select_block(page._editor, "Title line")
        page._heading_combo.setCurrentIndex(page._heading_combo.findData(1))
        self.select_text(page._editor, "highlight")
        for button in (page._bold_btn, page._italic_btn, page._underline_btn, page._strike_btn, page._highlight_btn):
            button.click()
        self.select_block(page._editor, "Todo item")
        page._check_btn.click()
        self.select_block(page._editor, "Bullet line")
        page._bullet_btn.click()
        expected = "Title line\nBody with highlight\n☐ Todo item\nBullet line"
        self.assertEqual(page._editor.toPlainText(), expected)
        self.wait_saved(page)

        self.window.close()
        self.app.processEvents()

        second = MainWindow(notes_db_path=self.db_path)
        try:
            second.resize(1240, 820)
            second.show()
            second.open_project("notes")
            self.app.processEvents()
            reopened = second._stack.currentWidget()
            self.assertIsInstance(reopened, NotesPage)
            self.assertEqual(reopened._title_edit.text(), "Rich note")
            self.assertEqual(reopened._editor.toPlainText(), expected)
            self.assertFalse(reopened._dirty)
            self.assertFalse(reopened._undo_btn.isEnabled())

            editor = reopened._editor
            first = editor.document().firstBlock()
            self.assertEqual(first.text(), "Title line")
            self.assertEqual(first.blockFormat().headingLevel(), 1)
            heading_fmt = fragment_format(editor, "Title line")
            self.assertEqual(heading_fmt.fontPointSize(), 20.0)
            self.assertEqual(heading_fmt.fontWeight(), QFont.Weight.Bold)

            fmt = fragment_format(editor, "highlight")
            self.assertGreaterEqual(fmt.fontWeight(), QFont.Weight.Bold)
            self.assertTrue(fmt.fontItalic() and fmt.fontUnderline() and fmt.fontStrikeOut())
            self.assertEqual(fmt.background().color().name(), "#fff1a8")

            bullet_block = editor.document().findBlock(editor.toPlainText().index("Bullet line"))
            self.assertEqual(bullet_block.textList().format().style(), QTextListFormat.Style.ListDisc)
            todo_block = editor.document().findBlock(editor.toPlainText().index("Todo item"))
            self.assertEqual(todo_block.text(), "☐ Todo item")
        finally:
            second.close()
            self.app.processEvents()

    def test_leaving_page_and_closing_window_flush_pending_edits(self) -> None:
        page = self.open_notes()
        self.make_note(page, title="Leaving", body="typed before leaving")
        self.assertTrue(page._dirty)

        page._back_btn.click()
        self.app.processEvents()
        self.assertIs(self.window._stack.currentWidget(), self.window._home)
        self.assertFalse(page._dirty)
        self.assertEqual(self.stored_notes()[0].body_text, "typed before leaving")

        self.window.open_project("notes")
        self.app.processEvents()
        self.assertEqual(page._title_edit.text(), "Leaving")
        page._editor.setPlainText("edited right before closing")
        self.assertTrue(page._dirty)
        self.window.close()
        self.app.processEvents()
        self.assertEqual(self.stored_notes()[0].body_text, "edited right before closing")

    def test_db_error_state_recovers_with_retry(self) -> None:
        blocker = self.base / "blocked"
        blocker.write_text("not a folder", encoding="utf-8")
        broken_path = blocker / "notes.db"
        broken = MainWindow(notes_db_path=broken_path)
        try:
            broken.show()
            broken.open_project("notes")
            self.app.processEvents()
            page = broken._stack.currentWidget()
            self.assertIsInstance(page, NotesPage)
            self.assertIs(page._editor_stack.currentWidget(), page._db_error_state)
            self.assertFalse(page._new_btn.isEnabled())
            self.assertFalse(page._search.isEnabled())
            self.assertIn(str(broken_path), page._db_error_detail.text())

            blocker.unlink()
            page._retry_btn.click()
            self.app.processEvents()
            self.assertIs(page._editor_stack.currentWidget(), page._empty_state)
            self.assertTrue(page._new_btn.isEnabled())

            self.make_note(page, title="Recovered", body="it works")
            self.wait_saved(page)
            store = NotesStore(broken_path)
            try:
                self.assertEqual([note.title for note in store.list_notes()], ["Recovered"])
            finally:
                store.close()
        finally:
            broken.close()
            self.app.processEvents()

    def test_save_failure_keeps_edits_and_shows_banner(self) -> None:
        page = self.open_notes()
        self.make_note(page, title="Fragile", body="first version")
        self.wait_saved(page)

        with mock.patch.object(page._store, "update_note", side_effect=sqlite3.OperationalError("disk I/O error")):
            page._editor.setPlainText("changed text")
            self.assertTrue(
                wait_until(self.app, lambda: page._save_status.text() == "Couldn't save", timeout=3.0),
                "save failure was not reported",
            )
            self.assertFalse(page._error_banner.isHidden())
            self.assertIn("disk I/O error", page._error_banner.text())
            self.assertTrue(page._dirty)
            page._new_btn.click()
            self.app.processEvents()
            self.assertEqual(page._list.count(), 1)
            self.assertEqual(page._title_edit.text(), "Fragile")

        page._save_now()
        self.assertFalse(page._dirty)
        self.assertTrue(page._error_banner.isHidden())
        self.assertEqual(page._save_status.text(), "Saved")
        self.assertEqual(self.stored_notes()[0].body_text, "changed text")


if __name__ == "__main__":
    unittest.main()
