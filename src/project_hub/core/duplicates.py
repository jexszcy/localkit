"""Find files with identical content, and delete the extra copies without losing the last one.

Stdlib only. Deleting goes through cleaner_files (permanent, re-checked by cleaner_safety).
Cloud-only placeholder files are skipped: reading one would make Windows download it.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import cleaner_safety as safety
from .cleaner_files import Cancelled, is_link

# OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS
_CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000
Cancel = Callable[[], bool]
Progress = Callable[[str], None]


@dataclass(frozen=True)
class Group:
    size: int
    paths: tuple[Path, ...]

    @property
    def wasted(self) -> int:
        return self.size * (len(self.paths) - 1)


@dataclass(frozen=True)
class ScanResult:
    groups: tuple[Group, ...]
    looked_at: int
    skipped: int  # unreadable or cloud-only


def _check(cancel: Cancel | None) -> None:
    if cancel is not None and cancel():
        raise Cancelled


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def find_duplicates(root: Path, cancel: Cancel | None = None, progress: Progress | None = None) -> ScanResult:
    """Group identical non-empty files under root, most wasted space first."""
    by_size: dict[int, list[Path]] = {}
    seen: set[tuple[int, int]] = set()
    looked = skipped = 0
    stack = [str(root)]
    while stack:
        _check(cancel)
        try:
            with os.scandir(stack.pop()) as iterator:
                entries = list(iterator)
        except OSError:
            skipped += 1
            continue
        for entry in entries:
            try:
                if is_link(entry):
                    continue
                info = entry.stat(follow_symlinks=False)
                attributes = getattr(info, "st_file_attributes", 0)
                if not safety.is_listable(entry.path, attributes):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
                    continue
                if attributes & _CLOUD_ONLY:
                    skipped += 1
                    continue
                full = os.stat(entry.path)  # scandir leaves st_ino empty on Windows
            except OSError:
                skipped += 1
                continue
            identity = (full.st_dev, full.st_ino)
            if full.st_size == 0 or (full.st_ino and identity in seen):
                continue  # empty, or another name for a file already counted (hard link)
            seen.add(identity)
            by_size.setdefault(full.st_size, []).append(Path(entry.path))
            looked += 1
            if progress and looked % 500 == 0:
                progress(f"Looked at {looked:,} files…")

    # ponytail: hashes every same-size file in full; add a first-64KB pre-check if big scans are slow
    candidates = [(size, paths) for size, paths in by_size.items() if len(paths) > 1]
    total = sum(len(paths) for _, paths in candidates)
    done = 0
    groups: list[Group] = []
    for size, paths in candidates:
        by_digest: dict[str, list[Path]] = {}
        for path in paths:
            _check(cancel)
            done += 1
            if progress:
                progress(f"Comparing file {done:,} of {total:,}: {path.name}")
            try:
                by_digest.setdefault(_digest(path), []).append(path)
            except OSError:
                skipped += 1
        # Shortest name first: "report.txt" is kept before "report copy.txt" or "report (2).txt".
        groups += [
            Group(size, tuple(sorted(same, key=lambda p: (len(p.name), str(p).casefold()))))
            for same in by_digest.values() if len(same) > 1
        ]
    groups.sort(key=lambda group: group.wasted, reverse=True)
    return ScanResult(tuple(groups), looked, skipped)


def safe_to_delete(
    groups: tuple[Group, ...], chosen: set[Path], cancel: Cancel | None = None
) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Of the ticked files, those that still match a copy that stays. Run right before deleting.

    Re-reads the files, so a copy that changed since the scan never costs the last good version.
    """
    ok: list[Path] = []
    refused: list[tuple[Path, str]] = []
    for group in groups:
        doomed = [path for path in group.paths if path in chosen]
        if not doomed:
            continue
        kept: set[str] = set()
        for path in group.paths:
            if path not in chosen:
                _check(cancel)
                try:
                    kept.add(_digest(path))
                except OSError:
                    continue
        for path in doomed:
            _check(cancel)
            try:
                if _digest(path) in kept:
                    ok.append(path)
                else:
                    refused.append((path, "no identical copy would be left"))
            except OSError as exc:
                refused.append((path, exc.strerror or "can't be read"))
    return ok, refused
