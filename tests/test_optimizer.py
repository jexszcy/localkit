"""Machine Optimizer: cache cleaning rules, command results, elevated hand-off, and the page."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from project_hub.core import optimizer as opt  # noqa: E402
from tests.test_cleaner import fake_pc, write  # noqa: E402


def aged(path: Path, days: float) -> Path:
    stamp = time.time() - days * 86400
    os.utime(path, (stamp, stamp))
    return path


class CleanTests(unittest.TestCase):
    def test_old_files_go_recent_and_locked_stay_and_root_survives(self) -> None:
        with fake_pc() as (_root, _home):
            temp = Path(os.environ["TEMP"])
            old = aged(write(temp / "a" / "old.tmp", 100), 3)
            aged(old.parent, 3)
            new = write(temp / "new.tmp", 50)
            ro = aged(write(temp / "ro.tmp", 10), 3)
            os.chmod(ro, 0o444)
            freed, count = opt.clean_folder(temp, 1)
            self.assertEqual((freed, count), (110, 2))
            self.assertFalse(old.exists() or old.parent.exists() or ro.exists())
            self.assertTrue(new.exists() and temp.exists())

    def test_dry_run_deletes_nothing(self) -> None:
        with fake_pc():
            temp = Path(os.environ["TEMP"])
            f = aged(write(temp / "x.tmp", 70), 5)
            self.assertEqual(opt.clean_folder(temp, 1, dry_run=True), (70, 1))
            self.assertTrue(f.exists())

    def test_pattern_cleaning_only_touches_matching_names(self) -> None:
        with fake_pc() as (root, _home):
            pre = root / "Windows" / "Prefetch"
            keep = write(pre / "ReadyBoot" / "keep.etl")
            gone = write(pre / "APP-1234.pf")
            other = write(pre / "Layout.ini")
            opt.clean_folder(pre, None, ("*.pf",))
            self.assertFalse(gone.exists())
            self.assertTrue(keep.exists() and other.exists())

    def test_links_are_not_followed(self) -> None:
        try:
            import _winapi
        except ImportError:
            self.skipTest("Windows only")
        with fake_pc() as (_root, home):
            precious = write(home / "Documents" / "p" / "keep.txt", 5)
            aged(precious, 9)
            temp = Path(os.environ["TEMP"])
            try:
                _winapi.CreateJunction(str(precious.parent), str(temp / "link"))
            except OSError:
                self.skipTest("no junction here")
            opt.clean_folder(temp, 1)
            self.assertTrue(precious.exists())

    def test_unsafe_roots_are_refused(self) -> None:
        with fake_pc() as (root, home):
            write(home / "Documents" / "mine.txt")
            for bad in (home, home / "Documents", root, Path(root.anchor), root / "Windows",
                        root / "Program Files" / "App", root / "Users"):
                self.assertEqual(opt.clean_folder(bad, None), (0, 0), bad)
            self.assertTrue((home / "Documents" / "mine.txt").exists())

    def test_own_unpacked_folder_is_never_cleaned(self) -> None:
        with fake_pc():
            temp = Path(os.environ["TEMP"])
            mei = aged(write(temp / "_MEI12345" / "python.dll"), 9)
            opt.clean_folder(temp, 1)
            self.assertTrue(mei.exists())

    def test_every_clean_task_has_valid_roots_on_a_fake_pc(self) -> None:
        with fake_pc() as (root, _home):
            local = Path(os.environ["LOCALAPPDATA"])
            cache = write(local / "Microsoft" / "Edge" / "User Data" / "Default" / "Cache" / "f_1", 40)
            cookies = write(local / "Microsoft" / "Edge" / "User Data" / "Default" / "Network" / "Cookies", 9)
            thumb = write(local / "Microsoft" / "Windows" / "Explorer" / "thumbcache_256.db", 30)
            other = write(local / "Microsoft" / "Windows" / "Explorer" / "keep.dat", 3)
            self.assertEqual(opt.run_task("browser_cache").freed, 40)
            self.assertTrue(cookies.exists())
            opt.run_task("thumbnails")
            self.assertFalse(thumb.exists())
            self.assertTrue(other.exists())
            self.assertFalse(cache.exists())

    def test_estimate_matches_without_deleting(self) -> None:
        with fake_pc():
            f = aged(write(Path(os.environ["TEMP"]) / "e.tmp", 33), 4)
            self.assertEqual(opt.estimate("user_temp"), 33)
            self.assertIsNone(opt.estimate("dns"))
            self.assertTrue(f.exists())


class CommandTests(unittest.TestCase):
    def test_admin_tasks_are_skipped_without_admin(self) -> None:
        with mock.patch.object(opt, "is_admin", return_value=False):
            result = opt.run_task("sfc")
        self.assertTrue(result.skipped and not result.ok)

    def test_unknown_task_is_rejected(self) -> None:
        with self.assertRaises(opt.OptimizerError):
            opt.run_task("format_disk")

    def go(self, task: str, code: int, text: str) -> opt.TaskResult:
        with mock.patch.object(opt, "is_admin", return_value=True), \
                mock.patch.object(opt, "run_command", return_value=(code, text)) as call:
            result = opt.run_task(task)
        self.last_args = call.call_args.args[0] if call.call_args else None
        return result

    def test_sfc_outcomes(self) -> None:
        self.assertTrue(self.go("sfc", 0, "Windows Resource Protection did not find any integrity violations.").ok)
        self.assertIn("repaired", self.go("sfc", 0, "found corrupt files and successfully repaired them").message)
        self.assertFalse(self.go("sfc", 1, "found corrupt files but was unable to fix some of them").ok)

    def test_dism_uses_local_sources_only_and_accepts_restart_code(self) -> None:
        result = self.go("dism_restore", 3010, "done")
        self.assertTrue(result.ok and "Restart" in result.message)
        self.assertIn("/LimitAccess", self.last_args)
        self.assertFalse(self.go("dism_restore", 87, "Error: 87\nThe option is unknown.").ok)

    def test_disk_scan_is_read_only_online_scan(self) -> None:
        self.go("disk_scan", 0, "")
        self.assertEqual(self.last_args[-1], "/scan")
        self.assertNotIn("/f", self.last_args)
        self.assertNotIn("/r", self.last_args)

    def test_only_fixed_drives_are_optimized(self) -> None:
        with mock.patch.object(opt, "is_admin", return_value=True), \
                mock.patch.object(opt, "fixed_drives", return_value=["C:", "D:"]), \
                mock.patch.object(opt, "run_command", side_effect=[(0, ""), (1, "")]) as call:
            result = opt.run_task("optimize_drives")
        self.assertTrue(result.ok)
        self.assertEqual([c.args[0][1] for c in call.call_args_list], ["C:", "D:"])
        self.assertIn("Skipped D:", result.message)

    def test_a_crashing_task_becomes_a_result_not_an_exception(self) -> None:
        with mock.patch.object(opt, "is_admin", return_value=True), \
                mock.patch.object(opt, "run_command", side_effect=RuntimeError("boom")):
            self.assertFalse(opt.run_task("dns").ok)

    def test_every_command_uses_a_full_system32_path(self) -> None:
        for task in ("dns", "dism_restore", "sfc", "component_cleanup", "disk_scan"):
            self.go(task, 0, "")
            self.assertTrue(Path(self.last_args[0]).is_absolute(), task)
            self.assertIn("system32", self.last_args[0].lower())


class OptimizeFlowTests(unittest.TestCase):
    def test_non_admin_runs_clean_tasks_then_hands_admin_tasks_to_one_helper(self) -> None:
        events: list[tuple[str, str]] = []
        launches: list[str] = []

        def launcher(run_id, cancel, tick):
            launches.append(run_id)
            job = json.loads(opt._job_files(run_id)[0].read_text(encoding="utf-8"))
            self.assertTrue(set(job["tasks"]) <= {t.id for t in opt.TASKS if t.admin})
            log = opt._job_files(run_id)[1]
            with open(log, "a", encoding="utf-8") as handle:
                for task_id in job["tasks"]:
                    handle.write(json.dumps({"id": task_id, "state": "start"}) + "\n")
                    handle.write(json.dumps({"id": task_id, "state": "done", "ok": True, "message": "fine", "freed": 5}) + "\n")
                    tick()
            return None

        with fake_pc():
            aged(write(Path(os.environ["TEMP"]) / "j.tmp", 20), 3)
            with mock.patch.object(opt, "is_admin", return_value=False), \
                    mock.patch.object(opt, "run_dir", return_value=Path(os.environ["LOCALAPPDATA"]) / "run"):
                summary = opt.optimize(list(opt.TASK_IDS), lambda e, i, p: events.append((e, i)), launcher=launcher)
            leftovers = list((Path(os.environ["LOCALAPPDATA"]) / "run").glob("run-*"))
        self.assertEqual(len(launches), 1, "one permission prompt for all admin tasks")
        self.assertEqual([r.id for r in summary.results], list(opt.TASK_IDS))
        self.assertEqual(sum(1 for e, _ in events if e == "done"), len(opt.TASKS))
        self.assertEqual(len({i for e, i in events if e == "start"}), len(opt.TASKS))
        self.assertTrue(all(r.ok for r in summary.results if opt._BY_ID[r.id].admin))
        self.assertEqual(leftovers, [], "job files are removed afterwards")

    def test_declined_permission_marks_admin_tasks_skipped_but_clean_ones_still_run(self) -> None:
        def launcher(run_id, cancel, tick):
            raise opt.OptimizerError("Windows administrator permission was not given.")

        with fake_pc():
            f = aged(write(Path(os.environ["TEMP"]) / "k.tmp", 8), 3)
            with mock.patch.object(opt, "is_admin", return_value=False), \
                    mock.patch.object(opt, "run_dir", return_value=Path(os.environ["LOCALAPPDATA"]) / "run"):
                summary = opt.optimize(["user_temp", "sfc", "dns"], lambda *a: None, launcher=launcher)
            self.assertFalse(f.exists())
        by_id = {r.id: r for r in summary.results}
        self.assertTrue(by_id["user_temp"].ok)
        self.assertTrue(by_id["sfc"].skipped and "permission" in by_id["sfc"].message)

    def test_stop_skips_remaining_tasks(self) -> None:
        with fake_pc(), mock.patch.object(opt, "is_admin", return_value=True):
            summary = opt.optimize(["user_temp", "thumbnails"], lambda *a: None, cancel=lambda: True)
        self.assertTrue(all(r.skipped for r in summary.results))

    def test_worker_only_runs_known_admin_tasks_from_a_valid_job(self) -> None:
        with fake_pc():
            folder = Path(os.environ["LOCALAPPDATA"]) / "run"
            folder.mkdir(parents=True)
            run_id = "a" * 32
            (folder / f"run-{run_id}.json").write_text(
                json.dumps({"tasks": ["dns", "user_temp", "format c:", 7]}), encoding="utf-8")
            ran: list[str] = []
            with mock.patch.object(opt, "run_dir", return_value=folder), \
                    mock.patch.object(opt, "run_task", side_effect=lambda i, c=None: ran.append(i) or opt.TaskResult(i, True, "ok")):
                self.assertEqual(opt.run_worker(run_id), 0)
                self.assertEqual(opt.run_worker("../../evil"), 2)
                self.assertEqual(opt.run_worker("b" * 32), 2)
            self.assertEqual(ran, ["dns"])


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        from project_hub.ui.main_window import MainWindow
        self._temp = tempfile.TemporaryDirectory()
        base = Path(self._temp.name)
        self.window = MainWindow(journal_dir=base / "j", notes_db_path=base / "n.db")

    def tearDown(self) -> None:
        self.window.close()
        self.app.processEvents()
        self._temp.cleanup()

    def pump(self, until, seconds: float = 5) -> None:
        end = time.monotonic() + seconds
        while not until() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()

    def test_one_click_runs_every_ticked_task_and_shows_results(self) -> None:
        with mock.patch.object(opt, "estimate", return_value=2048):
            self.window.open_project("optimizer")
            page = self.window._stack.currentWidget()
            self.pump(lambda: page.table.item(0, 2).text() == "2.0 KB")
        self.assertEqual(page.table.item(0, 2).text(), "2.0 KB")
        self.assertEqual(len(page.selected_ids()), len(opt.TASKS))

        def fake(ids, emit, cancel=None, launcher=None):
            results = []
            for i in ids:
                emit("start", i, None)
                r = opt.TaskResult(i, True, "fine", 1024 if opt._BY_ID[i].clean else 0)
                emit("done", i, r)
                results.append(r)
            return opt.Summary(results, 1000, 5000)

        with mock.patch.object(opt, "optimize", side_effect=fake) as run, mock.patch.object(opt, "estimate", return_value=0):
            page.run_btn.click()
            self.settle(page)
        self.assertEqual(run.call_args.args[0], list(opt.TASK_IDS))
        self.assertIn("Done: fine", page.table.item(0, 3).text())
        self.assertIn(f"All done: {len(opt.TASKS)} of {len(opt.TASKS)} tasks completed", page.summary.text())
        self.assertEqual(page.summary.property("role"), "success")
        self.assertTrue(page.progress.isHidden())
        self.assertFalse(any("…" in page.table.item(r, c).text() for r in range(page.table.rowCount()) for c in (2, 3)))
        self.assertFalse(page.stop_btn.isEnabled())

    def open_page(self):
        with mock.patch.object(opt, "estimate", return_value=0):
            self.window.open_project("optimizer")
            page = self.window._stack.currentWidget()
            self.pump(lambda: "Measuring…" not in [page.table.item(r, 2).text() for r in range(page.table.rowCount())])
        return page

    def stuck(self, page) -> list[str]:
        cells = [page.table.item(r, c).text() for r in range(page.table.rowCount()) for c in (2, 3)]
        return [c for c in cells if c.endswith("…") or c == "Waiting"]

    def settle(self, page) -> None:
        self.pump(lambda: page.run_btn.isEnabled() and not (page._est_thread and page._est_thread.is_alive()))
        self.pump(lambda: self.stuck(page) == [], 2)

    def run_with(self, page, fake) -> None:
        with mock.patch.object(opt, "optimize", side_effect=fake), mock.patch.object(opt, "estimate", return_value=0):
            page.run_btn.click()
            self.settle(page)

    def test_a_stopped_run_ends_clean_and_says_stopped(self) -> None:
        page = self.open_page()

        def fake(ids, emit, cancel=None, launcher=None):
            results = []
            for n, i in enumerate(ids):
                if n < 2:
                    emit("start", i, None)
                    r = opt.TaskResult(i, True, "fine")
                else:
                    r = opt.TaskResult(i, False, "Stopped.", skipped=True)
                emit("done", i, r)
                results.append(r)
            return opt.Summary(results, 1, 1)

        self.run_with(page, fake)
        self.assertTrue(page.summary.text().startswith("Stopped: 2 of"))
        self.assertEqual(self.stuck(page), [])

    def test_problems_are_shown_as_an_error_not_as_progress(self) -> None:
        page = self.open_page()

        def fake(ids, emit, cancel=None, launcher=None):
            results = [opt.TaskResult(i, i != "sfc", "msg") for i in ids]
            for r in results:
                emit("done", r.id, r)
            return opt.Summary(results, 1, 1)

        self.run_with(page, fake)
        self.assertEqual(page.summary.property("role"), "error")
        self.assertIn("1 reported a problem", page.summary.text())
        self.assertEqual(self.stuck(page), [])

    def test_a_crash_in_the_run_clears_running_rows(self) -> None:
        page = self.open_page()

        def fake(ids, emit, cancel=None, launcher=None):
            emit("start", ids[0], None)
            raise RuntimeError("boom")

        self.run_with(page, fake)
        self.assertEqual(page.summary.property("role"), "error")
        self.assertEqual(self.stuck(page), [])
        self.assertTrue(page.run_btn.isEnabled() and not page.stop_btn.isEnabled())

    def test_unselected_rows_do_not_keep_an_old_result(self) -> None:
        from PySide6.QtCore import Qt
        page = self.open_page()
        page.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)

        def fake(ids, emit, cancel=None, launcher=None):
            rs = [opt.TaskResult(i, True, "fine") for i in ids]
            for r in rs:
                emit("done", r.id, r)
            return opt.Summary(rs, 1, 1)

        self.run_with(page, fake)
        self.assertEqual(page.table.item(1, 3).text(), "Not selected")

    def test_measuring_restarts_after_leaving_and_returning(self) -> None:
        with mock.patch.object(opt, "estimate", return_value=10):
            self.window.open_project("optimizer")
            page = self.window._stack.currentWidget()
            page.cancel_work()  # what leaving the page does
            self.pump(lambda: page._est_thread is None or not page._est_thread.is_alive())
            page.prepare()
            self.pump(lambda: "Measuring…" not in [page.table.item(r, 2).text() for r in range(page.table.rowCount())])
        self.assertNotIn("Measuring…", [page.table.item(r, 2).text() for r in range(page.table.rowCount())])

    def test_unticking_limits_the_run_and_none_ticked_runs_nothing(self) -> None:
        from PySide6.QtCore import Qt
        with mock.patch.object(opt, "estimate", return_value=0):
            self.window.open_project("optimizer")
        page = self.window._stack.currentWidget()
        for row in range(page.table.rowCount()):
            page.table.item(row, 0).setCheckState(Qt.CheckState.Unchecked)
        with mock.patch.object(opt, "optimize") as run:
            page.run_btn.click()
            run.assert_not_called()
        page.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        self.assertEqual(page.selected_ids(), [opt.TASKS[0].id])


if __name__ == "__main__":
    unittest.main()
