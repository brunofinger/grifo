"""The notice shown once, after the first sign-in with the ChatGPT plan (OpenAI guideline)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from grifo.services.palette_service import USAGE_URL

TITLE = "You're using your ChatGPT plan"
BODY = (
    "Grifo's requests use your ChatGPT plan. You can limit or track this usage in your "
    "ChatGPT settings."
)


class ChatGPTWelcome(QDialog):
    """Tells the user that Grifo uses their ChatGPT plan, with a link to manage usage.

    Attributes:
        got_it: The "Got it" button.
        manage_usage: The "Manage usage" button.
    """

    def __init__(self, open_url: Callable[[str], None], parent: QWidget | None = None):
        """Create the notice.

        Args:
            open_url: Opens an address in the browser.
            parent: Parent window.
        """
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        title = QLabel(TITLE, objectName="welcomeTitle")
        body = QLabel(BODY)
        body.setWordWrap(True)
        self.manage_usage = QPushButton("Manage usage")
        self.got_it = QPushButton("Got it")
        self.got_it.setDefault(True)
        self.manage_usage.clicked.connect(lambda: (open_url(USAGE_URL), self.accept()))
        self.got_it.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.manage_usage)
        buttons.addWidget(self.got_it)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(body)
        layout.addLayout(buttons)
        self.setMinimumWidth(380)
