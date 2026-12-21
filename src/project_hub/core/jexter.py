"""BIT: model-free local commands for apps, windows, screenshots, and locking.

This is the local "body" only — Python stdlib plus Windows APIs through ctypes.
No network, no models, and no downloaded runtimes.
"""

from __future__ import annotations

import ctypes
import difflib
import os
import re
import string
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_MAX_LISTED_WINDOWS = 40

_OPEN_RE = re.compile(r"^(?:open|launch|start)\s+(.+)$", re.IGNORECASE)
_FOCUS_RE = re.compile(
    r"^(?:switch(?:\s+to)?|focus(?:\s+on)?|go\s+to|activate|show)\s+(.+)$", re.IGNORECASE
)
_CLOSE_RE = re.compile(r"^(?:close|quit)\s+(.+)$", re.IGNORECASE)
_WAKE_RE = re.compile(
    r"^(?:(?:hey|hi|hello|ok|okay|yo|good\s+(?:morning|afternoon|evening|day))[\s,]+)?"
    r"(?:bit|bitt)\b[\s,!.:;-]*",
    re.IGNORECASE,
)

_HELP_WORDS = {
    "help",
    "commands",
    "show commands",
    "what can you do",
    "what can you do?",
}
_LIST_WORDS = {
    "list windows",
    "show windows",
    "windows",
    "list open windows",
    "show open windows",
    "what windows are open",
    "what windows are open?",
}
_LOCK_WORDS = {
    "lock",
    "lock pc",
    "lock computer",
    "lock screen",
    "lock workstation",
    "lock this pc",
    "lock the pc",
    "lock the computer",
    "lock the screen",
}
_SCREENSHOT_WORDS = {
    "screenshot",
    "screen shot",
    "take screenshot",
    "take a screenshot",
    "capture screen",
    "capture the screen",
}

_ALIASES: dict[str, tuple[str, str]] = {
    "notepad": ("notepad.exe", "Notepad"),
    "calculator": ("calc.exe", "Calculator"),
    "calc": ("calc.exe", "Calculator"),
    "paint": ("mspaint.exe", "Paint"),
    "file explorer": ("explorer.exe", "File Explorer"),
    "explorer": ("explorer.exe", "File Explorer"),
    "files": ("explorer.exe", "File Explorer"),
    "settings": ("ms-settings:", "Settings"),
    "task manager": ("taskmgr.exe", "Task Manager"),
    "taskmgr": ("taskmgr.exe", "Task Manager"),
    "command prompt": ("cmd.exe", "Command Prompt"),
    "cmd": ("cmd.exe", "Command Prompt"),
    "terminal": ("cmd.exe", "Command Prompt"),
    "powershell": ("powershell.exe", "PowerShell"),
    "control panel": ("control.exe", "Control Panel"),
    "chrome": ("chrome.exe", "Chrome"),
    "edge": ("msedge.exe", "Edge"),
    "microsoft edge": ("msedge.exe", "Edge"),
    "word": ("winword.exe", "Word"),
    "microsoft word": ("winword.exe", "Word"),
    "ms word": ("winword.exe", "Word"),
    "excel": ("excel.exe", "Excel"),
    "microsoft excel": ("excel.exe", "Excel"),
    "ms excel": ("excel.exe", "Excel"),
    "powerpoint": ("powerpnt.exe", "PowerPoint"),
    "microsoft powerpoint": ("powerpnt.exe", "PowerPoint"),
    "google chrome": ("chrome.exe", "Chrome"),
    "firefox": ("firefox.exe", "Firefox"),
    "files explorer": ("explorer.exe", "File Explorer"),
    "windows explorer": ("explorer.exe", "File Explorer"),
}

