"""Palette window: search field, selected-text strip, action list and footer."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (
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

from grifo.core.actions import (
    Action,
    ActionError,
    Kind,
    MultiResult,
    OpenUrlResult,
    Result,
    TextResult,
)
from grifo.core.textfilter import filter_actions
from grifo.services.palette_service import CHATGPT_FOOTER, USAGE_URL
from grifo.services.worker import run_in_background
from grifo.ui.palette.result_view import ResultView

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 560, 440
STRIP_CHARS = 60
NO_TEXT = "No text selected — select some text and press the shortcut again."
UNEXPECTED = "Something went wrong. Try again."
_KEY_ROLE = Qt.ItemDataRole.UserRole
_CURSOR_OFFSET = 12

_STYLE = """
#palette { border: 1px solid palette(mid); }
#strip, #empty, #footer { color: palette(placeholder-text); }
#actionName, #resultTitle, #blockLabel { font-weight: 600; }
#actionDescription { color: palette(placeholder-text); }
#aiTag {
    border: 1px solid palette(mid); border-radius: 4px; padding: 0 6px; font-size: 11px;
}
QWidget[selected="true"] QLabel, QWidget[selected="true"] #actionDescription {
    color: palette(highlighted-text);
}
QWidget[selected="true"] #aiTag { border-color: palette(highlighted-text); }
#usageLink { border: none; color: palette(link); text-decoration: underline; padding: 0; }
"""


def strip_text(text: str) -> str:
    """Summarize the selected text for the strip above the list.

    Args:
        text: The selected text.

    Returns:
        The first 60 characters on one line (with "…" if longer) followed by
        "· N characters", or the no-text message.
    """
    if not text.strip():
        return NO_TEXT
    flat = " ".join(text.split())
    preview = flat if len(flat) <= STRIP_CHARS else flat[:STRIP_CHARS] + "…"
    count = len(text)
    unit = "character" if count == 1 else "characters"
    return f"{preview}  · {count} {unit}"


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


class ActionRow(QWidget):
    """One row of the list: name, description and an "AI" tag for AI actions."""

    def __init__(self, action: Action):
        """Create the row.

        Args:
            action: The action shown.
        """
        super().__init__()
        name = QLabel(action.name, objectName="actionName")
        self.description = QLabel(action.description, objectName="actionDescription")
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(name)
        texts.addWidget(self.description)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addLayout(texts, 1)
        self.tag: QLabel | None = None
        if action.kind == Kind.AI:
            self.tag = QLabel("AI", objectName="aiTag")
            layout.addWidget(self.tag, 0, Qt.AlignmentFlag.AlignVCenter)


class PaletteWindow(QWidget):
    """The pop-up with the actions for the selected text.

    Everything it does goes through the injected callables, so it can be tested without
    Windows or the network.

    Attributes:
        result_view: The result screen being shown, or `None` on the list.
    """

    def __init__(
        self,
        actions: list[Action],
        text: str,
        run: Callable[[str, str], Result],
        copy: Callable[[str], None],
        replace: Callable[[str, Callable[[], None]], None],
        open_url: Callable[[str], None],
        open_settings: Callable[[], None],
        footer_text: str = "",
    ):
        """Create the palette.

        Args:
            actions: All the actions, in display order.
            text: The selected text (may be empty).
            run: Blocking call `(action key, text) -> Result`; it runs on a pool thread.
            copy: Puts a text on the clipboard.
            replace: `(text, hide)`: pastes a text over the selection in the previous
                program, calling `hide` first so the focus goes back there.
            open_url: Opens an address in the browser.
            open_settings: Opens the settings window.
            footer_text: `CHATGPT_FOOTER`, `"AI: <model>"` or `""`.
        """
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setObjectName("palette")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(_STYLE)
        self.setWindowTitle("Grifo")
        self.resize(WIDTH, HEIGHT)
        self._actions = actions
        self._text = text
        self._run = run
        self._copy = copy
        self._replace = replace
        self._open_url = open_url
        self._open_settings = open_settings
        self._busy = False
        self.result_view: ResultView | None = None

        self.search = QLineEdit(placeholderText="Search actions…")
        self.search.installEventFilter(self)
        self.search.textChanged.connect(self._refresh)
        self.strip = QLabel(strip_text(text), objectName="strip")
        self.list = QListWidget()
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.itemActivated.connect(lambda item: self._activate(item))
        self.list.itemDoubleClicked.connect(lambda item: self._activate(item))
        self.list.currentItemChanged.connect(self._mark_selected)
        self.empty = QLabel(objectName="empty", alignment=Qt.AlignmentFlag.AlignCenter)
        self.empty.hide()

        self.footer = QLabel(objectName="footer")
        self.usage_button = QPushButton("Manage usage", objectName="usageLink")
        self.usage_button.setFlat(True)
        self.usage_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.usage_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.usage_button.clicked.connect(lambda: self._open_url(USAGE_URL))
        footer = QHBoxLayout()
        footer.addWidget(self.footer)
        footer.addWidget(self.usage_button)
        footer.addStretch(1)
        self._set_footer(footer_text)

        self.list_page = QWidget()
        page = QVBoxLayout(self.list_page)
        page.setContentsMargins(0, 0, 0, 0)
        page.addWidget(self.search)
        page.addWidget(self.strip)
        page.addWidget(self.list, 1)
        page.addWidget(self.empty, 1)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.list_page)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.addWidget(self.stack, 1)
        layout.addLayout(footer)
        self._refresh()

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

    def _refresh(self) -> None:
        """Fill the list with the actions that match the search, first one selected."""
        query = self.search.text()
        matches = filter_actions(self._actions, query)
        self.list.clear()
        for action in matches:
            item = QListWidgetItem()
            item.setData(_KEY_ROLE, action.key)
            row = ActionRow(action)
            item.setSizeHint(row.sizeHint())
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
        if matches:
            self.list.setCurrentRow(0)
            self._mark_selected(self.list.item(0), None)
        self.empty.setText(f"No actions found for “{query.strip()}”")
        self.list.setVisible(bool(matches))
        self.empty.setVisible(not matches)

    def _mark_selected(
        self, current: QListWidgetItem | None, previous: QListWidgetItem | None
    ) -> None:
        """Restyle the rows so the selected one is readable on the highlight color.

        Args:
            current: The newly selected item.
            previous: The item selected before.
        """
        for item, selected in ((previous, False), (current, True)):
            row = self.list.itemWidget(item) if item is not None else None
            if row is not None:
                row.setProperty("selected", selected)
                row.style().unpolish(row)
                row.style().polish(row)
                for child in row.findChildren(QLabel):
                    child.style().unpolish(child)
                    child.style().polish(child)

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
        """Find an action by key.

        Args:
            key: The action key.

        Returns:
            The action.
        """
        return next(a for a in self._actions if a.key == key)

    def _activate(self, item: QListWidgetItem | None = None) -> None:
        """Run the chosen action in the background, showing that it is running.

        Does nothing without text, without a selection, or while another action runs.

        Args:
            item: The item picked; defaults to the current one.
        """
        item = item or self.list.currentItem()
        if item is None or not self.has_text or self._busy:
            return
        action = self._action(item.data(_KEY_ROLE))
        self._busy = True
        row = self.list.itemWidget(item)
        row.description.setText("Thinking…" if action.kind == Kind.AI else "Running…")
        run_in_background(
            self._run,
            action.key,
            self._text,
            on_done=lambda result: self._finished(action, result),
            on_error=lambda exc: self._finished(action, exc),
        )

    def _finished(self, action: Action, outcome: Result | Exception) -> None:
        """Show what the action returned (ignored if the palette was closed meanwhile).

        Args:
            action: The action that ran.
            outcome: Its result, or the exception it raised.
        """
        self._busy = False
        if not self.isVisible():
            return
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
        self._drop_result_view()
        self.result_view = ResultView(
            title,
            outcome,
            copy=self._copy,
            replace=lambda text: self._do_replace(title, text),
            back=self.back,
            open_url=self._open_url,
            open_settings=self._go_to_settings,
        )
        self.stack.addWidget(self.result_view)
        self.stack.setCurrentWidget(self.result_view)
        self.result_view.buttons[0].setFocus()  # every result screen has at least Back

    def _drop_result_view(self) -> None:
        """Remove the current result screen, if any."""
        if self.result_view is not None:
            self.stack.removeWidget(self.result_view)
            self.result_view.deleteLater()
            self.result_view = None

    def back(self) -> None:
        """Go back to the action list with an empty search."""
        self._drop_result_view()
        self.stack.setCurrentWidget(self.list_page)
        self.search.clear()
        self._refresh()
        self.search.setFocus()

    def _do_replace(self, title: str, text: str) -> None:
        """Replace the selection and close, or show why it could not.

        Args:
            title: The action name, for the error screen.
            text: The text to paste.
        """
        try:
            self._replace(text, self.hide)
        except ActionError as exc:
            self.show()
            self.show_result(title, exc)
            return
        self.close()

    def _go_to_settings(self) -> None:
        """Open the settings window and close the palette."""
        self._open_settings()
        self.close()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        """Let the search field drive the list with the arrow keys, Enter and Esc.

        Args:
            watched: The object that received the event.
            event: The event.

        Returns:
            `True` if the event was handled here.
        """
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                self._move(1)
                return True
            if key == Qt.Key.Key_Up:
                self._move(-1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._activate()
                return True
            if key == Qt.Key.Key_Escape:
                self.close()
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
        return super().event(event)

    def show_near_cursor(self) -> None:
        """Show the window next to the mouse cursor, inside that screen, focused."""
        anchor = QCursor.pos()
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        self.move(place_within(anchor, self.size(), screen.availableGeometry()))
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.setFocus()
