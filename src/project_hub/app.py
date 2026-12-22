"""Application bootstrap."""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from . import __version__
from .ui.main_window import MainWindow
from .ui.theme import app_icon, apply_theme


def create_application(argv: Sequence[str] | None = None) -> QApplication:
    existing = QApplication.instance()
    if isinstance(existing, QApplication):
        return existing
    args = list(argv) if argv is not None else list(sys.argv)
    if not args:
        args = ["LocalKit"]
    app = QApplication(args)
    app.setApplicationName("LocalKit")
    app.setApplicationDisplayName("ToolKits")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("ProjectHub")
    app.setWindowIcon(app_icon())
    apply_theme(app)
    return app


def _learn_machine_in_background() -> None:
    """BIT reads installed apps and folder names at startup (local only, a few seconds)."""
    import threading

    def work() -> None:
        try:
            from .core import jexter_machine

            jexter_machine.learn()
        except Exception:  # a failed scan must never affect the app
            pass

    threading.Thread(target=work, name="jexter-learn", daemon=True).start()


def run(argv: Sequence[str] | None = None, *, smoke_test: bool = False) -> int:
    app = create_application(argv)
    temp: tempfile.TemporaryDirectory[str] | None = None
    notes_db: Path | None = None
    if smoke_test:
        # Keep smoke runs away from the real notes database.
        temp = tempfile.TemporaryDirectory(prefix="projecthub-smoke-")
        notes_db = Path(temp.name) / "notes.db"
    window = MainWindow(notes_db_path=notes_db)
    window.showMaximized()  # always opens maximized
    if not smoke_test:
        _learn_machine_in_background()
        window.start_update_check()
    if smoke_test:
        def exercise() -> None:
            window.open_project("notes")
            app.processEvents()
            window.open_project("files-organizer")
            app.processEvents()
            window.open_project("file-converter")
            app.processEvents()
            window.open_project("archive-manager")
            app.processEvents()
            for tool in ("pdf-tools", "images", "renamer", "duplicates", "passwords"):
                window.open_project(tool)
                app.processEvents()
            window.open_project("cleaner")  # only reads the installed-apps list; nothing is changed
            app.processEvents()
            window.open_project("optimizer")  # only measures; runs nothing
            app.processEvents()
            window.open_project("monitor")  # reads live stats only; timer stops on close
            app.processEvents()
            monitor_page = window._pages.get("monitor")
            if monitor_page is not None:
                assert monitor_page._ram_gauge._detail
            window.open_project("jexter")
            app.processEvents()
            jexter = window._pages.get("jexter")
            if jexter is not None:
                jexter._input.setText("help")
                jexter._submit()
                app.processEvents()
                assert "Things you can say" in jexter._log.toPlainText()
            if temp is not None:
                from PySide6.QtGui import QImage

                from .core.archives import create_archive, extract_archive
                from .core.converter import conversions_for, convert_file

                source = Path(temp.name) / "smoke.png"
                image = QImage(16, 16, QImage.Format.Format_RGB32)
                image.fill(0xFF336699)
                assert image.save(str(source), "PNG")
                for suffix in ("jpg", "webp"):
                    conversion = next(
                        item for item in conversions_for(source) if item.target_suffix == suffix
                    )
                    output = convert_file(source, conversion)
                    assert output.is_file() and output.stat().st_size > 0
                note = Path(temp.name) / "smoke.txt"
                note.write_text("smoke", encoding="utf-8")
                bundle = create_archive([note], Path(temp.name) / "smoke.zip")
                extracted = extract_archive(bundle)
                assert (extracted.destination / "smoke.txt").is_file()
            window.close()
            app.quit()

        QTimer.singleShot(200, exercise)
    try:
        return app.exec()
    finally:
        if temp is not None:
            temp.cleanup()
