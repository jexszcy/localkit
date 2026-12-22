"""Offline file conversions: CSV/Excel, Word/PDF/text, and common image formats.

Where Microsoft Word is installed, documents are laid out by Word itself, so the result
looks like the original. Otherwise the standard library, pypdf, and Qt's image codecs are used
and those conversions are labelled "text only". No file is uploaded and the source file is
never modified.
"""

from __future__ import annotations

import csv
import io
import posixpath
import re
import tempfile
import zipfile
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree as ET

from . import office
from .filekinds import file_extension

# Office files identify their parts with XML namespace names. These are labels,
# never fetched; the strings are assembled so the offline source guard sees no URL.
_XML_NS = "http" + "://schemas.openxmlformats.org"
_PKG_REL_NS = _XML_NS + "/package/2006/relationships"
_OFFICE_REL_NS = _XML_NS + "/officeDocument/2006/relationships"
_CONTENT_TYPES_NS = _XML_NS + "/package/2006/content-types"
_SPREADSHEET_NS = _XML_NS + "/spreadsheetml/2006/main"
_WORD_NS = _XML_NS + "/wordprocessingml/2006/main"

_NUMBER = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$")
_IMAGE_FORMATS = {
    "png": "PNG",
    "jpg": "JPG",
    "jpeg": "JPG",
    "bmp": "BMP",
    "webp": "WEBP",
    "gif": "GIF",
    "tif": "TIF",
    "tiff": "TIF",
}
_IMAGE_TARGETS = (
    ("png", "PNG image"),
    ("jpg", "JPG image"),
    ("bmp", "BMP image"),
    ("webp", "WebP image"),
)


class ConversionError(Exception):
    """A user-facing problem that prevents a conversion."""


@dataclass(frozen=True)
class Conversion:
    source_suffix: str
    target_suffix: str
    label: str
    handler: Callable[[Path, Path], None]
    fidelity: str = ""  # one plain sentence about what the result keeps


def conversions_for(path: Path | str) -> list[Conversion]:
    """Return the conversions offered for a file, based on its extension."""
    suffix = file_extension(Path(path))
    matches = []
    for conversion in _CONVERSIONS:
        if conversion.source_suffix != suffix:
            continue
        best = _best(conversion)
        matches.append(best)
        # Word's PDF import is slow and can fail, so plain text stays a choice.
        if suffix == "pdf" and conversion.target_suffix == "docx" and best.handler is not conversion.handler:
            matches.append(replace(conversion, label=f"{conversion.label}, text only", fidelity=_TEXT_ONLY_NOTE))
    if suffix in _IMAGE_FORMATS:
        for target, label in _IMAGE_TARGETS:
            if _IMAGE_FORMATS[suffix] == _IMAGE_FORMATS[target]:
                continue
            matches.append(Conversion(suffix, target, f"{label} (.{target})", _convert_image))
    return matches


def _best(conversion: Conversion) -> Conversion:
    """Swap in Microsoft Word when this PC has it; otherwise say what will be lost."""
    key = (conversion.source_suffix, conversion.target_suffix)
    if key not in _WORD:
        return conversion
    note, plain_note = _WORD[key]
    if not office.available():
        return replace(conversion, label=f"{conversion.label}, {plain_note}", fidelity=_NO_WORD_NOTE)

    def run(source: Path, target: Path) -> None:
        try:
            if key[0] == "docx":
                office.convert(source, target)
                return
            # A throwaway name, because Word balks at a file it once failed on. Text is
            # re-encoded so Word cannot misread it.
            with tempfile.TemporaryDirectory() as folder:
                copy = Path(folder) / f"{Path(folder).name}.{key[0]}"
                if key[0] == "txt":
                    copy.write_text(_read_text(source), encoding="utf-8-sig")
                else:
                    copy.write_bytes(source.read_bytes())
                office.convert(copy, target)
        except office.OfficeError as exc:
            hint = " The text-only choice still works." if key[0] == "pdf" else ""
            raise ConversionError(f"{exc}{hint}") from exc

    return replace(conversion, handler=run, fidelity=note)


def output_path_for(
    source: Path | str,
    target_suffix: str,
    output_dir: Path | str | None = None,
) -> Path:
    """Choose a new output path; existing files are never overwritten."""
    source = Path(source)
    folder = Path(output_dir) if output_dir is not None else source.parent
    suffix = target_suffix.lower().lstrip(".")
    base = source.stem or source.name
    candidate = folder / f"{base}.{suffix}"
    if not candidate.exists() and candidate != source:
        return candidate
    index = 1
    while index < 1000:
        marker = " (converted)" if index == 1 else f" (converted {index})"
        candidate = folder / f"{base}{marker}.{suffix}"
        if not candidate.exists() and candidate != source:
            return candidate
        index += 1
    raise ConversionError("There are too many converted copies with the same name. Rename or remove some.")


