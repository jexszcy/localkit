"""Folder search, find command, and multi-step plans for Jexter."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_hub.core.jexter import (
    execute_command,
    find_message,
    parse_command,
    parse_plan,
    search_paths,
)
from project_hub.core.jexter_brain import _ALLOWED_KINDS, _resolve


class FindTests(unittest.TestCase):
    def test_find_parses_polite_and_typo_phrases(self) -> None:
        command = parse_command("can you find my monorepose folder?")
        self.assertEqual((command.kind, command.target), ("find", "my monorepose folder"))
        self.assertEqual(parse_command("where is the downloads folder").kind, "find")
        self.assertEqual(parse_command("find apps adobe").kind, "apps")  # still the app list

    def test_search_matches_exact_and_misspelled_names(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "MonoRepos" / "tools").mkdir(parents=True)
            (root / "notes.txt").write_text("x")
            for query in ("monorepos folder", "my monorepose folder", "MONOREPOS"):
                hits = search_paths(query, roots=[root])
                self.assertEqual([p.name for _r, p in hits], ["MonoRepos"], query)
            self.assertEqual(search_paths("notes file", roots=[root])[0][1].name, "notes.txt")
            self.assertEqual(search_paths("notes folder", roots=[root]), [])
            self.assertEqual(search_paths("zzzzqqq", roots=[root]), [])

    def test_find_message_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "Projects").mkdir()
            with mock.patch("project_hub.core.jexter._search_roots", return_value=[Path(temp)]):
                self.assertIn("Projects", find_message("projects folder"))
                result = execute_command(parse_command("find nothinghere"))
        self.assertFalse(result.ok)

    def test_brain_may_find_but_find_is_read_only_kind(self) -> None:
        self.assertIn("find", _ALLOWED_KINDS)


class PlanTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("project_hub.core.jexter_control.installed_apps", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_then_and_commas_split_into_steps(self) -> None:
        plan = parse_plan("open edge browser then open facebook")
        self.assertEqual([c.kind for c in plan], ["open", "open"])
        self.assertEqual([c.target for c in plan], ["edge browser", "facebook"])
        plan = parse_plan("open files explorer, edge browser and microsoft word")
        self.assertEqual([c.target for c in plan], ["files explorer", "edge browser", "microsoft word"])

    def test_non_plans_stay_whole(self) -> None:
        self.assertEqual(len(parse_plan("search the web for cats and dogs")), 1)
        self.assertEqual(len(parse_plan("type cats and dogs there")), 1)
        self.assertEqual(len(parse_plan("open notepad")), 1)
        self.assertEqual(parse_plan(""), [])

    def test_blocked_step_blocks_the_whole_plan(self) -> None:
        plan = parse_plan("open edge then delete my files")
        self.assertEqual([c.kind for c in plan], ["blocked"])

    def test_brain_multi_cmd_lines_become_a_plan(self) -> None:
        result = _resolve(
            "open edge then facebook", "CMD: open edge\nCMD: open facebook"
        )
        self.assertEqual([c.target for c in result.commands], ["edge", "facebook"])
        self.assertEqual(result.command, result.commands[0])
        bad = _resolve("open edge then x", "CMD: open edge\nCMD: open C:\\nope\\missing.txt")
        self.assertEqual(bad.commands, ())
        self.assertIsNone(bad.command)

    def test_brain_say_and_cmd_combined_keeps_reply_and_plan(self) -> None:
        result = _resolve(
            "good day bit, can you open my edge browser and search for facebook",
            "SAY: Good day! Opening Edge and Facebook for you.\n"
            "CMD: open edge\nCMD: open facebook [end of text]",
        )
        self.assertEqual(result.reply, "Good day! Opening Edge and Facebook for you.")
        self.assertEqual([c.target for c in result.commands], ["edge", "facebook"])
        self.assertEqual(result.command, result.commands[0])
        single = _resolve("good morning, open notepad", "SAY: Sure.\nCMD: open notepad")
        self.assertEqual((single.reply, single.command.target), ("Sure.", "notepad"))
        bad = _resolve(
            "good morning, open edge and x",
            "SAY: Sure.\nCMD: open edge\nCMD: open C:\\nope\\missing.txt",
        )
        self.assertEqual(bad.reply, "Sure.")
        self.assertEqual(bad.commands, ())
        self.assertIsNone(bad.command)
        too_many = _resolve(
            "open edge", "SAY: Sure.\n" + "\n".join(["CMD: open edge"] * 6)
        )
        self.assertEqual(too_many.reply, "Sure.")
        self.assertEqual(too_many.commands, ())


class ShellTests(unittest.TestCase):
    SENTENCE = (
        "can you open the ukayapp folder inside the monorepose folder and start a powershell "
        "under that path and start opencode there by typing headroom wrap opencode -- --auto"
    )

    def setUp(self) -> None:
        patcher = mock.patch("project_hub.core.jexter_control.installed_apps", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_full_sentence_becomes_three_steps(self) -> None:
        plan = parse_plan(self.SENTENCE)
        self.assertEqual([c.kind for c in plan], ["open", "shell", "shell_type"])
        self.assertEqual(plan[0].target, "the ukayapp folder inside the monorepose folder")
        self.assertEqual(plan[1].target, "that path")
        self.assertEqual(plan[2].text, "headroom wrap opencode -- --auto")

    def test_start_powershell_there(self) -> None:
        for text in ("start powershell there", "open a terminal here"):
            command = parse_command(text)
            self.assertEqual(command.kind, "shell", text)
        self.assertEqual(parse_command("open powershell").kind, "open")  # plain launch unchanged

    def test_typed_text_is_never_split(self) -> None:
        plan = parse_plan("start powershell in c:\\temp then type git log, git status there")
        self.assertEqual([c.kind for c in plan], ["shell", "shell_type"])
        self.assertEqual(plan[1].text, "git log, git status")

    def test_resolve_inside_with_typo(self) -> None:
        from project_hub.core.jexter import resolve_folder

        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "MonoRepos" / "UkayApp").mkdir(parents=True)
            (Path(temp) / "Other" / "UkayApp").mkdir(parents=True)
            with mock.patch("project_hub.core.jexter._search_roots", return_value=[Path(temp)]):
                found = resolve_folder("the ukayapp folder inside the monorepose folder")
        self.assertEqual(found, Path(temp) / "MonoRepos" / "UkayApp")

    def test_shell_type_needs_confirmation_and_blocks_destructive(self) -> None:
        from project_hub.core.jexter import Command, confirmation_for

        ok = parse_command("type git status there")
        self.assertEqual(ok.kind, "shell_type")
        self.assertIn("git status", confirmation_for(ok))
        for text in ("Remove-Item -Recurse x", "rm -rf x", "git push --force", "shutdown /s"):
            result = execute_command(Command("shell_type", "", text))
            self.assertFalse(result.ok, text)
            self.assertIn("destructive", result.message)

    def test_shell_type_refuses_when_no_jexter_shell(self) -> None:
        from project_hub.core.jexter import Command

        with mock.patch("project_hub.core.jexter_control.list_open_windows", return_value=[]):
            result = execute_command(Command("shell_type", "", "git status"))
        self.assertFalse(result.ok)
        self.assertIn("No PowerShell or terminal", result.message)

    def test_shell_type_uses_any_single_open_terminal_and_needs_the_front(self) -> None:
        from project_hub.core.jexter import Command, WindowInfo

        term = WindowInfo(7, "Windows PowerShell")
        notepad = WindowInfo(8, "Untitled - Notepad")
        classes = {7: "ConsoleWindowClass", 8: "Notepad"}
        base = "project_hub.core.jexter_control."
        with mock.patch(base + "list_open_windows", return_value=[notepad, term]), \
                mock.patch(base + "_window_class", side_effect=lambda h: classes[h]), \
                mock.patch(base + "_focus") as focus, \
                mock.patch(base + "_user32") as user32, \
                mock.patch(base + "type_text") as typed, \
                mock.patch(base + "press_combo"):
            user32.return_value.GetForegroundWindow.return_value = 7
            result = execute_command(Command("shell_type", "", "git status"))
            self.assertTrue(result.ok, result.message)
            focus.assert_called_once_with("Windows PowerShell")
            typed.assert_called_once_with("git status")
            user32.return_value.GetForegroundWindow.return_value = 8  # focus did not stick
            typed.reset_mock()
            self.assertFalse(execute_command(Command("shell_type", "", "git status")).ok)
            typed.assert_not_called()
            classes[8] = "CASCADIA_HOSTING_WINDOW_CLASS"  # a second terminal: ambiguous, type nothing
            result = execute_command(Command("shell_type", "", "git status"))
            self.assertIn("Several terminals", result.message)

    def test_launchers_and_removed_trigger_phrase(self) -> None:
        for text in ("start claude code", "run claude code there", "open claude code in the powershell"):
            command = parse_command(text)
            self.assertEqual((command.kind, command.text), ("shell_type", "claude"), text)
        self.assertEqual(parse_command("start opencode").text, "opencode")
        self.assertEqual(parse_command("start notepad").kind, "open")
        self.assertEqual(parse_command("trigger ctrl+shift+r at edge browser").kind, "unknown")

    def test_previous_apps_history(self) -> None:
        from project_hub.core.jexter import previous_apps, record_opened

        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            self.assertEqual(previous_apps(base), [])
            self.assertTrue(record_opened("notepad", base))
            self.assertTrue(record_opened("the calculator", base))
            self.assertTrue(record_opened("Notepad", base))  # moves to newest, no duplicate
            self.assertFalse(record_opened("C:\\x\\a.txt", base))
            self.assertFalse(record_opened("gmail.com", base))
            self.assertEqual([n.casefold() for n in previous_apps(base)], ["calculator", "notepad"])
        for text in ("open previously opened apps", "reopen my last apps", "restore previous programs"):
            self.assertEqual(parse_command(text).kind, "reopen_apps", text)

    def test_generic_typing_is_no_longer_a_command(self) -> None:
        self.assertEqual(parse_command("type hello in notepad").kind, "unknown")
        self.assertEqual(parse_command("type hello in powershell").kind, "shell_type")

    def test_brain_cannot_reach_shell_kinds(self) -> None:
        self.assertFalse(_ALLOWED_KINDS & {"shell", "shell_type"})

    def test_polite_prefix_is_dropped(self) -> None:
        self.assertEqual(parse_plan("could you please open notepad")[0].kind, "open")
        self.assertEqual(parse_plan("could you please move the mouse left 200")[0].kind, "unknown")


if __name__ == "__main__":
    unittest.main()
