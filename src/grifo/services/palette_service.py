"""What the palette needs: the action list, running an action, replacing and the footer."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from grifo.adapters.ai.chatgpt import USAGE_URL
from grifo.adapters.ai.factory import get_provider
from grifo.adapters.replace import replace_with
from grifo.adapters.storage.config import Settings
from grifo.adapters.storage.vault import SecretStore
from grifo.core.actions import Action, ActionError, Result, default_actions
from grifo.core.executor import execute
from grifo.core.ports import Desktop, Provider

__all__ = ["CHATGPT_FOOTER", "USAGE_URL", "PaletteService"]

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
        """
        self._settings = settings
        self._store = store
        self._desktop = desktop
        self._client = client
        self._factory = provider_factory or self._default_factory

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
        """List the palette actions for the configured languages.

        Returns:
            The actions in display order.
        """
        return default_actions(self._settings().languages)

    def run(self, key: str, text: str) -> Result:
        """Run an action on the selected text (blocking; call it off the UI thread).

        Args:
            key: Action key.
            text: Selected text.

        Returns:
            The action result.

        Raises:
            ActionError: With the message and `kind` for the interface.
        """
        settings = self._settings()
        provider = self._factory(settings, self._store)
        return execute(key, text, settings.languages, provider)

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
