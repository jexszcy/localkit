"""Tests for opening files through their Windows app association."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from project_hub.ui import browsing  # noqa: E402
from project_hub.ui.theme import apply_theme  # noqa: E402
from project_hub.ui.widgets import PathField  # noqa: E402


class OpenWithDefaultAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.file = Path(self._temp.name) / "note.txt"
        self.file.write_text("hi", encoding="utf-8")

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_opens_existing_file_through_the_shell(self) -> None:
        with mock.patch.object(browsing, "_startfile") as startfile:
            self.assertTrue(browsing.open_with_default_app(None, self.file))
        startfile.assert_called_once_with(str(self.file))

    def test_missing_file_and_missing_association_show_clear_errors(self) -> None:
        with mock.patch.object(QMessageBox, "warning") as warning:
            self.assertFalse(browsing.open_with_default_app(None, self.file.with_name("gone.txt")))
            self.assertIn("no longer exists", warning.call_args.args[2])
            error = OSError("no association")
            error.winerror = 1155  # type: ignore[attr-defined]
            with mock.patch.object(browsing, "_startfile", side_effect=error):
                self.assertFalse(browsing.open_with_default_app(None, self.file))
            self.assertIn("no app set up", warning.call_args.args[2])

    def test_path_field_emits_open_requested_on_double_click(self) -> None:
        field = PathField()
        field.setText(str(self.file))
        opened: list[bool] = []
        field.open_requested.connect(lambda: opened.append(True))

        class _Event:
            accepted = False

            def accept(self) -> None:
                self.accepted = True

        event = _Event()
        field.mouseDoubleClickEvent(event)
        self.assertEqual(opened, [True])
        self.assertTrue(event.accepted)


if __name__ == "__main__":
    unittest.main()
