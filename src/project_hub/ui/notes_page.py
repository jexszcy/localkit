"""Notes page: a local-only rich-text editor backed by SQLite."""

from __future__ import annotations

import html
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QShortcut,
    QTextBlock,
    QTextCharFormat,
    QTextCursor,
    QTextListFormat,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core.notes_store import UNTITLED, Note, NotesStore, default_db_path
from .widgets import (
    page_icon,
    label,
    project_bar,
)
from .motion import AnimatedButton, AnimatedStack

CHECK_OPEN = "☐"
CHECK_DONE = "☑"
_CHECK_MARKS = (CHECK_OPEN, CHECK_DONE)
_CHECK_PREFIXES = (CHECK_OPEN + " ", CHECK_DONE + " ")
_HIGHLIGHT = "#FFF1A8"
_SEARCH_HIGHLIGHT = "#FFD84D"
_BODY_PT = 11.0
_HEADING_PT = {1: 20.0, 2: 16.0}
_AUTOSAVE_MS = 700
_EMPTY_TEXT_WIDTH = 390
_SORT_ROLE = Qt.ItemDataRole.UserRole


def _set_wrapped_text(widget: QLabel, text: str) -> None:
    # QLabel word wrap under a centered box layout can under-measure its height; pin it.
    widget.setText(text)
    widget.setMinimumHeight(widget.heightForWidth(_EMPTY_TEXT_WIDTH))


class ChecklistTextEdit(QTextEdit):
    """Rich-text body with clickable checklist glyphs and Enter continuation."""

    format_shortcut = Signal(str)

    def checklist_block_at(self, pos: QPoint) -> QTextBlock | None:
        cursor = self.cursorForPosition(pos)
        block = cursor.block()
        if not block.text().startswith(_CHECK_MARKS):
            return None
        left = self.cursorRect(QTextCursor(block)).left()
        after = QTextCursor(block)
        after.setPosition(block.position() + 1)
        right = self.cursorRect(after).left()
        if left - 2 <= pos.x() <= right + 4:
            return block
        return None

    def toggle_checklist_block(self, block: QTextBlock) -> None:
        text = block.text()
        if not text.startswith(_CHECK_MARKS):
            return
        replacement = CHECK_DONE if text[0] == CHECK_OPEN else CHECK_OPEN
        cursor = QTextCursor(block)
        cursor.setPosition(block.position())
        cursor.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(replacement)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            block = self.checklist_block_at(event.position().toPoint())
            if block is not None:
                self.toggle_checklist_block(block)
                event.accept()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            shortcut = {
                Qt.Key.Key_B: "bold",
                Qt.Key.Key_I: "italic",
                Qt.Key.Key_U: "underline",
            }.get(event.key())
            if shortcut is not None:
                self.format_shortcut.emit(shortcut)
                event.accept()
                return
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
        ):
            cursor = self.textCursor()
            text = cursor.block().text()
            if text.startswith(_CHECK_PREFIXES) and not cursor.hasSelection():
                if text.strip() in _CHECK_MARKS:
                    # Enter on an empty checklist item leaves the checklist.
                    cursor.beginEditBlock()
                    cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                    cursor.removeSelectedText()
                    cursor.endEditBlock()
                    self.setTextCursor(cursor)
                else:
                    if cursor.positionInBlock() < 2:
                        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                    cursor.beginEditBlock()
                    cursor.insertBlock()
                    cursor.insertText(CHECK_OPEN + " ", QTextCharFormat())
                    cursor.endEditBlock()
                    self.setTextCursor(cursor)
                    self.ensureCursorVisible()
                event.accept()
                return
        super().keyPressEvent(event)


def _format_stamp(value: str) -> str:
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return ""
    today = datetime.now().date()
    if stamp.date() == today:
        return stamp.strftime("%H:%M")
    return stamp.strftime("%Y-%m-%d")


def _highlight_html(text: str, query: str) -> str:
    """Escape `text` and wrap case-insensitive matches of `query` in a highlight span."""
    query = query.strip()
    if not query:
        return html.escape(text)
    pieces = re.split(f"({re.escape(query)})", text, flags=re.IGNORECASE)
    return "".join(
        f'<span style="background-color:{_SEARCH_HIGHLIGHT}">{html.escape(piece)}</span>'
        if index % 2
        else html.escape(piece)
        for index, piece in enumerate(pieces)
    )


