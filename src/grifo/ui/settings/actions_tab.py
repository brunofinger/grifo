"""The Settings "Actions" tab: every action, with a star to make it a favorite.

Favorites come first, in the order the palette shows them, and are reordered by
dragging. Custom actions are created with New action or New link and have Edit and Delete. Stars,
orders and custom actions are saved at once, like Ctrl+D in the palette, so they are not
part of the window's Save and Cancel.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QIcon, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from grifo.core.actions import (
    ASK_KEY,
    COPY_KEY,
    CUSTOM_PREFIX,
    Action,
    ActionError,
    CustomAction,
    Kind,
)
from grifo.core.bar import MAX_BAR, toggle_bar
from grifo.core.shortcuts import ActionHotkey
from grifo.ui import theme
from grifo.ui.icon import (
    GRIP,
    STAR,
    STAR_FILLED,
    IconView,
    icon_name,
    icon_pixmap,
)
from grifo.ui.settings.action_dialog import ActionFields, ask_for_action
from grifo.ui.settings.options_dialog import ActionOptions, ModelList, ask_for_options

log = logging.getLogger(__name__)

ICON_SIZE = 18
STAR_SIZE = 18
FAVORITES_TITLE = "Favorites · the palette shows these first; drag to change the order"
OTHERS_TITLE = "All other actions"
NO_FAVORITES = "No favorites: the palette shows every action"
ADD_FAVORITE = "Add to favorites"
REMOVE_FAVORITE = "Remove from favorites"
DRAG_HINT = "Drag to reorder"
DELETE_QUESTION = "Delete “{name}”?"
CLICK_HELP = "Click an action to choose its model, global shortcut and what happens next."
OPTIONS_TIP = "Click for options: model, global shortcut and what happens next"
MODEL_TIP = "Model this action uses"
OPEN_KEYS = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)

# `(action or None, parent, link=False) -> fields`; `link` asks for a new link action.
AskFields = Callable[..., ActionFields | None]
# `(action name, current options, shortcut check, parent, **dialog options) -> answer`.
AskOptions = Callable[..., ActionOptions | None]
ConfirmDelete = Callable[[str, QWidget], bool]


def _chatgpt() -> str:
    """Name the default provider, for a tab built without one.

    Returns:
        `chatgpt`.
    """
    return "chatgpt"


def _nothing() -> None:
    """Do nothing (the default reaction to a shortcut change)."""


class ShortcutRules(Protocol):
    """Checks shortcut texts (the settings service)."""

    def valid_hotkey(self, text: str) -> bool:
        """Tell whether Grifo can register a shortcut text.

        Args:
            text: E.g. `ctrl+shift+k`.

        Returns:
            Whether it is valid.
        """


class CustomActionStore(Protocol):
    """Saves custom actions at once (the settings service)."""

    def custom_actions(self) -> list[CustomAction]:
        """List the saved custom actions.

        Returns:
            The custom actions.
        """

    def add_custom_action(
        self, name: str, description: str, instructions: str, icon: str, url: str = ""
    ) -> CustomAction:
        """Create and save a custom action.

        Args:
            name: Name.
            description: Description.
            instructions: Instruction.
            icon: Icon name.
            url: The link of a link action; `""` for an AI action.

        Returns:
            The new action.
        """

    def update_custom_action(
        self,
        action_id: str,
        name: str,
        description: str,
        instructions: str,
        icon: str,
        url: str = "",
    ) -> CustomAction:
        """Change and save a custom action.

        Args:
            action_id: Its id.
            name: Name.
            description: Description.
            instructions: Instruction.
            icon: Icon name.
            url: The link of a link action; `""` for an AI action.

        Returns:
            The changed action.
        """

    def delete_custom_action(self, action_id: str) -> None:
        """Delete a custom action with its star and shortcut.

        Args:
            action_id: Its id.
        """


class ActionItem(QWidget):
    """One action in the tab: star, icon, name, description and drag grip.

    Clicking the row (or Enter/Space while it has the focus) opens its Options dialog
    (model, shortcut, Then), when the tab has shortcut rules. A favorite is reordered by
    pressing anywhere on it (but the star) and dragging, or with Alt+Up and Alt+Down while
    its star has the focus; a press that does not move is a click.

    Attributes:
        key: The action key.
        star: Toggles the favorite.
        favorite: Whether the star is filled.
        icon: Shows the action's icon.
        grip: The drag handle, shown only on favorites.
        action: The action shown (a changed action gets a new row).
        edit_button: Opens the editor, on custom actions only (else `None`).
        delete_button: Deletes the action, on custom actions only (else `None`).
        model_label: Shows the action's own model, when it has one.
        problem: Says, under the row, why its shortcut cannot be saved.
    """

    def __init__(self, action: Action, tab: ActionsTab, editable: bool = False):
        """Create the row.

        Args:
            action: The action shown.
            tab: The tab that handles the star, the dragging and the edit buttons.
            editable: Whether to show Edit and Delete (custom actions).
        """
        super().__init__(objectName="actionItem")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.action = action
        self.key = action.key
        self._tab = tab
        self._clickable = tab.shortcuts_enabled
        self._pressed = False  # a left press started on this row
        self.favorite = False
        if self._clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            self.setToolTip(OPTIONS_TIP)
            self.setAccessibleName(f"{action.name} options")
        self.setProperty("clickable", self._clickable)  # hover highlight in the theme
        self.star = QToolButton(objectName="favoriteToggle")
        self.star.setIconSize(QSize(STAR_SIZE, STAR_SIZE))
        self.star.setCursor(Qt.CursorShape.PointingHandCursor)
        self.star.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.star.clicked.connect(self._toggle)
        self.star.installEventFilter(self)
        self.icon = IconView(ICON_SIZE)
        self.icon.setPixmap(
            icon_pixmap(
                icon_name(action),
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
        self.grip.setCursor(Qt.CursorShape.OpenHandCursor)
        policy = self.grip.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # rows keep their columns lined up
        self.grip.setSizePolicy(policy)
        self.model_label = QLabel(objectName="modelTag")
        self.model_label.setToolTip(MODEL_TIP)
        self.model_label.hide()
        self.problem = QLabel(objectName="hotkeyError")
        self.problem.setWordWrap(True)
        self.problem.setContentsMargins(STAR_SIZE + ICON_SIZE + 26, 0, 0, 0)
        self.problem.hide()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(2)
        layout = QHBoxLayout()
        layout.setSpacing(10)
        outer.addLayout(layout)
        outer.addWidget(self.problem)
        layout.addWidget(self.star, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(texts, 1)
        self.edit_button: QPushButton | None = None
        self.delete_button: QPushButton | None = None
        if editable:
            self.edit_button = self._link("Edit", self._edit)
            self.delete_button = self._link("Delete", self._delete)
            layout.addWidget(self.edit_button, 0, Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(self.delete_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.model_label, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.grip, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set_favorite(False)

    def set_problem(self, problem: str | None) -> None:
        """Show, under the row, why its shortcut cannot be saved.

        Args:
            problem: The message, or `None` to hide it.
        """
        self.problem.setText(problem or "")
        self.problem.setVisible(bool(problem))

    def set_model(self, model: str) -> None:
        """Show the action's own model next to its name, or hide the tag.

        Args:
            model: The model, or `""` when the action follows the AI tab.
        """
        self.model_label.setText(model)
        self.model_label.setVisible(bool(model))

    def _edit_options(self) -> None:
        """Open the Options dialog for this action."""
        self._tab.edit_options(self.key)

    @staticmethod
    def _link(text: str, slot: Callable[[], None]) -> QPushButton:
        """Make a small link-style button.

        Args:
            text: The button text.
            slot: Called on click (a bound method, so the row is not kept alive).

        Returns:
            The button.
        """
        button = QPushButton(text)
        button.setProperty("link", True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(slot)
        return button

    def _edit(self) -> None:
        """Open the editor for this custom action."""
        self._tab.edit_action(self.key)

    def _delete(self) -> None:
        """Ask to delete this custom action."""
        self._tab.delete_action(self.key)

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

    def set_dragging(self, dragging: bool) -> None:
        """Highlight the row while it is being dragged.

        Args:
            dragging: Whether it is being dragged.
        """
        self.setProperty("dragging", dragging)
        self.style().unpolish(self)
        self.style().polish(self)
        if dragging:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self._clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()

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
        """Start a click, or a possible drag of a favorite, with the left button.

        Args:
            event: The mouse event.
        """
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._pressed = True
        if self.favorite:
            self._tab.press(self.key, self._y_in_list(event))
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        """Drag the pressed favorite to where the mouse is.

        Args:
            event: The mouse event.
        """
        self._tab.drag_to(self._y_in_list(event))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        """Drop the dragged favorite, or open the Options when the press did not move.

        Args:
            event: The mouse event.
        """
        pressed, self._pressed = self._pressed, False
        dragged = self._tab.release()
        inside = self.rect().contains(event.position().toPoint())
        if pressed and not dragged and inside and self._clickable:
            self._edit_options()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        """Open the Options with Enter or Space while the row has the focus.

        Args:
            event: The key event.
        """
        if self._clickable and event.key() in OPEN_KEYS and not event.modifiers():
            self._edit_options()
            return
        super().keyPressEvent(event)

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
        shortcuts_enabled: Whether rows show a shortcut chip.
        help: Explains global shortcuts (shown when rows have shortcuts).
        new_button: Creates a custom action.
        error: Says why a custom action could not be saved.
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
        custom: CustomActionStore | None = None,
        ask_fields: AskFields | None = None,
        confirm_delete: ConfirmDelete | None = None,
        shortcuts: ShortcutRules | None = None,
        hotkeys: dict[str, ActionHotkey] | None = None,
        on_hotkeys_changed: Callable[[], None] | None = None,
        ask_options: AskOptions | None = None,
        models: dict[str, dict[str, str]] | None = None,
        provider: Callable[[], str] | None = None,
        list_models: Callable[[], ModelList] | None = None,
        bar: list[str] | None = None,
        on_bar_changed: Callable[[], None] | None = None,
    ):
        """Create the tab and show the current actions.

        Args:
            actions: Every action, as the window currently has them (unsaved languages
                included).
            load_favorites: Reads the saved favorites.
            save_favorites: Saves a new favorite list at once; may raise `OSError`.
            parent: The parent widget.
            custom: Creates, changes and deletes custom actions (saved at once); without
                it there is no New action button and no Edit/Delete.
            ask_fields: Shows the custom action dialog; defaults to the real one (tests
                inject the answer).
            confirm_delete: Asks "Delete “<name>”?"; defaults to a message box.
            shortcuts: Checks and writes shortcuts; without it rows have no shortcut.
            hotkeys: The action shortcuts to start from (they are part of the window's
                draft, saved with its Save button).
            on_hotkeys_changed: Called after an action's options change.
            ask_options: Shows the Options dialog; defaults to the real one.
            models: The per-action models to start from, by action key and provider
                (part of the window's draft, saved with its Save button).
            provider: Returns the provider chosen in the window (`chatgpt` or
                `compatible`); defaults to `chatgpt`.
            list_models: Lists the ChatGPT models (blocking), for the Options dialog.
            bar: The selection bar's keys to start from (part of the window's draft).
            on_bar_changed: Called after an action goes in or out of the bar.
        """
        super().__init__(parent)
        self._actions = actions
        self._load_favorites = load_favorites
        self._save_favorites = save_favorites
        self._custom = custom
        self._ask_fields = ask_fields or ask_for_action
        self._confirm_delete = confirm_delete or self._confirm_with_dialog
        self._shortcuts = shortcuts
        self.shortcuts_enabled = shortcuts is not None
        self._hotkeys = dict(hotkeys or {})
        self._problems: dict[str, str] = {}
        self._on_hotkeys_changed = on_hotkeys_changed or _nothing
        self._ask_options = ask_options or ask_for_options
        self._models = {key: dict(value) for key, value in (models or {}).items()}
        self._provider = provider or _chatgpt
        self._list_models = list_models
        self._model_list: ModelList | None = None
        self._bar = list(bar or [])
        self._on_bar_changed = on_bar_changed or _nothing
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
        self.new_button = QPushButton("New action")
        self.new_button.clicked.connect(self.new_action)
        self.new_button.setVisible(custom is not None)
        self.new_link_button = QPushButton("New link")
        self.new_link_button.setToolTip("An action that opens a web address with the text")
        self.new_link_button.clicked.connect(self.new_link)
        self.new_link_button.setVisible(custom is not None)
        self.error = QLabel(objectName="saveError")
        self.error.setWordWrap(True)
        self.error.hide()
        self.help = QLabel(CLICK_HELP, objectName="apiHelp")
        self.help.setWordWrap(True)
        self.help.setVisible(self.shortcuts_enabled)
        top = QHBoxLayout()
        top.addWidget(self.help, 1)
        top.addWidget(self.new_link_button)
        top.addWidget(self.new_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(top)
        layout.addWidget(self.error)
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

    def hotkeys(self) -> dict[str, ActionHotkey]:
        """Return the action shortcuts as set in the tab (not saved yet).

        Returns:
            Action key → shortcut, for the actions currently listed.
        """
        return {key: value for key, value in self._hotkeys.items() if key in self.items}

    def action_models(self) -> dict[str, dict[str, str]]:
        """Return the per-action models as set in the tab (not saved yet).

        Returns:
            Action key → {provider: model}, for the actions currently listed (a deleted
            action or a removed language loses its model).
        """
        return {key: dict(value) for key, value in self._models.items() if key in self.items}

    def bar_actions(self) -> list[str]:
        """Return the selection bar's keys as set in the window (not saved yet).

        Returns:
            The keys, in bar order; actions no longer listed are left out (Ask AI and Copy
            are not actions of this tab and are always kept).
        """
        return [k for k in self._bar if k in self.items or k in (ASK_KEY, COPY_KEY)]

    def toggle_bar(self, key: str) -> None:
        """Put an action in the selection bar or take it out (in the window's draft).

        Args:
            key: The action key.

        Raises:
            ValueError: With `BAR_FULL` when the bar is full.
        """
        self._bar = toggle_bar(self.bar_actions(), key)
        self._on_bar_changed()

    def edit_options(self, key: str) -> None:
        """Open an action's Options dialog and keep the answer in the draft.

        Args:
            key: The action key.
        """
        assert self._shortcuts is not None
        action = self.items[key].action
        provider = self._provider()
        bar = self.bar_actions()
        current = ActionOptions(
            self._hotkeys.get(key), self._models.get(key, {}).get(provider, ""), key in bar
        )
        answer = self._ask_options(
            action.name,
            current,
            self._shortcuts.valid_hotkey,
            self.window(),
            provider=provider,
            uses_ai=action.kind == Kind.AI,
            models=self._model_list,
            load_models=self._list_models,
            on_models=self._remember_models,
            bar_full=len(bar) >= MAX_BAR,
        )
        if answer is None:
            return
        if answer.in_bar != current.in_bar:
            self.toggle_bar(key)  # the dialog does not offer a full bar
        if answer.hotkey is not None and answer.hotkey.hotkey:
            self._hotkeys[key] = answer.hotkey
        else:
            self._hotkeys.pop(key, None)
        by_provider = self._models.setdefault(key, {})
        if answer.model:
            by_provider[provider] = answer.model
        else:
            by_provider.pop(provider, None)
        if not by_provider:
            del self._models[key]
        self._show_shortcuts()
        self._on_hotkeys_changed()

    def _remember_models(self, models: ModelList) -> None:
        """Keep the loaded ChatGPT models for the next Options dialog.

        Args:
            models: `(slug, display name)` pairs.
        """
        self._model_list = list(models)

    def show_options(self) -> None:
        """Rewrite the rows' chips and model tags (e.g. after the provider changed)."""
        self._show_shortcuts()

    def show_problems(self, problems: dict[str, str]) -> None:
        """Show shortcut problems under their rows.

        Args:
            problems: Action key → message, e.g. "Already used by Fix text".
        """
        self._problems = dict(problems)
        self._show_shortcuts()

    def _show_shortcuts(self) -> None:
        """Write every row's shortcut problem and model tag."""
        if self._shortcuts is None:
            return
        provider = self._provider()
        for key, item in self.items.items():
            item.set_model(self._models.get(key, {}).get(provider, ""))
            item.set_problem(self._problems.get(key))

    def new_action(self) -> None:
        """Ask for a new custom action and save it."""
        self._add(self._ask_fields(None, self.window()))

    def new_link(self) -> None:
        """Ask for a new link action and save it."""
        self._add(self._ask_fields(None, self.window(), link=True))

    def _add(self, fields: ActionFields | None) -> None:
        """Save a new custom action, unless the dialog was cancelled.

        Args:
            fields: What the user typed, or `None`.
        """
        if fields is not None:
            self._change(
                self._custom.add_custom_action,
                fields.name,
                fields.description,
                fields.instructions,
                fields.icon,
                fields.url,
            )

    def edit_action(self, key: str) -> None:
        """Open a custom action in the dialog and save the changes.

        Args:
            key: The custom action's id.
        """
        action = next((a for a in self._custom.custom_actions() if a.id == key), None)
        if action is None:
            self.refresh()
            return
        fields = self._ask_fields(action, self.window())
        if fields is not None:
            self._change(
                self._custom.update_custom_action,
                key,
                fields.name,
                fields.description,
                fields.instructions,
                fields.icon,
                fields.url,
            )

    def delete_action(self, key: str) -> None:
        """Ask, then delete a custom action with its star and its shortcut.

        Args:
            key: The custom action's id.
        """
        name = self.items[key].action.name
        if self._confirm_delete(DELETE_QUESTION.format(name=name), self.window()):
            self._change(self._custom.delete_custom_action, key)

    def _change(self, operation: Callable[..., object], *args: str) -> None:
        """Run a custom action change, then show the list as saved.

        Args:
            operation: The settings service method.
            *args: Its arguments.
        """
        try:
            operation(*args)
        except ActionError as exc:
            self._show_error(str(exc))
        except OSError as exc:
            self._show_error(f"Could not save: {exc}")
        else:
            self.error.hide()
        self.refresh()

    def _show_error(self, message: str) -> None:
        """Show why a change was not saved.

        Args:
            message: The reason.
        """
        self.error.setText(message)
        self.error.show()

    @staticmethod
    def _confirm_with_dialog(question: str, parent: QWidget) -> bool:
        """Ask in a message box (Delete or Cancel).

        Args:
            question: The question.
            parent: The window to center on.

        Returns:
            Whether the user chose Delete.
        """
        box = QMessageBox(QMessageBox.Icon.Question, "Grifo — Settings", question, parent=parent)
        delete = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        chosen = box.clickedButton() is delete
        box.deleteLater()
        return chosen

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

    def release(self) -> bool:
        """End a drag: save the new order, or do nothing when it did not change.

        Returns:
            Whether a drag ended (so the release was not a click).
        """
        key, dragging = self._pressed, self._dragging
        self._pressed, self._dragging = None, False
        if key is None or not dragging:
            return False
        self.items[key].set_dragging(False)
        if self._favorites != list(self._load_favorites()):
            self._store(list(self._favorites))
        return True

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
            if actions.get(key) != self.items[key].action:  # gone, or edited
                gone = self.items.pop(key)
                gone.hide()
                gone.deleteLater()  # later: its own Edit button may be running this
        editable = self._custom is not None
        for key, action in actions.items():
            if key not in self.items:
                item = ActionItem(action, self, editable and key.startswith(CUSTOM_PREFIX))
                item.setParent(self.body)
                self.items[key] = item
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
        self._show_shortcuts()

    def _add_row(self, item: ActionItem) -> None:
        """Put a row at the end of the list and show it.

        A row made after the tab is on screen starts hidden, so it is shown explicitly.

        Args:
            item: The row.
        """
        self._rows.addWidget(item)
        item.show()