# --- finding folders and files by name (stdlib only, bounded) ---
_FIND_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
    r"(?:find|locate|look\s+for|where(?:'s|\s+is|\s+are))\s+(.+)$",
    re.IGNORECASE,
)
_FILLER = {
    "the", "my", "a", "an", "folder", "folders", "directory", "dir", "file", "files", "drive",
    "named", "called", "please", "for", "me", "in", "on", "pc", "computer", "located",
}
_SEARCH_SKIP = {
    "windows", "program files", "program files (x86)", "programdata", "appdata", "node_modules",
    ".git", ".venv", "venv", "__pycache__", "site-packages", "system volume information",
}
_SEARCH_DEPTH = 5
_SEARCH_BUDGET = 4.0
_FOLDER_HINT_RE = re.compile(r"\b(?:folder|directory|dir|drive)\b", re.IGNORECASE)
_FILE_HINT_RE = re.compile(r"\bfile\b", re.IGNORECASE)

_RISKY_SUFFIXES = {
    ".exe", ".bat", ".cmd", ".com", ".msi", ".ps1", ".vbs", ".vbe", ".js", ".jse",
    ".wsf", ".wsh", ".scr", ".lnk", ".pif", ".reg",
}

HELP_TEXT = (
    "Things you can say:\n"
    "• open notepad  ·  open calculator  ·  open chrome\n"
    "• open C:\\path\\to\\file.pdf  (or click Open a file…)\n"
    "• list windows\n"
    "• switch to <window name>  ·  close <window name>\n"
    "• screenshot  ·  lock pc\n"
    "• list apps  ·  list apps <word>  ·  open any installed app by name\n"
    "• find <name> (finds a folder or file)  ·  open <name> folder\n"
    "• open the <name> folder inside the <name> folder  ·  start powershell in <folder>  ·  "
    "start powershell there\n"
    "• type <command> there  ·  start opencode there by typing <command>  "
    "(only into a PowerShell BIT opened; asks first)\n"
    "• search the web for <words>  ·  open <name> website  ·  after a miss: it's a website  ·  "
    "it's a folder  ·  I meant <name>  ·  no\n"
    "• learn my pc (rescan apps and folders)  ·  what do you know  ·  "
    "remember that <what I said> means <what I meant>\n"
    "• start claude code  ·  start opencode  (types the launcher into your PowerShell; edit launchers.json to add more)\n"
    "• open previously opened apps\n"
    "• several steps at once: open edge then open facebook  ·  open file explorer, edge and word\n"
    "• new tab  ·  close tab  ·  reopen tab  ·  next tab  ·  previous tab  ·  tab 3\n"
    "• refresh  ·  hard refresh  ·  back  ·  forward  ·  new window  ·  incognito  ·  history\n"
    "• search <words>  (types into the browser's address bar)\n"
    "• help\n"
    "Hold Space to talk once voice is set up. With the optional local brain, natural "
    "requests like \"open the calculator for me\" and short chat also work.\n"
    "Apps and files open with their usual Windows default. Closing, locking, and executable files ask first.\n"
    "BIT refuses destructive actions (delete, wipe, uninstall, shut down, clear data) and asks "
    "first before typing into a PowerShell or terminal."
)


class JexterError(Exception):
    """A command could not be carried out; the message is safe to show the user."""


@dataclass(frozen=True)
class Command:
    kind: str
    target: str = ""
    text: str = ""


@dataclass(frozen=True)
class WindowInfo:
    handle: int
    title: str


@dataclass(frozen=True)
class CommandResult:
    ok: bool
    message: str


def _unquote(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1].strip()
    return text


def _clean_target(raw: str) -> str:
    text = _unquote(raw).rstrip(".!?,;: ")
    text = re.sub(r"^(?:the|my)\s+", "", text, count=1, flags=re.IGNORECASE)
    lowered = text.casefold()
    for suffix in (" window", " app", " application", " browser"):
        if lowered.endswith(suffix):
            text = text[: -len(suffix)].strip()
            break
    return text


def _looks_like_path(raw: str) -> bool:
    return "\\" in raw or "/" in raw or raw.startswith("~") or (len(raw) >= 2 and raw[1] == ":")


def normalize_voice_text(text: str) -> tuple[str, bool]:
    """Strip a leading wake phrase and sentence punctuation from a spoken command.

    Returns (cleaned text, whether a wake phrase was removed).
    """
    raw = " ".join(text.split()).strip()
    match = _WAKE_RE.match(raw)
    if match:
        raw = raw[match.end():].strip()
    raw = raw.rstrip(".!?,;: ").strip()
    return raw, match is not None


