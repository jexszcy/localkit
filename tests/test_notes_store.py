"""Notes SQLite store tests: CRUD, ordering, search escaping, persistence."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_hub.core.notes_store import UNTITLED, NotesStore, default_db_path


class NotesStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        self.path = self.base / "notes" / "notes.db"
        self.store = NotesStore(self.path)

    def tearDown(self) -> None:
        self.store.close()
        self._temp.cleanup()

    def test_create_get_update_delete(self) -> None:
        note = self.store.create_note()
        self.assertEqual(note.display_title, UNTITLED)
        self.assertEqual(note.snippet, "")
        self.assertEqual(self.store.get_note(note.id), note)
        self.assertTrue(self.path.is_file())

        updated = self.store.update_note(
            note.id,
            title="  Groceries  ",
            body_html="<p>☐ Milk</p>",
            body_text="☐ Milk\n☑ Eggs",
        )
        self.assertIsNotNone(updated)
        self.assertEqual(updated.title, "  Groceries  ")
        self.assertEqual(updated.display_title, "Groceries")
        self.assertEqual(updated.snippet, "☐ Milk ☑ Eggs")
        self.assertEqual(updated.created_at, note.created_at)
        self.assertNotEqual(updated.updated_at, note.updated_at)
        self.assertEqual(self.store.get_note(note.id), updated)

        self.assertTrue(self.store.delete_note(note.id))
        self.assertIsNone(self.store.get_note(note.id))
        self.assertFalse(self.store.delete_note(note.id))

    def test_update_missing_note_returns_none(self) -> None:
        self.assertIsNone(self.store.update_note(999, title="x", body_html="", body_text=""))

    def test_list_is_newest_updated_first(self) -> None:
        first = self.store.create_note(title="First")
        second = self.store.create_note(title="Second")
        self.assertEqual([note.id for note in self.store.list_notes()], [second.id, first.id])
        self.store.update_note(first.id, title="First edited", body_html="<p>x</p>", body_text="x")
        listed = self.store.list_notes()
        self.assertEqual([note.id for note in listed], [first.id, second.id])
        self.assertEqual(listed[0].title, "First edited")

    def test_search_title_and_body_with_escaped_wildcards(self) -> None:
        percent = self.store.create_note(title="100% done", body_text="plain")
        self.store.create_note(title="1000 done", body_text="plain")
        score = self.store.create_note(title="underscore", body_text="milk_eggs")
        self.store.create_note(title="other", body_text="milkXeggs and more")
        self.store.create_note(title="Monthly plan", body_text="call mom")

        self.assertEqual([n.id for n in self.store.list_notes("100%")], [percent.id])
        self.assertEqual([n.id for n in self.store.list_notes("_")], [score.id])
        self.assertEqual([n.id for n in self.store.list_notes("MILK_EGGS")], [score.id])
        self.assertEqual([n.id for n in self.store.list_notes("mom")], [self.store.list_notes("monthly")[0].id])
        self.assertEqual(len(self.store.list_notes("   ")), 5)
        self.assertEqual(self.store.list_notes("no such text"), [])

    def test_snippet_and_title_normalization(self) -> None:
        long_text = " ".join(f"word{i}" for i in range(40))
        note = self.store.create_note(title="  My \n  note  ", body_text=long_text)
        self.assertEqual(note.display_title, "My note")
        self.assertEqual(len(note.snippet), 91)
        self.assertTrue(note.snippet.endswith("…"))

    def test_persists_across_reopen_and_close_blocks_further_calls(self) -> None:
        note = self.store.create_note(title="Keep me", body_html="<h1>Hi</h1>", body_text="Hi")
        self.store.close()
        reopened = NotesStore(self.path)
        try:
            loaded = reopened.get_note(note.id)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.title, "Keep me")
            self.assertEqual(loaded.body_html, "<h1>Hi</h1>")
        finally:
            reopened.close()
        with self.assertRaises(sqlite3.ProgrammingError):
            self.store.create_note(title="after close")

    def test_default_db_path_uses_local_app_data(self) -> None:
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.base)}):
            self.assertEqual(default_db_path(), self.base / "ProjectHub" / "notes.db")
        env = {key: value for key, value in os.environ.items() if key != "LOCALAPPDATA"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(default_db_path(), Path.home() / ".local" / "share" / "ProjectHub" / "notes.db")


if __name__ == "__main__":
    unittest.main()
