"""What the settings window needs: load/save, ChatGPT sign-in, models and test connection."""

from __future__ import annotations

import dataclasses
import os
import secrets
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import httpx

from grifo.adapters.ai import chatgpt_auth
from grifo.adapters.ai.chatgpt import ChatGPTProvider
from grifo.adapters.ai.compatible import CompatibleProvider
from grifo.adapters.ai.factory import get_provider
from grifo.adapters.storage import config
from grifo.adapters.storage.config import (
    MAX_DESCRIPTION,
    MAX_INSTRUCTIONS,
    MAX_NAME,
    MAX_URL,
    Settings,
)
from grifo.adapters.storage.vault import API_KEY_ENV, SecretStore
from grifo.adapters.windows.hotkey import format_hotkey, parse_hotkey
from grifo.core.actions import (
    ASK_KEY,
    COPY_KEY,
    CUSTOM_PREFIX,
    DEFAULT_CUSTOM_ICON,
    ICON_NAMES,
    ActionError,
    CustomAction,
    check_url,
)
from grifo.core.bar import MAX_BAR, clean_program
from grifo.core.catalog import all_actions, known_keys
from grifo.core.shortcuts import (
    PALETTE,
    SCREEN_TEXT,
    ActionHotkey,
    binding_id,
    bindings,
    conflicts,
)

__all__ = ["API_KEY_ENV", "Settings", "SettingsService", "SignInOutcome", "add_language"]

SCREEN_TEXT_NAME = "Text from screen"


@dataclasses.dataclass(frozen=True)
class SignInOutcome:
    """What the window needs after a successful sign-in.

    Attributes:
        email: Account email (may be empty).
        show_welcome: Whether to show the "You're using your ChatGPT plan" notice now
            (only on the first sign-in ever).
    """

    email: str
    show_welcome: bool


def _known_bar(keys: list[str] | None, known: set[str]) -> list[str] | None:
    """Drop from the bar the actions that no longer exist (Ask AI and Copy always exist).

    Args:
        keys: The bar's keys from the window; `None` for the default bar.
        known: The keys of every action.

    Returns:
        The keys kept, in order, at most `MAX_BAR`; `None` stays `None`.
    """
    if keys is None:
        return None
    kept = [k for k in dict.fromkeys(keys) if k in known or k in (ASK_KEY, COPY_KEY)]
    return kept[:MAX_BAR]