def _make_row(note: Note, query: str = "") -> QWidget:
    row = QWidget()
    row.setObjectName("noteRow")
    row.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    layout = QVBoxLayout(row)
    layout.setContentsMargins(12, 8, 10, 8)
    layout.setSpacing(2)

    top = QHBoxLayout()
    top.setContentsMargins(0, 0, 0, 0)
    top.setSpacing(6)
    title = QLabel(_highlight_html(note.display_title, query) if query.strip() else note.display_title)
    title.setObjectName("noteRowTitle")
    if query.strip():
        title.setTextFormat(Qt.TextFormat.RichText)
    title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    top.addWidget(title, 1)
    stamp = QLabel(_format_stamp(note.updated_at))
    stamp.setObjectName("noteRowDate")
    top.addWidget(stamp, 0, Qt.AlignmentFlag.AlignTop)
    layout.addLayout(top)

    snippet_text = note.snippet or "Empty note"
    snippet = QLabel()
    snippet.setObjectName("noteRowSnippet")
    snippet.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    elided = snippet.fontMetrics().elidedText(snippet_text, Qt.TextElideMode.ElideRight, 246)
    if query.strip():
        snippet.setTextFormat(Qt.TextFormat.RichText)
        snippet.setText(_highlight_html(elided, query))
    else:
        snippet.setText(elided)
    layout.addWidget(snippet)
    return row


