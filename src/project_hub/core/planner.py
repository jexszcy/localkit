"""Scanning folders and building non-destructive organization plans."""

from __future__ import annotations

import os
import re
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Callable

from .content import CONTENT_GROUP_ORDER, classify_file
from .filekinds import (
    BROAD_TYPE_ORDER,
    broad_file_type,
    file_extension,
    format_size,
    name_bucket,
    size_bucket,
)
from .models import (
    DirectoryListing,
    FileEntry,
    FolderEntry,
    OrganizationMode,
    OrganizationPlan,
    OrganizerError,
    PlanCancelled,
    PlannedMove,
    SkippedEntry,
    TreeEntry,
)

_WINDOWS_HIDDEN = 0x2
_WINDOWS_SYSTEM = 0x4
_INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_COMPOUND_SUFFIXES = (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst")

ProgressCallback = Callable[[int, int, str], None]


def _check_cancelled(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise PlanCancelled()


def validate_root(folder: str | Path) -> Path:
    """Resolve and validate a folder the user wants to organize."""
    raw = Path(folder).expanduser()
    try:
        root = raw.resolve(strict=True)
    except FileNotFoundError as exc:
        raise OrganizerError("That folder no longer exists.") from exc
    except OSError as exc:
        raise OrganizerError(f"That folder cannot be opened: {exc.strerror or exc}") from exc
    if not root.is_dir():
        raise OrganizerError("Choose a folder, not a file.")
    if root == Path(root.anchor):
        raise OrganizerError("Choose a folder inside a drive, not the drive root.")
    if os.name == "nt":
        system_root = Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve()
        if root == system_root or root.is_relative_to(system_root):
            raise OrganizerError("Windows system folders cannot be organized.")
    return root


def _stat_hidden(stat_result: os.stat_result) -> bool:
    attributes = getattr(stat_result, "st_file_attributes", 0)
    return bool(attributes & (_WINDOWS_HIDDEN | _WINDOWS_SYSTEM))


def _is_link(entry: os.DirEntry[str]) -> bool:
    try:
        if entry.is_symlink():
            return True
    except OSError:
        return True
    is_junction = getattr(entry, "is_junction", None)
    if is_junction is not None:
        try:
            if is_junction():
                return True
        except OSError:
            return True
    return False


def scan_directory(folder: str | Path) -> DirectoryListing:
    """List direct children of a folder. Hidden, system, linked, and unreadable items are skipped."""
    root = validate_root(folder)
    files: list[FileEntry] = []
    folders: list[FolderEntry] = []
    skipped: list[SkippedEntry] = []

    try:
        with os.scandir(root) as iterator:
            entries = list(iterator)
    except OSError as exc:
        raise OrganizerError(f"This folder cannot be read: {exc.strerror or exc}") from exc

    for entry in entries:
        name = entry.name
        if name.startswith("."):
            skipped.append(SkippedEntry(name, "Hidden"))
            continue
        try:
            stat_result = entry.stat(follow_symlinks=False)
        except OSError:
            skipped.append(SkippedEntry(name, "Unreadable"))
            continue
        if _stat_hidden(stat_result):
            skipped.append(SkippedEntry(name, "Hidden or system"))
            continue
        if _is_link(entry):
            skipped.append(SkippedEntry(name, "Link"))
            continue
        try:
            if entry.is_dir(follow_symlinks=False):
                folders.append(FolderEntry(entry.path, name, stat_result.st_mtime))
            elif entry.is_file(follow_symlinks=False):
                files.append(
                    FileEntry(
                        path=Path(entry.path),
                        name=name,
                        size=stat_result.st_size,
                        modified=stat_result.st_mtime,
                        extension=file_extension(Path(name)),
                    )
                )
            else:
                skipped.append(SkippedEntry(name, "Special item"))
        except OSError:
            skipped.append(SkippedEntry(name, "Unreadable"))

    files.sort(key=lambda item: item.name.casefold())
    folders.sort(key=lambda item: item.name.casefold())
    skipped.sort(key=lambda item: item.name.casefold())
    return DirectoryListing(root=root, files=tuple(files), folders=tuple(folders), skipped=tuple(skipped))


TREE_SCAN_LIMIT = 10_000


def scan_tree(
    folder: str | Path,
    *,
    limit: int = TREE_SCAN_LIMIT,
    cancel_event: Event | None = None,
) -> tuple[tuple[TreeEntry, ...], bool]:
    """List visible files and folders at every depth under folder, breadth-first.

    Hidden/system items, links, junctions, and unreadable entries are skipped. Stops after
    *limit* items so searching a huge folder tree cannot hang; returns (entries, truncated).
    Set *cancel_event* to stop early (the caller ignores a cancelled result).
    """
    root = Path(folder)
    entries: list[TreeEntry] = []
    queue: deque[tuple[Path, Path]] = deque([(root, Path())])
    while queue:
        if cancel_event is not None and cancel_event.is_set():
            return tuple(entries), True
        current, relative_dir = queue.popleft()
        try:
            with os.scandir(current) as iterator:
                children = sorted(iterator, key=lambda item: item.name.casefold())
        except OSError:
            continue
        for child in children:
            if cancel_event is not None and cancel_event.is_set():
                return tuple(entries), True
            name = child.name
            if name.startswith("."):
                continue
            try:
                stat_result = child.stat(follow_symlinks=False)
            except OSError:
                continue
            if _stat_hidden(stat_result) or _is_link(child):
                continue
            try:
                is_dir = child.is_dir(follow_symlinks=False)
                is_file = child.is_file(follow_symlinks=False)
            except OSError:
                continue
            if not (is_dir or is_file):
                continue
            if len(entries) >= limit:
                return tuple(entries), True
            path = Path(child.path)
            relative = relative_dir / name
            entries.append(
                TreeEntry(
                    path=path,
                    relative=str(relative),
                    name=name,
                    is_dir=is_dir,
                    size=0 if is_dir else stat_result.st_size,
                    modified=stat_result.st_mtime,
                )
            )
            if is_dir:
                queue.append((path, relative))
    return tuple(entries), False


def sanitize_group_name(group: str) -> str:
    """Make a string safe as a single folder name on Windows and POSIX."""
    cleaned = _INVALID_NAME_CHARS.sub("-", group).strip().rstrip(". ")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        cleaned = "Other Files"
    if cleaned.casefold() in _RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned[:80].rstrip(". ") or "Other Files"


def _path_taken(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _is_safe_existing_dir(path: Path) -> bool:
    if path.is_symlink():
        return False
    is_junction = getattr(os.path, "isjunction", None)
    if is_junction is not None:
        try:
            if is_junction(path):
                return False
        except OSError:
            return False
    return path.is_dir()


def _resolve_group_dirs(root: Path, ordered_groups: list[str]) -> dict[str, Path]:
    mapping: dict[str, Path] = {}
    used: set[str] = set()
    for group in ordered_groups:
        base = sanitize_group_name(group)
        candidate = root / base
        counter = 2
        while candidate.name.casefold() in used or (_path_taken(candidate) and not _is_safe_existing_dir(candidate)):
            candidate = root / f"{base} ({counter})"
            counter += 1
        used.add(candidate.name.casefold())
        mapping[group] = candidate
    return mapping


def _split_stem_suffix(name: str) -> tuple[str, str]:
    lower = name.lower()
    for compound in _COMPOUND_SUFFIXES:
        if lower.endswith(compound) and len(name) > len(compound):
            return name[: -len(compound)], name[-len(compound):]
    path = Path(name)
    return path.stem, path.suffix


def resolve_unique_target(directory: Path, filename: str, reserved: set[str] | None = None) -> Path:
    """Return a non-existing path in directory, adding ' (1)', ' (2)', ... when needed."""
    reserved = reserved if reserved is not None else set()
    candidate = directory / filename
    if not _path_taken(candidate) and candidate.as_posix().casefold() not in reserved:
        reserved.add(candidate.as_posix().casefold())
        return candidate
    stem, suffix = _split_stem_suffix(filename)
    counter = 1
    while True:
        candidate = directory / f"{stem} ({counter}){suffix}"
        if not _path_taken(candidate) and candidate.as_posix().casefold() not in reserved:
            reserved.add(candidate.as_posix().casefold())
            return candidate
        counter += 1


def _content_group_order(group: str) -> tuple[int, str]:
    try:
        return CONTENT_GROUP_ORDER.index(group), ""
    except ValueError:
        return len(CONTENT_GROUP_ORDER), group.casefold()


def _type_group_order(group: str) -> tuple[int, str]:
    try:
        return BROAD_TYPE_ORDER.index(group), ""
    except ValueError:
        return len(BROAD_TYPE_ORDER), group.casefold()


def _name_group_order(group: str) -> tuple[int, str]:
    if len(group) == 1 and group.isalpha():
        return ord(group) - ord("A"), ""
    if group == "0-9":
        return 26, ""
    return 27, group.casefold()


def _extension_group_order(group: str) -> tuple[int, str]:
    return (1, "") if group == "NO EXTENSION" else (0, group.casefold())


def _group_sort_key(mode: OrganizationMode, group: str) -> tuple[int, str]:
    if mode is OrganizationMode.CONTENT:
        return _content_group_order(group)
    if mode is OrganizationMode.FILE_TYPE:
        return _type_group_order(group)
    if mode is OrganizationMode.NAME:
        return _name_group_order(group)
    if mode is OrganizationMode.EXTENSION:
        return _extension_group_order(group)
    return 0, group.casefold()


def _group_and_reason(entry: FileEntry, mode: OrganizationMode) -> tuple[str, str]:
    if mode is OrganizationMode.CONTENT:
        decision = classify_file(entry.path)
        return decision.group, decision.reason
    if mode is OrganizationMode.FILE_TYPE:
        group = broad_file_type(entry.path)
        return group, f"File type: {group}"
    if mode is OrganizationMode.EXTENSION:
        if entry.extension:
            return entry.extension.upper(), f"Extension .{entry.extension}"
        return "NO EXTENSION", "No file extension"
    if mode is OrganizationMode.NAME:
        bucket = name_bucket(entry.name)
        if bucket == "#":
            return bucket, "Name starts with a symbol"
        return bucket, f"Name starts with {bucket}"
    if mode is OrganizationMode.MODIFIED:
        modified = datetime.fromtimestamp(entry.modified)
        return modified.strftime("%Y-%m"), f"Modified {modified.date().isoformat()}"
    size_group, _ = size_bucket(entry.size)
    return size_group, f"Size: {format_size(entry.size)}"


def build_plan(
    folder: str | Path,
    mode: OrganizationMode = OrganizationMode.CONTENT,
    *,
    cancel_event: Event | None = None,
    progress: ProgressCallback | None = None,
) -> OrganizationPlan:
    """Scan the folder and compute every move without touching the filesystem."""
    listing = scan_directory(folder)
    total = len(listing.files)
    grouped: dict[str, list[tuple[FileEntry, str]]] = defaultdict(list)

    for index, entry in enumerate(listing.files, start=1):
        _check_cancelled(cancel_event)
        group, reason = _group_and_reason(entry, mode)
        grouped[group].append((entry, reason))
        if progress is not None:
            progress(index, total, entry.name)

    _check_cancelled(cancel_event)
    ordered_groups = sorted(grouped, key=lambda group: _group_sort_key(mode, group))
    group_dirs = _resolve_group_dirs(listing.root, ordered_groups)

    reserved: set[str] = set()
    moves: list[PlannedMove] = []
    for group in ordered_groups:
        items = sorted(grouped[group], key=lambda item: item[0].name.casefold())
        directory = group_dirs[group]
        for entry, reason in items:
            target = resolve_unique_target(directory, entry.name, reserved)
            moves.append(PlannedMove(source=entry.path, group=group, target=target, reason=reason))

    return OrganizationPlan(
        root=listing.root,
        mode=mode,
        moves=tuple(moves),
        skipped_count=len(listing.skipped),
    )
