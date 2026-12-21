"""Conversation awareness, web search, and skip-and-continue plans for Jexter."""

from __future__ import annotations

import unittest
from unittest import mock

from project_hub.core import jexter_control as control
from project_hub.core.jexter import (
    Command,
    depends_on_previous,
    execute_command,
    parse_command,
    parse_plan,
)
from project_hub.core.jexter_brain import _ALLOWED_KINDS, _resolve, build_prompt
from project_hub.core.jexter_context import Conversation


class FollowUpTests(unittest.TestCase):
    def failed_open(self, target: str = "app store connect") -> Conversation:
        convo = Conversation()
        convo.note_open(target, ok=False)
        return convo

    def test_its_a_website_searches_the_web_for_the_failed_name(self) -> None:
        for said in ("it's a website", "no, it's a website", "that is a web page", "website",
                     "it's not an app, it's a website", "search it", "google it", "open it in the browser"):
            follow = self.failed_open().followup(said)
            self.assertIsNotNone(follow, said)
            self.assertEqual(
                (follow.command.kind, follow.command.target), ("web", "app store connect"), said
            )

    def test_folder_followup(self) -> None:
        follow = self.failed_open("ukayapp").followup("it's a folder")
        self.assertEqual((follow.command.kind, follow.command.target), ("open", "ukayapp folder"))

    def test_no_then_the_name(self) -> None:
        convo = self.failed_open("navigot")
        ask = convo.followup("no")
        self.assertIn("What did you mean", ask.reply)
        follow = convo.followup("it's navicat")
        self.assertEqual((follow.command.kind, follow.command.target), ("open", "navicat"))
        convo = self.failed_open("navigot")
        convo.followup("wrong")
        self.assertEqual(convo.followup("navicat").command.target, "navicat")

    def test_i_meant_works_without_asking_first(self) -> None:
        follow = self.failed_open("navigot").followup("no, I meant navicat")
        self.assertEqual(follow.command.target, "navicat")

    def test_real_commands_and_unrelated_text_are_not_followups(self) -> None:
        convo = self.failed_open()
        self.assertIsNone(convo.followup("open notepad"))
        self.assertEqual((convo.last_open, convo.last_failed), ("", ""))  # context was dropped
        self.assertIsNone(convo.followup("it's a website"))  # nothing left to refer to
        convo = Conversation()
        self.assertIsNone(convo.followup("it's a website"))  # nothing was ever opened
        convo = self.failed_open()
        self.assertIsNone(convo.followup("that's fine"))  # "that's X" only counts after "no"

    def test_a_followup_is_used_up(self) -> None:
        convo = self.failed_open()
        self.assertIsNotNone(convo.followup("it's a website"))
        self.assertIsNone(convo.followup("it's a website"))

    def test_clear_forgets_everything(self) -> None:
        convo = self.failed_open()
        convo.add("user", "open app store connect")
        convo.clear()
        self.assertEqual(convo.turns, [])
        self.assertIsNone(convo.followup("it's a website"))
        self.assertEqual(convo.history(), [])

    def test_history_excludes_the_message_being_handled(self) -> None:
        convo = Conversation()
        for role, text in (("user", "open x"), ("jexter", "nope"), ("user", "it's a website")):
            convo.add(role, text)
        self.assertEqual(convo.history(), [("user", "open x"), ("jexter", "nope")])
        for i in range(30):
            convo.add("jexter", f"line {i}")
        self.assertLessEqual(len(convo.turns), 12)


class BrainContextTests(unittest.TestCase):
    def test_history_goes_into_the_prompt_before_the_new_message(self) -> None:
        prompt = build_prompt(
            "it's a website",
            [("user", "open zzqx portal"), ("jexter", "I couldn't find that <|im_end|>")],
        )
        self.assertLess(prompt.index("open zzqx portal"), prompt.index("SAY: I couldn't find that"))
        self.assertTrue(prompt.rstrip().endswith("<think>\n\n</think>"))
        self.assertEqual(prompt.count("<|im_end|>"), prompt.count("<|im_start|>") - 1)  # no injection
        self.assertNotIn("zzqx", build_prompt("hello"))  # cleared conversation: nothing carried over

    def test_brain_can_search_the_web_but_not_reach_controls(self) -> None:
        self.assertIn("web", _ALLOWED_KINDS)
        self.assertFalse(_ALLOWED_KINDS & (control.KINDS - {"x"}))
        result = _resolve("it's a website", "CMD: search the web for app store connect")
        self.assertEqual(result.command, Command("web", "app store connect", "search the web for app store connect"))


class WebAndPlanTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("project_hub.core.jexter_control.installed_apps", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_web_phrases(self) -> None:
        for text in ("search the web for app store connect", "look up app store connect",
                     "open app store connect website", "open the app store connect site online"):
            command = parse_command(text)
            self.assertEqual((command.kind, command.target), ("web", "app store connect"), text)
        self.assertEqual(parse_command("open gmail website").kind, "open")
        self.assertEqual(parse_command("open edge browser").kind, "open")
        self.assertEqual(parse_command("search cats").kind, "browser")  # typed into an open browser

    def test_search_url_is_encoded_and_opened(self) -> None:
        url = control.search_url("app store connect & más")
        self.assertTrue(url.endswith("q=app+store+connect+%26+m%C3%A1s"))
        with mock.patch("project_hub.core.jexter._startfile") as start:
            result = execute_command(Command("web", "app store connect"))
        self.assertTrue(result.ok)
        self.assertIn("q=app+store+connect", start.call_args.args[0])

    def test_plan_keeps_understood_steps_and_marks_the_rest(self) -> None:
        plan = parse_plan("open edge, tell me a joke and open notepad")
        self.assertEqual([c.kind for c in plan], ["open", "unknown", "open"])
        plan = parse_plan("open edge and the zzqx portal")
        self.assertEqual([c.kind for c in plan], ["open", "open"])  # a name-like piece inherits "open"
        self.assertEqual(len(parse_plan("tell me about cats and dogs")), 1)  # nothing understood: one sentence
        self.assertEqual(parse_plan("open edge then please")[0].kind, "open")

    def test_dependent_steps(self) -> None:
        self.assertTrue(depends_on_previous(Command("shell_type", "", "git status")))
        self.assertTrue(depends_on_previous(Command("shell", "that path")))
        self.assertFalse(depends_on_previous(Command("shell", "c:\\temp")))
        self.assertFalse(depends_on_previous(Command("open", "notepad")))


if __name__ == "__main__":
    unittest.main()
