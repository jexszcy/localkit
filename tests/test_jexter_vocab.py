"""Personal-vocabulary voice correction for Jexter."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_hub.core import jexter_vocab as vocab

NAMES = [("UkayApp", 3.0), ("MonoRepos", 2.0), ("DesktopProjects", 1.0), ("Sticky Notes", 0.0)]


class CorrectTests(unittest.TestCase):
    def test_misheard_names_are_fixed(self) -> None:
        self.assertEqual(
            vocab.correct("open the hooker app folder inside the mono repos folder", NAMES),
            "open the UkayApp folder inside the mono repos folder",  # spacing-only: left as said
        )
        self.assertEqual(vocab.correct("open okay app.", NAMES), "open UkayApp.")
        self.assertEqual(vocab.correct("find my monorepose folder", NAMES), "find my MonoRepos folder")

    def test_ordinary_commands_are_untouched(self) -> None:
        for text in (
            "open notepad", "open the calculator", "take a screenshot", "list windows",
            "switch to chrome", "lock pc", "open edge then open facebook", "start powershell there",
            "type git status there", "move mouse left 200",
        ):
            self.assertEqual(vocab.correct(text, NAMES), text)

    def test_no_names_means_no_change(self) -> None:
        self.assertEqual(vocab.correct("hooker app", []), "hooker app")


class VocabularyTests(unittest.TestCase):
    def test_prompt_hint_lists_recent_folders_only(self) -> None:
        hint = vocab.prompt_hint(NAMES)
        self.assertIn("UkayApp", hint)
        self.assertNotIn("Sticky Notes", hint)  # apps have no mtime and stay out of the prompt
        self.assertEqual(vocab.prompt_hint([], [], []), "Say Claude Code, opencode.")

    def test_claude_code_is_not_heard_as_cloud_code(self) -> None:
        names = NAMES + [("Claude Code", 0.0)]
        self.assertEqual(vocab.correct("start cloud code", names), "start Claude Code")
        self.assertEqual(vocab.correct("open cloud storage", names), "open cloud storage")
        self.assertEqual(vocab.correct("close the code", names), "close the code")

    def test_scan_finds_nested_folder_names(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "MonoRepos" / "UkayApp").mkdir(parents=True)
            with mock.patch("project_hub.core.jexter_vocab.Path.home", return_value=Path(temp)), \
                    mock.patch("project_hub.core.jexter_vocab.os.path.exists", return_value=False):
                found = {name for name, _ in vocab._scan_folders()}
        self.assertTrue({"MonoRepos", "UkayApp"} <= found)

    def test_transcribe_appends_the_hint_to_the_prompt(self) -> None:
        from project_hub.core import jexter_voice

        with mock.patch.object(jexter_voice, "whisper_exe") as exe, \
                mock.patch.object(jexter_voice, "active_model"), \
                mock.patch.object(jexter_voice, "model_path", return_value=Path("m.bin")), \
                mock.patch.object(jexter_voice.subprocess, "run") as run:
            exe.return_value.is_file.return_value = True
            run.return_value = mock.Mock(returncode=0, stdout="hi", stderr="")
            jexter_voice.transcribe(Path("a.wav"), hint="My folders: UkayApp.")
        command = run.call_args.args[0]
        self.assertIn("My folders: UkayApp.", command[command.index("--prompt") + 1])


if __name__ == "__main__":
    unittest.main()
