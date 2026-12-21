"""What BIT knows about this PC: installed apps, folder names, and words you taught it.

Everything is read locally (Start menu / Get-StartApps and folder names) and saved as plain
JSON in BIT's own data folder, so you can open and edit it:
- machine_profile.json: apps and folders found at the last scan (rewritten on every scan)
- aliases.json: {"what I said": "what I meant"}, taught with "remember that X means Y"
Nothing leaves this PC.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import jexter_downloads as downloads

_MAX_ALIASES = 200
_MAX_PROFILE_FOLDERS = 300


def _file(name: str, base: Path | None) -> Path:
    return downloads.data_dir(base) / name


def _read(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def learn(base: Path | None = None) -> dict:
    """Scan apps and folders now (a few seconds), warm the caches, save the profile."""
    from . import jexter_control, jexter_vocab

    apps = jexter_control.installed_apps(refresh=True)
    names = jexter_vocab.vocabulary(refresh=True)
    profile = {
        "learned": time.strftime("%Y-%m-%d %H:%M:%S"),
        "apps": sorted(apps, key=str.casefold),
        "folders": [name for name, mtime in names if mtime > 0][:_MAX_PROFILE_FOLDERS],
    }
    _write(_file("machine_profile.json", base), profile)
    return profile


def load_profile(base: Path | None = None) -> dict:
    data = _read(_file("machine_profile.json", base))
    return data if isinstance(data, dict) else {}


def summary(base: Path | None = None) -> str:
    profile = load_profile(base)
    if not profile:
        return 'I haven\'t scanned this PC yet. Say "learn my pc" and I will.'
    apps, folders = profile.get("apps", []), profile.get("folders", [])
    aliases = load_aliases(base)
    taught = f"Words you taught me: {len(aliases)}"
    if aliases:
        taught += " (" + ", ".join(f'"{k}" = "{v}"' for k, v in list(aliases.items())[:4]) + ")"
    lines = [
        f"Last scan: {profile.get('learned', 'unknown')}.",
        f"I know {len(apps)} apps, for example: " + ", ".join(map(str, apps[:12])) + ("…" if len(apps) > 12 else ""),
        f"I know {len(folders)} folders, for example: " + ", ".join(map(str, folders[:8])) + ("…" if len(folders) > 8 else ""),
        taught + ".",
        'Say "learn my pc" to rescan, or "remember that <what I said> means <what I meant>".',
    ]
    return "\n".join(lines)


def load_aliases(base: Path | None = None) -> dict[str, str]:
    data = _read(_file("aliases.json", base))
    if not isinstance(data, dict):
        return {}
    return {str(k).casefold().strip(): str(v).strip() for k, v in data.items() if str(k).strip() and str(v).strip()}


def add_alias(heard: str, meant: str, base: Path | None = None) -> str:
    from .jexter import JexterError

    heard = " ".join(heard.casefold().split()).strip("\"'.,!? ")
    meant = " ".join(meant.split()).strip("\"'.,!? ")
    if not (3 <= len(heard) <= 60) or not (2 <= len(meant) <= 80):
        raise JexterError("Use short words, for example: remember that navigot means navicat.")
    if any(ord(ch) < 32 for ch in heard + meant):
        raise JexterError("I can only remember plain words.")
    aliases = load_aliases(base)
    if heard not in aliases and len(aliases) >= _MAX_ALIASES:
        raise JexterError(f"I already remember {_MAX_ALIASES} words. Edit aliases.json to remove some.")
    aliases[heard] = meant
    _write(_file("aliases.json", base), aliases)
    return f'Got it: when I hear "{heard}", I will understand "{meant}".'


def apply_aliases(text: str, aliases: dict[str, str]) -> str:
    """Replace each taught phrase (whole words, any case) with what you meant by it."""
    for heard, meant in sorted(aliases.items(), key=lambda item: -len(item[0])):
        pattern = r"(?<![A-Za-z0-9])" + r"\s+".join(map(re.escape, heard.split())) + r"(?![A-Za-z0-9])"
        text = re.sub(pattern, lambda _m, meant=meant: meant, text, flags=re.IGNORECASE)
    return text
