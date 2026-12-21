"""Offline archive tools: create ZIPs, browse, extract, and edit archives.

Only the standard library is used. ZIP archives can be created and edited;
TAR archives (plain, .gz, .bz2, .xz) can be browsed and extracted. RAR and 7z
need external tools and are deliberately not supported.
"""

from __future__ import annotations

import os
import re
import shutil
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Sequence

from .filekinds import file_extension

READ_SUFFIXES: tuple[str, ...] = (
    "zip",
    "tar",
    "tar.gz",
    "tgz",
    "tar.bz2",
    "tbz2",
    "tar.xz",
    "txz",
)
_TAR_SUFFIXES = {"tar", "tar.gz", "tgz", "tar.bz2", "tbz2", "tar.xz", "txz"}
_TAR_LABELS = {
    "tar": "TAR",
    "tar.gz": "TAR.GZ",
    "tgz": "TAR.GZ",
    "tar.bz2": "TAR.BZ2",
    "tbz2": "TAR.BZ2",
    "tar.xz": "TAR.XZ",
    "txz": "TAR.XZ",
}
_INVALID_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DRIVE = re.compile(r"^[A-Za-z]:")


class ArchiveError(Exception):
    """A user-facing problem with an archive."""


@dataclass(frozen=True)
class ArchiveEntry:
    name: str
    size: int
    packed: int | None
    modified: float
    is_dir: bool


@dataclass(frozen=True)
class ExtractResult:
    destination: Path
    files: tuple[Path, ...]
    skipped: int


# ------------------------------------------------------------------- inspection


def archive_type(path: Path | str) -> str:
    """Short label for the archive format, e.g. ZIP or TAR.GZ."""
    suffix = file_extension(Path(path))
    if suffix == "zip":
        return "ZIP"
    return _TAR_LABELS.get(suffix, suffix.upper() or "Archive")


def is_editable(path: Path | str) -> bool:
    return file_extension(Path(path)) == "zip"


def list_archive(path: Path | str) -> list[ArchiveEntry]:
    """List files and folders inside an archive without extracting anything."""
    path = Path(path)
    if not path.is_file():
        raise ArchiveError("The archive no longer exists. Choose another file.")
    suffix = file_extension(path)
    try:
        if suffix == "zip":
            with zipfile.ZipFile(path) as archive:
                return [
                    ArchiveEntry(
                        info.filename,
                        info.file_size,
                        info.compress_size,
                        _zip_modified(info),
                        info.is_dir(),
                    )
                    for info in archive.infolist()
                ]
        if suffix in _TAR_SUFFIXES:
            with tarfile.open(path, "r:*") as archive:
                return [
                    ArchiveEntry(member.name, member.size, None, float(member.mtime), member.isdir())
                    for member in archive.getmembers()
                    if member.isdir() or member.isfile()
                ]
    except ArchiveError:
        raise
    except (OSError, EOFError, zipfile.BadZipFile, tarfile.TarError) as exc:
        raise ArchiveError(
            "This archive can't be read. It may be damaged or use an unsupported format."
        ) from exc
    raise ArchiveError(
        "This file type can't be opened here. ZIP and TAR archives are supported."
    )


def _zip_modified(info: zipfile.ZipInfo) -> float:
    try:
        return datetime(*info.date_time).timestamp()
    except (ValueError, OverflowError):
        return 0.0


# --------------------------------------------------------------------- creation


def create_archive(sources: Sequence[Path | str], destination: Path | str) -> Path:
    """Zip the given files and folders into a new archive; never overwrites."""
    items = _existing_sources(sources)
    if not items:
        raise ArchiveError("Add at least one file or folder to zip.")
    target = _new_archive_path(Path(destination))
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            _write_sources(archive, items, skip=(target,), used=set())
    except ArchiveError:
        _remove(target)
        raise
    except OSError as exc:
        _remove(target)
        raise ArchiveError(f"Couldn't create the archive: {exc}") from exc
    return target


def _write_sources(
    archive: zipfile.ZipFile,
    sources: Sequence[Path],
    *,
    skip: Sequence[Path],
    used: set[str],
) -> int:
    """Write sources into an open ZIP; returns the number of files added."""
    skip_keys = {_key(path) for path in skip}
    count = 0
    for source in sources:
        if source.is_dir():
            arcname = _unique_name(source.name, used, is_dir=True)
            count += _write_tree(archive, source, arcname, skip_keys)
        elif source.is_file() and _key(source) not in skip_keys:
            arcname = _unique_name(source.name, used, is_dir=False)
            archive.write(source, arcname)
            count += 1
    return count


