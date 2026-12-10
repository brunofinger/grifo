"""The dialog that sets the global shortcut of one action and what to do with its result."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from grifo.core.shortcuts import THEN_REPLACE, THEN_SHOW, ActionHotkey

THEN_LABELS = ((THEN_SHOW, "Show result"), (THEN_REPLACE, "Replace selection"))
HELP = "Global shortcuts work in every program and override that program's own shortcut."
UNSUPPORTED = (
    "Grifo can't use this shortcut. Use Ctrl, Alt, Shift or Win with a letter, a digit, "
    "F1–F24, Space, Enter or Tab."
)
REMOVED = ActionHotkey("")  # the answer when the user removes the shortcut


def to_hotkey_text(sequence: QKeySequence) -> str:
    """Turn a recorded key combination into Grifo's shortcut text.

    Args:
        sequence: What the key recorder captured (only its first combination is used).

    Returns:
        E.g. `ctrl+shift+k` (`win` for the Windows key), or `""` when nothing was
        recorded. The text may still be one `parse_hotkey` rejects (e.g. `ctrl+,`).
    """
    if sequence.isEmpty():
        return ""
    first = QKeySequence(sequence[0])
    shown = first.toString(QKeySequence.SequenceFormat.PortableText)
    return shown.replace("Meta", "Win").lower()


def from_hotkey_text(text: str) -> QKeySequence:
    """Turn Grifo's shortcut text into a key sequence the recorder can show.

    Args:
        text: E.g. `win+shift+s`.

    Returns:
        The key sequence (Qt calls the Windows key Meta).
    """
    parts = [part.strip() for part in text.split("+")]
    return QKeySequence("+".join("Meta" if p.lower() == "win" else p for p in parts))


class ShortcutDialog(QDialog):
    """Records a shortcut for one action and asks what to do with the result.

    Attributes:
        keys: Records the key combination.
        then: Show result or Replace selection (enabled once there is a shortcut).
        problem: Says why a recorded shortcut cannot be used.
        save_button: Accepts the shortcut (disabled while there is none or it is unusable).
        remove_button: Removes the action's shortcut.
        cancel_button: Closes without changes.
        answer: What the user chose once the dialog closed (`None` on Cancel).
    """

    def __init__(
        self,
        action_name: str,
        current: ActionHotkey | None,
        valid: Callable[[str], bool],
        parent: QWidget | None = None,
    ):
        """Build the dialog, filled in with the current shortcut.

        Args:
            action_name: The action the shortcut runs.
            current: Its current shortcut, or `None`.
            valid: Tells whether Grifo can register a shortcut text.
            parent: The parent window.
        """
        super().__init__(parent)
        self.setWindowTitle(f"Grifo — Shortcut for {action_name}")
        self.setMinimumWidth(420)
        self._valid = valid
        self.answer: ActionHotkey | None = None
        self.keys = QKeySequenceEdit()
        self.keys.setMaximumSequenceLength(1)
        self.keys.setClearButtonEnabled(True)
        if current is not None and current.hotkey:
            self.keys.setKeySequence(from_hotkey_text(current.hotkey))
        self.then = QComboBox()
        for value, label in THEN_LABELS:
            self.then.addItem(label, value)
        self.then.setCurrentIndex(max(self.then.findData(current.then if current else ""), 0))
        self.problem = QLabel(objectName="hotkeyError")
        self.problem.setWordWrap(True)
        intro = QLabel(f"Press the keys that run “{action_name}”.")
        intro.setWordWrap(True)
        help_text = QLabel(HELP, objectName="apiHelp")
        help_text.setWordWrap(True)

        self.save_button = QPushButton("Save")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        self.remove_button = QPushButton("Remove shortcut")
        self.remove_button.setVisible(current is not None and bool(current.hotkey))
        self.remove_button.clicked.connect(self._remove)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.remove_button)
        buttons.addStretch(1)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.cancel_button)

        form = QFormLayout()
        form.addRow("Shortcut", self.keys)
        form.addRow("", self.problem)
        form.addRow("Then", self.then)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(help_text)
        layout.addLayout(buttons)

        self.keys.keySequenceChanged.connect(self._check)
        self._check()

    def hotkey_text(self) -> str:
        """Return the recorded shortcut in Grifo's text.

        Returns:
            E.g. `ctrl+shift+k`, or `""` when nothing is recorded.
        """
        return to_hotkey_text(self.keys.keySequence())

    def _check(self, *_: object) -> None:
        """Enable Save and Then only for a shortcut Grifo can use; say why otherwise.

        Args:
            *_: The new key sequence, when called by a signal (unused).
        """
        text = self.hotkey_text()
        usable = bool(text) and self._valid(text)
        self.problem.setText(UNSUPPORTED if text and not usable else "")
        self.problem.setVisible(bool(text) and not usable)
        self.save_button.setEnabled(usable)
        self.then.setEnabled(usable)

    def _save(self) -> None:
        """Close with the recorded shortcut."""
        self.answer = ActionHotkey(self.hotkey_text(), self.then.currentData())
        self.accept()

    def _remove(self) -> None:
        """Close saying the shortcut is removed."""
        self.answer = REMOVED
        self.accept()


def ask_for_shortcut(
    action_name: str,
    current: ActionHotkey | None,
    valid: Callable[[str], bool],
    parent: QWidget | None,
) -> ActionHotkey | None:
    """Show the dialog and wait for the user.

    Args:
        action_name: The action the shortcut runs.
        current: Its current shortcut, or `None`.
        valid: Tells whether Grifo can register a shortcut text.
        parent: The parent window.

    Returns:
        The new shortcut; `REMOVED` (an empty shortcut) when the user removed it; `None`
        when they cancelled.
    """
    dialog = ShortcutDialog(action_name, current, valid, parent)
    try:
        dialog.exec()
        return dialog.answer
    finally:
        dialog.deleteLater()
