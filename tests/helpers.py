"""Builders for tiny sample files used by the tests."""

from __future__ import annotations

import zipfile
from pathlib import Path


def write_zip(path: Path, entries: dict[str, str | bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)


def write_docx(path: Path, paragraphs: list[str]) -> None:
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    write_zip(
        path,
        {
            "word/document.xml": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f"<w:body>{body}</w:body></w:document>"
            )
        },
    )


def write_xlsx(path: Path, shared_strings: list[str], numbers: list[str] | None = None) -> None:
    items = "".join(f"<si><t>{text}</t></si>" for text in shared_strings)
    cells = "".join(f'<c t="s"><v>{index}</v></c>' for index in range(len(shared_strings)))
    cells += "".join(f"<c><v>{number}</v></c>" for number in (numbers or []))
    write_zip(
        path,
        {
            "xl/sharedStrings.xml": f"<sst>{items}</sst>",
            "xl/worksheets/sheet1.xml": f"<worksheet><sheetData><row>{cells}</row></sheetData></worksheet>",
        },
    )


def write_pptx(path: Path, slides: list[list[str]]) -> None:
    entries = {}
    for index, texts in enumerate(slides, start=1):
        runs = "".join(f"<a:t>{text}</a:t>" for text in texts)
        entries[f"ppt/slides/slide{index}.xml"] = f'<sld xmlns:a="urn:test"><cSld>{runs}</cSld></sld>'
    write_zip(path, entries)


def write_pdf(path: Path, text: str) -> None:
    def escape(value: str) -> str:
        return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream = f"BT /F1 14 Tf 72 720 Td ({escape(text)}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(output)
    output += b"xref\n0 6\n0000000000 65535 f \n"
    for offset in offsets:
        output += f"{offset:010d} 00000 n \n".encode()
    output += b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n" + str(xref_at).encode() + b"\n%%EOF\n"
    path.write_bytes(output)
