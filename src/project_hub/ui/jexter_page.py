"""BIT page: model-free local commands plus optional local voice and brain."""

from __future__ import annotations

import html
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QObject,
    QRunnable,
    QStandardPaths,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core import jexter_downloads as downloads
from ..core.filekinds import format_size
from ..core.jexter import (
    Command,
    CommandResult,
    JexterError,
    confirmation_for,
    depends_on_previous,
    execute_command,
    known_open_target,
    normalize_voice_text,
    parse_command,
    parse_plan,
    previous_apps,
    record_opened,
)
from ..core import jexter_machine, jexter_vocab
from ..core.jexter_context import Conversation
from ..core.jexter_control import installed_apps
from ..core.jexter_brain import BrainCancelled, BrainResult, interpret
from ..core.jexter_voice import (
    Recorder,
    SilentRecording,
    VoiceError,
    check_microphone,
    transcribe,
)
from .file_browser import FileBrowser
from .widgets import label, offline_pill, page_icon, top_bar
from .motion import AnimatedButton, AnimatedStack

_USER_COLOR = "#171A33"
_OK_COLOR = "#14703F"
_ERROR_COLOR = "#B42318"
_MUTED_COLOR = "#4F5478"
_MIC_TEST_TICKS = 50  # 50 x 50 ms = 2.5 seconds
_CHAT_RE = re.compile(
    r"^(?:hi|hello|hey(?:\s+there)?|good\s+(?:morning|afternoon|evening|day)|greetings|howdy|yo"
    r"|how\s+are\s+you|how'?s\s+it\s+going|how\s+is\s+it\s+going|what'?s\s+up"
    r"|thanks|thank\s+you|thx|bye|good\s?bye|see\s+you(?:\s+later)?|good\s+night)\b",
    re.IGNORECASE,
)


def _set_tone(widget: QWidget, text: str, color: str | None) -> None:
    widget.setText(text)
    widget.setStyleSheet(f"color: {color};" if color else "")


class _DownloadSignals(QObject):
    progress = Signal(int)
    done = Signal(bool, str)


class _DownloadTask(QRunnable):
    def __init__(self, action, cancelled, signals: _DownloadSignals) -> None:
        super().__init__()
        self._action = action
        self._cancelled = cancelled
        self.signals = signals

    def run(self) -> None:
        try:
            message = self._action(
                lambda received, total: self.signals.progress.emit(
                    int(received * 100 / max(total, 1))
                ),
                self._cancelled,
            )
        except downloads.DownloadCancelled:
            self.signals.done.emit(False, "Cancelled.")
        except Exception as exc:  # worker boundary: report instead of crashing the app
            self.signals.done.emit(False, str(exc) or "The download failed.")
        else:
            self.signals.done.emit(True, message)


class _VoiceSignals(QObject):
    done = Signal(str)
    failed = Signal(str)


class _TranscribeTask(QRunnable):
    def __init__(self, wav: Path, signals: _VoiceSignals) -> None:
        super().__init__()
        self._wav = wav
        self.signals = signals

    def run(self) -> None:
        try:
            try:
                names = jexter_vocab.vocabulary()
                aliases = jexter_machine.load_aliases()
                hint = jexter_vocab.prompt_hint(
                    names, previous_apps(downloads.data_dir()), list(installed_apps())
                )
            except Exception:  # personal vocabulary is a bonus; plain transcription still works
                names, aliases, hint = [], {}, ""
            text = transcribe(self._wav, hint=hint)
            if names or aliases:
                text = jexter_vocab.correct(text, names, aliases)
        except Exception as exc:  # worker boundary
            self.signals.failed.emit(str(exc) or "Transcription failed.")
        else:
            self.signals.done.emit(text)
        finally:
            try:
                self._wav.unlink()
            except OSError:
                pass


class _BrainSignals(QObject):
    done = Signal(int, object)
    failed = Signal(int, str)
    cancelled = Signal(int)


class _BrainTask(QRunnable):
    def __init__(
        self,
        generation: int,
        text: str,
        cancelled: threading.Event,
        signals: _BrainSignals,
        history: list[tuple[str, str]] | None = None,
    ) -> None:
        super().__init__()
        self._generation = generation
        self._history = history or []
        self._text = text
        self._cancelled = cancelled
        self.signals = signals

    def run(self) -> None:
        try:
            result = interpret(
                self._text, cancelled=self._cancelled.is_set, history=self._history
            )
        except BrainCancelled:
            self.signals.cancelled.emit(self._generation)
        except Exception as exc:  # worker boundary
            self.signals.failed.emit(
                self._generation, str(exc) or "The local brain couldn't answer."
            )
        else:
            self.signals.done.emit(self._generation, result)