def _search_key(query: str) -> str:
    words = [w for w in re.findall(r"[a-z0-9._-]+", query.casefold()) if w not in _FILLER]
    return re.sub(r"[^a-z0-9]", "", "".join(words))


def _match_rank(key: str, name: str) -> int | None:
    """0 exact, 1 contains, 2 close spelling (typos like 'monorepose'); None for no match."""
    norm = re.sub(r"[^a-z0-9]", "", name.casefold())
    if not norm:
        return None
    if norm == key:
        return 0
    if len(key) >= 4 and key in norm:
        return 1
    if len(key) >= 5 and abs(len(norm) - len(key)) <= 2:
        if difflib.SequenceMatcher(None, key, norm).ratio() >= 0.85:
            return 2
    return None


def _search_roots() -> list[Path]:
    roots = [Path(f"{letter}:\\") for letter in string.ascii_uppercase if os.path.exists(f"{letter}:\\")]
    home = Path.home()
    if home.exists():
        roots.insert(0, home)  # ponytail: slow/offline network drives count against the budget
    return roots


def search_paths(
    query: str,
    *,
    budget: float = _SEARCH_BUDGET,
    roots: list[Path] | None = None,
    dirs_only: bool = False,
) -> list[tuple[int, Path]]:
    """Breadth-first name search; stops at the first depth that has hits. (rank, path), best first."""
    key = _search_key(query)
    if len(key) < 2:
        return []
    want_dir = dirs_only or bool(_FOLDER_HINT_RE.search(query))
    want_file = bool(_FILE_HINT_RE.search(query)) and not want_dir
    deadline = time.monotonic() + budget
    level = list(roots) if roots is not None else _search_roots()
    seen: set[str] = set()
    for _depth in range(_SEARCH_DEPTH + 1):
        hits: list[tuple[int, Path]] = []
        deeper: list[Path] = []
        for folder in level:
            if time.monotonic() > deadline:
                break
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for entry in entries:
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                path = Path(entry.path)
                marker = str(path).casefold()
                if marker in seen:
                    continue
                seen.add(marker)
                rank = _match_rank(key, entry.name)
                if rank is not None and not (want_dir and not is_dir) and not (want_file and is_dir):
                    hits.append((rank, path))
                if is_dir and entry.name.casefold() not in _SEARCH_SKIP and not entry.name.startswith("$"):
                    deeper.append(path)
        if hits:
            hits.sort(key=lambda hit: (hit[0], len(str(hit[1]))))
            return hits
        if time.monotonic() > deadline or not deeper:
            break
        level = deeper
    return []


_INSIDE_RE = re.compile(r"^(.+?)\s+(?:inside|in|under|within)\s+(?:of\s+)?(.+)$", re.IGNORECASE)
_HERE_WORDS = {
    "", "there", "it", "here", "that", "that path", "that folder", "that location",
    "this path", "this folder", "the same path", "the same folder",
}
_last_folder: Path | None = None  # ponytail: one remembered folder; "that path" means this one


def _remember(path: Path) -> None:
    global _last_folder
    if path.is_dir():
        _last_folder = path


def last_folder() -> Path | None:
    return _last_folder


def _pick_folder(query: str, roots: list[Path] | None) -> Path:
    hits = search_paths(query, roots=roots, dirs_only=True)
    where = f" inside {roots[0]}" if roots else ""
    if not hits:
        raise JexterError(f'I couldn\'t find a folder named "{query}"{where}.')
    best = [path for rank, path in hits if rank == hits[0][0]]
    if len(best) > 1:
        shown = "\n".join(f"• {path}" for path in best[:5])
        raise JexterError(f'Several folders match "{query}"{where}:\n{shown}\nGive me the full path.')
    return best[0]


def resolve_folder(spec: str) -> Path:
    """'ukayapp folder inside the monorepose folder' / a path / a name -> an existing folder."""
    raw = _unquote(spec).rstrip(".!?,;: ")
    try:
        path = Path(os.path.expandvars(raw)).expanduser()
        if raw and path.is_dir():
            return path
    except OSError:
        pass
    inside = _INSIDE_RE.match(raw)
    if inside:
        return _pick_folder(inside.group(1), [resolve_folder(inside.group(2))])
    return _pick_folder(raw, None)


