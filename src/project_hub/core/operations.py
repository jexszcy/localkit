"""Applying organization plans with a persistent undo journal."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .models import OrganizationPlan, OrganizerError
from .planner import _is_safe_existing_dir, _path_taken, resolve_unique_target, validate_root

JOURNAL_VERSION = 1
_JOURNAL_PREFIX = "undo-"


@dataclass(frozen=True)
class MoveFailure:
    source: Path
    reason: str


@dataclass(frozen=True)
class ApplyResult:
    moved: int
    failures: tuple[MoveFailure, ...]
    journal_path: Path | None
    folders_touched: tuple[str, ...]


@dataclass(frozen=True)
class UndoInfo:
    journal_path: Path
    created: str
    root: Path
    file_count: int
    mode: str


@dataclass(frozen=True)
class UndoResult:
    restored: int
    failures: tuple[MoveFailure, ...]
    root: Path
    remaining_journal: Path | None


def default_journal_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "ProjectHub" / "undo"
    return Path.home() / ".local" / "share" / "ProjectHub" / "undo"


def _os_reason(exc: OSError) -> str:
    return (exc.strerror or str(exc) or exc.__class__.__name__).strip()


def _journal_files(journal_dir: Path) -> list[Path]:
    try:
        return sorted(
            (p for p in journal_dir.iterdir() if p.is_file() and p.name.startswith(_JOURNAL_PREFIX) and p.suffix == ".json"),
            key=lambda p: p.name,
            reverse=True,
        )
    except OSError:
        return []


def _parse_journal(path: Path) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("version") != JOURNAL_VERSION:
        return None
    if not isinstance(payload.get("root"), str) or not isinstance(payload.get("moves"), list) or not payload["moves"]:
        return None
    root = Path(os.path.abspath(payload["root"]))
    if root.exists() and root.resolve() != root:
        root = root.resolve()
    moves: list[dict[str, str]] = []
    for item in payload["moves"]:
        if not isinstance(item, dict) or not isinstance(item.get("from"), str) or not isinstance(item.get("to"), str):
            return None
        source = Path(os.path.abspath(item["from"]))
        destination = Path(os.path.abspath(item["to"]))
        if source.parent != root or destination == root or not destination.is_relative_to(root):
            return None
        moves.append({"from": str(source), "to": str(destination)})
    created_dirs: list[str] = []
    for item in payload.get("created_dirs", []):
        if not isinstance(item, str):
            return None
        directory = Path(os.path.abspath(item))
        if directory == root or not directory.is_relative_to(root):
            return None
        created_dirs.append(str(directory))
    return {
        "version": JOURNAL_VERSION,
        "created": str(payload.get("created", "")),
        "root": str(root),
        "mode": str(payload.get("mode", "")),
        "moves": moves,
        "created_dirs": created_dirs,
    }


def _undo_info(path: Path, payload: dict) -> UndoInfo:
    return UndoInfo(
        journal_path=path,
        created=payload["created"],
        root=Path(payload["root"]),
        file_count=len(payload["moves"]),
        mode=payload["mode"],
    )


def latest_undo(journal_dir: Path | None = None) -> UndoInfo | None:
    """Return the newest valid undo batch, or None."""
    directory = journal_dir if journal_dir is not None else default_journal_dir()
    for path in _journal_files(directory):
        payload = _parse_journal(path)
        if payload is not None:
            return _undo_info(path, payload)
    return None


def _write_new_journal(directory: Path, payload: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    name = f"{_JOURNAL_PREFIX}{now:%Y%m%d-%H%M%S-%f}-{uuid.uuid4().hex[:8]}.json"
    path = directory / name
    temp = directory / f".{name}.tmp"
    temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(temp, path)
    return path


def _rewrite_journal(path: Path, payload: dict) -> None:
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(temp, path)


def _remove_empty_dirs(directories: list[Path], root: Path) -> None:
    for directory in sorted(set(directories), key=lambda p: len(p.parts), reverse=True):
        if directory == root or directory.is_symlink():
            continue
        is_junction = getattr(os.path, "isjunction", None)
        if is_junction is not None and is_junction(directory):
            continue
        try:
            directory.rmdir()
        except OSError:
            pass


def _ensure_group_dir(group_dir: Path, root: Path) -> bool:
    """Create a direct child directory if missing. Returns True when this call created it."""
    if group_dir.parent != root:
        raise OSError("Unsafe destination folder")
    if _path_taken(group_dir) or os.path.lexists(group_dir):
        if not _is_safe_existing_dir(group_dir):
            raise OSError("Destination is blocked by a file or link")
        return False
    os.mkdir(group_dir)
    return True


def _rollback_successful_moves(records: list[dict[str, str]]) -> list[str]:
    problems: list[str] = []
    for record in reversed(records):
        source = Path(record["from"])
        destination = Path(record["to"])
        try:
            if os.path.lexists(source):
                raise OSError("original path is occupied")
            os.rename(destination, source)
        except OSError as exc:
            problems.append(f"{source.name}: {_os_reason(exc)}")
    return problems


def apply_plan(plan: OrganizationPlan, *, journal_dir: Path | None = None) -> ApplyResult:
    """Move files according to a plan. Successful moves are recorded for undo."""
    if not plan.moves:
        return ApplyResult(0, (), None, ())

    root = plan.root
    try:
        resolved_root = validate_root(root)
    except OrganizerError as exc:
        return ApplyResult(
            0,
            tuple(MoveFailure(move.source, str(exc)) for move in plan.moves),
            None,
            (),
        )
    if resolved_root != root:
        return ApplyResult(
            0,
            tuple(MoveFailure(move.source, "The folder changed while the plan was being prepared.") for move in plan.moves),
            None,
            (),
        )

    failures: list[MoveFailure] = []
    records: list[dict[str, str]] = []
    created_dirs: list[Path] = []
    created_set: set[Path] = set()
    touched: list[str] = []

    for move in plan.moves:
        source = move.source
        group_dir = move.target.parent
        try:
            if source.parent != root:
                raise OSError("Source is outside the selected folder")
            if source.is_symlink():
                raise OSError("Links are not moved")
            if not source.is_file():
                raise OSError("File is no longer there")
            if _ensure_group_dir(group_dir, root):
                if group_dir not in created_set:
                    created_set.add(group_dir)
                    created_dirs.append(group_dir)
            if _path_taken(move.target):
                target = resolve_unique_target(group_dir, source.name)
            else:
                target = move.target
            os.rename(source, target)
        except OSError as exc:
            failures.append(MoveFailure(source, _os_reason(exc)))
            continue
        records.append({"from": str(source), "to": str(target)})
        folder_name = group_dir.name
        if folder_name not in touched:
            touched.append(folder_name)

    if not records:
        _remove_empty_dirs(created_dirs, root)
        return ApplyResult(0, tuple(failures), None, ())

    surviving_dirs = [
        str(directory) for directory in created_dirs
        if directory.is_dir() and not directory.is_symlink()
    ]
    payload = {
        "version": JOURNAL_VERSION,
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "root": str(root),
        "mode": plan.mode.value,
        "moves": records,
        "created_dirs": surviving_dirs,
    }
    directory = journal_dir if journal_dir is not None else default_journal_dir()
    try:
        journal_path = _write_new_journal(directory, payload)
    except OSError as exc:
        rollback_problems = _rollback_successful_moves(records)
        _remove_empty_dirs(created_dirs, root)
        if rollback_problems:
            raise OrganizerError(
                "The undo record could not be saved and some files could not be put back. "
                f"Details: {'; '.join(rollback_problems[:3])}"
            ) from exc
        raise OrganizerError(
            "The undo record could not be saved, so no files were moved. "
            f"Check access to {directory}."
        ) from exc

    return ApplyResult(len(records), tuple(failures), journal_path, tuple(touched))


def undo_latest(journal_dir: Path | None = None) -> UndoResult:
    """Undo the newest recorded batch. Raises OrganizerError on conflicts."""
    directory = journal_dir if journal_dir is not None else default_journal_dir()
    for journal_path in _journal_files(directory):
        payload = _parse_journal(journal_path)
        if payload is None:
            continue
        return _undo_payload(journal_path, payload)
    raise OrganizerError("There is nothing to undo.")


def _undo_payload(journal_path: Path, payload: dict) -> UndoResult:
    root = Path(payload["root"])
    try:
        resolved_root = validate_root(root)
    except OrganizerError as exc:
        raise OrganizerError(f"Cannot undo: {exc}") from exc

    records: list[dict[str, str]] = payload["moves"]

    # Preflight everything first so a conflict never leaves a half-undone batch.
    for record in records:
        source = Path(record["from"])
        destination = Path(record["to"])
        # A rename that only changed letter case "exists" under both spellings on Windows.
        case_only = str(source).casefold() == str(destination).casefold()
        if os.path.lexists(source) and not case_only:
            raise OrganizerError(
                f"Cannot undo: {source} already exists again. Move or rename it first."
            )
        if destination.is_symlink() or not destination.is_file():
            raise OrganizerError(
                f"Cannot undo: {destination} is no longer there. Put it back first."
            )
        if not destination.resolve().is_relative_to(resolved_root):
            raise OrganizerError(
                f"Cannot undo: {destination} now points outside the original folder."
            )

    restored = 0
    failures: list[MoveFailure] = []
    remaining: list[dict[str, str]] = []
    for record in reversed(records):
        source = Path(record["from"])
        destination = Path(record["to"])
        try:
            os.rename(destination, source)
            restored += 1
        except OSError as exc:
            failures.append(MoveFailure(source, _os_reason(exc)))
            remaining.append(record)

    if remaining:
        remaining.reverse()
        updated = dict(payload)
        updated["moves"] = remaining
        try:
            _rewrite_journal(journal_path, updated)
        except OSError as exc:
            raise OrganizerError(
                f"Restored {restored} file(s), but the undo record could not be updated: {_os_reason(exc)}"
            ) from exc
        return UndoResult(restored, tuple(failures), root, journal_path)

    try:
        journal_path.unlink()
    except OSError:
        pass
    _remove_empty_dirs([Path(item) for item in payload.get("created_dirs", [])], root)
    return UndoResult(restored, (), root, None)
