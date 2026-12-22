"""Updater: version compare, release parsing, exe swap + rollback, setting. No real network."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_hub.core import updater

SHA = "ab" * 32


def release(tag="v9.0.0", *, sha=True, **extra) -> dict:
    exe = {"name": "LocalKit.exe", "size": 1000, "browser_download_url": updater.ASSET_PREFIX + tag + "/LocalKit.exe"}
    if sha:
        exe["digest"] = "sha256:" + SHA
    return {"tag_name": tag, "assets": [exe], "body": "notes", **extra}


def fetcher(data: dict):
    return lambda url: json.dumps(data).encode()


class CheckLatestTests(unittest.TestCase):
    def test_parse_version(self) -> None:
        self.assertEqual(updater.parse_version("v2.10.0"), (2, 10, 0))
        self.assertIsNone(updater.parse_version("2.0"))
        self.assertIsNone(updater.parse_version("v2.0.0-beta"))

    def test_newer_release_is_offered(self) -> None:
        info = updater.check_latest("2.3.1", fetcher(release()))
        self.assertEqual((info.version, info.size, info.sha256), ("9.0.0", 1000, SHA))

    def test_ten_beats_nine(self) -> None:  # tuple compare, not string compare
        self.assertIsNotNone(updater.check_latest("2.9.0", fetcher(release("v2.10.0"))))

    def test_same_older_draft_prerelease_are_not_offered(self) -> None:
        self.assertIsNone(updater.check_latest("9.0.0", fetcher(release())))
        self.assertIsNone(updater.check_latest("9.1.0", fetcher(release())))
        self.assertIsNone(updater.check_latest("1.0.0", fetcher(release(draft=True))))
        self.assertIsNone(updater.check_latest("1.0.0", fetcher(release(prerelease=True))))

    def test_unverifiable_release_is_not_offered(self) -> None:
        self.assertIsNone(updater.check_latest("1.0.0", fetcher(release(sha=False))))
        bad_host = release()
        bad_host["assets"][0]["browser_download_url"] = "https://example.invalid/LocalKit.exe"
        self.assertIsNone(updater.check_latest("1.0.0", fetcher(bad_host)))

    def test_sha256_side_file_is_used_when_no_digest(self) -> None:
        data = release(sha=False)
        data["assets"].append(
            {"name": "LocalKit.exe.sha256", "browser_download_url": updater.ASSET_PREFIX + "v9.0.0/LocalKit.exe.sha256"}
        )
        calls = {updater.LATEST_URL: json.dumps(data).encode()}
        calls[data["assets"][1]["browser_download_url"]] = f"{SHA.upper()}  LocalKit.exe\n".encode()
        info = updater.check_latest("1.0.0", lambda url: calls[url])
        self.assertEqual(info.sha256, SHA)

    def test_offline_or_garbage_is_silent(self) -> None:
        def offline(url):
            raise OSError("no network")

        self.assertIsNone(updater.check_latest("1.0.0", offline))
        self.assertIsNone(updater.check_latest("1.0.0", lambda url: b"not json"))


class InstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.dir = Path(self._temp.name)
        self.exe = self.dir / "LocalKit.exe"
        self.exe.write_bytes(b"old")
        self.new = updater.new_path(self.exe)
        self.new.write_bytes(b"new")

    def test_swap_keeps_old_copy_and_cleanup_removes_it(self) -> None:
        updater.install(self.new, self.exe)
        self.assertEqual(self.exe.read_bytes(), b"new")
        self.assertEqual((self.dir / "LocalKit.old.exe").read_bytes(), b"old")
        updater.cleanup_leftovers(self.exe)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["LocalKit.exe"])

    def test_failed_swap_rolls_back(self) -> None:
        real = os.replace

        def flaky(src, dst):
            if Path(src) == self.new:
                raise PermissionError("locked")
            return real(src, dst)

        with mock.patch("project_hub.core.updater.os.replace", flaky):
            with self.assertRaises(OSError):
                updater.install(self.new, self.exe)
        self.assertEqual(self.exe.read_bytes(), b"old")

    def test_download_goes_through_checked_downloader(self) -> None:
        info = updater.UpdateInfo("9.0.0", updater.ASSET_PREFIX + "x", 3, SHA)
        with mock.patch.object(updater.downloads, "download_file") as fake:
            target = updater.download_update(info, exe=self.exe)
        self.assertEqual(target, self.new)
        self.assertEqual(fake.call_args.kwargs["sha256"], SHA)
        self.assertEqual(fake.call_args.kwargs["size"], 3)


class SettingTests(unittest.TestCase):
    def test_default_on_then_persisted(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            self.assertTrue(updater.enabled(base))
            updater.set_enabled(False, base)
            self.assertFalse(updater.enabled(base))
            updater.set_enabled(True, base)
            self.assertTrue(updater.enabled(base))


class BannerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from project_hub.app import create_application

        cls.app = create_application(["test"])

    def test_hidden_until_update_found_and_later_hides(self) -> None:
        from project_hub.ui.update_banner import UpdateBanner

        banner = UpdateBanner()
        self.assertTrue(banner.isHidden())
        banner.show_update(updater.UpdateInfo("9.0.0", updater.ASSET_PREFIX + "x", 3, SHA))
        self.assertFalse(banner.isHidden())
        self.assertIn("9.0.0", banner._title.text())
        banner.later_button.click()
        self.assertTrue(banner.isHidden())

    def test_install_failure_shows_error_and_keeps_buttons(self) -> None:
        from project_hub.ui.update_banner import UpdateBanner

        banner = UpdateBanner()
        banner.show_update(updater.UpdateInfo("9.0.0", updater.ASSET_PREFIX + "x", 3, SHA))
        with mock.patch.object(updater, "install", side_effect=PermissionError("locked")), mock.patch.object(
            updater, "cleanup_leftovers"
        ):
            banner._on_downloaded("whatever.exe")
        self.assertIn("Couldn't replace", banner._text.text())
        self.assertTrue(banner.later_button.isEnabled())

    def test_prompt_lists_release_highlights_as_plain_text(self) -> None:
        from PySide6.QtCore import Qt

        from project_hub.ui.update_banner import UpdateBanner, highlights

        notes = "ToolKits 9\n\n- one\n- <b>two</b>\n- three\n- four\n"
        self.assertEqual(highlights(notes).count("\n"), 2)
        banner = UpdateBanner()
        banner.show_update(updater.UpdateInfo("9.0.0", updater.ASSET_PREFIX + "x", 3, SHA, notes))
        self.assertIn("<b>two</b>", banner._notes.text())
        self.assertEqual(banner._notes.textFormat(), Qt.TextFormat.PlainText)


if __name__ == "__main__":
    unittest.main()