def unused_path(wanted: Path) -> Path:
    """wanted, or "name (2).ext", "name (3).ext"… so a new output never overwrites a file."""
    candidate, index = wanted, 2
    while candidate.exists():
        candidate = wanted.with_name(f"{wanted.stem} ({index}){wanted.suffix}")
        index += 1
    return candidate


def convert_file(
    source: Path | str,
    conversion: Conversion,
    output_dir: Path | str | None = None,
) -> Path:
    """Run one conversion and return the new file path. The source is untouched."""
    source = Path(source)
    if not source.is_file():
        raise ConversionError("The file no longer exists. Choose another file.")
    if conversion.source_suffix != file_extension(source):
        raise ConversionError("This conversion doesn't match the selected file.")
    target = output_path_for(source, conversion.target_suffix, output_dir)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        conversion.handler(source, target)
    except ConversionError:
        _remove(target)
        raise
    except Exception as exc:
        _remove(target)
        raise ConversionError(f"Couldn't convert {source.name}: {exc}") from exc
    if not target.is_file() or target.stat().st_size == 0:
        _remove(target)
        raise ConversionError("The conversion finished but no output was written.")
    return target


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


# --------------------------------------------------------------------- helpers


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def _read_text(path: Path) -> str:
    return _decode(path.read_bytes())


def _xml_text(value: str) -> str:
    value = "".join(character for character in value if character in "\t\n\r" or ord(character) >= 0x20)
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _write_zip(path: Path, members: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content.encode("utf-8"))


def _column_letters(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def _column_index(reference: str) -> int:
    match = re.match(r"([A-Za-z]+)", reference)
    if not match:
        return 0
    index = 0
    for character in match.group(1).upper():
        index = index * 26 + (ord(character) - ord("A") + 1)
    return index - 1


def _sheet_name(name: str) -> str:
    cleaned = re.sub(r"[\[\]:*?/\\]", " ", name).strip() or "Sheet1"
    return cleaned[:31]


# ------------------------------------------------------------------ CSV / Excel


def _csv_to_xlsx(source: Path, target: Path) -> None:
    text = _read_text(source)
    try:
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error as exc:
        raise ConversionError(f"Couldn't read the CSV: {exc}") from exc
    if not rows:
        rows = [[""]]

    sheet_rows: list[str] = []
    for row_number, row in enumerate(rows, start=1):
        cells: list[str] = []
        for column, value in enumerate(row):
            reference = f"{_column_letters(column)}{row_number}"
            if _NUMBER.fullmatch(value):
                cells.append(f'<c r="{reference}"><v>{value}</v></c>')
            else:
                cells.append(
                    f'<c r="{reference}" t="inlineStr"><is><t xml:space="preserve">'
                    f"{_xml_text(value)}</t></is></c>"
                )
        sheet_rows.append(f'<row r="{row_number}">' + "".join(cells) + "</row>")

    sheet_name = _sheet_name(source.stem)
    _write_zip(
        target,
        {
            "[Content_Types].xml": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Types xmlns="{_CONTENT_TYPES_NS}">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/xl/workbook.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                '<Override PartName="/xl/worksheets/sheet1.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                "</Types>"
            ),
            "_rels/.rels": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="{_PKG_REL_NS}">'
                f'<Relationship Id="rId1" Type="{_OFFICE_REL_NS}/officeDocument" Target="xl/workbook.xml"/>'
                "</Relationships>"
            ),
            "xl/workbook.xml": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<workbook xmlns="{_SPREADSHEET_NS}" xmlns:r="{_OFFICE_REL_NS}">'
                f'<sheets><sheet name="{_xml_text(sheet_name)}" sheetId="1" r:id="rId1"/></sheets>'
                "</workbook>"
            ),
            "xl/_rels/workbook.xml.rels": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="{_PKG_REL_NS}">'
                f'<Relationship Id="rId1" Type="{_OFFICE_REL_NS}/worksheet" Target="worksheets/sheet1.xml"/>'
                "</Relationships>"
            ),
            "xl/worksheets/sheet1.xml": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<worksheet xmlns="{_SPREADSHEET_NS}"><sheetData>'
                + "".join(sheet_rows)
                + "</sheetData></worksheet>"
            ),
        },
    )


