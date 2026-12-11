"""The screen picker: freezes every screen and lets the user drag a box on one of them.

The still images stay in memory only while the picker is open: never saved, never logged.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Sequence
from typing import Protocol

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QCursor,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

from grifo.core.screen import ScreenImage
from grifo.ui import theme

log = logging.getLogger(__name__)

MIN_SIDE = 8  # a smaller box is a click, not a drag
DIM = QColor(0, 0, 0, 110)
BORDER = 2


class Screen(Protocol):
    """What the picker uses of a `QScreen`."""

    def geometry(self) -> QRect:
        """Tell where the screen is.

        Returns:
            Its area in Qt's coordinates.
        """
        ...

    def grabWindow(self, window: int) -> QPixmap:  # noqa: N802 (Qt name)
        """Take a picture.

        Args:
            window: Window id; 0 for the whole screen.

        Returns:
            The picture, in the screen's own pixels.
        """
        ...


def crop(still: QPixmap, box: QRectF, width: int, height: int) -> ScreenImage:
    """Cut a box out of a screen's picture, in the picture's own pixels.

    Args:
        still: The picture of the whole screen.
        box: The box, in the coordinates of the window that shows the picture.
        width: Width of that window.
        height: Height of that window.

    Returns:
        Every pixel the box touches.
    """
    across, down = still.width() / width, still.height() / height
    left, top = math.floor(box.left() * across), math.floor(box.top() * down)
    right, bottom = math.ceil(box.right() * across), math.ceil(box.bottom() * down)
    area = QRect(left, top, right - left, bottom - top).intersected(still.rect())
    image = still.copy(area).toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    return ScreenImage(image.width(), image.height(), bytes(image.constBits()))


class FrozenScreen(QWidget):
    """Covers one screen with its own picture, dimmed except inside the box.

    Attributes:
        still: The picture.
        box: The box being dragged, in this window's coordinates; empty when there is none.
    """

    def __init__(self, area: QRect, still: QPixmap, finish: Callable[[FrozenScreen | None], None]):
        """Build the window, hidden.

        Args:
            area: The screen's area.
            still: The screen's picture.
            finish: Called with this window when a box was drawn, or with `None` to cancel.
        """
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setObjectName("frozenScreen")
        self.setWindowTitle("Grifo")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(area)
        self.still = still
        self.box = QRectF()
        self._start: QPointF | None = None
        self._taken = False
        self._finish = finish

    def stop_drawing(self) -> None:
        """Take no more boxes: one was drawn and its text is being read."""
        self._taken = True
        self.setCursor(Qt.CursorShape.BusyCursor)

    def _drag_to(self, point: QPointF) -> None:
        """Stretch the box from where the drag started.

        Args:
            point: The mouse position; outside this screen, the nearest edge counts.
        """
        if self._start is None:
            return
        x = min(max(point.x(), 0.0), float(self.width()))
        y = min(max(point.y(), 0.0), float(self.height()))
        before = self.box
        self.box = QRectF(self._start, QPointF(x, y)).normalized()
        changed = before.united(self.box).toAlignedRect()
        self.update(changed.adjusted(-BORDER, -BORDER, BORDER, BORDER))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        """Start a box.

        Args:
            event: The mouse event.
        """
        if event.button() == Qt.MouseButton.LeftButton and not self._taken:
            self._start = event.position()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        """Stretch the box.

        Args:
            event: The mouse event.
        """
        self._drag_to(event.position())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        """Take the box, or cancel after a mere click or with the right button.

        The right button cancels when released: closing on the press would send the release
        to the program below, which would open its menu.

        Args:
            event: The mouse event.
        """
        if event.button() == Qt.MouseButton.RightButton:
            self._finish(None)
        elif event.button() == Qt.MouseButton.LeftButton and self._start is not None:
            self._drag_to(event.position())
            self._start = None
            drawn = min(self.box.width(), self.box.height()) >= MIN_SIDE
            self._finish(self if drawn else None)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        """Cancel on Esc.

        Args:
            event: The key event.
        """
        if event.key() == Qt.Key.Key_Escape:
            self._finish(None)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt name)
        """Cancel when the window is closed another way (Alt+F4).

        Args:
            event: The close event.
        """
        event.accept()
        self._finish(None)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        """Draw the picture dimmed, with the box clear and outlined.

        Args:
            event: The paint event.
        """
        painter = QPainter(self)
        painter.setClipRect(event.rect())
        painter.drawPixmap(self.rect(), self.still)
        clear = self.box.toAlignedRect()
        if clear.isEmpty():
            painter.fillRect(self.rect(), DIM)
        else:
            painter.setClipRegion(event.region().subtracted(clear))
            painter.fillRect(self.rect(), DIM)
            painter.setClipRect(event.rect())
            pen = QPen(QColor(theme.current().accent), BORDER)
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            painter.drawRect(clear)
        painter.end()


class ScreenPicker:
    """Lets the user pick a piece of any screen, once.

    Attributes:
        windows: The window over each screen; empty before `start` and once it is over.
    """

    def __init__(
        self,
        picked: Callable[[ScreenImage, QPoint], None],
        cancelled: Callable[[], None],
        screens: Sequence[Screen] | None = None,
    ):
        """Prepare the picker (nothing is shown yet).

        Each callback is called at most once. The picker still has the focus during the
        call, so Grifo may hand it to another window.

        Args:
            picked: Called with the image and the box's top-left corner, in Qt's
                coordinates. The screens stay frozen until `close`, so Grifo keeps the
                focus for its next window: Windows may refuse it once it is lost.
            cancelled: Called after Esc, a right click or a mere click, or when no screen
                could be read; the picker then closes. Esc and a right click still cancel
                after `picked`.
            screens: The screens; defaults to every screen of the computer.
        """
        self.windows: list[FrozenScreen] = []
        self._picked = picked
        self._cancelled = cancelled
        self._screens = screens
        self._taken = False
        self._closed = False

    def start(self) -> None:
        """Take a picture of every screen, then cover them and take the focus.

        Does nothing once cancelled or closed.
        """
        if self._closed:
            return
        screens = self._screens if self._screens is not None else QGuiApplication.screens()
        stills = [(screen.geometry(), screen.grabWindow(0)) for screen in screens]
        self.windows = [
            FrozenScreen(area, still, self._finish) for area, still in stills if not still.isNull()
        ]
        if not self.windows:
            log.warning("No screen could be read")
            self._finish(None)
            return
        for window in self.windows:
            window.show()
            window.raise_()
        mouse = QCursor.pos()
        under = (w for w in self.windows if w.geometry().contains(mouse))
        next(under, self.windows[0]).activateWindow()

    def cancel(self) -> None:
        """Give up, as Esc does (nothing happens once it is over)."""
        self._finish(None)

    def close(self) -> None:
        """Unfreeze the screens: close and delete every window, calling nothing."""
        self._closed = True
        windows, self.windows = self.windows, []
        for window in windows:
            window.close()
            window.deleteLater()

    def _finish(self, window: FrozenScreen | None) -> None:
        """Report a box, or that the user gave up.

        Args:
            window: The window with the box, or `None` when cancelled.
        """
        if self._closed:
            return
        if window is None:
            self._closed = True  # a window closed by `close` reports here too
            try:
                self._cancelled()
            finally:
                self.close()
        elif not self._taken:
            self._taken = True
            for each in self.windows:
                each.stop_drawing()
            image = crop(window.still, window.box, window.width(), window.height())
            self._picked(image, window.mapToGlobal(window.box.topLeft().toPoint()))