class SettingsService:
    """Reads and writes the settings and runs the ChatGPT account operations.

    The blocking methods (`sign_in`, `sign_out`, `list_models`, `test_connection`) are meant
    to run on the worker, off the UI thread.
    """

    def __init__(
        self,
        store: SecretStore,
        client: httpx.Client,
        path: Path | None = None,
        *,
        environ: Mapping[str, str] = os.environ,
        sign_in_fn: Callable[..., chatgpt_auth.SignInResult] = chatgpt_auth.sign_in,
        revoke_fn: Callable[[httpx.Client, SecretStore], None] = chatgpt_auth.revoke,
        on_saved: Callable[[Settings], None] | None = None,
        register_hotkeys: Callable[[dict[str, str]], dict[str, str]] | None = None,
    ):
        """Create the service and load the settings.

        Args:
            store: Vault with the tokens and the key.
            client: Shared HTTP client.
            path: Settings file; defaults to `config.config_path()`.
            environ: Environment variables (for `GRIFO_AI_API_KEY`).
            sign_in_fn: The sign-in flow (tests inject a fake).
            revoke_fn: The sign-out flow (tests inject a fake).
            on_saved: Called with the saved settings (updates the tray and applies "Start
                with Windows").
            register_hotkeys: Switches the global shortcuts (binding id → text), keeping
                the old shortcut of any that fails; returns binding id → why, for those.
                `None` where there are no shortcuts (demo, tests).
        """
        self._store = store
        self._client = client
        self._path = path
        self._environ = environ
        self._sign_in = sign_in_fn
        self._revoke = revoke_fn
        self._on_saved = on_saved
        self._register_hotkeys = register_hotkeys
        self._settings = config.load(path)
        self._lock = threading.Lock()

    @property
    def settings(self) -> Settings:
        """The current settings (a copy; change it and pass it to `save`).

        Returns:
            A copy of the settings.
        """
        with self._lock:
            current = self._settings
            return dataclasses.replace(
                current,
                languages=list(current.languages),
                custom_actions=list(current.custom_actions),
                favorites=list(current.favorites),
                action_hotkeys=dict(current.action_hotkeys),
                action_models={k: dict(v) for k, v in current.action_models.items()},
            )

    def _commit(self, **changes: Any) -> Settings:
        """Change some fields and write the file.

        Args:
            **changes: Field values.

        Returns:
            The new settings.

        Raises:
            OSError: If the file cannot be written; the settings in memory stay as they were.
        """
        with self._lock:
            updated = dataclasses.replace(self._settings, **changes)
            config.save(updated, self._path)
            self._settings = updated
            return updated

    def set_favorites(self, favorites: list[str]) -> None:
        """Save a new favorite list at once (the palette's Ctrl+D).

        Only the favorites change; `on_saved` is not called, since nothing it applies
        changed.

        Args:
            favorites: Action keys, in palette order.

        Raises:
            OSError: If the file cannot be written.
        """
        self._commit(favorites=list(favorites))

    def set_bar_enabled(self, enabled: bool) -> None:
        """Turn the selection bar on or off at once (the tray's check item).

        Args:
            enabled: Whether the bar shows.

        Raises:
            OSError: If the file cannot be written.
        """
        self._commit(bar_enabled=enabled)

    # --- custom actions (saved at once, like the stars) --------------------------------

    def custom_actions(self) -> list[CustomAction]:
        """List the saved custom actions.

        Returns:
            The custom actions, in creation order.
        """
        return self.settings.custom_actions

    def add_custom_action(
        self, name: str, description: str, instructions: str, icon: str, url: str = ""
    ) -> CustomAction:
        """Create a custom action and save it at once.

        Args:
            name: Name shown in the list.
            description: Text under the name; may be empty.
            instructions: The task sent to the AI (unused for a link).
            icon: Icon name.
            url: The link of a link action, with `{text}`; `""` for an AI action.

        Returns:
            The new action, with a fresh id.

        Raises:
            ActionError: If the name is blank, the instruction of an AI action is blank or
                the link is not valid.
            OSError: If the file cannot be written.
        """
        current = self.custom_actions()
        action = new_custom_action(name, description, instructions, icon, current, url=url)
        self._commit(custom_actions=[*current, action])
        return action

    def update_custom_action(
        self,
        action_id: str,
        name: str,
        description: str,
        instructions: str,
        icon: str,
        url: str = "",
    ) -> CustomAction:
        """Change a custom action and save at once; it keeps its id and place.

        Args:
            action_id: The action's id.
            name: New name.
            description: New description.
            instructions: New instruction (unused for a link).
            icon: New icon name.
            url: New link of a link action; `""` for an AI action.

        Returns:
            The changed action.

        Raises:
            ActionError: If the action no longer exists, the name is blank, the
                instruction of an AI action is blank or the link is not valid.
            OSError: If the file cannot be written.
        """
        current = self.custom_actions()
        if all(a.id != action_id for a in current):
            raise ActionError("This action no longer exists.")
        edited = _custom_action(action_id, name, description, instructions, icon, url)
        self._commit(custom_actions=[edited if a.id == action_id else a for a in current])
        return edited

    def delete_custom_action(self, action_id: str) -> None:
        """Delete a custom action with its star, its shortcut and its model, at once.

        Args:
            action_id: The action's id; an unknown id does nothing.

        Raises:
            OSError: If the file cannot be written.
        """
        current = self.settings
        if all(a.id != action_id for a in current.custom_actions):
            return
        saved = self._commit(
            custom_actions=[a for a in current.custom_actions if a.id != action_id],
            favorites=[key for key in current.favorites if key != action_id],
            action_hotkeys={k: v for k, v in current.action_hotkeys.items() if k != action_id},
            action_models={k: v for k, v in current.action_models.items() if k != action_id},
        )
        if action_id in current.action_hotkeys:
            self._register(bindings(saved))  # release its shortcut

    # --- API key -------------------------------------------------------------------------

    def env_api_key(self) -> bool:
        """Tell whether the key comes from the `GRIFO_AI_API_KEY` variable.

        Returns:
            `True` if the variable is set (the key field is then disabled).
        """
        return self._store.api_key_from_env(self._environ) is not None

    def saved_api_key(self) -> str:
        """Return the key saved in the vault (not the one from the variable).

        Returns:
            The saved key, or `""`.
        """
        if self.env_api_key():
            return ""
        return self._store.get_api_key(self._environ)

    def _key_for(self, typed: str) -> str:
        """Choose the key to use: the variable wins over what was typed.

        Args:
            typed: The key in the field.

        Returns:
            The key.
        """
        return self._store.api_key_from_env(self._environ) or typed.strip()

    # --- saving --------------------------------------------------------------------------

    @staticmethod
    def valid_hotkey(text: str) -> bool:
        """Tell whether a shortcut text is valid.

        Args:
            text: The shortcut, e.g. `ctrl+alt+space`.

        Returns:
            `True` if `parse_hotkey` accepts it.
        """
        try:
            parse_hotkey(text)
        except ValueError:
            return False
        return True

    @staticmethod
    def display_hotkey(text: str) -> str:
        """Write a shortcut the way Windows shows it.

        Args:
            text: The shortcut, e.g. `shift+ctrl+k`.

        Returns:
            E.g. `Ctrl+Shift+K`; an invalid text is returned trimmed, as typed.
        """
        try:
            return format_hotkey(text)
        except ValueError:
            return text.strip()

    def save(self, new: Settings, api_key: str | None) -> None:
        """Save the settings and, unless it comes from the variable, the API key.

        The account fields (email, client ID, welcome, host ID) and the favorites are not
        taken from `new`: only sign-in, sign-out and `set_favorites` change them. Favorites,
        shortcuts and model overrides of actions that no longer exist (e.g. a removed
        language) are dropped.

        Args:
            new: The settings from the window.
            api_key: The typed key; `None` leaves the saved key untouched.

        The new shortcuts are registered before anything is written: if one cannot be had,
        nothing is saved and every current shortcut keeps working.

        Raises:
            ValueError: If the palette shortcut is invalid.
            HotkeyError: If a shortcut could not be registered (another program uses it),
                with the message for each; nothing was saved.
            ActionError: If the "Text from screen" shortcut or an action's is invalid or
                already used; nothing was saved.
            OSError: If the file cannot be written; the previous shortcut is restored.
        """
        parse_hotkey(new.hotkey)
        hotkey = new.hotkey.strip()
        current = self.settings
        actions = all_actions(list(new.languages), current.custom_actions)
        known = known_keys(actions)
        action_hotkeys = {
            key: ActionHotkey(value.hotkey.strip(), value.then)
            for key, value in new.action_hotkeys.items()
            if key in known and value.hotkey.strip()
        }
        action_models = {
            key: models
            for key, value in new.action_models.items()
            if key in known and (models := {p: m.strip() for p, m in value.items() if m.strip()})
        }
        problems = {b: p for b, p in self.hotkey_problems(new).items() if b != PALETTE}
        if problems:  # the window blocks Save first; this is the safety net
            bid, problem = next(iter(problems.items()))
            raise ActionError(f"{self._binding_names(new)[bid]}: {problem}")
        wanted = dataclasses.replace(new, hotkey=hotkey, action_hotkeys=action_hotkeys)
        failures = self._register(bindings(wanted))
        if failures:
            self._register(bindings(current))  # put back the ones that did switch
            raise HotkeyError(self.failure_messages(failures, wanted))
        try:
            saved = self._commit(
                ai_provider=new.ai_provider,
                chatgpt_model=new.chatgpt_model,
                ai_base_url=new.ai_base_url.strip(),
                ai_model=new.ai_model.strip(),
                languages=list(new.languages),
                hotkey=hotkey,
                start_with_windows=new.start_with_windows,
                favorites=[key for key in current.favorites if key in known],
                action_hotkeys=action_hotkeys,
                action_models=action_models,
                screen_hotkey=new.screen_hotkey.strip(),
                ocr_language=new.ocr_language,
                voice=new.voice,
                bar_enabled=new.bar_enabled,
                bar_actions=_known_bar(new.bar_actions, known),
                bar_never=list(dict.fromkeys(n for n in map(clean_program, new.bar_never) if n)),
                units=new.units,
            )
        except OSError:
            self._register(bindings(current))
            raise
        if api_key is not None and not self.env_api_key():
            self._store.set_api_key(api_key)
        if self._on_saved is not None:
            self._on_saved(saved)

    def _register(self, wanted: dict[str, str]) -> dict[str, str]:
        """Switch the global shortcuts, if there is a listener.

        Args:
            wanted: Binding id → shortcut text.

        Returns:
            Binding id → why it failed, for those that could not be registered.
        """
        return self._register_hotkeys(wanted) if self._register_hotkeys is not None else {}

    def _binding_names(self, settings: Settings) -> dict[str, str]:
        """Name everything that can have a shortcut, for messages.

        Args:
            settings: The settings (for the translation languages).

        Returns:
            Binding id → action name, "Text from screen" or "the palette".
        """
        actions = all_actions(list(settings.languages), self.settings.custom_actions)
        names = {binding_id(a.key): a.name for a in actions}
        return names | {PALETTE: "the palette", SCREEN_TEXT: SCREEN_TEXT_NAME}

    def _hotkey_names(self, settings: Settings) -> dict[str, tuple[str, str]]:
        """Name every binding of some settings, for messages.

        Args:
            settings: The settings.

        Returns:
            Binding id → (name from `_binding_names`, shortcut text).
        """
        names = self._binding_names(settings)
        return {bid: (names.get(bid, bid), text) for bid, text in bindings(settings).items()}

    def failure_messages(self, failures: dict[str, str], settings: Settings) -> dict[str, str]:
        """Say, for Settings, which shortcuts another program holds.

        Args:
            failures: Binding id → the listener's reason.
            settings: The settings the shortcuts come from.

        Returns:
            Binding id → message shown next to that shortcut.
        """
        names = self._hotkey_names(settings)
        messages = {}
        for bid in failures:
            text = names.get(bid, ("", ""))[1]
            if bid == PALETTE:
                messages[bid] = (
                    f"Could not register the shortcut {text}: another program is using it. "
                    "Choose another one in Settings."
                )
            else:
                messages[bid] = (
                    f"{self.display_hotkey(text)} is used by another program. Choose another one."
                )
        return messages

    def failure_notice(self, bid: str, settings: Settings) -> str:
        """Say, for the tray, that a shortcut could not be registered at start.

        Args:
            bid: The binding id.
            settings: The settings the shortcut comes from.

        Returns:
            The message, naming the action and its shortcut.
        """
        if bid == PALETTE:
            return self.failure_messages({bid: ""}, settings)[bid]
        name, text = self._hotkey_names(settings).get(bid, (bid, ""))
        return (
            f"Could not register {self.display_hotkey(text)} for {name}: "
            "another program is using it."
        )

    def hotkey_problems(self, draft: Settings) -> dict[str, str]:
        """Check every shortcut of the window.

        Args:
            draft: The settings as they are in the window.

        Returns:
            Binding id → "Invalid shortcut" or "Already used by <name>" ("the palette" for
            the palette shortcut), for each shortcut with a problem. Shortcuts of actions
            that no longer exist are ignored.
        """
        names = self._binding_names(draft)
        wanted = {bid: text for bid, text in bindings(draft).items() if bid in names}
        problems = {
            bid: "Invalid shortcut" for bid, text in wanted.items() if not self.valid_hotkey(text)
        }
        for bid, other in conflicts(wanted, parse_hotkey).items():
            problems[bid] = f"Already used by {names[other]}"
        return problems

    # --- ChatGPT account -----------------------------------------------------------------

    def signed_in(self) -> bool:
        """Tell whether there is a ChatGPT sign-in.

        Returns:
            `True` if the vault has tokens.
        """
        return self._store.get_chatgpt() is not None

    def sign_in(self, cancel: threading.Event) -> SignInOutcome:
        """Run the ChatGPT sign-in in the browser (blocking).

        Reuses the issued client ID, unless ChatGPT rejected it; then it registers again.

        Args:
            cancel: Set it to stop waiting for the browser.

        Returns:
            The email and whether to show the welcome notice.

        Raises:
            ActionError: If the sign-in fails or is cancelled (with the reason).
        """
        current = self.settings
        reset = self._store.registration_reset()
        try:
            result = self._sign_in(
                self._client,
                self._store,
                host_id=current.ext_agent_host_id,
                client_id="" if reset else current.chatgpt_client_id,
                login_hint=current.chatgpt_email,
                cancel=cancel,
            )
        except chatgpt_auth.AuthError as exc:
            raise ActionError(str(exc)) from None
        if reset:
            self._store.set_registration_reset(False)
        show_welcome = not current.chatgpt_welcome_shown
        self._commit(
            chatgpt_email=result.email,
            chatgpt_client_id=result.client_id,
            chatgpt_welcome_shown=True,
        )
        return SignInOutcome(email=result.email, show_welcome=show_welcome)

    def sign_out(self) -> None:
        """Revoke the session and delete the local tokens (blocking)."""
        self._revoke(self._client, self._store)
        self._commit(chatgpt_email="")

    def list_models(self) -> list[tuple[str, str]]:
        """List the ChatGPT models the plan allows (blocking).

        Returns:
            `(slug, display name)` pairs.

        Raises:
            ActionError: When signed out or the API fails.
        """
        session = chatgpt_auth.Session(self._store, self._client)
        return ChatGPTProvider("", session, self._client).list_models()

    def test_connection(self, draft: Settings, api_key: str) -> str:
        """Check the provider chosen in the window, with its unsaved values (blocking).

        Args:
            draft: The settings as they are in the window.
            api_key: The typed key.

        Returns:
            "Connection OK".

        Raises:
            ActionError: With the reason on any failure.
        """
        if draft.ai_provider == "compatible":
            key = self._key_for(api_key)
            provider = CompatibleProvider(
                draft.ai_base_url, draft.ai_model, lambda: key, self._client
            )
            return provider.test_connection()
        return get_provider(draft, self._store, self._client).test_connection()


