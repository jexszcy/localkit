"""Short-term conversation memory for BIT.

Two jobs, both in memory only (nothing is written to disk, "Clear conversation" empties it):
- followup(): understands a correction to what BIT just tried to open ("no, it's a website",
  "I meant navicat", "search it") without needing the local brain.
- history(): the last few turns, handed to the local brain so it can follow up too.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .jexter import Command, parse_command

_MAX_TURNS = 12
_HISTORY_TURNS = 6
_MAX_WORDS = 12

_SEARCH_IT_RE = re.compile(
    r"^(?:please\s+)?(?:(?:search|google|look)(?:\s+for)?\s+(?:it|that|this)(?:\s+up)?"
    r"|(?:open|launch|find)\s+(?:it|that|this)\s+(?:in|on)\s+(?:the\s+|my\s+)?(?:web|browser|internet))"
    r"(?:\s+(?:online|on\s+the\s+web|in\s+the\s+browser|on\s+google))?$",
    re.IGNORECASE,
)
_WEB_WORDS_RE = re.compile(r"\b(?:web\s?site|web\s?page|online|link|url)\b", re.IGNORECASE)
_FOLDER_WORDS_RE = re.compile(r"\b(?:folder|directory)\b", re.IGNORECASE)
_NO_RE = re.compile(
    r"^(?:no|nope|nah|wrong|not\s+that|not\s+that\s+one|wrong\s+one|that'?s\s+wrong|that\s+is\s+wrong|"
    r"that'?s\s+not\s+(?:it|right|what\s+i\s+(?:meant|said|wanted)))$",
    re.IGNORECASE,
)
_SAID_RE = re.compile(
    r"^(?:(?:no|nope|nah)\W+)?(?:i\s+(?:said|meant|mean|want|wanted)(?:\s+to\s+open)?)\s+(.+)$",
    re.IGNORECASE,
)
_ITS_RE = re.compile(r"^(?:(?:no|nope|nah)\W+)?(?:it'?s|its|it\s+is|that'?s)\s+(?:called\s+)?(.+)$", re.IGNORECASE)
_SITE_TAIL_RE = re.compile(r"\s+(?:web\s?site|site|web\s?page|app|application|software|program)$", re.IGNORECASE)

_ASK_AGAIN = (
    'Sorry about that. What did you mean? You can say "it\'s a website", "it\'s a folder", '
    "or tell me the exact name."
)


@dataclass(frozen=True)
class Turn:
    role: str  # "user" or "jexter"
    text: str


@dataclass(frozen=True)
class FollowUp:
    command: Command | None = None
    reply: str = ""


class Conversation:
    def __init__(self) -> None:
        self.turns: list[Turn] = []
        self.last_open = ""  # the last thing the user asked to open
        self.last_failed = ""  # the last open that failed (preferred when following up)
        self.awaiting = False  # BIT just asked "what did you mean?"

    def clear(self) -> None:
        self.turns.clear()
        self.settle()

    def settle(self) -> None:
        """Forget what a follow-up could refer to (the turns stay)."""
        self.last_open = self.last_failed = ""
        self.awaiting = False

    def add(self, role: str, text: str) -> None:
        text = " ".join(text.split())
        if text:
            self.turns.append(Turn(role, text))
            del self.turns[:-_MAX_TURNS]

    def note_open(self, target: str, ok: bool) -> None:
        self.last_open = target.strip()
        self.last_failed = "" if ok else target.strip()
        self.awaiting = False

    def history(self) -> list[tuple[str, str]]:
        """Recent turns for the brain, without the message currently being handled."""
        turns = self.turns[:-1] if self.turns and self.turns[-1].role == "user" else self.turns
        return [(turn.role, turn.text) for turn in turns[-_HISTORY_TURNS:]]

    # ------------------------------------------------------------------ follow-ups

    def followup(self, text: str) -> FollowUp | None:
        raw = " ".join(text.split()).strip()
        target = self.last_failed or self.last_open
        awaiting = self.awaiting
        self.awaiting = False
        if not raw or not target:
            return None
        result = self._match(raw, raw.casefold().strip(" .!?,;:"), target, awaiting)
        if result is None:
            self.settle()  # an unrelated message: the earlier open is no longer "it"
        return result

    def _consume(self) -> None:
        self.last_open = self.last_failed = ""

    def _plain(self, raw: str) -> bool:
        """Short and not already a command of its own (so "open notepad" is never a follow-up)."""
        if len(raw.split()) > _MAX_WORDS:
            return False
        command = parse_command(raw)
        return command is None or command.kind == "unknown"

    def _match(self, raw: str, low: str, target: str, awaiting: bool) -> FollowUp | None:
        subject = _SITE_TAIL_RE.sub("", target).strip() or target
        if _SEARCH_IT_RE.match(low) or (_WEB_WORDS_RE.search(low) and self._plain(raw)):
            self._consume()
            return FollowUp(command=Command("web", subject, raw))
        if _FOLDER_WORDS_RE.search(low) and self._plain(raw):
            self._consume()
            return FollowUp(command=Command("open", f"{subject} folder", raw))
        if _NO_RE.match(low):
            self.awaiting = True
            return FollowUp(reply=_ASK_AGAIN)
        said = _SAID_RE.match(raw)
        its = _ITS_RE.match(raw) if awaiting else None
        match = said or its
        if match and self._plain(raw):
            name = match.group(1).strip().strip("\"'").rstrip(".!?,;: ")
            if name and len(name.split()) <= 6:
                self._consume()
                return FollowUp(command=Command("open", name, raw))
        if awaiting and self._plain(raw) and len(raw.split()) <= 5:
            self._consume()  # a bare answer to "what did you mean?" is the name
            return FollowUp(command=Command("open", raw.strip(" .!?,;:"), raw))
        return None
