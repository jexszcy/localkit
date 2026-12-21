"""SQLite storage for the local Notes project (stdlib sqlite3 only, no network)."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

UNTITLED = "Untitled note"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    body_html TEXT NOT NULL DEFAULT '',
    body_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_updated ON notes (updated_at DESC, id DESC);
"""


@dataclass(frozen=True)
class Note:
    id: int
    title: str
    body_html: str
    body_text: str
    created_at: str
    updated_at: str

    @property
    def display_title(self) -> str:
        cleaned = " ".join(self.title.split())
        return cleaned or UNTITLED

    @property
    def snippet(self) -> str:
        text = " ".join(self.body_text.split())
        return text[:90] + ("…" if len(text) > 90 else "")


def default_db_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "ProjectHub" / "notes.db"
    return Path.home() / ".local" / "share" / "ProjectHub" / "notes.db"


def _now() -> str:
    return datetime.now().isoformat(timespec="microseconds")


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class NotesStore:
    """One local SQLite file holding all notes. All SQL uses bound parameters."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = sqlite3.connect(str(self.path))
        self._conn.row_factory = sqlite3.Row
        try:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()
        except sqlite3.Error:
            self._conn.close()
            self._conn = None
            raise

    def _connection(self) -> sqlite3.Connection:
        if self._conn is None:
            raise sqlite3.ProgrammingError("Notes database is closed")
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    @staticmethod
    def _row_to_note(row: sqlite3.Row) -> Note:
        return Note(
            id=int(row["id"]),
            title=row["title"],
            body_html=row["body_html"],
            body_text=row["body_text"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_notes(self, query: str = "") -> list[Note]:
        conn = self._connection()
        needle = query.strip()
        if needle:
            pattern = f"%{_escape_like(needle)}%"
            rows = conn.execute(
                "SELECT * FROM notes WHERE title LIKE ? ESCAPE '\\' OR body_text LIKE ? ESCAPE '\\' "
                "ORDER BY updated_at DESC, id DESC",
                (pattern, pattern),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM notes ORDER BY updated_at DESC, id DESC").fetchall()
        return [self._row_to_note(row) for row in rows]

    def get_note(self, note_id: int) -> Note | None:
        row = self._connection().execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return self._row_to_note(row) if row is not None else None

    def create_note(self, title: str = "", body_html: str = "", body_text: str = "") -> Note:
        conn = self._connection()
        now = _now()
        with conn:
            cursor = conn.execute(
                "INSERT INTO notes (title, body_html, body_text, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (title, body_html, body_text, now, now),
            )
        note = self.get_note(int(cursor.lastrowid))
        if note is None:
            raise sqlite3.DatabaseError("The new note could not be read back.")
        return note

    def update_note(self, note_id: int, *, title: str, body_html: str, body_text: str) -> Note | None:
        conn = self._connection()
        with conn:
            conn.execute(
                "UPDATE notes SET title = ?, body_html = ?, body_text = ?, updated_at = ? WHERE id = ?",
                (title, body_html, body_text, _now(), note_id),
            )
        return self.get_note(note_id)

    def delete_note(self, note_id: int) -> bool:
        conn = self._connection()
        with conn:
            cursor = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        return cursor.rowcount > 0
