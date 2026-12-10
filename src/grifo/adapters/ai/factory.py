"""Picks the AI provider according to the settings."""

from __future__ import annotations

import httpx

from grifo.adapters.ai.chatgpt import ChatGPTProvider
from grifo.adapters.ai.chatgpt_auth import Session
from grifo.adapters.ai.compatible import CompatibleProvider
from grifo.adapters.storage.config import Settings
from grifo.adapters.storage.vault import SecretStore
from grifo.core.ports import Provider


def get_provider(
    settings: Settings, store: SecretStore, client: httpx.Client | None = None
) -> Provider:
    """Build the configured provider.

    Args:
        settings: Current settings.
        store: Vault with the tokens and the key.
        client: Shared HTTP client; without it, ChatGPT creates its own and the
            compatible provider creates one per call.

    Returns:
        `ChatGPTProvider` for `ai_provider == "chatgpt"`; `CompatibleProvider` for
        `"compatible"`.
    """
    if settings.ai_provider == "compatible":
        return CompatibleProvider(
            base_url=settings.ai_base_url,
            model=settings.ai_model,
            api_key=store.get_api_key,
            client=client,
            send_effort=settings.compatible_effort,
        )
    http = client or httpx.Client()
    return ChatGPTProvider(model=settings.chatgpt_model, session=Session(store, http), client=http)
