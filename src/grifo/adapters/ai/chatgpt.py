"""Provedor de IA que usa o plano do ChatGPT pela Responses API.

Regras da doc oficial (https://developers.openai.com/siwc/token-sharing-open-source/):
`POST /v1/responses` com `store: false` e `stream: true`; sem `temperature`,
`max_output_tokens`, `metadata` nem mensagens `role: system` (as instruções vão em
`instructions`); sucesso só com o evento `response.completed`; modelos vêm de `GET /v1/models`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from grifo.adapters.ai.chatgpt_auth import AuthError, Session, SessionExpired
from grifo.core.actions import ActionError
from grifo.core.prompts import Prompt

API_BASE = "https://api.openai.com/v1"
RESPONSES_URL = f"{API_BASE}/responses"
MODELS_URL = f"{API_BASE}/models"
USAGE_URL = "https://chatgpt.com/settings/usage"
TIMEOUT_S = 60.0
RETRY_DELAY_S = 1.0

_SIGN_IN = "Entre com o ChatGPT em Configurações"
_EXPIRED = "Sua sessão do ChatGPT expirou. Entre de novo em Configurações"
_UNAVAILABLE_CODES = {
    "subscription_sharing_usage_unavailable",
    "subscription_sharing_user_unavailable",
}


class _Retry(Exception):
    """Sinal interno: o pedido pode ser repetido (401 ou indisponibilidade temporária)."""

    def __init__(self, reason: str, error: ActionError):
        """Cria o sinal.

        Args:
            reason: `unauthorized` ou `unavailable`.
            error: Erro a mostrar se não der para repetir.
        """
        super().__init__(reason)
        self.reason = reason
        self.error = error


def build_body(model: str, prompt: Prompt) -> dict[str, Any]:
    """Monta o corpo do pedido à Responses API.

    Args:
        model: Slug do modelo.
        prompt: O pedido.

    Returns:
        O corpo com `model`, `instructions`, uma mensagem de usuário em `input`,
        `store` falso e `stream` verdadeiro.
    """
    return {
        "model": model,
        "instructions": prompt.instructions,
        "input": [{"role": "user", "content": prompt.user}],
        "store": False,
        "stream": True,
    }


def _error_fields(data: Any) -> tuple[str, str, str]:
    """Extrai código, mensagem e parâmetro de um objeto de erro da API.

    Args:
        data: Objeto que pode ter `error: {code, message, param}`.

    Returns:
        `(code, message, param)`, com `""` no que faltar.
    """
    error = data.get("error") if isinstance(data, dict) else None
    if not isinstance(error, dict):
        return "", "", ""
    return tuple(  # type: ignore[return-value]
        error.get(k) if isinstance(error.get(k), str) else "" for k in ("code", "message", "param")
    )


def map_error(status: int | None, code: str, message: str, param: str = "") -> ActionError | _Retry:
    """Traduz um erro da API do ChatGPT para o que a interface mostra.

    Args:
        status: Código HTTP, ou `None` se o erro veio no meio do stream.
        code: `error.code` da API.
        message: `error.message` da API.
        param: `error.param` da API.

    Returns:
        O `ActionError` a mostrar, ou um `_Retry` quando vale repetir o pedido uma vez.
    """
    if code == "subscription_sharing_usage_limit_exceeded":
        return ActionError("Limite de uso do seu plano do ChatGPT atingido", kind="usage_limit")
    if code == "subscription_sharing_user_not_eligible":
        return ActionError("Sua conta do ChatGPT não pode usar o plano no Grifo")
    if code in _UNAVAILABLE_CODES:
        return _Retry(
            "unavailable",
            ActionError("O uso do plano do ChatGPT está indisponível agora. Tente de novo"),
        )
    if code == "subscription_sharing_unsupported_capability":
        return ActionError(f"Recurso não suportado pelo plano: {param or 'desconhecido'}")
    if code == "subscription_sharing_invalid_user":
        return ActionError(_EXPIRED, kind="sign_in")
    if status == 401:
        return _Retry("unauthorized", ActionError(_EXPIRED, kind="sign_in"))
    detail = message or code or "sem detalhes"
    if status is None:
        return ActionError(f"O ChatGPT não concluiu a resposta: {detail}")
    return ActionError(f"O ChatGPT respondeu com erro {status}: {detail}")


def _http_error(response: httpx.Response) -> ActionError | _Retry:
    """Interpreta uma resposta HTTP que não deu certo.

    Args:
        response: Resposta já lida, com status diferente de 2xx.

    Returns:
        O erro a mostrar ou o sinal de repetir.
    """
    try:
        data = json.loads(response.text)
    except ValueError:
        data = None
    code, message, param = _error_fields(data)
    if not code and isinstance(data, dict) and isinstance(data.get("detail"), str):
        if response.status_code == 401:
            return _Retry("unauthorized", ActionError(_EXPIRED, kind="sign_in"))
        return ActionError(f"O ChatGPT recusou o pedido: {data['detail']}")
    if not message and not code:
        message = response.text.strip()[:200]
    return map_error(response.status_code, code, message, param)


def iter_events(lines: Iterator[str]) -> Iterator[dict[str, Any]]:
    """Lê um stream SSE e devolve cada evento JSON.

    Args:
        lines: Linhas do corpo da resposta.

    Yields:
        O objeto JSON de cada evento (com `type`). Linhas `data: [DONE]`, comentários e
        dados que não são JSON são ignorados.
    """
    data_lines: list[str] = []
    for line in [*lines, ""]:
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        elif line == "" and data_lines:
            raw = "\n".join(data_lines)
            data_lines = []
            if raw == "[DONE]":
                continue
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            if isinstance(event, dict):
                yield event


def read_stream(lines: Iterator[str]) -> str:
    """Junta o texto de um stream da Responses API.

    Args:
        lines: Linhas do corpo da resposta.

    Returns:
        O texto respondido, sem espaços nas pontas.

    Raises:
        ActionError: Se o stream falhar, ficar incompleto, terminar sem
            `response.completed` ou não tiver texto.
        _Retry: Se a falha for uma indisponibilidade temporária.
    """
    parts: list[str] = []
    for event in iter_events(lines):
        kind = event.get("type")
        if kind == "response.output_text.delta" and isinstance(event.get("delta"), str):
            parts.append(event["delta"])
        elif kind == "response.completed":
            text = "".join(parts).strip()
            if not text:
                raise ActionError("A IA devolveu uma resposta vazia")
            return text
        elif kind == "response.failed":
            response = event.get("response")
            raise_error(map_error(None, *_error_fields(response)))
        elif kind == "response.incomplete":
            response = event.get("response") if isinstance(event.get("response"), dict) else {}
            details = response.get("incomplete_details")
            reason = details.get("reason") if isinstance(details, dict) else None
            raise ActionError(f"A resposta do ChatGPT ficou incompleta ({reason or 'sem motivo'})")
        elif kind == "error":
            code = event.get("code") if isinstance(event.get("code"), str) else ""
            message = event.get("message") if isinstance(event.get("message"), str) else ""
            raise_error(map_error(None, code, message))
    raise ActionError("A resposta do ChatGPT foi interrompida. Tente de novo")


def raise_error(error: ActionError | _Retry) -> None:
    """Lança o erro mapeado.

    Args:
        error: O erro ou o sinal de repetir.

    Raises:
        ActionError: Quando `error` é um `ActionError`.
        _Retry: Quando `error` é um `_Retry`.
    """
    raise error


class ChatGPTProvider:
    """Usa o plano do ChatGPT do usuário pela Responses API.

    Attributes:
        name: Nome mostrado ao usuário.
    """

    name = "ChatGPT"

    def __init__(
        self,
        model: str,
        session: Session,
        client: httpx.Client,
        sleep: Callable[[float], None] = time.sleep,
    ):
        """Cria o provedor.

        Args:
            model: Slug do modelo escolhido.
            session: Sessão que fornece e renova os tokens.
            client: Cliente HTTP.
            sleep: Pausa antes de repetir (injetável nos testes).
        """
        self.model = model.strip()
        self._session = session
        self._client = client
        self._sleep = sleep

    def check_ready(self) -> None:
        """Confere se há login e modelo, sem fazer requisição.

        Raises:
            ActionError: `kind="sign_in"` sem login; `kind="not_configured"` sem modelo.
        """
        if not self._session.signed_in():
            raise ActionError(_SIGN_IN, kind="sign_in")
        if not self.model:
            raise ActionError(
                "Escolha um modelo do ChatGPT em Configurações", kind="not_configured"
            )

    def _access_token(self, rejected: str | None = None) -> str:
        """Pega um `access_token` válido, renovando se preciso.

        Args:
            rejected: Token que acabou de receber 401, para forçar a renovação.

        Returns:
            O token de acesso.

        Raises:
            ActionError: `kind="sign_in"` se não houver login ou a sessão tiver acabado;
                genérico se a renovação falhar por motivo temporário.
        """
        try:
            tokens = self._session.force_refresh(rejected) if rejected else self._session.tokens()
        except SessionExpired:
            raise ActionError(_EXPIRED, kind="sign_in") from None
        except AuthError as exc:
            raise ActionError(str(exc)) from None
        if tokens is None:
            raise ActionError(_SIGN_IN, kind="sign_in")
        return tokens.access_token

    def _attempt(self, token: str, prompt: Prompt) -> str:
        """Faz um pedido com streaming.

        Args:
            token: Token de acesso.
            prompt: O pedido.

        Returns:
            O texto respondido.

        Raises:
            ActionError: Em falha que não vale repetir.
            _Retry: Em 401 ou indisponibilidade temporária.
        """
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        try:
            with self._client.stream(
                "POST",
                RESPONSES_URL,
                headers=headers,
                json=build_body(self.model, prompt),
                timeout=TIMEOUT_S,
            ) as response:
                if not response.is_success:
                    response.read()
                    raise_error(_http_error(response))
                return read_stream(response.iter_lines())
        except httpx.TimeoutException:
            raise ActionError("O ChatGPT não respondeu em 60 s") from None
        except httpx.TransportError as exc:
            raise ActionError(f"Não foi possível conectar ao ChatGPT: {exc}") from None

    def complete(self, prompt: Prompt) -> str:
        """Envia o prompt usando o plano do ChatGPT.

        Repete uma vez após renovar o token se a API der 401, e uma vez após 1 s se o uso
        do plano estiver temporariamente indisponível. Um segundo 401 apaga os tokens.

        Args:
            prompt: O pedido.

        Returns:
            O texto respondido, sem espaços nas pontas.

        Raises:
            ActionError: Com a mensagem e o `kind` certos para a interface.
        """
        self.check_ready()
        token = self._access_token()
        retried: set[str] = set()
        while True:
            try:
                return self._attempt(token, prompt)
            except _Retry as signal:
                if signal.reason in retried:
                    if signal.reason == "unauthorized":
                        self._session.clear()
                    raise signal.error from None
                retried.add(signal.reason)
                if signal.reason == "unauthorized":
                    token = self._access_token(rejected=token)
                else:
                    self._sleep(RETRY_DELAY_S)

    def list_models(self) -> list[tuple[str, str]]:
        """Lista os modelos que a conta pode usar pelo plano.

        Returns:
            Pares `(slug, nome para exibir)` dos modelos com `visibility == "list"`, na
            ordem da API.

        Raises:
            ActionError: Sem login, sessão expirada ou falha da API.
        """
        if not self._session.signed_in():
            raise ActionError(_SIGN_IN, kind="sign_in")
        token = self._access_token()
        try:
            response = self._client.get(
                MODELS_URL, headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT_S
            )
        except httpx.HTTPError as exc:
            raise ActionError(f"Não foi possível conectar ao ChatGPT: {exc}") from None
        if not response.is_success:
            error = _http_error(response)
            raise error.error if isinstance(error, _Retry) else error
        try:
            data = response.json()
        except ValueError:
            raise ActionError("Resposta inválida do ChatGPT") from None
        models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(models, list):
            raise ActionError("Resposta inválida do ChatGPT")
        result = []
        for item in models:
            if not isinstance(item, dict) or item.get("visibility") != "list":
                continue
            slug = item.get("slug")
            if not isinstance(slug, str) or not slug:
                continue
            name = item.get("display_name")
            result.append((slug, name if isinstance(name, str) and name else slug))
        return result

    def test_connection(self) -> str:
        """Faz um pedido mínimo para conferir login e modelo.

        Returns:
            "Conexão OK".

        Raises:
            ActionError: Em qualquer falha (a mensagem diz o motivo).
        """
        self.complete(
            Prompt(instructions="Responda exatamente o que for pedido.", user="Responda apenas: OK")
        )
        return "Conexão OK"
