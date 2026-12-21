"""Cleaner: list files and folders by size, and delete them for good.

Stdlib only. Deleting here is permanent: no Recycle Bin, nothing to undo. Every delete goes
through cleaner_safety.refusal() again right before it runs, never follows links or
junctions (the link itself is removed, never what it points to), and keeps going past items
that are locked, reporting them at the end.
"""

from __future__ import annotations

import heapq
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import cleaner_safety as safety

_LINK_TAGS = {0xA000000C, 0xA0000003}  # symlink, mount point (junction)
_LARGEST_LIMIT = 300
Cancel = Callable[[], bool]


class Cancelled(Exception):
    """The user stopped the scan or delete."""


@dataclass(frozen=True)
class Item:
    path: Path
    name: str
    is_dir: bool
    size: int
    modified: float


@dataclass
class DeletePreview:
    entries: list[tuple[Path, int, int, bool]] = field(default_factory=list)  # path, bytes, files, is_dir
    refused: list[tuple[Path, str]] = field(default_factory=list)
    total_bytes: int = 0
    total_files: int = 0
    sensitive_files: int = 0
    cloud: bool = False


@dataclass
class DeleteResult:
    deleted: list[Path] = field(default_factory=list)
    failed: list[tuple[Path, str]] = field(default_factory=list)
    freed: int = 0


def is_link(entry: os.DirEntry) -> bool:
    try:
        if entry.is_symlink():
            return True
        junction = getattr(entry, "is_junction", None)
        if junction is not None and junction():
            return True
        return getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0) in _LINK_TAGS
    except OSError:
        return True  # can't tell: treat as a link, which is never followed or listed


def _check(cancel: Cancel | None) -> None:
    if cancel is not None and cancel():
        raise Cancelled


