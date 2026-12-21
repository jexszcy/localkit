"""Cleaner core: protection rules, size listing, hard delete, installed apps, uninstall order."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest import mock

from project_hub.core import cleaner_apps as apps
from project_hub.core import cleaner_files as files
from project_hub.core import cleaner_safety as safety


@contextmanager
def fake_pc():
    """A throwaway 'Windows PC' under a temp folder, so protection rules can be tested safely."""
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        env = {
            "SystemRoot": str(root / "Windows"), "windir": str(root / "Windows"),
            "ProgramFiles": str(root / "Program Files"), "ProgramFiles(x86)": str(root / "Program Files (x86)"),
            "ProgramW6432": str(root / "Program Files"), "ProgramData": str(root / "ProgramData"),
            "USERPROFILE": str(root / "Users" / "me"), "HOME": str(root / "Users" / "me"),
            "LOCALAPPDATA": str(root / "Users" / "me" / "AppData" / "Local"),
            "APPDATA": str(root / "Users" / "me" / "AppData" / "Roaming"),
            "TEMP": str(root / "Users" / "me" / "AppData" / "Local" / "Temp"),
            "TMP": str(root / "Users" / "me" / "AppData" / "Local" / "Temp"),
            "SystemDrive": str(root.drive or "C:"),
        }
        for value in env.values():
            if value.startswith(str(root)):
                Path(value).mkdir(parents=True, exist_ok=True)
        for name in ("Documents", "Downloads"):
            (Path(env["USERPROFILE"]) / name).mkdir(exist_ok=True)
        with mock.patch.dict(os.environ, env):
            safety.refresh_cache()
            try:
                yield root, Path(env["USERPROFILE"])
            finally:
                pass
    safety.refresh_cache()


def write(path: Path, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


class SafetyTests(unittest.TestCase):
    def test_system_and_personal_roots_are_refused(self) -> None:
        with fake_pc() as (root, home):
            for path in (
                root / "Windows", root / "Windows" / "System32" / "x.dll", root / "Program Files" / "App",
                root / "ProgramData" / "x", home, home / "Documents", home / "Downloads",
                home / "AppData" / "Roaming" / "Microsoft" / "Credentials", Path(home.anchor),
                root / "Users",
            ):
                self.assertIsNotNone(safety.refusal(path), path)

    def test_normal_user_files_are_allowed_even_inside_personal_folders(self) -> None:
        with fake_pc() as (root, home):
            for path in (home / "Downloads" / "movie.mp4", home / "Documents" / "old" / "report.docx",
                         root / "Data" / "big.iso"):
                self.assertIsNone(safety.refusal(path), path)
            self.assertIsNone(safety.refusal(Path(os.environ["TEMP"]) / "junk"))
            self.assertIsNotNone(safety.refusal(Path(os.environ["TEMP"])))  # the Temp folder itself

    def test_keys_credentials_and_system_files_are_refused(self) -> None:
        with fake_pc() as (root, home):
            for path in (home / ".ssh", home / ".ssh" / "known_hosts", home / "Downloads" / "id_rsa",
                         home / "Downloads" / "server.PEM", home / "Documents" / "pw.kdbx",
                         home / "Documents" / ".env", root / "pagefile.sys", home / "Documents" / "Login Data"):
                self.assertIsNotNone(safety.refusal(path), path)

    def test_a_folder_that_contains_protected_places_is_refused(self) -> None:
        with fake_pc() as (root, home):
            self.assertIsNotNone(safety.refusal(root))
            self.assertIsNotNone(safety.refusal(home.parent))
            self.assertIsNotNone(safety.refusal(home / "AppData"))

    def test_this_apps_own_folder_is_protected_but_its_parent_is_still_listed(self) -> None:
        with fake_pc():
            own = Path(safety.app_trees()[-1])
            self.assertIsNotNone(safety.refusal(own / "something"))
            self.assertIsNotNone(safety.refusal(own.parent))  # a folder holding this app: never deletable
            self.assertTrue(safety.is_listable(own.parent))  # but visible in a list
            self.assertFalse(safety.is_listable(own / "src"))  # nothing inside the app is listed

    def test_relative_paths_are_refused(self) -> None:
        self.assertIsNotNone(safety.refusal("relative\\path"))


class ListingTests(unittest.TestCase):
    def test_items_are_sized_sorted_and_protected_ones_hidden(self) -> None:
        with fake_pc() as (_root, home):
            folder = home / "Downloads"
            write(folder / "small.txt", 5)
            write(folder / "big.bin", 5000)
            write(folder / "dir" / "a.bin", 700)
            write(folder / "dir" / "sub" / "b.bin", 800)
            write(folder / "id_rsa", 100)
            write(folder / "x.pem", 100)
            (folder / ".ssh").mkdir()
            seen: list[str] = []
            items = files.list_items(folder, emit=lambda item: seen.append(item.name))
            self.assertEqual([i.name for i in items], ["big.bin", "dir", "small.txt"])
            self.assertEqual({i.name: i.size for i in items}["dir"], 1500)
            self.assertEqual(sorted(seen), sorted(i.name for i in items))

    def test_largest_files_cross_folder_levels(self) -> None:
        with fake_pc() as (_root, home):
            base = home / "Documents"
            write(base / "a" / "b" / "huge.iso", 9000)
            write(base / "mid.zip", 500)
            write(base / "a" / "tiny.txt", 1)
            write(base / "keys" / "secret.pem", 99999)
            top = files.largest_files(base, limit=2)
            self.assertEqual([i.name for i in top], ["huge.iso", "mid.zip"])

    def test_cancel_stops_a_scan(self) -> None:
        with fake_pc() as (_root, home):
            write(home / "Downloads" / "a.bin", 5)
            with self.assertRaises(files.Cancelled):
                files.list_items(home / "Downloads", cancel=lambda: True)


class DeleteTests(unittest.TestCase):
    def test_hard_delete_removes_files_and_folders_including_read_only(self) -> None:
        with fake_pc() as (_root, home):
            target = home / "Downloads" / "old"
            locked = write(target / "deep" / "ro.txt", 20)
            os.chmod(locked, stat.S_IREAD)
            write(target / "a.txt", 30)
            lone = write(home / "Downloads" / "lone.bin", 40)
            result = files.hard_delete([target, lone])
            self.assertFalse(target.exists() or lone.exists())
            self.assertEqual(len(result.deleted), 2)
            self.assertFalse(result.failed)
            self.assertEqual(result.freed, 90)

    def test_protected_paths_are_never_deleted_even_if_asked(self) -> None:
        with fake_pc() as (root, home):
            keep = write(home / ".ssh" / "id_ed25519", 5)
            docs = home / "Documents"
            sysfile = write(root / "Windows" / "System32" / "core.dll", 5)
            result = files.hard_delete([keep, docs, sysfile, home])
            self.assertTrue(keep.exists() and docs.exists() and sysfile.exists())
            self.assertEqual(len(result.failed), 4)
            self.assertFalse(result.deleted)

    def test_links_are_removed_but_never_followed(self) -> None:
        try:
            import _winapi
        except ImportError:
            self.skipTest("junctions need Windows")
        with fake_pc() as (_root, home):
            precious = write(home / "Documents" / "precious" / "keep.txt", 5)
            victim = home / "Downloads" / "victim"
            victim.mkdir()
            write(victim / "own.txt", 5)
            try:
                _winapi.CreateJunction(str(precious.parent), str(victim / "link"))
            except OSError:
                self.skipTest("couldn't create a junction here")
            files.hard_delete([victim])
            self.assertFalse(victim.exists())
            self.assertTrue(precious.exists(), "the junction's target must survive")

    def test_preview_counts_and_flags(self) -> None:
        with fake_pc() as (root, home):
            write(home / "Downloads" / "p" / "a.bin", 100)
            write(home / "Downloads" / "p" / "id_rsa", 10)
            preview = files.preview_delete([home / "Downloads" / "p", root / "Windows"])
            self.assertEqual((preview.total_bytes, preview.total_files), (110, 2))
            self.assertEqual(preview.sensitive_files, 1)
            self.assertEqual(len(preview.refused), 1)

    def test_a_missing_item_is_reported_not_fatal(self) -> None:
        with fake_pc() as (_root, home):
            ghost = home / "Downloads" / "ghost.bin"
            real = write(home / "Downloads" / "real.bin", 5)
            result = files.hard_delete([ghost, real])
            self.assertFalse(real.exists())
            self.assertFalse(result.failed)  # already-gone is not an error


def entry(**over) -> dict:
    base = {"DisplayName": "Cool App", "UninstallString": '"C:\\x\\unins.exe"', "Publisher": "Cool Co",
            "DisplayVersion": "2.1", "EstimatedSize": 2048, "InstallDate": "20260105"}
    base.update(over)
    return base


class AppListTests(unittest.TestCase):
    def test_normal_app_is_parsed_with_size_and_date(self) -> None:
        app = apps.parse_entry("HKLM\\k\\1", entry())
        self.assertEqual((app.name, app.publisher, app.version), ("Cool App", "Cool Co", "2.1"))
        self.assertEqual(app.size, 2048 * 1024)
        self.assertEqual(app.installed, datetime(2026, 1, 5))

    def test_install_date_falls_back_to_registry_write_time(self) -> None:
        app = apps.parse_entry("k", entry(InstallDate=""), last_write=134_000_000_000_000_000)
        self.assertIsNotNone(app.installed)

    def test_system_and_dangerous_entries_are_never_listed(self) -> None:
        hidden = [
            entry(SystemComponent=1), entry(ParentKeyName="X"), entry(ReleaseType="Security Update"),
            entry(DisplayName="Microsoft Visual C++ 2015-2022 Redistributable (x64)"),
            entry(DisplayName="Microsoft .NET Runtime - 8.0.1"), entry(DisplayName="NVIDIA Graphics Driver 551"),
            entry(DisplayName="Realtek Audio"), entry(DisplayName="Microsoft Edge"),
            entry(DisplayName="Microsoft Edge WebView2 Runtime"), entry(DisplayName="Windows Defender Advanced"),
            entry(DisplayName="Microsoft SQL Server 2022"), entry(DisplayName="KB5001234"),
            entry(DisplayName="Update for Windows"), entry(NoRemove=1), entry(DisplayName=""),
            entry(UninstallString=""),
        ]
        for values in hidden:
            self.assertIsNone(apps.parse_entry("k", values), values)

    def test_list_apps_sorts_by_size_and_measures_missing_sizes(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            loc = Path(temp) / "Measured"
            write(loc / "a.bin", 4096)
            rows = [
                ("HKLM\\k\\1", entry(DisplayName="Small", EstimatedSize=1), 0),
                ("HKLM\\k\\2", entry(DisplayName="Big", EstimatedSize=10_000), 0),
                ("HKLM\\k\\3", entry(DisplayName="NoSize", EstimatedSize=0, InstallLocation=str(loc)), 0),
            ]
            with mock.patch.object(apps, "_read_registry", return_value=rows):
                listed = apps.list_apps()
        self.assertEqual([a.name for a in listed], ["Big", "NoSize", "Small"])
        measured = next(a for a in listed if a.name == "NoSize")
        self.assertTrue(measured.size_is_estimate and measured.size == 4096)

    def test_real_registry_read_does_not_crash_on_this_pc(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows only")
        listed = apps.list_apps()
        self.assertTrue(all(a.name and a.uninstall or a.quiet_uninstall for a in listed))


class LeftoverTests(unittest.TestCase):
    def app(self, **over) -> apps.InstalledApp:
        base = {"key": "HKLM\\k\\z", "name": "Foo App 3.2", "publisher": "Foo Inc", "uninstall": "x"}
        base.update(over)
        return apps.InstalledApp(**base)

    def test_only_exact_name_folders_in_data_places_are_found(self) -> None:
        with fake_pc() as (root, home):
            local, roaming = Path(os.environ["LOCALAPPDATA"]), Path(os.environ["APPDATA"])
            mine = [local / "Foo App", roaming / "Foo App", Path(os.environ["ProgramData"]) / "Foo App",
                    local / "Programs" / "Foo App", local / "Foo Inc" / "Foo App"]
            for folder in mine:
                write(folder / "cache.bin", 5)
            write(local / "Foo Application" / "other.bin", 5)  # similar but different: untouched
            write(local / "Microsoft" / "Foo App" / "x.bin", 5)
            found = apps.find_leftovers(self.app())
            self.assertEqual({str(p) for p in found}, {str(p) for p in mine})

    def test_generic_and_shared_folders_are_never_leftovers(self) -> None:
        with fake_pc():
            local = Path(os.environ["LOCALAPPDATA"])
            write(local / "Microsoft" / "a.bin")
            write(local / "Google" / "a.bin")
            self.assertEqual(apps.find_leftovers(self.app(name="Microsoft", publisher="")), [])
            self.assertEqual(apps.find_leftovers(self.app(name="Google 1.0", publisher="")), [])

    def test_install_folder_is_a_leftover_but_drive_roots_and_parents_are_not(self) -> None:
        with fake_pc() as (root, _home):
            folder = write(root / "Tools" / "Foo App" / "bin.exe").parent
            self.assertIn(folder, apps.find_leftovers(self.app(install_location=str(folder))))
            self.assertEqual(apps.find_leftovers(self.app(name="Zed", install_location=str(root / "Tools"))), [])
            self.assertEqual(apps.find_leftovers(self.app(name="Zed", install_location=str(root))), [])
            self.assertEqual(
                apps.find_leftovers(self.app(name="Zed", install_location=os.environ["ProgramFiles"])), []
            )


class UninstallTests(unittest.TestCase):
    def app(self, **over) -> apps.InstalledApp:
        base = {"key": "HKLM\\k\\z", "name": "Foo App", "uninstall": '"C:\\x\\unins000.exe" /S'}
        base.update(over)
        return apps.InstalledApp(**base)

    def test_command_parsing(self) -> None:
        self.assertEqual(apps.split_command('"C:\\A B\\u.exe" /S /x'), ("C:\\A B\\u.exe", "/S /x"))
        self.assertEqual(apps.split_command("C:\\A\\u.exe /S"), ("C:\\A\\u.exe", "/S"))
        guid = "{12345678-1234-1234-1234-123456789ABC}"
        exe, args = apps._command_for(self.app(uninstall=f"MsiExec.exe /I{guid}"))
        self.assertEqual(exe, "MsiExec.exe")
        self.assertIn(f"/x {guid}", args)
        self.assertIn("/qn", args)

    def test_leftovers_are_deleted_only_after_a_successful_uninstall(self) -> None:
        with fake_pc() as (root, _home):
            leftover = write(Path(os.environ["LOCALAPPDATA"]) / "Foo App" / "cache.bin", 50).parent
            uninstaller = write(root / "x" / "unins000.exe")
            app = self.app(uninstall=f'"{uninstaller}" /S')
            with mock.patch.object(apps, "run_uninstaller", return_value=0), \
                    mock.patch.object(apps, "still_installed", return_value=False):
                result = apps.uninstall_app(app, leftovers=[leftover])
            self.assertTrue(result.ok)
            self.assertFalse(leftover.exists())
            self.assertEqual(result.freed, 50)

    def test_failed_uninstall_leaves_everything_alone(self) -> None:
        with fake_pc() as (root, _home):
            leftover = write(Path(os.environ["LOCALAPPDATA"]) / "Foo App" / "cache.bin", 50).parent
            uninstaller = write(root / "x" / "unins000.exe")
            app = self.app(uninstall=f'"{uninstaller}" /S')
            with mock.patch.object(apps, "run_uninstaller", return_value=1603), \
                    mock.patch.object(apps, "still_installed", return_value=True):
                result = apps.uninstall_app(app, leftovers=[leftover])
            self.assertFalse(result.ok)
            self.assertTrue(leftover.exists())

    def test_odd_exit_code_but_entry_gone_counts_as_success(self) -> None:
        with fake_pc() as (root, _home):
            uninstaller = write(root / "x" / "unins000.exe")
            with mock.patch.object(apps, "run_uninstaller", return_value=5), \
                    mock.patch.object(apps, "still_installed", return_value=False):
                self.assertTrue(apps.uninstall_app(self.app(uninstall=f'"{uninstaller}"'), leftovers=[]).ok)

    def test_shell_based_uninstallers_and_missing_files_are_refused(self) -> None:
        for command in ('cmd.exe /c rmdir /s /q "C:\\x"', "powershell.exe -c whatever"):
            result = apps.uninstall_app(self.app(uninstall=command))
            self.assertFalse(result.ok)
            self.assertIn("custom uninstall command", result.message)
        with fake_pc():
            self.assertFalse(apps.uninstall_app(self.app(uninstall='"C:\\nope\\gone.exe"')).ok)

    def test_a_protected_leftover_passed_in_is_still_refused(self) -> None:
        with fake_pc() as (root, home):
            docs = write(home / "Documents" / "mine.txt").parent
            uninstaller = write(root / "x" / "unins000.exe")
            with mock.patch.object(apps, "run_uninstaller", return_value=0), \
                    mock.patch.object(apps, "still_installed", return_value=False):
                apps.uninstall_app(self.app(uninstall=f'"{uninstaller}"'), leftovers=[docs, root / "Windows"])
            self.assertTrue(docs.exists())


if __name__ == "__main__":
    unittest.main()
