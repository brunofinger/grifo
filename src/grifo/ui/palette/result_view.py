"""Result screen of the palette: one text, several labeled texts, or an error."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from grifo.core.actions import ActionError, MultiResult, TextResult
from grifo.services.palette_service import USAGE_URL
from grifo.services.speech import Speaker

COPIED_MS = 1500
REPLACE = "Replace"
PASTE = "Paste"
READ_ALOUD = "Read aloud"
STOP_READING = "Stop reading"
CHANGE_HINT = "Change it… e.g. shorter, more friendly"
CHANGING = "Thinking…"
UNDO_HINT = "Ctrl+Z for the version before"


class ResultView(QWidget):
    """Shows what an action returned, with the buttons that fit it.

    Attributes:
        buttons: The bottom-row buttons, in display order (for tests and focus).
        copy_buttons: Every Copy button, in display order.
        speak_button: Reads a text result aloud or stops (bottom left), or `None`.
        change_field: Where the user types how to change a text result, or `None`.
        change_asked: Sent with what the user typed, to change the text.
        undo_asked: Sent to go back to the version before the last change (Ctrl+Z).

    The last two are signals, not callbacks kept here: those would hold the palette, which
    holds this view, and a closed palette would stay in memory with its text.
    """

    change_asked = Signal(str)
    undo_asked = Signal()

    def __init__(
        self,
        title: str,
        outcome: TextResult | MultiResult | ActionError,
        *,
        copy: Callable[[str], None],
        replace: Callable[[str], None],
        back: Callable[[], None],
        open_url: Callable[[str], None],
        open_settings: Callable[[], None],
        replace_label: str = REPLACE,
        speaker: Speaker | None = None,
        speech_failed: Callable[[ActionError], None] = lambda error: None,
        changeable: bool = False,
        can_undo: bool = False,
        parent: QWidget | None = None,
    ):
        """Build the view for one outcome.

        Args:
            title: The action name.
            outcome: The result, or the error to show.
            copy: Puts a text on the clipboard.
            replace: Replaces the selection with a text (or pastes it at the cursor).
            back: Goes back to the action list.
            open_url: Opens an address in the browser.
            open_settings: Opens the settings window.
            replace_label: What the button that calls `replace` says.
            speaker: Reads a text result aloud; `None` leaves the button out.
            speech_failed: Shows why the text cannot be read aloud.
            changeable: Whether a text result gets the field that changes it.
            can_undo: Whether there is a version before, so the view says so.
            parent: The Qt parent. Pass it here rather than relying on a later
                `addWidget`: that does not hand ownership to Qt in PySide, so Python and the
                parent would both try to delete the view.
        """
        super().__init__(parent)
        self._copy = copy
        self.buttons: list[QPushButton] = []
        self.copy_buttons: list[QPushButton] = []
        self.title = QLabel(title, objectName="resultTitle")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.title)
        bottom = QHBoxLayout()
        self.speak_button: QPushButton | None = None
        self.change_field: QLineEdit | None = None
        if speaker is not None and isinstance(outcome, TextResult):
            self._add_speak(bottom, outcome.value, speaker, speech_failed)
        bottom.addStretch(1)

        if isinstance(outcome, TextResult):
            self.text = self._text_box(outcome.value)
            layout.addWidget(self.text, 1)
            if changeable:
                self._add_change(layout, can_undo)
            self._add_copy(bottom, outcome.value)
            replace_button = self._add_button(bottom, replace_label, lambda: replace(outcome.value))
            replace_button.setProperty("primary", True)
            shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
            shortcut.activated.connect(replace_button.click)
            shortcut = QShortcut(QKeySequence("Ctrl+Enter"), self)
            shortcut.activated.connect(replace_button.click)
        elif isinstance(outcome, MultiResult):
            layout.addWidget(self._blocks(outcome), 1)
        else:
            self.message = QLabel(str(outcome), objectName="errorMessage")
            self.message.setWordWrap(True)
            self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(self.message)
            layout.addStretch(1)
            self._add_error_button(bottom, outcome.kind, open_url, open_settings)

        self._add_button(bottom, "Back", back)
        QShortcut(QKeySequence(Qt.Key.Key_Backspace), self).activated.connect(back)
        layout.addLayout(bottom)

    def _text_box(self, value: str) -> QPlainTextEdit:
        """Create a read-only, selectable text box.

        Args:
            value: The text.

        Returns:
            The text box.
        """
        box = QPlainTextEdit(value)
        box.setReadOnly(True)
        return box

    def _add_change(self, layout: QVBoxLayout, can_undo: bool) -> None:
        """Add the field that changes the text, with its status and error lines.

        Args:
            layout: The view's layout.
            can_undo: Whether there is a version before.
        """
        self._idle_status = UNDO_HINT if can_undo else ""
        self.change_field = QLineEdit(placeholderText=CHANGE_HINT)
        self.change_field.installEventFilter(self)
        self.change_field.returnPressed.connect(self._send_change)
        self.change_status = QLabel(self._idle_status, objectName="favoritesHint")
        self.change_error = QLabel(objectName="errorMessage")
        self.change_error.setWordWrap(True)
        self.change_error.hide()
        layout.addWidget(self.change_field)
        layout.addWidget(self.change_status)
        layout.addWidget(self.change_error)
        # Only once it has a parent: shown before, it would be a window of its own, which
        # takes the focus and so closes the palette.
        self.change_status.setVisible(can_undo)
        QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(self.undo_asked)

    def _send_change(self) -> None:
        """Ask for the typed change (Enter); blank, or while one is running, does nothing."""
        assert self.change_field is not None  # connected only with the field
        typed = self.change_field.text().strip()
        if not typed or self.change_field.isReadOnly():
            return
        self.change_field.setReadOnly(True)
        self.change_error.hide()
        self.change_status.setText(CHANGING)
        self.change_status.show()
        self.change_asked.emit(typed)

    def change_failed(self, message: str) -> None:
        """Show why the change did not work, keeping the text and what was typed.

        Args:
            message: The reason.
        """
        assert self.change_field is not None  # only a view with the field asks for changes
        self.change_field.setReadOnly(False)
        self.change_status.setText(self._idle_status)
        self.change_status.setVisible(bool(self._idle_status))
        self.change_error.setText(message)
        self.change_error.show()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        """Keep the view's shortcuts right in the change field.

        Ctrl+Z: the field takes it for itself, so once no typing is left to undo, it brings
        the version before from here. Backspace: a read-only field (while a change runs)
        lets it through to Back, so it is claimed for the field.

        Args:
            watched: The object that received the event.
            event: The event.

        Returns:
            `True` if the event was handled here.
        """
        assert self.change_field is not None  # the only object this filter is installed on
        kind = event.type()
        if kind == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Backspace:
            event.accept()
            return True
        if (
            kind == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Z
            and event.modifiers() == Qt.KeyboardModifier.ControlModifier
            and not self.change_field.isUndoAvailable()
        ):
            self.undo_asked.emit()
            return True
        return super().eventFilter(watched, event)

    def _add_button(
        self, row: QHBoxLayout, label: str, on_click: Callable[[], None]
    ) -> QPushButton:
        """Add a button to the bottom row.

        Args:
            row: The bottom row.
            label: Button text.
            on_click: Called on click.

        Returns:
            The button.
        """
        button = QPushButton(label)
        button.clicked.connect(on_click)
        row.addWidget(button)
        self.buttons.append(button)
        return button

    def _add_speak(
        self,
        row: QHBoxLayout,
        value: str,
        speaker: Speaker,
        failed: Callable[[ActionError], None],
    ) -> None:
        """Add the button that reads the text aloud, or stops whatever is being read.

        Args:
            row: The bottom row.
            value: The text it reads.
            speaker: The speaker.
            failed: Shows why the text cannot be read aloud.
        """
        self.speak_button = QPushButton()

        def clicked() -> None:
            """Speak or stop."""
            if speaker.speaking:
                speaker.stop()
                return
            try:
                speaker.speak(value)
            except ActionError as exc:
                failed(exc)

        self.speak_button.clicked.connect(clicked)
        self._show_speaking(speaker.speaking)
        speaker.speaking_changed.connect(self._show_speaking)
        row.addWidget(self.speak_button)

    def _show_speaking(self, speaking: bool) -> None:
        """Make the button say what it does now.

        Args:
            speaking: Whether a text is being read aloud.
        """
        assert self.speak_button is not None  # connected only with the button
        self.speak_button.setText(STOP_READING if speaking else READ_ALOUD)

    def _add_copy(self, row: QHBoxLayout, value: str, bottom: bool = True) -> QPushButton:
        """Add a Copy button that shows "Copied" for a moment after a click.

        Args:
            row: Where to put the button.
            value: The text it copies.
            bottom: Whether the button belongs to the bottom row.

        Returns:
            The button.
        """
        button = QPushButton("Copy")

        def clicked() -> None:
            """Copy and show the confirmation."""
            self._copy(value)
            button.setText("Copied")
            QTimer.singleShot(COPIED_MS, button, lambda: button.setText("Copy"))

        button.clicked.connect(clicked)
        row.addWidget(button)
        self.copy_buttons.append(button)
        if bottom:
            self.buttons.append(button)
        return button

    def _blocks(self, outcome: MultiResult) -> QScrollArea:
        """Create one block per item: bold label, text and its own Copy button.

        Args:
            outcome: The multi-text result.

        Returns:
            A scroll area with the blocks.
        """
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(6)
        for item in outcome.items:
            header = QHBoxLayout()
            header.addWidget(QLabel(item.label, objectName="blockLabel"), 1)
            self._add_copy(header, item.value, bottom=False)
            column.addLayout(header)
            text = QLabel(item.value, objectName="blockText")
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            column.addWidget(text)
        column.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        return scroll

    def _add_error_button(
        self,
        row: QHBoxLayout,
        kind: str,
        open_url: Callable[[str], None],
        open_settings: Callable[[], None],
    ) -> None:
        """Add the button that helps with this kind of error, if any.

        Args:
            row: The bottom row.
            kind: The `ActionError.kind`.
            open_url: Opens an address in the browser.
            open_settings: Opens the settings window.
        """
        if kind == "not_configured":
            self._add_button(row, "Open Settings", open_settings)
        elif kind == "sign_in":
            self._add_button(row, "Sign in with ChatGPT", open_settings)
        elif kind == "usage_limit":
            button = self._add_button(row, "Manage usage", lambda: open_url(USAGE_URL))
            button.setDefault(True)
