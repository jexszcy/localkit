"""Personal vocabulary for BIT's voice: your folder and app names.

Two local, stdlib-only helpers around the speech engine:
- prompt_hint(): recent folder names, appended to whisper's --prompt so it spells them right.
- correct(): fuzzy-fixes names whisper still got wrong ("hooker app" -> "UkayApp") by comparing
  spelling and a vowel-free sound skeleton against the names on this PC.
Nothing is stored or sent anywhere; names are re-read from disk (cached for a few minutes).
"""

from __future__ import annotations

import difflib
import os
import re
import string
import time
from pathlib import Path

from .jexter import _SEARCH_SKIP

_MIN_NAME = 4
_MAX_NAMES = 600
_SCAN_DEPTH = 3
_SCAN_BUDGET = 1.5
_CACHE_SECONDS = 600
_THRESHOLD = 0.85
_PROMPT_NAMES = 20
_PROMPT_CHARS = 220
_STOP = {
    "open", "launch", "start", "close", "find", "locate", "where", "show", "list", "switch", "focus",
    "the", "that", "this", "and", "then", "folder", "folders", "file", "files", "inside", "under",
    "within", "path", "there", "here", "type", "typing", "powershell", "windows", "window", "please",
    "can", "you", "for", "app", "apps", "screenshot", "help", "lock", "mouse", "click", "scroll",
    "move", "left", "right", "down", "up", "tab", "new", "my", "in", "of", "to", "it", "a",
}

_COMMON = {
    "documents", "downloads", "pictures", "desktop", "music", "videos", "projects", "tools", "users",
    "archives", "backups", "programs", "code", "other", "files", "temp", "tmp", "data", "work", "src",
    "spreadsheets", "mysql", "onedrive", "appdata", "public", "default", "lib", "bin", "docs",
}

_cache: tuple[float, list[tuple[str, float]]] | None = None


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.casefold())


def _skeleton(text: str) -> str:
    s = _letters(text).replace("ph", "f").replace("ck", "k").replace("q", "k").replace("x", "ks")
    s = re.sub(r"c(?![eiy])", "k", s)
    s = s.translate(str.maketrans("gdbvz", "ktpfs"))  # voiced/unvoiced pairs are easily confused
    return re.sub(r"[aeiouyh]", "", s)


def app_variants(name: str) -> list[str]:
    """Names someone would actually say: 'Navicat Premium 17' -> also 'Navicat Premium', 'Navicat'."""
    base = re.sub(r"\s*\(.*?\)|\s+v?\d[\d.]*$", "", name).strip() or name
    words = base.split()
    out = [name]
    if base != name:
        out.append(base)
    if len(words) >= 2 and len(_letters(words[0])) >= _MIN_NAME:
        out.append(words[0])
    return list(dict.fromkeys(out))


def _score(window: str, name: str) -> float:
    a, b = _letters(window), _letters(name)
    if not a or not b:
        return 0.0
    plain = difflib.SequenceMatcher(None, a, b).ratio()
    sa, sb = _skeleton(a), _skeleton(b)
    sound = difflib.SequenceMatcher(None, sa, sb).ratio() if min(len(sa), len(sb)) >= 3 else 0.0
    # sound alone may carry a match ("hooker app" ~ "UkayApp"), but only when spelling isn't far off
    return max(plain, 0.5 * plain + 0.5 * sound, sound if plain >= 0.45 else 0.0)


