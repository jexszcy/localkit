"""Bulk rename the files in one folder, with a preview and undo.

Stdlib only. The undo journal reuses the Files Organizer format but lives in its own folder,
so "Undo" in one tool never reverses the other's work.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import cleaner_safety as safety
from . import operations
from .models import OrganizerError

_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_TOKEN = re.compile(r"\{(name|date|n+)\}")
CASES = ("keep", "lower", "upper", "title")


@dataclass(frozen=True)
class Rules:
    pattern: str = "{name}"
    find: str = ""
    replace: str = ""
    case: str = "keep"
    start: int = 1


@dataclass(frozen=True)
class Rename:
    source: Path
    new_name: str
    problem: str = ""  # why it can't be applied; blank when fine

    @property
    def changes(self) -> bool:
        return self.new_name != self.source.name


def journal_dir() -> Path:
    return operations.default_journal_dir().with_name("rename-undo")


def list_files(folder: Path) -> list[Path]:
    """Plain files directly inside the folder. System, sensitive, and linked files are left out."""
    found: list[Path] = []
    with os.scandir(folder) as iterator:
        for entry in iterator:
            try:
                if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                    continue
                attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
            except OSError:
                continue
            if safety.is_listable(entry.path, attributes):
                found.append(Path(entry.path))
    return sorted(found, key=lambda path: path.name.casefold())


def _new_name(path: Path, rules: Rules, number: int) -> str:
    stem, suffix = path.stem, path.suffix
    if rules.find:
        stem = stem.replace(rules.find, rules.replace)

    def fill(match: re.Match[str]) -> str:
        token = match.group(1)
        if token == "name":
            return stem
        if token == "date":
            return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
        return str(number).zfill(len(token))

    result = _TOKEN.sub(fill, rules.pattern or "{name}")
    if rules.case != "keep":
        result = getattr(result, rules.case)()
    return result + suffix


def _name_problem(name: str, stem_given: str) -> str:
    if not stem_given.strip() or name in {".", ".."}:
        return "the new name is empty"
    if _BAD_CHARS.search(name):
        return 'names can\'t contain < > : " / \\ | ? *'
    if name != name.rstrip(" ."):
        return "names can't end with a space or a dot"
    if name.split(".")[0].strip().casefold() in _RESERVED:
        return "Windows reserves that name"
    if len(name) > 255:
        return "the name is too long"
    return ""


def plan(files: list[Path], rules: Rules) -> list[Rename]:
    """Proposed names in list order. Clashes are reported, never auto-resolved."""
    proposed = []
    for index, path in enumerate(files):
        name = _new_name(path, rules, rules.start + index)
        proposed.append((path, name, _name_problem(name, name.removesuffix(path.suffix))))
    wanted: dict[str, int] = {}
    for _, name, _problem in proposed:
        wanted[name.casefold()] = wanted.get(name.casefold(), 0) + 1
    out: list[Rename] = []
    for path, name, problem in proposed:
        if name != path.name and not problem:
            if wanted[name.casefold()] > 1:
                problem = "two files would get this name"
            elif name.casefold() != path.name.casefold() and os.path.lexists(path.with_name(name)):
                problem = "a file or folder with this name already exists"
        out.append(Rename(path, name, problem))
    return out


def apply(folder: Path, renames: list[Rename], *, journal: Path | None = None) -> tuple[int, list[tuple[Path, str]]]:
    """Rename everything that changes and has no problem. Returns (count, failures)."""
    records: list[dict[str, str]] = []
    failures: list[tuple[Path, str]] = []
    for item in renames:
        if not item.changes or item.problem:
            continue
        source, target = item.source, item.source.with_name(item.new_name)
        try:
            if source.parent != folder or not source.is_file() or source.is_symlink():
                raise OSError("the file is no longer there")
            if source.name.casefold() != target.name.casefold() and os.path.lexists(target):
                raise OSError("that name is now taken")
            os.rename(source, target)
        except OSError as exc:
            failures.append((source, exc.strerror or str(exc)))
            continue
        records.append({"from": str(source), "to": str(target)})
    if records:
        payload = {
            "version": operations.JOURNAL_VERSION,
            "created": datetime.now().astimezone().isoformat(timespec="seconds"),
            "root": str(folder),
            "mode": "rename",
            "moves": records,
            "created_dirs": [],
        }
        directory = journal or journal_dir()
        try:
            operations._write_new_journal(directory, payload)
        except OSError as exc:
            problems = operations._rollback_successful_moves(records)
            detail = f" Some could not be put back: {'; '.join(problems[:3])}" if problems else ""
            raise OrganizerError(f"The undo record could not be saved, so nothing was renamed.{detail}") from exc
    return len(records), failures


def can_undo(journal: Path | None = None) -> operations.UndoInfo | None:
    return operations.latest_undo(journal or journal_dir())


def undo(journal: Path | None = None) -> operations.UndoResult:
    return operations.undo_latest(journal or journal_dir())
