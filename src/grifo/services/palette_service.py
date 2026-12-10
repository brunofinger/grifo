"""What the palette needs: the action list, running an action, replacing and the footer."""

from __future__ import annotations

import logging
from collections.abc import Callable

import httpx

from grifo.adapters.ai.chatgpt import USAGE_URL
from grifo.adapters.ai.factory import get_provider
from grifo.adapters.replace import replace_with
from grifo.adapters.storage.config import Settings
from grifo.adapters.storage.vault import SecretStore
from grifo.core.actions import Action, ActionError, Result
from grifo.core.catalog import all_actions
from grifo.core.executor import execute
from grifo.core.ports import Desktop, Provider
from grifo.core.request import CallOptions, Request, effort_for

__all__ = ["CHATGPT_FOOTER", "USAGE_URL", "PaletteService"]

log = logging.getLogger(__name__)

# Footer text required by OpenAI's guidelines while the ChatGPT plan is in use.
CHATGPT_FOOTER = "Using ChatGPT plan"


class PaletteService:
    """Connects the palette to the settings, the AI provider and the desktop."""

    def __init__(
        self,
        settings: Callable[[], Settings],
        store: SecretStore,
        desktop: Desktop | None = None,
        client: httpx.Client | None = None,
        provider_factory: Callable[[Settings, SecretStore], Provider] | None = None,
        save_favorites: Callable[[list[str]], None] | None = None,
    ):
        """Create the service.

        Args:
            settings: Returns the current settings (read on every call, so changes saved
                in Settings apply at once).
            store: Vault with the tokens and the key.
            desktop: Clipboard and keyboard; `None` where there is no real desktop (demo).
            client: Shared HTTP client for the AI provider.
            provider_factory: Builds the provider; defaults to `get_provider` (tests
                inject a fake).
            save_favorites: Writes a new favorite list (`SettingsService.set_favorites`);
                `None` keeps favorites read-only.
        """
        self._settings = settings
        self._store = store
        self._desktop = desktop
        self._client = client
        self._factory = provider_factory or self._default_factory
        self._save_favorites = save_favorites

    def _default_factory(self, settings: Settings, store: SecretStore) -> Provider:
        """Build the configured provider with the shared HTTP client.

        Args:
            settings: Current settings.
            store: Vault.

        Returns:
            The provider.
        """
        return get_provider(settings, store, self._client)

    def actions(self) -> list[Action]:
        """List the palette actions: built-in, translations and custom ones.

        Returns:
            The actions in display order.
        """
        settings = self._settings()
        return all_actions(settings.languages, settings.custom_actions)

    def favorites(self) -> list[str]:
        """List the favorite action keys.

        Returns:
            The keys in the order the palette shows them.
        """
        return list(self._settings().favorites)

    def toggle_favorite(self, key: str) -> list[str]:
        """Star an action (added at the end) or remove its star, and save.

        Args:
            key: The action key.

        Returns:
            The favorite keys after the change; unchanged if they could not be saved.
        """
        current = self.favorites()
        if self._save_favorites is None:
            return current
        updated = [k for k in current if k != key] if key in current else [*current, key]
        try:
            self._save_favorites(updated)
        except OSError as exc:
            log.warning("Could not save the favorites: %s", type(exc).__name__)
            return current
        return updated

    @staticmethod
    def call_options(settings: Settings, key: str) -> CallOptions:
        """Work out how to call the AI for one action.

        Args:
            settings: Current settings.
            key: Action key.

        Returns:
            The action's model override for the current provider (`None` without one) and
            the reasoning effort of the Speed setting.
        """
        model = settings.action_models.get(key, {}).get(settings.ai_provider)
        return CallOptions(model=model or None, effort=effort_for(settings.speed))

    def run(self, request: Request) -> Result:
        """Run an action on the selected text (blocking; call it off the UI thread).

        Args:
            request: The run: action key, selected text, clipboard, `{ask}` answer and
                typed instruction.

        Returns:
            The action result.

        Raises:
            ActionError: With the message and `kind` for the interface.
        """
        settings = self._settings()
        provider = self._factory(settings, self._store)
        custom = {c.id: c for c in settings.custom_actions}
        options = self.call_options(settings, request.key)
        return execute(request, settings.languages, provider, custom, options)

    def clipboard_now(self) -> str | None:
        """Read the clipboard as it is now (for a palette opened without a capture).

        Returns:
            The clipboard text, or `None` without a desktop, with no text on the
            clipboard, or when it cannot be read.
        """
        if self._desktop is None:
            return None
        try:
            return self._desktop.get_clipboard()
        except OSError as exc:
            log.warning("Could not read the clipboard: %s", type(exc).__name__)
            return None

    def replace(self, text: str, hide: Callable[[], None]) -> None:
        """Paste `text` over the selection in the previous program.

        Args:
            text: The text to paste.
            hide: Hides the palette so the focus goes back to that program.

        Raises:
            ActionError: If there is no desktop or the text is empty.
        """
        if self._desktop is None:
            raise ActionError("Replace is only available on Windows")
        replace_with(self._desktop, text, hide)

    def footer_text(self) -> str:
        """Text for the palette footer.

        Returns:
            `CHATGPT_FOOTER` with the ChatGPT provider signed in; `"AI: <model>"` with the
            compatible provider and a model; otherwise `""`.
        """
        settings = self._settings()
        if settings.ai_provider == "chatgpt":
            return CHATGPT_FOOTER if self._store.get_chatgpt() is not None else ""
        return f"AI: {settings.ai_model}" if settings.ai_model.strip() else ""