def find_message(query: str) -> str:
    hits = search_paths(query)
    if not hits:
        raise JexterError(
            f'I couldn\'t find anything named "{query}" on your drives (searched a few levels '
            "deep, skipping Windows and Program Files)."
        )
    shown = hits[:8]
    lines = [f"• {path}  ({'folder' if path.is_dir() else 'file'})" for _rank, path in shown]
    extra = f"\n…and {len(hits) - len(shown)} more." if len(hits) > len(shown) else ""
    head = f'Found {len(hits)} match{"es" if len(hits) != 1 else ""} for "{query}":'
    return head + "\n" + "\n".join(lines) + extra + f'\nSay "open {query}" to open it.'


_REOPEN_APPS_RE = re.compile(
    r"^(?:re-?open|open|start|launch|restore|bring\s+back)\s+(?:all\s+)?(?:(?:my|the)\s+)?"
    r"(?:previously\s+opened|previous|last|earlier|recent|recently\s+(?:opened|used)|old|same)\s+"
    r"(?:apps?|applications?|programs?)$",
    re.IGNORECASE,
)
_HISTORY_MAX = 8


def _history_path(base: Path) -> Path:
    return Path(base) / "opened_apps.json"


def previous_apps(base: Path) -> list[str]:
    """Apps BIT opened before, oldest first (kept in BIT's own data folder)."""
    import json

    try:
        data = json.loads(_history_path(base).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(item) for item in data if isinstance(item, str)] if isinstance(data, list) else []


def record_opened(target: str, base: Path) -> bool:
    """Remember an app BIT just opened (apps only, not files, folders or websites)."""
    import json

    raw = _clean_target(_unquote(target))
    if not raw or _looks_like_path(raw):
        return False
    from . import jexter_control

    if raw.casefold() not in _ALIASES:
        try:
            if jexter_control.url_for(raw) or jexter_control.find_app(raw) is None:
                return False
        except JexterError:
            return False
    names = [n for n in previous_apps(base) if n.casefold() != raw.casefold()] + [raw]
    try:
        Path(base).mkdir(parents=True, exist_ok=True)
        _history_path(base).write_text(json.dumps(names[-_HISTORY_MAX:]), encoding="utf-8")
    except OSError:
        return False
    return True


def known_open_target(target: str) -> bool:
    """True when a brain-suggested open target is a known app alias or an existing path."""
    raw = _unquote(target)
    if not raw:
        return False
    if _ALIASES.get(raw.casefold()) is not None:
        return True
    if _ALIASES.get(_clean_target(raw).casefold()) is not None:
        return True
    try:
        if Path(os.path.expandvars(raw)).expanduser().exists():
            return True
    except OSError:
        return False
    if _looks_like_path(raw):
        return False
    from . import jexter_control

    if jexter_control.url_for(raw):
        return True
    try:
        if jexter_control.find_app(_clean_target(raw)) is not None:
            return True
    except JexterError:
        return False
    # "open monorepos folder": only search the disk when the words say folder/file/drive
    if _FOLDER_HINT_RE.search(raw) or _FILE_HINT_RE.search(raw):
        if _INSIDE_RE.match(raw):
            try:
                resolve_folder(raw)
            except JexterError:
                return False
            return True
        return bool(search_paths(raw, budget=1.5))
    return False


