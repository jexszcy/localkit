"""Offline content classifier tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from project_hub.core.content import (
    CONTENT_GROUP_ORDER,
    MIN_CONTENT_SCORE,
    classify_file,
    classify_text,
)
from project_hub.core.filekinds import BROAD_TYPE_ORDER

SAMPLES: dict[str, tuple[str, str]] = {
    "Invoices & Receipts": (
        "invoice",
        "INVOICE Invoice Number: 1042 Bill To: Acme Corp Amount Due: $1,240.00 "
        "Subtotal $1,100 Tax $140 Payment Terms Net 30",
    ),
    "Contracts & Legal": (
        "contract",
        "NON-DISCLOSURE AGREEMENT This Agreement is entered into by and between the parties. "
        "Governing law and jurisdiction. In witness whereof signature.",
    ),
    "Banking & Finance": (
        "bank",
        "BANK STATEMENT Statement Period 01 Nov to 30 Nov. Account Number 123. "
        "Opening Balance 500. Deposits 200. Withdrawals 100. Closing Balance 600.",
    ),
    "Tax & Payroll": (
        "tax",
        "Form W-2 Wage and Tax Statement Tax Year 2025. Gross Pay 60,000. Withholding 8,000. "
        "Taxable income. Employer identification number. Payroll.",
    ),
    "Resumes & Careers": (
        "resume",
        "JANE DOE Resume. Professional Experience: Software Engineer. Skills: Python, SQL. "
        "Education: BS Computer Science. References available.",
    ),
    "Medical & Health": (
        "medical",
        "Patient: Juan Dela Cruz Diagnosis: Hypertension Prescription: Amlodipine 5mg "
        "Dosage once daily. Physician: Dr. Santos.",
    ),
    "School & Research": (
        "school",
        "Abstract. This thesis examines the hypothesis. Literature review and methodology. "
        "Bibliography and citations. Research paper for university coursework.",
    ),
    "Meeting Notes & Minutes": (
        "meeting",
        "Meeting Minutes Agenda Attendees: Ana, Ben, Cy Action Items: send report "
        "Next Steps follow-up next week",
    ),
    "Reports & Proposals": (
        "report",
        "Quarterly Business Report Executive Summary. Prepared by Finance. Key findings and "
        "recommendations. Revenue and expenses analysis. Table of Contents.",
    ),
    "Projects & Plans": (
        "project",
        "Project Plan. Milestones, deliverables, tasks, owner, deadline. "
        "Sprint planning roadmap and risk register.",
    ),
    "Travel & Tickets": (
        "travel",
        "BOARDING PASS Passenger: Juan Dela Cruz Flight PR 123 Gate 7 Seat 12A "
        "Departure 08:00 PNR ABC123",
    ),
    "Recipes & Food": (
        "recipe",
        "Garlic Pasta Recipe. Ingredients: 2 tablespoons olive oil, garlic, onion, flour. "
        "Instructions: boil water, simmer 10 minutes, stir. Servings: 4.",
    ),
    "Guides & Manuals": (
        "guide",
        "User Manual. Important safeguards. Read all instructions. Troubleshooting. "
        "Warranty. Specifications. Quick Start Guide.",
    ),
    "Notes & Personal": (
        "notes",
        "Shopping list: milk, eggs, bread. Reminder: call mom. Don't forget to buy candles for birthday.",
    ),
    "Email & Messages": (
        "email",
        "Subject: Newsletter. From: news@example.com To: me. You are receiving this email "
        "because you subscribed. Unsubscribe here. View in browser.",
    ),
    "Ebooks & Reading": (
        "ebook",
        "Chapter One. The old house stood silent. Prologue. All rights reserved. "
        "ISBN 978-1-2345. Publisher: North Press. This book is a work of fiction.",
    ),
}


class ContentClassifierTests(unittest.TestCase):
    def test_every_intent_category_is_represented_and_ordered(self) -> None:
        for group in SAMPLES:
            self.assertIn(group, CONTENT_GROUP_ORDER)
        for broad in BROAD_TYPE_ORDER:
            self.assertIn(broad, CONTENT_GROUP_ORDER)

    def test_sample_documents_land_in_expected_categories(self) -> None:
        for expected, (label, text) in SAMPLES.items():
            with self.subTest(label=label):
                group, terms, score = classify_text(text)
                self.assertEqual(group, expected)
                self.assertGreaterEqual(score, MIN_CONTENT_SCORE)
                self.assertTrue(terms)

    def test_weak_generic_words_do_not_classify(self) -> None:
        group, terms, score = classify_text("The total amount is paid in full. Thank you.")
        self.assertIsNone(group)
        self.assertEqual(terms, ())
        self.assertEqual(score, 0.0)

    def test_empty_text_is_not_classified(self) -> None:
        self.assertEqual(classify_text(""), (None, (), 0.0))

    def test_filename_alone_cannot_classify(self) -> None:
        self.assertEqual(classify_text("The weather was calm and the sea was blue.", "invoice 2026"), (None, (), 0.0))

    def test_classify_file_text_invoice_and_fallbacks(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "invoice.txt").write_text(SAMPLES["Invoices & Receipts"][1], encoding="utf-8")
            (root / "plain.txt").write_text("Nothing in particular is written here at all.", encoding="utf-8")
            (root / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (root / "app.py").write_text("def main():\n    return 1\n", encoding="utf-8")
            (root / "mail.eml").write_text("From: a@b.c\nSubject: Hello\n\nJust saying hi.", encoding="utf-8")

            invoice = classify_file(root / "invoice.txt")
            self.assertEqual(invoice.group, "Invoices & Receipts")
            self.assertFalse(invoice.used_fallback)
            self.assertTrue(invoice.reason.startswith("Content: "))

            plain = classify_file(root / "plain.txt")
            self.assertEqual(plain.group, "Documents")
            self.assertTrue(plain.used_fallback)
            self.assertGreater(plain.readable_chars, 0)

            photo = classify_file(root / "photo.png")
            self.assertEqual(photo.group, "Images")
            self.assertTrue(photo.used_fallback)

            code = classify_file(root / "app.py")
            self.assertEqual(code.group, "Code & Technical")
            self.assertTrue(code.used_fallback)

            mail = classify_file(root / "mail.eml")
            self.assertEqual(mail.group, "Email & Messages")


if __name__ == "__main__":
    unittest.main()
