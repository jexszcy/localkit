"""Password Generator page. Nothing is saved; the clipboard is cleared again after a minute."""

from __future__ import annotations

from PySide6.QtCore import QMimeData, Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLineEdit, QWidget

from ..core import passwords
from .tool_page import ToolPage, button
from .widgets import label

_CLEAR_AFTER_MS = 60_000
# Asks Windows clipboard history and cloud clipboard to leave the copied text out.
_NO_HISTORY = 'application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"'


class PasswordsPage(ToolPage):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            "Password Generator",
            "passwords.png",
            "Random passwords made on this PC with the operating system's secure random source. "
            "They are not saved anywhere: copy the one you want into your password manager.",
            parent,
        )
        self._copied = ""

        options = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.setAccessibleName("Kind")
        self.kind.addItem("Random characters", "password")
        self.kind.addItem("Pronounceable words", "words")
        options.addWidget(self.kind)
        self.length = QComboBox()
        self.length.setAccessibleName("Length")
        options.addWidget(self.length)
        self.sets: dict[str, QCheckBox] = {}
        for key, text in (("lower", "a-z"), ("upper", "A-Z"), ("digits", "0-9"), ("symbols", "!@#")):
            box = QCheckBox(text)
            box.setChecked(True)
            box.toggled.connect(self.generate)
            options.addWidget(box)
            self.sets[key] = box
        self.easy = QCheckBox("Skip look-alikes (l, 1, O, 0)")
        self.easy.toggled.connect(self.generate)
        options.addWidget(self.easy)
        options.addStretch(1)
        self.body.addLayout(options)

        self.result = QLineEdit()
        self.result.setReadOnly(True)
        self.result.setAccessibleName("Generated password")
        font = QFont("Consolas")
        font.setPixelSize(22)
        self.result.setStyleSheet("font-family: Consolas; font-size: 22px; padding: 14px;")
        self.result.setFont(font)
        self.result.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(self.result)
        self.strength = label("", "hint")
        self.body.addWidget(self.strength)
        self.body.addStretch(1)

        self.again_btn = button("New password", self.generate, role="")
        self.copy_btn = button("Copy", self.copy, role="primary")
        self.finish_layout(self.again_btn, self.copy_btn)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.length.currentIndexChanged.connect(self.generate)
        self._kind_changed()

    def _kind_changed(self, *_args: object) -> None:
        words = self.kind.currentData() == "words"
        self.length.blockSignals(True)
        self.length.clear()
        choices, unit, default = ((4, 5, 6, 7, 8), "words", 6) if words else ((12, 16, 20, 24, 32, 48), "characters", 20)
        for value in choices:
            self.length.addItem(f"{value} {unit}", value)
        self.length.setCurrentIndex(choices.index(default))
        self.length.blockSignals(False)
        for widget in (*self.sets.values(), self.easy):
            widget.setVisible(not words)
        self.generate()

    def generate(self, *_args: object) -> None:
        size = self.length.currentData()
        chosen = tuple(key for key, box in self.sets.items() if box.isChecked())
        easy = self.easy.isChecked()
        try:
            if self.kind.currentData() == "words":
                value, bits = passwords.passphrase(size), passwords.passphrase_bits(size)
            else:
                value, bits = passwords.password(size, chosen, easy), passwords.password_bits(size, chosen, easy)
        except ValueError as exc:
            self.result.clear()
            self.strength.setText("")
            self.copy_btn.setEnabled(False)
            self.set_status(str(exc), "error")
            return
        self.result.setText(value)
        self.result.setCursorPosition(0)
        self.strength.setText(f"Strength: {passwords.strength(bits)} (about {bits:.0f} bits)")
        self.copy_btn.setEnabled(True)
        self.set_status("")

    def copy(self) -> None:
        self._copied = self.result.text()
        data = QMimeData()
        data.setText(self._copied)
        data.setData(_NO_HISTORY, b"1")
        QGuiApplication.clipboard().setMimeData(data)
        QTimer.singleShot(_CLEAR_AFTER_MS, self, self.clear_clipboard)
        self.set_status("Copied. The clipboard is cleared in one minute.", "success")

    def clear_clipboard(self) -> None:
        """Only if it still holds what this page put there."""
        clipboard = QGuiApplication.clipboard()
        if self._copied and clipboard.text() == self._copied:
            clipboard.clear()
        self._copied = ""

    def shutdown(self) -> None:
        self.clear_clipboard()
        super().shutdown()
