"""Settings window: General, AI and Actions tabs, with Save and Cancel below them."""

from __future__ import annotations

import dataclasses
import logging
import threading
from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from grifo.core.actions import ASK_KEY, COPY_KEY, Action, ActionError
from grifo.core.bar import ASK_NAME, COPY_NAME, MAX_BAR, bar_items, clean_program, current_bar
from grifo.core.catalog import all_actions
from grifo.core.recognize import IMPERIAL, METRIC
from grifo.core.screen import NO_OCR_LANGUAGE
from grifo.core.shortcuts import ACTION_PREFIX, PALETTE, SCREEN_TEXT
from grifo.services.palette_service import USAGE_URL
from grifo.services.settings_service import (
    API_KEY_ENV,
    SCREEN_TEXT_NAME,
    HotkeyError,
    Settings,
    SettingsService,
    SignInOutcome,
    add_language,
)
from grifo.services.speech import NO_VOICE
from grifo.services.worker import run_in_background
from grifo.ui import theme
from grifo.ui.settings.actions_tab import ActionsTab, AskFields, AskOptions, ConfirmDelete
from grifo.ui.settings.welcome import ChatGPTWelcome

log = logging.getLogger(__name__)

PROVIDERS = (("chatgpt", "ChatGPT (uses your plan)"), ("compatible", "OpenAI-compatible API"))
WAITING = "Waiting for sign-in in the browser…"
ENV_KEY_TEXT = f"Using the {API_KEY_ENV} environment variable"
UNSAVED_TEXT = "Save your changes to the settings?"
API_HELP = "Any OpenAI-compatible API, e.g. https://api.openai.com/v1 or http://localhost:11434/v1"
AUTOMATIC = "Automatic"
BAR_ON = "Show icons over the text you select"
BAR_HELP = (
    "Up to 5 icons. Add or take out other actions with “Show in the selection bar” in their "
    "Options, on the Actions tab."
)
BAR_NEVER_HINT = "One program per line, e.g. code.exe"
BAR_EMPTY = "No icons: only … shows."
UNITS = ((METRIC, "Metric (km, kg, °C)"), (IMPERIAL, "Imperial (mi, lb, °F)"))
UNITS_HELP = "Selected quantities like “5 mi” or “30 °C” are converted to these units."
VOICE_HELP = (
    "To hear another language, add its voice in Windows Settings → Time & language → Speech."
)
ONE_LANGUAGE_HELP = (
    "To read another language better, add it in Windows Settings → Time & language → "
    "Language & region."
)


def _message(exc: Exception) -> str:
    """Turn a failure into the text shown to the user.

    Args:
        exc: The exception.

    Returns:
        Its message, or a generic text for unexpected errors (logged by type only).
    """
    if isinstance(exc, ActionError):
        return str(exc)
    log.error("Settings operation failed: %s", type(exc).__name__)
    return "Something went wrong. Try again."


