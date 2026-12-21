"""What the Cleaner must never list or delete.

Stdlib only. Two layers use this: the lists hide protected items so they can't even be
selected, and the delete step asks again right before touching anything (refusal()).
Protected means: Windows and program folders, system files, personal root folders (Documents
itself, the user profile...), anything holding keys, credentials or browser logins, and this
app's own files. Items inside personal folders (a file in Documents) are fine to delete.
"""

from __future__ import annotations

import fnmatch
import os
import sys
from functools import lru_cache
from pathlib import Path

FILE_ATTRIBUTE_SYSTEM = 0x4

_SYSTEM_FILE_NAMES = {
    "pagefile.sys", "hiberfil.sys", "swapfile.sys", "bootmgr", "bootnxt", "desktop.ini",
    "thumbs.db", "dumpstack.log", "dumpstack.log.tmp", "ntuser.dat", "ntuser.ini", "usrclass.dat",
}
_SENSITIVE_DIRS = {
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".password-store", "protect",
    "credentials", "crypto", "keychain", "keychains", "wallet", "wallets", "user data",
}
_SENSITIVE_FILES = (
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "*.pem", "*.key", "*.pfx", "*.p12",
    "*.ppk", "*.kdbx", "*.kdb", "*.keystore", "*.jks", "*.gpg", "*.pgp", "wallet.dat", ".env",
    ".env.*", ".netrc", "_netrc", "credentials", "credentials.*", "secrets.*", "secret.*",
    "login data*", "cookies*", "web data*", "logins.json", "key3.db", "key4.db", "cert9.db",
    "ntuser.dat*",
)


def _norm(path: object) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _env(name: str) -> str | None:
    value = os.environ.get(name)
    return _norm(value) if value else None


def _under(child: str, parent: str) -> bool:
    return child == parent or child.startswith(parent.rstrip("\\/") + os.sep)


@lru_cache(maxsize=1)
def protected_trees() -> tuple[str, ...]:
    """Folders where nothing, at any depth, may be deleted."""
    out: list[str] = []
    for var in ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData"):
        value = _env(var)
        if value:
            out.append(value)
    drive = os.environ.get("SystemDrive", "C:") + os.sep
    for name in ("System Volume Information", "$Recycle.Bin", "Recovery", "Boot", "EFI", "$WinREAgent"):
        out.append(_norm(Path(drive) / name))
    for var in ("LOCALAPPDATA", "APPDATA"):
        base = os.environ.get(var)
        if base:
            out += [_norm(Path(base) / "Microsoft"), _norm(Path(base) / "ProjectHub")]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        out.append(_norm(Path(local) / "Packages"))
    return tuple(dict.fromkeys(out))


@lru_cache(maxsize=1)
def app_trees() -> tuple[str, ...]:
    """This app's own files (and its Python). Can't be deleted or listed from inside, but the
    folders above them may be browsed, so a project folder that contains this app stays visible."""
    out = [_norm(Path(sys.executable).parent)]
    if not getattr(sys, "frozen", False):
        out.append(_norm(Path(__file__).resolve().parents[3]))
    return tuple(dict.fromkeys(out))


@lru_cache(maxsize=1)
def protected_exact() -> tuple[str, ...]:
    """Folders that may be browsed but never deleted themselves (their contents may be)."""
    home = Path.home()
    out = [_norm(home), _norm(home.parent), _norm(home / "AppData"), _norm(home / "AppData" / "Local"),
           _norm(home / "AppData" / "Roaming"), _norm(home / "AppData" / "LocalLow")]
    bases = [home]
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        value = os.environ.get(var)
        if value:
            bases.append(Path(value))
            out.append(_norm(value))
    for base in bases:
        for name in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music", "Favorites"):
            out.append(_norm(base / name))
    for var in ("TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
        value = _env(var)
        if value:
            out.append(value)
    return tuple(dict.fromkeys(out))


def refresh_cache() -> None:
    """Re-read environment-based locations (tests change them)."""
    protected_trees.cache_clear()
    protected_exact.cache_clear()
    app_trees.cache_clear()


def is_sensitive_name(name: str) -> bool:
    low = name.casefold()
    return low in _SYSTEM_FILE_NAMES or any(fnmatch.fnmatch(low, pattern) for pattern in _SENSITIVE_FILES)


def is_sensitive_dir_name(name: str) -> bool:
    return name.casefold() in _SENSITIVE_DIRS


def in_cloud_folder(path: object) -> bool:
    target = _norm(path)
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        base = _env(var)
        if base and _under(target, base):
            return True
    return False


def refusal(path: object, *, resolve: bool = True, listing: bool = False) -> str | None:
    """Why this path must not be listed or deleted, or None when it may be.

    resolve=True also checks where the parent really points (junctions), so a link can't
    smuggle a protected folder into a "harmless" path. Use it right before deleting.
    listing=True is the lenient check for showing a folder in a list: a folder that merely
    contains this app's files is shown (but can never be deleted).
    """
    raw = Path(str(path))
    if not raw.is_absolute():
        return "it is not a full path"
    candidates = {_norm(raw)}
    if resolve:
        try:
            candidates.add(_norm(os.path.join(os.path.realpath(raw.parent), raw.name)))
        except OSError:
            return "its location can't be checked"
    for cand in candidates:
        if os.path.dirname(cand) == cand or Path(cand).parent == Path(cand):
            return "it is a whole drive"
        for tree in protected_trees():
            if _under(cand, tree):
                return "it belongs to Windows, an installed program, or this app"
            if _under(tree, cand):
                return "it contains Windows, program, or app files"
        for tree in app_trees():
            if _under(cand, tree):
                return "it belongs to this app or its Python"
            if not listing and _under(tree, cand):
                return "it contains this app's own files"
        for exact in protected_exact():
            if cand == exact or _under(exact, cand):
                return "it is a system or personal root folder"
        if any(part.casefold() in _SENSITIVE_DIRS for part in Path(cand).parts):
            return "it holds keys, credentials, or logins"
    if is_sensitive_name(raw.name):
        return "it looks like a key, credential, login, or system file"
    return None


def is_listable(path: object, attributes: int = 0) -> bool:
    """Cheap check used while listing: hides everything refusal() would refuse, and system files."""
    if attributes & FILE_ATTRIBUTE_SYSTEM:
        return False
    return refusal(path, resolve=False, listing=True) is None