_SPLIT_RE = re.compile(r"\s*(?:,|;|\band\s+then\b|\bthen\b|\bafter\s+that\b|\band\b)\s*", re.IGNORECASE)
_OPEN_VERB_RE = re.compile(r"^(open|launch|start)\b", re.IGNORECASE)
_MAX_STEPS = 6
_POLITE_RE = re.compile(
    r"^(?:(?:hey\s+)?(?:can|could|would|will)\s+you\s+(?:please\s+)?|please\s+|"
    r"i\s+(?:want|need|would\s+like)\s+you\s+to\s+|go\s+ahead\s+and\s+)",
    re.IGNORECASE,
)
# kinds where "a and b" belongs to one command ("search cats and dogs"): never split
_WHOLE_LINE_KINDS = {
    "blocked", "teach", "find", "browser", "web", "learn",
}  # not shell_type: its typed text is already protected while splitting (see parse_plan)
# a piece starting with one of these is a sentence, not an app name: it never inherits "open"
_NOT_A_NAME = {
    "tell", "what", "what's", "how", "why", "who", "when", "where", "can", "could", "would", "play",
    "say", "give", "make", "is", "are", "do", "does", "i", "you", "we", "he", "she", "they", "hi",
    "hello", "hey", "thanks", "write", "explain", "show",
}
_FILLER_PIECES = {"please", "thanks", "thank you", "ok", "okay", "now", "too"}
_TYPING_TAIL_RE = re.compile(r"\s+by\s+typing\s+.+$", re.IGNORECASE)
_TYPE_THERE_RE = re.compile(
    r"\b(?:type|execute|enter)\s+.+?\s+(?:there|in\s+(?:that|the|this|it)"
    r"(?:\s+(?:power\s?shell|shell|terminal))?|in\s+(?:power\s?shell|shell|terminal))\s*$",
    re.IGNORECASE,
)


def parse_plan(text: str) -> list[Command]:
    """Split 'open edge then open facebook' / 'open files, edge and word' into ordered commands.

    A piece without its own verb inherits the last open/launch/start verb. If any piece is
    not a command, nothing is split and the whole line is parsed as one command (so
    a web search or find stays whole). A blocked piece blocks the whole plan.
    Polite openers ("can you", "please") are dropped first. Text after "by typing" is
    never split: it belongs to the step before it.
    """
    text = _POLITE_RE.sub("", text.strip(), count=1)
    text = re.sub(r"[\s,]+please\s*$", "", text, flags=re.IGNORECASE)
    single = parse_command(text)
    whole = [single] if single is not None else []
    tail = _TYPING_TAIL_RE.search(text)
    own = None if tail else _TYPE_THERE_RE.search(text)  # "type npm i and npm start there"
    cut = tail or own
    head = text[: cut.start()] if cut else text
    pieces = [piece.strip() for piece in _SPLIT_RE.split(head) if piece and piece.strip()]
    if tail and pieces:
        pieces[-1] += tail.group(0)
    elif own:
        pieces.append(own.group(0).strip())
    pieces = [p for p in pieces if p.casefold().strip(" .!?") not in _FILLER_PIECES]
    if len(pieces) < 2 or len(pieces) > _MAX_STEPS or (single and single.kind in _WHOLE_LINE_KINDS):
        return whole
    if single is not None and single.kind == "open":
        target = _unquote(single.target)
        try:
            one_thing = Path(os.path.expandvars(target)).expanduser().exists()
        except OSError:
            one_thing = False
        if one_thing:
            return whole  # e.g. "open black and white.txt" is one real thing
    plan: list[Command] = []
    verb = ""
    for piece in pieces:
        command = parse_command(piece)
        words = piece.casefold().split()
        if (
            (command is None or command.kind == "unknown")
            and verb
            and 0 < len(words) <= 4
            and words[0] not in _NOT_A_NAME
        ):
            command = parse_command(f"{verb} {piece}")  # "open edge, navicat" -> open navicat
        if command is None:
            continue
        if command.kind == "blocked":
            return [command]
        match = _OPEN_VERB_RE.match(piece)
        if match:
            verb = match.group(1)
        plan.append(command)  # an "unknown" piece stays in the plan; the runner skips it
    if not any(command.kind != "unknown" for command in plan):
        return whole  # nothing understood: let the caller treat the line as one sentence
    return plan


def depends_on_previous(command: Command) -> bool:
    """True for steps that act on the folder/shell an earlier step was meant to create."""
    if command.kind == "shell_type":
        return True
    return command.kind == "shell" and " ".join(command.target.casefold().split()) in _HERE_WORDS


