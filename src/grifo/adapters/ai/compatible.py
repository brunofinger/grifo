"""Provedor de IA para qualquer API compatível com a OpenAI (chat completions).

Serve para OpenAI com chave, OpenRouter, Ollama, LM Studio e outros. Sem streaming.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx

from grifo.core.actions import ActionError
from grifo.core.prompts import Prompt

TIMEOUT_S = 30.0
_CHAT_PATH = "/chat/completions"


def endpoint(base_url: str) -> str:
    """Monta o endereço de chat completions a partir do endereço base.

    Args:
        base_url: Endereço base (ex.: `https://api.openai.com/v1`).

    Returns:
        O endereço terminado em `/chat/completions` (sem duplicar se já terminar assim).
    """
    url = base_url.strip().rstrip("/")
    return url if url.endswith(_CHAT_PATH) else url + _CHAT_PATH


def build_body(model: str, prompt: Prompt) -> dict[str, Any]:
    """Monta o corpo JSON da requisição.

    Args:
        model: Nome do modelo.
        prompt: O pedido.

    Returns:
        O corpo com o modelo, as mensagens de sistema e de usuário, `temperature` 0.2 e
        `stream` falso.
    """
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": prompt.instructions},
            {"role": "user", "content": prompt.user},
        ],
        "temperature": 0.2,
        "stream": False,
    }


def _error_detail(body: str) -> str:
    """Extrai a mensagem de erro de uma resposta que não deu certo.

    Args:
        body: Corpo da resposta.

    Returns:
        `error.message` (ou `error`, se for texto) do JSON; senão os 200 primeiros
        caracteres do corpo; senão "sem detalhes".
    """
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
        if isinstance(error, str):
            return error
    return body.strip()[:200] or "sem detalhes"


def parse_response(status: int, body: str) -> str:
    """Interpreta a resposta da API.

    Args:
        status: Código HTTP.
        body: Corpo da resposta.

    Returns:
        O conteúdo de `choices[0].message.content`, sem espaços nas pontas.

    Raises:
        ActionError: Se o status não for 2xx, se o corpo não for JSON ou se não houver
            conteúdo.
    """
    if not 200 <= status < 300:
        raise ActionError(f"A IA respondeu com erro {status}: {_error_detail(body)}")
    try:
        data = json.loads(body)
    except ValueError:
        raise ActionError("Resposta inválida da IA") from None
    content = None
    if isinstance(data, dict):
        choices = data.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict):
                content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ActionError("A IA devolveu uma resposta vazia")
    return content.strip()


class CompatibleProvider:
    """Chama uma API compatível com a OpenAI.

    Attributes:
        name: Nome mostrado ao usuário.
    """

    name = "API compatível"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: Callable[[], str],
        client: httpx.Client | None = None,
    ):
        """Cria o provedor.

        Args:
            base_url: Endereço base da API.
            model: Nome do modelo.
            api_key: Função que devolve a chave atual (lida a cada chamada; vazia = sem
                `Authorization`, útil para Ollama).
            client: Cliente HTTP a usar; sem ele, cada chamada cria e fecha o seu.
        """
        self.base_url = base_url.strip()
        self.model = model.strip()
        self._api_key = api_key
        self._client = client

    def check_ready(self) -> None:
        """Confere se endereço e modelo estão preenchidos.

        Raises:
            ActionError: `kind="not_configured"` se faltar endereço ou modelo.
        """
        if not self.base_url or not self.model:
            raise ActionError("Configure a IA em Configurações", kind="not_configured")

    def _headers(self) -> dict[str, str]:
        """Monta os cabeçalhos da requisição.

        Returns:
            `Content-Type` e, se houver chave, `Authorization: Bearer <chave>`.
        """
        headers = {"Content-Type": "application/json"}
        key = self._api_key().strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _post(self, client: httpx.Client, prompt: Prompt) -> httpx.Response:
        """Envia a requisição, traduzindo falhas de rede para mensagens ao usuário.

        Args:
            client: Cliente HTTP.
            prompt: O pedido.

        Returns:
            A resposta HTTP, qualquer que seja o status.

        Raises:
            ActionError: Em timeout ou falha de conexão.
        """
        try:
            return client.post(
                endpoint(self.base_url),
                headers=self._headers(),
                json=build_body(self.model, prompt),
                timeout=TIMEOUT_S,
            )
        except httpx.TimeoutException:
            raise ActionError("A IA não respondeu em 30 s") from None
        except httpx.TransportError as exc:
            raise ActionError(f"Não foi possível conectar à IA: {exc}") from None

    def complete(self, prompt: Prompt) -> str:
        """Envia o prompt e devolve a resposta.

        Args:
            prompt: O pedido.

        Returns:
            O texto respondido, sem espaços nas pontas.

        Raises:
            ActionError: Se não estiver configurado ou em qualquer falha da chamada.
        """
        self.check_ready()
        if self._client is not None:
            response = self._post(self._client, prompt)
        else:
            with httpx.Client() as client:
                response = self._post(client, prompt)
        return parse_response(response.status_code, response.text)

    def test_connection(self) -> str:
        """Faz uma chamada mínima para conferir a configuração.

        Returns:
            "Conexão OK".

        Raises:
            ActionError: Em qualquer falha (a mensagem diz o motivo).
        """
        self.complete(
            Prompt(instructions="Responda exatamente o que for pedido.", user="Responda apenas: OK")
        )
        return "Conexão OK"
