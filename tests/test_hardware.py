"""Hardware Monitor core readings: live values are sane, sorted, and consistent."""

from __future__ import annotations

import time
import unittest

from project_hub.core import hardware


class HardwareReadingTests(unittest.TestCase):
    def test_snapshot_reports_sane_live_values(self) -> None:
        sampler = hardware.Sampler()
        time.sleep(0.05)
        snap = sampler.snapshot()
        self.assertGreater(snap.ram_total, 0)
        self.assertGreater(snap.ram_used, 0)
        self.assertLessEqual(snap.ram_used, snap.ram_total)
        self.assertGreaterEqual(snap.ram_percent, 0.0)
        self.assertLessEqual(snap.ram_percent, 100.0)
        self.assertGreaterEqual(snap.cpu_percent, 0.0)
        self.assertLessEqual(snap.cpu_percent, 100.0)
        self.assertGreater(snap.commit_total, 0)
        self.assertGreaterEqual(snap.process_count, 1)
        self.assertGreater(snap.uptime_seconds, 0)
        self.assertTrue(snap.disks, "expected at least one fixed drive")
        for disk in snap.disks:
            self.assertGreater(disk.total, 0)
            self.assertGreaterEqual(disk.free, 0)
            self.assertLessEqual(disk.free, disk.total)
            self.assertGreaterEqual(disk.percent, 0.0)
            self.assertLessEqual(disk.percent, 100.0)

    def test_ram_percent_matches_used_bytes(self) -> None:
        snap = hardware.Sampler().snapshot()
        expected = 100.0 * snap.ram_used / snap.ram_total
        self.assertAlmostEqual(snap.ram_percent, expected, places=6)

    def test_top_processes_are_grouped_and_sorted(self) -> None:
        snap = hardware.Sampler().snapshot()
        self.assertLessEqual(len(snap.processes), 7)
        self.assertTrue(snap.processes, "expected at least one readable process")
        names = [process.name.casefold() for process in snap.processes]
        self.assertEqual(len(names), len(set(names)), "process names should be grouped")
        totals = [process.memory for process in snap.processes]
        self.assertEqual(totals, sorted(totals, reverse=True))
        self.assertTrue(all(memory > 0 for memory in totals))

    def test_system_info_describes_this_pc(self) -> None:
        info = hardware.system_info()
        self.assertGreaterEqual(info.cores, 1)
        self.assertTrue(info.cpu_name)
        self.assertTrue(info.os_name)
        self.assertTrue(info.hostname)


if __name__ == "__main__":
    unittest.main()