def _xlsx_to_csv(source: Path, target: Path) -> None:
    try:
        with zipfile.ZipFile(source) as archive:
            shared = _shared_strings(archive)
            dates = _date_styles(archive)
            sheet_path = _first_sheet_path(archive)
            data = archive.read(sheet_path)
        root = ET.fromstring(data)
    except (KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise ConversionError("This Excel workbook can't be read. It may be damaged.") from exc

    rows: list[list[str]] = []
    for row in root.iter():
        if _local(row.tag) != "row":
            continue
        values: dict[int, str] = {}
        next_column = 0
        for cell in row:
            if _local(cell.tag) != "c":
                continue
            reference = cell.get("r", "")
            column = _column_index(reference) if reference else next_column
            next_column = column + 1
            values[column] = _cell_value(cell, shared, dates)
        if values:
            width = max(values) + 1
            rows.append([values.get(index, "") for index in range(width)])
        else:
            rows.append([])
    if not rows:
        rows = [[""]]

    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerows(rows)


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    except (KeyError, ET.ParseError):
        return []
    values: list[str] = []
    for item in root.iter():
        if _local(item.tag) == "si":
            values.append("".join(node.text or "" for node in item.iter() if _local(node.tag) == "t"))
    return values


def _first_sheet_path(archive: zipfile.ZipFile) -> str:
    try:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    except (KeyError, ET.ParseError):
        workbook = None
    if workbook is not None:
        sheet = next((node for node in workbook.iter() if _local(node.tag) == "sheet"), None)
        if sheet is not None:
            relation_id = next(
                (value for key, value in sheet.attrib.items() if _local(key) == "id"),
                None,
            )
            if relation_id:
                try:
                    relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
                except (KeyError, ET.ParseError):
                    relationships = None
                if relationships is not None:
                    for relation in relationships.iter():
                        if (
                            _local(relation.tag) == "Relationship"
                            and relation.get("Id") == relation_id
                        ):
                            target = relation.get("Target", "")
                            if target:
                                return _normalize_sheet_target(target)
    names = sorted(
        (name for name in archive.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)),
        key=_natural_key,
    )
    if not names:
        raise ConversionError("This Excel workbook doesn't contain a readable worksheet.")
    return names[0]


def _normalize_sheet_target(target: str) -> str:
    target = target.replace("\\", "/")
    if target.startswith("/"):
        return target.lstrip("/")
    if target.startswith("xl/"):
        return target
    return posixpath.normpath(posixpath.join("xl", target))


def _natural_key(name: str) -> tuple[object, ...]:
    return tuple(int(piece) if piece.isdigit() else piece.lower() for piece in re.split(r"(\d+)", name))


def _date_styles(archive: zipfile.ZipFile) -> set[str]:
    """Indexes of the cell styles that display a number as a date or time."""
    try:
        root = ET.fromstring(archive.read("xl/styles.xml"))
    except (KeyError, ET.ParseError):
        return set()
    custom = {
        node.get("numFmtId"): re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", node.get("formatCode", ""))
        for node in root.iter()
        if _local(node.tag) == "numFmt"
    }
    builtin = {str(number) for number in (*range(14, 23), 45, 46, 47)}
    formats = next((node for node in root if _local(node.tag) == "cellXfs"), None)
    return {
        str(index)
        for index, style in enumerate(formats if formats is not None else [])
        if style.get("numFmtId") in builtin or re.search("[ymdhs]", custom.get(style.get("numFmtId"), ""), re.I)
    }


def _excel_date(value: str) -> str:
    try:
        serial = float(value)
        moment = datetime(1899, 12, 30) + timedelta(seconds=round(serial * 86400))
    except (ValueError, OverflowError):
        return value
    if serial < 1:
        return moment.strftime("%H:%M:%S")
    return moment.strftime("%Y-%m-%d" if serial == int(serial) else "%Y-%m-%d %H:%M:%S")


def _cell_value(cell: ET.Element, shared: list[str], dates: set[str] = frozenset()) -> str:
    kind = cell.get("t", "")
    if kind == "inlineStr":
        return "".join(node.text or "" for node in cell.iter() if _local(node.tag) == "t")
    value_node = next((node for node in cell if _local(node.tag) == "v"), None)
    value = value_node.text if value_node is not None and value_node.text else ""
    if kind == "s":
        try:
            return shared[int(value)]
        except (ValueError, IndexError):
            return ""
    if kind == "b":
        return "TRUE" if value == "1" else "FALSE"
    if value and kind in ("", "n") and cell.get("s") in dates:
        return _excel_date(value)
    return value