_WEB_SEARCH_RE = re.compile(
    r"^(?:search\s+(?:the\s+)?(?:web|internet|online)\s+for|search\s+online\s+for|look\s*up|"
    r"google\s+search(?:\s+for)?|web\s+search(?:\s+for)?)\s+(.+)$",
    re.IGNORECASE,
)
_WEB_OPEN_RE = re.compile(
    r"^(?:open|go\s+to|visit|launch|show)\s+(.+?)\s+"
    r"(?:web\s?site|site|web\s?page|online|(?:in|on)\s+(?:the\s+|my\s+)?(?:web\s+)?browser)$",
    re.IGNORECASE,
)
_WEB_SKIP = {"it", "that", "this", "them", "the", "a", "an"}


def _parse_web(raw: str) -> Command | None:
    """'search the web for X' / 'open X website' -> a web search in the default browser."""
    line = " ".join(raw.split()).rstrip(".!?,;: ")
    match = _WEB_SEARCH_RE.match(line)
    query = match.group(1) if match else ""
    if not query:
        match = _WEB_OPEN_RE.match(line)
        if not match:
            return None
        query = _clean_target(match.group(1))
        from . import jexter_control

        if jexter_control.url_for(query):
            return Command("open", query, raw)  # "open gmail website" is just the site
    query = re.sub(r"(?:\s+(?:web\s?site|site|web\s?page|online))+$", "", _unquote(query).strip(), flags=re.IGNORECASE)
    if len(re.sub(r"[^a-z0-9]", "", query.casefold())) < 3 or query.casefold() in _WEB_SKIP:
        return None
    return Command("web", query, raw)


def parse_command(text: str) -> Command | None:
    """Map a typed line to a deterministic command; unknown input is returned for later fallback."""
    raw = text.strip()
    if not raw:
        return None
    from . import jexter_control  # lazy: that module imports this one

    blocked = jexter_control.blocked_reason(raw)
    if blocked:
        return Command("blocked", text=blocked)
    simple = " ".join(raw.casefold().split()).rstrip(".!?")
    if simple in _HELP_WORDS:
        return Command("help", text=raw)
    if simple in _LIST_WORDS:
        return Command("list_windows", text=raw)
    if simple in _LOCK_WORDS:
        return Command("lock", text=raw)
    if simple in _SCREENSHOT_WORDS:
        return Command("screenshot", text=raw)
    web = _parse_web(raw)
    if web is not None:
        return web
    control = jexter_control.parse_control(raw)
    if control is not None:
        return control
    if _REOPEN_APPS_RE.match(simple):
        return Command("reopen_apps", text=raw)
    match = _FIND_RE.match(" ".join(raw.split()).rstrip(".!?,;: "))
    if match and _search_key(match.group(1)):
        return Command("find", match.group(1).strip().strip("\"'"), raw)
    match = _OPEN_RE.match(raw)
    if match:
        target = match.group(1).strip().rstrip(".!?,;: ")
        if target:
            return Command("open", target, raw)
    match = _FOCUS_RE.match(raw)
    if match:
        target = _clean_target(match.group(1))
        if target:
            return Command("focus", target, raw)
    match = _CLOSE_RE.match(raw)
    if match:
        target = _clean_target(match.group(1))
        if target:
            return Command("close", target, raw)
    return Command("unknown", text=raw)


def confirmation_for(command: Command) -> str | None:
    """Return a confirmation question for actions that can lose work or run code."""
    if command.kind == "lock":
        return "Lock this PC?\n\nYou'll need to sign in again to get back in."
    if command.kind == "shell_type":
        return (
            "Type this into the BIT PowerShell and press Enter?\n\n"
            f"{command.text}\n\n"
            "It runs as you, with all your permissions. Only continue if you trust it."
        )
    if command.kind == "close":
        return (
            f'Close the window matching "{command.target}"?\n\n'
            "Unsaved work in that app may be lost."
        )
    if command.kind == "open":
        raw = _unquote(command.target)
        if _clean_target(raw).casefold() in _ALIASES:
            return None
        from . import jexter_control

        if jexter_control.url_for(raw):
            return None
        path = Path(os.path.expandvars(raw)).expanduser()
        try:
            exists = path.exists()
            risky_file = exists and path.is_file() and path.suffix.casefold() in _RISKY_SUFFIXES
        except OSError:
            exists = False
            risky_file = False
        if not exists and not _looks_like_path(raw):
            # a name that is an installed app (Start menu) is how you normally launch it: no warning
            try:
                if jexter_control.find_app(_clean_target(raw)) is not None:
                    return None
            except JexterError:
                return None  # several matches: open_target will ask for a clearer name
        risky_bare_name = (
            not exists and not _looks_like_path(raw) and Path(raw).suffix.casefold() in _RISKY_SUFFIXES
        )
        if risky_file or risky_bare_name:
            shown = str(path) if exists else raw
            return (
                f"Open this file?\n\n{shown}\n\n"
                "It can run code or change settings on this PC. Only continue if you trust it."
            )
    return None


