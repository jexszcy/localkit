"""Headless self-check for the packaged executable (`LocalKit.exe --self-check`)."""

from __future__ import annotations

import csv
import os
import tempfile
import traceback
import zipfile
from pathlib import Path

from .core import cleaner_apps, cleaner_files, cleaner_safety
from .core import duplicates, image_tools, passwords, pdf_tools, renamer
from .core.archives import (
    add_to_archive,
    create_archive,
    delete_from_archive,
    extract_archive,
    list_archive,
)
from .core.converter import conversions_for, convert_file
from .core.extractors import extract_text
from .core import jexter_downloads as downloads
from .core import updater
from .core.jexter import (
    confirmation_for,
    execute_command,
    known_open_target,
    normalize_voice_text,
    parse_command,
    parse_plan,
)
from .core.jexter_brain import BrainError, interpret
from .core.jexter_voice import Recorder
from .core.models import OrganizationMode
from .core.notes_store import NotesStore
from .core.operations import apply_plan, latest_undo, undo_latest
from .core.planner import build_plan, scan_directory
from .core.search import match_spans, matches


def _write_docx(path: Path, text: str) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            f"<document><body><p><t>{text}</t></p></body></document>",
        )


def _write_pdf(path: Path, text: str) -> None:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 14 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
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


def run_self_check() -> tuple[bool, str]:
    os.environ["LOCALKIT_NO_OFFICE"] = "1"  # check the app's own code, without starting Office
    try:
        with tempfile.TemporaryDirectory(prefix="projecthub-selfcheck-") as temp:
            base = Path(temp)
            root = base / "inbox"
            journal = base / "undo"
            root.mkdir()
            (root / "notes.txt").write_text("Shopping list: milk, eggs, bread. Reminder: call mom.", encoding="utf-8")
            (root / "Invoice 1042.txt").write_text(
                "INVOICE 1042\nBill To: Acme Corp\nAmount Due: $120.00\nSubtotal: $100.00\nPayment Terms: Net 30\n",
                encoding="utf-8",
            )
            _write_pdf(
                root / "bill.pdf",
                "INVOICE 1042 Bill To: Acme Corp Amount Due: $120.00 Subtotal: $100.00 Payment Terms: Net 30",
            )
            _write_docx(
                root / "letter.docx",
                "JANE DOE Resume Professional Experience: Software Engineer Skills: Python, SQL Education: BS Computer Science",
            )
            (root / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\nnot-a-real-image-but-typed-as-png")
            (root / "nested").mkdir()
            (root / "nested" / "deep.txt").write_text("deep", encoding="utf-8")

            listing = scan_directory(root)
            assert len(listing.files) == 5, "scan should find five files"
            from .core.planner import scan_tree

            tree, truncated = scan_tree(root)
            assert not truncated and any(entry.relative.endswith("deep.txt") for entry in tree)

            content_plan = build_plan(root, OrganizationMode.CONTENT)
            groups = {move.source.name: move.target.parent.name for move in content_plan.moves}
            assert groups["Invoice 1042.txt"] == "Invoices & Receipts", groups
            assert groups["bill.pdf"] == "Invoices & Receipts", groups
            assert groups["letter.docx"] == "Resumes & Careers", groups
            assert groups["notes.txt"] == "Notes & Personal", groups
            assert groups["photo.png"] == "Images", groups

            type_plan = build_plan(root, OrganizationMode.FILE_TYPE)
            result = apply_plan(type_plan, journal_dir=journal)
            assert result.moved == 5 and not result.failures, result
            for name in ("Invoice 1042.txt", "bill.pdf", "letter.docx", "notes.txt"):
                assert (root / "Documents" / name).is_file(), name
            assert (root / "Images" / "photo.png").is_file()
            assert latest_undo(journal) is not None

            undo = undo_latest(journal)
            assert undo.restored == 5 and not undo.failures, undo
            for name in ("Invoice 1042.txt", "bill.pdf", "letter.docx", "notes.txt", "photo.png"):
                assert (root / name).is_file(), name
            assert latest_undo(journal) is None
            assert not (root / "Documents").exists() and not (root / "Images").exists()

            notes_db = base / "notes.db"
            store = NotesStore(notes_db)
            try:
                draft = store.create_note()
                assert draft.display_title == "Untitled note", draft
                updated = store.update_note(
                    draft.id,
                    title="Trip checklist",
                    body_html="<h1>Trip</h1><p>☐ Pack bags</p>",
                    body_text="Trip\n☐ Pack bags",
                )
                assert updated is not None and updated.title == "Trip checklist", updated
                store.create_note(title="Recipes", body_html="<p>Garlic pasta</p>", body_text="Garlic pasta")
                assert [note.title for note in store.list_notes("pack bags")] == ["Trip checklist"]
                assert len(store.list_notes()) == 2
                assert store.delete_note(draft.id) and store.get_note(draft.id) is None
            finally:
                store.close()
            reopened = NotesStore(notes_db)
            try:
                assert [note.title for note in reopened.list_notes()] == ["Recipes"]
            finally:
                reopened.close()

            def conversion_for(path: Path, suffix: str):
                return next(item for item in conversions_for(path) if item.target_suffix == suffix)

            csv_path = base / "table.csv"
            csv_path.write_text("Name,Amount\nAcme,1200\nBeta,0050\n", encoding="utf-8")
            xlsx_path = convert_file(csv_path, conversion_for(csv_path, "xlsx"))
            assert zipfile.is_zipfile(xlsx_path)
            csv_roundtrip = convert_file(
                xlsx_path, conversion_for(xlsx_path, "csv"), output_dir=base / "roundtrip"
            )
            csv_rows = list(csv.reader(csv_roundtrip.read_text(encoding="utf-8-sig").splitlines()))
            assert csv_rows == [["Name", "Amount"], ["Acme", "1200"], ["Beta", "0050"]], csv_rows

            text_path = base / "letter.txt"
            text_path.write_text("Hello from Project Hub.\nSecond line.", encoding="utf-8")
            pdf_path = convert_file(text_path, conversion_for(text_path, "pdf"))
            from pypdf import PdfReader

            pdf_text = PdfReader(str(pdf_path)).pages[0].extract_text() or ""
            assert "Hello from Project Hub." in pdf_text, pdf_text
            docx_path = convert_file(pdf_path, conversion_for(pdf_path, "docx"))
            assert "Hello from Project Hub." in extract_text(docx_path)
            pdf_again = convert_file(docx_path, conversion_for(docx_path, "pdf"))
            pdf_again_text = PdfReader(str(pdf_again)).pages[0].extract_text() or ""
            assert "Hello from Project Hub." in pdf_again_text, pdf_again_text

            png_path = base / "sample.png"
            from PySide6.QtGui import QImage

            image = QImage(32, 24, QImage.Format.Format_RGB32)
            image.fill(0xFF336699)
            assert image.save(str(png_path), "PNG")
            jpg_path = convert_file(png_path, conversion_for(png_path, "jpg"))
            assert QImage(str(jpg_path)).width() == 32
            webp_path = convert_file(png_path, conversion_for(png_path, "webp"))
            assert QImage(str(webp_path)).height() == 24

            archive_source = base / "archive-src"
            (archive_source / "nested").mkdir(parents=True)
            (archive_source / "top.txt").write_text("top level", encoding="utf-8")
            (archive_source / "nested" / "deep.txt").write_text("deep", encoding="utf-8")
            bundle = create_archive([archive_source], base / "bundle.zip")
            archive_names = sorted(entry.name for entry in list_archive(bundle) if not entry.is_dir)
            assert archive_names == ["archive-src/nested/deep.txt", "archive-src/top.txt"], archive_names
            extracted = extract_archive(bundle)
            assert (
                extracted.destination / "archive-src" / "top.txt"
            ).read_text(encoding="utf-8") == "top level"
            extra = base / "extra.txt"
            extra.write_text("extra", encoding="utf-8")
            assert add_to_archive(bundle, [extra]) == 1
            assert any(entry.name == "extra.txt" for entry in list_archive(bundle))
            assert delete_from_archive(bundle, ["archive-src/top.txt"]) == 1
            assert not any(entry.name == "archive-src/top.txt" for entry in list_archive(bundle))

            # Cleaner: protection rules, size order, permanent delete (temp files only)
            assert cleaner_safety.refusal(os.environ.get("SystemRoot", "C:\\Windows")) is not None
            assert cleaner_safety.refusal(Path.home() / ".ssh" / "id_rsa") is not None
            doomed = base / "cleaner-doomed"
            (doomed / "sub").mkdir(parents=True)
            (doomed / "sub" / "big.bin").write_bytes(b"x" * 4096)
            (doomed / "small.bin").write_bytes(b"x" * 16)
            listed = cleaner_files.list_items(doomed)
            assert [item.name for item in listed] == ["sub", "small.bin"], listed
            deleted = cleaner_files.hard_delete([doomed])
            assert deleted.deleted == [doomed] and not doomed.exists() and not deleted.failed, deleted
            assert cleaner_apps.parse_entry("k", {"DisplayName": "Microsoft Edge", "UninstallString": "x"}) is None
            assert cleaner_apps.parse_entry("k", {"DisplayName": "Cool App", "UninstallString": "x"}) is not None

            # Machine Optimizer: unknown tasks refused, admin tasks never run without admin, a clean task works
            from .core import optimizer

            try:
                optimizer.run_task("format_disk")
                raise AssertionError("unknown optimizer task was accepted")
            except optimizer.OptimizerError:
                pass
            junk = base / "optimizer-junk"
            junk.mkdir()
            assert optimizer.clean_folder(junk, 1) == (0, 0)  # outside the allowed cache roots: refused
            assert {t.id for t in optimizer.TASKS if t.admin} >= {"sfc", "dism_restore", "prefetch"}

            # PDF Tools, Image Tools, Duplicate Finder, Bulk Renamer, Password Generator
            merged = pdf_tools.merge([pdf_path, pdf_again])
            assert pdf_tools.page_count(merged) == 2
            assert pdf_tools.page_count(pdf_tools.extract(merged, "2")) == 1
            clean = image_tools.process(png_path, longest_side=16, target="webp")
            assert QImage(str(clean)).width() == 16
            twins = base / "twins"
            twins.mkdir()
            for name in ("one.txt", "two.txt"):
                (twins / name).write_text("same", encoding="utf-8")
            found = duplicates.find_duplicates(twins)
            assert len(found.groups) == 1, found
            assert duplicates.safe_to_delete(found.groups, set(found.groups[0].paths))[0] == []
            renames = renamer.plan(renamer.list_files(twins), renamer.Rules(pattern="file {n}"))
            assert renamer.apply(twins, renames, journal=base / "rename-undo") == (2, [])
            assert renamer.undo(base / "rename-undo").restored == 2 and (twins / "one.txt").is_file()
            assert len(passwords.password(20, ("lower", "digits"))) == 20

            # Hardware Monitor: live readings stay in range and report real totals
            from .core import hardware

            monitor = hardware.Sampler().snapshot()
            assert monitor.ram_total > 0 and 0.0 <= monitor.ram_percent <= 100.0, monitor
            assert 0.0 <= monitor.cpu_percent <= 100.0, monitor
            assert monitor.process_count >= 1 and monitor.uptime_seconds > 0, monitor
            assert len(monitor.processes) <= 7, monitor.processes
            assert all(disk.total > 0 and 0 <= disk.free <= disk.total for disk in monitor.disks)
            assert hardware.system_info().cores >= 1

            # Search: every word must match (case-insensitive) and highlight spans merge
            assert matches("Invoice March.pdf", "march invoice")
            assert not matches("Invoice March.pdf", "invoice april")
            assert match_spans("Invoice invoice.pdf", "invoice") == [(0, 7), (8, 15)]

            assert parse_command("open notepad").kind == "open"
            assert parse_command("switch to the Notepad window").target == "Notepad"
            assert parse_command("lock pc").kind == "lock"
            assert confirmation_for(parse_command("lock pc")) is not None
            assert confirmation_for(parse_command("close Notepad")) is not None
            assert confirmation_for(parse_command("open notepad")) is None
            assert confirmation_for(parse_command("open setup.exe")) is not None
            assert execute_command(parse_command("help")).ok
            assert not execute_command(parse_command("make me a sandwich")).ok
            assert parse_command("open notepad.").target == "notepad"
            assert normalize_voice_text("Hey BIT, open Notepad.") == ("open Notepad", True)
            assert normalize_voice_text(
                "good day bit, can you open my edge browser"
            ) == ("can you open my edge browser", True)
            assert known_open_target("notepad") and not known_open_target("music")
            assert parse_command("delete my files").kind == "blocked"
            assert not execute_command(parse_command("delete my files")).ok
            assert parse_command("reopen tab").target == "reopen tab"
            for removed in (
                "move mouse left 200", "click", "scroll down",
                "press ctrl+s in notepad", "trigger ctrl+shift+r at edge browser",
                "type hello in notepad",
            ):
                assert parse_command(removed).kind == "unknown", removed
            assert execute_command(parse_command("list apps")).ok
            assert parse_command("find my monorepos folder").kind == "find"
            assert len(parse_plan("open notepad then open calculator")) == 2
            assert [c.kind for c in parse_plan(
                "open a folder in c:\\ and start powershell there and type git status there"
            )] == ["open", "shell", "shell_type"]
            assert confirmation_for(parse_command("type git status there")) is not None
            assert parse_command("start claude code").kind == "shell_type"
            assert parse_command("learn my pc").kind == "learn"
            assert parse_command("search the web for app store connect").kind == "web"
            assert [c.kind for c in parse_plan("open notepad, tell me a joke and open edge")] == [
                "open", "unknown", "open",
            ]
            assert parse_command("remember that navigot means navicat").kind == "teach"
            assert parse_command("reopen my last apps").kind == "reopen_apps"
            assert Recorder().level() == 0
            assert downloads.SPEECH_MODELS and downloads.BRAIN_MODELS
            assert updater.parse_version("v1.2.3") == (1, 2, 3) and updater.EXE_ASSET
            assert downloads.RUNTIME_SHA256 and downloads.BRAIN_RUNTIME_SHA256
            assert all(model.size > 0 and len(model.sha256) == 64 for model in downloads.BRAIN_MODELS)
            try:
                interpret("hello", base=base / "no-brain")
            except BrainError:
                pass
            else:
                raise AssertionError("missing local brain should report an error")
        return (
            True,
            "self-check passed: scan, content grouping, plan, apply, undo, notes SQLite CRUD, "
            "converter CSV/Excel, Word/PDF/text, PNG/JPG/WebP, archive ZIP create/browse/extract/edit, "
            "PDF merge/extract, image clean copy, duplicates, bulk rename + undo, passwords, "
            "hardware monitor readings, search matching,BIT command parsing, voice normalization, brain fallback guard, confirmations, "
            "and control commands (apps, browser shortcuts, shell typing, destructive block)",
        )
    except Exception:
        return False, "self-check failed:\n" + traceback.format_exc()
