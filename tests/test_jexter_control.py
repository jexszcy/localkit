"""Jexter control: installed apps, browser tabs, PowerShell typing, and the destructive-action block."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_hub.core import jexter_control as control
from project_hub.core.jexter import (
    JexterError, WindowInfo, confirmation_for, execute_command, parse_command,
)


class BlockTests(unittest.TestCase):
    def test_destructive_requests_are_blocked(self) -> None:
        for text in (
            "delete my files", "remove C:\\x", "uninstall chrome", "shut down", "restart pc",
            "empty the recycle bin", "clear browsing data", "wipe the disk", "kill chrome",
            "please delete everything", "rm -rf stuff",
        ):
            command = parse_command(text)
            self.assertEqual(command.kind, "blocked", text)
            result = execute_command(command)
            self.assertFalse(result.ok)

    def test_dangerous_key_combos_are_refused(self) -> None:
        for combo in ("delete", "shift+delete", "ctrl+shift+delete", "alt+f4", "win+r", "ctrl+alt+del"):
            with self.assertRaises(JexterError, msg=combo):
                control.parse_combo(combo)

    def test_removed_input_tools_are_not_commands(self) -> None:
        self.assertFalse({"mouse", "keys", "type"} & control.KINDS)
        for text in (
            "move mouse left 200", "move cursor to 500 300", "click", "double click",
            "right click at 10, 20", "scroll down 3", "press ctrl+s in notepad",
            "trigger ctrl+shift+r at edge browser", "type hello in notepad",
        ):
            command = parse_command(text)
            self.assertTrue(command is None or command.kind == "unknown", text)

    def test_brain_cannot_reach_control_kinds(self) -> None:
        from project_hub.core.jexter_brain import _ALLOWED_KINDS

        self.assertFalse(_ALLOWED_KINDS & (control.KINDS - {"x"}))


class ParseTests(unittest.TestCase):
    def test_combos(self) -> None:
        self.assertEqual(control.parse_combo("ctrl+shift+t"), [0x11, 0x10, ord("T")])
        self.assertEqual(control.parse_combo("alt+left"), [0x12, 0x25])
        self.assertEqual(control.parse_combo("F5"), [0x74])
        with self.assertRaises(JexterError):
            control.parse_combo("ctrl+banana")

    def test_browser_phrases(self) -> None:
        cases = {
            "new tab": "new tab", "reopen closed tab": "reopen tab", "restore tab": "reopen tab",
            "hard refresh": "hard refresh", "reload": "refresh", "go back": "back",
            "open incognito": "incognito", "close tab": "close tab",
        }
        for text, action in cases.items():
            command = parse_command(text)
            self.assertEqual((command.kind, command.target), ("browser", action), text)
        tab = parse_command("switch to tab 3")
        self.assertEqual((tab.kind, tab.target, tab.text), ("browser", "tab", "3"))
        search = parse_command("search for cats in space")
        self.assertEqual((search.kind, search.target, search.text), ("browser", "search", "cats in space"))

    def test_apps_and_removed_input_phrases(self) -> None:
        self.assertEqual(parse_command("list apps").kind, "apps")
        self.assertEqual(parse_command("list apps adobe").target, "adobe")
        for text in (
            "press ctrl+s in notepad", "trigger ctrl+shift+r at edge browser",
            "type meet in the park in notepad", "move mouse left 200", "click", "scroll down",
        ):
            self.assertEqual(parse_command(text).kind, "unknown", text)

    def test_existing_commands_still_parse(self) -> None:
        self.assertEqual(parse_command("switch to Notepad").kind, "focus")
        self.assertEqual(parse_command("close Notepad").kind, "close")
        self.assertEqual(parse_command("open notepad").kind, "open")


class AppsTests(unittest.TestCase):
    def test_scan_and_find(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Sub").mkdir()
            for name in ("Spotify.lnk", "Sub/Adobe Reader.lnk", "Sub/Adobe Photoshop.lnk", "Uninstall Foo.lnk"):
                (root / name).write_bytes(b"")
            apps = control.installed_apps([root])
            self.assertEqual(sorted(apps), ["Adobe Photoshop", "Adobe Reader", "Spotify"])
            self.assertEqual(control.find_app("spotify", apps), ("Spotify", apps["Spotify"]))
            self.assertEqual(control.find_app("photo", apps)[0], "Adobe Photoshop")
            self.assertIsNone(control.find_app("zzz", apps))
            with self.assertRaises(JexterError):
                control.find_app("adobe", apps)


class OpenTests(unittest.TestCase):
    def test_urls(self) -> None:
        self.assertEqual(control.url_for("gmail.com"), "https://gmail.com")
        self.assertEqual(control.url_for("gmail"), "https://mail.google.com")
        self.assertEqual(control.url_for("www.site.org/a?b=1"), "https://www.site.org/a?b=1")
        self.assertIsNone(control.url_for("notes.txt"))
        self.assertIsNone(control.url_for("sticky notes"))
        self.assertIsNone(control.url_for("setup.exe"))

    def test_open_url_store_app_and_not_installed(self) -> None:
        apps = {"Sticky Notes": "shell:AppsFolder\\X!App"}
        with (
            mock.patch.object(control, "installed_apps", return_value=apps),
            mock.patch("project_hub.core.jexter._startfile") as start,
        ):
            self.assertTrue(execute_command(parse_command("open gmail.com")).ok)
            start.assert_called_with("https://gmail.com")
            self.assertEqual(parse_command("open gmail.com").target, "gmail.com")
            self.assertIsNone(confirmation_for(parse_command("open gmail.com")))
            self.assertTrue(execute_command(parse_command("go to gmail.com")).ok)
            result = execute_command(parse_command("open sticky notes"))
            self.assertTrue(result.ok, result.message)
            start.assert_called_with("shell:AppsFolder\\X!App")
            start.side_effect = JexterError("nope")
            with mock.patch("project_hub.core.jexter.search_paths", return_value=[]):
                missing = execute_command(parse_command("open photoshop"))
            self.assertFalse(missing.ok)
            self.assertIn("doesn't look installed", missing.message)


class ExecuteTests(unittest.TestCase):
    def setUp(self) -> None:
        patches = [
            mock.patch.object(control, "_send"),
            mock.patch.object(control, "_focus"),
            mock.patch.object(control, "time"),
        ]
        self.send, self.focus, _ = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

    def test_browser_action_focuses_browser_and_sends_combo(self) -> None:
        windows = [WindowInfo(1, "Notes"), WindowInfo(2, "Docs - Microsoft\u200b Edge")]
        with mock.patch.object(control, "list_open_windows", return_value=windows):
            result = execute_command(parse_command("reopen tab"))
        self.assertTrue(result.ok, result.message)
        self.focus.assert_called_once_with("Docs - Microsoft\u200b Edge")
        sent = self.send.call_args[0][0]
        self.assertEqual([vk for vk, _, flags in sent[:3]], [0x11, 0x10, ord("T")])

    def test_no_browser_open(self) -> None:
        with mock.patch.object(control, "list_open_windows", return_value=[WindowInfo(1, "Notes")]):
            result = execute_command(parse_command("new tab"))
        self.assertFalse(result.ok)
        self.send.assert_not_called()

    def test_browser_search_still_types_the_query(self) -> None:
        windows = [WindowInfo(1, "Docs - Microsoft\u200b Edge")]
        with mock.patch.object(control, "list_open_windows", return_value=windows):
            result = execute_command(parse_command("search for cats"))
        self.assertTrue(result.ok, result.message)
        self.focus.assert_called_once_with("Docs - Microsoft\u200b Edge")
        self.assertGreaterEqual(self.send.call_count, 2)
        self.assertIn('Searched "cats"', result.message)


if __name__ == "__main__":
    unittest.main()