# ------------------------------------------------------------------ Windows APIs


def _user32() -> Any:
    if sys.platform != "win32":
        raise JexterError("Window control is only available on Windows.")
    return ctypes.windll.user32


def list_open_windows() -> list[WindowInfo]:
    user32 = _user32()
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t)
    user32.EnumWindows.argtypes = [callback_type, ctypes.c_ssize_t]
    user32.EnumWindows.restype = ctypes.c_int
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.IsWindowVisible.restype = ctypes.c_int
    user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int

    windows: list[WindowInfo] = []

    def collect(hwnd: int, _lparam: int) -> int:
        if not user32.IsWindowVisible(hwnd):
            return 1
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return 1
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value.strip()
        if title:
            windows.append(WindowInfo(int(hwnd), title))
        return 1

    user32.EnumWindows(callback_type(collect), 0)
    return windows


def _choose_window(windows: list[WindowInfo], match: str) -> WindowInfo:
    needle = match.casefold()
    exact = [window for window in windows if window.title.casefold() == needle]
    if exact:
        return exact[0]
    partial = [window for window in windows if needle in window.title.casefold()]
    if not partial:
        raise JexterError(f'No open window matches "{match}". Type "list windows" to see them.')
    if len(partial) > 1:
        examples = ", ".join(f'"{window.title}"' for window in partial[:4])
        extra = f" and {len(partial) - 4} more" if len(partial) > 4 else ""
        raise JexterError(
            f'Several windows match "{match}": {examples}{extra}. Be more specific.'
        )
    return partial[0]


def focus_window(match: str) -> str:
    user32 = _user32()
    window = _choose_window(list_open_windows(), match)
    user32.IsIconic.argtypes = [ctypes.c_void_p]
    user32.IsIconic.restype = ctypes.c_int
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.ShowWindow.restype = ctypes.c_int
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    user32.SetForegroundWindow.restype = ctypes.c_int
    if user32.IsIconic(window.handle):
        user32.ShowWindow(window.handle, 9)  # SW_RESTORE
    if not user32.SetForegroundWindow(window.handle):
        raise JexterError(f'Windows would not bring "{window.title}" to the front.')
    return window.title


def close_window(match: str) -> str:
    user32 = _user32()
    window = _choose_window(list_open_windows(), match)
    user32.PostMessageW.argtypes = [
        ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
    ]
    user32.PostMessageW.restype = ctypes.c_int
    if not user32.PostMessageW(window.handle, 0x0010, 0, 0):  # WM_CLOSE
        raise JexterError(f'Couldn\'t ask "{window.title}" to close.')
    return window.title


def lock_screen() -> None:
    user32 = _user32()
    user32.LockWorkStation.restype = ctypes.c_int
    if not user32.LockWorkStation():
        raise JexterError("Windows didn't lock this PC.")


def _startfile(target: str) -> None:
    starter = getattr(os, "startfile", None)
    if starter is None:
        raise JexterError("Opening apps and files is only available on Windows.")
    try:
        starter(target)
    except OSError as exc:
        raise JexterError(f'Couldn\'t open "{target}": {exc.strerror or exc}') from exc


