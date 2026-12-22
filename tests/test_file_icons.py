"""Tests for the colored file-type icons used in every listing."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from project_hub.ui.file_icons import (  # noqa: E402
    FOLDER_COLOR,
    KIND_COLORS,
    UNKNOWN_COLOR,
    file_icon,
    folder_icon,
    kind_color,
)


def _badge_pixel(icon, x: int, y: int) -> str:
    return icon.pixmap(64, 64).toImage().pixelColor(x, y).name()


class FileIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_known_kinds_get_their_color_and_unknown_defaults_to_gray(self) -> None:
        self.assertEqual(kind_color(Path("a.pdf")).name(), KIND_COLORS["Documents"].lower())
        self.assertEqual(kind_color(Path("a.xlsx")).name(), KIND_COLORS["Spreadsheets"].lower())
        self.assertEqual(kind_color(Path("a.png")).name(), KIND_COLORS["Images"].lower())
        self.assertEqual(kind_color(Path("a.zip")).name(), KIND_COLORS["Archives & Backups"].lower())
        self.assertEqual(kind_color(Path("a.unknownext")).name(), UNKNOWN_COLOR.lower())
        self.assertEqual(kind_color(Path("README")).name(), UNKNOWN_COLOR.lower())
        self.assertEqual(UNKNOWN_COLOR, "#55605C")
        self.assertEqual(len(set(KIND_COLORS.values())), len(KIND_COLORS))

    def test_known_files_render_kind_color_and_unknown_files_render_gray(self) -> None:
        for path, kind in (
            (Path("a.pdf"), "Documents"),
            (Path("a.csv"), "Spreadsheets"),
            (Path("a.png"), "Images"),
            (Path("song.mp3"), "Audio"),
            (Path("a.zip"), "Archives & Backups"),
        ):
            icon = file_icon(path)
            self.assertFalse(icon.isNull())
            self.assertEqual(_badge_pixel(icon, 14, 14), KIND_COLORS[kind].lower(), path)

        for path in (Path("mystery.zzz"), Path("Makefile")):
            icon = file_icon(path)
            self.assertFalse(icon.isNull())
            self.assertEqual(_badge_pixel(icon, 14, 14), UNKNOWN_COLOR.lower(), path)

        self.assertEqual(file_icon(Path("x.zzz")).cacheKey(), file_icon(Path("y.zzz")).cacheKey())
        self.assertNotEqual(file_icon(Path("a.pdf")).cacheKey(), file_icon(Path("a.png")).cacheKey())

    def test_folder_icon_is_green_and_distinct(self) -> None:
        icon = folder_icon()
        self.assertFalse(icon.isNull())
        self.assertEqual(_badge_pixel(icon, 32, 40), FOLDER_COLOR.lower())
        self.assertNotEqual(icon.cacheKey(), file_icon(Path("a.pdf")).cacheKey())


if __name__ == "__main__":
    unittest.main()
