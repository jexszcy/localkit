"""Machine profile, taught words, and installed-app matching for Jexter."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_hub.core import jexter_control as control
from project_hub.core import jexter_machine as machine
from project_hub.core import jexter_vocab as vocab
from project_hub.core.jexter import JexterError, confirmation_for, parse_command

APPS = {
    "Laragon": "shell:AppsFolder\\C:\\laragon\\laragon.exe",
    "Navicat Premium 17": "shell:AppsFolder\\{X}\\navicat.exe",
    "GitHub Desktop": "shell:AppsFolder\\com.squirrel.GitHubDesktop.GitHubDesktop",
    "Docker Desktop": "d",
    "Microsoft Edge": "e",
    "Steps Recorder": "s",
}


class FindAppTests(unittest.TestCase):
    def test_misheard_and_punctuated_names_resolve(self) -> None:
        for said, expected in (
            ("navigot", "Navicat Premium 17"), ("navi cat", "Navicat Premium 17"),
            ("larragon", "Laragon"), ("GitHub.Desktop", "GitHub Desktop"),
            ("github-desktop", "GitHub Desktop"), ("laragon", "Laragon"),
        ):
            self.assertEqual(control.find_app(said, APPS)[0], expected, said)

    def test_no_guessing_when_unsure(self) -> None:
        for said in ("music", "setup.exe", "photoshop", "desktop"):
            try:
                self.assertIsNone(control.find_app(said, APPS), said)
            except JexterError:
                pass  # "desktop" is ambiguous (two apps): an error is the right answer

    def test_installed_app_names_need_no_run_code_warning(self) -> None:
        with mock.patch.object(control, "installed_apps", return_value=APPS):
            self.assertIsNone(confirmation_for(parse_command("open github desktop")))
            self.assertIsNone(confirmation_for(parse_command("open GitHub.Desktop")))
            self.assertIsNotNone(confirmation_for(parse_command("open setup.exe")))


class ProfileTests(unittest.TestCase):
    def test_learn_saves_a_readable_profile_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            with mock.patch.object(control, "installed_apps", return_value=APPS), \
                    mock.patch.object(vocab, "vocabulary", return_value=[("UkayApp", 5.0), ("Laragon", 0.0)]):
                profile = machine.learn(base)
            self.assertIn("Navicat Premium 17", profile["apps"])
            self.assertEqual(profile["folders"], ["UkayApp"])
            self.assertEqual(machine.load_profile(base)["apps"], profile["apps"])
            self.assertIn("6 apps", machine.summary(base))
        with tempfile.TemporaryDirectory() as temp:
            self.assertIn("learn my pc", machine.summary(Path(temp)))

    def test_teach_words_and_apply_them(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            machine.add_alias("Navigot", "navicat", base)
            machine.add_alias("hooker app", "UkayApp", base)
            aliases = machine.load_aliases(base)
            self.assertEqual(aliases, {"navigot": "navicat", "hooker app": "UkayApp"})
            self.assertEqual(
                vocab.correct("open Navigot then the hooker app.", [], aliases),
                "open navicat then the UkayApp.",
            )
            self.assertEqual(vocab.correct("open navigators", [], aliases), "open navigators")
            for heard, meant in (("a", "navicat"), ("navigot", "x"), ("x" * 61, "navicat")):
                with self.assertRaises(JexterError):
                    machine.add_alias(heard, meant, base)

    def test_commands_parse(self) -> None:
        self.assertEqual(parse_command("learn my pc").kind, "learn")
        self.assertEqual(parse_command("rescan my apps").kind, "learn")
        self.assertEqual(parse_command("what do you know about my pc").kind, "machine")
        teach = parse_command("remember that navigot means navicat")
        self.assertEqual((teach.kind, teach.target, teach.text), ("teach", "navigot", "navicat"))
        self.assertEqual(parse_command("when I say hooker app I mean ukayapp").kind, "teach")

    def test_brain_cannot_reach_new_kinds(self) -> None:
        from project_hub.core.jexter_brain import _ALLOWED_KINDS

        self.assertFalse(_ALLOWED_KINDS & {"learn", "machine", "teach"})


class PromptTests(unittest.TestCase):
    def test_prompt_prefers_brand_names_over_generic_windows_words(self) -> None:
        hint = vocab.prompt_hint(
            [("UkayApp", 5.0)], ["Laragon"],
            ["Navicat Premium 17", "Event Viewer", "Install Application", "Discord", "x86_x64 Tools"],
        )
        self.assertIn("Laragon", hint)
        self.assertIn("Navicat", hint)
        self.assertIn("Discord", hint)
        self.assertNotIn("Event", hint)
        self.assertNotIn("x86_x64", hint)


if __name__ == "__main__":
    unittest.main()
