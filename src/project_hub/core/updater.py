"""Optional in-app update from the project's GitHub releases.

Second module (with jexter_downloads) allowed to use the network. It only asks GitHub
for the latest release, only offers a newer SemVer that carries a SHA-256, downloads
after the user clicks "Update now", verifies size and checksum, then swaps the exe.
Turn it off with the home page checkbox (stored in %LOCALAPPDATA%\\ProjectHub\\update.json).
Offline or any failure is silent: no banner appears.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .. import __version__
from . import jexter_downloads as downloads

LATEST_URL = "https://api.github.com/repos/jexszcy/localkit/releases/latest"
ASSET_PREFIX = "https://github.com/jexszcy/localkit/releases/download/"
EXE_ASSET = "LocalKit.exe"
_USER_AGENT = "LocalKit-Updater/1"
_HEX64 = re.compile(r"\b[0-9a-fA-F]{64}\b")

Fetch = Callable[[str], bytes]


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    url: str
    size: int
    sha256: str
    notes: str = ""


def parse_version(text: str) -> tuple[int, int, int] | None:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT, "Accept": "application/vnd.github+json"}
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        return response.read(2 * 1024 * 1024)


def check_latest(current: str = __version__, fetch: Fetch = _fetch) -> UpdateInfo | None:
    """The newer release to offer, or None (up to date, offline, or anything unverifiable)."""
    try:
        release = json.loads(fetch(LATEST_URL))
        if release.get("draft") or release.get("prerelease"):
            return None
        latest = parse_version(str(release.get("tag_name", "")))
        have = parse_version(current)
        if latest is None or have is None or latest <= have:
            return None
        assets = {str(a.get("name")): a for a in release.get("assets", [])}
        exe = assets.get(EXE_ASSET)
        if exe is None:
            return None
        url = str(exe.get("browser_download_url", ""))
        size = int(exe.get("size", 0))
        if not url.startswith(ASSET_PREFIX) or size <= 0:
            return None
        sha = str(exe.get("digest") or "").removeprefix("sha256:")
        if not _HEX64.fullmatch(sha):
            side = assets.get(EXE_ASSET + ".sha256")
            found = _HEX64.search(fetch(str(side["browser_download_url"])).decode("ascii", "ignore")) if side else None
            if side is None or not str(side["browser_download_url"]).startswith(ASSET_PREFIX) or found is None:
                return None
            sha = found.group(0)
        return UpdateInfo(".".join(map(str, latest)), url, size, sha.lower(), str(release.get("body") or ""))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None  # urllib errors are OSError; a failed check must never bother the user


# ------------------------------------------------------------------- install


def can_self_update() -> bool:
    return bool(getattr(sys, "frozen", False))


def current_exe() -> Path:
    return Path(sys.executable)


def _old_path(exe: Path) -> Path:
    return exe.with_name(exe.stem + ".old" + exe.suffix)


def new_path(exe: Path) -> Path:
    return exe.with_name(exe.stem + ".new" + exe.suffix)


def download_update(
    info: UpdateInfo,
    *,
    exe: Path | None = None,
    progress: downloads.Progress | None = None,
    cancelled: downloads.Cancelled | None = None,
) -> Path:
    target = new_path(exe or current_exe())
    downloads.download_file(
        info.url, target, size=info.size, sha256=info.sha256, progress=progress, cancelled=cancelled
    )
    return target


def install(new_exe: Path, exe: Path | None = None) -> None:
    """Swap the files. Windows lets a running exe be renamed, not overwritten."""
    exe = exe or current_exe()
    old = _old_path(exe)
    old.unlink(missing_ok=True)
    os.replace(exe, old)
    try:
        os.replace(new_exe, exe)
    except OSError:
        os.replace(old, exe)  # roll back so the app is never left without its exe
        raise


def relaunch(exe: Path | None = None) -> None:
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")  # child must not reuse our temp folder
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(exe or current_exe())], env=env, creationflags=flags, close_fds=True)


def cleanup_leftovers(exe: Path | None = None) -> None:
    exe = exe or current_exe()
    for leftover in (_old_path(exe), new_path(exe), new_path(exe).with_suffix(".exe.part")):
        try:
            leftover.unlink(missing_ok=True)
        except OSError:
            pass  # still locked by the exiting old process; next start removes it


# ------------------------------------------------------------------- setting


def settings_path(base: Path | None = None) -> Path:
    return downloads.data_dir(base).parent / "update.json" if base is None else Path(base) / "update.json"


def enabled(base: Path | None = None) -> bool:
    try:
        return bool(json.loads(settings_path(base).read_text(encoding="utf-8")).get("check", True))
    except (OSError, ValueError, AttributeError):
        return True


def set_enabled(value: bool, base: Path | None = None) -> None:
    path = settings_path(base)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"check": bool(value)}), encoding="utf-8")
    except OSError:
        pass
