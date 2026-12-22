"""Colored file-type icons shared by every file and folder listing."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap

from ..core.filekinds import broad_file_type, file_extension

KIND_COLORS: dict[str, str] = {
    "Documents": "#1D4ED8",
    "Spreadsheets": "#166534",
    "Presentations": "#9A3412",
    "Data & Tables": "#0F766E",
    "Images": "#7C3AED",
    "Audio": "#A81B5B",
    "Video": "#B91C1C",
    "Ebooks & Reading": "#92400E",
    "Code & Technical": "#0E6680",
    "Archives & Backups": "#78350F",
    "Fonts": "#4F46E5",
    "Programs & Installers": "#475569",
    "Other Files": "#55605C",
}
UNKNOWN_COLOR = "#55605C"
FOLDER_COLOR = "#E0A800"


def kind_color(path: Path) -> QColor:
    """Color for the broad kind; unrecognized files use the gray default."""
    return QColor(KIND_COLORS.get(broad_file_type(path), UNKNOWN_COLOR))


def _badge(label: str, color: str) -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(QRectF(3, 3, 58, 58), 13, 13)
    painter.setPen(QColor("#FFFFFF"))
    font = QFont("Segoe UI")
    font.setWeight(QFont.Weight.Bold)
    font.setPixelSize(17 if len(label) > 3 else 23)  # pixels, so screen DPI can't clip the badge
    painter.setFont(font)
    painter.drawText(QRectF(3, 3, 58, 58), Qt.AlignmentFlag.AlignCenter, label)
    painter.end()
    return QIcon(pixmap)


@lru_cache(maxsize=256)
def _file_icon(label: str, color: str) -> QIcon:
    return _badge(label, color)


def file_icon(path: Path) -> QIcon:
    """A colored extension badge, or a gray question mark for unrecognized files."""
    kind = broad_file_type(path)
    extension = file_extension(path)
    if kind == "Other Files" or not extension:
        return _file_icon("?", UNKNOWN_COLOR)
    return _file_icon(extension.split(".")[-1][:4].upper(), KIND_COLORS.get(kind, UNKNOWN_COLOR))


@lru_cache(maxsize=1)
def folder_icon() -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(FOLDER_COLOR))
    painter.drawRoundedRect(QRectF(4, 13, 56, 43), 8, 8)
    painter.setBrush(QColor("#F5C518"))
    painter.drawRoundedRect(QRectF(4, 7, 27, 16), 5, 5)
    painter.end()
    return QIcon(pixmap)
