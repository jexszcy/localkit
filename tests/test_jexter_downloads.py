"""Tests for Jexter's pinned download catalog and local install state."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from project_hub.core import jexter_downloads as downloads
from project_hub.core.jexter_downloads import (
    BRAIN_MODELS,
    BRAIN_RUNTIME_MEMBERS,
    BRAIN_RUNTIME_SIZE,
    DownloadCancelled,
    DownloadError,
    RUNTIME_MEMBERS,
    RUNTIME_SIZE,
    SPEECH_MODELS,
    BrainModel,
    SpeechModel,
)


class CatalogTests(unittest.TestCase):
    def test_catalog_is_pinned_and_complete(self) -> None:
        ids = [model.id for model in SPEECH_MODELS]
        self.assertEqual(ids, ["tiny.en", "base.en", "small.en"])
        self.assertEqual(len(set(ids)), len(ids))
        for model in SPEECH_MODELS:
            self.assertGreater(model.size, 0)
            self.assertTrue(model.filename.endswith(".bin"))
            self.assertEqual(len(model.sha256), 64)
            int(model.sha256, 16)
            self.assertTrue(model.url.startswith("https://"))
            self.assertIn("5359861c739e955e79d9a303bcbc70fb988958b1", model.url)
        self.assertIn("whisper-cli.exe", RUNTIME_MEMBERS)
        self.assertIn("whisper.dll", RUNTIME_MEMBERS)
        self.assertGreater(RUNTIME_SIZE, 0)
        self.assertEqual(len(downloads.RUNTIME_SHA256), 64)
        self.assertTrue(downloads.RUNTIME_URL.startswith("https://"))

    def test_brain_catalog_is_pinned_and_complete(self) -> None:
        ids = [model.id for model in BRAIN_MODELS]
        self.assertEqual(ids, ["qwen3-0.6b", "qwen3-1.7b", "qwen3-4b"])
        self.assertEqual(len(set(ids)), len(ids))
        for model in BRAIN_MODELS:
            self.assertGreater(model.size, 0)
            self.assertTrue(model.filename.endswith(".gguf"))
            self.assertEqual(len(model.sha256), 64)
            int(model.sha256, 16)
            self.assertTrue(model.url.startswith("https://huggingface.co/Qwen/"))
            self.assertTrue(model.note)
        self.assertIn("llama-completion.exe", BRAIN_RUNTIME_MEMBERS)
        self.assertIn("llama.dll", BRAIN_RUNTIME_MEMBERS)
        self.assertNotIn("ggml-rpc-server.exe", BRAIN_RUNTIME_MEMBERS)
        self.assertGreater(BRAIN_RUNTIME_SIZE, 0)
        self.assertEqual(len(downloads.BRAIN_RUNTIME_SHA256), 64)
        self.assertTrue(downloads.BRAIN_RUNTIME_URL.startswith("https://"))


class InstallStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def fake_runtime(self) -> None:
        folder = downloads.runtime_dir(self.base)
        folder.mkdir(parents=True, exist_ok=True)
        for name in RUNTIME_MEMBERS:
            (folder / name).write_bytes(b"fake")

    def fake_model(self, model: SpeechModel) -> None:
        path = downloads.model_path(model, self.base)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as handle:
            handle.truncate(model.size)

    def test_installed_state_and_active_model(self) -> None:
        tiny = SPEECH_MODELS[0]
        self.assertFalse(downloads.runtime_installed(self.base))
        self.assertFalse(downloads.model_installed(tiny, self.base))
        self.assertFalse(downloads.voice_ready(self.base))
        self.fake_runtime()
        self.fake_model(tiny)
        self.assertTrue(downloads.runtime_installed(self.base))
        self.assertTrue(downloads.model_installed(tiny, self.base))
        self.assertTrue(downloads.voice_ready(self.base))
        self.assertEqual(downloads.active_model(self.base), tiny)
        self.assertEqual(downloads.installed_models(self.base), (tiny,))

        with self.assertRaises(DownloadError):
            downloads.set_active_model("small.en", self.base)
        downloads.set_active_model("tiny.en", self.base)
        self.assertEqual(downloads.active_model(self.base), tiny)

        downloads.remove_model(tiny, self.base)
        self.assertFalse(downloads.model_installed(tiny, self.base))
        self.assertIsNone(downloads.active_model(self.base))

    def test_brain_install_state_is_independent_of_voice(self) -> None:
        tiny = SPEECH_MODELS[0]
        brain = BRAIN_MODELS[0]
        self.fake_runtime()
        self.fake_model(tiny)
        downloads.set_active_model(tiny.id, self.base)
        self.assertFalse(downloads.brain_ready(self.base))
        self.assertEqual(downloads.active_brain(self.base), None)

        folder = downloads.brain_runtime_dir(self.base)
        folder.mkdir(parents=True)
        for name in BRAIN_RUNTIME_MEMBERS:
            (folder / name).write_bytes(b"fake")
        path = downloads.brain_model_path(brain, self.base)
        path.parent.mkdir(parents=True)
        with open(path, "wb") as handle:
            handle.truncate(brain.size)
        self.assertTrue(downloads.brain_runtime_installed(self.base))
        self.assertTrue(downloads.brain_model_installed(brain, self.base))
        self.assertTrue(downloads.brain_ready(self.base))
        self.assertEqual(downloads.active_brain(self.base), brain)
        self.assertEqual(downloads.installed_brain_models(self.base), (brain,))
        self.assertAlmostEqual(
            downloads.brain_download_size(brain, self.base), brain.size
        )

        with self.assertRaises(DownloadError):
            downloads.set_active_brain("qwen3-4b", self.base)
        downloads.remove_brain_model(brain, self.base)
        self.assertFalse(downloads.brain_ready(self.base))
        self.assertEqual(downloads.active_model(self.base), tiny)

    def test_consent_is_recorded_once(self) -> None:
        self.assertFalse(downloads.has_consent(self.base))
        downloads.record_consent(1234, self.base)
        self.assertTrue(downloads.has_consent(self.base))

    def test_space_problem_accounts_for_runtime_and_headroom(self) -> None:
        tiny = SPEECH_MODELS[0]
        with mock.patch.object(downloads, "free_bytes", return_value=10):
            problem = downloads.space_problem(tiny, self.base)
        self.assertIn("Not enough free space", problem)
        with mock.patch.object(downloads, "free_bytes", return_value=10**12):
            self.assertIsNone(downloads.space_problem(tiny, self.base))
        self.fake_runtime()
        self.assertEqual(downloads.download_size(tiny, self.base), tiny.size)


class DownloadFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def source(self, payload: bytes) -> tuple[Path, str]:
        path = self.base / "source.bin"
        path.write_bytes(payload)
        return path, hashlib.sha256(payload).hexdigest()

    def test_download_verifies_and_reports_progress(self) -> None:
        payload = b"voice data" * 5000
        source, digest = self.source(payload)
        destination = self.base / "out" / "model.bin"
        seen: list[tuple[int, int]] = []
        downloads.download_file(
            source.as_uri(),
            destination,
            size=len(payload),
            sha256=digest,
            progress=lambda received, total: seen.append((received, total)),
        )
        self.assertEqual(destination.read_bytes(), payload)
        self.assertEqual(seen[-1], (len(payload), len(payload)))
        self.assertFalse(destination.with_suffix(".bin.part").exists())

    def test_bad_checksum_or_size_leaves_nothing(self) -> None:
        source, digest = self.source(b"payload")
        destination = self.base / "model.bin"
        with self.assertRaises(DownloadError) as bad_hash:
            downloads.download_file(
                source.as_uri(), destination, size=7, sha256="0" * 64
            )
        self.assertIn("checksum", str(bad_hash.exception))
        self.assertFalse(destination.exists())
        self.assertFalse(destination.with_suffix(".bin.part").exists())

        with self.assertRaises(DownloadError) as bad_size:
            downloads.download_file(
                source.as_uri(), destination, size=999, sha256=digest
            )
        self.assertIn("incomplete", str(bad_size.exception))
        self.assertFalse(destination.exists())

    def test_cancel_stops_before_writing(self) -> None:
        source, digest = self.source(b"payload")
        destination = self.base / "model.bin"
        with self.assertRaises(DownloadCancelled):
            downloads.download_file(
                source.as_uri(),
                destination,
                size=7,
                sha256=digest,
                cancelled=lambda: True,
            )
        self.assertFalse(destination.exists())
        self.assertFalse(destination.with_suffix(".bin.part").exists())


class RuntimeExtractTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def build_zip(self, names: tuple[str, ...] = RUNTIME_MEMBERS) -> Path:
        archive = self.base / "runtime.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            for name in names:
                bundle.writestr(f"Release/{name}", b"binary")
        return archive

    def test_extract_installs_only_the_pinned_members(self) -> None:
        archive = self.build_zip()
        with zipfile.ZipFile(archive, "a") as bundle:
            bundle.writestr("Release/whisper-server.exe", b"extra")
        downloads.extract_runtime(archive, self.base)
        self.assertTrue(downloads.runtime_installed(self.base))
        self.assertFalse(
            (downloads.runtime_dir(self.base) / "whisper-server.exe").exists()
        )

    def test_missing_member_is_rejected(self) -> None:
        archive = self.build_zip(tuple(name for name in RUNTIME_MEMBERS if name != "whisper.dll"))
        with self.assertRaises(DownloadError):
            downloads.extract_runtime(archive, self.base)

    def test_brain_extract_installs_only_the_pinned_members(self) -> None:
        archive = self.base / "llama.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            for name in BRAIN_RUNTIME_MEMBERS:
                bundle.writestr(name, b"binary")
            bundle.writestr("llama-server.exe", b"extra")
        downloads.extract_brain_runtime(archive, self.base)
        self.assertTrue(downloads.brain_runtime_installed(self.base))
        self.assertFalse(
            (downloads.brain_runtime_dir(self.base) / "llama-server.exe").exists()
        )
        self.assertFalse(downloads.runtime_installed(self.base))


class InstallSpeechTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_install_speech_runs_engine_then_model_and_sets_active(self) -> None:
        model = SPEECH_MODELS[0]
        seen: list[int] = []

        def fake_runtime(*, progress=None, cancelled=None, base=None):
            folder = downloads.runtime_dir(base)
            folder.mkdir(parents=True, exist_ok=True)
            for name in RUNTIME_MEMBERS:
                (folder / name).write_bytes(b"fake")
            if progress is not None:
                progress(RUNTIME_SIZE, RUNTIME_SIZE)
            return "engine"

        def fake_model(item, *, progress=None, cancelled=None, base=None):
            path = downloads.model_path(item, base)
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "wb") as handle:
                handle.truncate(item.size)
            if progress is not None:
                progress(item.size, item.size)
            return f"Downloaded {item.name}."

        with mock.patch.object(downloads, "install_runtime", side_effect=fake_runtime), \
                mock.patch.object(downloads, "install_model", side_effect=fake_model):
            message = downloads.install_speech(
                model, progress=lambda done, total: seen.append(done), base=self.base
            )
        self.assertIn("Tiny", message)
        self.assertEqual(seen[-1], RUNTIME_SIZE + model.size)
        self.assertEqual(downloads.active_model(self.base), model)


class InstallBrainTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_install_brain_runs_engine_then_model_and_sets_active(self) -> None:
        model = BRAIN_MODELS[0]
        seen: list[int] = []

        def fake_runtime(*, progress=None, cancelled=None, base=None):
            folder = downloads.brain_runtime_dir(base)
            folder.mkdir(parents=True, exist_ok=True)
            for name in BRAIN_RUNTIME_MEMBERS:
                (folder / name).write_bytes(b"fake")
            if progress is not None:
                progress(BRAIN_RUNTIME_SIZE, BRAIN_RUNTIME_SIZE)
            return "engine"

        def fake_model(item, *, progress=None, cancelled=None, base=None):
            path = downloads.brain_model_path(item, base)
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "wb") as handle:
                handle.truncate(item.size)
            if progress is not None:
                progress(item.size, item.size)
            return f"Downloaded {item.name}."

        with mock.patch.object(downloads, "install_brain_runtime", side_effect=fake_runtime), \
                mock.patch.object(downloads, "install_brain_model", side_effect=fake_model):
            message = downloads.install_brain(
                model, progress=lambda done, total: seen.append(done), base=self.base
            )
        self.assertIn("Qwen3", message)
        self.assertEqual(seen[-1], BRAIN_RUNTIME_SIZE + model.size)
        self.assertEqual(downloads.active_brain(self.base), model)
        self.assertTrue(downloads.brain_ready(self.base))


if __name__ == "__main__":
    unittest.main()
