"""The dialog that creates or edits a custom action: name, description, icon, instruction."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from grifo.core.actions import DEFAULT_CUSTOM_ICON, CustomAction
from grifo.services.settings_service import MAX_DESCRIPTION, MAX_NAME
from grifo.ui import theme
from grifo.ui.icon import available_icons, icon_pixmap

NEW_TITLE = "New action"
EDIT_TITLE = "Edit action"
INSTRUCTION_PLACEHOLDER = "e.g. Rewrite the text below as a short, polite email reply."
INSTRUCTION_HELP = "The AI gets this instruction followed by the selected text."
PLACEHOLDER_HELP = (
    "Placeholders: {clipboard} — what you had copied; {ask} — Grifo asks you when the action runs."
)
ICON_SIZE = 18


@dataclass(frozen=True)
class ActionFields:
    """What the user typed in the dialog (trimmed and checked by the settings service).

    Attributes:
        name: Name shown in the list.
        description: Text under the name; may be empty.
        instructions: The task sent to the AI.
        icon: Icon name.
    """

    name: str
    description: str
    instructions: str
    icon: str


class ActionDialog(QDialog):
    """Asks for the fields of a custom action.

    Save stays disabled until the action has a name and an instruction.

    Attributes:
        name: The name field.
        description: The description field.
        icon: The icon choice.
        instructions: The instruction field.
        save_button: Accepts the dialog.
        cancel_button: Closes it without changes.
    """

    def __init__(self, action: CustomAction | None = None, parent: QWidget | None = None):
        """Build the dialog, filled in when editing.

        Args:
            action: The action to edit, or `None` for a new one.
            parent: The parent window.
        """
        super().__init__(parent)
        self.setWindowTitle(f"Grifo — {EDIT_TITLE if action else NEW_TITLE}")
        self.setMinimumWidth(460)
        self.name = QLineEdit(action.name if action else "")
        self.name.setMaxLength(MAX_NAME)
        self.name.setPlaceholderText("e.g. Email reply")
        self.description = QLineEdit(action.description if action else "")
        self.description.setMaxLength(MAX_DESCRIPTION)
        self.description.setPlaceholderText("Optional: shown under the name")
        self.icon = QComboBox()
        self.icon.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        color = theme.current().muted
        for name in available_icons():
            pixmap = icon_pixmap(name, color, ICON_SIZE, self.devicePixelRatioF())
            self.icon.addItem(QIcon(pixmap), name.replace("-", " "), name)
        chosen = self.icon.findData(action.icon if action else DEFAULT_CUSTOM_ICON)
        self.icon.setCurrentIndex(max(chosen, 0))
        self.instructions = QPlainTextEdit(action.instructions if action else "")
        self.instructions.setPlaceholderText(INSTRUCTION_PLACEHOLDER)
        self.instructions.setMinimumHeight(120)
        help_text = QLabel(f"{INSTRUCTION_HELP}\n{PLACEHOLDER_HELP}", objectName="apiHelp")
        help_text.setWordWrap(True)

        self.save_button = QPushButton("Save")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.accept)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.cancel_button)

        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Description", self.description)
        form.addRow("Icon", self.icon)
        form.addRow("Instruction", self.instructions)
        form.addRow("", help_text)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addLayout(form)
        layout.addLayout(buttons)

        self.name.textChanged.connect(self._check)
        self.instructions.textChanged.connect(self._check)
        self._check()

    def _check(self, *_: object) -> None:
        """Enable Save only when the name and the instruction are not blank.

        Args:
            *_: The changed text, when called by a signal (unused).
        """
        filled = bool(self.name.text().strip() and self.instructions.toPlainText().strip())
        self.save_button.setEnabled(filled)

    def fields(self) -> ActionFields:
        """Read what is in the dialog.

        Returns:
            The fields, as typed.
        """
        return ActionFields(
            name=self.name.text(),
            description=self.description.text(),
            instructions=self.instructions.toPlainText(),
            icon=self.icon.currentData(),
        )


def ask_for_action(action: CustomAction | None, parent: QWidget | None) -> ActionFields | None:
    """Show the dialog and wait for the user.

    Args:
        action: The action to edit, or `None` for a new one.
        parent: The parent window.

    Returns:
        The fields when the user saved, `None` when they cancelled.
    """
    dialog = ActionDialog(action, parent)
    try:
        return dialog.fields() if dialog.exec() == QDialog.DialogCode.Accepted else None
    finally:
        dialog.deleteLater()
