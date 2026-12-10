"""The Settings "Actions" tab: every action, with a star to make it a favorite.

Favorites come first, in the order the palette shows them, and are reordered by
dragging. Stars and new orders are saved at once, like Ctrl+D in the palette, so they are not
part of the window's Save and Cancel.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QIcon, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from grifo.core.actions import Action, Kind
from grifo.ui import theme
from grifo.ui.icon import (
    GRIP,
    STAR,
    STAR_FILLED,
    IconView,
    icon_name,
    icon_pixmap,
)

log = logging.getLogger(__name__)

ICON_SIZE = 18
STAR_SIZE = 18
FAVORITES_TITLE = "Favorites · the palette shows these first; drag to change the order"
OTHERS_TITLE = "All other actions"
NO_FAVORITES = "No favorites: the palette shows every action"
ADD_FAVORITE = "Add to favorites"
REMOVE_FAVORITE = "Remove from favorites"
DRAG_HINT = "Drag to reorder"


class ActionItem(QWidget):
    """One action in the tab: star, icon, name, description, "AI" tag and drag grip.

    A favorite is reordered by pressing anywhere on it (but the star) and dragging, or
    with Alt+Up and Alt+Down while its star has the focus.

    Attributes:
        key: The action key.
        star: Toggles the favorite.
        favorite: Whether the star is filled.
        icon: Shows the action's icon.
        tag: The "AI" tag, or `None` for local actions.
        grip: The drag handle, shown only on favorites.
    """

    def __init__(self, action: Action, tab: ActionsTab):
        """Create the row.

        Args:
            action: The action shown.
            tab: The tab that handles the star and the dragging.
        """
        super().__init__(objectName="actionItem")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.key = action.key
        self._tab = tab
        self.favorite = False
        self.star = QToolButton(objectName="favoriteToggle")
        self.star.setIconSize(QSize(STAR_SIZE, STAR_SIZE))
        self.star.setCursor(Qt.CursorShape.PointingHandCursor)
        self.star.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.star.clicked.connect(self._toggle)
        self.star.installEventFilter(self)
        self.icon = IconView(ICON_SIZE)
        self.icon.setPixmap(
            icon_pixmap(
                action.icon or icon_name(action.key),
                theme.current().muted,
                ICON_SIZE,
                self.devicePixelRatioF(),
            )
        )
        name = QLabel(action.name, objectName="actionName")
        description = QLabel(action.description, objectName="actionDescription")
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(name)
        texts.addWidget(description)
        self.grip = IconView(ICON_SIZE)
        self.grip.setPixmap(
            icon_pixmap(GRIP, theme.current().muted, ICON_SIZE, self.devicePixelRatioF())
        )
        self.grip.setToolTip(DRAG_HINT)
        policy = self.grip.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # rows keep their columns lined up
        self.grip.setSizePolicy(policy)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(10)
        layout.addWidget(self.star, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(texts, 1)
        self.tag: QLabel | None = None
        if action.kind == Kind.AI:
            self.tag = QLabel("AI", objectName="aiTag")
            layout.addWidget(self.tag, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.grip, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set_favorite(False)

    def set_favorite(self, favorite: bool) -> None:
        """Show the row as a favorite (filled gold star, drag grip) or not.

        Args:
            favorite: Whether the action is a favorite.
        """
        self.favorite = favorite
        tokens = theme.current()
        name, color = (STAR_FILLED, tokens.favorite) if favorite else (STAR, tokens.muted)
        self.star.setIcon(QIcon(icon_pixmap(name, color, STAR_SIZE, self.devicePixelRatioF())))
        label = REMOVE_FAVORITE if favorite else ADD_FAVORITE
        self.star.setAccessibleName(label)
        self.star.setToolTip(label if not favorite else f"{label} (Alt+Up/Down to move)")
        self.grip.setVisible(favorite)
        if favorite:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()

    def set_dragging(self, dragging: bool) -> None:
        """Highlight the row while it is being dragged.

        Args:
            dragging: Whether it is being dragged.
        """
        self.setProperty("dragging", dragging)
        self.style().unpolish(self)
        self.style().polish(self)
        closed = Qt.CursorShape.ClosedHandCursor  # only favorites are dragged
        self.setCursor(closed if dragging else Qt.CursorShape.OpenHandCursor)

    def _toggle(self) -> None:
        """Star or unstar the action."""
        self._tab.toggle(self.key)

    def _y_in_list(self, event: QMouseEvent) -> int:
        """Turn a mouse position into a height in the list.

        Args:
            event: The mouse event.

        Returns:
            The y coordinate in the list body.
        """
        return self.mapTo(self._tab.body, event.position().toPoint()).y()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        """Start a possible drag of a favorite with the left button.

        Args:
            event: The mouse event.
        """
        if self.favorite and event.button() == Qt.MouseButton.LeftButton:
            self._tab.press(self.key, self._y_in_list(event))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        """Drag the pressed favorite to where the mouse is.

        Args:
            event: The mouse event.
        """
        self._tab.drag_to(self._y_in_list(event))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        """Drop the dragged favorite and save the new order.

        Args:
            event: The mouse event.
        """
        self._tab.release()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        """Move a favorite with Alt+Up and Alt+Down on its star (the keyboard way to reorder).

        The star is a button, and buttons use the arrow keys themselves, so the keys are
        caught before it sees them.

        Args:
            watched: The star.
            event: The event.

        Returns:
            Whether the key was used for a move.
        """
        if event.type() != QEvent.Type.KeyPress or not self.favorite:
            return False
        offsets = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}
        alt = event.modifiers() & Qt.KeyboardModifier.AltModifier
        if not alt or event.key() not in offsets:
            return False
        self._tab.move(self.key, offsets[event.key()])
        self.star.setFocus()
        return True


class ActionsTab(QWidget):
    """Lists every action with its star; favorites first, in palette order.

    Rows are kept and reordered rather than rebuilt, so the button that was clicked is
    never deleted while its signal runs, and it keeps the keyboard focus. While a favorite
    is dragged the rows move live under the mouse; the order is saved on release.

    Attributes:
        body: The widget inside the scroll area that holds the rows.
        items: The row of each action shown, by key.
        favorites_title: The "Favorites" heading.
        no_favorites: Shown instead of favorites when there are none.
        others_title: The "All other actions" heading.
    """

    def __init__(
        self,
        actions: Callable[[], list[Action]],
        load_favorites: Callable[[], list[str]],
        save_favorites: Callable[[list[str]], None],
        parent: QWidget | None = None,
    ):
        """Create the tab and show the current actions.

        Args:
            actions: Every action, as the window currently has them (unsaved languages
                included).
            load_favorites: Reads the saved favorites.
            save_favorites: Saves a new favorite list at once; may raise `OSError`.
            parent: The parent widget.
        """
        super().__init__(parent)
        self._actions = actions
        self._load_favorites = load_favorites
        self._save_favorites = save_favorites
        self._favorites: list[str] = []
        self.items: dict[str, ActionItem] = {}
        self._pressed: str | None = None
        self._press_y = 0
        self._dragging = False
        self.body = QWidget()
        self._rows = QVBoxLayout(self.body)
        self._rows.setContentsMargins(6, 4, 6, 6)
        self._rows.setSpacing(0)
        self.favorites_title = QLabel(FAVORITES_TITLE, self.body, objectName="sectionLabel")
        self.no_favorites = QLabel(NO_FAVORITES, self.body, objectName="noFavorites")
        self.others_title = QLabel(OTHERS_TITLE, self.body, objectName="sectionLabel")
        scroll = QScrollArea(objectName="actionsList")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.body)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(scroll)
        self.refresh()

    def favorites(self) -> list[str]:
        """Return the favorites shown, in palette order.

        Returns:
            Action keys.
        """
        return list(self._favorites)

    def refresh(self) -> None:
        """Reload the actions and the saved favorites, and lay the rows out again."""
        self._favorites = list(self._load_favorites())
        self._lay_out()

    def toggle(self, key: str) -> None:
        """Star or unstar an action and save at once.

        Args:
            key: The action key.
        """
        favorites = list(self._favorites)
        if key in favorites:
            favorites.remove(key)
        else:
            favorites.append(key)
        self._store(favorites)

    def move(self, key: str, offset: int) -> None:
        """Move a favorite one place up or down (Alt+Up/Down) and save at once.

        Args:
            key: The action key.
            offset: `-1` for up, `1` for down; a move past either end does nothing.
        """
        favorites = list(self._favorites)
        at = favorites.index(key)
        to = at + offset
        if not 0 <= to < len(favorites):
            return
        favorites[at], favorites[to] = favorites[to], favorites[at]
        self._store(favorites)

    def press(self, key: str, y: int) -> None:
        """Remember a press on a favorite; it becomes a drag once the mouse moves enough.

        Args:
            key: The favorite pressed.
            y: Where, in the list body.
        """
        self._pressed, self._press_y, self._dragging = key, y, False

    def drag_to(self, y: int) -> None:
        """Move the pressed favorite to the place under the mouse (not saved yet).

        Args:
            y: The mouse height in the list body.
        """
        if self._pressed is None:
            return
        if not self._dragging:
            if abs(y - self._press_y) < QApplication.startDragDistance():
                return
            self._dragging = True
            self.items[self._pressed].set_dragging(True)
        others = [key for key in self._shown_favorites() if key != self._pressed]
        at = sum(1 for key in others if self._center(key) < y)
        order = [*others[:at], self._pressed, *others[at:]]
        if order != self._shown_favorites():
            self._favorites = order
            self._lay_out()
            self.body.layout().activate()  # place the rows now, for the next move

    def release(self) -> None:
        """End a drag: save the new order, or do nothing when it did not change."""
        key, dragging = self._pressed, self._dragging
        self._pressed, self._dragging = None, False
        if key is None or not dragging:
            return
        self.items[key].set_dragging(False)
        if self._favorites != list(self._load_favorites()):
            self._store(list(self._favorites))

    def _shown_favorites(self) -> list[str]:
        """List the favorites that have a row, in the order shown.

        Returns:
            Action keys.
        """
        return [key for key in self._favorites if key in self.items]

    def _center(self, key: str) -> int:
        """Find the vertical middle of a row in the list body.

        Args:
            key: The action key.

        Returns:
            The y coordinate.
        """
        return self.items[key].geometry().center().y()

    def _store(self, favorites: list[str]) -> None:
        """Save a new favorite list, then show what is saved.

        Args:
            favorites: The new list.
        """
        try:
            self._save_favorites(favorites)
        except OSError as exc:
            log.error("Could not save the favorites: %s", type(exc).__name__)
        self.refresh()

    def _lay_out(self) -> None:
        """Put favorites first (in order), then the other actions, reusing the rows."""
        actions = {a.key: a for a in self._actions()}
        favorites = [key for key in self._favorites if key in actions]
        others = [key for key in actions if key not in favorites]
        for key in list(self.items):
            if key not in actions:
                gone = self.items.pop(key)
                gone.hide()
                gone.deleteLater()
        for key, action in actions.items():
            if key not in self.items:
                self.items[key] = ActionItem(action, self)
                self.items[key].setParent(self.body)
        while self._rows.count():
            self._rows.takeAt(0)
        self._rows.addWidget(self.favorites_title)
        self._rows.addWidget(self.no_favorites)
        self.no_favorites.setVisible(not favorites)
        for key in favorites:
            self.items[key].set_favorite(True)
            self._add_row(self.items[key])
        self._rows.addWidget(self.others_title)
        self.others_title.setVisible(bool(others))
        for key in others:
            self.items[key].set_favorite(False)
            self._add_row(self.items[key])
        self._rows.addStretch(1)

    def _add_row(self, item: ActionItem) -> None:
        """Put a row at the end of the list and show it.

        A row made after the tab is on screen starts hidden, so it is shown explicitly.

        Args:
            item: The row.
        """
        self._rows.addWidget(item)
        item.show()