class JexterPage(QWidget):
    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("jexterPage")
        self._browsing = False
        self._downloading = False
        self._cancel_requested = False
        self._recording = False
        self._recorder: Recorder | None = None
        self._space_held = False
        self._transcribing = False
        self._thinking = False
        self._convo = Conversation()
        self._brain_generation = 0
        self._brain_cancel: threading.Event | None = None
        self._mic_testing = False
        self._mic_recorder: Recorder | None = None
        self._mic_ticks = 0
        self._shutting_down = False
        self._rows: dict[str, dict[str, QWidget]] = {}
        self._brain_rows: dict[str, dict[str, QWidget]] = {}
        self._download_signals = _DownloadSignals(self)
        self._download_signals.progress.connect(self._download_progress)
        self._download_signals.done.connect(self._download_finished)
        self._voice_signals = _VoiceSignals(self)
        self._voice_signals.done.connect(self._transcribed)
        self._voice_signals.failed.connect(self._transcribe_failed)
        self._brain_signals = _BrainSignals(self)
        self._brain_signals.done.connect(self._brain_replied)
        self._brain_signals.failed.connect(self._brain_failed)
        self._brain_signals.cancelled.connect(self._brain_cancelled)
        self._build_ui()
        self._level_timer = QTimer(self)
        self._level_timer.setInterval(60)
        self._level_timer.timeout.connect(self._update_level)
        self._mic_timer = QTimer(self)
        self._mic_timer.setInterval(50)
        self._mic_timer.timeout.connect(self._mic_test_tick)
        self._show_welcome()
        self._refresh_setup()
        self._app = QApplication.instance()
        if self._app is not None:
            self._app.installEventFilter(self)

    # ------------------------------------------------------------------ UI setup

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        bar, bar_layout = top_bar()
        bar_layout.setContentsMargins(24, 11, 24, 11)
        bar_layout.setSpacing(12)
        self._back_btn = AnimatedButton("←  All projects")
        self._back_btn.setProperty("role", "ghost")
        self._back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back_btn.setToolTip("Back to the project menu")
        self._back_btn.clicked.connect(self.back_requested.emit)
        bar_layout.addWidget(self._back_btn)
        divider = QFrame()
        divider.setObjectName("vDivider")
        divider.setFixedSize(1, 22)
        bar_layout.addWidget(divider)
        bar_layout.addWidget(page_icon("bit.png"))
        bar_layout.addWidget(label("Local AI Assistant BIT", "pageTitle"))
        proto = QLabel("PROTOTYPE")
        proto.setObjectName("protoPill")
        bar_layout.addWidget(proto)
        bar_layout.addStretch(1)
        bar_layout.addWidget(offline_pill())
        outer.addWidget(bar)

        body = QVBoxLayout()
        body.setContentsMargins(26, 18, 26, 20)
        body.setSpacing(14)
        outer.addLayout(body, 1)

        self._content_stack = AnimatedStack()
        self._main_state = self._build_main_state()
        self._setup_state = self._build_setup_state()
        self._browser = FileBrowser()
        self._browser.file_chosen.connect(self._file_chosen)
        self._browser.cancelled.connect(self._browse_cancelled)
        self._content_stack.addWidget(self._main_state)
        self._content_stack.addWidget(self._setup_state)
        self._content_stack.addWidget(self._browser)
        body.addWidget(self._content_stack, 1)

        open_shortcut = QShortcut(QKeySequence("Ctrl+O"), self)
        open_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        open_shortcut.activated.connect(self._browse_file)

    def _build_main_state(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        chat_card = QFrame()
        chat_card.setObjectName("card")
        chat_layout = QVBoxLayout(chat_card)
        chat_layout.setContentsMargins(24, 22, 24, 22)
        chat_layout.setSpacing(0)
        chat_layout.addWidget(label("BIT · LOCAL AI ASSISTANT · PROTOTYPE", "eyebrow"))
        chat_layout.addSpacing(8)
        self._proto_note = QFrame()
        self._proto_note.setObjectName("protoNote")
        note_layout = QVBoxLayout(self._proto_note)
        note_layout.setContentsMargins(12, 9, 12, 9)
        note_layout.addWidget(
            label(
                "Prototype: BIT is in an early stage, so some features are not available yet and it "
                "can only do a few things (open apps and files, switch or close windows, screenshots, "
                "lock PC, web search, and browser shortcuts). Things it doesn't understand are skipped.",
                None,
                wrap=True,
            )
        )
        chat_layout.addWidget(self._proto_note)
        chat_layout.addSpacing(10)
        chat_layout.addWidget(label("Tell me what to do", "emptyTitle"))
        chat_layout.addSpacing(6)
        chat_layout.addWidget(
            label(
                "Type a command and press Enter, or hold Space to talk once voice is set up. "
                "Basic commands work right here with no downloads; the optional local brain "
                "adds natural requests and short chat.",
                "emptyBody",
                wrap=True,
            )
        )
        chat_layout.addSpacing(14)

        self._log = QTextEdit()
        self._log.setObjectName("jexterLog")
        self._log.setReadOnly(True)
        self._log.setAccessibleName("BIT conversation")
        self._log.setMinimumHeight(220)
        chat_layout.addWidget(self._log, 1)
        chat_layout.addSpacing(12)

        input_row = QHBoxLayout()
        input_row.setContentsMargins(0, 0, 0, 0)
        input_row.setSpacing(8)
        self._input = QLineEdit()
        self._input.setObjectName("jexterInput")
        self._input.setAccessibleName("BIT command")
        self._input.setPlaceholderText("Type a command, e.g. open notepad")
        self._input.setMaxLength(400)
        self._input.returnPressed.connect(self._submit)
        input_row.addWidget(self._input, 1)
        self._run_btn = AnimatedButton("Run")
        self._run_btn.setProperty("role", "primary")
        self._run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._run_btn.setToolTip("Run this command")
        self._run_btn.clicked.connect(self._submit)
        input_row.addWidget(self._run_btn)
        chat_layout.addLayout(input_row)

        chat_layout.addSpacing(6)
        self._voice_status = label("", "hint", wrap=True)
        self._voice_status.setAccessibleName("Voice status")
        chat_layout.addWidget(self._voice_status)
        self._level_bar = QProgressBar()
        self._level_bar.setObjectName("micLevel")
        self._level_bar.setRange(0, 100)
        self._level_bar.setTextVisible(False)
        self._level_bar.setAccessibleName("Microphone input level")
        self._level_bar.hide()
        chat_layout.addSpacing(4)
        chat_layout.addWidget(self._level_bar)
        chat_layout.addSpacing(6)

        quick_row = QHBoxLayout()
        quick_row.setContentsMargins(0, 0, 0, 0)
        quick_row.setSpacing(6)
        for text, command in (
            ("Open Notepad", "open notepad"),
            ("List windows", "list windows"),
            ("Screenshot", "screenshot"),
            ("Help", "help"),
        ):
            button = AnimatedButton(text)
            button.setProperty("role", "small")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda _checked=False, value=command: self._run_text(value)
            )
            quick_row.addWidget(button)
        quick_row.addStretch(1)
        chat_layout.addLayout(quick_row)
        layout.addWidget(chat_card, 2)

        help_card = QFrame()
        help_card.setObjectName("card")
        help_card.setMinimumWidth(300)
        help_card.setMaximumWidth(370)
        help_layout = QVBoxLayout(help_card)
        help_layout.setContentsMargins(22, 20, 22, 20)
        help_layout.setSpacing(0)
        help_layout.addWidget(label("TRY SAYING", "eyebrow"))
        help_layout.addSpacing(10)

        examples = (
            ("Open apps", "open notepad  ·  open calculator\nopen chrome  ·  open settings"),
            ("Open files & folders", "open C:\\Users\\you\\Desktop\\report.pdf"),
            ("Windows", "list windows\nswitch to Notepad  ·  close Notepad"),
            ("Screen & PC", "screenshot  ·  lock pc"),
            (
                "Ask naturally (with local brain)",
                "open the calculator for me\nwhat can you do?  ·  thank you",
            ),
            ("Help", "help"),
        )
        for heading, text in examples:
            help_layout.addWidget(label(heading, "fieldLabel"))
            help_layout.addSpacing(3)
            help_layout.addWidget(label(text, "hint", wrap=True))
            help_layout.addSpacing(8)

        help_layout.addSpacing(2)
        self._browse_btn = AnimatedButton("Open a file…")
        self._browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._browse_btn.setToolTip("Browse this PC in the app and open a file (Ctrl+O)")
        self._browse_btn.clicked.connect(self._browse_file)
        help_layout.addWidget(self._browse_btn, 0, Qt.AlignmentFlag.AlignLeft)
        help_layout.addSpacing(6)
        self._setup_btn = AnimatedButton("BIT setup…")
        self._setup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._setup_btn.setToolTip(
            "Download the optional local voice and brain engines/models"
        )
        self._setup_btn.clicked.connect(self._open_setup)
        help_layout.addWidget(self._setup_btn, 0, Qt.AlignmentFlag.AlignLeft)
        help_layout.addSpacing(6)
        self._clear_btn = AnimatedButton("Clear conversation")
        self._clear_btn.setProperty("role", "small")
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn.setToolTip("Clear the conversation log and what BIT remembers of it")
        self._clear_btn.clicked.connect(self._clear_conversation)
        help_layout.addWidget(self._clear_btn, 0, Qt.AlignmentFlag.AlignLeft)
        help_layout.addStretch(1)
        layout.addWidget(help_card, 1)
        return page

    def _add_model_row(
        self,
        parent_layout: QVBoxLayout,
        rows: dict[str, dict[str, QWidget]],
        group: QButtonGroup,
        model,
        on_toggle,
        on_download,
    ) -> None:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        radio = QRadioButton()
        radio.setAccessibleName(f"Use {model.name}")
        radio.toggled.connect(
            lambda checked, item=model, callback=on_toggle: callback(item) if checked else None
        )
        group.addButton(radio)
        row.addWidget(radio)
        name = label(model.name, "fieldLabel")
        name.setMinimumWidth(112)
        row.addWidget(name)
        note = label(model.note, "hint")
        note.setMinimumWidth(180)
        row.addWidget(note)
        size = label(format_size(model.size), "hint")
        size.setMinimumWidth(70)
        row.addWidget(size)
        status = label("", "hint")
        status.setMinimumWidth(100)
        row.addWidget(status)
        row.addStretch(1)
        button = AnimatedButton("Download")
        button.setProperty("role", "small")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _checked=False, item=model: on_download(item))
        row.addWidget(button)
        parent_layout.addLayout(row)
        parent_layout.addSpacing(6)
        rows[model.id] = {
            "radio": radio,
            "status": status,
            "button": button,
            "size": size,
        }

    def _build_setup_state(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self._setup_back_btn = AnimatedButton("←  Back to commands")
        self._setup_back_btn.setProperty("role", "ghost")
        self._setup_back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._setup_back_btn.clicked.connect(self._close_setup)
        header.addWidget(self._setup_back_btn)
        header.addStretch(1)
        layout.addLayout(header)

        self._setup_scroll = QScrollArea()
        self._setup_scroll.setObjectName("jexterSetupScroll")
        self._setup_scroll.setWidgetResizable(True)
        self._setup_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._setup_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 8, 0)
        content_layout.setSpacing(0)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 22, 24, 22)
        card_layout.setSpacing(0)
        card_layout.addWidget(label("BIT SETUP", "eyebrow"))
        card_layout.addSpacing(8)
        card_layout.addWidget(label("Optional local voice & brain", "emptyTitle"))
        card_layout.addSpacing(6)
        card_layout.addWidget(
            label(
                "Both are optional one-time downloads. Voice lets you hold Space and talk; "
                "the local brain handles natural requests and short chat. After setup, "
                "everything runs on this PC and nothing is sent anywhere.",
                "emptyBody",
                wrap=True,
            )
        )
        card_layout.addSpacing(18)

        card_layout.addWidget(label("VOICE INPUT", "eyebrow"))
        card_layout.addSpacing(4)
        card_layout.addWidget(
            label(
                "Hold Space anywhere on BIT to record; release to transcribe. "
                "Windows shared mode lets other apps such as Discord use the mic at the same time.",
                "hint",
                wrap=True,
            )
        )
        card_layout.addSpacing(12)
        card_layout.addWidget(label("Speech engine", "fieldLabel"))
        card_layout.addSpacing(4)
        self._engine_status = label("", "hint", wrap=True)
        card_layout.addWidget(self._engine_status)
        card_layout.addSpacing(12)

        mic_header = QHBoxLayout()
        mic_header.setContentsMargins(0, 0, 0, 0)
        mic_header.addWidget(label("Microphone", "fieldLabel"))
        mic_header.addStretch(1)
        self._test_mic_btn = AnimatedButton("Test microphone")
        self._test_mic_btn.setProperty("role", "small")
        self._test_mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_mic_btn.setToolTip(
            "Record about 2.5 seconds and check that sound reaches the mic. "
            "Works while Discord is open."
        )
        self._test_mic_btn.clicked.connect(self._start_mic_test)
        mic_header.addWidget(self._test_mic_btn)
        card_layout.addLayout(mic_header)
        card_layout.addSpacing(4)
        self._mic_name = label("Microphone: not checked yet", "hint", wrap=True)
        card_layout.addWidget(self._mic_name)
        self._mic_result = label(
            "Click Test microphone to check that it hears you.", "hint", wrap=True
        )
        card_layout.addSpacing(2)
        card_layout.addWidget(self._mic_result)
        card_layout.addSpacing(14)

        card_layout.addWidget(label("Voice model", "fieldLabel"))
        card_layout.addSpacing(2)
        card_layout.addWidget(
            label(
                "Bigger models understand more but use more disk and run slower. "
                "English-only models are smaller than multilingual ones.",
                "hint",
                wrap=True,
            )
        )
        card_layout.addSpacing(8)
        self._model_group = QButtonGroup(self)
        for model in downloads.SPEECH_MODELS:
            self._add_model_row(
                card_layout,
                self._rows,
                self._model_group,
                model,
                self._choose_model,
                self._download,
            )

        divider = QFrame()
        divider.setObjectName("topDivider")
        divider.setFixedHeight(1)
        card_layout.addSpacing(8)
        card_layout.addWidget(divider)
        card_layout.addSpacing(18)

        card_layout.addWidget(label("LOCAL BRAIN", "eyebrow"))
        card_layout.addSpacing(4)
        card_layout.addWidget(
            label(
                "Understands natural requests like \"open the calculator for me\", replies to "
                "simple chat, and can answer and act together (e.g. \"good day bit, open "
                "edge and search for facebook\"). It can only suggest BIT's fixed commands — "
                "it never runs shell commands, and confirmations still apply.",
                "hint",
                wrap=True,
            )
        )
        card_layout.addSpacing(12)
        card_layout.addWidget(label("Brain engine", "fieldLabel"))
        card_layout.addSpacing(4)
        self._brain_engine_status = label("", "hint", wrap=True)
        card_layout.addWidget(self._brain_engine_status)
        card_layout.addSpacing(10)
        card_layout.addWidget(label("Brain model", "fieldLabel"))
        card_layout.addSpacing(2)
        card_layout.addWidget(
            label(
                "Bigger models give better answers but use more RAM and take longer on "
                "the CPU (the 4B model needs about 3 GB of free RAM).",
                "hint",
                wrap=True,
            )
        )
        card_layout.addSpacing(8)
        self._brain_group = QButtonGroup(self)
        for model in downloads.BRAIN_MODELS:
            self._add_model_row(
                card_layout,
                self._brain_rows,
                self._brain_group,
                model,
                self._choose_brain,
                self._download_brain,
            )

        card_layout.addSpacing(10)
        card_layout.addWidget(
            label(
                "Downloads use the internet one time. Files are pinned to exact versions "
                "and checked with SHA-256; nothing auto-updates.",
                "hint",
                wrap=True,
            )
        )
        card_layout.addSpacing(12)

        progress_row = QHBoxLayout()
        progress_row.setContentsMargins(0, 0, 0, 0)
        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setTextVisible(True)
        self._progress.hide()
        progress_row.addWidget(self._progress, 1)
        self._cancel_btn = AnimatedButton("Cancel")
        self._cancel_btn.setProperty("role", "small")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.clicked.connect(self._cancel_download)
        self._cancel_btn.hide()
        progress_row.addWidget(self._cancel_btn)
        card_layout.addLayout(progress_row)
        self._progress_label = label("", "hint")
        self._progress_label.hide()
        card_layout.addSpacing(6)
        card_layout.addWidget(self._progress_label)
        card_layout.addStretch(1)

        content_layout.addWidget(card)
        self._setup_scroll.setWidget(content)
        layout.addWidget(self._setup_scroll, 1)
        return page

    # -------------------------------------------------------------------- public

    def prepare(self) -> None:
        self._browsing = False
        self._content_stack.setCurrentWidget(self._main_state)
        self._refresh_setup()
        self._show_idle_status()
        self._input.setFocus()

    def cancel_work(self) -> None:
        self._cancel_recording()
        self._cancel_mic_test()
        self._cancel_brain()
        self._browser.cancel_work()
        self._browsing = False
        self._content_stack.setCurrentWidget(self._main_state)
        self._show_idle_status()

    def shutdown(self) -> None:
        self._shutting_down = True
        self._cancel_recording()
        self._cancel_mic_test()
        self._cancel_brain()
        self._browser.shutdown()
        self._cancel_requested = True
        if self._app is not None:
            self._app.removeEventFilter(self)
            self._app = None

    # ------------------------------------------------------------------ commands

    def _show_welcome(self) -> None:
        self._append(
            "BIT",
            'Hi — I\'m BIT. Type a command like "open notepad", or hold Space to talk '
            "once voice is set up. Everything here runs on this PC.",
            _MUTED_COLOR,
        )

    def _submit(self) -> None:
        self._run_text(self._input.text())

    def _run_text(self, text: str) -> None:
        raw = text.strip()
        if not raw:
            return
        self._input.clear()
        self._append("You", raw, _USER_COLOR)
        self._dispatch(raw)

    def _dispatch(self, raw: str) -> None:
        cleaned, _woke = normalize_voice_text(raw)
        if not cleaned:
            self._append("BIT", "Yes? Tell me what to do.", _MUTED_COLOR)
            return
        if downloads.brain_ready() and (_CHAT_RE.match(raw) or _CHAT_RE.match(cleaned)):
            self._convo.settle()
            self._fallback(raw)
            return
        self._handle_text(cleaned)

    def _handle_text(self, text: str) -> None:
        follow = self._convo.followup(text)
        if follow is not None:  # a correction of what I just tried, e.g. "it's a website"
            if follow.reply:
                self._append("BIT", follow.reply, _OK_COLOR)
            if follow.command is not None:
                self._execute(follow.command)
            return
        plan = parse_plan(text)
        if len(plan) > 1:
            self._run_plan(plan)
            return
        command = plan[0] if plan else parse_command(text)
        if command is None:
            return
        if command.kind == "unknown" or self._needs_brain(command):
            self._fallback(text)
        else:
            self._execute(command)

    def _needs_brain(self, command: Command) -> bool:
        """Send natural 'open ... for me' phrasing to the brain, keeping path errors local."""
        if command.kind != "open" or not downloads.brain_ready():
            return False
        if known_open_target(command.target):
            return False
        raw = command.target.strip()
        return bool(raw) and not any(char in raw for char in "\\/:~")

    def _fallback(self, text: str) -> None:
        if not downloads.brain_ready():
            self._append(
                "BIT",
                'I don\'t know that command yet. Type "help" to see what I can do. '
                "Open BIT setup to add the optional local brain for natural requests and chat.",
                _MUTED_COLOR,
            )
            return
        if self._thinking:
            return
        self._thinking = True
        self._brain_generation += 1
        generation = self._brain_generation
        cancel = threading.Event()
        self._brain_cancel = cancel
        self._level_bar.hide()
        self._voice_status.setText("Thinking with the local brain…")
        self._voice_status.show()
        QThreadPool.globalInstance().start(
            _BrainTask(generation, text, cancel, self._brain_signals, self._convo.history())
        )

    def _brain_replied(self, generation: int, result: BrainResult) -> None:
        if generation != self._brain_generation or self._shutting_down:
            return
        self._thinking = False
        self._brain_cancel = None
        self._show_idle_status()
        if result.reply:
            self._append("BIT", result.reply, _OK_COLOR)
        steps = list(result.commands)
        if not steps and result.command is not None:
            steps = [result.command]
        if len(steps) > 1:
            self._run_plan(steps, announce=not result.reply)
        elif steps:
            self._execute(steps[0])
        elif not result.reply:
            self._append(
                "BIT",
                'I\'m not sure how to do that yet. Type "help" to see what I can do.',
                _MUTED_COLOR,
            )

    def _brain_failed(self, generation: int, message: str) -> None:
        if generation != self._brain_generation or self._shutting_down:
            return
        self._thinking = False
        self._brain_cancel = None
        self._show_idle_status()
        self._append(
            "BIT", message or "The local brain couldn't answer.", _ERROR_COLOR
        )

    def _brain_cancelled(self, generation: int) -> None:
        if generation != self._brain_generation or self._shutting_down:
            return
        self._thinking = False
        self._brain_cancel = None
        self._show_idle_status()

    def _cancel_brain(self) -> None:
        if not self._thinking:
            return
        self._brain_generation += 1
        if self._brain_cancel is not None:
            self._brain_cancel.set()
            self._brain_cancel = None
        self._thinking = False
        if not self._shutting_down:
            self._show_idle_status()

    def _run_plan(self, plan: list[Command], *, announce: bool = True) -> None:
        """Run every step in order. A step that fails, is declined, or isn't understood is
        skipped and the rest still run; steps that need an earlier open/shell to have worked
        (start powershell there, type ... there) are skipped too when that step failed."""
        done = skipped = 0
        broken = False
        for number, command in enumerate(plan, start=1):
            if announce:
                self._append("BIT", f"Step {number} of {len(plan)}", _MUTED_COLOR)
            if command.kind == "unknown":
                skipped += 1
                self._append(
                    "BIT", f'Skipped "{command.text}": I didn\'t understand that.', _ERROR_COLOR
                )
                continue
            if broken and depends_on_previous(command):
                skipped += 1
                self._append(
                    "BIT",
                    f'Skipped "{command.text or command.kind}": it needs the step before it, which failed.',
                    _ERROR_COLOR,
                )
                continue
            if self._execute(command):
                done += 1
                if command.kind in {"open", "shell"}:
                    broken = False
            else:
                skipped += 1
                if command.kind in {"open", "shell"}:
                    broken = True
            if number < len(plan):
                time.sleep(0.6)  # ponytail: fixed pause so an app can appear before the next step
        if not announce:
            return
        summary = f"Finished: {done} of {len(plan)} steps done"
        summary += f", {skipped} skipped. Tell me what you meant for the skipped ones." if skipped else "."
        self._append("BIT", summary, _MUTED_COLOR)

    def _execute(self, command: Command) -> bool:
        if command.kind == "reopen_apps":
            names = previous_apps(downloads.data_dir())
            if not names:
                self._append("BIT", "I don't remember opening any apps yet.", _MUTED_COLOR)
                return False
            self._append("BIT", "Reopening: " + ", ".join(names), _OK_COLOR)
            self._run_plan([Command("open", name, f"open {name}") for name in names])
            return True
        question = confirmation_for(command)
        if question is not None:
            answer = QMessageBox.question(
                self,
                "Confirm command",
                question,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._append("BIT", "Cancelled.", _MUTED_COLOR)
                return False
        try:
            result = execute_command(command, capture=self._take_screenshot)
        except Exception as exc:  # UI boundary: a bad command must never crash the page
            result = CommandResult(False, f"Unexpected error: {exc}")
        self._append("BIT", result.message, _OK_COLOR if result.ok else _ERROR_COLOR)
        if command.kind == "open":
            self._convo.note_open(command.target, result.ok)
        elif command.kind == "web":
            self._convo.settle()  # the follow-up has been answered
        if result.ok and command.kind == "open":
            try:
                record_opened(command.target, downloads.data_dir())
            except Exception:  # history is a bonus; never break a successful open
                pass
        return result.ok

    def _clear_conversation(self) -> None:
        """Empty the log and BIT's memory of it (follow-ups and the brain's history)."""
        self._cancel_brain()
        self._log.clear()
        self._convo.clear()

    def _append(self, speaker: str, text: str, color: str) -> None:
        if speaker.startswith("You"):
            self._convo.add("user", text)
        elif color != _MUTED_COLOR:  # muted lines are status noise ("Step 2 of 3"), not conversation
            self._convo.add("jexter", text)
        safe = html.escape(text).replace("\n", "<br>")
        self._log.append(
            f'<p style="margin:0 0 10px 0; color:{color};">'
            f"<b>{html.escape(speaker)}</b><br>{safe}</p>"
        )
        bar = self._log.verticalScrollBar()
        bar.setValue(bar.maximum())

    # --------------------------------------------------------------- screenshot

    def _take_screenshot(self) -> Path:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            raise JexterError("No screen is available to capture.")
        pixmap = screen.grabWindow(0)
        if pixmap.isNull():
            raise JexterError("The screen couldn't be captured.")
        pictures = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.PicturesLocation
        )
        folder = (
            Path(pictures) / "ProjectHub"
            if pictures
            else Path.home() / "Pictures" / "ProjectHub"
        )
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise JexterError(
                f"Couldn't create the screenshot folder: {exc.strerror or exc}"
            ) from exc
        stamp = datetime.now().strftime("%Y-%m-%d %H-%M-%S")
        path = folder / f"Screenshot {stamp}.png"
        counter = 2
        while path.exists():
            path = folder / f"Screenshot {stamp} ({counter}).png"
            counter += 1
        if not pixmap.save(str(path), "PNG"):
            raise JexterError("The screenshot couldn't be saved.")
        return path

    # ------------------------------------------------------------------ browsing

    def _browse_file(self) -> None:
        if self._browsing:
            return
        self._cancel_recording()
        self._cancel_mic_test()
        self._cancel_brain()
        self._browsing = True
        self._browser.reset()
        self._content_stack.setCurrentWidget(self._browser)
        self._browser.focus_table()

    def _file_chosen(self, path: object) -> None:
        if not isinstance(path, Path):
            return
        self._browsing = False
        self._content_stack.setCurrentWidget(self._main_state)
        self._append("You", f"open {path}", _USER_COLOR)
        self._execute(Command("open", str(path), f"open {path}"))

    def _browse_cancelled(self) -> None:
        self._browsing = False
        self._content_stack.setCurrentWidget(self._main_state)
        self._input.setFocus()

    # -------------------------------------------------------------- jexter setup

    def _open_setup(self) -> None:
        self._cancel_recording()
        self._cancel_brain()
        self._refresh_setup()
        self._refresh_mic_status()
        self._setup_scroll.verticalScrollBar().setValue(0)
        if not self._mic_testing:
            _set_tone(
                self._mic_result,
                "Click Test microphone to check that it hears you.",
                None,
            )
        self._content_stack.setCurrentWidget(self._setup_state)

    def _close_setup(self) -> None:
        self._cancel_mic_test()
        self._content_stack.setCurrentWidget(self._main_state)
        self._refresh_setup()
        self._show_idle_status()
        self._input.setFocus()

    def _refresh_setup(self) -> None:
        engine = (
            f"Installed · whisper.cpp {downloads.RUNTIME_TAG} · {format_size(downloads.RUNTIME_SIZE)}"
            if downloads.runtime_installed()
            else f"Not downloaded · {format_size(downloads.RUNTIME_SIZE)}"
        )
        self._engine_status.setText(engine)
        brain_engine = (
            f"Installed · llama.cpp {downloads.BRAIN_RUNTIME_TAG} · {format_size(downloads.BRAIN_RUNTIME_SIZE)}"
            if downloads.brain_runtime_installed()
            else f"Not downloaded · {format_size(downloads.BRAIN_RUNTIME_SIZE)}"
        )
        self._brain_engine_status.setText(brain_engine)
        self._refresh_model_rows(
            self._rows,
            downloads.SPEECH_MODELS,
            downloads.model_installed,
            downloads.active_model(),
            self._choose_model,
            self._download,
            self._remove,
        )
        self._refresh_model_rows(
            self._brain_rows,
            downloads.BRAIN_MODELS,
            downloads.brain_model_installed,
            downloads.active_brain(),
            self._choose_brain,
            self._download_brain,
            self._remove_brain,
        )
        ready = downloads.voice_ready() or downloads.brain_ready()
        self._setup_btn.setText("BIT settings…" if ready else "BIT setup…")
        self._input.setPlaceholderText(
            "Type a command, or hold Space to talk"
            if downloads.voice_ready()
            else "Type a command, e.g. open notepad"
        )
        if not self._mic_testing:
            self._test_mic_btn.setEnabled(True)
        self._show_idle_status()

    def _refresh_model_rows(
        self, rows, models, installed_fn, active, choose, download, remove
    ) -> None:
        for model in models:
            row = rows[model.id]
            radio = row["radio"]
            status = row["status"]
            button = row["button"]
            installed = installed_fn(model)
            radio.blockSignals(True)
            radio.setEnabled(installed)
            radio.setChecked(active is not None and active.id == model.id)
            radio.blockSignals(False)
            status.setText("Downloaded" if installed else "Not downloaded")
            button.setText("Remove" if installed else "Download")
            button.setEnabled(not self._downloading)
            try:
                button.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            if installed:
                button.clicked.connect(
                    lambda _checked=False, item=model: remove(item)
                )
            else:
                button.clicked.connect(
                    lambda _checked=False, item=model: download(item)
                )

    def _choose_model(self, model) -> None:
        if self._downloading:
            return
        try:
            downloads.set_active_model(model.id)
        except downloads.DownloadError as exc:
            self._append("BIT", str(exc), _ERROR_COLOR)
        self._refresh_setup()

    def _choose_brain(self, model) -> None:
        if self._downloading:
            return
        try:
            downloads.set_active_brain(model.id)
        except downloads.DownloadError as exc:
            self._append("BIT", str(exc), _ERROR_COLOR)
        self._refresh_setup()

    def _download(self, model) -> None:
        self._download_model("voice", model)

    def _download_brain(self, model) -> None:
        self._download_model("brain", model)

    def _download_model(self, kind: str, model) -> None:
        if self._downloading:
            return
        problem = (
            downloads.space_problem(model)
            if kind == "voice"
            else downloads.brain_space_problem(model)
        )
        if problem is not None:
            QMessageBox.warning(self, "Not enough space", problem)
            return
        if not self._confirm_download(kind, model):
            return
        self._downloading = True
        self._cancel_requested = False
        self._progress.setValue(0)
        self._progress.show()
        self._cancel_btn.setEnabled(True)
        self._cancel_btn.show()
        self._progress_label.setText(f"Downloading {model.name}…")
        self._progress_label.show()
        self._refresh_setup()
        if kind == "voice":
            def action(progress, cancelled):
                return downloads.install_speech(
                    model, progress=progress, cancelled=cancelled
                )
        else:
            def action(progress, cancelled):
                return downloads.install_brain(
                    model, progress=progress, cancelled=cancelled
                )
        task = _DownloadTask(
            action,
            lambda: self._cancel_requested,
            self._download_signals,
        )
        QThreadPool.globalInstance().start(task)

    def _confirm_download(self, kind: str, model) -> bool:
        if kind == "voice":
            needed = downloads.download_size(model)
            installed = downloads.runtime_installed()
            engine_line = (
                f"Speech engine (whisper.cpp {downloads.RUNTIME_TAG}): "
                f"{format_size(downloads.RUNTIME_SIZE)}"
            )
            model_label = "Voice model"
            purpose = "voice files"
            title = "Download voice files"
        else:
            needed = downloads.brain_download_size(model)
            installed = downloads.brain_runtime_installed()
            engine_line = (
                f"Brain engine (llama.cpp {downloads.BRAIN_RUNTIME_TAG}): "
                f"{format_size(downloads.BRAIN_RUNTIME_SIZE)}"
            )
            model_label = "Brain model"
            purpose = "local brain files"
            title = "Download brain files"
        if downloads.has_consent():
            return True
        lines = [f"BIT needs to download {purpose} one time.", ""]
        if not installed:
            lines.append(engine_line)
        lines.append(f"{model_label} ({model.name}): {format_size(model.size)}")
        free = downloads.free_bytes()
        lines.extend(
            [
                "",
                f"Total: {format_size(needed)} ({needed:,} bytes)",
                f"Folder: {downloads.data_dir()}",
                f"Free space: {format_size(free)} ({free:,} bytes)",
                "",
                "This is the only time BIT uses the internet. Files are pinned and "
                "checked with SHA-256; after this, it runs entirely on this PC.",
                "",
                "Download now?",
            ]
        )
        answer = QMessageBox.question(
            self,
            title,
            "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        downloads.record_consent(needed)
        return True

    def _cancel_download(self) -> None:
        self._cancel_requested = True
        self._cancel_btn.setEnabled(False)
        self._progress_label.setText("Cancelling…")

    def _download_progress(self, percent: int) -> None:
        self._progress.setValue(percent)

    def _download_finished(self, ok: bool, message: str) -> None:
        self._downloading = False
        self._progress.hide()
        self._cancel_btn.hide()
        self._progress_label.hide()
        self._progress_label.setText("")
        if self._shutting_down:
            return
        self._refresh_setup()
        if ok:
            self._append("BIT", message, _OK_COLOR)
        else:
            self._append(
                "BIT",
                message,
                _MUTED_COLOR if message == "Cancelled." else _ERROR_COLOR,
            )

    def _remove(self, model) -> None:
        if self._downloading:
            return
        answer = QMessageBox.question(
            self,
            "Remove voice model",
            f"Remove {model.name}?\n\nYou can download it again later, but that needs the internet.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            downloads.remove_model(model)
        except downloads.DownloadError as exc:
            self._append("BIT", str(exc), _ERROR_COLOR)
        self._refresh_setup()

    def _remove_brain(self, model) -> None:
        if self._downloading:
            return
        answer = QMessageBox.question(
            self,
            "Remove brain model",
            f"Remove {model.name}?\n\nYou can download it again later, but that needs the internet.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            downloads.remove_brain_model(model)
        except downloads.DownloadError as exc:
            self._append("BIT", str(exc), _ERROR_COLOR)
        self._refresh_setup()

    # -------------------------------------------------------------- microphone

    def _refresh_mic_status(self) -> None:
        if self._mic_testing:
            return
        try:
            name = check_microphone()
        except (VoiceError, OSError) as exc:
            _set_tone(self._mic_name, f"Microphone not ready: {exc}", _ERROR_COLOR)
        else:
            _set_tone(self._mic_name, f"Microphone ready: {name}", _OK_COLOR)

    def _start_mic_test(self) -> None:
        if self._mic_testing or self._recording:
            return
        recorder = Recorder(seconds=3)
        try:
            recorder.start()
        except VoiceError as exc:
            _set_tone(self._mic_result, str(exc), _ERROR_COLOR)
            return
        self._mic_recorder = recorder
        self._mic_testing = True
        self._mic_ticks = 0
        self._test_mic_btn.setEnabled(False)
        _set_tone(self._mic_result, "Listening… say something to test your mic.", None)
        self._mic_timer.start()

    def _mic_test_tick(self) -> None:
        if not self._mic_testing or self._mic_recorder is None:
            self._mic_timer.stop()
            return
        self._mic_ticks += 1
        level = self._mic_recorder.level()
        if self._mic_recorder.heard_sound():
            _set_tone(
                self._mic_result,
                f"Hearing you · input {level}% — keep talking or wait a moment.",
                _OK_COLOR,
            )
        if self._mic_ticks >= _MIC_TEST_TICKS:
            self._finish_mic_test()

    def _finish_mic_test(self) -> None:
        if not self._mic_testing:
            return
        self._mic_timer.stop()
        self._mic_testing = False
        recorder, self._mic_recorder = self._mic_recorder, None
        self._test_mic_btn.setEnabled(True)
        if recorder is None:
            return
        try:
            path, _seconds = recorder.stop()
        except SilentRecording:
            _set_tone(
                self._mic_result,
                "Microphone is connected, but I didn't hear any sound. "
                "Check that it isn't muted and try again.",
                _ERROR_COLOR,
            )
        except VoiceError as exc:
            _set_tone(self._mic_result, str(exc), _ERROR_COLOR)
        else:
            try:
                path.unlink()
            except OSError:
                pass
            _set_tone(
                self._mic_result,
                f"Microphone works — heard you (input {recorder.last_level}%). "
                "You're ready to hold Space.",
                _OK_COLOR,
            )

    def _cancel_mic_test(self) -> None:
        self._mic_timer.stop()
        if not self._mic_testing:
            return
        self._mic_testing = False
        self._test_mic_btn.setEnabled(True)
        recorder, self._mic_recorder = self._mic_recorder, None
        if recorder is not None:
            try:
                recorder.cancel()
            except VoiceError:
                pass

    # ------------------------------------------------------------ push-to-talk

    def eventFilter(self, watched, event) -> bool:
        event_type = event.type()
        if event_type == QEvent.Type.ApplicationDeactivate:
            if self._recording:
                self._cancel_recording()
            self._space_held = False
            return False
        if event_type not in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            return False
        if event.key() != Qt.Key.Key_Space:
            return False
        if event.modifiers() != Qt.KeyboardModifier.NoModifier:
            return False
        if self._shutting_down:
            return False
        if event_type == QEvent.Type.KeyPress:
            if self._space_held:
                return True
            if event.isAutoRepeat():
                return False
            if not self._can_push_to_talk(QApplication.focusWidget()):
                return False
            self._space_held = True
            self._start_recording()
            return True
        if event.isAutoRepeat():
            return self._space_held or self._recording
        if self._recording:
            self._space_held = False
            self._stop_recording()
            return True
        if self._space_held:
            self._space_held = False
            return True
        return False

    def _can_push_to_talk(self, focus) -> bool:
        if self._shutting_down or self.isHidden():
            return False
        if self._content_stack.currentWidget() not in (
            self._main_state,
            self._setup_state,
        ):
            return False
        if (
            self._downloading
            or self._recording
            or self._transcribing
            or self._thinking
            or self._mic_testing
        ):
            return False
        if QApplication.activeModalWidget() is not None:
            return False
        if QApplication.activePopupWidget() is not None:
            return False
        if not downloads.voice_ready():
            return False
        if focus is not None and focus is not self:
            if not self.isAncestorOf(focus):
                return False
            if (
                focus is self._input
                and self._input.text()
                and self._content_stack.currentWidget() is self._main_state
            ):
                return False
        return True

    def _show_idle_status(self) -> None:
        if self._recording or self._transcribing or self._thinking:
            return
        self._level_bar.hide()
        if downloads.voice_ready():
            self._voice_status.setText("Hold Space to talk · release to send")
        else:
            self._voice_status.setText(
                "Voice isn't set up yet — open BIT setup to add it."
            )
        self._voice_status.show()

    # ---------------------------------------------------------------- recording

    def _start_recording(self) -> None:
        if self._downloading or self._recording or self._transcribing or self._thinking:
            return
        if self._content_stack.currentWidget() is self._setup_state:
            self._cancel_mic_test()
            self._content_stack.setCurrentWidget(self._main_state)
        if not downloads.voice_ready():
            self._append(
                "BIT",
                "Voice isn't set up yet. Open BIT setup to add the speech engine and a model.",
                _MUTED_COLOR,
            )
            self._show_idle_status()
            self._open_setup()
            return
        recorder = Recorder()
        try:
            recorder.start()
        except VoiceError as exc:
            self._append("BIT", str(exc), _ERROR_COLOR)
            self._show_idle_status()
            return
        self._recorder = recorder
        self._recording = True
        self._level_bar.setValue(0)
        self._level_bar.show()
        self._voice_status.setText("Listening… speak now — release Space to send")
        self._voice_status.show()
        self._level_timer.start()

    def _update_level(self) -> None:
        if not self._recording or self._recorder is None:
            self._level_timer.stop()
            return
        level = self._recorder.level()
        self._level_bar.setValue(level)
        if self._recorder.heard_sound():
            self._voice_status.setText(
                f"Listening · input {level}% — release Space to send"
            )
        else:
            self._voice_status.setText(
                "Listening… no sound yet — check your mic."
            )

    def _stop_recording(self) -> None:
        if not self._recording:
            return
        self._recording = False
        self._level_timer.stop()
        self._level_bar.hide()
        recorder, self._recorder = self._recorder, None
        if recorder is None:
            self._show_idle_status()
            return
        try:
            path, seconds = recorder.stop()
        except SilentRecording as exc:
            self._append("BIT", str(exc), _MUTED_COLOR)
            self._show_idle_status()
            return
        except VoiceError as exc:
            self._append("BIT", str(exc), _ERROR_COLOR)
            self._show_idle_status()
            return
        if seconds < 0.35:
            try:
                path.unlink()
            except OSError:
                pass
            self._append(
                "BIT", "Too short — hold Space while you speak.", _MUTED_COLOR
            )
            self._show_idle_status()
            return
        self._transcribing = True
        self._voice_status.setText("Transcribing…")
        self._voice_status.show()
        QThreadPool.globalInstance().start(_TranscribeTask(path, self._voice_signals))

    def _cancel_recording(self) -> None:
        self._level_timer.stop()
        self._level_bar.hide()
        self._space_held = False
        if not self._recording:
            return
        self._recording = False
        recorder, self._recorder = self._recorder, None
        if recorder is not None:
            try:
                recorder.cancel()
            except VoiceError:
                pass
        if not self._shutting_down:
            self._show_idle_status()

    def _transcribed(self, text: str) -> None:
        self._transcribing = False
        raw = " ".join(text.split())
        if not raw:
            self._append(
                "BIT",
                "I didn't catch that. Try again a little closer to the mic.",
                _MUTED_COLOR,
            )
            self._show_idle_status()
            return
        cleaned, _woke = normalize_voice_text(raw)
        self._append("You (voice)", cleaned or raw, _USER_COLOR)
        self._dispatch(raw)
        self._show_idle_status()

    def _transcribe_failed(self, message: str) -> None:
        self._transcribing = False
        self._append("BIT", message, _ERROR_COLOR)
        self._show_idle_status()