def open_target(target: str) -> str:
    raw = _unquote(target)
    if not raw:
        raise JexterError("Tell me what to open, for example: open notepad.")
    path = Path(os.path.expandvars(raw)).expanduser()
    try:
        exists = path.exists()
    except OSError:
        exists = False
    if exists:
        _startfile(str(path))
        _remember(path)
        return f'Opened "{path.name or path}".'
    alias = _ALIASES.get(_clean_target(raw).casefold())
    if alias is not None:
        command, name = alias
        _startfile(command)
        return f"Opened {name}."
    from . import jexter_control

    url = jexter_control.url_for(raw)
    if _looks_like_path(raw) and not url:
        raise JexterError(f'That path doesn\'t exist: "{raw}"')
    if url:
        _startfile(url)
        return f"Opened {url.split('//', 1)[1].split('/')[0]} in your browser."
    found = jexter_control.find_app(_clean_target(raw))
    if found is not None:
        _startfile(found[1])
        close_enough = re.sub(r"[^a-z0-9]", "", raw.casefold()) in re.sub(
            r"[^a-z0-9]", "", found[0].casefold()
        )
        note = "" if close_enough else (
            f' It was my closest match to "{raw}". If that is wrong, tell me what you meant.'
        )
        return f"Opened {found[0]}.{note}"
    try:
        _startfile(raw)
    except JexterError as exc:
        return _open_found(raw, exc)
    return f'Opened "{raw}".'


def _open_found(raw: str, original: JexterError) -> str:
    """Last resort for 'open monorepos folder': look the name up on disk, open the best match."""
    if _INSIDE_RE.match(raw):
        folder = resolve_folder(raw)  # "the ukayapp folder inside the monorepos folder"
        _startfile(str(folder))
        _remember(folder)
        return f'Opened "{folder}".'
    hits = search_paths(raw)
    if not hits:
        raise JexterError(
            f'"{raw}" doesn\'t look installed on this PC, and I couldn\'t find a folder or file '
            'with that name. If it is a website, say "it\'s a website" and I will search for it. '
            'Or type "list apps" to see what is installed, or give a full path or web address.'
        ) from original
    best = [path for rank, path in hits if rank == hits[0][0]]
    if len(best) > 1:
        shown = "\n".join(f"• {path}" for path in best[:5])
        raise JexterError(
            f'Several matches for "{raw}":\n{shown}\nGive me the full path of the one you want.'
        )
    path = best[0]
    if path.is_file() and path.suffix.casefold() in _RISKY_SUFFIXES:
        raise JexterError(
            f'Found {path}, but it can run code, so I won\'t open it by name. '
            "Say open with the full path if you trust it."
        )
    _startfile(str(path))
    _remember(path)
    return f'Opened "{path}".'


def execute_command(
    command: Command, *, capture: Callable[[], Path] | None = None
) -> CommandResult:
    try:
        if command.kind == "help":
            return CommandResult(True, HELP_TEXT)
        if command.kind == "list_windows":
            windows = list_open_windows()
            if not windows:
                return CommandResult(True, "No open windows found.")
            lines = [f"• {window.title}" for window in windows[:_MAX_LISTED_WINDOWS]]
            if len(windows) > _MAX_LISTED_WINDOWS:
                lines.append(f"…and {len(windows) - _MAX_LISTED_WINDOWS} more.")
            return CommandResult(True, f"Open windows ({len(windows)}):\n" + "\n".join(lines))
        if command.kind == "open":
            return CommandResult(True, open_target(command.target))
        if command.kind == "find":
            return CommandResult(True, find_message(command.target))
        if command.kind == "web":
            from . import jexter_control

            return CommandResult(True, jexter_control.open_search(command.target))
        if command.kind == "focus":
            return CommandResult(True, f'Switched to "{focus_window(command.target)}".')
        if command.kind == "close":
            return CommandResult(True, f'Close requested for "{close_window(command.target)}".')
        if command.kind == "lock":
            lock_screen()
            return CommandResult(True, "Locked this PC.")
        if command.kind == "screenshot":
            if capture is None:
                return CommandResult(False, "Taking a screenshot isn't available here.")
            return CommandResult(True, f'Saved screenshot to "{capture()}".')
        from . import jexter_control

        if command.kind in jexter_control.KINDS:
            return jexter_control.execute(command)
        return CommandResult(
            False, 'I don\'t know that command yet. Type "help" to see what I can do.'
        )
    except JexterError as exc:
        return CommandResult(False, str(exc))
    except OSError as exc:
        return CommandResult(False, f"Couldn't finish that: {exc.strerror or exc}")
