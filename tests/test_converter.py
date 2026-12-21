"""Tests for the offline File Converter engine."""

from __future__ import annotations

import csv
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from project_hub.core.converter import (  # noqa: E402
    ConversionError,
    conversions_for,
    convert_file,
    output_path_for,
)
from project_hub.core.extractors import extract_text  # noqa: E402

from .helpers import write_docx, write_pdf, write_zip  # noqa: E402


def conversion_for(path: Path, suffix: str):
    return next(item for item in conversions_for(path) if item.target_suffix == suffix)


class ConverterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_csv_to_xlsx_and_back_preserves_values(self) -> None:
        source = self.root / "people.csv"
        source.write_text(
            'Name,Amount,Code,Note\nAcme,1200,00123,"hello, world"\nBeta,50.5,0042,café\n',
            encoding="utf-8",
        )
        xlsx = convert_file(source, conversion_for(source, "xlsx"))
        self.assertEqual(xlsx.name, "people.xlsx")
        with zipfile.ZipFile(xlsx) as archive:
            names = set(archive.namelist())
            self.assertIn("[Content_Types].xml", names)
            self.assertIn("xl/workbook.xml", names)
            self.assertIn("xl/worksheets/sheet1.xml", names)
            sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("inlineStr", sheet)
            self.assertIn('<v>1200</v>', sheet)

        back = convert_file(xlsx, conversion_for(xlsx, "csv"), output_dir=self.root / "back")
        with back.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(
            rows,
            [
                ["Name", "Amount", "Code", "Note"],
                ["Acme", "1200", "00123", "hello, world"],
                ["Beta", "50.5", "0042", "café"],
            ],
        )

    def test_text_files_roundtrip_through_pdf_and_docx(self) -> None:
        source = self.root / "letter.txt"
        source.write_text("Hello from Project Hub.\nSecond line (kept).", encoding="utf-8")

        pdf = convert_file(source, conversion_for(source, "pdf"))
        from pypdf import PdfReader

        text = PdfReader(str(pdf)).pages[0].extract_text() or ""
        self.assertIn("Hello from Project Hub.", text)
        self.assertIn("Second line (kept).", text)

        docx = convert_file(pdf, conversion_for(pdf, "docx"))
        self.assertIn("Hello from Project Hub.", extract_text(docx))

        pdf_again = convert_file(docx, conversion_for(docx, "pdf"))
        again = PdfReader(str(pdf_again)).pages[0].extract_text() or ""
        self.assertIn("Hello from Project Hub.", again)

        txt = convert_file(docx, conversion_for(docx, "txt"))
        self.assertIn("Second line (kept).", txt.read_text(encoding="utf-8"))

        txt_from_pdf = convert_file(pdf, conversion_for(pdf, "txt"))
        self.assertIn("Second line (kept).", txt_from_pdf.read_text(encoding="utf-8"))

    def test_docx_and_txt_to_docx_and_multi_page_pdf(self) -> None:
        docx = self.root / "memo.docx"
        write_docx(docx, ["First paragraph", "Second paragraph"])
        pdf = convert_file(docx, conversion_for(docx, "pdf"))
        self.assertIn("First paragraph", extract_text(pdf))

        long_text = self.root / "long.txt"
        long_text.write_text("\n".join(f"Line {index}" for index in range(120)), encoding="utf-8")
        many = convert_file(long_text, conversion_for(long_text, "pdf"))
        from pypdf import PdfReader

        reader = PdfReader(str(many))
        self.assertGreaterEqual(len(reader.pages), 2)
        self.assertIn("Line 0", reader.pages[0].extract_text() or "")
        self.assertIn("Line 119", reader.pages[-1].extract_text() or "")

        new_docx = convert_file(long_text, conversion_for(long_text, "docx"))
        self.assertIn("Line 119", extract_text(new_docx))

    def test_pdf_without_text_reports_clear_error(self) -> None:
        blank = self.root / "blank.pdf"
        write_pdf(blank, "")
        with self.assertRaises(ConversionError) as caught:
            convert_file(blank, conversion_for(blank, "txt"))
        self.assertIn("No selectable text", str(caught.exception))
        self.assertEqual(list(self.root.glob("blank.*")), [blank])

    def test_pdf_to_docx_preserves_page_break(self) -> None:
        from pypdf import PdfReader, PdfWriter

        text_pdf = self.root / "page.txt"
        text_pdf.write_text("Page content", encoding="utf-8")
        one_page = convert_file(text_pdf, conversion_for(text_pdf, "pdf"))
        reader = PdfReader(str(one_page))
        writer = PdfWriter()
        writer.add_page(reader.pages[0])
        writer.add_page(reader.pages[0])
        two_pages = self.root / "two-pages.pdf"
        with two_pages.open("wb") as handle:
            writer.write(handle)

        docx = convert_file(two_pages, conversion_for(two_pages, "docx"))
        with zipfile.ZipFile(docx) as archive:
            document = archive.read("word/document.xml").decode("utf-8")
        self.assertIn('w:type="page"', document)
        self.assertGreaterEqual(document.count("Page content"), 2)

        blank = self.root / "blank.pdf"
        write_pdf(blank, "")
        with self.assertRaises(ConversionError):
            convert_file(blank, conversion_for(blank, "docx"))

    def test_image_conversions_and_alpha_flattening(self) -> None:
        source = self.root / "logo.png"
        image = QImage(32, 24, QImage.Format.Format_ARGB32)
        image.fill(QColor(255, 0, 0, 128))
        self.assertTrue(image.save(str(source), "PNG"))

        targets = {item.target_suffix for item in conversions_for(source)}
        self.assertEqual(targets, {"jpg", "bmp", "webp"})

        jpg = convert_file(source, conversion_for(source, "jpg"))
        loaded = QImage(str(jpg))
        self.assertFalse(loaded.isNull())
        self.assertEqual((loaded.width(), loaded.height()), (32, 24))
        corner = loaded.pixelColor(0, 0)
        self.assertGreater(corner.red(), 200)
        self.assertGreater(corner.green(), 120)
        self.assertGreater(corner.blue(), 120)

        webp = convert_file(jpg, conversion_for(jpg, "webp"))
        self.assertEqual(QImage(str(webp)).width(), 32)

        bmp = convert_file(source, conversion_for(source, "bmp"))
        self.assertEqual(QImage(str(bmp)).height(), 24)

    def test_output_names_never_overwrite_existing_files(self) -> None:
        source = self.root / "report.csv"
        source.write_text("a,b\n1,2\n", encoding="utf-8")
        first = self.root / "report.xlsx"
        first.write_text("keep me", encoding="utf-8")
        self.assertEqual(output_path_for(source, "xlsx"), self.root / "report (converted).xlsx")
        output = convert_file(source, conversion_for(source, "xlsx"))
        self.assertEqual(output, self.root / "report (converted).xlsx")
        self.assertEqual(first.read_text(encoding="utf-8"), "keep me")
        second = convert_file(source, conversion_for(source, "xlsx"))
        self.assertEqual(second, self.root / "report (converted 2).xlsx")
        self.assertEqual(source.read_text(encoding="utf-8"), "a,b\n1,2\n")

    def test_unsupported_missing_and_corrupt_files(self) -> None:
        archive = self.root / "archive.zip"
        archive.write_bytes(b"PK")
        self.assertEqual(conversions_for(archive), [])

        source = self.root / "notes.txt"
        source.write_text("hello", encoding="utf-8")
        with self.assertRaises(ConversionError) as caught:
            convert_file(self.root / "missing.txt", conversion_for(source, "pdf"))
        self.assertIn("no longer exists", str(caught.exception))

        bad = self.root / "bad.xlsx"
        bad.write_bytes(b"not a zip")
        with self.assertRaises(ConversionError) as caught:
            convert_file(bad, conversion_for(bad, "csv"))
        self.assertIn("can't be read", str(caught.exception))
        self.assertFalse((self.root / "bad.csv").exists())

        wrong = self.root / "mismatch.csv"
        wrong.write_text("a\n1\n", encoding="utf-8")
        with self.assertRaises(ConversionError) as caught:
            convert_file(wrong, conversion_for(source, "pdf"))
        self.assertIn("doesn't match", str(caught.exception))

        corrupt_docx = self.root / "broken.docx"
        write_zip(corrupt_docx, {"word/document.xml": "<not-xml"})
        with self.assertRaises(ConversionError):
            convert_file(corrupt_docx, conversion_for(corrupt_docx, "txt"))


if __name__ == "__main__":
    unittest.main()
