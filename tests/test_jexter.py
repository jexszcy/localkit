"""Unit tests for Jexter's command parser and model-free actions."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_hub.core.jexter import (
    Command,
    CommandResult,
    JexterError,
    WindowInfo,
    _choose_window,
    confirmation_for,
    execute_command,
    known_open_target,
    normalize_voice_text,
    open_target,
    parse_command,
)


class JexterParseTests(unittest.TestCase):
    def test_blank_and_unknown_input(self) -> None:
        self.assertIsNone(parse_command(""))
        self.assertIsNone(parse_command("   "))
        unknown = parse_command("make me a sandwich")
        self.assertIsNotNone(unknown)
        self.assertEqual(unknown.kind, "unknown")
        self.assertEqual(unknown.text, "make me a sandwich")

    def test_help_list_lock_and_screenshot(self) -> None:
        self.assertEqual(parse_command("help").kind, "help")
        self.assertEqual(parse_command("show commands").kind, "help")
        self.assertEqual(parse_command("windows").kind, "list_windows")
        self.assertEqual(parse_command("show windows").kind, "list_windows")
        self.assertEqual(parse_command("lock pc").kind, "lock")
        self.assertEqual(parse_command("lock the screen").kind, "lock")
        self.assertEqual(parse_command("screenshot").kind, "screenshot")
        self.assertEqual(parse_command("take a screenshot").kind, "screenshot")

    def test_open_keeps_the_full_target(self) -> None:
        command = parse_command("open C:\\Users\\me\\My File.pdf")
        self.assertEqual(command.kind, "open")
        self.assertEqual(command.target, "C:\\Users\\me\\My File.pdf")
        self.assertEqual(parse_command("launch notepad").kind, "open")
        self.assertEqual(parse_command("start calculator").target, "calculator")

    def test_window_commands_clean_targets(self) -> None:
        focus = parse_command("switch to the Notepad window")
        self.assertEqual(focus.kind, "focus")
        self.assertEqual(focus.target, "Notepad")
        close = parse_command("close Calculator")
        self.assertEqual(close.kind, "close")
        self.assertEqual(close.target, "Calculator")
        quoted = parse_command('focus on "Project Hub"')
        self.assertEqual(quoted.target, "Project Hub")

    def test_show_windows_is_not_a_focus_command(self) -> None:
        self.assertEqual(parse_command("show windows").kind, "list_windows")
        self.assertEqual(parse_command("show notepad").kind, "focus")

    def test_spoken_punctuation_and_wake_phrase_are_cleaned(self) -> None:
        self.assertEqual(parse_command("open notepad.").kind, "open")
        self.assertEqual(parse_command("open notepad.").target, "notepad")
        self.assertEqual(parse_command("open the calculator please?").target, "the calculator please")
        self.assertEqual(parse_command("lock pc.").kind, "lock")
        self.assertEqual(
            normalize_voice_text("Hey BIT, open Notepad."), ("open Notepad", True)
        )
        self.assertEqual(
            normalize_voice_text("  hey, bit!  open the calculator? "),
            ("open the calculator", True),
        )
        self.assertEqual(
            normalize_voice_text("BIT, take a screenshot."),
            ("take a screenshot", True),
        )
        self.assertEqual(
            normalize_voice_text(
                "good day bit, can you open my edge browser and search for facebook"
            ),
            ("can you open my edge browser and search for facebook", True),
        )
        self.assertEqual(normalize_voice_text("Good morning, BIT!"), ("", True))
        self.assertEqual(normalize_voice_text("Okay."), ("Okay", False))
        self.assertEqual(normalize_voice_text("Hey BIT."), ("", True))

    def test_known_open_target_accepts_aliases_and_existing_files(self) -> None:
        self.assertTrue(known_open_target("notepad"))
        self.assertTrue(known_open_target("the calculator"))
        self.assertTrue(known_open_target("my edge browser"))
        self.assertFalse(known_open_target("music"))
        self.assertFalse(known_open_target("chrome and search for cats"))
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "report.txt"
            report.write_text("hello", encoding="utf-8")
            self.assertTrue(known_open_target(f'"{report}"'))
            self.assertTrue(known_open_target(str(report)))
            self.assertFalse(known_open_target(str(Path(temp) / "missing.txt")))


class JexterConfirmationTests(unittest.TestCase):
    def test_lock_close_and_risky_open_ask_first(self) -> None:
        self.assertIn("Lock this PC", confirmation_for(parse_command("lock pc")))
        self.assertIn("Close the window", confirmation_for(parse_command("close Notepad")))
        self.assertIsNone(confirmation_for(parse_command("open notepad")))
        self.assertIsNone(confirmation_for(parse_command("list windows")))
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            text_file = base / "notes.txt"
            text_file.write_text("hello", encoding="utf-8")
            exe_file = base / "setup.exe"
            exe_file.write_bytes(b"not really an exe")
            self.assertIsNone(confirmation_for(parse_command(f'open "{text_file}"')))
            self.assertIsNone(confirmation_for(parse_command(f'open "{base}"')))
            self.assertIn(
                "run code", confirmation_for(parse_command(f'open "{exe_file}"'))
            )
        self.assertIn("run code", confirmation_for(parse_command("open setup.exe")))
        self.assertIsNone(confirmation_for(parse_command("open C:\\nope\\setup.exe")))


class JexterWindowTests(unittest.TestCase):
    def test_choose_window_prefers_exact_then_reports_ambiguity(self) -> None:
        windows = [
            WindowInfo(1, "Notepad"),
            WindowInfo(2, "Notes - Notepad"),
            WindowInfo(3, "Project Hub"),
        ]
        self.assertEqual(_choose_window(windows, "notepad").handle, 1)
        self.assertEqual(_choose_window(windows, "project").handle, 3)
        with self.assertRaises(JexterError) as ambiguous:
            _choose_window(windows, "note")
        self.assertIn("Several windows match", str(ambiguous.exception))
        with self.assertRaises(JexterError) as missing:
            _choose_window(windows, "chrome")
        self.assertIn("No open window", str(missing.exception))


class JexterExecuteTests(unittest.TestCase):
    def test_help_and_unknown_results(self) -> None:
        help_result = execute_command(parse_command("help"))
        self.assertTrue(help_result.ok)
        self.assertIn("open notepad", help_result.message)
        unknown = execute_command(parse_command("make me a sandwich"))
        self.assertFalse(unknown.ok)
        self.assertIn("don't know", unknown.message)

    def test_list_windows(self) -> None:
        with mock.patch(
            "project_hub.core.jexter.list_open_windows",
            return_value=[WindowInfo(1, "Notepad"), WindowInfo(2, "Project Hub")],
        ):
            result = execute_command(parse_command("list windows"))
        self.assertTrue(result.ok)
        self.assertIn("Open windows (2)", result.message)
        self.assertIn("Notepad", result.message)
        self.assertIn("Project Hub", result.message)

    def test_list_windows_empty(self) -> None:
        with mock.patch("project_hub.core.jexter.list_open_windows", return_value=[]):
            result = execute_command(parse_command("list windows"))
        self.assertEqual(result.message, "No open windows found.")

    def test_focus_close_lock_and_open_delegate(self) -> None:
        with mock.patch("project_hub.core.jexter.focus_window", return_value="Notepad") as focus:
            result = execute_command(parse_command("switch to Notepad"))
        focus.assert_called_once_with("Notepad")
        self.assertEqual(result.message, 'Switched to "Notepad".')

        with mock.patch("project_hub.core.jexter.close_window", return_value="Notepad") as close:
            result = execute_command(parse_command("close Notepad"))
        close.assert_called_once_with("Notepad")
        self.assertEqual(result.message, 'Close requested for "Notepad".')

        with mock.patch("project_hub.core.jexter.lock_screen") as lock:
            result = execute_command(parse_command("lock pc"))
        lock.assert_called_once()
        self.assertEqual(result.message, "Locked this PC.")

        with mock.patch(
            "project_hub.core.jexter.open_target", return_value="Opened Notepad."
        ) as opener:
            result = execute_command(parse_command("open notepad"))
        opener.assert_called_once_with("notepad")
        self.assertEqual(result.message, "Opened Notepad.")

    def test_errors_are_reported_instead_of_raised(self) -> None:
        with mock.patch(
            "project_hub.core.jexter.focus_window",
            side_effect=JexterError("No open window matches that."),
        ):
            result = execute_command(parse_command("switch to Chrome"))
        self.assertFalse(result.ok)
        self.assertIn("No open window", result.message)

    def test_screenshot_uses_the_supplied_capture(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            shot = Path(temp) / "shot.png"
            result = execute_command(parse_command("screenshot"), capture=lambda: shot)
        self.assertTrue(result.ok)
        self.assertIn(str(shot), result.message)
        self.assertFalse(execute_command(parse_command("screenshot")).ok)

        def broken() -> Path:
            raise OSError("disk full")

        failed = execute_command(parse_command("screenshot"), capture=broken)
        self.assertFalse(failed.ok)
        self.assertIn("disk full", failed.message)


class JexterOpenTests(unittest.TestCase):
    def test_open_alias_file_and_missing_path(self) -> None:
        with mock.patch("project_hub.core.jexter._startfile") as startfile:
            self.assertEqual(open_target("notepad"), "Opened Notepad.")
            startfile.assert_called_once_with("notepad.exe")
            self.assertEqual(open_target("my edge browser"), "Opened Edge.")
            startfile.assert_called_with("msedge.exe")

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            file = folder / "report.txt"
            file.write_text("hello", encoding="utf-8")
            with mock.patch("project_hub.core.jexter._startfile") as startfile:
                message = open_target(f'"{file}"')
            startfile.assert_called_once_with(str(file))
            self.assertIn("report.txt", message)

        with mock.patch("project_hub.core.jexter._startfile") as startfile:
            with self.assertRaises(JexterError) as missing:
                open_target("C:\\definitely\\not\\here.txt")
        self.assertIn("doesn't exist", str(missing.exception))
        startfile.assert_not_called()

    def test_bare_app_name_uses_the_shell_and_reports_failure(self) -> None:
        with mock.patch("project_hub.core.jexter._startfile") as startfile:
            self.assertEqual(open_target("custom-app.exe"), 'Opened "custom-app.exe".')
            startfile.assert_called_once_with("custom-app.exe")

        with mock.patch(
            "project_hub.core.jexter._startfile",
            side_effect=JexterError('Couldn\'t open "custom-app": nope'),
        ), mock.patch("project_hub.core.jexter.search_paths", return_value=[]):
            with self.assertRaises(JexterError) as failed:
                open_target("custom-app")
        self.assertIn("doesn't look installed", str(failed.exception))


if __name__ == "__main__":
    unittest.main()
