"""Local text extraction for content-aware grouping. No network, no OCR, no binaries executed."""

from __future__ import annotations

import email.policy
import re
import zipfile
from email.message import Message
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_TEXT_CHARS = 60_000
MAX_TEXT_BYTES = 2_000_000
MAX_XML_MEMBER = 12_000_000

TEXT_EXTENSIONS = {
    "txt", "text", "md", "markdown", "rst", "log", "csv", "tsv", "json", "jsonl",
    "ndjson", "xml", "yaml", "yml", "toml", "ini", "cfg", "conf", "properties",
    "tex", "bib", "srt", "vtt",
}
HTML_EXTENSIONS = {"html", "htm", "xhtml"}
_OFFICE_EXTENSIONS = {"docx", "docm", "dotx", "xlsx", "xlsm", "xltx", "pptx", "pptm", "ppsx"}
_ODF_EXTENSIONS = {"odt", "ods", "odp"}


def extract_text(path: Path) -> str:
    """Return readable text from a supported file, or '' when unavailable.

    Extraction is best-effort and bounded: corruption, encryption, or unsupported
    formats yield an empty string so the caller can fall back to format grouping.
    """
    ext = _extension(path)
    try:
        if ext in TEXT_EXTENSIONS:
            return _extract_plain(path)
        if ext in HTML_EXTENSIONS:
            return _extract_html_file(path)
        if ext == "rtf":
            return _extract_rtf(path)
        if ext == "pdf":
            return _extract_pdf(path)
        if ext in _OFFICE_EXTENSIONS:
            return _extract_office(path, ext)
        if ext in _ODF_EXTENSIONS:
            return _extract_odf(path)
        if ext == "epub":
            return _extract_epub(path)
        if ext == "eml":
            return _extract_eml(path)
    except Exception:
        # Third-party parsers raise many exception types on malformed files.
        return ""
    return ""


def _extension(path: Path) -> str:
    return path.suffix.lower().lstrip(".")


def _finish(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_TEXT_CHARS]


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def _read_limited(path: Path, limit: int = MAX_TEXT_BYTES) -> bytes:
    with path.open("rb") as handle:
        return handle.read(limit)


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip_depth and data.strip():
            self.parts.append(data.strip())


def _strip_html(markup: str) -> str:
    parser = _TextCollector()
    try:
        parser.feed(markup)
        parser.close()
    except Exception:
        return re.sub(r"<[^>]+>", " ", markup)
    return " ".join(parser.parts)


def _extract_plain(path: Path) -> str:
    return _finish(_decode(_read_limited(path)))


def _extract_html_file(path: Path) -> str:
    return _finish(_strip_html(_decode(_read_limited(path))))


_RTF_SKIP_GROUPS = {
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "listtable", "listoverridetable",
    "rsidtbl", "generator", "xmlnstbl", "themedata", "colorschememapping", "latentstyles",
    "datastore", "filetbl", "revtbl", "pgdsctbl", "objdata",
}


def _strip_rtf_groups(raw: str) -> str:
    out: list[str] = []
    depth = 0
    skip_at = -1
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch == "{":
            depth += 1
            if skip_at < 0:
                match = re.match(r"\{\\(\*\\?|[a-zA-Z]+)", raw[i:])
                if match and (match.group(1).startswith("*") or match.group(1) in _RTF_SKIP_GROUPS):
                    skip_at = depth
                else:
                    out.append(ch)
        elif ch == "}":
            if skip_at == depth:
                skip_at = -1
            elif skip_at < 0:
                out.append(ch)
            depth -= 1
        elif skip_at < 0:
            out.append(ch)
        i += 1
    return "".join(out)


def _extract_rtf(path: Path) -> str:
    raw = _strip_rtf_groups(_decode(_read_limited(path)))
    raw = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1252", "ignore"), raw)
    raw = re.sub(r"\\u(-?\d+)\??", lambda m: chr(int(m.group(1)) % 65536), raw)
    raw = raw.replace("\\\\", "\x01").replace("\\{", "\x02").replace("\\}", "\x03")
    raw = re.sub(r"\\(?:par|line|tab|cell|row|pard|sect)\b ?", " ", raw)
    raw = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", raw)
    raw = raw.replace("{", " ").replace("}", " ")
    raw = raw.replace("\x01", "\\").replace("\x02", "{").replace("\x03", "}")
    return _finish(raw)


