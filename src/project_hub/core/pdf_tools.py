"""PDF merge, split, extract/reorder, and rotate with pypdf. Sources are never modified."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from .converter import unused_path


class PdfError(Exception):
    """A user-facing problem with a PDF."""


def _open(path: Path) -> PdfReader:
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            raise PdfError(f"{path.name} is password-protected.")
        len(reader.pages)  # fail here, not halfway through writing
    except PdfError:
        raise
    except Exception as exc:
        raise PdfError(f"Couldn't read {path.name}: {exc}") from exc
    return reader


def page_count(path: Path | str) -> int:
    return len(_open(Path(path)).pages)


def parse_pages(text: str, total: int) -> list[int]:
    """'3,1,5-7' -> zero-based [2, 0, 4, 5, 6]. Order is kept, so this also reorders."""
    pages: list[int] = []
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        first, dash, last = part.partition("-")
        if not first.isdecimal() or (dash and not last.isdecimal()):
            raise PdfError(f"“{part}” isn't a page or a range like 2-5.")
        start, end = int(first), int(last or first)
        if not (1 <= start <= total and 1 <= end <= total):
            raise PdfError(f"“{part}” is outside this file's {total} page(s).")
        step = 1 if end >= start else -1
        pages.extend(number - 1 for number in range(start, end + step, step))
    if not pages:
        raise PdfError("Type which pages, for example 1-3, 7.")
    return pages


def _new_file(source: Path, tag: str) -> Path:
    return unused_path(source.with_name(f"{source.stem} - {tag}.pdf"))


def _save(writer: PdfWriter, target: Path) -> Path:
    try:
        with target.open("xb") as handle:  # never overwrite
            writer.write(handle)
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise PdfError(f"Couldn't write {target.name}: {exc}") from exc
    return target


def merge(sources: list[Path], progress: Callable[[str], None] | None = None) -> Path:
    if len(sources) < 2:
        raise PdfError("Add at least two PDF files to merge.")
    writer = PdfWriter()
    for source in sources:
        if progress:
            progress(f"Adding {source.name}…")
        reader = _open(source)
        try:
            writer.append(reader)
        except Exception as exc:
            raise PdfError(f"Couldn't add {source.name}: {exc}") from exc
    return _save(writer, _new_file(sources[0], "merged"))


def extract(source: Path, pages: str) -> Path:
    """Keep the listed pages, in the listed order."""
    reader = _open(source)
    writer = PdfWriter()
    for index in parse_pages(pages, len(reader.pages)):
        writer.add_page(reader.pages[index])
    return _save(writer, _new_file(source, "pages"))


def rotate(source: Path, angle: int, pages: str = "") -> Path:
    """Turn the listed pages (all when blank) clockwise."""
    reader = _open(source)
    total = len(reader.pages)
    chosen = set(parse_pages(pages, total)) if pages.strip() else set(range(total))
    writer = PdfWriter(clone_from=reader)
    for index in chosen:
        writer.pages[index].rotate(angle)
    return _save(writer, _new_file(source, "rotated"))


def split(source: Path, progress: Callable[[str], None] | None = None) -> Path:
    """One PDF per page, in a new folder next to the source. Returns that folder."""
    reader = _open(source)
    total = len(reader.pages)
    if total < 2:
        raise PdfError("This PDF has only one page, so there is nothing to split.")
    folder = source.with_name(f"{source.stem} - split")
    number = 2
    while folder.exists():
        folder = source.with_name(f"{source.stem} - split {number}")
        number += 1
    folder.mkdir()
    width = len(str(total))
    for index, page in enumerate(reader.pages, start=1):
        if progress:
            progress(f"Writing page {index} of {total}…")
        writer = PdfWriter()
        writer.add_page(page)
        _save(writer, folder / f"{source.stem} - page {index:0{width}}.pdf")
    return folder