def tree_size(path: str | Path, cancel: Cancel | None = None) -> tuple[int, int]:
    """(bytes, file count) under a folder. Links are not followed."""
    total = files = 0
    stack = [str(path)]
    while stack:
        _check(cancel)
        try:
            iterator = os.scandir(stack.pop())
        except OSError:
            continue
        with iterator:
            for entry in iterator:
                try:
                    if is_link(entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    else:
                        total += entry.stat(follow_symlinks=False).st_size
                        files += 1
                except OSError:
                    continue
    return total, files


def list_items(
    folder: str | Path,
    cancel: Cancel | None = None,
    emit: Callable[[Item], None] | None = None,
) -> list[Item]:
    """Direct children of a folder with sizes (folders sized recursively), biggest first.

    Protected, sensitive, system, and link entries are left out. emit() gets each item as soon
    as its size is known so a UI can fill in while big folders are still being measured.
    """
    items: list[Item] = []
    try:
        iterator = os.scandir(folder)
    except OSError as exc:
        raise OSError(f"Couldn't open {folder}: {exc.strerror or exc}") from exc
    with iterator:
        entries = list(iterator)
    for entry in entries:
        _check(cancel)
        try:
            if is_link(entry):
                continue
            info = entry.stat(follow_symlinks=False)
            if not safety.is_listable(entry.path, getattr(info, "st_file_attributes", 0)):
                continue
            is_dir = entry.is_dir(follow_symlinks=False)
            size = tree_size(entry.path, cancel)[0] if is_dir else info.st_size
        except OSError:
            continue
        item = Item(Path(entry.path), entry.name, is_dir, size, info.st_mtime)
        items.append(item)
        if emit is not None:
            emit(item)
    items.sort(key=lambda item: item.size, reverse=True)
    return items


def largest_files(
    folder: str | Path,
    limit: int = _LARGEST_LIMIT,
    cancel: Cancel | None = None,
    progress: Callable[[int], None] | None = None,
) -> list[Item]:
    """The biggest files at any depth under a folder, biggest first."""
    heap: list[tuple[int, int, Item]] = []
    seen = 0
    stack = [str(folder)]
    while stack:
        _check(cancel)
        try:
            iterator = os.scandir(stack.pop())
        except OSError:
            continue
        with iterator:
            for entry in iterator:
                try:
                    if is_link(entry):
                        continue
                    info = entry.stat(follow_symlinks=False)
                    if not safety.is_listable(entry.path, getattr(info, "st_file_attributes", 0)):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                        continue
                except OSError:
                    continue
                seen += 1
                item = Item(Path(entry.path), entry.name, False, info.st_size, info.st_mtime)
                if len(heap) < limit:
                    heapq.heappush(heap, (item.size, seen, item))
                else:
                    heapq.heappushpop(heap, (item.size, seen, item))
        if progress is not None and seen % 500 < 50:
            progress(seen)
    return [entry[2] for entry in sorted(heap, key=lambda e: e[0], reverse=True)]


def count_sensitive(path: str | Path, cancel: Cancel | None = None) -> int:
    """Files under a folder that look like keys, credentials, or logins (shown as a warning)."""
    if not Path(path).is_dir():
        return 1 if safety.is_sensitive_name(Path(path).name) else 0
    count = 0
    stack = [str(path)]
    while stack:
        _check(cancel)
        try:
            iterator = os.scandir(stack.pop())
        except OSError:
            continue
        with iterator:
            for entry in iterator:
                try:
                    if is_link(entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                        count += 1 if safety.is_sensitive_dir_name(entry.name) else 0
                    elif safety.is_sensitive_name(entry.name):
                        count += 1
                except OSError:
                    continue
    return count


def preview_delete(paths: list[Path], cancel: Cancel | None = None) -> DeletePreview:
    """What a delete would remove, so the user can confirm with real numbers."""
    preview = DeletePreview()
    for path in paths:
        _check(cancel)
        reason = safety.refusal(path)
        if reason:
            preview.refused.append((path, reason))
            continue
        if not os.path.lexists(path):
            preview.refused.append((path, "it no longer exists"))
            continue
        is_dir = path.is_dir() and not path.is_symlink()
        size, files = tree_size(path, cancel) if is_dir else (_file_size(path), 1)
        preview.entries.append((path, size, files, is_dir))
        preview.total_bytes += size
        preview.total_files += files
        preview.sensitive_files += count_sensitive(path, cancel)
        preview.cloud = preview.cloud or safety.in_cloud_folder(path)
    return preview


def _file_size(path: Path) -> int:
    try:
        return path.lstat().st_size
    except OSError:
        return 0


# ------------------------------------------------------------------ hard delete


def _long(path: str) -> str:
    path = os.path.abspath(path)
    return "\\\\?\\" + path if os.name == "nt" and len(path) > 240 and not path.startswith("\\\\?\\") else path


def _unlink(path: str) -> None:
    try:
        os.unlink(_long(path))
    except PermissionError:
        os.chmod(_long(path), stat.S_IWRITE)  # read-only files: clear the flag and retry
        os.unlink(_long(path))


def _rmdir(path: str) -> None:
    try:
        os.rmdir(_long(path))
    except PermissionError:
        os.chmod(_long(path), stat.S_IWRITE)
        os.rmdir(_long(path))


def _remove_tree(path: str, errors: list[str]) -> None:
    """Delete a file, link, or folder tree. Never descends into links. Collects errors."""
    try:
        info = os.lstat(_long(path))
    except OSError as exc:
        errors.append(f"{path}: {exc.strerror or exc}")
        return
    is_link_like = stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) in _LINK_TAGS
    if not stat.S_ISDIR(info.st_mode) and not is_link_like:
        _try(_unlink, path, errors)
        return
    if is_link_like:
        _try(_rmdir if stat.S_ISDIR(info.st_mode) else _unlink, path, errors)
        return
    stack: list[tuple[str, bool]] = [(path, False)]
    while stack:
        current, visited = stack.pop()
        if visited:
            _try(_rmdir, current, errors)
            continue
        stack.append((current, True))
        try:
            iterator = os.scandir(_long(current))
        except OSError as exc:
            errors.append(f"{current}: {exc.strerror or exc}")
            continue
        with iterator:
            for entry in iterator:
                child = os.path.join(current, entry.name)
                if is_link(entry):
                    _try(_rmdir if entry.is_dir(follow_symlinks=False) or _is_dir_link(entry) else _unlink, child, errors)
                elif entry.is_dir(follow_symlinks=False):
                    stack.append((child, False))
                else:
                    _try(_unlink, child, errors)


def _is_dir_link(entry: os.DirEntry) -> bool:
    try:
        return bool(entry.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY)
    except (OSError, AttributeError):
        return False


def _try(action: Callable[[str], None], path: str, errors: list[str]) -> None:
    try:
        action(path)
    except OSError as exc:
        errors.append(f"{path}: {exc.strerror or exc}")


def hard_delete(
    paths: list[Path],
    cancel: Cancel | None = None,
    progress: Callable[[str], None] | None = None,
) -> DeleteResult:
    """Permanently delete each path. Refused, locked, or missing paths are reported, not fatal."""
    result = DeleteResult()
    for path in paths:
        if cancel is not None and cancel():
            result.failed.append((path, "stopped before this item"))
            continue
        reason = safety.refusal(path)
        if reason:
            result.failed.append((path, f"not deleted: {reason}"))
            continue
        if progress is not None:
            progress(f"Deleting {path.name or path}…")
        before = 0
        try:
            before = tree_size(path)[0] if path.is_dir() and not path.is_symlink() else _file_size(path)
        except OSError:
            pass
        errors: list[str] = []
        _remove_tree(str(path), errors)
        if os.path.lexists(path):
            detail = errors[0] if errors else "still exists"
            more = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
            result.failed.append((path, f"couldn't remove everything: {detail}{more}"))
        else:
            result.deleted.append(path)
        result.freed += max(0, before - (tree_size(path)[0] if path.is_dir() else 0))
    return result
