"""Palette window: search field, selected-text strip, action list and footer."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRect,
    QSize,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QGuiApplication,
    QKeyEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from grifo.core.actions import (
    ASK_KEY,
    COPY_KEY,
    DEFAULT_CUSTOM_ICON,
    LAST_KEY,
    Action,
    ActionError,
    Kind,
    MultiResult,
    OpenUrlResult,
    Result,
    SpeakResult,
    TextResult,
    ask_action,
)
from grifo.core.request import Request
from grifo.core.screen import NO_TEXT_FOUND
from grifo.core.textfilter import keep_spacing, palette_actions
from grifo.services.last_result import Remembered
from grifo.services.palette_service import CHATGPT_FOOTER, USAGE_URL
from grifo.services.speech import Speaker
from grifo.services.worker import run_in_background
from grifo.ui import theme
from grifo.ui.icon import IconView, icon_name, icon_pixmap
from grifo.ui.palette.busy_bar import BusyBar
from grifo.ui.palette.result_view import PASTE, REPLACE, ResultView

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 560, 440
STRIP_CHARS = 60
SCREEN_STRIP_CHARS = 40  # leaves room for " · from the screen"
NO_TEXT = "No text selected — select some text and press the shortcut again."
UNEXPECTED = "Something went wrong. Try again."
GONE = "This action no longer exists. Check its shortcut in Settings."
FAVORITES_HINT = "Favorites · type to search all actions"
ASK_ROW_NAME = "Ask AI: “{typed}”"
ASK_ROW_DESCRIPTION = "Send what you typed to the AI as the instruction · Ctrl+Enter"
LAST_ROW_NAME = "Last result"
LAST_ROW_DESCRIPTION = "{title} · Ctrl+Z"
COPY_ROW_NAME = "Copy text"
COPY_ROW_DESCRIPTION = "Copy the text read from the screen"
ROW_CHARS = 50
ASK_PAGE_HELP = "Enter to run · Esc to go back"
_KEY_ROLE = Qt.ItemDataRole.UserRole
_CURSOR_OFFSET = 12
_NOT_ACTIONS = (COPY_KEY, LAST_KEY)  # the rows above the actions

SHADOW_MARGIN = 14
SHADOW_BLUR = 28
SHADOW_OFFSET = 6
SHADOW_ALPHA = 60
FADE_MS = 120
ICON_SIZE = 18

Backdrop = Callable[[int, bool], bool]


def strip_text(text: str, from_screen: bool = False) -> str:
    """Summarize the palette's text for the strip above the list.

    Args:
        text: The text.
        from_screen: Whether it was read from the screen, not selected.

    Returns:
        The first 60 characters on one line (with "…" if longer) followed by
        "· N characters", or the no-text message. Text from the screen says so after 40
        characters.
    """
    if not text.strip():
        return NO_TEXT_FOUND if from_screen else NO_TEXT
    preview = _shorten(text, SCREEN_STRIP_CHARS if from_screen else STRIP_CHARS)
    count = len(text)
    unit = "character" if count == 1 else "characters"
    return f"{preview}  · {count} {unit}" + (" · from the screen" if from_screen else "")


def place_within(anchor: QPoint, size: QSize, area: QRect) -> QPoint:
    """Choose the window position near the anchor, keeping the window inside the area.

    Args:
        anchor: Usually the mouse cursor.
        size: Window size.
        area: Available screen area.

    Returns:
        The top-left corner for the window.
    """
    x = anchor.x() + _CURSOR_OFFSET
    y = anchor.y() + _CURSOR_OFFSET
    if x + size.width() > area.right() + 1:
        x = anchor.x() - size.width() - _CURSOR_OFFSET
    if y + size.height() > area.bottom() + 1:
        y = anchor.y() - size.height() - _CURSOR_OFFSET
    x = min(max(x, area.left()), area.right() + 1 - size.width())
    y = min(max(y, area.top()), area.bottom() + 1 - size.height())
    return QPoint(x, y)


def _shorten(text: str, limit: int) -> str:
    """Put a text on one line and cut it.

    Args:
        text: The text.
        limit: The most characters to keep.

    Returns:
        The text with single spaces, with "…" at the end if it was longer.
    """
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit] + "…"


def ask_row_action(typed: str) -> Action:
    """Build what the Ask AI row shows for a typed instruction (not what it runs).

    Args:
        typed: The search text, stripped.

    Returns:
        An AI action named "Ask AI: “<typed>”", cut to `ROW_CHARS` characters.
    """
    name = ASK_ROW_NAME.format(typed=_shorten(typed, ROW_CHARS))
    return Action(ASK_KEY, name, ASK_ROW_DESCRIPTION, Kind.AI, DEFAULT_CUSTOM_ICON)


def last_row_action(title: str) -> Action:
    """Build what the Last result row shows (picking it runs nothing).

    Args:
        title: The name of the action that returned the result.

    Returns:
        A "Last result" action described by that name, cut to `ROW_CHARS` characters.
    """
    description = LAST_ROW_DESCRIPTION.format(title=_shorten(title, ROW_CHARS))
    return Action(LAST_KEY, LAST_ROW_NAME, description, Kind.LOCAL)


class ActionRow(QWidget):
    """One row of the list: icon, name, description and an "AI" tag for AI actions.

    Attributes:
        icon: Shows the action's icon.
        icon_name: Which icon it shows.
        description: The description label (shows "Thinking…" while running).
        tag: The "AI" tag, or `None` for local actions.
        star: The favorite star after the name, or `None` when not a favorite.
    """

    def __init__(self, action: Action, favorite: bool = False):
        """Create the row.

        Args:
            action: The action shown.
            favorite: Whether to show the favorite star.
        """
        super().__init__()
        self.icon_name = icon_name(action)
        self.icon = IconView(ICON_SIZE)
        name = QLabel(action.name, objectName="actionName")
        self.description = QLabel(action.description, objectName="actionDescription")
        title = QHBoxLayout()
        title.setSpacing(6)
        title.addWidget(name)
        self.star: QLabel | None = None
        if favorite:
            self.star = QLabel("★", objectName="favoriteStar")
            self.star.setToolTip("Favorite (Ctrl+D)")
            title.addWidget(self.star)
        title.addStretch(1)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addLayout(title)
        texts.addWidget(self.description)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(10)
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(texts, 1)
        self.tag: QLabel | None = None
        if action.kind == Kind.AI:
            self.tag = QLabel("AI", objectName="aiTag")
            layout.addWidget(self.tag, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set_selected(False)

    def set_selected(self, selected: bool) -> None:
        """Mark the row as selected and redraw its icon in the matching color.

        Args:
            selected: Whether the row is the current one.
        """
        tokens = theme.current()
        color = tokens.on_accent if selected else tokens.muted
        self.setProperty("selected", selected)
        self.icon.setPixmap(icon_pixmap(self.icon_name, color, ICON_SIZE, self.devicePixelRatioF()))
        for widget in (self, *self.findChildren(QLabel)):
            widget.style().unpolish(widget)
            widget.style().polish(widget)


class PaletteWindow(QWidget):
    """The pop-up with the actions for the selected text.

    Everything it does goes through the injected callables, so it can be tested without
    Windows or the network.

    Attributes:
        result_view: The result screen being shown, or `None` on the list.
        running_row: The row of an action run from its shortcut, while it runs.
        busy_bar: The progress bar of a quiet run (`run_quietly`), while it runs.
        ask_page: The page that asks for the `{ask}` answer, or `None`.
        ask_field: Where the `{ask}` answer is typed, or `None` without the page.
        ask_status: Says "Thinking…" once the answer is sent, or `None`.
    """

    def __init__(
        self,
        actions: list[Action],
        text: str,
        run: Callable[[Request], Result],
        copy: Callable[[str], None],
        replace: Callable[[str, Callable[[], None]], None],
        open_url: Callable[[str], None],
        open_settings: Callable[[], None],
        footer_text: str = "",
        backdrop: Backdrop | None = None,
        favorites: list[str] | None = None,
        toggle_favorite: Callable[[str], list[str]] | None = None,
        clipboard: str | None = None,
        last_result: Callable[[], Remembered | None] | None = None,
        remember: Callable[[str, Result | Exception], None] | None = None,
        from_screen: bool = False,
        speaker: Speaker | None = None,
    ):
        """Create the palette.

        Args:
            actions: All the actions, in display order.
            text: The selected text (may be empty).
            run: Blocking call `(request) -> Result`; it runs on a pool thread.
            copy: Puts a text on the clipboard.
            replace: `(text, hide)`: pastes a text over the selection in the previous
                program, calling `hide` first so the focus goes back there.
            open_url: Opens an address in the browser.
            open_settings: Opens the settings window.
            footer_text: `CHATGPT_FOOTER`, `"AI: <model>"` or `""`.
            backdrop: `(window handle, dark) -> bool`: asks Windows 11 for acrylic behind
                the window; `None` or `False` keeps the solid background and the shadow.
            favorites: Keys of the favorite actions, listed alone while the search is
                empty; `None` or empty lists every action.
            toggle_favorite: Stars or unstars an action (Ctrl+D) and returns the new
                favorites; `None` turns Ctrl+D off.
            clipboard: The user's clipboard text for `{clipboard}` (read before the
                selection was copied), or `None` if it held no text.
            last_result: Returns the last text result and its action name, if any; `None`
                turns the Last result row and Ctrl+Z off.
            remember: `(action name, outcome)`: keeps the outcome of every run as the last
                result (it ignores errors and addresses); `None` keeps nothing.
            from_screen: Whether the text was read from the screen: nothing is selected in
                the previous program, so Copy text comes first and Replace is "Paste".
            speaker: Reads aloud; `None` leaves it out of the results.
        """
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setObjectName("palette")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Grifo")
        self.resize(WIDTH, HEIGHT)
        self._actions = actions
        self._text = text
        self._from_screen = from_screen
        self._speaker = speaker
        self._clipboard = clipboard
        self._run = run
        self._copy = copy
        self._replace = replace
        self._open_url = open_url
        self._open_settings = open_settings
        self._favorites = list(favorites or [])
        self._toggle_favorite = toggle_favorite
        self._last_result = last_result or (lambda: None)
        self._remember = remember or (lambda title, outcome: None)
        self._busy = False
        self._quiet = False
        self._placed = False
        self.busy_bar: BusyBar | None = None
        self.running_row: ActionRow | None = None
        self.result_view: ResultView | None = None
        self._dropped_view: ResultView | None = None
        self.ask_page: QWidget | None = None
        self.ask_field: QLineEdit | None = None
        self.ask_status: QLabel | None = None
        self._dropped_ask: QWidget | None = None
        self._asking: Action | None = None
        self._result_title = ""
        self._result: TextResult | None = None  # the version on screen
        self._versions: list[TextResult] = []  # the ones before it, oldest first
        self._changing: object | None = None  # marks the change being waited for

        self.search = QLineEdit(placeholderText="Search actions…")
        self.search.installEventFilter(self)
        self.search.textChanged.connect(self._search_changed)
        self.strip = QLabel(strip_text(text, from_screen), objectName="strip")
        self.list = QListWidget(objectName="actions")
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.itemActivated.connect(self._activate)
        self.list.itemDoubleClicked.connect(self._activate)
        self.list.currentItemChanged.connect(self._mark_selected)
        self.empty = QLabel(objectName="empty", alignment=Qt.AlignmentFlag.AlignCenter)
        self.empty.hide()
        self.favorites_hint = QLabel(FAVORITES_HINT, objectName="favoritesHint")
        self.favorites_hint.hide()

        self.footer = QLabel(objectName="footer")
        self.usage_button = QPushButton("Manage usage", objectName="usageLink")
        self.usage_button.setFlat(True)
        self.usage_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.usage_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.usage_button.clicked.connect(self._open_usage)
        footer = QHBoxLayout()
        footer.setContentsMargins(4, 0, 4, 0)
        footer.addWidget(self.footer)
        footer.addWidget(self.usage_button)
        footer.addStretch(1)
        self._set_footer(footer_text)

        self.list_page = QWidget()
        page = QVBoxLayout(self.list_page)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(8)
        page.addWidget(self.search)
        page.addWidget(self.strip)
        page.addWidget(self.list, 1)
        page.addWidget(self.empty, 1)
        page.addWidget(self.favorites_hint)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.list_page)

        footer_line = QFrame(objectName="footerLine")
        self.card = QFrame(objectName="card")
        inside = QVBoxLayout(self.card)
        inside.setContentsMargins(12, 12, 12, 8)
        inside.setSpacing(8)
        inside.addWidget(self.stack, 1)
        inside.addWidget(footer_line)
        inside.addLayout(footer)
        self._outer = QVBoxLayout(self)
        self._outer.addWidget(self.card)
        self.has_backdrop = bool(backdrop and backdrop(int(self.winId()), theme.current().dark))
        self._set_depth()
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(FADE_MS)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._refresh()

    def _set_depth(self) -> None:
        """Use the system acrylic when available; otherwise a soft shadow around the card."""
        self.card.setProperty("backdrop", self.has_backdrop)
        if self.has_backdrop:
            self._outer.setContentsMargins(0, 0, 0, 0)
            return
        self._outer.setContentsMargins(*(SHADOW_MARGIN,) * 4)
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(SHADOW_BLUR)
        shadow.setOffset(0, SHADOW_OFFSET)
        shadow.setColor(QColor(0, 0, 0, SHADOW_ALPHA))
        self.card.setGraphicsEffect(shadow)

    @property
    def has_text(self) -> bool:
        """Whether there is selected text to run actions on.

        Returns:
            `True` if the text is not blank.
        """
        return bool(self._text.strip())

    def _set_footer(self, footer_text: str) -> None:
        """Show the footer for the current provider.

        Args:
            footer_text: `CHATGPT_FOOTER`, another text, or `""` to hide the footer.
        """
        is_chatgpt = footer_text == CHATGPT_FOOTER
        self.footer.setText(f"{footer_text} ·" if is_chatgpt else footer_text)
        self.footer.setVisible(bool(footer_text))
        self.usage_button.setVisible(is_chatgpt)

    def _refresh(self, match: int | None = None) -> None:
        """Fill the list: the favorites while the search is empty, otherwise the matches.

        A non-blank search also gets the Ask AI row after the matches; it is selected
        only when nothing matches, so Enter never runs a typed instruction by accident.
        A blank search gets the Last result row before the actions, if there is one; it
        too is selected only when there are no actions. Text from the screen gets the Copy
        text row before both, selected.

        Args:
            match: Which of the matches to select (kept inside them); `None` selects the
                Copy text row, if there is one, else the first match.
        """
        query = self.search.text()
        typed = query.strip()
        matches = palette_actions(self._actions, self._favorites, query)
        favorites = set(self._favorites)
        last = None if typed else self._last_result()
        copy_row = self._from_screen and self.has_text and not typed
        self.list.clear()
        if copy_row:
            self._add_row(Action(COPY_KEY, COPY_ROW_NAME, COPY_ROW_DESCRIPTION, Kind.LOCAL))
        if last is not None:
            self._add_row(last_row_action(last[0]))
        first = self.list.count()
        for action in matches:
            self._add_row(action, favorite=action.key in favorites)
        if typed:
            self._add_row(ask_row_action(typed))
        if self.list.count():
            selected = 0
            if matches and (match is not None or not copy_row):
                selected = first + min(max(match or 0, 0), len(matches) - 1)
            self.list.setCurrentRow(selected)
            self._mark_selected(self.list.item(selected), None)
        self.empty.setText(f"No actions found for “{typed}”")
        self.list.setVisible(bool(self.list.count()))
        self.empty.setVisible(not self.list.count())
        showing_favorites = not query.strip() and any(a.key in favorites for a in matches)
        self.favorites_hint.setVisible(showing_favorites)

    def _add_row(self, action: Action, favorite: bool = False) -> None:
        """Add one action to the list.

        Args:
            action: The action shown.
            favorite: Whether to show its favorite star.
        """
        item = QListWidgetItem()
        item.setData(_KEY_ROLE, action.key)
        widget = ActionRow(action, favorite=favorite)
        item.setSizeHint(widget.sizeHint())
        self.list.addItem(item)
        self.list.setItemWidget(item, widget)

    def _search_changed(self, _text: str) -> None:
        """Refill the list for the new search, first row selected.

        Args:
            _text: The search text (read again by `_refresh`).
        """
        self._refresh()

    def toggle_current_favorite(self) -> None:
        """Star or unstar the selected action (Ctrl+D), keeping it selected if still listed."""
        item = self.list.currentItem()
        if self._toggle_favorite is None or item is None or self.list.isHidden():
            return
        key = item.data(_KEY_ROLE)
        if key in (ASK_KEY, *_NOT_ACTIONS):  # not actions of the list: nothing to star
            return
        above = sum(shown in _NOT_ACTIONS for shown in self.visible_keys())
        match = self.list.currentRow() - above
        self._favorites = self._toggle_favorite(key)
        self._refresh(match)
        keys = self.visible_keys()
        if key in keys:
            self.list.setCurrentRow(keys.index(key))

    def _mark_selected(
        self, current: QListWidgetItem | None, previous: QListWidgetItem | None
    ) -> None:
        """Restyle the rows so the selected one is readable on the accent color.

        Args:
            current: The newly selected item.
            previous: The item selected before.
        """
        for item, selected in ((previous, False), (current, True)):
            row = self.list.itemWidget(item) if item is not None else None
            if isinstance(row, ActionRow):
                row.set_selected(selected)

    def visible_keys(self) -> list[str]:
        """List the keys of the actions currently shown.

        Returns:
            The action keys, in list order.
        """
        return [self.list.item(i).data(_KEY_ROLE) for i in range(self.list.count())]

    def _move(self, step: int) -> None:
        """Move the selection up or down, stopping at the ends.

        Args:
            step: `1` for down, `-1` for up.
        """
        if self.list.count():
            row = min(max(self.list.currentRow() + step, 0), self.list.count() - 1)
            self.list.setCurrentRow(row)

    @property
    def busy(self) -> bool:
        """Whether an action is running.

        Returns:
            `True` until the running action reports back.
        """
        return self._busy

    def _action(self, key: str) -> Action:
        """Find an action by key; the Ask AI row runs the typed instruction.

        Args:
            key: The action key (from a listed row).

        Returns:
            The action; for `ASK_KEY`, `ask_action` of the search text, never looked up.
        """
        if key == ASK_KEY:
            return ask_action(self.search.text().strip())
        return next(a for a in self._actions if a.key == key)

    def ask(self) -> None:
        """Run the search text as an instruction (Ctrl+Enter); nothing when it is blank."""
        if self.search.text().strip():  # a non-blank search always ends with the Ask AI row
            self._activate(self.list.item(self.list.count() - 1))

    def show_last_result(self) -> None:
        """Show the last result again (its row, or Ctrl+Z), without running anything.

        Works without selected text. Does nothing while an action runs, or when a result
        is already on screen (a double click activates the row twice).
        """
        last = self._last_result()
        if last is not None and not self._busy and self.result_view is None:
            self.show_result(*last)

    def _copy_text(self) -> None:
        """Copy the text read from the screen and close (the Copy text row).

        Does nothing while an action runs, or once closed (a double click activates twice).
        """
        if not self._busy and self.isVisible():
            self._copy(self._text)
            self.close()

    def _activate(self, item: QListWidgetItem | None = None) -> None:
        """Run the chosen action in the background, showing that it is running.

        Does nothing without text, without a selection, or while another action runs. An
        action that uses `{ask}` first shows the page that asks for the answer. The Last
        result row only shows the stored result, and Copy text only copies.

        Args:
            item: The item picked; defaults to the current one.
        """
        item = item or self.list.currentItem()
        if item is not None and item.data(_KEY_ROLE) == LAST_KEY:
            self.show_last_result()
            return
        if item is not None and item.data(_KEY_ROLE) == COPY_KEY:
            self._copy_text()
            return
        if item is None or not self.has_text or self._busy:
            return
        action = self._action(item.data(_KEY_ROLE))
        if action.ask_hint:
            self._show_ask_page(action)
            return
        row = self.list.itemWidget(item)
        row.description.setText("Thinking…" if action.kind == Kind.AI else "Running…")
        self._start(action)

    def _show_ask_page(self, action: Action) -> None:
        """Ask for the `{ask}` answer before running the action.

        Args:
            action: The action (its `ask_hint` is the field's hint).
        """
        self._drop_ask_page()
        self._asking = action
        self.ask_page = QWidget(self.stack)
        layout = QVBoxLayout(self.ask_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(QLabel(action.name, objectName="resultTitle"))
        self.ask_field = QLineEdit(placeholderText=action.ask_hint)
        self.ask_field.installEventFilter(self)
        layout.addWidget(self.ask_field)
        self.ask_status = QLabel(ASK_PAGE_HELP, objectName="favoritesHint")
        layout.addWidget(self.ask_status)
        layout.addStretch(1)
        self.stack.addWidget(self.ask_page)
        self.stack.setCurrentWidget(self.ask_page)
        self.ask_field.setFocus()

    def _send_answer(self) -> None:
        """Run the asked action with the typed answer (Enter); a blank answer does nothing."""
        assert self.ask_field is not None and self.ask_status is not None
        answer = self.ask_field.text().strip()
        if not answer or self._busy or self._asking is None:
            return
        self.ask_field.setReadOnly(True)
        self.ask_status.setText("Thinking…")
        self._start(self._asking, ask=answer)

    def _leave_ask_page(self) -> None:
        """Go back to the list from the ask page (Esc), keeping the search."""
        if self._busy:
            return
        self._drop_ask_page()
        self.stack.setCurrentWidget(self.list_page)
        self.search.setFocus()

    def _drop_ask_page(self) -> None:
        """Remove the ask page, if any (kept unparented, like a dropped result view)."""
        if self.ask_page is not None:
            self.stack.removeWidget(self.ask_page)
            self.ask_page.hide()
            self.ask_page.setParent(None)
            self._dropped_ask = self.ask_page
            self.ask_page = self.ask_field = self.ask_status = None
        self._asking = None

    def run_now(self, key: str, ask: str = "", typed: str = "") -> None:
        """Run one action straight away, without the list (an action's own shortcut).

        The palette shows only that action as running, then its result.

        Args:
            key: The action key.
            ask: The `{ask}` answer, if the action asked for one.
            typed: The instruction, for Ask AI (`ASK_KEY`).
        """
        action = self._startable(key, typed)
        if action is None:
            return
        self.running_row = ActionRow(action)  # not selected: there is no accent behind it
        self.running_row.description.setText("Thinking…" if action.kind == Kind.AI else "Running…")
        page = QWidget(self.stack)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(strip_text(self._text, self._from_screen), objectName="strip"))
        layout.addWidget(self.running_row)
        layout.addStretch(1)
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        self._start(action, ask)

    def run_quietly(self, key: str, anchor: QPoint, ask: str = "") -> None:
        """Run one action and paste its text over the selection, with the palette hidden.

        Only a tiny progress bar shows, above the anchor; the focus stays in the user's
        program. The palette appears only for what cannot be pasted: an error, several
        results, or no text selected.

        Args:
            key: The action key.
            anchor: Where the bar goes (the top of the text cursor, or the mouse pointer).
            ask: The `{ask}` answer, if the action asked for one.
        """
        action = self._startable(key)
        if action is None:
            return
        self._quiet = True
        self.busy_bar = BusyBar()
        self.busy_bar.show_at(anchor)
        self._start(action, ask)

    def _request(self, action: Action, ask: str = "") -> Request:
        """Build the request that runs an action on the palette's text.

        Args:
            action: The action.
            ask: The `{ask}` answer, if the action asked for one.

        Returns:
            The request.
        """
        typed = action.name if action.key == ASK_KEY else ""
        return Request(action.key, self._text, clipboard=self._clipboard, ask=ask, typed=typed)

    def _startable(self, key: str, typed: str = "") -> Action | None:
        """Find an action to run now, or show why it cannot run.

        Args:
            key: The action key.
            typed: The instruction, for Ask AI (`ASK_KEY`).

        Returns:
            The action, or `None` after showing the reason (unknown action, no text).
        """
        if key == ASK_KEY and typed.strip():
            action: Action | None = ask_action(typed.strip())
        else:
            action = next((a for a in self._actions if a.key == key), None)
        if action is None:
            self._reveal()
            self.show_result("Grifo", ActionError(GONE))
            return None
        if not self.has_text:
            self._reveal()
            self.show_result(action.name, ActionError(NO_TEXT))
            return None
        return action

    def _start(self, action: Action, ask: str = "") -> None:
        """Run an action in the background.

        Args:
            action: The action.
            ask: The `{ask}` answer, if the action asked for one.
        """
        self._busy = True
        run_in_background(
            self._run,
            self._request(action, ask),
            on_done=lambda result: self._finished(action, result),
            on_error=lambda exc: self._finished(action, exc),
        )

    def _reveal(self) -> None:
        """Show the palette with the focus: near the cursor if it was never shown."""
        if not self._placed:
            self.show_near_cursor()
            return
        self.show()
        self.raise_()
        self.activateWindow()

    def _stop_busy_bar(self) -> None:
        """Remove the progress bar of a quiet run, if any."""
        if self.busy_bar is not None:
            self.busy_bar.stop()
            self.busy_bar = None

    def _finished(self, action: Action, outcome: Result | Exception) -> None:
        """Show what the action returned (only remembered if the palette was closed meanwhile).

        Args:
            action: The action that ran.
            outcome: Its result, or the exception it raised.
        """
        self._busy = False
        self._remember(action.name, outcome)
        if not isValid(self):  # replaced by a new palette and already deleted by Qt
            return
        quiet, self._quiet = self._quiet, False
        self._stop_busy_bar()
        if not quiet and not self.isVisible():
            return
        if quiet and isinstance(outcome, TextResult):
            self._do_replace(action.name, outcome.value)
            return
        if isinstance(outcome, SpeakResult) and self._speaker is not None:
            try:
                self._speaker.toggle(outcome.text)
            except ActionError as exc:
                outcome = exc
            else:
                self.close()  # the speech goes on; a quiet run never showed the palette
                return
        if quiet:
            self._reveal()
        if isinstance(outcome, OpenUrlResult):
            self._open_url(outcome.url)
            self.close()
            return
        if isinstance(outcome, TextResult | MultiResult | ActionError):
            self.show_result(action.name, outcome)
            return
        log.error("Action %s failed: %s", action.key, type(outcome).__name__)
        self.show_result(action.name, ActionError(UNEXPECTED))

    def show_result(self, title: str, outcome: TextResult | MultiResult | ActionError) -> None:
        """Switch to the result screen.

        Args:
            title: The action name.
            outcome: The text result(s) or the error.
        """
        self._versions = []
        self._show_outcome(title, outcome)

    def _show_outcome(self, title: str, outcome: TextResult | MultiResult | ActionError) -> None:
        """Build the result screen, keeping the earlier versions of the result.

        Args:
            title: The action name.
            outcome: The text result(s) or the error.
        """
        self._drop_result_view()
        self._result_title = title
        self._result = outcome if isinstance(outcome, TextResult) else None
        self.result_view = ResultView(
            title,
            outcome,
            copy=self._copy,
            replace=self._replace_result,
            back=self.back,
            open_url=self._open_url,
            open_settings=self._go_to_settings,
            replace_label=PASTE if self._from_screen else REPLACE,
            speaker=self._speaker,
            speech_failed=self._speech_failed,
            changeable=self._changeable(title),
            can_undo=bool(self._versions),
            parent=self.stack,
        )
        self.result_view.change_asked.connect(self._change_result)
        self.result_view.undo_asked.connect(self._undo_change)
        self.stack.addWidget(self.result_view)
        self.stack.setCurrentWidget(self.result_view)
        self.result_view.buttons[0].setFocus()  # every result screen has at least Back

    def _changeable(self, title: str) -> bool:
        """Tell whether the AI wrote a result, so that it can be asked to change it.

        Told by the title, which is all that Last result keeps of the action.

        Args:
            title: The title of the result.

        Returns:
            `False` for the result of an action that does not use the AI (e.g. Uppercase).
        """
        return all(a.name != title or a.kind == Kind.AI for a in self._actions)

    def _change_result(self, typed: str) -> None:
        """Ask the AI to change the result on screen; Back and the buttons still work.

        Args:
            typed: How to change it.
        """
        assert self._result is not None  # only a text result has the field
        title = self._result_title
        self._changing = change = object()
        run_in_background(
            self._run,
            Request(ASK_KEY, self._result.value, clipboard=self._clipboard, typed=typed),
            on_done=lambda result: self._changed(change, title, result),
            on_error=lambda exc: self._changed(change, title, exc),
        )

    def _changed(self, change: object, title: str, outcome: Result | Exception) -> None:
        """Show the new version, or why there is none (only remembered if the user left).

        Args:
            change: The change that ended.
            title: The title of the result it changes.
            outcome: The new version, or the exception raised.
        """
        self._remember(title, outcome)
        if not isValid(self) or self._changing is not change or not self.isVisible():
            return
        self._changing = None
        assert self.result_view is not None and self._result is not None
        if isinstance(outcome, TextResult):
            self._versions.append(self._result)
            self._show_version(outcome)
            return
        if not isinstance(outcome, ActionError):
            log.error("Changing a result failed: %s", type(outcome).__name__)
            outcome = ActionError(UNEXPECTED)
        self.result_view.change_failed(str(outcome))

    def _undo_change(self) -> None:
        """Bring back the version before (Ctrl+Z); nothing while a change is running."""
        if self._versions and self._changing is None:
            self._show_version(self._versions.pop())

    def _show_version(self, version: TextResult) -> None:
        """Show a version of the result, ready for another change.

        Args:
            version: The version.
        """
        self._show_outcome(self._result_title, version)
        assert self.result_view is not None and self.result_view.change_field is not None
        self.result_view.change_field.setFocus()

    def _speech_failed(self, error: ActionError) -> None:
        """Show why the result cannot be read aloud (Last result brings it back).

        Args:
            error: The reason.
        """
        self.show_result(self._result_title, error)

    def _drop_result_view(self) -> None:
        """Remove the current result screen, if any.

        The view is unparented and kept until the next drop (or until the palette goes),
        when Python frees it. Not `deleteLater`: Back often runs from the view's own
        Backspace shortcut, and a deletion still pending when the palette is destroyed
        crashed Qt on the next event.
        """
        self._changing = None  # its new version has nowhere to go
        if self.result_view is not None:
            self.stack.removeWidget(self.result_view)
            self.result_view.hide()
            self.result_view.setParent(None)
            self._dropped_view = self.result_view
            self.result_view = None

    def back(self) -> None:
        """Go back to the action list with an empty search."""
        self._drop_result_view()
        self._drop_ask_page()
        self.stack.setCurrentWidget(self.list_page)
        self.search.clear()
        self._refresh()
        self.search.setFocus()

    def _replace_result(self, text: str) -> None:
        """Replace the selection with a text from the result on screen.

        Args:
            text: The text to paste.
        """
        self._do_replace(self._result_title, text)

    def _do_replace(self, title: str, text: str) -> None:
        """Replace the selection and close, or show why it could not.

        Args:
            title: The action name, for the error screen.
            text: The text to paste.
        """
        try:
            self._replace(keep_spacing(self._text, text), self.hide)
        except ActionError as exc:
            self._reveal()
            self.show_result(title, exc)
            return
        self.close()

    def _open_usage(self) -> None:
        """Open the ChatGPT usage page.

        A bound method, not a lambda: PySide holds a connected lambda strongly, so one that
        captures `self` would keep a closed window alive forever.
        """
        self._open_url(USAGE_URL)

    def _go_to_settings(self) -> None:
        """Open the settings window and close the palette."""
        self._open_settings()
        self.close()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        """Drive the list from the search field, and the ask page from its field.

        Search: arrows, Enter, Ctrl+Enter, Esc, Ctrl+D and, when there is no typing to
        undo, Ctrl+Z (last result). Ask page: Enter sends the answer, Esc goes back to the
        list.

        Args:
            watched: The object that received the event.
            event: The event.

        Returns:
            `True` if the event was handled here.
        """
        if watched is self.ask_field and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._send_answer()
                return True
            if event.key() == Qt.Key.Key_Escape:
                self._leave_ask_page()
                return True
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                self._move(1)
                return True
            if key == Qt.Key.Key_Up:
                self._move(-1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                    self.ask()
                else:
                    self._activate()
                return True
            if key == Qt.Key.Key_Escape:
                self.close()
                return True
            if key == Qt.Key.Key_D and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.toggle_current_favorite()
                return True
            ctrl_z = (
                key == Qt.Key.Key_Z and event.modifiers() == Qt.KeyboardModifier.ControlModifier
            )
            if ctrl_z and not self.search.isUndoAvailable():
                self.show_last_result()
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        """Close on Esc when the focus is elsewhere in the window.

        Args:
            event: The key event.
        """
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def event(self, event: QEvent) -> bool:
        """Close when the window loses focus, like a menu.

        Args:
            event: The event.

        Returns:
            Whether the event was handled.
        """
        if event.type() == QEvent.Type.WindowDeactivate:
            self.close()
        elif event.type() == QEvent.Type.Close:
            self._quiet = False  # replaced by a new palette: drop the late result
            self._stop_busy_bar()
        return super().event(event)

    def show_near_cursor(self) -> None:
        """Show the window next to the mouse cursor, inside that screen, fading in."""
        anchor = QCursor.pos()
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        self.move(place_within(anchor, self.size(), screen.availableGeometry()))
        self.setWindowOpacity(0.0)
        self._placed = True
        self.show()
        self._fade.start()
        self.raise_()
        self.activateWindow()
        self.search.setFocus()