def _write_tree(
    archive: zipfile.ZipFile, folder: Path, arcname: str, skip_keys: set[str]
) -> int:
    count = 0
    for root, dirnames, filenames in os.walk(folder, followlinks=False):
        root_path = Path(root)
        dirnames[:] = sorted(
            name for name in dirnames if not (root_path / name).is_symlink()
        )
        relative = root_path.relative_to(folder)
        current = arcname if relative == Path(".") else f"{arcname}/{relative.as_posix()}"
        archive.write(root_path, current)
        for filename in sorted(filenames):
            file_path = root_path / filename
            if file_path.is_symlink() or _key(file_path) in skip_keys:
                continue
            archive.write(file_path, f"{current}/{filename}")
            count += 1
    return count


# ------------------------------------------------------------------------ editing


def add_to_archive(path: Path | str, sources: Sequence[Path | str]) -> int:
    """Add files or folders to a ZIP; returns how many files were added."""
    path = Path(path)
    _require_zip(path)
    items = _existing_sources(sources)
    if not items:
        raise ArchiveError("Choose at least one file or folder to add.")
    temp = _temp_beside(path)
    try:
        with zipfile.ZipFile(path) as original, zipfile.ZipFile(
            temp, "w", compression=zipfile.ZIP_DEFLATED
        ) as target:
            target.comment = original.comment
            used = set()
            for info in original.infolist():
                used.add(info.filename.rstrip("/").casefold())
                _copy_entry(original, info, target)
            added = _write_sources(target, items, skip=(path, temp), used=used)
        os.replace(temp, path)
    except ArchiveError:
        _remove(temp)
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        _remove(temp)
        raise ArchiveError(f"Couldn't add to the archive: {exc}") from exc
    return added


def delete_from_archive(path: Path | str, names: Sequence[str]) -> int:
    """Remove entries (and folders' contents) from a ZIP; returns items removed."""
    path = Path(path)
    _require_zip(path)
    deleted = [name.rstrip("/") for name in names if name.rstrip("/")]
    if not deleted:
        raise ArchiveError("Select the items to remove first.")
    temp = _temp_beside(path)
    removed = 0
    try:
        with zipfile.ZipFile(path) as original, zipfile.ZipFile(
            temp, "w", compression=zipfile.ZIP_DEFLATED
        ) as target:
            target.comment = original.comment
            for info in original.infolist():
                if _matches_any(info.filename.rstrip("/"), deleted):
                    removed += 1
                    continue
                _copy_entry(original, info, target)
        os.replace(temp, path)
    except ArchiveError:
        _remove(temp)
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        _remove(temp)
        raise ArchiveError(f"Couldn't update the archive: {exc}") from exc
    return removed


def _matches_any(name: str, deleted: Sequence[str]) -> bool:
    return any(name == item or name.startswith(item + "/") for item in deleted)


def _copy_entry(source: zipfile.ZipFile, info: zipfile.ZipInfo, target: zipfile.ZipFile) -> None:
    if info.flag_bits & 0x1:
        raise ArchiveError("This archive is password-protected, which isn't supported here.")
    try:
        data = source.read(info)
    except NotImplementedError as exc:
        raise ArchiveError(
            "This archive uses a compression method that isn't supported here."
        ) from exc
    copy = zipfile.ZipInfo(info.filename, info.date_time)
    copy.compress_type = info.compress_type
    copy.external_attr = info.external_attr
    copy.create_system = info.create_system
    try:
        target.writestr(copy, data)
    except NotImplementedError as exc:
        raise ArchiveError(
            "This archive uses a compression method that isn't supported here."
        ) from exc


def _require_zip(path: Path) -> None:
    if file_extension(path) != "zip":
        raise ArchiveError("Adding and removing items is only available for ZIP archives.")
    if not path.is_file():
        raise ArchiveError("The archive no longer exists. Choose another file.")


# -------------------------------------------------------------------- extraction


def default_extract_dir(path: Path | str) -> Path:
    """A new folder next to the archive, named after it and never overwriting."""
    path = Path(path)
    suffix = file_extension(path)
    stem = path.name[: -(len(suffix) + 1)] if suffix else path.stem
    base = path.parent / (stem or "Extracted")
    candidate = base
    index = 2
    while candidate.exists():
        candidate = path.parent / f"{base.name} ({index})"
        index += 1
    return candidate


def extract_archive(
    path: Path | str,
    names: Sequence[str] | None = None,
    destination: Path | str | None = None,
) -> ExtractResult:
    """Extract all or selected entries into a new folder; existing files are kept."""
    path = Path(path)
    if not path.is_file():
        raise ArchiveError("The archive no longer exists. Choose another file.")
    folder = Path(destination) if destination is not None else default_extract_dir(path)
    wanted = None if names is None else [name.rstrip("/") for name in names if name.strip()]
    if wanted is not None and not wanted:
        raise ArchiveError("Select the items to extract first.")
    suffix = file_extension(path)
    if suffix == "zip":
        return _extract_zip(path, wanted, folder)
    if suffix in _TAR_SUFFIXES:
        return _extract_tar(path, wanted, folder)
    raise ArchiveError(
        "This file type can't be extracted here. ZIP and TAR archives are supported."
    )


