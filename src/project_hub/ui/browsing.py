"""Filesystem listing and location helpers shared by the in-app browsers."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QMessageBox, QWidget


@dataclass(frozen=True)
class Entry:
    path: Path
    name: str
    is_dir: bool
    size: int
    modified: float


def plural(count: int, singular: str) -> str:
    return f"{count} {singular if count == 1 else singular + 's'}"


def list_entries(folder: Path) -> list[Entry]:
    """List direct folders and files, folders first. Links are skipped so browsing cannot loop."""
    entries: list[Entry] = []
    with os.scandir(folder) as iterator:
        for item in iterator:
            try:
                if item.is_dir(follow_symlinks=False):
                    stat = item.stat(follow_symlinks=False)
                    entries.append(Entry(Path(item.path), item.name, True, 0, stat.st_mtime))
                elif item.is_file(follow_symlinks=False):
                    stat = item.stat(follow_symlinks=False)
                    entries.append(Entry(Path(item.path), item.name, False, stat.st_size, stat.st_mtime))
            except OSError:
                continue
    entries.sort(key=lambda entry: (not entry.is_dir, entry.name.casefold()))
    return entries


def locations() -> list[tuple[str, str, str]]:
    return [
        ("home", "Home", QStandardPaths.writableLocation(QStandardPaths.StandardLocation.HomeLocation)),
        (
            "documents",
            "Documents",
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation),
        ),
        (
            "desktop",
            "Desktop",
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation),
        ),
        (
            "downloads",
            "Downloads",
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation),
        ),
    ]


def system_roots() -> list[Path]:
    try:
        drives = os.listdrives()  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        drives = []
    if drives:
        return [Path(drive) for drive in drives]
    return [Path("/")] if Path("/").is_dir() else [Path.home()]


def _startfile(target: str) -> None:
    starter = getattr(os, "startfile", None)
    if starter is None:
        raise OSError("Opening files with their default app is only available on Windows.")
    starter(target)


def open_with_default_app(parent: QWidget | None, target: Path) -> bool:
    """Open a file or folder through its Windows app association; show a clear error on failure."""
    name = target.name or str(target)
    if not target.exists():
        message = "It no longer exists."
    else:
        try:
            _startfile(str(target))
            return True
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1155:
                message = "Windows has no app set up to open this file type."
            else:
                message = exc.strerror or str(exc) or "Windows couldn't open it."
    QMessageBox.warning(parent, "Couldn't open", f'Couldn\'t open "{name}":\n{message}')
    return False