def _extract_pdf(path: Path) -> str:
    import logging

    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            if not reader.decrypt(""):
                return ""
        except Exception:
            return ""
    parts: list[str] = []
    total = 0
    for page in reader.pages[:12]:
        page_text = page.extract_text() or ""
        parts.append(page_text)
        total += len(page_text)
        if total >= MAX_TEXT_CHARS:
            break
    return _finish(" ".join(parts))


def _parse_xml(data: bytes) -> ET.Element | None:
    head = data[:4096].lstrip().upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        return None
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return None


def _zip_member(zf: zipfile.ZipFile, name: str, limit: int = MAX_XML_MEMBER) -> bytes | None:
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.file_size > limit:
        return None
    return zf.read(name)


def _extract_office(path: Path, ext: str) -> str:
    if ext.startswith("doc"):
        return _extract_docx(path)
    if ext.startswith("xls"):
        return _extract_xlsx(path)
    return _extract_pptx(path)


def _extract_docx(path: Path) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(path) as zf:
        names = [n for n in zf.namelist() if re.fullmatch(r"word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml", n)]
        for name in sorted(names):
            data = _zip_member(zf, name)
            root = _parse_xml(data) if data else None
            if root is None:
                continue
            texts = [node.text or "" for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "t"]
            parts.append(" ".join(texts))
            if sum(len(p) for p in parts) >= MAX_TEXT_CHARS:
                break
    return _finish(" ".join(parts))


def _extract_xlsx(path: Path) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(path) as zf:
        names = ["xl/sharedStrings.xml"]
        sheet_names = sorted(
            (n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
            key=_natural_key,
        )
        for name in names + sheet_names:
            data = _zip_member(zf, name)
            root = _parse_xml(data) if data else None
            if root is None:
                continue
            texts = [node.text or "" for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "t"]
            parts.extend(texts)
            if sum(len(p) for p in parts) >= MAX_TEXT_CHARS:
                break
    return _finish(" ".join(parts))


def _extract_pptx(path: Path) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(path) as zf:
        names = sorted(
            (n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
            key=_natural_key,
        )
        for name in names:
            data = _zip_member(zf, name)
            root = _parse_xml(data) if data else None
            if root is None:
                continue
            texts = [node.text or "" for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "t"]
            parts.extend(texts)
            if sum(len(p) for p in parts) >= MAX_TEXT_CHARS:
                break
    return _finish(" ".join(parts))


def _extract_odf(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        data = _zip_member(zf, "content.xml")
    root = _parse_xml(data) if data else None
    if root is None:
        return ""
    return _finish(" ".join(t.strip() for t in root.itertext() if t and t.strip()))


def _extract_epub(path: Path) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(path) as zf:
        names = sorted(
            (n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm"))),
            key=_natural_key,
        )
        for name in names:
            raw = _zip_member(zf, name, limit=2_000_000)
            if not raw:
                continue
            parts.append(_strip_html(_decode(raw)))
            if sum(len(p) for p in parts) >= MAX_TEXT_CHARS:
                break
    return _finish(" ".join(parts))


def _extract_eml(path: Path) -> str:
    raw = _read_limited(path)
    message = email.message_from_bytes(raw, policy=email.policy.default)
    parts: list[str] = []
    for header in ("Subject", "From", "To"):
        value = message.get(header)
        if value:
            parts.append(f"{header}: {value}")
    parts.extend(_message_text_parts(message))
    return _finish(" ".join(parts))


def _message_text_parts(message: Message) -> list[str]:
    parts: list[str] = []
    if message.is_multipart():
        for part in message.walk():
            if part.is_multipart():
                continue
            if part.get_content_type() == "text/plain":
                try:
                    parts.append(part.get_content())
                except Exception:
                    continue
    elif message.get_content_type() == "text/plain":
        try:
            parts.append(message.get_content())
        except Exception:
            pass
    return parts


def _natural_key(name: str) -> tuple[object, ...]:
    return tuple(int(piece) if piece.isdigit() else piece.lower() for piece in re.split(r"(\d+)", name))
