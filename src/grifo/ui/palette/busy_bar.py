"""A tiny progress bar shown above the text cursor while an action replaces the text.

An action shortcut set to "Replace selection" runs without the palette: the bar is the
only sign that something is happening, and it never takes the focus or the mouse.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPaintEvent
from PySide6.QtWidgets import QWidget

from grifo.ui import theme

WIDTH = 44
HEIGHT = 6
MARGIN = 2
GAP = 4  # between the bar and the caret (or the mouse pointer)
SEGMENT = 0.4  # moving part, as a share of the bar
PERIOD_MS = 1100


def logical_point(x: int, y: int) -> QPoint:
    """Turn a Windows screen point (physical pixels) into a Qt point.

    Qt keeps each screen's top-left corner in physical pixels and scales what is inside.

    Args:
        x: Physical x.
        y: Physical y.

    Returns:
        The same point in Qt's coordinates (unchanged when no screen holds it).
    """
    for screen in QGuiApplication.screens():
        area = screen.geometry()
        ratio = screen.devicePixelRatio()
        native = QRect(area.topLeft(), area.size() * ratio)
        if native.contains(x, y):
            left, top = area.left(), area.top()
            return QPoint(left + round((x - left) / ratio), top + round((y - top) / ratio))
    return QPoint(x, y)


def anchor_for(caret: tuple[int, int] | None) -> QPoint:
    """Choose where the bar goes: above the text cursor, else above the mouse pointer.

    Args:
        caret: The text cursor's top-left corner in physical pixels, or `None`.

    Returns:
        The anchor in Qt's coordinates.
    """
    return logical_point(*caret) if caret is not None else QCursor.pos()


def place_above(anchor: QPoint, width: int, height: int, area: QRect) -> QPoint:
    """Choose the bar's position just above the anchor, inside the screen.

    Args:
        anchor: The top of the caret, or the mouse pointer.
        width: Bar window width.
        height: Bar window height.
        area: Available screen area.

    Returns:
        The top-left corner; below the anchor when there is no room above.
    """
    x = anchor.x() - MARGIN
    y = anchor.y() - GAP - height
    if y < area.top():
        y = anchor.y() + GAP * 5
    x = min(max(x, area.left()), area.right() + 1 - width)
    y = min(max(y, area.top()), area.bottom() + 1 - height)
    return QPoint(x, y)


class BusyBar(QWidget):
    """A small floating bar with a segment sliding back and forth.

    Attributes:
        animation: Drives the segment; runs while the bar is shown.
    """

    def __init__(self) -> None:
        """Build the bar, hidden."""
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setObjectName("busyBar")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(WIDTH + 2 * MARGIN, HEIGHT + 2 * MARGIN)
        self._phase = 0.0
        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.setDuration(PERIOD_MS)
        self.animation.setLoopCount(-1)
        self.animation.valueChanged.connect(self._step)

    def show_at(self, anchor: QPoint) -> None:
        """Show the bar just above a point and start moving.

        Args:
            anchor: The top of the caret, or the mouse pointer.
        """
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        self.move(place_above(anchor, self.width(), self.height(), screen.availableGeometry()))
        self.show()
        self.raise_()
        self.animation.start()

    def stop(self) -> None:
        """Hide the bar and free it."""
        self.animation.stop()
        self.hide()
        self.deleteLater()

    def _step(self, value: float) -> None:
        """Move the segment.

        Args:
            value: Animation progress, 0 to 1.
        """
        self._phase = float(value)
        self.update()

    def segment(self) -> tuple[float, float]:
        """Where the moving segment is, as shares of the bar.

        It slides from just outside the left end to just outside the right end.

        Returns:
            (start, end), both clamped to 0..1.
        """
        start = -SEGMENT + self._phase * (1 + SEGMENT)
        return max(start, 0.0), min(start + SEGMENT, 1.0)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        """Draw the track and the moving segment.

        Args:
            event: The paint event.
        """
        tokens = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(MARGIN, MARGIN, WIDTH, HEIGHT)
        radius = HEIGHT / 2
        painter.setPen(QColor(tokens.border))
        painter.setBrush(QColor(tokens.surface))
        painter.drawRoundedRect(track.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        start, end = self.segment()
        if end > start:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tokens.accent))
            part = QRectF(MARGIN + start * WIDTH, MARGIN, (end - start) * WIDTH, HEIGHT)
            painter.drawRoundedRect(part, radius, radius)
        painter.end()
