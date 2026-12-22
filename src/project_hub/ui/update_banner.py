"""Home page banner for the optional in-app update (see core/updater.py)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from .. import __version__
from ..core import updater
from .theme import asset_pixmap
from .widgets import label, set_status
from .motion import AnimatedButton, slide_in


class _Signals(QObject):
    found = Signal(object)
    progress = Signal(int)
    downloaded = Signal(object)
    failed = Signal(str)


class _CheckTask(QRunnable):
    def __init__(self, signals: _Signals) -> None:
        super().__init__()
        self.signals = signals

    def run(self) -> None:
        info = updater.check_latest()
        if info is not None:
            self.signals.found.emit(info)


class _DownloadTask(QRunnable):
    def __init__(self, info: updater.UpdateInfo, signals: _Signals) -> None:
        super().__init__()
        self._info = info
        self.signals = signals

    def run(self) -> None:
        try:
            path = updater.download_update(
                self._info,
                progress=lambda got, total: self.signals.progress.emit(int(got * 100 / max(total, 1))),
            )
        except Exception as exc:  # worker boundary: report instead of crashing the app
            self.signals.failed.emit(str(exc) or "The update download failed.")
        else:
            self.signals.downloaded.emit(path)


def highlights(notes: str, limit: int = 3) -> str:
    """The first few bullet points of the release notes, as plain lines."""
    points = [line.strip()[2:].strip() for line in notes.splitlines() if line.strip().startswith(("- ", "* "))]
    return "\n".join(f"\u2022  {point}" for point in points[:limit])


class UpdateBanner(QWidget):
    """Hidden until a newer verified release exists. Shown only after a successful online check."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._info: updater.UpdateInfo | None = None
        self._signals = _Signals()
        self._signals.found.connect(self.show_update)
        self._signals.progress.connect(self._on_progress)
        self._signals.downloaded.connect(self._on_downloaded)
        self._signals.failed.connect(self._on_failed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 20, 28, 0)
        self._panel = QFrame()
        self._panel.setObjectName("updatePrompt")
        self._panel.setMaximumWidth(960)
        centre = QHBoxLayout()
        centre.addStretch(1)
        centre.addWidget(self._panel, 1000)
        centre.addStretch(1)
        outer.addLayout(centre)

        row = QHBoxLayout(self._panel)
        row.setContentsMargins(18, 16, 16, 16)
        row.setSpacing(16)
        icon = QLabel()
        icon.setFixedSize(44, 44)
        icon.setPixmap(
            asset_pixmap("app.png").scaled(
                44, 44, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)

        column = QVBoxLayout()
        column.setSpacing(4)
        self._title = label("", "panelTitle", wrap=True)
        self._text = label("", "updateText", wrap=True)
        self._notes = label("", "updateText", wrap=True)
        self._notes.setTextFormat(Qt.TextFormat.PlainText)  # comes from GitHub: never render it
        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setAccessibleName("Download progress")
        self._bar.hide()
        column.addWidget(self._title)
        column.addWidget(self._text)
        column.addWidget(self._notes)
        column.addSpacing(2)
        column.addWidget(self._bar)
        row.addLayout(column, 1)

        self.later_button = AnimatedButton("Later")
        self.later_button.setProperty("role", "ghost")
        self.later_button.clicked.connect(self.hide)
        row.addWidget(self.later_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.update_button = AnimatedButton("Update and restart")
        self.update_button.setProperty("role", "primary")
        self.update_button.setToolTip("Download the new version, verify it, replace this exe, and restart ToolKits")
        self.update_button.clicked.connect(self._start_download)
        row.addWidget(self.update_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.hide()

    def check(self) -> None:
        QThreadPool.globalInstance().start(_CheckTask(self._signals))

    def show_update(self, info: updater.UpdateInfo) -> None:
        self._info = info
        self._bar.hide()
        self.update_button.setVisible(updater.can_self_update())
        self.update_button.setEnabled(True)
        self.later_button.setEnabled(True)
        self._title.setText(f"ToolKits {info.version} is ready")
        how = (
            "Updating checks the download, then restarts the app."
            if updater.can_self_update()
            else "Download it from the GitHub releases page."
        )
        set_status(self._text, f"You have {__version__}. {how}", "updateText")
        points = highlights(info.notes)
        self._notes.setText(points)
        self._notes.setVisible(bool(points))
        self.show()
        slide_in(self, 0, -14)

    def _start_download(self) -> None:
        if self._info is None:
            return
        self.update_button.begin()
        self.update_button.setEnabled(False)
        self.later_button.setEnabled(False)
        self._bar.setValue(0)
        self._bar.show()
        self._notes.hide()
        set_status(self._text, f"Downloading ToolKits {self._info.version}…", "updateText")
        QThreadPool.globalInstance().start(_DownloadTask(self._info, self._signals))

    def _on_progress(self, percent: int) -> None:
        self._bar.setValue(percent)

    def _on_downloaded(self, path: object) -> None:
        try:
            updater.install(Path(str(path)))
        except OSError as exc:
            updater.cleanup_leftovers()
            self._on_failed(f"Couldn't replace the exe ({exc}). Move LocalKit.exe out of a protected folder and retry.")
            return
        set_status(self._text, "Updated. Restarting ToolKits…", "success")
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(updater.relaunch)  # start the new exe after this one shuts down
            app.closeAllWindows()
            app.quit()

    def _on_failed(self, message: str) -> None:
        self.update_button.finish(False)
        self._bar.hide()
        self.later_button.setEnabled(True)
        self.update_button.setEnabled(True)
        set_status(self._text, message, "error")
