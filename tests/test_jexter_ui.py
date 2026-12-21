"""Offscreen UI flow tests for the Jexter command, voice, and brain page."""

from __future__ import annotations

import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox  # noqa: E402

from project_hub.core import jexter_downloads as downloads  # noqa: E402
from project_hub.core.jexter import Command, JexterError, WindowInfo  # noqa: E402
from project_hub.core.jexter_brain import BrainError, BrainResult  # noqa: E402
from project_hub.core.jexter_voice import SilentRecording, VoiceError  # noqa: E402
from project_hub.ui.jexter_page import JexterPage  # noqa: E402
from project_hub.ui.main_window import MainWindow  # noqa: E402
from project_hub.ui.theme import apply_theme  # noqa: E402


class _InlinePool:
    """Run worker tasks immediately so UI flows stay deterministic in tests."""

    def start(self, task) -> None:
        task.run()


class _DeferredPool:
    """Hold a worker task so tests can inspect the in-progress UI state."""

    def __init__(self) -> None:
        self.task = None

    def start(self, task) -> None:
        self.task = task


class JexterUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        self.data = self.base / "jexter"
        self.work = self.base / "work"
        self.work.mkdir()
        self._data_patch = mock.patch(
            "project_hub.core.jexter_downloads.data_dir", return_value=self.data
        )
        self._data_patch.start()
        self.addCleanup(self._data_patch.stop)
        self._mic_patch = mock.patch(
            "project_hub.ui.jexter_page.check_microphone", return_value="Test mic"
        )
        self._mic_patch.start()
        self.addCleanup(self._mic_patch.stop)
        self.window = MainWindow(
            journal_dir=self.base / "journal",
            notes_db_path=self.base / "notes.db",
        )

    def tearDown(self) -> None:
        self.window.close()
        self.app.processEvents()
        self._temp.cleanup()

    def open_jexter(self) -> JexterPage:
        self.window.open_project("jexter")
        self.app.processEvents()
        page = self.window._stack.currentWidget()
        self.assertIsInstance(page, JexterPage)
        return page

    def show_page(self, page: JexterPage) -> None:
        self.window.show()
        self.app.processEvents()
        page._input.setFocus()
        self.app.processEvents()

    def send(self, page: JexterPage, text: str) -> None:
        page._input.setText(text)
        page._input.returnPressed.emit()
        self.app.processEvents()

    def log_text(self, page: JexterPage) -> str:
        return page._log.toPlainText()

    def space(
        self,
        page: JexterPage,
        kind: QEvent.Type = QEvent.Type.KeyPress,
        *,
        repeat: bool = False,
        modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    ) -> bool:
        event = QKeyEvent(kind, Qt.Key.Key_Space, modifiers, " ", repeat)
        return page.eventFilter(page._input, event)

    # --------------------------------------------------------------- navigation

    def test_home_lists_jexter_and_navigation_returns_home(self) -> None:
        ids = [card.project.id for card in self.window._home._cards]
        self.assertIn("jexter", ids)
        page = self.open_jexter()
        self.assertIn("BIT", self.log_text(page))
        self.assertIn("hold Space", self.log_text(page))
        page._back_btn.click()
        self.app.processEvents()
        self.assertIs(self.window._stack.currentWidget(), self.window._home)

    def test_help_unknown_and_clear(self) -> None:
        page = self.open_jexter()
        self.send(page, "help")
        self.assertIn("Things you can say", self.log_text(page))
        self.assertIn("list windows", self.log_text(page))
        self.assertIn("Hold Space", self.log_text(page))
        self.assertEqual(page._input.text(), "")

        self.send(page, "make me a sandwich")
        self.assertIn("don't know that command", self.log_text(page))

        page._clear_btn.click()
        self.app.processEvents()
        self.assertEqual(self.log_text(page), "")

    def test_list_windows_uses_the_core_action(self) -> None:
        page = self.open_jexter()
        with mock.patch(
            "project_hub.core.jexter.list_open_windows",
            return_value=[WindowInfo(1, "Notepad"), WindowInfo(2, "Project Hub")],
        ):
            self.send(page, "list windows")
        log = self.log_text(page)
        self.assertIn("Open windows (2)", log)
        self.assertIn("Notepad", log)
        self.assertIn("Project Hub", log)

    def test_lock_asks_first_and_cancels_cleanly(self) -> None:
        page = self.open_jexter()
        with mock.patch("project_hub.core.jexter.lock_screen") as lock:
            with mock.patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.No
            ) as asked:
                self.send(page, "lock pc")
            asked.assert_called_once()
            lock.assert_not_called()
            self.assertIn("Cancelled.", self.log_text(page))

            with mock.patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ):
                self.send(page, "lock pc")
            lock.assert_called_once()
        self.assertIn("Locked this PC.", self.log_text(page))

    def test_close_window_confirms_and_uses_the_cleaned_name(self) -> None:
        page = self.open_jexter()
        with mock.patch(
            "project_hub.core.jexter.close_window", return_value="Notepad"
        ) as close:
            with mock.patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ):
                self.send(page, "close the Notepad window")
        close.assert_called_once_with("Notepad")
        self.assertIn('Close requested for "Notepad".', self.log_text(page))

    def test_typed_executable_needs_confirmation(self) -> None:
        page = self.open_jexter()
        exe = self.work / "setup.exe"
        exe.write_bytes(b"not really an executable")
        with mock.patch("project_hub.core.jexter._startfile") as startfile:
            with mock.patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.No
            ):
                self.send(page, f'open "{exe}"')
            startfile.assert_not_called()
            self.assertIn("Cancelled.", self.log_text(page))

            with mock.patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ):
                self.send(page, f'open "{exe}"')
            startfile.assert_called_once_with(str(exe))
        self.assertIn('Opened "setup.exe".', self.log_text(page))

    def test_open_file_uses_the_in_app_browser(self) -> None:
        report = self.work / "report.txt"
        report.write_text("hello", encoding="utf-8")
        page = self.open_jexter()
        with mock.patch("project_hub.core.jexter._startfile") as startfile:
            page._browse_btn.click()
            self.app.processEvents()
            self.assertIs(page._content_stack.currentWidget(), page._browser)
            page._browser.open_folder(self.work)
            self.app.processEvents()
            page._browser._table.selectRow(0)
            self.app.processEvents()
            page._browser._choose_btn.click()
            self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._main_state)
        startfile.assert_called_once_with(str(report))
        self.assertIn('Opened "report.txt".', self.log_text(page))

    def test_browser_cancel_returns_to_the_command_bar(self) -> None:
        page = self.open_jexter()
        page._browse_btn.click()
        self.app.processEvents()
        page._browser._cancel_btn.click()
        self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._main_state)

    def test_screenshot_reports_the_saved_path(self) -> None:
        page = self.open_jexter()
        shot = self.work / "shot.png"
        with mock.patch.object(page, "_take_screenshot", return_value=shot):
            self.send(page, "screenshot")
        self.assertIn(f'Saved screenshot to "{shot}".', self.log_text(page))

    # -------------------------------------------------------------- setup state

    def _offline_voice(self, stack: ExitStack, *, ready: bool = False) -> None:
        for name, value in (
            ("runtime_installed", False),
            ("model_installed", False),
            ("active_model", None),
            ("voice_ready", ready),
        ):
            stack.enter_context(
                mock.patch(f"project_hub.ui.jexter_page.downloads.{name}", return_value=value)
            )

    def _ready_voice(self, stack: ExitStack) -> None:
        for name, value in (
            ("runtime_installed", True),
            ("model_installed", True),
            ("active_model", downloads.SPEECH_MODELS[0]),
            ("voice_ready", True),
        ):
            stack.enter_context(
                mock.patch(f"project_hub.ui.jexter_page.downloads.{name}", return_value=value)
            )

    def _patch_recorder(self, stack: ExitStack):
        recorder_cls = stack.enter_context(
            mock.patch("project_hub.ui.jexter_page.Recorder")
        )
        recorder = recorder_cls.return_value
        recorder.stop.return_value = (self.work / "voice.wav", 1.4)
        recorder.level.return_value = 0
        recorder.heard_sound.return_value = False
        return recorder_cls, recorder

    def _patch_brain(
        self,
        stack: ExitStack,
        result: BrainResult | None = None,
        *,
        error: Exception | None = None,
        pool=None,
    ):
        stack.enter_context(
            mock.patch(
                "project_hub.ui.jexter_page.downloads.brain_ready", return_value=True
            )
        )
        stack.enter_context(
            mock.patch(
                "project_hub.ui.jexter_page.downloads.voice_ready", return_value=True
            )
        )
        if error is not None:
            interpret = stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.interpret", side_effect=error)
            )
        else:
            interpret = stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.interpret",
                    return_value=result or BrainResult(),
                )
            )
        stack.enter_context(
            mock.patch(
                "project_hub.ui.jexter_page.QThreadPool.globalInstance",
                return_value=pool or _InlinePool(),
            )
        )
        return interpret

    def test_setup_lists_voice_and_brain_models(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._offline_voice(stack)
            page._setup_btn.click()
            self.app.processEvents()
            self.assertIs(page._content_stack.currentWidget(), page._setup_state)
            self.assertIn("Not downloaded", page._engine_status.text())
            self.assertIn("Not downloaded", page._brain_engine_status.text())
            self.assertEqual(
                set(page._rows), {model.id for model in downloads.SPEECH_MODELS}
            )
            self.assertEqual(
                set(page._brain_rows), {model.id for model in downloads.BRAIN_MODELS}
            )
            for row in list(page._rows.values()) + list(page._brain_rows.values()):
                self.assertEqual(row["button"].text(), "Download")
                self.assertEqual(row["status"].text(), "Not downloaded")
                self.assertFalse(row["radio"].isEnabled())
            texts = [widget.text() for widget in page._setup_state.findChildren(QLabel)]
            for model in downloads.SPEECH_MODELS + downloads.BRAIN_MODELS:
                self.assertIn(model.note, texts)
            self.assertIn("Microphone ready: Test mic", page._mic_name.text())
            page._setup_back_btn.click()
            self.app.processEvents()
        self.assertIs(page._content_stack.currentWidget(), page._main_state)

    def test_mic_preflight_reports_failure(self) -> None:
        page = self.open_jexter()
        with mock.patch(
            "project_hub.ui.jexter_page.check_microphone",
            side_effect=VoiceError("No microphone was found on this PC."),
        ):
            page._setup_btn.click()
            self.app.processEvents()
        self.assertIn("Microphone not ready", page._mic_name.text())
        self.assertIn("No microphone", page._mic_name.text())

    def test_mic_test_reports_working_silent_and_failed_starts(self) -> None:
        page = self.open_jexter()
        page._setup_btn.click()
        self.app.processEvents()
        wav = self.work / "mic.wav"
        wav.write_bytes(b"x")
        with mock.patch("project_hub.ui.jexter_page.Recorder") as recorder_cls:
            recorder = recorder_cls.return_value
            recorder.stop.return_value = (wav, 2.5)
            recorder.last_level = 55
            recorder.level.return_value = 55
            recorder.heard_sound.return_value = True
            page._test_mic_btn.click()
            self.assertTrue(page._mic_testing)
            self.assertFalse(page._test_mic_btn.isEnabled())
            for _ in range(50):
                page._mic_test_tick()
            self.assertFalse(page._mic_testing)
            self.assertIn("Microphone works", page._mic_result.text())
            self.assertIn("55%", page._mic_result.text())

            recorder.stop.side_effect = SilentRecording("silent")
            page._test_mic_btn.click()
            for _ in range(50):
                page._mic_test_tick()
            self.assertIn("didn't hear any sound", page._mic_result.text())

            recorder.stop.side_effect = None
            recorder.start.side_effect = VoiceError("The microphone is busy in another app.")
            page._test_mic_btn.click()
            self.assertIn("busy", page._mic_result.text())
            self.assertFalse(page._mic_testing)

    def test_mic_test_can_be_cancelled(self) -> None:
        page = self.open_jexter()
        page._setup_btn.click()
        self.app.processEvents()
        with mock.patch("project_hub.ui.jexter_page.Recorder") as recorder_cls:
            recorder = recorder_cls.return_value
            page._test_mic_btn.click()
            self.assertTrue(page._mic_testing)
            page._cancel_mic_test()
            recorder.cancel.assert_called_once()
            self.assertFalse(page._mic_testing)
            self.assertTrue(page._test_mic_btn.isEnabled())

    def test_download_asks_for_consent_once_and_can_be_declined(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._offline_voice(stack)
            stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.space_problem", return_value=None)
            )
            stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.has_consent", return_value=False)
            )
            consent = stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.record_consent")
            )
            install = stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.install_speech")
            )
            asked = stack.enter_context(
                mock.patch.object(
                    QMessageBox, "question", return_value=QMessageBox.StandardButton.No
                )
            )
            page._rows["tiny.en"]["button"].click()
            self.app.processEvents()
        asked.assert_called_once()
        prompt = asked.call_args.args[2]
        self.assertIn("bytes", prompt)
        self.assertIn("Folder:", prompt)
        self.assertIn("Free space:", prompt)
        self.assertIn("only time", prompt)
        self.assertIn("Voice model", prompt)
        consent.assert_not_called()
        install.assert_not_called()
        self.assertFalse(page._downloading)

    def test_approved_voice_download_records_consent_and_reports_result(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._offline_voice(stack)
            stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.space_problem", return_value=None)
            )
            stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.has_consent", return_value=False)
            )
            consent = stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.record_consent")
            )
            install = stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.downloads.install_speech",
                    return_value="Downloaded Tiny (English).",
                )
            )
            stack.enter_context(
                mock.patch.object(
                    QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
                )
            )
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.QThreadPool.globalInstance",
                    return_value=_InlinePool(),
                )
            )
            page._rows["tiny.en"]["button"].click()
            self.app.processEvents()
        consent.assert_called_once()
        self.assertEqual(install.call_args.args[0].id, "tiny.en")
        self.assertIn("Downloaded Tiny (English).", self.log_text(page))

    def test_approved_brain_download_uses_brain_prompt_and_installer(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._offline_voice(stack)
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.downloads.brain_space_problem",
                    return_value=None,
                )
            )
            stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.has_consent", return_value=False)
            )
            consent = stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.record_consent")
            )
            install = stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.downloads.install_brain",
                    return_value="Downloaded Qwen3 0.6B.",
                )
            )
            asked = stack.enter_context(
                mock.patch.object(
                    QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
                )
            )
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.QThreadPool.globalInstance",
                    return_value=_InlinePool(),
                )
            )
            page._brain_rows["qwen3-0.6b"]["button"].click()
            self.app.processEvents()
        prompt = asked.call_args.args[2]
        self.assertIn("Brain engine", prompt)
        self.assertIn("llama.cpp", prompt)
        self.assertIn("Brain model", prompt)
        self.assertIn("bytes", prompt)
        consent.assert_called_once()
        self.assertEqual(install.call_args.args[0].id, "qwen3-0.6b")
        self.assertIn("Downloaded Qwen3 0.6B.", self.log_text(page))

    def test_space_check_warns_instead_of_downloading(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._offline_voice(stack)
            install = stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.install_speech")
            )
            warning = stack.enter_context(mock.patch.object(QMessageBox, "warning"))
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.downloads.space_problem",
                    return_value="Not enough free space",
                )
            )
            page._rows["tiny.en"]["button"].click()
            self.app.processEvents()
        warning.assert_called_once()
        install.assert_not_called()

    def test_installed_models_can_be_selected_and_removed(self) -> None:
        page = self.open_jexter()
        tiny = downloads.SPEECH_MODELS[0]
        brain = downloads.BRAIN_MODELS[0]
        with ExitStack() as stack:
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.downloads.model_installed",
                    new=lambda model: model.id == tiny.id,
                )
            )
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.downloads.brain_model_installed",
                    new=lambda model: model.id == brain.id,
                )
            )
            for name, value in (
                ("runtime_installed", True),
                ("brain_runtime_installed", True),
                ("active_model", None),
                ("active_brain", None),
                ("voice_ready", True),
                ("brain_ready", True),
            ):
                stack.enter_context(
                    mock.patch(
                        f"project_hub.ui.jexter_page.downloads.{name}", return_value=value
                    )
                )
            choose = stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.set_active_model")
            )
            choose_brain = stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.set_active_brain")
            )
            remove = stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.remove_model")
            )
            remove_brain = stack.enter_context(
                mock.patch("project_hub.ui.jexter_page.downloads.remove_brain_model")
            )
            page._refresh_setup()
            self.assertEqual(page._rows[tiny.id]["button"].text(), "Remove")
            self.assertTrue(page._rows[tiny.id]["radio"].isEnabled())
            page._rows[tiny.id]["radio"].click()
            choose.assert_called_once_with(tiny.id)

            page._refresh_setup()
            page._brain_rows[brain.id]["radio"].click()
            choose_brain.assert_called_once_with(brain.id)

            with mock.patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ):
                page._refresh_setup()
                page._rows[tiny.id]["button"].click()
                page._brain_rows[brain.id]["button"].click()
        remove.assert_called_once_with(tiny)
        remove_brain.assert_called_once_with(brain)

    # ------------------------------------------------------------ push-to-talk

    def test_holding_space_records_and_runs_the_transcribed_command(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._ready_voice(stack)
            recorder_cls, recorder = self._patch_recorder(stack)
            opener = stack.enter_context(
                mock.patch(
                    "project_hub.core.jexter.open_target", return_value="Opened Notepad."
                )
            )
            transcribe = stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.transcribe", return_value="open notepad"
                )
            )
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.QThreadPool.globalInstance",
                    return_value=_InlinePool(),
                )
            )
            self.show_page(page)
            self.assertTrue(self.space(page))
            recorder.start.assert_called_once()
            self.assertTrue(page._recording)
            self.assertFalse(page._level_bar.isHidden())

            recorder.level.return_value = 40
            recorder.heard_sound.return_value = True
            page._update_level()
            self.assertEqual(page._level_bar.value(), 40)
            self.assertIn("input 40%", page._voice_status.text())

            self.assertTrue(self.space(page, QEvent.Type.KeyRelease))
            self.app.processEvents()
        transcribe.assert_called_once()
        opener.assert_called_once_with("notepad")
        log = self.log_text(page)
        self.assertIn("You (voice)", log)
        self.assertIn("open notepad", log)
        self.assertIn("Opened Notepad.", log)
        self.assertFalse(page._recording)
        self.assertIn("Hold Space", page._voice_status.text())

    def test_space_shows_when_the_mic_hears_nothing(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._ready_voice(stack)
            _recorder_cls, recorder = self._patch_recorder(stack)
            self.show_page(page)
            self.assertTrue(self.space(page))
            recorder.level.return_value = 0
            recorder.heard_sound.return_value = False
            page._update_level()
            self.assertIn("no sound yet", page._voice_status.text())
            page._cancel_recording()
            self.assertFalse(page._recording)

    def test_space_is_ignored_while_typing_in_a_non_empty_box(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._ready_voice(stack)
            recorder_cls, _recorder = self._patch_recorder(stack)
            self.show_page(page)
            page._input.setText("hello")
            with mock.patch.object(QApplication, "focusWidget", return_value=page._input):
                self.assertFalse(self.space(page))
            recorder_cls.assert_not_called()
            self.assertFalse(page._recording)

    def test_space_is_ignored_with_modifiers_repeats_and_browser(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._ready_voice(stack)
            recorder_cls, _recorder = self._patch_recorder(stack)
            self.show_page(page)
            self.assertFalse(
                self.space(page, modifiers=Qt.KeyboardModifier.ControlModifier)
            )
            self.assertFalse(self.space(page, repeat=True))
            page._browse_btn.click()
            self.app.processEvents()
            self.assertFalse(self.space(page))
            recorder_cls.assert_not_called()

    def test_holding_space_on_setup_starts_recording_and_returns_to_commands(
        self,
    ) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._ready_voice(stack)
            _recorder_cls, recorder = self._patch_recorder(stack)
            opener = stack.enter_context(
                mock.patch(
                    "project_hub.core.jexter.open_target",
                    return_value="Opened Calculator.",
                )
            )
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.transcribe",
                    return_value="open calculator",
                )
            )
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.QThreadPool.globalInstance",
                    return_value=_InlinePool(),
                )
            )
            self.show_page(page)
            page._setup_btn.click()
            self.app.processEvents()
            self.assertIs(page._content_stack.currentWidget(), page._setup_state)
            self.assertTrue(self.space(page))
            self.assertIs(page._content_stack.currentWidget(), page._main_state)
            self.assertTrue(page._recording)
            self.assertFalse(page._level_bar.isHidden())
            self.assertIn("Listening", page._voice_status.text())
            self.assertTrue(self.space(page, QEvent.Type.KeyRelease))
            self.app.processEvents()
        recorder.start.assert_called_once()
        opener.assert_called_once_with("calculator")
        self.assertIn("Opened Calculator.", self.log_text(page))
        self.assertFalse(page._recording)
        self.assertIn("Hold Space", page._voice_status.text())

    def test_mic_test_blocks_push_to_talk(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._ready_voice(stack)
            recorder_cls, _recorder = self._patch_recorder(stack)
            self.show_page(page)
            page._setup_btn.click()
            self.app.processEvents()
            with mock.patch("project_hub.ui.jexter_page.Recorder") as test_recorder:
                page._test_mic_btn.click()
                self.assertTrue(page._mic_testing)
                self.assertFalse(self.space(page))
                self.assertFalse(page._recording)
                recorder_cls.assert_not_called()
                page._cancel_mic_test()
                test_recorder.return_value.cancel.assert_called_once()
            self.app.processEvents()

    def test_space_does_nothing_without_voice_setup(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._offline_voice(stack)
            recorder_cls, _recorder = self._patch_recorder(stack)
            self.show_page(page)
            self.assertFalse(self.space(page))
            recorder_cls.assert_not_called()
            self.assertFalse(page._recording)
            self.assertIn("Voice isn't set up", page._voice_status.text())

    def test_silent_or_short_recordings_are_reported(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._ready_voice(stack)
            _recorder_cls, recorder = self._patch_recorder(stack)
            self.show_page(page)
            recorder.stop.side_effect = SilentRecording(
                "I didn't hear anything — hold Space and speak up a little."
            )
            self.space(page)
            self.space(page, QEvent.Type.KeyRelease)
            self.app.processEvents()
            self.assertIn("didn't hear anything", self.log_text(page))

            recorder.stop.side_effect = None
            recorder.stop.return_value = (self.work / "short.wav", 0.2)
            self.space(page)
            self.space(page, QEvent.Type.KeyRelease)
            self.app.processEvents()
            self.assertIn("Too short", self.log_text(page))

    def test_transcription_failure_is_reported(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._ready_voice(stack)
            _recorder_cls, _recorder = self._patch_recorder(stack)
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.transcribe",
                    side_effect=VoiceError("The speech engine failed."),
                )
            )
            stack.enter_context(
                mock.patch(
                    "project_hub.ui.jexter_page.QThreadPool.globalInstance",
                    return_value=_InlinePool(),
                )
            )
            self.show_page(page)
            self.space(page)
            self.space(page, QEvent.Type.KeyRelease)
            self.app.processEvents()
        self.assertIn("The speech engine failed.", self.log_text(page))
        self.assertIn("Hold Space", page._voice_status.text())

    # -------------------------------------------------------------------- brain

    def test_brain_turns_natural_requests_into_validated_commands(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            interpret = self._patch_brain(
                stack,
                BrainResult(command=Command("open", "calculator", "open calculator")),
            )
            opener = stack.enter_context(
                mock.patch(
                    "project_hub.core.jexter.open_target", return_value="Opened Calculator."
                )
            )
            self.send(page, "open the calculator for me")
        interpret.assert_called_once()
        self.assertEqual(interpret.call_args.args[0], "open the calculator for me")
        opener.assert_called_once_with("calculator")
        self.assertIn("Opened Calculator.", self.log_text(page))

    def test_missing_path_error_skips_the_brain(self) -> None:
        page = self.open_jexter()
        missing = self.work / "missing.txt"
        with ExitStack() as stack:
            interpret = self._patch_brain(
                stack, BrainResult(command=Command("open", "notepad"))
            )
            self.send(page, f"open {missing}")
        interpret.assert_not_called()
        self.assertIn("doesn't exist", self.log_text(page))

    def test_followup_its_a_website_searches_instead_of_guessing_an_app(self) -> None:
        page = self.open_jexter()
        with mock.patch("project_hub.core.jexter._startfile") as start, \
                mock.patch("project_hub.core.jexter.search_paths", return_value=[]), \
                mock.patch("project_hub.core.jexter_control.installed_apps", return_value={}):
            start.side_effect = [JexterError("nope"), None]  # the app launch fails, then the search opens
            self.send(page, "open zzqx portal")
            self.assertIn("it's a website", self.log_text(page))
            self.send(page, "it's a website")
        self.assertIn("q=zzqx+portal", start.call_args.args[0])
        self.assertIn("Searched the web for", self.log_text(page))

    def test_clear_conversation_forgets_the_followup(self) -> None:
        page = self.open_jexter()
        with mock.patch("project_hub.core.jexter._startfile", side_effect=JexterError("nope")), \
                mock.patch("project_hub.core.jexter.search_paths", return_value=[]), \
                mock.patch("project_hub.core.jexter_control.installed_apps", return_value={}):
            self.send(page, "open zzqx portal")
        self.assertTrue(page._convo.turns)
        page._clear_btn.click()
        self.app.processEvents()
        self.assertEqual((page._convo.turns, page._convo.last_open), ([], ""))
        self.send(page, "it's a website")
        self.assertNotIn("Searched the web", self.log_text(page))

    def test_brain_receives_recent_conversation_only(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            interpret = self._patch_brain(stack, BrainResult(reply="ok"))
            self.send(page, "hello there")
            self.send(page, "and again")
        history = interpret.call_args.kwargs["history"]
        self.assertIn(("user", "hello there"), history)
        self.assertNotIn(("user", "and again"), history)  # the current message is passed separately

    def test_plan_skips_the_step_it_cannot_do_and_runs_the_rest(self) -> None:
        page = self.open_jexter()
        opened: list[str] = []

        def fake_open(target: str) -> str:
            if "zzqx" in target:
                raise JexterError("zzqx doesn't look installed")
            opened.append(target)
            return f"Opened {target}."

        with mock.patch("project_hub.core.jexter.open_target", side_effect=fake_open), \
                mock.patch("project_hub.ui.jexter_page.time.sleep"):
            self.send(page, "open notepad, zzqx portal and calculator")
        self.assertEqual(opened, ["notepad", "calculator"])
        log = self.log_text(page)
        self.assertIn("zzqx doesn't look installed", log)
        self.assertIn("Finished: 2 of 3 steps done, 1 skipped", log)

    def test_dependent_steps_are_skipped_when_the_folder_step_failed(self) -> None:
        page = self.open_jexter()
        with mock.patch(
            "project_hub.core.jexter.open_target", side_effect=JexterError("no such folder")
        ), mock.patch("project_hub.core.jexter_control._run_shell") as shell, \
                mock.patch("project_hub.core.jexter_control._run_shell_type") as typed, \
                mock.patch("project_hub.ui.jexter_page.time.sleep"):
            self.send(
                page,
                "open the nothing folder and start powershell there and start claude code",
            )
        shell.assert_not_called()
        typed.assert_not_called()
        self.assertIn("it needs the step before it", self.log_text(page))

    def test_brain_chat_reply_is_shown(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._patch_brain(stack, BrainResult(reply="You're welcome!"))
            self.send(page, "thank you")
        self.assertIn("You're welcome!", self.log_text(page))

    def test_greeting_with_actions_asks_the_brain_and_replies_before_acting(self) -> None:
        page = self.open_jexter()
        raw = "good day bit, can you open my edge browser and search for facebook"
        result = BrainResult(
            reply="Good day! Opening Edge and Facebook for you.",
            command=Command("open", "edge", "open edge"),
            commands=(
                Command("open", "edge", "open edge"),
                Command("open", "facebook", "open facebook"),
            ),
        )
        with ExitStack() as stack:
            interpret = self._patch_brain(stack, result)
            opener = stack.enter_context(
                mock.patch(
                    "project_hub.core.jexter.open_target",
                    side_effect=lambda target: f"Opened {target.title()}.",
                )
            )
            stack.enter_context(mock.patch("project_hub.ui.jexter_page.time.sleep"))
            self.send(page, raw)
        self.assertEqual(interpret.call_args.args[0], raw)
        self.assertEqual([call.args[0] for call in opener.call_args_list], ["edge", "facebook"])
        log = self.log_text(page)
        self.assertIn(result.reply, log)
        self.assertLess(log.index(result.reply), log.index("Opened Edge."))
        self.assertIn("Opened Facebook.", log)
        self.assertNotIn("Step 1 of 2", log)
        self.assertNotIn("Finished:", log)

    def test_greeting_with_single_action_replies_and_runs_it(self) -> None:
        page = self.open_jexter()
        raw = "good morning bit, open notepad"
        result = BrainResult(
            reply="Good morning!",
            command=Command("open", "notepad", "open notepad"),
            commands=(Command("open", "notepad", "open notepad"),),
        )
        with ExitStack() as stack:
            interpret = self._patch_brain(stack, result)
            opener = stack.enter_context(
                mock.patch("project_hub.core.jexter.open_target", return_value="Opened Notepad.")
            )
            self.send(page, raw)
        self.assertEqual(interpret.call_args.args[0], raw)
        opener.assert_called_once_with("notepad")
        log = self.log_text(page)
        self.assertIn("Good morning!", log)
        self.assertIn("Opened Notepad.", log)

    def test_brain_commands_still_ask_before_destructive_actions(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._patch_brain(stack, BrainResult(command=Command("lock")))
            lock = stack.enter_context(mock.patch("project_hub.core.jexter.lock_screen"))
            stack.enter_context(
                mock.patch.object(
                    QMessageBox, "question", return_value=QMessageBox.StandardButton.No
                )
            )
            self.send(page, "please lock my computer now")
            lock.assert_not_called()
            self.assertIn("Cancelled.", self.log_text(page))

            stack.enter_context(
                mock.patch.object(
                    QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
                )
            )
            self.send(page, "please lock my computer now")
            lock.assert_called_once()
        self.assertIn("Locked this PC.", self.log_text(page))

    def test_brain_shows_thinking_and_can_be_cancelled(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            pool = _DeferredPool()
            self._patch_brain(stack, BrainResult(reply="Hello!"), pool=pool)
            self.send(page, "hello there")
            self.assertTrue(page._thinking)
            self.assertIn("Thinking with the local brain", page._voice_status.text())
            page._cancel_brain()
            self.assertFalse(page._thinking)
            pool.task.run()
            self.app.processEvents()
        self.assertNotIn("Hello!", self.log_text(page))
        self.assertIn("Hold Space", page._voice_status.text())

    def test_brain_failure_and_unusable_answers_are_reported(self) -> None:
        page = self.open_jexter()
        with ExitStack() as stack:
            self._patch_brain(stack, error=BrainError("The local brain failed: boom"))
            self.send(page, "do something odd")
        self.assertIn("The local brain failed: boom", self.log_text(page))

        with ExitStack() as stack:
            self._patch_brain(stack, BrainResult())
            self.send(page, "do something else")
        self.assertIn("I'm not sure how to do that yet", self.log_text(page))

    def test_unknown_command_without_brain_points_to_setup(self) -> None:
        page = self.open_jexter()
        self.send(page, "make me a sandwich")
        log = self.log_text(page)
        self.assertIn("don't know that command", log)
        self.assertIn("BIT setup", log)


if __name__ == "__main__":
    unittest.main()
