"""The app version is semantic (MAJOR.MINOR.PATCH) and the same everywhere it is written."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from project_hub import __version__

ROOT = Path(__file__).resolve().parents[1]


class VersionTests(unittest.TestCase):
    def test_version_is_semver(self) -> None:
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")

    def test_pyproject_matches_the_app_version(self) -> None:
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), __version__)

    def test_first_release_is_1_0_0_or_later(self) -> None:
        major = int(__version__.split(".")[0])
        self.assertGreaterEqual(major, 1)


if __name__ == "__main__":
    unittest.main()
