"""The Token Monitor symbol: two remaining-quota meters, Claude orange and Codex blue, on a dark tile.

One drawing serves the window icon at run time and the .ico written at build time (src/windows/packaging/make_icon.py).
src/android/res/drawable/ic_monitor.xml is the same drawing as an Android vector, on the same 48-unit grid.
"""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap

TILE, TRACK, CLAUDE, CODEX = "#191f28", "#3a404b", "#d97553", "#6c89ff"
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def render(size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    scale = size / 48
    # Whole pixels keep the small sizes sharp; large sizes keep the exact proportions.
    at = (lambda v: round(v * scale)) if size <= 32 else (lambda v: v * scale)

    def box(left, top, right, bottom, radius, color):
        p.setBrush(QColor(color))
        rect = QRectF(at(left), at(top), at(right) - at(left), at(bottom) - at(top))
        r = min(radius * scale, rect.height() / 2)
        p.drawRoundedRect(rect, r, r)

    box(2, 2, 46, 46, 10, TILE)
    for top, end, color in ((14, 32, CLAUDE), (27, 24, CODEX)):
        box(10, top, 38, top + 7, 3.5, TRACK)
        box(10, top, end, top + 7, 3.5, color)
    p.end()
    return image


def window_icon() -> QIcon:
    result = QIcon()
    for size in ICO_SIZES:
        result.addPixmap(QPixmap.fromImage(render(size)))
    return result


def write_ico(path: Path) -> None:
    """A Windows .ico with one PNG image per size (Windows Vista and later read PNG entries)."""
    images = []
    for size in ICO_SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        render(size).save(buffer, "PNG")
        images.append((size, bytes(buffer.data())))
    offset = 6 + 16 * len(images)
    entries, data = b"", b""
    for size, png in images:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    path.write_bytes(struct.pack("<HHH", 0, 1, len(images)) + entries + data)