def _extract_zip(path: Path, wanted: list[str] | None, folder: Path) -> ExtractResult:
    try:
        with zipfile.ZipFile(path) as archive:
            chosen = [
                info
                for info in archive.infolist()
                if wanted is None or _matches_any(info.filename.rstrip("/"), wanted)
            ]
            plans: list[tuple[zipfile.ZipInfo, tuple[str, ...]]] = []
            for info in chosen:
                parts = _safe_parts(info.filename)
                if not parts:
                    continue
                if info.flag_bits & 0x1:
                    raise ArchiveError(
                        "This archive is password-protected, which isn't supported here."
                    )
                plans.append((info, parts))
            if not plans:
                return ExtractResult(folder, (), 0)
            folder.mkdir(parents=True, exist_ok=True)
            files: list[Path] = []
            for info, parts in plans:
                target = folder.joinpath(*parts)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target = _unique_path(target)
                with archive.open(info) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
                files.append(target)
    except ArchiveError:
        raise
    except (OSError, EOFError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise ArchiveError(f"Couldn't extract {path.name}: {exc}") from exc
    return ExtractResult(folder, tuple(files), 0)


def _extract_tar(path: Path, wanted: list[str] | None, folder: Path) -> ExtractResult:
    skipped = 0
    try:
        with tarfile.open(path, "r:*") as archive:
            chosen = [
                member
                for member in archive.getmembers()
                if wanted is None or _matches_any(member.name.rstrip("/"), wanted)
            ]
            plans: list[tuple[tarfile.TarInfo, tuple[str, ...]]] = []
            for member in chosen:
                parts = _safe_parts(member.name)
                if not parts:
                    continue
                plans.append((member, parts))
            folder.mkdir(parents=True, exist_ok=True)
            files: list[Path] = []
            for member, parts in plans:
                target = folder.joinpath(*parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    skipped += 1
                    continue
                source = archive.extractfile(member)
                if source is None:
                    skipped += 1
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target = _unique_path(target)
                with source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
                files.append(target)
    except ArchiveError:
        raise
    except (OSError, EOFError, tarfile.TarError) as exc:
        raise ArchiveError(f"Couldn't extract {path.name}: {exc}") from exc
    return ExtractResult(folder, tuple(files), skipped)


# ----------------------------------------------------------------------- helpers


def _safe_parts(name: str) -> tuple[str, ...]:
    """Split an archive member into safe relative parts; rejects path escapes."""
    normalized = name.replace("\\", "/").strip()
    if not normalized:
        return ()
    if normalized.startswith("/") or _DRIVE.match(normalized):
        raise ArchiveError(f'The archive contains an unsafe path: "{name}". Nothing was extracted.')
    parts: list[str] = []
    for part in normalized.split("/"):
        if part in ("", "."):
            continue
        if part == ".." or ":" in part:
            raise ArchiveError(
                f'The archive contains an unsafe path: "{name}". Nothing was extracted.'
            )
        parts.append(part)
    return tuple(parts)


def _existing_sources(sources: Sequence[Path | str]) -> list[Path]:
    items: list[Path] = []
    seen: set[str] = set()
    for source in sources:
        path = Path(source)
        key = _key(path)
        if key in seen:
            continue
        seen.add(key)
        if not path.exists():
            raise ArchiveError(f"{path.name} no longer exists. Add it again.")
        if path.is_file() or path.is_dir():
            items.append(path)
    return items


def _new_archive_path(destination: Path) -> Path:
    name = _safe_name(destination.name)
    if not name.lower().endswith(".zip"):
        name += ".zip"
    return _unique_path(destination.with_name(name))


def _safe_name(name: str) -> str:
    cleaned = _INVALID_NAME.sub(" ", name).strip().rstrip(".")
    return cleaned or "Archive"


def _unique_name(name: str, used: set[str], *, is_dir: bool) -> str:
    base = name or ("Folder" if is_dir else "File")
    stem, suffix = base, ""
    if not is_dir and "." in base.lstrip("."):
        stem, tail = base.rsplit(".", 1)
        suffix = "." + tail
    candidate = base
    index = 2
    while candidate.casefold() in used:
        candidate = f"{stem} ({index}){suffix}"
        index += 1
    used.add(candidate.casefold())
    return candidate


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    suffix = path.suffix
    stem = path.name[: -len(suffix)] if suffix else path.name
    index = 2
    while index < 1000:
        candidate = path.with_name(f"{stem} ({index}){suffix}")
        if not candidate.exists():
            return candidate
        index += 1
    raise ArchiveError("There are too many copies with the same name. Rename or remove some.")


def _temp_beside(path: Path) -> Path:
    handle, name = tempfile.mkstemp(prefix="projecthub-", suffix=".zip", dir=path.parent)
    os.close(handle)
    return Path(name)


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))
