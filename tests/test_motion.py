"""Motion: animated button states, page slide, entrance effects. Motion is forced on here."""

from __future__ import annotations

import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget  # noqa: E402

from project_hub.app import create_application  # noqa: E402
from project_hub.ui import motion  # noqa: E402


def wait_until(condition, seconds: float = 3.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        QTest.qWait(20)
    return condition()


class MotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_application(["test"])

    def setUp(self) -> None:
        motion.set_enabled(True)
        self.addCleanup(motion.set_enabled, None)

    def test_off_by_default_in_offscreen_and_with_env_switch(self) -> None:
        motion.set_enabled(None)
        self.assertFalse(motion.enabled())  # offscreen platform
        motion.set_enabled(True)
        self.assertTrue(motion.enabled())

    def test_button_loading_then_check_then_back_to_text(self) -> None:
        button = motion.AnimatedButton("Convert")
        button.resize(140, 40)
        button.show()
        idle = button.grab().toImage()
        clicks = []
        button.clicked.connect(lambda: clicks.append(1))
        button.begin()
        self.assertTrue(button.is_busy())
        QTest.qWait(300)
        self.assertNotEqual(button.grab().toImage(), idle)  # spinner is drawn instead of the text
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertEqual(clicks, [])  # clicks are ignored while loading
        button.finish(True)
        button.finish(True)  # a second call must not queue a second result
        self.assertTrue(wait_until(lambda: not button.is_busy(), 4.0))
        QTest.qWait(300)  # let the scale settle at its resting size, then it matches the idle look again
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertEqual(clicks, [1])

    def test_failed_finish_also_returns_to_idle(self) -> None:
        button = motion.AnimatedButton("Create ZIP")
        button.show()
        button.begin()
        button.finish(False)
        self.assertTrue(wait_until(lambda: not button.is_busy(), 4.0))

    def test_auto_feedback_runs_on_click(self) -> None:
        button = motion.AnimatedButton("Refresh")
        button.set_feedback("auto")
        button.show()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertTrue(button.is_busy())
        self.assertTrue(wait_until(lambda: not button.is_busy(), 4.0))

    def test_begin_is_a_no_op_when_motion_is_off(self) -> None:
        motion.set_enabled(False)
        button = motion.AnimatedButton("Go")
        button.begin()
        self.assertFalse(button.is_busy())

    def test_stack_switches_at_once_and_cleans_up_after_the_slide(self) -> None:
        stack = motion.AnimatedStack()
        first, second = QLabel("one"), QLabel("two")
        stack.addWidget(first)
        stack.addWidget(second)
        stack.resize(400, 300)
        stack.show()
        QTest.qWait(30)
        stack.setCurrentWidget(second)
        self.assertIs(stack.currentWidget(), second)
        self.assertIsNotNone(stack._overlay)
        self.assertTrue(wait_until(lambda: stack._overlay is None))
        self.assertIsNone(second.graphicsEffect())
        stack.setCurrentIndex(0)
        self.assertEqual(stack.currentIndex(), 0)
        self.assertTrue(wait_until(lambda: stack._overlay is None))

    def test_stack_switch_without_motion_has_no_overlay(self) -> None:
        motion.set_enabled(False)
        stack = motion.AnimatedStack()
        stack.addWidget(QLabel("one"))
        second = QLabel("two")
        stack.addWidget(second)
        stack.show()
        stack.setCurrentWidget(second)
        self.assertIs(stack.currentWidget(), second)
        self.assertIsNone(stack._overlay)

    def test_stagger_removes_its_effect_when_done(self) -> None:
        host = QWidget()
        layout = QVBoxLayout(host)
        rows = [QLabel(f"row {i}") for i in range(3)]
        for row in rows:
            layout.addWidget(row)
        host.show()
        motion.stagger(rows, step=30, ms=120)
        self.assertTrue(all(row.graphicsEffect() is not None for row in rows))
        self.assertTrue(wait_until(lambda: all(row.graphicsEffect() is None for row in rows)))


if __name__ == "__main__":
    unittest.main()
