"""Tests for local voice transcription helpers; no microphone or network is used."""

from __future__ import annotations

import ctypes
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_hub.core import jexter_voice
from project_hub.core.jexter_downloads import SPEECH_MODELS
from project_hub.core.jexter_voice import (
    Recorder,
    SilentRecording,
    VoiceError,
    _clean_transcript,
    _is_silent,
    _level,
    check_microphone,
    microphone_name,
    transcribe,
)


class TranscriptCleanupTests(unittest.TestCase):
    def test_joins_lines_and_drops_empty_markers(self) -> None:
        text = "[BLANK_AUDIO]\n  open   notepad \n(music)\nhelp\n"
        self.assertEqual(_clean_transcript(text), "open notepad help")
        self.assertEqual(_clean_transcript("[BLANK_AUDIO]\nread_audio_data: x\n"), "")

    def test_near_silence_is_detected_before_transcription(self) -> None:
        self.assertTrue(_is_silent(b""))
        self.assertTrue(_is_silent(b"\x00\x00" * 100))
        self.assertTrue(_is_silent((100).to_bytes(2, "little", signed=True) * 100))
        self.assertFalse(_is_silent((2000).to_bytes(2, "little", signed=True) * 100))
        self.assertFalse(_is_silent((-2000).to_bytes(2, "little", signed=True) * 100))


class TranscribeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        self.exe = self.base / "whisper-cli.exe"
        self.exe.write_bytes(b"fake")
        self.model = self.base / "ggml-tiny.en.bin"
        self.model.write_bytes(b"fake")
        self.wav = self.base / "speech.wav"
        self.wav.write_bytes(b"fake")

    def tearDown(self) -> None:
        self._temp.cleanup()

    def patches(self):
        return (
            mock.patch.object(jexter_voice, "whisper_exe", return_value=self.exe),
            mock.patch.object(jexter_voice, "active_model", return_value=SPEECH_MODELS[0]),
            mock.patch.object(jexter_voice, "model_path", return_value=self.model),
        )

    def test_transcribe_builds_a_pinned_local_command(self) -> None:
        exe_patch, model_patch, path_patch = self.patches()
        with exe_patch, model_patch, path_patch, mock.patch.object(
            jexter_voice.subprocess, "run"
        ) as run:
            run.return_value = mock.Mock(returncode=0, stdout=" open notepad \n", stderr="")
            text = transcribe(self.wav)
        self.assertEqual(text, "open notepad")
        command = run.call_args.args[0]
        self.assertEqual(command[0], str(self.exe))
        self.assertIn("-m", command)
        self.assertIn(str(self.model), command)
        self.assertIn("-f", command)
        self.assertIn(str(self.wav), command)
        self.assertIn("-nt", command)
        self.assertIn("-np", command)
        self.assertIn("-sns", command)
        self.assertEqual(command[command.index("-l") + 1], "en")
        prompt = command[command.index("--prompt") + 1]
        self.assertIn("BIT", prompt)
        self.assertIn("open notepad", prompt)

    def test_failure_and_timeout_become_voice_errors(self) -> None:
        exe_patch, model_patch, path_patch = self.patches()
        with exe_patch, model_patch, path_patch, mock.patch.object(
            jexter_voice.subprocess, "run"
        ) as run:
            run.return_value = mock.Mock(returncode=1, stdout="", stderr="error: bad model")
            with self.assertRaises(VoiceError) as failed:
                transcribe(self.wav)
            self.assertIn("bad model", str(failed.exception))

            run.side_effect = subprocess.TimeoutExpired(["whisper"], 1)
            with self.assertRaises(VoiceError) as timeout:
                transcribe(self.wav)
            self.assertIn("too long", str(timeout.exception))

    def test_missing_engine_or_model_is_reported(self) -> None:
        with mock.patch.object(jexter_voice, "whisper_exe", return_value=self.base / "nope.exe"):
            with self.assertRaises(VoiceError) as missing:
                transcribe(self.wav)
        self.assertIn("isn't installed", str(missing.exception))

        exe_patch, _model_patch, _path_patch = self.patches()
        with exe_patch, mock.patch.object(jexter_voice, "active_model", return_value=None):
            with self.assertRaises(VoiceError) as no_model:
                transcribe(self.wav)
        self.assertIn("No voice model", str(no_model.exception))


class RecorderStateTests(unittest.TestCase):
    def test_stop_without_start_is_an_error(self) -> None:
        recorder = Recorder()
        with self.assertRaises(VoiceError):
            recorder.stop()
        recorder.cancel()

    def test_recorder_reports_live_level_and_sound_flags(self) -> None:
        recorder = Recorder()
        self.assertEqual(recorder.level(), 0)
        self.assertFalse(recorder.heard_sound())
        self.assertEqual(recorder.last_level, 0)
        pcm = (3000).to_bytes(2, "little", signed=True) * 50
        recorder._recording = True
        recorder._buffer = ctypes.create_string_buffer(pcm, len(pcm))
        header = jexter_voice._WaveHeader()
        header.dwBufferLength = len(pcm)
        header.dwBytesRecorded = len(pcm)
        recorder._header = header
        self.assertEqual(recorder.level(), 50)
        self.assertTrue(recorder.heard_sound())
        recorder._recording = False
        self.assertEqual(recorder.level(), 0)

    def test_level_scaling(self) -> None:
        self.assertEqual(_level(b""), 0)
        self.assertEqual(_level((3000).to_bytes(2, "little", signed=True) * 10), 50)
        self.assertEqual(_level((30000).to_bytes(2, "little", signed=True) * 10), 100)


class MicrophoneCheckTests(unittest.TestCase):
    def test_probe_reports_missing_busy_and_working_default_mic(self) -> None:
        fake = mock.Mock()
        fake.waveInGetNumDevs.return_value = 0
        with mock.patch.object(jexter_voice, "_winmm", return_value=fake):
            with self.assertRaises(VoiceError) as missing:
                check_microphone()
        self.assertIn("No microphone", str(missing.exception))

        fake = mock.Mock()
        fake.waveInGetNumDevs.return_value = 1
        fake.waveInGetDevCapsW.return_value = 1
        fake.waveInOpen.return_value = 0
        with mock.patch.object(jexter_voice, "_winmm", return_value=fake):
            self.assertEqual(check_microphone(), "Default microphone")
            fake.waveInOpen.assert_called_once()
            fake.waveInClose.assert_called_once()
            self.assertEqual(microphone_name(), "")
        self.assertEqual(fake.waveInClose.call_count, 1)

        fake.waveInOpen.return_value = 4
        with mock.patch.object(jexter_voice, "_winmm", return_value=fake):
            with self.assertRaises(VoiceError) as busy:
                check_microphone()
        self.assertIn("already in use", str(busy.exception))

    def test_device_name_comes_from_windows_caps(self) -> None:
        def fill_caps(_device, caps_ptr, _size):
            caps_ptr._obj.szPname = "USB Microphone"
            return 0

        fake = mock.Mock()
        fake.waveInGetNumDevs.return_value = 1
        fake.waveInGetDevCapsW.side_effect = fill_caps
        fake.waveInOpen.return_value = 0
        with mock.patch.object(jexter_voice, "_winmm", return_value=fake):
            self.assertEqual(microphone_name(), "USB Microphone")
            self.assertEqual(check_microphone(), "USB Microphone")

        with mock.patch.object(jexter_voice, "_winmm", side_effect=OSError("no winmm")):
            self.assertEqual(microphone_name(), "")


if __name__ == "__main__":
    unittest.main()
