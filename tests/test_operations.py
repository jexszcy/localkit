"""Apply/undo tests: journaling, collisions, rollback, conflicts, and tampering."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_hub.core import operations
from project_hub.core.models import OrganizationMode, OrganizationPlan, OrganizerError, PlannedMove
from project_hub.core.operations import apply_plan, latest_undo, undo_latest
from project_hub.core.planner import build_plan


class OperationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        base = Path(self._temp.name)
        self.root = base / "work"
        self.root.mkdir()
        self.journal_dir = base / "journal"

    def tearDown(self) -> None:
        self._temp.cleanup()

    def journals(self) -> list[Path]:
        if not self.journal_dir.exists():
            return []
        return sorted(self.journal_dir.glob("undo-*.json"))

    def test_apply_and_undo_roundtrip_removes_created_folders(self) -> None:
        (self.root / "a.txt").write_text("alpha", encoding="utf-8")
        (self.root / "b.png").write_bytes(b"png")
        plan = build_plan(self.root, OrganizationMode.FILE_TYPE)
        result = apply_plan(plan, journal_dir=self.journal_dir)
        self.assertEqual(result.moved, 2)
        self.assertEqual(result.failures, ())
        self.assertEqual(set(result.folders_touched), {"Documents", "Images"})
        self.assertIsNotNone(result.journal_path)
        self.assertEqual(result.journal_path.parent, self.journal_dir)
        self.assertEqual((self.root / "Documents" / "a.txt").read_text(encoding="utf-8"), "alpha")
        self.assertTrue((self.root / "Images" / "b.png").is_file())
        self.assertFalse((self.root / "a.txt").exists())

        info = latest_undo(self.journal_dir)
        self.assertIsNotNone(info)
        self.assertEqual(info.file_count, 2)
        self.assertEqual(info.root, self.root)
        self.assertEqual(info.mode, "file_type")

        undone = undo_latest(self.journal_dir)
        self.assertEqual(undone.restored, 2)
        self.assertEqual(undone.failures, ())
        self.assertIsNone(undone.remaining_journal)
        self.assertTrue((self.root / "a.txt").is_file())
        self.assertTrue((self.root / "b.png").is_file())
        self.assertFalse((self.root / "Documents").exists())
        self.assertFalse((self.root / "Images").exists())
        self.assertIsNone(latest_undo(self.journal_dir))
        self.assertEqual(self.journals(), [])

    def test_preexisting_folder_is_kept_on_undo(self) -> None:
        docs = self.root / "Documents"
        docs.mkdir()
        (docs / "keep.pdf").write_bytes(b"keep")
        (self.root / "report.pdf").write_bytes(b"report")
        plan = build_plan(self.root, OrganizationMode.FILE_TYPE)
        result = apply_plan(plan, journal_dir=self.journal_dir)
        self.assertEqual(result.moved, 1)
        self.assertTrue((docs / "report.pdf").is_file())
        undo_latest(self.journal_dir)
        self.assertTrue((self.root / "report.pdf").is_file())
        self.assertTrue((docs / "keep.pdf").is_file())
        self.assertFalse((docs / "report.pdf").exists())

    def test_empty_plan_is_noop(self) -> None:
        plan = build_plan(self.root, OrganizationMode.CONTENT)
        result = apply_plan(plan, journal_dir=self.journal_dir)
        self.assertEqual((result.moved, result.failures, result.journal_path, result.folders_touched), (0, (), None, ()))
        self.assertEqual(self.journals(), [])
        with self.assertRaises(OrganizerError):
            undo_latest(self.journal_dir)

    def test_apply_time_collision_gets_unique_name_and_is_reversible(self) -> None:
        (self.root / "note.txt").write_text("hello", encoding="utf-8")
        plan = build_plan(self.root, OrganizationMode.NAME)
        docs = self.root / "N"
        docs.mkdir()
        (docs / "note.txt").write_text("squatter", encoding="utf-8")
        result = apply_plan(plan, journal_dir=self.journal_dir)
        self.assertEqual(result.moved, 1)
        self.assertTrue((docs / "note (1).txt").is_file())
        self.assertEqual((docs / "note.txt").read_text(encoding="utf-8"), "squatter")
        undo_latest(self.journal_dir)
        self.assertTrue((self.root / "note.txt").is_file())
        self.assertEqual((docs / "note.txt").read_text(encoding="utf-8"), "squatter")
        self.assertFalse((docs / "note (1).txt").exists())

    def test_group_destination_blocked_by_file_is_failure_not_overwrite(self) -> None:
        (self.root / "a.txt").write_bytes(b"a")
        (self.root / "b.png").write_bytes(b"b")
        plan = build_plan(self.root, OrganizationMode.FILE_TYPE)
        (self.root / "Documents").write_bytes(b"blocker")
        result = apply_plan(plan, journal_dir=self.journal_dir)
        self.assertEqual(result.moved, 1)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(result.failures[0].source.name, "a.txt")
        self.assertTrue((self.root / "a.txt").is_file())
        self.assertEqual((self.root / "Documents").read_bytes(), b"blocker")
        self.assertEqual(self.journals().__len__(), 1)
        undo_latest(self.journal_dir)
        self.assertTrue((self.root / "b.png").is_file())
        self.assertFalse((self.root / "Images").exists())

    def test_partial_rename_failure_keeps_journal_consistent(self) -> None:
        (self.root / "alpha.txt").write_bytes(b"a")
        (self.root / "beta.txt").write_bytes(b"b")
        plan = build_plan(self.root, OrganizationMode.NAME)
        real_rename = os.rename
        calls = {"count": 0}

        def flaky_rename(src, dst, *args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 2:
                raise PermissionError(13, "in use")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(operations.os, "rename", side_effect=flaky_rename):
            result = apply_plan(plan, journal_dir=self.journal_dir)
        self.assertEqual(result.moved, 1)
        self.assertEqual([f.source.name for f in result.failures], ["beta.txt"])
        self.assertTrue((self.root / "A" / "alpha.txt").is_file())
        self.assertTrue((self.root / "beta.txt").is_file())
        payload = json.loads(self.journals()[0].read_text(encoding="utf-8"))
        self.assertEqual(len(payload["moves"]), 1)
        self.assertEqual(payload["moves"][0]["to"], str(self.root / "A" / "alpha.txt"))
        undo = undo_latest(self.journal_dir)
        self.assertEqual(undo.restored, 1)
        self.assertTrue((self.root / "alpha.txt").is_file())

    def test_journal_write_failure_rolls_back_all_moves(self) -> None:
        (self.root / "alpha.txt").write_bytes(b"a")
        (self.root / "beta.png").write_bytes(b"b")
        plan = build_plan(self.root, OrganizationMode.FILE_TYPE)
        with mock.patch.object(operations, "_write_new_journal", side_effect=OSError(28, "disk full")):
            with self.assertRaises(OrganizerError) as ctx:
                apply_plan(plan, journal_dir=self.journal_dir)
        self.assertIn("no files were moved", str(ctx.exception))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["alpha.txt", "beta.png"])
        self.assertEqual(self.journals(), [])

    def test_tampered_journal_is_ignored(self) -> None:
        (self.root / "note.txt").write_bytes(b"n")
        plan = build_plan(self.root, OrganizationMode.NAME)
        apply_plan(plan, journal_dir=self.journal_dir)
        journal = self.journals()[0]
        payload = json.loads(journal.read_text(encoding="utf-8"))
        payload["moves"][0]["to"] = str(self.root.parent / "escape" / "note.txt")
        journal.write_text(json.dumps(payload), encoding="utf-8")
        self.assertIsNone(latest_undo(self.journal_dir))
        with self.assertRaises(OrganizerError):
            undo_latest(self.journal_dir)
        self.assertTrue((self.root / "N" / "note.txt").is_file())

    def test_source_outside_root_and_root_destination_are_rejected(self) -> None:
        (self.root / "note.txt").write_bytes(b"n")
        outside = self.root.parent / "outside.txt"
        outside.write_bytes(b"o")
        apply_plan(build_plan(self.root, OrganizationMode.NAME), journal_dir=self.journal_dir)
        journal = self.journals()[0]
        original = json.loads(journal.read_text(encoding="utf-8"))

        for mutate in (
            lambda p: p["moves"][0].update({"from": str(outside)}),
            lambda p: p["moves"][0].update({"to": str(self.root)}),
            lambda p: p["moves"][0].update({"to": str(self.root / ".." / "outside.txt")}),
            lambda p: p.update({"created_dirs": [str(self.root.parent)]}),
            lambda p: p.update({"version": 999}),
            lambda p: p.update({"moves": []}),
        ):
            payload = json.loads(json.dumps(original))
            mutate(payload)
            journal.write_text(json.dumps(payload), encoding="utf-8")
            self.assertIsNone(latest_undo(self.journal_dir))
        journal.write_text("{not json", encoding="utf-8")
        self.assertIsNone(latest_undo(self.journal_dir))
        self.assertTrue(outside.is_file())
        self.assertTrue((self.root / "N" / "note.txt").is_file())

    def test_corrupt_newest_journal_falls_back_to_older_valid_one(self) -> None:
        (self.root / "first.txt").write_bytes(b"1")
        apply_plan(build_plan(self.root, OrganizationMode.NAME), journal_dir=self.journal_dir)
        first_journal = self.journals()[0]
        (self.root / "second.png").write_bytes(b"2")
        apply_plan(build_plan(self.root, OrganizationMode.FILE_TYPE), journal_dir=self.journal_dir)
        journals = self.journals()
        self.assertEqual(len(journals), 2)
        newest, oldest = journals[1], journals[0]
        self.assertEqual(newest, max(journals, key=lambda p: p.name))
        newest.write_text("garbage", encoding="utf-8")
        info = latest_undo(self.journal_dir)
        self.assertIsNotNone(info)
        self.assertEqual(info.journal_path, oldest)
        undo = undo_latest(self.journal_dir)
        self.assertEqual(undo.restored, 1)
        self.assertTrue((self.root / "first.txt").is_file())
        self.assertTrue((self.root / "Images" / "second.png").is_file())
        self.assertFalse(first_journal.exists())

    def test_multi_batch_undo_order(self) -> None:
        (self.root / "first.txt").write_bytes(b"1")
        apply_plan(build_plan(self.root, OrganizationMode.NAME), journal_dir=self.journal_dir)
        (self.root / "second.png").write_bytes(b"2")
        apply_plan(build_plan(self.root, OrganizationMode.FILE_TYPE), journal_dir=self.journal_dir)
        self.assertEqual(len(self.journals()), 2)

        first_undo = undo_latest(self.journal_dir)
        self.assertEqual(first_undo.restored, 1)
        self.assertTrue((self.root / "second.png").is_file())
        self.assertIsNone(first_undo.remaining_journal)
        self.assertFalse((self.root / "Images").exists())
        self.assertTrue((self.root / "F" / "first.txt").is_file())
        self.assertEqual(len(self.journals()), 1)

        second_undo = undo_latest(self.journal_dir)
        self.assertEqual(second_undo.restored, 1)
        self.assertTrue((self.root / "first.txt").is_file())
        self.assertIsNone(second_undo.remaining_journal)
        self.assertEqual(self.journals(), [])

    def test_undo_conflict_changes_nothing(self) -> None:
        (self.root / "alpha.txt").write_bytes(b"a")
        (self.root / "beta.txt").write_bytes(b"b")
        apply_plan(build_plan(self.root, OrganizationMode.NAME), journal_dir=self.journal_dir)
        (self.root / "beta.txt").write_bytes(b"new occupant")
        with self.assertRaises(OrganizerError) as ctx:
            undo_latest(self.journal_dir)
        self.assertIn("beta.txt", str(ctx.exception))
        self.assertTrue((self.root / "A" / "alpha.txt").is_file())
        self.assertTrue((self.root / "B" / "beta.txt").is_file())
        self.assertEqual((self.root / "beta.txt").read_bytes(), b"new occupant")
        self.assertEqual(len(self.journals()), 1)

    def test_undo_missing_organized_file_refuses(self) -> None:
        (self.root / "alpha.txt").write_bytes(b"a")
        (self.root / "beta.txt").write_bytes(b"b")
        apply_plan(build_plan(self.root, OrganizationMode.NAME), journal_dir=self.journal_dir)
        (self.root / "B" / "beta.txt").unlink()
        with self.assertRaises(OrganizerError):
            undo_latest(self.journal_dir)
        self.assertTrue((self.root / "A" / "alpha.txt").is_file())
        self.assertFalse((self.root / "alpha.txt").exists())
        self.assertEqual(len(self.journals()), 1)

    def test_undo_partial_failure_rewrites_journal_and_can_retry(self) -> None:
        (self.root / "alpha.txt").write_bytes(b"a")
        (self.root / "beta.txt").write_bytes(b"b")
        apply_plan(build_plan(self.root, OrganizationMode.NAME), journal_dir=self.journal_dir)
        real_rename = os.rename

        def fail_alpha(src, dst, *args, **kwargs):
            if Path(src).name == "alpha.txt":
                raise PermissionError(13, "locked")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(operations.os, "rename", side_effect=fail_alpha):
            partial = undo_latest(self.journal_dir)
        self.assertEqual(partial.restored, 1)
        self.assertEqual([f.source.name for f in partial.failures], ["alpha.txt"])
        self.assertIsNotNone(partial.remaining_journal)
        self.assertTrue((self.root / "beta.txt").is_file())
        self.assertTrue((self.root / "A" / "alpha.txt").is_file())
        payload = json.loads(self.journals()[0].read_text(encoding="utf-8"))
        self.assertEqual([Path(m["from"]).name for m in payload["moves"]], ["alpha.txt"])

        retry = undo_latest(self.journal_dir)
        self.assertEqual(retry.restored, 1)
        self.assertIsNone(retry.remaining_journal)
        self.assertTrue((self.root / "alpha.txt").is_file())
        self.assertFalse((self.root / "A").exists())

    def test_missing_source_at_apply_is_reported_and_skipped(self) -> None:
        (self.root / "alpha.txt").write_bytes(b"a")
        (self.root / "beta.txt").write_bytes(b"b")
        plan = build_plan(self.root, OrganizationMode.NAME)
        (self.root / "alpha.txt").unlink()
        result = apply_plan(plan, journal_dir=self.journal_dir)
        self.assertEqual(result.moved, 1)
        self.assertEqual([f.source.name for f in result.failures], ["alpha.txt"])
        self.assertTrue((self.root / "B" / "beta.txt").is_file())
        undo_latest(self.journal_dir)
        self.assertTrue((self.root / "beta.txt").is_file())
        self.assertFalse((self.root / "B").exists())

    def test_tampered_plan_target_outside_root_is_refused(self) -> None:
        source = self.root / "alpha.txt"
        source.write_bytes(b"a")
        outside = self.root.parent / "escape"
        plan = OrganizationPlan(
            root=self.root,
            mode=OrganizationMode.NAME,
            moves=(PlannedMove(source=source, group="escape", target=outside / "alpha.txt", reason="x"),),
        )
        result = apply_plan(plan, journal_dir=self.journal_dir)
        self.assertEqual(result.moved, 0)
        self.assertEqual(len(result.failures), 1)
        self.assertTrue(source.is_file())
        self.assertFalse(outside.exists())
        self.assertEqual(self.journals(), [])

    def test_stale_plan_root_mismatch_is_refused(self) -> None:
        source = self.root / "alpha.txt"
        source.write_bytes(b"a")
        other_root = self.root.parent / "other"
        other_root.mkdir()
        plan = OrganizationPlan(
            root=other_root,
            mode=OrganizationMode.NAME,
            moves=(PlannedMove(source=source, group="A", target=other_root / "A" / "alpha.txt", reason="x"),),
        )
        result = apply_plan(plan, journal_dir=self.journal_dir)
        self.assertEqual(result.moved, 0)
        self.assertEqual(len(result.failures), 1)
        self.assertTrue(source.is_file())

    def test_every_mode_applies_and_undoes(self) -> None:
        names = ["alpha.txt", "beta.pdf", "gamma.png", "10.txt", "solo"]
        for name in names:
            (self.root / name).write_bytes(b"x" * 20)
        for mode in OrganizationMode:
            plan = build_plan(self.root, mode)
            self.assertEqual(plan.file_count, len(names))
            result = apply_plan(plan, journal_dir=self.journal_dir)
            self.assertEqual((result.moved, len(result.failures)), (len(names), 0))
            undo = undo_latest(self.journal_dir)
            self.assertEqual(undo.restored, len(names))
            self.assertEqual(sorted(p.name for p in self.root.iterdir()), sorted(names))


if __name__ == "__main__":
    unittest.main()
