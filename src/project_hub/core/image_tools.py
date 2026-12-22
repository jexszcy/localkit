"""Batch resize, re-compress, and strip metadata from images with Qt's codecs.

Every output is a new file. The pixels are painted onto a blank image before saving, so EXIF
(GPS, camera, dates) and text chunks never travel to the copy.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColorSpace, QImage, QImageReader, QImageWriter, QPainter

from .converter import unused_path

INPUT_SUFFIXES = ("png", "jpg", "jpeg", "bmp", "webp", "tif", "tiff")
OUTPUT_FORMATS = ("keep", "jpg", "png", "webp")


class ImageError(Exception):
    """A user-facing problem with one image."""


def process(source: Path, *, longest_side: int = 0, target: str = "keep", quality: int = 85) -> Path:
    """Write a cleaned copy next to the source. longest_side=0 keeps the size; never upscales."""
    reader = QImageReader(str(source))
    reader.setDecideFormatFromContent(True)
    if reader.supportsAnimation() and reader.imageCount() > 1:
        raise ImageError("Animated images aren't supported: only the first frame would survive.")
    reader.setAutoTransform(True)  # apply the camera's rotation before the EXIF tag is dropped
    image = reader.read()
    if image.isNull():
        raise ImageError(reader.errorString() or "Not a readable image.")
    if image.colorSpace().isValid():
        image.convertToColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    if longest_side and max(image.width(), image.height()) > longest_side:
        image = image.scaled(
            QSize(longest_side, longest_side),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    suffix = source.suffix.lower().lstrip(".") if target == "keep" else target
    opaque = suffix in {"jpg", "jpeg", "bmp"} or not image.hasAlphaChannel()
    clean = QImage(image.size(), QImage.Format.Format_RGB32 if opaque else QImage.Format.Format_ARGB32)
    clean.fill(0xFFFFFFFF if opaque else 0)  # JPG has no transparency: show it as white
    painter = QPainter(clean)
    painter.drawImage(0, 0, image)
    painter.end()

    output = unused_path(source.with_name(f"{source.stem} - clean.{suffix}"))
    writer = QImageWriter(str(output))
    if suffix in {"jpg", "jpeg", "webp"}:
        writer.setQuality(quality)
    if not writer.write(clean):
        output.unlink(missing_ok=True)
        raise ImageError(writer.errorString() or "Couldn't save the image.")
    return output