def add_language(languages: list[str], text: str) -> list[str]:
    """Add a translation language, ignoring blanks and case-insensitive repeats.

    Args:
        languages: Current languages.
        text: The typed language.

    Returns:
        A new list; the same items if `text` is blank or already there.
    """
    name = " ".join(text.split())
    if not name or name.casefold() in {lang.casefold() for lang in languages}:
        return list(languages)
    return [*languages, name]


class HotkeyError(ActionError):
    """Some shortcuts could not be registered; nothing was saved.

    Attributes:
        failures: Binding id → message shown next to that shortcut.
    """

    def __init__(self, failures: dict[str, str]):
        """Create the error.

        Args:
            failures: Binding id → message.
        """
        super().__init__(next(iter(failures.values())))
        self.failures = failures


def _custom_action(
    action_id: str, name: str, description: str, instructions: str, icon: str, url: str = ""
) -> CustomAction:
    """Build a custom action from what the user typed: trimmed, cut to size, checked.

    Args:
        action_id: The id.
        name: The name.
        description: The description.
        instructions: The instruction (dropped for a link).
        icon: The icon name; an unknown one becomes the default.
        url: The link of a link action; `""` for an AI action.

    Returns:
        The action.

    Raises:
        ActionError: If the name is blank, the instruction of an AI action is blank, or
            the link is not a web address with `{text}` (see `check_url`).
    """
    name, instructions = name.strip()[:MAX_NAME], instructions.strip()[:MAX_INSTRUCTIONS]
    if url.strip():
        if not name:
            raise ActionError("A link action needs a name and a link.")
        url, instructions = check_url(url[:MAX_URL]), ""
    elif not name or not instructions:
        raise ActionError("A custom action needs a name and an instruction.")
    return CustomAction(
        id=action_id,
        name=name,
        description=description.strip()[:MAX_DESCRIPTION],
        instructions=instructions,
        icon=icon if icon in ICON_NAMES else DEFAULT_CUSTOM_ICON,
        url=url.strip(),
    )


def new_custom_action(
    name: str,
    description: str,
    instructions: str,
    icon: str,
    existing: list[CustomAction],
    token: Callable[[], str] = lambda: secrets.token_hex(4),
    url: str = "",
) -> CustomAction:
    """Build a new custom action with an id no other action has.

    Args:
        name: The name.
        description: The description.
        instructions: The instruction.
        icon: The icon name.
        existing: The current custom actions (their ids are taken).
        token: Makes 8 hex digits; tests inject one that clashes.
        url: The link of a link action; `""` for an AI action.

    Returns:
        The action, with id `custom:` + 8 hex digits.

    Raises:
        ActionError: If the name or the instruction is blank.
    """
    taken = {a.id for a in existing}
    action_id = CUSTOM_PREFIX + token()
    while action_id in taken:
        action_id = CUSTOM_PREFIX + token()
    return _custom_action(action_id, name, description, instructions, icon, url)