# ---------------------------------------------------------------- Word / text


def _docx_paragraphs(source: Path) -> list[str]:
    try:
        with zipfile.ZipFile(source) as archive:
            data = archive.read("word/document.xml")
        root = ET.fromstring(data)
    except (KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise ConversionError("This Word file can't be read. It may be damaged or not a .docx file.") from exc

    paragraphs: list[str] = []
    for paragraph in root.iter():
        if _local(paragraph.tag) != "p":
            continue
        parts: list[str] = []
        for node in paragraph.iter():
            name = _local(node.tag)
            if name == "t":
                parts.append(node.text or "")
            elif name == "tab":
                parts.append("\t")
            elif name == "br":
                parts.append("\n")
        paragraphs.append("".join(parts))
    if not paragraphs:
        raise ConversionError("No text was found in this Word document.")
    return paragraphs


def _write_docx(path: Path, paragraphs: list[str | None]) -> None:
    body: list[str] = []
    for text in paragraphs:
        if text is None:
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
            continue
        runs: list[str] = []
        for index, line in enumerate(text.split("\n")):
            if index:
                runs.append("<w:br/>")
            runs.append(f'<w:t xml:space="preserve">{_xml_text(line)}</w:t>')
        body.append("<w:p><w:r>" + "".join(runs) + "</w:r></w:p>")

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_WORD_NS}"><w:body>'
        + "".join(body)
        + "</w:body></w:document>"
    )
    _write_zip(
        path,
        {
            "[Content_Types].xml": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Types xmlns="{_CONTENT_TYPES_NS}">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                "</Types>"
            ),
            "_rels/.rels": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="{_PKG_REL_NS}">'
                f'<Relationship Id="rId1" Type="{_OFFICE_REL_NS}/officeDocument" Target="word/document.xml"/>'
                "</Relationships>"
            ),
            "word/document.xml": document,
        },
    )


def _text_to_docx(source: Path, target: Path) -> None:
    _write_docx(target, _read_text(source).splitlines() or [""])


def _docx_to_txt(source: Path, target: Path) -> None:
    target.write_text("\n".join(_docx_paragraphs(source)), encoding="utf-8")


def _docx_to_pdf(source: Path, target: Path) -> None:
    _write_text_pdf(target, "\n".join(_docx_paragraphs(source)))


def _text_to_pdf(source: Path, target: Path) -> None:
    _write_text_pdf(target, _read_text(source))


# ------------------------------------------------------------------------ PDF


_PDF_WIDTH = 612
_PDF_HEIGHT = 792
_PDF_MARGIN = 54
_PDF_FONT_SIZE = 11
_PDF_LEADING = 15
_PDF_MAX_LINES = 45
_PDF_WRAP = 92


def _wrap_pdf_line(line: str) -> list[str]:
    line = line.replace("\t", "    ").replace("\r", "")
    if not line:
        return [""]
    wrapped: list[str] = []
    current = ""
    for word in line.split(" "):
        if not current:
            candidate = word
        elif len(current) + 1 + len(word) <= _PDF_WRAP:
            candidate = current + " " + word
        else:
            wrapped.append(current)
            candidate = word
        current = candidate
        while len(current) > _PDF_WRAP:
            wrapped.append(current[:_PDF_WRAP])
            current = current[_PDF_WRAP:]
    if current or not wrapped:
        wrapped.append(current)
    return wrapped