class SettingsWindow(QWidget):
    """The control panel. Every account and network operation runs on the worker.

    Attributes:
        welcome: The welcome notice, while it is open (for tests).
    """

    def __init__(
        self,
        service: SettingsService,
        open_url: Callable[[str], None],
        title_bar: Callable[[int, bool], None] | None = None,
        ask_to_save: Callable[[], str] | None = None,
        ask_fields: AskFields | None = None,
        confirm_delete: ConfirmDelete | None = None,
        ask_options: AskOptions | None = None,
        text_languages: list[tuple[str, str]] | None = None,
        voices: list[tuple[str, str]] | None = None,
    ):
        """Build the window from the current settings.

        Args:
            service: Settings service.
            open_url: Opens an address in the browser.
            title_bar: `(window handle, dark)`: matches the Windows title bar to the mode.
            ask_to_save: Asks what to do with unsaved changes when the window is closed;
                returns `save`, `discard` or `cancel`. Defaults to a message box (tests
                inject an answer).
            ask_fields: Shows the custom action dialog; defaults to the real one.
            confirm_delete: Asks before deleting a custom action; defaults to a message
                box.
            ask_options: Shows an action's Options dialog; defaults to the real one.
            text_languages: The `(tag, name)` of each language Windows can read from the
                screen; `None` when they cannot be known (outside Windows).
            voices: The `(id, name)` of each voice that can read aloud; `None` when they
                cannot be known.
        """
        super().__init__(objectName="settings")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setWindowTitle("Grifo — Settings")
        self._service = service
        self._open_url = open_url
        self._cancel: threading.Event | None = None
        self._ask_to_save = ask_to_save or self._ask_with_dialog
        self._quiet = False
        self.welcome: ChatGPTWelcome | None = None
        current = service.settings
        self._languages = list(current.languages)
        self._saved_model = current.chatgpt_model

        self.provider = QComboBox()
        for key, label in PROVIDERS:
            self.provider.addItem(label, key)
        self.provider.setCurrentIndex(0 if current.ai_provider == "chatgpt" else 1)
        self.provider.currentIndexChanged.connect(self._show_provider)

        self.chatgpt_box = self._build_chatgpt()
        self.compatible_box = self._build_compatible(current)
        common = self._build_common(current)
        screen_text = self._build_screen_text(current, text_languages)
        read_aloud = self._build_read_aloud(current, voices)
        selection_bar = self._build_selection_bar(current)

        self.test_button = QPushButton("Test connection")
        self.test_button.clicked.connect(self._test)
        self.test_status = QLabel(objectName="testStatus")
        self.test_status.setWordWrap(True)
        self.save_button = QPushButton("Save")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.close_quietly)
        self.save_error = QLabel(objectName="saveError")
        self.save_error.hide()
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(self.save_button)
        bottom.addWidget(self.cancel_button)

        self.tabs = QTabWidget(objectName="settingsTabs")
        self.general_tab = self._scrolling(
            self._page(common, selection_bar, screen_text, read_aloud)
        )
        self.ai_tab = self._build_ai_tab()
        self.actions_tab = ActionsTab(
            self._draft_actions,
            self._saved_favorites,
            self._service.set_favorites,
            self,
            custom=self._service,
            ask_fields=ask_fields,
            confirm_delete=confirm_delete,
            shortcuts=service,
            hotkeys=current.action_hotkeys,
            on_hotkeys_changed=self._check_hotkey,
            ask_options=ask_options,
            models=current.action_models,
            provider=self.provider_key,
            list_models=service.list_models,
            bar=current_bar(current.bar_actions, current.languages),
            on_bar_changed=self._bar_changed,
        )
        self.tabs.addTab(self.general_tab, "General")
        self.tabs.addTab(self.ai_tab, "AI")
        self.tabs.addTab(self.actions_tab, "Actions")
        self.tabs.currentChanged.connect(self._tab_changed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.save_error)
        layout.addLayout(bottom)
        self.setMinimumWidth(560)
        self.resize(600, 720)
        if title_bar is not None:
            title_bar(int(self.winId()), theme.current().dark)

        self._show_bar()
        self._show_provider()
        self._show_account(service.signed_in(), current.chatgpt_email)
        self._check_hotkey()
        self._baseline = self._form_state()
        if service.signed_in():
            self._load_models()

    # --- building --------------------------------------------------------------------------

    @staticmethod
    def _page(*widgets: QWidget) -> QWidget:
        """Stack widgets at the top of a tab page.

        Args:
            *widgets: The widgets, top to bottom.

        Returns:
            The page.
        """
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(12)
        for widget in widgets:
            layout.addWidget(widget)
        layout.addStretch(1)
        return page

    @staticmethod
    def _scrolling(page: QWidget) -> QScrollArea:
        """Let a tall tab page scroll instead of making the window taller than the screen.

        Args:
            page: The page.

        Returns:
            A frameless scroll area holding it.
        """
        area = QScrollArea(objectName="pageScroll")
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(page)
        return area

    def _build_ai_tab(self) -> QWidget:
        """Build the AI tab: provider, its section and the connection test.

        Returns:
            The tab page.
        """
        provider_row = QWidget()
        form = QFormLayout(provider_row)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("AI provider", self.provider)
        test_row = QWidget()
        row = QHBoxLayout(test_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.test_button)
        row.addWidget(self.test_status, 1)
        return self._page(provider_row, self.chatgpt_box, self.compatible_box, test_row)

    def _build_chatgpt(self) -> QGroupBox:
        """Build the ChatGPT account section (signed-out and signed-in pages).

        Returns:
            The section.
        """
        box = QGroupBox("ChatGPT")
        self.continue_button = QPushButton("Continue with ChatGPT")
        self.continue_button.clicked.connect(self._start_sign_in)
        self.waiting = QLabel(WAITING)
        self.cancel_sign_in = QPushButton("Cancel")
        self.cancel_sign_in.clicked.connect(self._cancel_sign_in)
        self.sign_in_error = QLabel(objectName="signInError")
        self.sign_in_error.setWordWrap(True)
        signed_out = QWidget()
        out_layout = QVBoxLayout(signed_out)
        out_layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(self.continue_button)
        row.addWidget(self.waiting)
        row.addWidget(self.cancel_sign_in)
        row.addStretch(1)
        out_layout.addLayout(row)
        out_layout.addWidget(self.sign_in_error)

        self.signed_in_label = QLabel()
        self.model = QComboBox()
        self.model.setMinimumWidth(200)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self._load_models)
        self.models_error = QLabel(objectName="modelsError")
        self.models_error.setWordWrap(True)
        self.usage_button = QPushButton("Manage usage", objectName="usageLink")
        self.usage_button.setFlat(True)
        self.usage_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.usage_button.clicked.connect(self._open_usage)
        self.sign_out_button = QPushButton("Sign out")
        self.sign_out_button.clicked.connect(self._sign_out)
        signed_in = QWidget()
        in_layout = QFormLayout(signed_in)
        in_layout.setContentsMargins(0, 0, 0, 0)
        account = QHBoxLayout()
        account.addWidget(self.signed_in_label, 1)
        account.addWidget(self.usage_button)
        account.addWidget(self.sign_out_button)
        models = QHBoxLayout()
        models.addWidget(self.model, 1)
        models.addWidget(self.refresh_button)
        in_layout.addRow(account)
        in_layout.addRow("Model", models)
        in_layout.addRow(self.models_error)

        self.account_pages = QStackedWidget()
        self.account_pages.addWidget(signed_out)
        self.account_pages.addWidget(signed_in)
        QVBoxLayout(box).addWidget(self.account_pages)
        return box

    def _build_compatible(self, current: Settings) -> QGroupBox:
        """Build the OpenAI-compatible API section.

        Args:
            current: Current settings.

        Returns:
            The section.
        """
        box = QGroupBox("OpenAI-compatible API")
        self.base_url = QLineEdit(current.ai_base_url)
        self.base_url.setToolTip(API_HELP)
        self.base_url.setPlaceholderText("https://api.openai.com/v1")
        self.ai_model = QLineEdit(current.ai_model)
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.show_key = QPushButton("Show")
        self.show_key.setCheckable(True)
        self.show_key.toggled.connect(self._toggle_key)
        if self._service.env_api_key():
            self.api_key.setEnabled(False)
            self.api_key.setPlaceholderText(ENV_KEY_TEXT)
            self.show_key.setEnabled(False)
        else:
            self.api_key.setText(self._service.saved_api_key())
        key_row = QHBoxLayout()
        key_row.addWidget(self.api_key, 1)
        key_row.addWidget(self.show_key)
        help_text = QLabel(API_HELP, objectName="apiHelp")
        help_text.setWordWrap(True)
        form = QFormLayout(box)
        form.addRow("API address", self.base_url)
        form.addRow("", help_text)
        form.addRow("Model", self.ai_model)
        form.addRow("API key", key_row)
        return box

    def _build_common(self, current: Settings) -> QGroupBox:
        """Build the languages, shortcut and start-up section.

        Args:
            current: Current settings.

        Returns:
            The section.
        """
        box = QGroupBox("Languages and shortcut")
        self.languages = QListWidget(objectName="languages")
        self.languages.setMinimumHeight(72)  # three languages
        self.languages.setMaximumHeight(110)
        self.languages.addItems(self._languages)
        self.new_language = QLineEdit(placeholderText="Add a language, e.g. French")
        self.new_language.returnPressed.connect(self._add_language)
        self.add_language_button = QPushButton("Add")
        self.add_language_button.clicked.connect(self._add_language)
        self.remove_language_button = QPushButton("Remove")
        self.remove_language_button.clicked.connect(self._remove_language)
        add_row = QHBoxLayout()
        add_row.addWidget(self.new_language, 1)
        add_row.addWidget(self.add_language_button)
        add_row.addWidget(self.remove_language_button)
        self.hotkey = QLineEdit(current.hotkey)
        self.hotkey.textChanged.connect(self._check_hotkey)
        self.hotkey_error = QLabel("Invalid shortcut", objectName="hotkeyError")
        self.hotkey_error.hide()
        hotkey_row = QHBoxLayout()
        hotkey_row.addWidget(self.hotkey, 1)
        hotkey_row.addWidget(self.hotkey_error)
        self.start_with_windows = QCheckBox("Start with Windows")
        self.start_with_windows.setChecked(current.start_with_windows)
        form = QFormLayout(box)
        form.addRow("Translation languages", self.languages)
        form.addRow("", add_row)
        form.addRow("Shortcut", hotkey_row)
        form.addRow("", self.start_with_windows)
        return box

    def _build_screen_text(
        self, current: Settings, installed: list[tuple[str, str]] | None
    ) -> QGroupBox:
        """Build the "Text from screen" section: its shortcut and the language to read in.

        Args:
            current: Current settings.
            installed: The `(tag, name)` of each language Windows can read, or `None`.

        Returns:
            The section.
        """
        box = QGroupBox(SCREEN_TEXT_NAME)
        self.screen_hotkey = QLineEdit(
            current.screen_hotkey, placeholderText="None. E.g. ctrl+shift+o"
        )
        self.screen_hotkey.textChanged.connect(self._check_hotkey)
        self.screen_hotkey_error = QLabel(objectName="hotkeyError")
        self.screen_hotkey_error.setWordWrap(True)
        self.screen_hotkey_error.hide()
        self.text_language = self._installed_choice(current.ocr_language, installed)
        self.text_language_help = QLabel(objectName="apiHelp")
        self.text_language_help.setWordWrap(True)
        if installed is not None and len(installed) < 2:
            self.text_language_help.setText(ONE_LANGUAGE_HELP if installed else NO_OCR_LANGUAGE)
        form = QFormLayout(box)
        form.addRow("Shortcut", self.screen_hotkey)
        form.addRow("", self.screen_hotkey_error)
        form.addRow("Text language", self.text_language)
        form.addRow("", self.text_language_help)
        form.setRowVisible(self.text_language_help, bool(self.text_language_help.text()))
        return box

    def _build_selection_bar(self, current: Settings) -> QGroupBox:
        """Build the "Selection bar" section: on/off, Ask AI and Copy, where it never shows.

        Args:
            current: Current settings.

        Returns:
            The section.
        """
        box = QGroupBox("Selection bar")
        self._bar_saved = current.bar_actions is not None
        self._bar_touched = False
        self.bar_enabled = QCheckBox(BAR_ON)
        self.bar_enabled.setChecked(current.bar_enabled)
        self.bar_ask = QCheckBox(ASK_NAME)
        self.bar_copy = QCheckBox(COPY_NAME)
        # Bound methods, not lambdas: a lambda would keep the closed window alive.
        self.bar_ask.clicked.connect(self._toggle_bar_ask)
        self.bar_copy.clicked.connect(self._toggle_bar_copy)
        extras = QHBoxLayout()
        extras.addWidget(self.bar_ask)
        extras.addWidget(self.bar_copy)
        extras.addStretch(1)
        self.bar_summary = QLabel(objectName="barSummary")
        self.bar_summary.setWordWrap(True)
        bar_help = QLabel(BAR_HELP, objectName="apiHelp")
        bar_help.setWordWrap(True)
        self.bar_never = QPlainTextEdit("\n".join(current.bar_never), objectName="barNever")
        self.bar_never.setPlaceholderText(BAR_NEVER_HINT)
        self.bar_never.setMaximumHeight(64)
        self.units = QComboBox()
        for value, label in UNITS:
            self.units.addItem(label, value)
        self.units.setCurrentIndex(max(self.units.findData(current.units), 0))
        units_help = QLabel(UNITS_HELP, objectName="apiHelp")
        units_help.setWordWrap(True)
        form = QFormLayout(box)
        form.addRow("", self.bar_enabled)
        form.addRow("Icons", self.bar_summary)
        form.addRow("", extras)
        form.addRow("", bar_help)
        form.addRow("Never show in", self.bar_never)
        form.addRow("Units", self.units)
        form.addRow("", units_help)
        return box

    def _toggle_bar_ask(self) -> None:
        """Put Ask AI in the bar or take it out (its check box is disabled when full)."""
        self.actions_tab.toggle_bar(ASK_KEY)

    def _toggle_bar_copy(self) -> None:
        """Put Copy in the bar or take it out (its check box is disabled when full)."""
        self.actions_tab.toggle_bar(COPY_KEY)

    def _bar_changed(self) -> None:
        """Remember that the user changed the bar, and show it."""
        self._bar_touched = True
        self._show_bar()

    def _show_bar(self) -> None:
        """Show the bar's icons and which check boxes can still add one."""
        keys = self.actions_tab.bar_actions()
        names = [item.name for item in bar_items(keys, self._draft_actions())]
        self.bar_summary.setText(" · ".join(names) if names else BAR_EMPTY)
        full = len(keys) >= MAX_BAR
        for box, key in ((self.bar_ask, ASK_KEY), (self.bar_copy, COPY_KEY)):
            box.setChecked(key in keys)
            box.setEnabled(key in keys or not full)

    def _bar_never_list(self) -> list[str]:
        """Read the "Never show in" box.

        Returns:
            The program names, cleaned, without blanks or repeats.
        """
        names = (clean_program(line) for line in self.bar_never.toPlainText().splitlines())
        return list(dict.fromkeys(n for n in names if n))

    def _draft_bar(self) -> list[str] | None:
        """Return the bar's keys for the draft.

        Returns:
            The keys; `None` (the default bar) while the user never changed it.
        """
        if not self._bar_saved and not self._bar_touched:
            return None
        return self.actions_tab.bar_actions()

    def _build_read_aloud(
        self, current: Settings, installed: list[tuple[str, str]] | None
    ) -> QGroupBox:
        """Build the "Read aloud" section: the voice.

        Args:
            current: Current settings.
            installed: The `(id, name)` of each voice, or `None`.

        Returns:
            The section.
        """
        box = QGroupBox("Read aloud")
        self.voice = self._installed_choice(current.voice, installed)
        self.voice_help = QLabel(NO_VOICE if installed == [] else VOICE_HELP, objectName="apiHelp")
        self.voice_help.setWordWrap(True)
        form = QFormLayout(box)
        form.addRow("Voice", self.voice)
        form.addRow("", self.voice_help)
        return box

    @staticmethod
    def _installed_choice(saved: str, installed: list[tuple[str, str]] | None) -> QComboBox:
        """Build a list of Automatic and what Windows has installed.

        Args:
            saved: The id saved in the settings; `""` is Automatic. It stays in the list
                when it is not installed: it may be installed again.
            installed: `(id, name)` pairs, or `None` when they cannot be known.

        Returns:
            The list, with the saved one selected (whatever its capitals).
        """
        choice = QComboBox()
        choice.addItem(AUTOMATIC, "")
        for key, name in installed or []:
            choice.addItem(name, key)
        keys = [choice.itemData(i).lower() for i in range(choice.count())]
        if saved.lower() not in keys:
            choice.addItem(saved if installed is None else f"{saved} (not installed)", saved)
            keys.append(saved.lower())
        choice.setCurrentIndex(keys.index(saved.lower()))
        return choice

    # --- state -----------------------------------------------------------------------------

    def provider_key(self) -> str:
        """Return the provider chosen in the combo box.

        Returns:
            `chatgpt` or `compatible`.
        """
        return self.provider.currentData()

    def _show_provider(self) -> None:
        """Show only the section of the chosen provider."""
        chatgpt = self.provider_key() == "chatgpt"
        self.chatgpt_box.setVisible(chatgpt)
        self.compatible_box.setVisible(not chatgpt)
        self.test_status.clear()
        self.actions_tab.show_options()  # model tags follow the provider

    def _show_account(self, signed_in: bool, email: str = "") -> None:
        """Switch the ChatGPT section between signed in and signed out.

        Args:
            signed_in: Whether there is a sign-in.
            email: The account email.
        """
        self.account_pages.setCurrentIndex(1 if signed_in else 0)
        self.signed_in_label.setText(f"Signed in as {email}" if email else "Signed in")
        self._set_waiting(False)

    def _set_waiting(self, waiting: bool) -> None:
        """Show or hide the "waiting for the browser" state.

        Args:
            waiting: Whether a sign-in is in progress.
        """
        self.continue_button.setVisible(not waiting)
        self.waiting.setVisible(waiting)
        self.cancel_sign_in.setVisible(waiting)

    def _toggle_key(self, shown: bool) -> None:
        """Show or hide the API key.

        Args:
            shown: Whether to show it as plain text.
        """
        mode = QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        self.api_key.setEchoMode(mode)
        self.show_key.setText("Hide" if shown else "Show")

    def _check_hotkey(self) -> None:
        """Show every shortcut problem where it belongs and disable Save while any remains.

        The problems of the palette and of "Text from screen" ("Invalid shortcut", "Already
        used by Fix text") are shown by their fields, the actions' under their rows in the
        Actions tab.
        """
        problems = self._service.hotkey_problems(self.draft())
        self.save_button.setEnabled(not problems)
        palette = problems.pop(PALETTE, None)
        self.hotkey_error.setText(palette or "")
        self.hotkey_error.setVisible(palette is not None)
        screen = problems.pop(SCREEN_TEXT, None)
        self.screen_hotkey_error.setText(screen or "")
        self.screen_hotkey_error.setVisible(screen is not None)
        self.actions_tab.show_problems(
            {bid.removeprefix(ACTION_PREFIX): message for bid, message in problems.items()}
        )

    def show_hotkey_problem(self, message: str) -> None:
        """Say next to the palette shortcut why it was refused (Save stays enabled).

        Args:
            message: Why, e.g. another program already uses the shortcut.
        """
        self.hotkey_error.setWordWrap(True)
        self._point_at(self.hotkey, self.hotkey_error, message)

    def _point_at(self, field: QLineEdit, error: QLabel, message: str) -> None:
        """Show a problem of a shortcut of the General tab and select the shortcut.

        Args:
            field: The shortcut field.
            error: Its error label.
            message: What is wrong.
        """
        error.setText(message)
        error.show()
        self.tabs.setCurrentWidget(self.general_tab)
        self.general_tab.ensureWidgetVisible(field)  # the tab scrolls
        field.setFocus()
        field.selectAll()

    def show_hotkey_problems(self, problems: dict[str, str]) -> None:
        """Show shortcuts Windows refused, each where it is set (Save stays enabled).

        Those of the palette and "Text from screen" go by their fields in General; the
        actions' under their rows, and the Actions tab is shown when General has none.

        Args:
            problems: Binding id → message, e.g. "Ctrl+Shift+K is used by another program."
        """
        actions = {
            bid.removeprefix(ACTION_PREFIX): message
            for bid, message in problems.items()
            if bid not in (PALETTE, SCREEN_TEXT)
        }
        self.actions_tab.show_problems(actions)
        if SCREEN_TEXT in problems:
            self._point_at(self.screen_hotkey, self.screen_hotkey_error, problems[SCREEN_TEXT])
        if PALETTE in problems:
            self.show_hotkey_problem(problems[PALETTE])
        if actions and len(actions) == len(problems):
            self.tabs.setCurrentWidget(self.actions_tab)

    def _add_language(self) -> None:
        """Add the typed language (blanks and repeats are ignored)."""
        self._languages = add_language(self._languages, self.new_language.text())
        self.languages.clear()
        self.languages.addItems(self._languages)
        self.new_language.clear()
        self._languages_changed()

    def _remove_language(self) -> None:
        """Remove the selected language."""
        row = self.languages.currentRow()
        if row >= 0:
            del self._languages[row]
            self.languages.takeItem(row)
            self._languages_changed()

    def _languages_changed(self) -> None:
        """List the new translations in the Actions tab and check the shortcuts again."""
        self.actions_tab.refresh()
        self._check_hotkey()

    def _draft_actions(self) -> list[Action]:
        """List every action with the languages as they are in the window (not saved).

        Returns:
            The actions, in palette order.
        """
        return all_actions(list(self._languages), self._service.settings.custom_actions)

    def _saved_favorites(self) -> list[str]:
        """Read the saved favorites (the palette's Ctrl+D may have changed them).

        Returns:
            Action keys, in palette order.
        """
        return self._service.settings.favorites

    def _tab_changed(self, _index: int) -> None:
        """Bring the Actions tab up to date when it is shown (languages may have changed).

        Args:
            _index: The new tab index (unused).
        """
        if self.tabs.currentWidget() is self.actions_tab:
            self.actions_tab.refresh()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt name)
        """Reload the favorites when the window comes to the front.

        Args:
            event: The change event.
        """
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.actions_tab.refresh()
        super().changeEvent(event)

    def draft(self) -> Settings:
        """Build the settings as they are in the window (not saved).

        Returns:
            The settings.
        """
        return dataclasses.replace(
            self._service.settings,
            ai_provider=self.provider_key(),
            chatgpt_model=self.model.currentData() or self._saved_model,
            ai_base_url=self.base_url.text(),
            ai_model=self.ai_model.text(),
            languages=list(self._languages),
            hotkey=self.hotkey.text(),
            start_with_windows=self.start_with_windows.isChecked(),
            action_hotkeys=self.actions_tab.hotkeys(),
            action_models=self.actions_tab.action_models(),
            screen_hotkey=self.screen_hotkey.text(),
            ocr_language=self.text_language.currentData(),
            voice=self.voice.currentData(),
            bar_enabled=self.bar_enabled.isChecked(),
            bar_actions=self._draft_bar(),
            bar_never=self._bar_never_list(),
            units=self.units.currentData(),
        )

    # --- actions -------------------------------------------------------------------------

    def _start_sign_in(self) -> None:
        """Start the ChatGPT sign-in on the worker."""
        self._cancel = threading.Event()
        self.sign_in_error.clear()
        self._set_waiting(True)
        run_in_background(
            self._service.sign_in,
            self._cancel,
            on_done=self._signed_in,
            on_error=self._sign_in_failed,
        )

    def _cancel_sign_in(self) -> None:
        """Stop waiting for the browser."""
        if self._cancel is not None:
            self._cancel.set()

    def _signed_in(self, outcome: SignInOutcome) -> None:
        """Show the account, load the models and, the first time, the welcome notice.

        Args:
            outcome: The sign-in outcome.
        """
        self._show_account(True, outcome.email)
        self._load_models()
        if outcome.show_welcome:
            self.welcome = ChatGPTWelcome(self._open_url, self)
            self.welcome.finished.connect(self._welcome_closed)
            self.welcome.open()

    def _open_usage(self) -> None:
        """Open the ChatGPT usage page.

        A bound method, not a lambda: PySide holds a connected lambda strongly, so one that
        captures `self` would keep a closed window alive forever.
        """
        self._open_url(USAGE_URL)

    def _welcome_closed(self, _result: int) -> None:
        """Forget the welcome notice once it closes.

        Args:
            _result: The dialog result (unused).
        """
        self.welcome = None

    def _sign_in_failed(self, exc: Exception) -> None:
        """Go back to signed out and say why.

        Args:
            exc: The failure.
        """
        self._set_waiting(False)
        self.sign_in_error.setText(_message(exc))

    def _sign_out(self) -> None:
        """Sign out on the worker."""
        self.sign_out_button.setEnabled(False)
        run_in_background(
            self._service.sign_out,
            on_done=lambda _: self._signed_out(),
            on_error=lambda exc: self._signed_out(),
        )

    def _signed_out(self) -> None:
        """Show the signed-out state."""
        self.sign_out_button.setEnabled(True)
        self.model.clear()
        self._show_account(False)
        self._baseline["model"] = self._form_state()["model"]

    def _load_models(self) -> None:
        """Fetch the model list on the worker."""
        self.refresh_button.setEnabled(False)
        self.models_error.clear()
        run_in_background(
            self._service.list_models, on_done=self._fill_models, on_error=self._models_failed
        )

    def _fill_models(self, models: list[tuple[str, str]]) -> None:
        """Fill the model list, keeping the saved model selected when it is still there.

        A model the list selects on its own does not count as an unsaved change.

        Args:
            models: `(slug, display name)` pairs.
        """
        self.refresh_button.setEnabled(True)
        untouched = self._form_state()["model"] == self._baseline["model"]
        wanted = self.model.currentData() or self._saved_model
        self.model.clear()
        for slug, name in models:
            self.model.addItem(name, slug)
        index = self.model.findData(wanted)
        self.model.setCurrentIndex(index if index >= 0 else 0)
        if untouched:  # the list picked a model by itself: not the user's edit
            self._baseline["model"] = self._form_state()["model"]

    def _models_failed(self, exc: Exception) -> None:
        """Say why the model list could not be loaded.

        Args:
            exc: The failure.
        """
        self.refresh_button.setEnabled(True)
        self.models_error.setText(_message(exc))

    def _test(self) -> None:
        """Test the chosen provider with the values in the window, on the worker."""
        self.test_button.setEnabled(False)
        self.test_status.setText("Testing…")
        run_in_background(
            self._service.test_connection,
            self.draft(),
            self.api_key.text(),
            on_done=self._tested,
            on_error=lambda exc: self._tested(_message(exc)),
        )

    def _tested(self, message: str) -> None:
        """Show the test result.

        Args:
            message: "Connection OK" or the reason it failed.
        """
        self.test_button.setEnabled(True)
        self.test_status.setText(message)

    def _save(self) -> None:
        """Save and close; on failure, say why and stay open."""
        if self._try_save():
            self.close_quietly()

    def _try_save(self) -> bool:
        """Save the window's settings, showing why if that fails.

        A shortcut that cannot be registered is shown next to the shortcut field, and
        nothing is saved.

        Returns:
            Whether the settings were saved.
        """
        key = None if self._service.env_api_key() else self.api_key.text()
        try:
            self._service.save(self.draft(), key)
        except HotkeyError as exc:
            self.save_error.hide()
            self.show_hotkey_problems(exc.failures)
            return False
        except ActionError as exc:
            self.save_error.hide()
            self.show_hotkey_problem(str(exc))
            return False
        except (OSError, ValueError) as exc:
            self.save_error.setText(f"Could not save: {exc}")
            self.save_error.show()
            return False
        return True

    def _form_state(self) -> dict[str, object]:
        """Capture what the user can edit, the way Save would store it.

        Returns:
            The editable values, trimmed like `SettingsService.save` does; the API key is
            left out while the environment variable provides it.
        """
        return {
            "provider": self.provider_key(),
            "model": self.model.currentData() or self._saved_model,
            "base_url": self.base_url.text().strip(),
            "ai_model": self.ai_model.text().strip(),
            "languages": tuple(self._languages),
            "hotkey": self.hotkey.text().strip(),
            "screen_hotkey": self.screen_hotkey.text().strip(),
            "ocr_language": self.text_language.currentData(),
            "voice": self.voice.currentData(),
            "bar_enabled": self.bar_enabled.isChecked(),
            "bar_actions": tuple(self.actions_tab.bar_actions()),
            "bar_never": tuple(self._bar_never_list()),
            "units": self.units.currentData(),
            "action_hotkeys": tuple(
                (key, value.hotkey.strip(), value.then)
                for key, value in sorted(self.actions_tab.hotkeys().items())
            ),
            "action_models": tuple(
                (key, tuple(sorted(value.items())))
                for key, value in sorted(self.actions_tab.action_models().items())
            ),
            "start_with_windows": self.start_with_windows.isChecked(),
            "api_key": None if self._service.env_api_key() else self.api_key.text(),
        }

    def has_unsaved_changes(self) -> bool:
        """Tell whether the window differs from what it showed when it opened.

        Returns:
            `True` if any editable value changed.
        """
        return self._form_state() != self._baseline

    def close_quietly(self) -> None:
        """Close without asking about unsaved changes (Cancel, after Save, on Quit)."""
        self._quiet = True
        try:
            self.close()
        finally:
            self._quiet = False

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt name)
        """Ask what to do with unsaved changes before the window closes.

        Args:
            event: The close event; ignored to keep the window open.
        """
        if self._quiet or not self.has_unsaved_changes():
            event.accept()
            return
        choice = self._ask_to_save()
        if choice == "discard" or (choice == "save" and self._try_save()):
            event.accept()
        else:
            event.ignore()

    def _ask_with_dialog(self) -> str:
        """Ask in a message box what to do with the unsaved changes.

        Returns:
            `save`, `discard` or `cancel`.
        """
        buttons = QMessageBox.StandardButton
        choice = QMessageBox.question(
            self,
            "Grifo — Settings",
            UNSAVED_TEXT,
            buttons.Save | buttons.Discard | buttons.Cancel,
            buttons.Save,
        )
        return {buttons.Save: "save", buttons.Discard: "discard"}.get(choice, "cancel")
