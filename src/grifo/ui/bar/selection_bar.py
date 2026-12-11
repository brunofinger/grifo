"""The selection bar: a row of icons just above text the user selected with the mouse.

It never takes the focus, so the selection stays alive in the user's program and a click on
an icon can still copy it.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QEnterEvent, QGuiApplication, QIcon
from PySide6.QtWidgets import QFrame, QHBoxLayout, QToolButton, QVBoxLayout, QWidget

from grifo.core.actions import ASK_KEY, COPY_KEY
from grifo.core.bar import BarItem
from grifo.ui import theme
from grifo.ui.icon import ASK, COPY, MORE, RECOGNIZED_ICONS, icon_name, icon_pixmap
from grifo.ui.palette.busy_bar import place_above

ICON_SIZE = 18
HIDE_MS = 3000  # without the mouse over the bar
LIFT = 10  # how far above the mouse the bar's anchor goes, to clear the selected line
MORE_NAME = "More actions"


def _icon_for(item: BarItem) -> str:
    """Choose the icon of a bar item.

    Args:
        item: The item.

    Returns:
        The icon file name without `.svg`.
    """
    if item.kind:
        return RECOGNIZED_ICONS[item.kind]
    if item.key == ASK_KEY:
        return ASK
    if item.key == COPY_KEY or item.action is None:
        return COPY
    return icon_name(item.action)


class SelectionBar(QWidget):
    """A small floating row of icon buttons that never takes the focus.

    Attributes:
        picked: Emitted with the item's key when its icon is clicked (the bar hides first).
        more: Emitted when **…** is clicked (the bar hides first).
        buttons: The icon buttons, **…** last.
        hide_timer: Hides the bar when the mouse stays away from it.
    """

    picked = Signal(str)
    more = Signal()

    def __init__(self) -> None:
        """Build the bar, hidden."""
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setObjectName("selectionBar")
        self.setWindowTitle("Grifo")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # Qt shows tooltips only in the active window, and the bar never becomes active.
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.buttons: list[QToolButton] = []
        self._card = QFrame(objectName="card")
        self._row = QHBoxLayout(self._card)
        self._row.setContentsMargins(3, 3, 3, 3)
        self._row.setSpacing(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._card)
        self.hide_timer = QTimer(self, singleShot=True, interval=HIDE_MS)
        self.hide_timer.timeout.connect(self.dismiss)

    def show_items(self, items: list[BarItem], anchor: QPoint) -> None:
        """Show these icons just above a point (below it at the top of the screen).

        Args:
            items: The icons, in order; **…** is added after them.
            anchor: Where the selection ended (the mouse), in Qt's coordinates.
        """
        self._set_items(items)
        self.adjustSize()
        lifted = QPoint(anchor.x(), anchor.y() - LIFT)
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        self.move(place_above(lifted, self.width(), self.height(), screen.availableGeometry()))
        self.show()
        self.raise_()
        self.hide_timer.start()

    def _set_items(self, items: list[BarItem]) -> None:
        """Replace the buttons.

        Args:
            items: The icons, in order.
        """
        for button in self.buttons:
            self._row.removeWidget(button)
            button.deleteLater()
        self.buttons = [self._button(_icon_for(i), i.name, i.key, i.text) for i in items]
        self.buttons.append(self._button(MORE, MORE_NAME, None))

    def _button(self, icon: str, name: str, key: str | None, text: str = "") -> QToolButton:
        """Make one icon button and add it to the row.

        Args:
            icon: Icon file name without `.svg`.
            name: Tooltip and accessible name.
            key: The item's key; `None` for **…**.
            text: Shown next to the icon (a result); `""` for an icon only.

        Returns:
            The button.
        """
        button = QToolButton(objectName="barButton")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setAutoRaise(True)
        button.setToolTip(name)
        button.setAccessibleName(name)
        button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        button.setIcon(
            QIcon(icon_pixmap(icon, theme.current().muted, ICON_SIZE, self.devicePixelRatioF()))
        )
        if text:
            button.setText(text)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.clicked.connect(lambda: self._clicked(key))
        self._row.addWidget(button)
        return button

    def _clicked(self, key: str | None) -> None:
        """Hide the bar and say which icon was clicked.

        Args:
            key: The item's key; `None` for **…**.
        """
        self.dismiss()
        if key is None:
            self.more.emit()
        else:
            self.picked.emit(key)

    def contains(self, point: QPoint) -> bool:
        """Tell whether a screen point is on the shown bar.

        Args:
            point: The point, in Qt's coordinates.

        Returns:
            `True` when the bar is shown and the point is on it.
        """
        return self.isVisible() and self.frameGeometry().contains(point)

    def dismiss(self) -> None:
        """Hide the bar (it can be shown again)."""
        self.hide_timer.stop()
        self.hide()

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 (Qt name)
        """Keep the bar while the mouse is over it.

        Args:
            event: The enter event.
        """
        self.hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 (Qt name)
        """Start counting down again when the mouse leaves.

        Args:
            event: The leave event.
        """
        if self.isVisible():
            self.hide_timer.start()
        super().leaveEvent(event)  # type: ignore[arg-type]
