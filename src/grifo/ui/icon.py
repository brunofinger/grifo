"""Grifo's icons: the app icon drawn in code and the action icons (Tabler, MIT).

The `.exe` icon file comes with packaging.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPaintEvent, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from grifo.core.actions import (
    COPY_KEY,
    ICON_NAMES,
    LAST_KEY,
    SPEAK_KEY,
    TRANSLATE_PREFIX,
    Action,
)

ACCENT = "#2f6fdf"
ICON_DIR = Path(__file__).parent / "assets" / "icons"
DEFAULT_ICON = "sparkles"
STAR = "star"
STAR_FILLED = "star-filled"
GRIP = "grip-vertical"
HISTORY = "history"
COPY = "copy"
VOLUME = "volume"
MORE = "dots"
ASK = "message"
# Icons of recognized text, by kind (see core/recognize.py).
RECOGNIZED_ICONS = {
    "link": "link",
    "email": "mail",
    "math": "calculator",
    "duration": "calculator",
    "unit": "ruler",
    "json": "braces",
    "color": "palette",
    "path": "folder",
}
# Drawn by the interface, not offered for actions.
UI_ICONS = frozenset(
    {STAR, STAR_FILLED, GRIP, HISTORY, COPY, VOLUME, MORE, ASK, *RECOGNIZED_ICONS.values()}
)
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
    LAST_KEY: HISTORY,
    COPY_KEY: COPY,
    SPEAK_KEY: VOLUME,
}


def icon_name(action: Action) -> str:
    """Choose the icon for an action.

    Args:
        action: The action.

    Returns:
        The icon file name without `.svg`: the action's own icon when it has a known one,
        otherwise the built-in choice by key ("language" for every translation).
    """
    if action.icon in ICON_NAMES:
        return action.icon
    if action.key.startswith(TRANSLATE_PREFIX):
        return "language"
    return ACTION_ICONS.get(action.key, DEFAULT_ICON)


def available_icons() -> list[str]:
    """List the icons a custom action can use (every icon file but the interface's own).

    Returns:
        Icon names, sorted.
    """
    return sorted(p.stem for p in ICON_DIR.glob("*.svg") if p.stem not in UI_ICONS)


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


class IconView(QWidget):
    """A fixed-size widget that paints one icon pixmap (not a label, so row texts stay labels).

    Attributes:
        pixmap: The icon being shown.
    """

    def __init__(self, size: int):
        """Create an empty icon area.

        Args:
            size: Width and height in device-independent pixels.
        """
        super().__init__(objectName="actionIcon")
        self.setFixedSize(size, size)
        self.pixmap = QPixmap()

    def setPixmap(self, pixmap: QPixmap) -> None:  # noqa: N802 (Qt-style name)
        """Show a new icon.

        Args:
            pixmap: The icon.
        """
        self.pixmap = pixmap
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        """Paint the icon.

        Args:
            event: The paint event.
        """
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self.pixmap)
        painter.end()
