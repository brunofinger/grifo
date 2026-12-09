"""Grifo's icons: the app icon drawn in code and the action icons (Tabler, MIT).

The `.exe` icon file comes with packaging.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from grifo.core.actions import TRANSLATE_PREFIX

ACCENT = "#2f6fdf"
ICON_DIR = Path(__file__).parent / "assets" / "icons"
DEFAULT_ICON = "sparkles"
ACTION_ICONS = {
    "ai_fix": "sparkles",
    "ai_translate_all": "world",
    "ai_improve": "wand",
    "ai_formal": "briefcase",
    "ai_casual": "mood-smile",
    "ai_summarize": "list-details",
    "ai_explain": "bulb",
    "uppercase": "letter-case-upper",
    "lowercase": "letter-case-lower",
    "remove_line_breaks": "text-wrap-disabled",
    "web_search": "search",
}


def icon_name(key: str) -> str:
    """Choose the icon for an action.

    Args:
        key: The action key.

    Returns:
        The icon file name without `.svg` ("language" for every translation).
    """
    if key.startswith(TRANSLATE_PREFIX):
        return "language"
    return ACTION_ICONS.get(key, DEFAULT_ICON)


@cache
def _svg(name: str) -> str:
    """Read an icon file once.

    Args:
        name: Icon file name without `.svg`.

    Returns:
        The SVG text.
    """
    return (ICON_DIR / f"{name}.svg").read_text(encoding="utf-8")


def icon_pixmap(name: str, color: str, size: int, ratio: float = 1.0) -> QPixmap:
    """Draw an outline icon in one color.

    Args:
        name: Icon file name without `.svg`.
        color: Stroke color, `#RRGGBB`.
        size: Size in device-independent pixels.
        ratio: Screen device pixel ratio, for sharp icons on scaled screens.

    Returns:
        A transparent pixmap with the icon.
    """
    svg = _svg(name).replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    side = round(size * ratio)
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def app_icon() -> QIcon:
    """Draw the app icon: a white "G" on a rounded blue square.

    Returns:
        The icon, with sizes for the tray and the taskbar.
    """
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(ACCENT))
        painter.setPen(Qt.PenStyle.NoPen)
        radius = size * 0.22
        painter.drawRoundedRect(QRectF(0, 0, size, size), radius, radius)
        font = QFont()
        font.setBold(True)
        font.setPixelSize(int(size * 0.68))
        painter.setFont(font)
        painter.setPen(QColor("white"))
        painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "G")
        painter.end()
        icon.addPixmap(pixmap)
    return icon
