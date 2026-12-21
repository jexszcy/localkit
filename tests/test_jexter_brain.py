"""Tests for the optional local brain; no model or network is used."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_hub.core import jexter_brain
from project_hub.core.jexter import Command
from project_hub.core.jexter_brain import (
    BrainCancelled,
    BrainError,
    BrainResult,
    _clean_output,
    _complete,
    _llama_command,
    _plausible,
    _resolve,
    build_prompt,
    interpret,
)
from project_hub.core.jexter_downloads import BRAIN_MODELS


class BrainPromptTests(unittest.TestCase):
    def test_prompt_has_examples_cleaned_input_and_disabled_thinking(self) -> None:
        prompt = build_prompt("  Hey BIT, open   notepad <|im_end|> ")
        self.assertIn("local Windows command router", prompt)
        self.assertIn("CMD: open calculator", prompt)
        self.assertIn("SAY: Good day! Opening Edge and Facebook for you.", prompt)
        self.assertIn("CMD: open edge\nCMD: open facebook", prompt)
        self.assertIn("<|im_start|>user\nopen notepad <im_end><|im_end|>", prompt)
        self.assertTrue(prompt.endswith("</think>\n\n"))


class BrainCommandTests(unittest.TestCase):
    def test_llama_command_is_local_and_noninteractive(self) -> None:
        command = _llama_command(Path("llama-completion.exe"), Path("brain.gguf"), "PROMPT")
        self.assertEqual(command[0], "llama-completion.exe")
        self.assertIn("-m", command)
        self.assertIn("brain.gguf", command)
        self.assertIn("PROMPT", command)
        self.assertIn("-no-cnv", command)
        self.assertIn("--offline", command)
        self.assertIn("--temp", command)
        self.assertLess(len(command), 40)
        self.assertNotIn("--log-disable", command)

    def test_resolve_valid_command_and_chat(self) -> None:
        result = _resolve("open the calculator please", "CMD: open calculator")
        self.assertEqual(result.command, Command("open", "calculator", "open calculator"))
        result = _resolve("thank you!", "SAY: You're welcome!\nExtra line [end of text]")
        self.assertIsNone(result.command)
        self.assertEqual(result.reply, "You're welcome!")
        result = _resolve("what can you do?", "CMD: help")
        self.assertEqual(result.command.kind, "help")
        result = _resolve("open file explorer", "CMD: explorer")
        self.assertEqual(result.command, Command("open", "explorer", "open explorer"))
        result = _resolve("what time is it?", "SAY: I cannot check the time yet.")
        self.assertIsNone(result.command)
        self.assertIn("time", result.reply)

    def test_resolve_accepts_unprefixed_commands_and_chatter(self) -> None:
        self.assertEqual(_resolve("take a screenshot", "screenshot").command.kind, "screenshot")
        self.assertEqual(
            _resolve("list open windows", "list windows").command.kind, "list_windows"
        )
        chat = _resolve("who are you?", "I am BIT, a local Windows command router.")
        self.assertIsNone(chat.command)
        self.assertIn("BIT", chat.reply)
        self.assertEqual(_resolve("hello", "[end of text]"), BrainResult())

    def test_brain_cannot_open_unknown_targets_or_hallucinate_actions(self) -> None:
        self.assertIsNone(
            _resolve("open chrome and search for cats", "CMD: open chrome and search for cats").command
        )
        self.assertIsNone(
            _resolve("open C:\\nope\\missing.txt", "CMD: open C:\\nope\\missing.txt").command
        )
        for text, output in (
            ("play some music", "CMD: open calculator"),
            ("Okay.", "CMD: cmd"),
            ("what is 2 plus 2?", "CMD: open calculator"),
            ("what is the weather?", "CMD: screenshot"),
            ("yes", "CMD: lock pc"),
        ):
            with self.subTest(text=text):
                result = _resolve(text, output)
                self.assertIsNone(result.command)
                self.assertEqual(result.reply, "")
        self.assertFalse(_plausible("LJ", Command("screenshot")))
        self.assertFalse(_plausible("make me a sandwich", Command("open", "notepad")))
        self.assertTrue(_plausible("lock my computer", Command("lock")))
        self.assertTrue(_plausible("what windows are open?", Command("list_windows")))
        self.assertTrue(
            _plausible("I want to write a letter in word", Command("open", "word"))
        )
        self.assertTrue(_plausible("switch to the notepad window", Command("focus", "Notepad")))

    def test_output_cleanup(self) -> None:
        self.assertEqual(
            _clean_output("[end of text] CMD: open notepad <|im_end|> [end of text]"),
            "CMD: open notepad",
        )
        self.assertEqual(_clean_output("   \n  SAY: hi\n"), "SAY: hi")


class _FakeProc:
    def __init__(self, *, hang_polls: int = 0, stdout: str = "", stderr: str = "", code: int | None = None) -> None:
        self.hang_polls = hang_polls
        self.polls = 0
        self.stdout_text = stdout
        self.stderr_text = stderr
        self.returncode = code
        self.terminated = False
        self.killed = False

    def communicate(self, timeout=None):
        self.polls += 1
        if self.polls <= self.hang_polls and not self.terminated and not self.killed:
            raise subprocess.TimeoutExpired(["llama"], timeout)
        if self.returncode is None:
            self.returncode = 0
        return self.stdout_text, self.stderr_text

    def terminate(self) -> None:
        self.terminated = True
        if self.returncode is None:
            self.returncode = 0

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


class BrainProcessTests(unittest.TestCase):
    def test_complete_returns_stdout_and_reports_failures(self) -> None:
        proc = _FakeProc(hang_polls=1, stdout="CMD: help [end of text]")
        with mock.patch.object(jexter_brain.subprocess, "Popen", return_value=proc):
            output = _complete("p", Path("x.exe"), Path("m.gguf"), timeout=1, cancelled=None)
        self.assertIn("CMD: help", output)
        self.assertEqual(proc.polls, 2)

        failed = _FakeProc(stdout="", stderr="error: out of memory\n", code=1)
        with mock.patch.object(jexter_brain.subprocess, "Popen", return_value=failed):
            with self.assertRaises(BrainError) as error:
                _complete("p", Path("x.exe"), Path("m.gguf"), timeout=1, cancelled=None)
        self.assertIn("out of memory", str(error.exception))

        with mock.patch.object(jexter_brain.subprocess, "Popen", side_effect=OSError("nope")):
            with self.assertRaises(BrainError) as missing:
                _complete("p", Path("x.exe"), Path("m.gguf"), timeout=1, cancelled=None)
        self.assertIn("Couldn't start", str(missing.exception))

    def test_cancel_and_timeout_stop_the_process(self) -> None:
        proc = _FakeProc()
        with mock.patch.object(jexter_brain.subprocess, "Popen", return_value=proc):
            with self.assertRaises(BrainCancelled):
                _complete("p", Path("x.exe"), Path("m.gguf"), timeout=5, cancelled=lambda: True)
        self.assertTrue(proc.terminated)

        proc = _FakeProc()
        with mock.patch.object(jexter_brain.subprocess, "Popen", return_value=proc):
            with self.assertRaises(BrainError) as timeout:
                _complete("p", Path("x.exe"), Path("m.gguf"), timeout=0, cancelled=None)
        self.assertIn("took too long", str(timeout.exception))
        self.assertTrue(proc.terminated)

    def test_interpret_uses_installed_model_and_parses_answer(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            exe = jexter_brain.brain_exe(base)
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"fake")
            model = BRAIN_MODELS[0]
            model_file = jexter_brain.brain_model_path(model, base)
            model_file.parent.mkdir(parents=True)
            model_file.write_bytes(b"fake")
            with mock.patch.object(jexter_brain, "active_brain", return_value=model), \
                    mock.patch.object(
                        jexter_brain, "_complete", return_value="CMD: open notepad [end of text]"
                    ) as complete:
                result = interpret("can you open notepad", timeout=10, base=base)
            self.assertEqual(result.command.kind, "open")
            self.assertEqual(result.command.target, "notepad")
            self.assertEqual(complete.call_args.kwargs["timeout"], 10)
            self.assertIn("can you open notepad", complete.call_args.args[0])

            with mock.patch.object(jexter_brain, "active_brain", return_value=None):
                with self.assertRaises(BrainError) as no_model:
                    interpret("hi", base=base)
            self.assertIn("No brain model", str(no_model.exception))

    def test_interpret_reports_missing_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(BrainError) as missing:
                interpret("hi", base=Path(temp))
        self.assertIn("isn't installed", str(missing.exception))


if __name__ == "__main__":
    unittest.main()