def _scan_folders() -> list[tuple[str, float]]:
    """(folder name, modified time) from drive roots and the home folder, a few levels deep."""
    deadline = time.monotonic() + _SCAN_BUDGET
    roots = [Path(f"{d}:\\") for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
    roots.insert(0, Path.home())
    found: dict[str, float] = {}
    level = roots
    for _ in range(_SCAN_DEPTH):
        deeper: list[Path] = []
        for folder in level:
            if time.monotonic() > deadline or len(found) >= _MAX_NAMES:
                return list(found.items())
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for entry in entries:
                name = entry.name
                if name.startswith(("$", ".")) or name.casefold() in _SEARCH_SKIP:
                    continue
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                    mtime = entry.stat().st_mtime
                except OSError:
                    continue
                if len(_letters(name)) >= _MIN_NAME:
                    found[name] = max(found.get(name, 0.0), mtime)
                deeper.append(Path(entry.path))
        level = deeper
    return list(found.items())


def _fixed_terms() -> list[str]:
    """Spoken terms that are always worth getting right: launcher names ("Claude Code")."""
    terms = ["Claude Code", "opencode"]
    try:
        from . import jexter_control

        terms += [k for k in jexter_control.launchers() if " " in k or len(k) >= _MIN_NAME]
    except Exception:  # vocabulary is a nicety
        pass
    return list(dict.fromkeys(terms))


def _installed_names() -> list[tuple[str, float]]:
    try:
        from . import jexter_control

        out: dict[str, float] = {}
        for app in jexter_control.installed_apps():
            for variant in app_variants(app):
                if len(_letters(variant)) >= _MIN_NAME:
                    out.setdefault(variant, 0.0)
        return list(out.items())
    except Exception:  # vocabulary is a nicety: never let it break voice
        return []


def vocabulary(*, refresh: bool = False) -> list[tuple[str, float]]:
    """Folder and app names, most recently modified first (apps after folders)."""
    global _cache
    now = time.monotonic()
    if _cache is not None and not refresh and now - _cache[0] < _CACHE_SECONDS:
        return _cache[1]
    folders = sorted(_scan_folders(), key=lambda item: -item[1])
    seen = {name.casefold() for name, _ in folders}
    apps = [item for item in _installed_names() if item[0].casefold() not in seen]
    fixed = [(term, 0.0) for term in _fixed_terms()]
    names = folders + fixed + apps
    _cache = (now, names)
    return names


_VENDOR_WORDS = {"microsoft", "windows", "google", "visual", "office", "intel", "nvidia", "amd", "realtek"}


def _fit(names: list[str], limit: int, count: int) -> list[str]:
    chosen: list[str] = []
    size = 0
    for name in names:
        if len(chosen) >= count or size + len(name) + 2 > limit:
            break
        chosen.append(name)
        size += len(name) + 2
    return chosen


def _brand_words(app_names: list[str]) -> list[str]:
    """Brand-like words from installed apps: one-word apps (Laragon), versioned products
    (Navicat Premium 17 -> Navicat), CamelCase/dotted names (GitHub, Node.js). Skips the generic
    Windows tool words (Install, Event, Start...) that would only crowd the prompt."""
    out: list[tuple[int, str]] = []  # versioned products first: they are the surest third-party names
    for app in app_names:
        words = app.split()
        if not words:
            continue
        word = words[0]
        brandy = len(words) == 1 or re.search(r"\d", app) or re.search(r"[a-z][A-Z]|[.-]", word)
        if (
            brandy and 5 <= len(word) <= 14 and re.fullmatch(r"[\w.-]+", word)
            and word.casefold() not in _COMMON and word.casefold() not in _VENDOR_WORDS
            and word.casefold() not in _STOP and "_" not in word
        ):
            out.append((0 if re.search(r"\d", app) else 1, word))
    return list(dict.fromkeys(word for _rank, word in sorted(out, key=lambda item: item[0])))


def prompt_hint(
    names: list[tuple[str, float]] | None = None,
    recent_apps: list[str] | None = None,
    app_names: list[str] | tuple[str, ...] = (),
) -> str:
    """Words for whisper's --prompt: apps you use, brand-like installed apps, recent folders.

    Distinctive names (Navicat, Laragon, UkayApp) are what whisper mishears; plain English
    names it already gets right, so those only fill leftover room.
    """
    names = vocabulary() if names is None else names
    apps = _fit(list(dict.fromkeys([*(recent_apps or []), *_brand_words(list(app_names))])), 260, 28)
    folders = [
        item for item in names
        if item[1] > 0 and re.fullmatch(r"[\w.-]+", item[0]) and item[0].casefold() not in _COMMON
    ]
    folders.sort(key=lambda item: (not re.search(r"[a-z][A-Z]|[-\d]", item[0]), -item[1]))
    chosen = _fit([name for name, _ in folders], _PROMPT_CHARS, _PROMPT_NAMES)
    parts = ["Say Claude Code, opencode."]
    if apps:
        parts.append(f"My apps: {', '.join(apps)}.")
    if chosen:
        parts.append(f"My folders: {', '.join(chosen)}.")
    return " ".join(parts)


def correct(
    text: str,
    names: list[tuple[str, float]] | None = None,
    aliases: dict[str, str] | None = None,
) -> str:
    """Apply taught words first, then replace 1-3 word spans that sound like a known name.

    aliases: {"navigot": "navicat"} from aliases.json; only used when passed in.
    """
    if aliases:
        from .jexter_machine import apply_aliases

        text = apply_aliases(text, aliases)
    names = vocabulary() if names is None else names
    words = text.split()
    if not words or not names:
        return text
    candidates: list[tuple[float, int, int, str]] = []
    for size in (3, 2, 1):
        for start in range(len(words) - size + 1):
            span = words[start : start + size]
            bare = [re.sub(r"[^A-Za-z0-9]", "", w).casefold() for w in span]
            edge_stop = {"app", "apps"}  # "hooker app" ends in a filler word that is part of the name
            if (
                all(w in _STOP or not w for w in bare)
                or (bare[0] in _STOP and bare[0] not in edge_stop)
                or (bare[-1] in _STOP and bare[-1] not in edge_stop)
                or len(_letters("".join(span))) < 4
            ):
                continue
            best_name, best = "", 0.0
            for name, _mtime in names:  # list is recent-first, so ties keep the recent one
                if _letters(name) == _letters("".join(span)):
                    best_name, best = "", 0.0  # already spelled right (modulo spacing/case): leave it
                    break
                value = _score(" ".join(span), name)
                if value > best:
                    best_name, best = name, value
            if best >= _THRESHOLD:
                candidates.append((best + 0.01 * size, start, start + size, best_name))
    taken: set[int] = set()
    chosen: list[tuple[int, int, str]] = []
    for _value, start, end, name in sorted(candidates, reverse=True):
        if taken & set(range(start, end)):
            continue
        taken.update(range(start, end))
        chosen.append((start, end, name))
    for start, end, name in sorted(chosen, reverse=True):
        tail = re.search(r"[.,!?;:]+$", words[end - 1])
        words[start:end] = [name + (tail.group(0) if tail else "")]
    return " ".join(words)
