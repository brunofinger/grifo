"""A tiny input box at the text cursor: asks for `{ask}` when an action runs by shortcut.

The palette has its own page for actions picked there (`PaletteWindow`); this box keeps a
shortcut run inside the program the user is typing in.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QFrame, QLineEdit, QVBoxLayout, QWidget

from grifo.ui.palette.busy_bar import place_above

WIDTH = 320
PADDING = 6


class AskBox(QWidget):
    """A small floating window with one text field.

    Enter sends the answer once; Esc or losing the focus closes the box without it.

    Attributes:
        field: Where the answer is typed.
    """

    def __init__(self, name: str, answered: Callable[[str], None]):
        """Build the box, hidden.

        Args:
            name: The action name, shown as the field's hint.
            answered: Called once with the answer (trimmed, never blank). The box still
                has the focus during the call, so Grifo may hand it to another window.
        """
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setObjectName("askBox")
        self.setWindowTitle("Grifo")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._answered = answered
        self._done = False
        self.field = QLineEdit(placeholderText=name)
        self.field.returnPressed.connect(self._send)
        card = QFrame(objectName="card")
        inside = QVBoxLayout(card)
        inside.setContentsMargins(PADDING, PADDING, PADDING, PADDING)
        inside.addWidget(self.field)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(card)
        self.setFixedWidth(WIDTH)

    def show_at(self, anchor: QPoint) -> None:
        """Show the box just above a point, inside that screen, with the focus.

        Args:
            anchor: The top of the caret, or the mouse pointer.
        """
        self.adjustSize()
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        self.move(place_above(anchor, self.width(), self.height(), screen.availableGeometry()))
        self.show()
        self.take_focus()

    def take_focus(self) -> None:
        """Bring the box to the front, ready to type."""
        self.raise_()
        self.activateWindow()
        self.field.setFocus()

    def _send(self) -> None:
        """Hand over the answer and close (Enter); a blank answer does nothing.

        The box closes only after the call: Windows lets a program choose the next focused
        window while it has the focus itself.
        """
        answer = self.field.text().strip()
        if not answer or self._done:
            return
        self._done = True
        try:
            self._answered(answer)
        finally:
            self.close()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        """Close on Esc.

        Args:
            event: The key event.
        """
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def event(self, event: QEvent) -> bool:
        """Close when the box loses the focus (while answering, `_send` closes it).

        Args:
            event: The event.

        Returns:
            Whether the event was handled.
        """
        if event.type() == QEvent.Type.WindowDeactivate and not self._done:
            self.close()
        return super().event(event)