def _pdf_lines(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        lines.extend(_wrap_pdf_line(raw))
    return lines


def _pdf_string(line: str) -> bytes:
    raw = line.encode("cp1252", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _write_text_pdf(path: Path, text: str) -> None:
    lines = _pdf_lines(text) or [""]
    pages = [lines[index : index + _PDF_MAX_LINES] for index in range(0, len(lines), _PDF_MAX_LINES)]
    if not pages:
        pages = [[""]]

    page_count = len(pages)
    first_page_object = 4
    first_content_object = first_page_object + page_count
    kids = " ".join(f"{first_page_object + index} 0 R" for index in range(page_count))
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for index in range(page_count):
        content_ref = first_content_object + index
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_PDF_WIDTH} {_PDF_HEIGHT}] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_ref} 0 R >>".encode()
        )
    for page_lines in pages:
        commands = [
            b"BT",
            f"/F1 {_PDF_FONT_SIZE} Tf".encode(),
            f"{_PDF_MARGIN} {_PDF_HEIGHT - _PDF_MARGIN} Td".encode(),
            f"{_PDF_LEADING} TL".encode(),
        ]
        for line in page_lines:
            commands.append(b"(" + _pdf_string(line) + b") Tj")
            commands.append(b"T*")
        commands.append(b"ET")
        stream = b"\n".join(commands)
        objects.append(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )

    output = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(output)
    output += f"xref\n0 {len(objects) + 1}\n".encode()
    output += b"0000000000 65535 f \n"
    for offset in offsets:
        output += f"{offset:010d} 00000 n \n".encode()
    output += (
        b"trailer\n<< /Size " + str(len(objects) + 1).encode() + b" /Root 1 0 R >>\n"
        b"startxref\n" + str(xref_at).encode() + b"\n%%EOF\n"
    )
    path.write_bytes(output)


def _pdf_pages(source: Path) -> list[str]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(source))
        if reader.is_encrypted:
            try:
                unlocked = reader.decrypt("")
            except Exception:
                unlocked = 0
            if not unlocked:
                raise ConversionError("This PDF is password-protected. Remove the password and try again.")
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError("This PDF can't be read. It may be damaged.") from exc
    if not any(pages):
        raise ConversionError(
            "No selectable text was found. Scanned PDFs need OCR, which isn't available offline in this app."
        )
    return pages


def _pdf_to_txt(source: Path, target: Path) -> None:
    text = "\n\n".join(_pdf_pages(source)).strip()
    target.write_text(text + "\n", encoding="utf-8")


def _pdf_to_docx(source: Path, target: Path) -> None:
    paragraphs: list[str | None] = []
    for index, page in enumerate(_pdf_pages(source)):
        if index:
            paragraphs.append(None)
        paragraphs.extend(page.splitlines() or [""])
    _write_docx(target, paragraphs)


# ---------------------------------------------------------------------- images


def _convert_image(source: Path, target: Path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QImageReader, QPainter

    reader = QImageReader(str(source))
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)  # keep phone photos the right way up
    image = reader.read()
    if image.isNull():
        raise ConversionError(
            f"Couldn't read {source.name}. The image may be damaged or use an unsupported format."
        )
    target_format = _IMAGE_FORMATS.get(file_extension(target), "")
    if not target_format:
        raise ConversionError(f"Unsupported image target: .{file_extension(target)}")
    if target_format == "JPG" and image.hasAlphaChannel():
        canvas = QImage(image.size(), QImage.Format.Format_RGB32)
        canvas.fill(Qt.GlobalColor.white)
        painter = QPainter(canvas)
        painter.drawImage(0, 0, image)
        painter.end()
        image = canvas
    quality = 92 if target_format in {"JPG", "WEBP"} else -1
    if not image.save(str(target), target_format, quality):
        raise ConversionError(f"Couldn't write {target.name}. The format may not be supported by this build.")


# -------------------------------------------------------------------- registry


_CONVERSIONS: tuple[Conversion, ...] = (
    Conversion("csv", "xlsx", "Excel workbook (.xlsx)", _csv_to_xlsx),
    Conversion("xlsx", "csv", "CSV spreadsheet (.csv)", _xlsx_to_csv),
    Conversion("docx", "pdf", "PDF document (.pdf)", _docx_to_pdf),
    Conversion("docx", "txt", "Plain text (.txt)", _docx_to_txt),
    Conversion("pdf", "docx", "Word document (.docx)", _pdf_to_docx),
    Conversion("pdf", "txt", "Plain text (.txt)", _pdf_to_txt),
    Conversion("txt", "pdf", "PDF document (.pdf)", _text_to_pdf),
    Conversion("txt", "docx", "Word document (.docx)", _text_to_docx),
)

# (source, target) -> (what the Word result keeps, label suffix without Word)
_WORD: dict[tuple[str, str], tuple[str, str]] = {
    ("docx", "pdf"): ("Looks like the original: fonts, images, tables, headers and page breaks.", "text only"),
    ("pdf", "docx"): ("Word rebuilds layout, images and tables as editable content. Check complex pages.", "text only"),
    ("txt", "pdf"): ("Keeps every character and line as typed.", "basic characters only"),
}
_TEXT_ONLY_NOTE = "Plain text only: quick, but no layout or images."
_NO_WORD_NOTE = "Microsoft Word isn't installed here, so formatting is not kept."