class NotesPage(QWidget):
    back_requested = Signal()

    def __init__(self, db_path: Path | str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("notesPage")
        self._db_path = Path(db_path) if db_path is not None else default_db_path()
        self._store: NotesStore | None = None
        self._current_id: int | None = None
        self._dirty = False
        self._loading = False
        self._loading_list = False
        self._syncing_toolbar = False

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(_AUTOSAVE_MS)
        self._save_timer.timeout.connect(self._flush_save)

        self._build_ui()
        if self._open_store():
            self._rebuild_list(keep_current=False)
        QShortcut(QKeySequence("Ctrl+F"), self, lambda: self._search.setFocus())
        leave = QShortcut(QKeySequence("Esc"), self._editor, self._list.setFocus)
        leave.setContext(Qt.ShortcutContext.WidgetShortcut)

    # ------------------------------------------------------------------ UI setup

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        bar, self._back_btn = project_bar("Rich Notes", self._go_back, icon="notes.png")
        outer.addWidget(bar)

        body = QVBoxLayout()
        body.setContentsMargins(26, 18, 26, 20)
        body.setSpacing(0)
        outer.addLayout(body, 1)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(14)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_sidebar())
        splitter.addWidget(self._build_editor_area())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([330, 880])
        body.addWidget(splitter, 1)

    def _build_sidebar(self) -> QFrame:
        left = QFrame()
        left.setObjectName("card")
        left.setMinimumWidth(290)
        left.setMaximumWidth(430)
        layout = QVBoxLayout(left)
        layout.setContentsMargins(16, 15, 16, 16)
        layout.setSpacing(10)

        head = QHBoxLayout()
        head.setContentsMargins(2, 0, 2, 0)
        head.setSpacing(8)
        head.addWidget(label("All notes", "panelTitle"))
        head.addStretch(1)
        self._count_pill = QLabel("0")
        self._count_pill.setObjectName("countPill")
        head.addWidget(self._count_pill)
        layout.addLayout(head)

        self._new_btn = AnimatedButton("New note")
        self._new_btn.setProperty("role", "primary")
        self._new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_btn.setToolTip("Create a new note (Ctrl+N)")
        self._new_btn.clicked.connect(self._new_note)
        layout.addWidget(self._new_btn)

        self._search = QLineEdit()
        self._search.setObjectName("noteSearch")
        self._search.setPlaceholderText("Search notes…")
        self._search.setClearButtonEnabled(True)
        self._search.setAccessibleName("Search notes")
        self._search.textChanged.connect(self._search_changed)
        layout.addWidget(self._search)

        self._list_stack = AnimatedStack()
        self._list = QListWidget()
        self._list.setObjectName("notesList")
        self._list.setAccessibleName("Notes")
        self._list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setUniformItemSizes(True)
        self._list.currentItemChanged.connect(self._selection_changed)
        self._list_stack.addWidget(self._list)

        self._list_empty_holder = QWidget()
        empty_layout = QVBoxLayout(self._list_empty_holder)
        empty_layout.setContentsMargins(10, 22, 10, 10)
        self._list_empty = label("", "muted", wrap=True)
        self._list_empty.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        empty_layout.addWidget(self._list_empty)
        empty_layout.addStretch(1)
        self._list_stack.addWidget(self._list_empty_holder)
        layout.addWidget(self._list_stack, 1)
        return left

    def _build_editor_area(self) -> QStackedWidget:
        self._editor_stack = AnimatedStack()

        # --- Editor card
        card = QFrame()
        card.setObjectName("card")
        card.setMinimumWidth(470)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 18, 24, 14)
        card_layout.setSpacing(8)

        self._error_banner = label("", "error", wrap=True)
        self._error_banner.hide()
        card_layout.addWidget(self._error_banner)

        self._title_edit = QLineEdit()
        self._title_edit.setObjectName("noteTitle")
        self._title_edit.setPlaceholderText("Note title")
        self._title_edit.setAccessibleName("Note title")
        self._title_edit.setMaxLength(200)
        self._title_edit.textChanged.connect(self._title_changed)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)
        title_row.addWidget(self._title_edit, 1)
        self._delete_btn = AnimatedButton("Delete")
        self._delete_btn.setProperty("role", "danger")
        self._delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delete_btn.setToolTip("Delete this note (asks first)")
        self._delete_btn.clicked.connect(self._delete_note)
        title_row.addWidget(self._delete_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        card_layout.addLayout(title_row)

        self._editor = ChecklistTextEdit()
        self._editor.setObjectName("noteBody")
        self._editor.setAccessibleName("Note text")
        self._editor.setAcceptRichText(True)
        self._editor.setPlaceholderText("Start writing…")
        self._editor.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._editor.setMinimumHeight(160)
        self._editor.document().setDefaultFont(QFont("Segoe UI", int(_BODY_PT)))
        self._editor.textChanged.connect(self._body_changed)
        self._editor.currentCharFormatChanged.connect(self._sync_toolbar)
        self._editor.cursorPositionChanged.connect(self._sync_toolbar)
        self._editor.format_shortcut.connect(self._format_shortcut)

        card_layout.addWidget(self._build_format_bar())
        self._editor.undoAvailable.connect(self._undo_btn.setEnabled)
        self._editor.redoAvailable.connect(self._redo_btn.setEnabled)
        card_layout.addWidget(self._editor, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(2, 2, 2, 0)
        footer.setSpacing(10)
        self._counts_label = label("0 words · 0 characters", "hint")
        footer.addWidget(self._counts_label)
        footer.addStretch(1)
        self._save_status = label("", "hint")
        self._save_status.setToolTip("Notes are saved only to a local SQLite database on this PC.")
        footer.addWidget(self._save_status)
        card_layout.addLayout(footer)

        self._editor_card = card
        self._editor_stack.addWidget(card)
        self._editor_stack.addWidget(self._build_empty_state())
        self._editor_stack.addWidget(self._build_db_error_state())
        return self._editor_stack

    def _build_format_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("formatBar")
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(4)
        self._heading_combo = QComboBox()
        self._heading_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._heading_combo.addItem("Normal text", 0)
        self._heading_combo.addItem("Heading 1", 1)
        self._heading_combo.addItem("Heading 2", 2)
        self._heading_combo.setAccessibleName("Text style")
        self._heading_combo.setToolTip("Paragraph style: normal text or a heading")
        self._heading_combo.setMinimumWidth(126)
        self._heading_combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._heading_combo.currentIndexChanged.connect(self._heading_changed)
        row1.addWidget(self._heading_combo)
        row1.addWidget(self._bar_divider())
        self._bold_btn = self._format_button("B", "Bold (Ctrl+B)", "Bold", fmt="bold")
        self._italic_btn = self._format_button("I", "Italic (Ctrl+I)", "Italic", fmt="italic")
        self._underline_btn = self._format_button("U", "Underline (Ctrl+U)", "Underline")
        self._strike_btn = self._format_button("S", "Strikethrough", "Strikethrough")
        for button in (self._bold_btn, self._italic_btn, self._underline_btn, self._strike_btn):
            row1.addWidget(button)
        row1.addWidget(self._bar_divider())
        self._highlight_btn = self._format_button("Highlight", "Highlight text", "Highlight")
        row1.addWidget(self._highlight_btn)
        row1.addStretch(1)
        self._undo_btn = self._format_button("Undo", "Undo (Ctrl+Z)", "Undo", checkable=False)
        self._undo_btn.clicked.connect(self._editor.undo)
        self._undo_btn.setEnabled(False)
        self._redo_btn = self._format_button("Redo", "Redo (Ctrl+Y)", "Redo", checkable=False)
        self._redo_btn.clicked.connect(self._editor.redo)
        self._redo_btn.setEnabled(False)
        row1.addWidget(self._undo_btn)
        row1.addWidget(self._redo_btn)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(4)
        self._bullet_btn = self._format_button("•  Bullet list", "Bulleted list", "Bulleted list")
        self._numbered_btn = self._format_button("1.  Numbered list", "Numbered list", "Numbered list")
        self._check_btn = self._format_button(
            "☐  Checklist",
            "Turn lines into a checklist. Click a box to tick it; Enter continues the list.",
            "Checklist",
        )
        row2.addWidget(self._bullet_btn)
        row2.addWidget(self._numbered_btn)
        row2.addWidget(self._check_btn)
        row2.addStretch(1)
        layout.addLayout(row2)

        self._bold_btn.clicked.connect(self._toggle_bold)
        self._italic_btn.clicked.connect(self._toggle_italic)
        self._underline_btn.clicked.connect(self._toggle_underline)
        self._strike_btn.clicked.connect(self._toggle_strike)
        self._highlight_btn.clicked.connect(self._toggle_highlight)
        self._bullet_btn.clicked.connect(self._toggle_bullets)
        self._numbered_btn.clicked.connect(self._toggle_numbered)
        self._check_btn.clicked.connect(self._toggle_checklist)
        return bar

    @staticmethod
    def _bar_divider() -> QFrame:
        divider = QFrame()
        divider.setObjectName("vDivider")
        divider.setFixedSize(1, 20)
        return divider

    def _format_button(
        self,
        text: str,
        tooltip: str,
        accessible_name: str,
        *,
        checkable: bool = True,
        fmt: str | None = None,
    ) -> QPushButton:
        button = AnimatedButton(text)
        button.setProperty("role", "format")
        if fmt:
            button.setProperty("fmt", fmt)
        button.setCheckable(checkable)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(tooltip)
        button.setAccessibleName(accessible_name)
        return button

    def _build_empty_state(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("emptyCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(0)
        layout.addStretch(1)
        badge = page_icon("notes.png", 56)
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(18)
        self._empty_title = label("", "emptyTitle")
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self._empty_title)
        layout.addSpacing(8)
        self._empty_body = label("", "emptyBody", wrap=True)
        self._empty_body.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._empty_body.setFixedWidth(_EMPTY_TEXT_WIDTH)
        layout.addWidget(self._empty_body, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(20)
        self._empty_action_btn = AnimatedButton("New note")
        self._empty_action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._empty_action_btn.setMinimumWidth(140)
        self._empty_action_btn.clicked.connect(self._empty_action)
        layout.addWidget(self._empty_action_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        self._empty_state = frame
        self._set_empty_copy(searching=False)
        return frame

    def _build_db_error_state(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("emptyCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(0)
        layout.addStretch(1)
        badge = QLabel("!")
        badge.setObjectName("plusBadge")
        badge.setFixedSize(72, 72)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(18)
        title = label("Couldn't open your notes", "emptyTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(title)
        layout.addSpacing(8)
        self._db_error_detail = label("", "muted", wrap=True)
        self._db_error_detail.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._db_error_detail.setFixedWidth(_EMPTY_TEXT_WIDTH)
        layout.addWidget(self._db_error_detail, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(20)
        self._retry_btn = AnimatedButton("Try again")
        self._retry_btn.setProperty("role", "primary")
        self._retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._retry_btn.setMinimumWidth(140)
        self._retry_btn.clicked.connect(self._retry_open)
        layout.addWidget(self._retry_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        self._db_error_state = frame
        return frame

    def _set_empty_copy(self, *, searching: bool) -> None:
        if searching:
            self._empty_title.setText("No notes match your search")
            _set_wrapped_text(
                self._empty_body,
                "Try another word, or clear the search to see all notes.",
            )
            self._empty_action_btn.setText("Clear search")
        else:
            self._empty_title.setText("No notes yet")
            _set_wrapped_text(
                self._empty_body,
                "Create a note for anything — meeting notes, to-dos, checklists, or a quick thought. "
                "Everything stays on this PC.",
            )
            self._empty_action_btn.setText("New note")

    # ------------------------------------------------------------- page lifecycle

    def prepare(self) -> None:
        """Called whenever the page is shown from the home menu."""
        if self._store is None:
            if self._open_store():
                self._rebuild_list(keep_current=False)
        if self._current_id is not None:
            self._editor.setFocus()
        elif self._new_btn.isEnabled():
            self._new_btn.setFocus()

    def cancel_work(self) -> None:
        """Flush pending edits when leaving the page."""
        self._flush_save()

    def shutdown(self) -> None:
        """Flush pending edits and close the database on application exit."""
        self._flush_save()
        self._save_timer.stop()
        if self._store is not None:
            try:
                self._store.close()
            except sqlite3.Error:
                pass
            self._store = None

    def _go_back(self) -> None:
        if not self._flush_save():
            return
        self.back_requested.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_S:
                self._save_now()
                event.accept()
                return
            if event.key() == Qt.Key.Key_N:
                self._new_note()
                event.accept()
                return
        super().keyPressEvent(event)

    # ---------------------------------------------------------------- store/state

    def _open_store(self) -> bool:
        if self._store is not None:
            try:
                self._store.close()
            except sqlite3.Error:
                pass
            self._store = None
        try:
            self._store = NotesStore(self._db_path)
        except (sqlite3.Error, OSError) as exc:
            self._store = None
            self._save_timer.stop()
            self._current_id = None
            self._dirty = False
            _set_wrapped_text(self._db_error_detail, f"ToolKits could not open:\n{self._db_path}\n\n{exc}")
            self._editor_stack.setCurrentWidget(self._db_error_state)
            self._new_btn.setEnabled(False)
            self._search.setEnabled(False)
            return False
        self._new_btn.setEnabled(True)
        self._search.setEnabled(True)
        return True

    def _retry_open(self) -> None:
        if self._open_store():
            self._rebuild_list(keep_current=False)

    def _show_error(self, message: str) -> None:
        self._error_banner.setText(message)
        self._error_banner.show()

    def _hide_error(self) -> None:
        self._error_banner.hide()
        self._error_banner.clear()

    # ------------------------------------------------------------------ note list

    def _rebuild_list(
        self,
        *,
        select_id: int | None = None,
        keep_current: bool = False,
        preferred_row: int | None = None,
    ) -> None:
        if self._store is None:
            return
        query = self._search.text()
        try:
            notes = self._store.list_notes(query)
        except sqlite3.Error as exc:
            self._show_error(f"Couldn't load notes: {exc}")
            return
        wanted = select_id if select_id is not None else (self._current_id if keep_current else None)
        selected_row = -1
        self._loading_list = True
        try:
            self._list.clear()
            for row, note in enumerate(notes):
                item = QListWidgetItem()
                item.setData(_SORT_ROLE, note.id)
                item.setData(Qt.ItemDataRole.AccessibleTextRole, note.title or "Untitled note")
                item.setSizeHint(QSize(0, 64))
                self._list.addItem(item)
                self._list.setItemWidget(item, _make_row(note, query))
                if note.id == wanted:
                    selected_row = row
            if notes and selected_row < 0:
                if preferred_row is not None:
                    selected_row = max(0, min(preferred_row, len(notes) - 1))
                else:
                    selected_row = 0
            if notes:
                self._list.setCurrentRow(selected_row)
                self._list_stack.setCurrentWidget(self._list)
            else:
                self._list.setCurrentItem(None)
                searching = bool(query.strip())
                self._list_empty.setText(
                    "No notes match your search."
                    if searching
                    else "No notes yet.\nClick New note to create your first one."
                )
                self._list_stack.setCurrentWidget(self._list_empty_holder)
        finally:
            self._loading_list = False

        self._count_pill.setText(str(len(notes)))
        self._count_pill.setToolTip(f"{len(notes)} note{'s' if len(notes) != 1 else ''} shown")
        if notes:
            chosen = notes[selected_row]
            if chosen.id != self._current_id or self._editor_stack.currentWidget() is not self._editor_card:
                self._activate_note(chosen.id)
        else:
            self._show_empty_state(searching=bool(query.strip()))

    def _update_row(self, note: Note) -> None:
        for row in range(self._list.count()):
            item = self._list.item(row)
            if item is not None and item.data(_SORT_ROLE) == note.id:
                self._list.setItemWidget(item, _make_row(note, self._search.text()))
                return

    def _apply_search_highlight(self, *, scroll: bool = False) -> None:
        """Mark every match of the search text in the open note (display only, never saved)."""
        query = self._search.text().strip()
        selections: list[QTextEdit.ExtraSelection] = []
        first: QTextCursor | None = None
        if query and self._current_id is not None:
            document = self._editor.document()
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(_SEARCH_HIGHLIGHT))
            found = document.find(query)
            while not found.isNull():
                selection = QTextEdit.ExtraSelection()
                selection.cursor = found
                selection.format = fmt
                selections.append(selection)
                if first is None:
                    first = QTextCursor(found)
                found = document.find(query, found)
        self._editor.setExtraSelections(selections)
        if scroll and first is not None:
            first.clearSelection()
            first.setPosition(selections[0].cursor.selectionStart())
            self._editor.setTextCursor(first)
            self._editor.ensureCursorVisible()

    def _search_changed(self, _text: str) -> None:
        if self._loading or self._store is None:
            return
        if self._current_id is not None and not self._flush_save():
            return
        self._rebuild_list(keep_current=True)
        self._apply_search_highlight(scroll=True)

    def _selection_changed(self, current: QListWidgetItem | None, previous: QListWidgetItem | None) -> None:
        if self._loading_list:
            return
        if self._current_id is not None and not self._flush_save():
            self._restore_selection(previous)
            return
        if current is None:
            return
        note_id = current.data(_SORT_ROLE)
        if isinstance(note_id, int) and note_id != self._current_id:
            self._activate_note(note_id)

    def _restore_selection(self, item: QListWidgetItem | None) -> None:
        self._loading_list = True
        try:
            if item is not None:
                self._list.setCurrentItem(item)
        finally:
            self._loading_list = False

    def _activate_note(self, note_id: int) -> None:
        if self._store is None:
            return
        try:
            note = self._store.get_note(note_id)
        except sqlite3.Error as exc:
            self._show_error(f"Couldn't open this note: {exc}")
            return
        if note is None:
            self._rebuild_list(keep_current=False)
            return
        self._load_editor(note)

    # ---------------------------------------------------------------- empty/error

    def _show_empty_state(self, *, searching: bool) -> None:
        self._save_timer.stop()
        self._loading = True
        try:
            self._current_id = None
            self._dirty = False
            self._title_edit.clear()
            self._editor.clear()
        finally:
            self._loading = False
        self._hide_error()
        self._set_empty_copy(searching=searching)
        self._editor_stack.setCurrentWidget(self._empty_state)
        self._sync_toolbar()
        self._update_counts()

    def _empty_action(self) -> None:
        if self._search.text():
            self._search.clear()
        else:
            self._new_note()

    # ------------------------------------------------------------- note actions

    def _new_note(self) -> None:
        if self._store is None:
            return
        if self._current_id is not None and not self._flush_save():
            return
        # Clicking New again on an untouched blank note should not pile up empty notes.
        if self._editor_stack.currentWidget() is self._editor_card and self._current_id is not None:
            if not self._title_edit.text().strip() and not self._editor.toPlainText().strip():
                self._title_edit.setFocus()
                self._title_edit.selectAll()
                return
        try:
            note = self._store.create_note()
        except sqlite3.Error as exc:
            self._show_error(f"Couldn't create a note: {exc}")
            return
        self._hide_error()
        if self._search.text():
            self._search.blockSignals(True)
            self._search.clear()
            self._search.blockSignals(False)
        self._rebuild_list(select_id=note.id, keep_current=False)
        self._title_edit.setFocus()

    def _delete_note(self) -> None:
        if self._store is None or self._current_id is None:
            return
        note_id = self._current_id
        title = self._title_edit.text().strip() or UNTITLED
        confirm = QMessageBox(self)
        confirm.setIcon(QMessageBox.Icon.Question)
        confirm.setWindowTitle("Delete note")
        confirm.setText(f'Delete "{title}"?')
        confirm.setInformativeText("This note will be removed from the database on this PC. It cannot be undone.")
        delete_button = confirm.addButton("Delete", QMessageBox.ButtonRole.AcceptRole)
        cancel_button = confirm.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        confirm.setDefaultButton(cancel_button)
        confirm.exec()
        if confirm.clickedButton() is not delete_button:
            return

        row = self._list.currentRow()
        self._save_timer.stop()
        self._dirty = False
        try:
            self._store.delete_note(note_id)
        except sqlite3.Error as exc:
            self._show_error(f"Couldn't delete this note: {exc}")
            return
        self._current_id = None
        self._hide_error()
        self._rebuild_list(keep_current=False, preferred_row=row)

    # -------------------------------------------------------------- editor load/save

    def _load_editor(self, note: Note) -> None:
        self._save_timer.stop()
        self._loading = True
        try:
            self._current_id = note.id
            self._title_edit.setText(note.title)
            if note.body_html:
                self._editor.setHtml(note.body_html)
                self._normalize_headings()
            else:
                self._editor.clear()
            cursor = self._editor.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            self._editor.setTextCursor(cursor)
            self._editor.document().clearUndoRedoStacks()
            self._dirty = False
        finally:
            self._loading = False
        self._apply_search_highlight(scroll=True)
        self._hide_error()
        self._editor_stack.setCurrentWidget(self._editor_card)
        self._save_status.setText("Saved")
        self._update_counts()
        self._sync_toolbar()

    def _normalize_headings(self) -> None:
        """Qt reloads <h1>/<h2> without their visual size; put it back without dirtying undo."""
        block = self._editor.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            if level in _HEADING_PT and block.length() > 1:
                cursor = QTextCursor(block)
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                fmt = QTextCharFormat()
                fmt.setFontPointSize(_HEADING_PT[level])
                fmt.setFontWeight(QFont.Weight.Bold)
                cursor.mergeCharFormat(fmt)
            block = block.next()

    def _title_changed(self, _text: str) -> None:
        if self._loading or self._current_id is None:
            return
        self._mark_dirty()

    def _body_changed(self) -> None:
        self._update_counts()
        if self._loading or self._current_id is None:
            return
        self._mark_dirty()

    def _mark_dirty(self) -> None:
        self._dirty = True
        self._save_status.setText("Saving…")
        self._save_timer.start()

    def _save_now(self) -> None:
        if self._flush_save() and self._current_id is not None:
            self._save_status.setText("Saved")

    def _flush_save(self) -> bool:
        self._save_timer.stop()
        if self._store is None:
            return False
        if self._current_id is None or not self._dirty:
            return True
        try:
            note = self._store.update_note(
                self._current_id,
                title=self._title_edit.text().strip(),
                body_html=self._editor.toHtml(),
                body_text=self._editor.toPlainText(),
            )
        except sqlite3.Error as exc:
            self._save_status.setText("Couldn't save")
            self._show_error(f"Couldn't save this note: {exc}")
            return False
        if note is None:
            self._save_status.setText("Couldn't save")
            self._show_error("This note no longer exists in the database.")
            return False
        self._dirty = False
        self._hide_error()
        self._save_status.setText("Saved")
        self._update_row(note)
        return True

    def _update_counts(self) -> None:
        text = self._editor.toPlainText()
        words = len(text.split())
        chars = len(text)
        self._counts_label.setText(
            f"{words} word{'s' if words != 1 else ''} · {chars} character{'s' if chars != 1 else ''}"
        )

    # ------------------------------------------------------------------ formatting

    def _format_shortcut(self, name: str) -> None:
        if name == "bold":
            self._toggle_bold()
        elif name == "italic":
            self._toggle_italic()
        elif name == "underline":
            self._toggle_underline()

    def _merge_char_format(self, fmt: QTextCharFormat) -> None:
        self._editor.mergeCurrentCharFormat(fmt)
        self._editor.setFocus()

    def _toggle_bold(self, _checked: bool = False) -> None:
        current = self._editor.currentCharFormat()
        fmt = QTextCharFormat()
        fmt.setFontWeight(
            QFont.Weight.Normal if current.fontWeight() >= QFont.Weight.Bold else QFont.Weight.Bold
        )
        self._merge_char_format(fmt)

    def _toggle_italic(self, _checked: bool = False) -> None:
        fmt = QTextCharFormat()
        fmt.setFontItalic(not self._editor.currentCharFormat().fontItalic())
        self._merge_char_format(fmt)

    def _toggle_underline(self, _checked: bool = False) -> None:
        fmt = QTextCharFormat()
        fmt.setFontUnderline(not self._editor.currentCharFormat().fontUnderline())
        self._merge_char_format(fmt)

    def _toggle_strike(self, _checked: bool = False) -> None:
        fmt = QTextCharFormat()
        fmt.setFontStrikeOut(not self._editor.currentCharFormat().fontStrikeOut())
        self._merge_char_format(fmt)

    def _toggle_highlight(self, _checked: bool = False) -> None:
        bg = self._editor.currentCharFormat().background()
        active = bg.style() != Qt.BrushStyle.NoBrush and bg.color().alpha() > 0
        fmt = QTextCharFormat()
        fmt.setBackground(QBrush(Qt.BrushStyle.NoBrush) if active else QColor(_HIGHLIGHT))
        self._merge_char_format(fmt)

    def _heading_changed(self, index: int) -> None:
        if self._syncing_toolbar:
            return
        level = self._heading_combo.itemData(index)
        if not isinstance(level, int):
            return
        self._apply_heading(level)
        self._editor.setFocus()

    def _apply_heading(self, level: int) -> None:
        doc = self._editor.document()
        cursor = self._editor.textCursor()
        first = doc.findBlock(cursor.selectionStart())
        last = doc.findBlock(cursor.selectionEnd())
        fmt = QTextCharFormat()
        if level > 0:
            fmt.setFontPointSize(_HEADING_PT.get(level, _BODY_PT))
            fmt.setFontWeight(QFont.Weight.Bold)
        else:
            fmt.setFontPointSize(_BODY_PT)
            fmt.setFontWeight(QFont.Weight.Normal)
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        try:
            block = first
            while block.isValid():
                block_cursor = QTextCursor(block)
                block_format = block_cursor.blockFormat()
                block_format.setHeadingLevel(level)
                block_cursor.setBlockFormat(block_format)
                block_cursor.movePosition(
                    QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor
                )
                block_cursor.mergeCharFormat(fmt)
                if block == last:
                    break
                block = block.next()
        finally:
            edit.endEditBlock()
        self._editor.mergeCurrentCharFormat(fmt)

    def _toggle_bullets(self, _checked: bool = False) -> None:
        self._toggle_list(QTextListFormat.Style.ListDisc)

    def _toggle_numbered(self, _checked: bool = False) -> None:
        self._toggle_list(QTextListFormat.Style.ListDecimal)

    def _toggle_list(self, style: QTextListFormat.Style) -> None:
        cursor = self._editor.textCursor()
        current = cursor.currentList()
        if current is not None and current.format().style() == style:
            self._remove_from_lists(cursor)
        else:
            cursor.beginEditBlock()
            cursor.createList(style)
            cursor.endEditBlock()
            self._editor.setTextCursor(cursor)
        self._editor.setFocus()

    def _remove_from_lists(self, cursor: QTextCursor) -> None:
        doc = self._editor.document()
        first = doc.findBlock(cursor.selectionStart())
        last = doc.findBlock(cursor.selectionEnd())
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        try:
            block = first
            while block.isValid():
                text_list = block.textList()
                if text_list is not None:
                    text_list.remove(block)
                    block_cursor = QTextCursor(block)
                    block_format = block_cursor.blockFormat()
                    block_format.setIndent(0)
                    block_cursor.setBlockFormat(block_format)
                if block == last:
                    break
                block = block.next()
        finally:
            edit.endEditBlock()

    def _toggle_checklist(self, _checked: bool = False) -> None:
        doc = self._editor.document()
        cursor = self._editor.textCursor()
        first = doc.findBlock(cursor.selectionStart())
        last = doc.findBlock(cursor.selectionEnd())
        blocks = []
        block = first
        while block.isValid():
            blocks.append(block)
            if block == last:
                break
            block = block.next()
        all_marked = all(item.text().startswith(_CHECK_MARKS) for item in blocks)
        new_cursor_pos: int | None = None
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        try:
            for item in blocks:
                text = item.text()
                if all_marked:
                    remove = 2 if text[1:2] == " " else 1
                    block_cursor = QTextCursor(item)
                    block_cursor.setPosition(item.position())
                    block_cursor.movePosition(
                        QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, remove
                    )
                    block_cursor.removeSelectedText()
                elif not text.startswith(_CHECK_MARKS):
                    block_cursor = QTextCursor(item)
                    block_cursor.setPosition(item.position())
                    block_cursor.insertText(CHECK_OPEN + " ", QTextCharFormat())
                    if item == last and not text:
                        new_cursor_pos = item.position() + 2
        finally:
            edit.endEditBlock()
        if new_cursor_pos is not None:
            cursor = self._editor.textCursor()
            cursor.setPosition(new_cursor_pos)
            self._editor.setTextCursor(cursor)
        self._editor.setFocus()

    def _sync_toolbar(self, *_args: object) -> None:
        self._syncing_toolbar = True
        try:
            fmt = self._editor.currentCharFormat()
            self._bold_btn.setChecked(fmt.fontWeight() >= QFont.Weight.Bold)
            self._italic_btn.setChecked(fmt.fontItalic())
            self._underline_btn.setChecked(fmt.fontUnderline())
            self._strike_btn.setChecked(fmt.fontStrikeOut())
            bg = fmt.background()
            self._highlight_btn.setChecked(bg.style() != Qt.BrushStyle.NoBrush and bg.color().alpha() > 0)
            cursor = self._editor.textCursor()
            block = cursor.block()
            level = block.blockFormat().headingLevel()
            index = self._heading_combo.findData(level)
            self._heading_combo.setCurrentIndex(index if index >= 0 else 0)
            current_list = cursor.currentList()
            style = current_list.format().style() if current_list is not None else None
            self._bullet_btn.setChecked(style == QTextListFormat.Style.ListDisc)
            self._numbered_btn.setChecked(style == QTextListFormat.Style.ListDecimal)
            self._check_btn.setChecked(block.text().startswith(_CHECK_MARKS))
        finally:
            self._syncing_toolbar = False
