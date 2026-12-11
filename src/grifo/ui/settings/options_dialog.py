"""The Options dialog of one action: its model, its shortcut, what happens next, the bar."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from grifo.core.bar import BAR_FULL
from grifo.core.shortcuts import THEN_REPLACE, THEN_SHOW, ActionHotkey
from grifo.services.worker import run_in_background

log = logging.getLogger(__name__)

THEN_LABELS = ((THEN_SHOW, "Show result"), (THEN_REPLACE, "Replace selection"))
HELP = "Global shortcuts work in every program and override that program's own shortcut."
UNSUPPORTED = (
    "Grifo can't use this shortcut. Use Ctrl, Alt, Shift or Win with a letter, a digit, "
    "F1–F24, Space, Enter or Tab."
)
DEFAULT_MODEL = "Default"
DEFAULT_MODEL_HINT = "Default (the model chosen in the AI tab)"
KIND_AI = "AI · sends the text to the model below"
KIND_LOCAL = "Local · runs on this computer, no AI"
MODEL_HELP = "The AI model this action uses; Default follows the AI tab."
CHATGPT = "chatgpt"
IN_BAR = "Show in the selection bar"

ModelList = list[tuple[str, str]]


@dataclass(frozen=True)
class ActionOptions:
    """What an action's Options dialog edits.

    Attributes:
        hotkey: The action's global shortcut, or `None` for none.
        model: The model this action uses with the current provider; `""` follows the AI
            tab.
        in_bar: Whether the action has an icon in the selection bar.
    """

    hotkey: ActionHotkey | None = None
    model: str = ""
    in_bar: bool = False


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


class ActionOptionsDialog(QDialog):
    """Edits one action's model, global shortcut and what to do with the result.

    Attributes:
        kind: Says whether the action uses the AI or runs locally.
        model_box: The model list (ChatGPT): "Default" plus the plan's models, loaded in
            the background; `None` for the compatible provider or a local action.
        model_field: The model name (compatible provider); `None` otherwise.
        keys: Records the key combination; empty means no shortcut.
        then: Show result or Replace selection (enabled once there is a shortcut).
        in_bar: Shows the action in the selection bar (disabled while the bar is full).
        bar_full: Says the bar is full, when it is and the action is not in it.
        problem: Says why a recorded shortcut cannot be used.
        save_button: Accepts (disabled while the recorded shortcut is unusable).
        remove_button: Clears the shortcut (shown while there is one).
        cancel_button: Closes without changes.
        answer: What the user chose once the dialog closed (`None` on Cancel).
    """

    def __init__(
        self,
        action_name: str,
        current: ActionOptions,
        valid: Callable[[str], bool],
        parent: QWidget | None = None,
        provider: str = CHATGPT,
        uses_ai: bool = True,
        models: ModelList | None = None,
        load_models: Callable[[], ModelList] | None = None,
        on_models: Callable[[ModelList], None] | None = None,
        bar_full: bool = False,
    ):
        """Build the dialog, filled in with the action's current options.

        Args:
            action_name: The action the options belong to.
            current: Its current model and shortcut.
            valid: Tells whether Grifo can register a shortcut text.
            parent: The parent window.
            provider: The provider chosen in Settings (`chatgpt` or `compatible`).
            uses_ai: Whether the action calls the AI; local actions have no Model.
            models: The ChatGPT models already loaded, or `None` to load them.
            load_models: Lists the ChatGPT models (blocking; runs on a pool thread).
            on_models: Receives the loaded list, so the next dialog needs no request.
            bar_full: Whether the selection bar holds as many icons as it can.
        """
        super().__init__(parent)
        self.setWindowTitle(f"Grifo — Options for {action_name}")
        self.setMinimumWidth(440)
        self._valid = valid
        self._current = current
        self._on_models = on_models
        self._open = True  # False once closed: a late model list must not touch it
        self.answer: ActionOptions | None = None
        self.model_box: QComboBox | None = None
        self.model_field: QLineEdit | None = None
        if uses_ai and provider == CHATGPT:
            self.model_box = QComboBox()
            self._fill_models(models or [])
            if models is None and load_models is not None:
                run_in_background(
                    load_models, on_done=self._models_loaded, on_error=self._models_failed
                )
        elif uses_ai:
            self.model_field = QLineEdit(current.model, placeholderText=DEFAULT_MODEL_HINT)
        self.keys = QKeySequenceEdit()
        self.keys.setMaximumSequenceLength(1)
        self.keys.setClearButtonEnabled(True)
        if current.hotkey is not None and current.hotkey.hotkey:
            self.keys.setKeySequence(from_hotkey_text(current.hotkey.hotkey))
        self.then = QComboBox()
        for value, label in THEN_LABELS:
            self.then.addItem(label, value)
        then = current.hotkey.then if current.hotkey is not None else ""
        self.then.setCurrentIndex(max(self.then.findData(then), 0))
        self.problem = QLabel(objectName="hotkeyError")
        self.problem.setWordWrap(True)
        help_text = QLabel(HELP, objectName="apiHelp")
        help_text.setWordWrap(True)
        self.in_bar = QCheckBox(IN_BAR)
        self.in_bar.setChecked(current.in_bar)
        full = bar_full and not current.in_bar
        self.in_bar.setEnabled(not full)
        self.bar_full = QLabel(BAR_FULL, objectName="apiHelp")
        self.bar_full.setWordWrap(True)
        self.bar_full.setVisible(full)

        self.save_button = QPushButton("Save")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        self.remove_button = QPushButton("Remove shortcut")
        self.remove_button.clicked.connect(self.keys.clear)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.remove_button)
        buttons.addStretch(1)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.cancel_button)

        form = QFormLayout()
        self.kind = QLabel(KIND_AI if uses_ai else KIND_LOCAL, objectName="kindLabel")
        form.addRow("Type", self.kind)
        model_widget = self.model_box or self.model_field
        if model_widget is not None:
            form.addRow("Model", model_widget)
            model_help = QLabel(MODEL_HELP, objectName="apiHelp")
            model_help.setWordWrap(True)
            form.addRow("", model_help)
        form.addRow("Shortcut", self.keys)
        form.addRow("", self.problem)
        form.addRow("Then", self.then)
        form.addRow("Bar", self.in_bar)
        form.addRow("", self.bar_full)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addLayout(form)
        layout.addWidget(help_text)
        layout.addLayout(buttons)

        self.keys.keySequenceChanged.connect(self._check)
        self._check()

    def _fill_models(self, models: ModelList) -> None:
        """Fill the model list, keeping the current choice selected.

        A saved model missing from the list stays as its own item, so opening the dialog
        never changes it.

        Args:
            models: `(slug, display name)` pairs.
        """
        assert self.model_box is not None
        wanted = self.model_box.currentData() if self.model_box.count() else self._current.model
        self.model_box.clear()
        self.model_box.addItem(DEFAULT_MODEL, "")
        for slug, name in models:
            self.model_box.addItem(name, slug)
        if wanted and self.model_box.findData(wanted) < 0:
            self.model_box.addItem(wanted, wanted)
        self.model_box.setCurrentIndex(max(self.model_box.findData(wanted or ""), 0))

    def _models_loaded(self, models: ModelList) -> None:
        """Show the models loaded in the background and hand them to `on_models`.

        Args:
            models: `(slug, display name)` pairs.
        """
        if self._on_models is not None:
            self._on_models(models)
        if self._open:  # only the ChatGPT model list loads in the background
            self._fill_models(models)

    def _models_failed(self, exc: Exception) -> None:
        """Keep the list as it is (Default and the saved model) when loading fails.

        Args:
            exc: The failure (only its type is logged).
        """
        log.info("Could not list the models: %s", type(exc).__name__)

    def done(self, result: int) -> None:
        """Close the dialog and stop updating it.

        Args:
            result: The dialog result (accepted or rejected).
        """
        self._open = False
        super().done(result)

    def model_text(self) -> str:
        """Return the chosen model.

        Returns:
            The model, or `""` for Default (and for local actions).
        """
        if self.model_box is not None:
            return self.model_box.currentData() or ""
        if self.model_field is not None:
            return self.model_field.text().strip()
        return ""

    def hotkey_text(self) -> str:
        """Return the recorded shortcut in Grifo's text.

        Returns:
            E.g. `ctrl+shift+k`, or `""` when nothing is recorded.
        """
        return to_hotkey_text(self.keys.keySequence())

    def _check(self, *_: object) -> None:
        """Enable Save unless the shortcut is unusable; Then only with a usable one.

        Args:
            *_: The new key sequence, when called by a signal (unused).
        """
        text = self.hotkey_text()
        usable = bool(text) and self._valid(text)
        self.problem.setText(UNSUPPORTED if text and not usable else "")
        self.problem.setVisible(bool(text) and not usable)
        self.save_button.setEnabled(usable or not text)
        self.then.setEnabled(usable)
        self.remove_button.setVisible(bool(text))

    def _save(self) -> None:
        """Close with the chosen model and shortcut."""
        text = self.hotkey_text()
        hotkey = ActionHotkey(text, self.then.currentData()) if text else None
        self.answer = ActionOptions(hotkey, self.model_text(), self.in_bar.isChecked())
        self.accept()


def ask_for_options(
    action_name: str,
    current: ActionOptions,
    valid: Callable[[str], bool],
    parent: QWidget | None,
    **kwargs: object,
) -> ActionOptions | None:
    """Show the Options dialog and wait for the user.

    Args:
        action_name: The action the options belong to.
        current: Its current model and shortcut.
        valid: Tells whether Grifo can register a shortcut text.
        parent: The parent window.
        **kwargs: `provider`, `uses_ai`, `models`, `load_models`, `on_models` and
            `bar_full`, as `ActionOptionsDialog` takes them.

    Returns:
        The new options, or `None` when the user cancelled.
    """
    dialog = ActionOptionsDialog(action_name, current, valid, parent, **kwargs)
    try:
        dialog.exec()
        return dialog.answer
    finally:
        dialog.deleteLater()
