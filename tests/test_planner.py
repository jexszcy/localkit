"""Planner tests: scanning, every grouping mode, collisions, and cancellation."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path

from project_hub.core.models import OrganizationMode, OrganizerError, PlanCancelled
from project_hub.core.planner import (
    build_plan,
    resolve_unique_target,
    sanitize_group_name,
    scan_directory,
    scan_tree,
    validate_root,
)

INVOICE = "INVOICE Invoice Number: 1042 Bill To: Acme Corp Amount Due: $1,240.00 Subtotal $1,100 Tax $140 Payment Terms Net 30"


def snapshot(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


class PlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name).resolve()

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_scan_lists_files_and_folders_and_skips_dotfiles(self) -> None:
        (self.root / "b.txt").write_text("b", encoding="utf-8")
        (self.root / "A.txt").write_text("a", encoding="utf-8")
        (self.root / ".hidden.txt").write_text("h", encoding="utf-8")
        (self.root / "Existing").mkdir()
        listing = scan_directory(self.root)
        self.assertEqual([f.name for f in listing.files], ["A.txt", "b.txt"])
        self.assertEqual([f.name for f in listing.folders], ["Existing"])
        self.assertEqual([(s.name, s.reason) for s in listing.skipped], [(".hidden.txt", "Hidden")])

    def test_scan_tree_lists_nested_items_skips_hidden_and_honors_limit(self) -> None:
        (self.root / "a" / "deeper").mkdir(parents=True)
        (self.root / "a" / "deeper" / "note.txt").write_text("hi", encoding="utf-8")
        (self.root / ".hidden").mkdir()
        (self.root / ".hidden" / "secret.txt").write_text("secret", encoding="utf-8")
        entries, truncated = scan_tree(self.root)
        self.assertFalse(truncated)
        self.assertEqual(
            [entry.relative for entry in entries],
            ["a", str(Path("a") / "deeper"), str(Path("a") / "deeper" / "note.txt")],
        )
        self.assertTrue(entries[0].is_dir)
        self.assertTrue(entries[1].is_dir)
        self.assertFalse(entries[2].is_dir)
        self.assertEqual((entries[2].name, entries[2].size), ("note.txt", 2))
        self.assertGreater(entries[2].modified, 0)

        entries, truncated = scan_tree(self.root, limit=2)
        self.assertTrue(truncated)
        self.assertEqual(len(entries), 2)

        cancel_event = threading.Event()
        cancel_event.set()
        entries, truncated = scan_tree(self.root, cancel_event=cancel_event)
        self.assertEqual(entries, ())
        self.assertTrue(truncated)

    def test_content_mode_groups_by_meaning_with_format_fallback(self) -> None:
        (self.root / "bill.txt").write_text(INVOICE, encoding="utf-8")
        (self.root / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
        (self.root / "blank.txt").write_text("hello there friend", encoding="utf-8")
        plan = build_plan(self.root, OrganizationMode.CONTENT)
        targets = {m.source.name: m.target.relative_to(self.root).as_posix() for m in plan.moves}
        self.assertEqual(targets["bill.txt"], "Invoices & Receipts/bill.txt")
        self.assertEqual(targets["photo.png"], "Images/photo.png")
        self.assertEqual(targets["blank.txt"], "Documents/blank.txt")
        self.assertEqual(plan.groups, ("Invoices & Receipts", "Documents", "Images"))
        reasons = {m.source.name: m.reason for m in plan.moves}
        self.assertTrue(reasons["photo.png"])
        self.assertTrue(reasons["blank.txt"])

    def test_file_type_mode(self) -> None:
        for name in ("a.pdf", "b.xlsx", "c.png", "d.mp3", "e.xyz"):
            (self.root / name).write_bytes(b"x")
        plan = build_plan(self.root, OrganizationMode.FILE_TYPE)
        targets = {m.source.name: m.target.relative_to(self.root).as_posix() for m in plan.moves}
        self.assertEqual(targets["a.pdf"], "Documents/a.pdf")
        self.assertEqual(targets["b.xlsx"], "Spreadsheets/b.xlsx")
        self.assertEqual(targets["c.png"], "Images/c.png")
        self.assertEqual(targets["d.mp3"], "Audio/d.mp3")
        self.assertEqual(targets["e.xyz"], "Other Files/e.xyz")

    def test_extension_mode_and_compound_and_missing_extension(self) -> None:
        (self.root / "REPORT.PDF").write_bytes(b"x")
        (self.root / "backup.tar.gz").write_bytes(b"x")
        (self.root / "README").write_bytes(b"x")
        (self.root / "notes.txt").write_bytes(b"x")
        plan = build_plan(self.root, OrganizationMode.EXTENSION)
        targets = {m.source.name: m.target.relative_to(self.root).as_posix() for m in plan.moves}
        self.assertEqual(targets["REPORT.PDF"], "PDF/REPORT.PDF")
        self.assertEqual(targets["backup.tar.gz"], "TAR.GZ/backup.tar.gz")
        self.assertEqual(targets["README"], "NO EXTENSION/README")
        self.assertEqual(targets["notes.txt"], "TXT/notes.txt")
        self.assertEqual(plan.groups[-1], "NO EXTENSION")

    def test_name_mode(self) -> None:
        for name in ("apple.txt", "Banana.txt", "10-things.txt", "_draft.txt"):
            (self.root / name).write_bytes(b"x")
        plan = build_plan(self.root, OrganizationMode.NAME)
        targets = {m.source.name: m.target.relative_to(self.root).as_posix() for m in plan.moves}
        self.assertEqual(targets["apple.txt"], "A/apple.txt")
        self.assertEqual(targets["Banana.txt"], "B/Banana.txt")
        self.assertEqual(targets["10-things.txt"], "0-9/10-things.txt")
        self.assertEqual(targets["_draft.txt"], "#/_draft.txt")
        self.assertEqual(plan.groups, ("A", "B", "0-9", "#"))

    def test_modified_mode(self) -> None:
        old = self.root / "old.txt"
        new = self.root / "new.txt"
        old.write_bytes(b"x")
        new.write_bytes(b"x")
        os.utime(old, (datetime(2024, 3, 15, 12).timestamp(), datetime(2024, 3, 15, 12).timestamp()))
        os.utime(new, (datetime(2025, 11, 2, 9).timestamp(), datetime(2025, 11, 2, 9).timestamp()))
        plan = build_plan(self.root, OrganizationMode.MODIFIED)
        targets = {m.source.name: m.target.relative_to(self.root).as_posix() for m in plan.moves}
        self.assertEqual(targets["old.txt"], "2024-03/old.txt")
        self.assertEqual(targets["new.txt"], "2025-11/new.txt")
        self.assertEqual(plan.groups, ("2024-03", "2025-11"))

    def test_size_mode(self) -> None:
        (self.root / "tiny.txt").write_bytes(b"x" * 10)
        (self.root / "big.bin").write_bytes(b"x" * (2 * 1024 * 1024))
        plan = build_plan(self.root, OrganizationMode.SIZE)
        targets = {m.source.name: m.target.relative_to(self.root).as_posix() for m in plan.moves}
        self.assertEqual(targets["tiny.txt"], "01 - Under 100 KB/tiny.txt")
        self.assertEqual(targets["big.bin"], "03 - 1 MB to 10 MB/big.bin")

    def test_existing_folder_target_collision_gets_suffix(self) -> None:
        (self.root / "Documents").mkdir()
        (self.root / "Documents" / "report.pdf").write_bytes(b"old")
        (self.root / "report.pdf").write_bytes(b"new")
        plan = build_plan(self.root, OrganizationMode.FILE_TYPE)
        self.assertEqual(plan.moves[0].target, self.root / "Documents" / "report (1).pdf")

    def test_existing_file_blocking_group_name_uses_alternate_folder(self) -> None:
        (self.root / "Images").write_bytes(b"i am a file")
        (self.root / "photo.png").write_bytes(b"png")
        plan = build_plan(self.root, OrganizationMode.FILE_TYPE)
        self.assertEqual(plan.moves[0].target, self.root / "Images (2)" / "photo.png")

    def test_empty_folder_has_empty_plan(self) -> None:
        (self.root / "Sub").mkdir()
        plan = build_plan(self.root, OrganizationMode.CONTENT)
        self.assertEqual(plan.moves, ())
        self.assertEqual(plan.file_count, 0)
        self.assertEqual(plan.folder_count, 0)

    def test_plan_leaves_filesystem_untouched(self) -> None:
        (self.root / "bill.txt").write_text(INVOICE, encoding="utf-8")
        (self.root / "photo.png").write_bytes(b"png")
        (self.root / "Sub").mkdir()
        before = snapshot(self.root)
        for mode in OrganizationMode:
            build_plan(self.root, mode)
        self.assertEqual(snapshot(self.root), before)

    def test_cancellation_stops_plan(self) -> None:
        (self.root / "a.txt").write_bytes(b"a")
        (self.root / "b.txt").write_bytes(b"b")
        event = threading.Event()
        with self.assertRaises(PlanCancelled):
            build_plan(self.root, OrganizationMode.NAME, cancel_event=event, progress=lambda i, t, name: event.set())
        listing = scan_directory(self.root)
        self.assertEqual(len(listing.files), 2)

    def test_progress_reports_every_file(self) -> None:
        for name in ("a.txt", "b.txt", "c.txt"):
            (self.root / name).write_bytes(b"x")
        seen: list[tuple[int, int, str]] = []
        build_plan(self.root, OrganizationMode.NAME, progress=lambda *args: seen.append(args))
        self.assertEqual([(i, t) for i, t, _ in seen], [(1, 3), (2, 3), (3, 3)])

    def test_validate_root_rejects_file_and_missing(self) -> None:
        file_path = self.root / "file.txt"
        file_path.write_bytes(b"x")
        with self.assertRaises(OrganizerError):
            validate_root(file_path)
        with self.assertRaises(OrganizerError):
            validate_root(self.root / "missing")
        if os.name == "nt":
            with self.assertRaises(OrganizerError):
                validate_root(Path(self.root.anchor))

    def test_sanitize_group_name(self) -> None:
        self.assertEqual(sanitize_group_name('a<b>c:d"e/f\\g|h?i*j'), "a-b-c-d-e-f-g-h-i-j")
        self.assertEqual(sanitize_group_name("  name... "), "name")
        self.assertEqual(sanitize_group_name("CON"), "_CON")
        self.assertEqual(sanitize_group_name("???"), "---")
        self.assertEqual(sanitize_group_name(""), "Other Files")
        self.assertLessEqual(len(sanitize_group_name("x" * 200)), 80)

    def test_resolve_unique_target_respects_reserved(self) -> None:
        reserved: set[str] = set()
        first = resolve_unique_target(self.root, "a.txt", reserved)
        second = resolve_unique_target(self.root, "a.txt", reserved)
        third = resolve_unique_target(self.root, "a.txt", reserved)
        self.assertEqual(first.name, "a.txt")
        self.assertEqual(second.name, "a (1).txt")
        self.assertEqual(third.name, "a (2).txt")
        self.assertEqual(resolve_unique_target(self.root, "data.tar.gz").name, "data.tar.gz")


if __name__ == "__main__":
    unittest.main()
