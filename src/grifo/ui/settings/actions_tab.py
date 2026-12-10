"""The Settings "Actions" tab: every action, with a star to make it a favorite.

Favorites come first, in the order the palette shows them, with buttons to move them up
and down. Stars and moves are saved at once, like Ctrl+D in the palette, so they are not
part of the window's Save and Cancel.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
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
    ARROW_DOWN,
    ARROW_UP,
    STAR,
    STAR_FILLED,
    IconView,
    icon_name,
    icon_pixmap,
)

log = logging.getLogger(__name__)

ICON_SIZE = 18
STAR_SIZE = 18
FAVORITES_TITLE = "Favorites · the palette shows these first, in this order"
OTHERS_TITLE = "All other actions"
NO_FAVORITES = "No favorites: the palette shows every action"
ADD_FAVORITE = "Add to favorites"
REMOVE_FAVORITE = "Remove from favorites"


class ActionItem(QWidget):
    """One action in the tab: star, icon, name, description, "AI" tag and move buttons.

    Attributes:
        key: The action key.
        star: Toggles the favorite.
        favorite: Whether the star is filled.
        icon: Shows the action's icon.
        tag: The "AI" tag, or `None` for local actions.
        up: Moves the favorite one place up (shown only on favorites).
        down: Moves the favorite one place down (shown only on favorites).
    """

    def __init__(self, action: Action, tab: ActionsTab):
        """Create the row.

        Args:
            action: The action shown.
            tab: The tab that handles the star and the move buttons.
        """
        super().__init__(objectName="actionItem")
        self.key = action.key
        self._tab = tab
        self.favorite = False
        self.star = QToolButton(objectName="favoriteToggle")
        self.star.setIconSize(QSize(STAR_SIZE, STAR_SIZE))
        self.star.setCursor(Qt.CursorShape.PointingHandCursor)
        self.star.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.star.clicked.connect(self._toggle)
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
        self.up = self._move_button("moveUp", ARROW_UP, "Move up")
        self.up.clicked.connect(self._move_up)
        self.down = self._move_button("moveDown", ARROW_DOWN, "Move down")
        self.down.clicked.connect(self._move_down)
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
        layout.addWidget(self.up, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.down, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set_favorite(False)

    def _move_button(self, name: str, icon: str, label: str) -> QToolButton:
        """Make an up or down button; it keeps its place when hidden so columns line up.

        Args:
            name: The object name, for the style sheet.
            icon: The arrow icon name.
            label: The tooltip and the name read by screen readers.

        Returns:
            The button.
        """
        tokens = theme.current()
        ratio = self.devicePixelRatioF()
        arrows = QIcon(icon_pixmap(icon, tokens.muted, ICON_SIZE, ratio))
        arrows.addPixmap(icon_pixmap(icon, tokens.border, ICON_SIZE, ratio), QIcon.Mode.Disabled)
        button = QToolButton(objectName=name)
        button.setIcon(arrows)
        button.setIconSize(QSize(ICON_SIZE - 4, ICON_SIZE - 4))
        button.setAccessibleName(label)
        button.setToolTip(label)
        policy = button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        button.setSizePolicy(policy)
        return button

    def set_favorite(self, favorite: bool, first: bool = False, last: bool = False) -> None:
        """Show the row as a favorite (filled gold star, move buttons) or not.

        Args:
            favorite: Whether the action is a favorite.
            first: Whether it is the first favorite (it cannot move up).
            last: Whether it is the last favorite (it cannot move down).
        """
        self.favorite = favorite
        tokens = theme.current()
        name, color = (STAR_FILLED, tokens.favorite) if favorite else (STAR, tokens.muted)
        self.star.setIcon(QIcon(icon_pixmap(name, color, STAR_SIZE, self.devicePixelRatioF())))
        label = REMOVE_FAVORITE if favorite else ADD_FAVORITE
        self.star.setAccessibleName(label)
        self.star.setToolTip(label)
        self.up.setVisible(favorite)
        self.down.setVisible(favorite)
        self.up.setEnabled(favorite and not first)
        self.down.setEnabled(favorite and not last)

    def _toggle(self) -> None:
        """Star or unstar the action."""
        self._tab.toggle(self.key)

    def _move_up(self) -> None:
        """Move the favorite one place up."""
        self._tab.move(self.key, -1)

    def _move_down(self) -> None:
        """Move the favorite one place down."""
        self._tab.move(self.key, 1)


class ActionsTab(QWidget):
    """Lists every action with its star; favorites first, in palette order.

    Rows are kept and reordered rather than rebuilt, so the button that was clicked is
    never deleted while its signal runs, and it keeps the keyboard focus.

    Attributes:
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
        self._body = QWidget()
        self._rows = QVBoxLayout(self._body)
        self._rows.setContentsMargins(6, 4, 6, 6)
        self._rows.setSpacing(0)
        self.favorites_title = QLabel(FAVORITES_TITLE, self._body, objectName="sectionLabel")
        self.no_favorites = QLabel(NO_FAVORITES, self._body, objectName="noFavorites")
        self.others_title = QLabel(OTHERS_TITLE, self._body, objectName="sectionLabel")
        scroll = QScrollArea(objectName="actionsList")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self._body)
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
        """Move a favorite up or down and save at once.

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
                self.items[key].setParent(self._body)
        while self._rows.count():
            self._rows.takeAt(0)
        self._rows.addWidget(self.favorites_title)
        self._rows.addWidget(self.no_favorites)
        self.no_favorites.setVisible(not favorites)
        for i, key in enumerate(favorites):
            self.items[key].set_favorite(True, first=i == 0, last=i == len(favorites) - 1)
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
