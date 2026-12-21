"""Text extraction tests for every supported readable format."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from project_hub.core.extractors import extract_text

from .helpers import write_docx, write_pdf, write_pptx, write_xlsx, write_zip


class ExtractorTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_plain_text_formats(self) -> None:
        (self.root / "notes.txt").write_text("Invoice number 42 café", encoding="utf-8")
        (self.root / "legacy.csv").write_bytes("client;amount\nAcme;100".encode("cp1252"))
        self.assertIn("Invoice number 42", extract_text(self.root / "notes.txt"))
        self.assertIn("Acme;100", extract_text(self.root / "legacy.csv"))

    def test_html_drops_scripts_and_keeps_visible_text(self) -> None:
        path = self.root / "page.html"
        path.write_text("<html><script>alert('x')</script><body><h1>Resume</h1><p>Skills</p></body></html>", encoding="utf-8")
        text = extract_text(path)
        self.assertIn("Resume", text)
        self.assertIn("Skills", text)
        self.assertNotIn("alert", text)

    def test_rtf_strips_control_words(self) -> None:
        path = self.root / "note.rtf"
        path.write_text(r"{\rtf1\ansi{\fonttbl\f0 Arial;} Invoice \b Amount Due\b0: 100}", encoding="utf-8")
        self.assertEqual(extract_text(path), "Invoice Amount Due: 100")

    def test_docx(self) -> None:
        path = self.root / "letter.docx"
        write_docx(path, ["Resume", "Work Experience", "Skills"])
        self.assertEqual(extract_text(path), "Resume Work Experience Skills")

    def test_xlsx(self) -> None:
        path = self.root / "sheet.xlsx"
        write_xlsx(path, ["Invoice Number", "Amount Due", "Total"], ["1200"])
        text = extract_text(path)
        self.assertIn("Invoice Number", text)
        self.assertIn("Amount Due", text)
        self.assertNotIn("1200", text)

    def test_pptx(self) -> None:
        path = self.root / "deck.pptx"
        write_pptx(path, [["Quarterly Report"], ["Executive Summary", "Findings"]])
        self.assertEqual(extract_text(path), "Quarterly Report Executive Summary Findings")

    def test_odt(self) -> None:
        path = self.root / "doc.odt"
        write_zip(path, {"content.xml": "<document><p>Meeting Minutes</p><p>Action items</p></document>"})
        self.assertEqual(extract_text(path), "Meeting Minutes Action items")

    def test_epub(self) -> None:
        path = self.root / "book.epub"
        write_zip(path, {"OEBPS/ch1.xhtml": "<html><body><p>Chapter One</p><p>The story begins.</p></body></html>"})
        self.assertEqual(extract_text(path), "Chapter One The story begins.")

    def test_eml(self) -> None:
        path = self.root / "mail.eml"
        path.write_text(
            "From: sender@example.com\nTo: me@example.com\nSubject: Invoice 99\n"
            "MIME-Version: 1.0\nContent-Type: text/plain; charset=utf-8\n\nPlease pay the amount due.\n",
            encoding="utf-8",
        )
        text = extract_text(path)
        self.assertIn("Subject: Invoice 99", text)
        self.assertIn("Please pay the amount due.", text)

    def test_pdf(self) -> None:
        path = self.root / "scan.pdf"
        write_pdf(path, "Invoice 1042 Bill To Acme Corp Amount Due 1240")
        text = extract_text(path)
        self.assertIn("Invoice 1042", text)
        self.assertIn("Amount Due", text)

    def test_corrupt_and_unsupported_files_return_empty_string(self) -> None:
        (self.root / "broken.docx").write_text("not a zip", encoding="utf-8")
        (self.root / "broken.pdf").write_bytes(b"%PDF-1.4 garbage")
        (self.root / "program.exe").write_bytes(b"MZ\x00\x01binary")
        self.assertEqual(extract_text(self.root / "broken.docx"), "")
        self.assertEqual(extract_text(self.root / "broken.pdf"), "")
        self.assertEqual(extract_text(self.root / "program.exe"), "")
        self.assertEqual(extract_text(self.root / "missing.txt"), "")

    def test_missing_entity_dtd_is_rejected(self) -> None:
        path = self.root / "evil.docx"
        write_zip(path, {"word/document.xml": '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "boom">]><w:document><w:t>&a;</w:t></w:document>'})
        self.assertEqual(extract_text(path), "")


if __name__ == "__main__":
    unittest.main()
