"""The dialog that creates or edits a custom action: an AI instruction or a link."""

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
NEW_LINK_TITLE = "New link"
EDIT_LINK_TITLE = "Edit link"
LINK_PLACEHOLDER = "e.g. https://www.youtube.com/results?search_query={text}"
LINK_HELP = "Opens in the browser, with the selected text where {text} is."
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
        instructions: The task sent to the AI; `""` for a link.
        icon: Icon name.
        url: The link of a link action; `""` for an AI action.
    """

    name: str
    description: str
    instructions: str
    icon: str
    url: str = ""


class ActionDialog(QDialog):
    """Asks for the fields of a custom action: an AI instruction, or a link.

    Save stays disabled until the action has a name and an instruction (or a link).

    Attributes:
        link: Whether this is a link action (a Link field instead of the instruction).
        name: The name field.
        description: The description field.
        icon: The icon choice.
        instructions: The instruction field (hidden for a link).
        url: The link field (hidden for an AI action).
        save_button: Accepts the dialog.
        cancel_button: Closes it without changes.
    """

    def __init__(
        self,
        action: CustomAction | None = None,
        parent: QWidget | None = None,
        link: bool = False,
    ):
        """Build the dialog, filled in when editing.

        Args:
            action: The action to edit, or `None` for a new one.
            parent: The parent window.
            link: Whether a new action is a link; an edited one is a link when it has one.
        """
        super().__init__(parent)
        self.link = bool(action.url) if action else link
        if self.link:
            title = EDIT_LINK_TITLE if action else NEW_LINK_TITLE
        else:
            title = EDIT_TITLE if action else NEW_TITLE
        self.setWindowTitle(f"Grifo — {title}")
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
        default_icon = "search" if self.link else DEFAULT_CUSTOM_ICON
        chosen = self.icon.findData(action.icon if action else default_icon)
        self.icon.setCurrentIndex(max(chosen, 0))
        self.instructions = QPlainTextEdit(action.instructions if action else "")
        self.instructions.setPlaceholderText(INSTRUCTION_PLACEHOLDER)
        self.instructions.setMinimumHeight(120)
        self.url = QLineEdit(action.url if action else "")
        self.url.setPlaceholderText(LINK_PLACEHOLDER)
        help_lines = LINK_HELP if self.link else f"{INSTRUCTION_HELP}\n{PLACEHOLDER_HELP}"
        help_text = QLabel(help_lines, objectName="apiHelp")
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
        if self.link:
            form.addRow("Link", self.url)
            self.instructions.hide()
        else:
            form.addRow("Instruction", self.instructions)
            self.url.hide()
        form.addRow("", help_text)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addLayout(form)
        layout.addLayout(buttons)

        self.name.textChanged.connect(self._check)
        self.instructions.textChanged.connect(self._check)
        self.url.textChanged.connect(self._check)
        self._check()

    def _check(self, *_: object) -> None:
        """Enable Save only when the name and the instruction (or the link) are not blank.

        The link itself is checked on save, by the settings service.

        Args:
            *_: The changed text, when called by a signal (unused).
        """
        body = self.url.text() if self.link else self.instructions.toPlainText()
        filled = bool(self.name.text().strip() and body.strip())
        self.save_button.setEnabled(filled)

    def fields(self) -> ActionFields:
        """Read what is in the dialog.

        Returns:
            The fields, as typed.
        """
        return ActionFields(
            name=self.name.text(),
            description=self.description.text(),
            instructions="" if self.link else self.instructions.toPlainText(),
            icon=self.icon.currentData(),
            url=self.url.text() if self.link else "",
        )


def ask_for_action(
    action: CustomAction | None, parent: QWidget | None, link: bool = False
) -> ActionFields | None:
    """Show the dialog and wait for the user.

    Args:
        action: The action to edit, or `None` for a new one.
        parent: The parent window.
        link: Whether a new action is a link.

    Returns:
        The fields when the user saved, `None` when they cancelled.
    """
    dialog = ActionDialog(action, parent, link)
    try:
        return dialog.fields() if dialog.exec() == QDialog.DialogCode.Accepted else None
    finally:
        dialog.deleteLater()
