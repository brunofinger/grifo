"""Fake screens and simulated drags for the tests that use the screen picker."""

from PySide6.QtCore import QEvent, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPixmap
from PySide6.QtWidgets import QApplication


def picture(width, height, ratio=1.0):
    """Every pixel tells where it is: red = x, green = y (both modulo 256)."""
    image = QImage(width, height, QImage.Format.Format_RGB32)
    for y in range(height):
        for x in range(width):
            image.setPixel(x, y, QColor(x % 256, y % 256, 7).rgb())
    still = QPixmap.fromImage(image)
    still.setDevicePixelRatio(ratio)
    return still


class FakeScreen:
    """A screen at a position, with its own scaling; records when it is grabbed."""

    def __init__(self, x=0, y=0, width=200, height=150, ratio=1.0, still=None):
        self.area = QRect(x, y, width, height)
        if still is None:
            still = picture(round(width * ratio), round(height * ratio), ratio)
        self.still = still
        self.windows_when_grabbed = None

    def geometry(self):
        return self.area

    def grabWindow(self, window):
        assert window == 0
        self.windows_when_grabbed = [
            w for w in QApplication.topLevelWidgets() if w.objectName() == "frozenScreen"
        ]
        return self.still


def mouse(window, kind, point, button=Qt.MouseButton.LeftButton):
    moving = kind == QEvent.Type.MouseMove
    at = QPointF(*point)
    held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
    event = QMouseEvent(
        kind,
        at,
        QPointF(window.mapToGlobal(at)),
        Qt.MouseButton.NoButton if moving else button,
        held,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(window, event)


def drag(window, begin, end):
    mouse(window, QEvent.Type.MouseButtonPress, begin)
    mouse(window, QEvent.Type.MouseMove, end)
    mouse(window, QEvent.Type.MouseButtonRelease, end)
