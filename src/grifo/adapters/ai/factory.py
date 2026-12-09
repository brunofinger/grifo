"""Escolhe o provedor de IA conforme as configurações."""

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
    """Monta o provedor configurado.

    Args:
        settings: Configurações atuais.
        store: Cofre com os tokens e a chave.
        client: Cliente HTTP compartilhado; sem ele, o ChatGPT cria um próprio e o
            provedor compatível cria um por chamada.

    Returns:
        `ChatGPTProvider` para `ai_provider == "chatgpt"`; `CompatibleProvider` para
        `"compatible"`.
    """
    if settings.ai_provider == "compatible":
        return CompatibleProvider(
            base_url=settings.ai_base_url,
            model=settings.ai_model,
            api_key=store.get_api_key,
            client=client,
        )
    http = client or httpx.Client()
    return ChatGPTProvider(model=settings.chatgpt_model, session=Session(store, http), client=http)
