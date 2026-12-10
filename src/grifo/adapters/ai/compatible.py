"""AI provider for any OpenAI-compatible API (chat completions).

Works with OpenAI with a key, OpenRouter, Ollama, LM Studio and others. No streaming.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

import httpx

from grifo.adapters.ai.effort import EffortMemory, is_effort_rejection
from grifo.core.actions import ActionError
from grifo.core.prompts import Prompt
from grifo.core.request import CallOptions

log = logging.getLogger(__name__)

TIMEOUT_S = 30.0
_CHAT_PATH = "/chat/completions"
# Models that rejected a reasoning effort since Grifo started.
_NO_EFFORT = EffortMemory()


def reset_effort_memory() -> None:
    """Forget which models rejected a reasoning effort (the next calls send it again)."""
    _NO_EFFORT.clear()


def endpoint(base_url: str) -> str:
    """Build the chat completions URL from the base URL.

    Args:
        base_url: Base URL (e.g. `https://api.openai.com/v1`).

    Returns:
        The URL ending in `/chat/completions` (not duplicated if it already ends so).
    """
    url = base_url.strip().rstrip("/")
    return url if url.endswith(_CHAT_PATH) else url + _CHAT_PATH


def build_body(model: str, prompt: Prompt, effort: str | None = None) -> dict[str, Any]:
    """Build the JSON request body.

    Args:
        model: Model name.
        prompt: The request.
        effort: Reasoning effort (`low`, `medium`, `high`); `None` sends none.

    Returns:
        The body with the model, the system and user messages, `temperature` 0.2,
        `stream` false and, with an effort, `reasoning_effort`.
    """
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": prompt.instructions},
            {"role": "user", "content": prompt.user},
        ],
        "temperature": 0.2,
        "stream": False,
    }
    if effort:
        body["reasoning_effort"] = effort
    return body


def _rejects_effort(response: httpx.Response) -> bool:
    """Tell whether a failed response means the model does not accept a reasoning effort.

    Args:
        response: The HTTP response.

    Returns:
        `True` for a 400 whose error names the reasoning parameter.
    """
    if response.status_code != 400:
        return False
    try:
        data = json.loads(response.text)
    except ValueError:
        data = None
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        code = error.get("code") if isinstance(error.get("code"), str) else ""
        message = error.get("message") if isinstance(error.get("message"), str) else ""
        param = error.get("param") if isinstance(error.get("param"), str) else ""
    else:
        code, param = "", ""
        message = error if isinstance(error, str) else response.text[:200]
    return is_effort_rejection(response.status_code, code, message, param)


def _error_detail(body: str) -> str:
    """Extract the error message from a failed response.

    Args:
        body: Response body.

    Returns:
        `error.message` (or `error`, if it is a string) from the JSON; otherwise the
        first 200 characters of the body; otherwise "no details".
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
    return body.strip()[:200] or "no details"


def parse_response(status: int, body: str) -> str:
    """Parse the API response.

    Args:
        status: HTTP status code.
        body: Response body.

    Returns:
        The content of `choices[0].message.content`, stripped.

    Raises:
        ActionError: If the status is not 2xx, the body is not JSON or there is no
            content.
    """
    if not 200 <= status < 300:
        raise ActionError(f"The AI returned error {status}: {_error_detail(body)}")
    try:
        data = json.loads(body)
    except ValueError:
        raise ActionError("Invalid response from the AI") from None
    content = None
    if isinstance(data, dict):
        choices = data.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict):
                content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ActionError("The AI returned an empty response")
    return content.strip()


class CompatibleProvider:
    """Calls an OpenAI-compatible API.

    Attributes:
        name: Name shown to the user.
    """

    name = "Compatible API"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: Callable[[], str],
        client: httpx.Client | None = None,
        send_effort: bool = False,
    ):
        """Create the provider.

        Args:
            base_url: API base URL.
            model: Model name.
            api_key: Function returning the current key (read on every call; empty means
                no `Authorization`, useful for Ollama).
            client: HTTP client to use; without it, each call creates and closes its own.
            send_effort: Whether to send the reasoning effort (only some servers accept
                it).
        """
        self.base_url = base_url.strip()
        self.model = model.strip()
        self._api_key = api_key
        self._client = client
        self._send_effort = send_effort

    def check_ready(self) -> None:
        """Check that the URL and model are filled in.

        Raises:
            ActionError: `kind="not_configured"` if the URL or model is missing.
        """
        if not self.base_url or not self.model:
            raise ActionError("Set up the AI in Settings", kind="not_configured")

    def _headers(self) -> dict[str, str]:
        """Build the request headers.

        Returns:
            `Content-Type` and, if there is a key, `Authorization: Bearer <key>`.
        """
        headers = {"Content-Type": "application/json"}
        key = self._api_key().strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _post(
        self, client: httpx.Client, prompt: Prompt, model: str, effort: str | None
    ) -> httpx.Response:
        """Send the request, turning network failures into user messages.

        Args:
            client: HTTP client.
            prompt: The request.
            model: Model name.
            effort: Reasoning effort, or `None` to send none.

        Returns:
            The HTTP response, whatever its status.

        Raises:
            ActionError: On timeout or connection failure.
        """
        try:
            return client.post(
                endpoint(self.base_url),
                headers=self._headers(),
                json=build_body(model, prompt, effort),
                timeout=TIMEOUT_S,
            )
        except httpx.TimeoutException:
            raise ActionError("The AI did not respond within 30 s") from None
        except httpx.TransportError as exc:
            raise ActionError(f"Could not connect to the AI: {exc}") from None

    def _send(
        self, client: httpx.Client, prompt: Prompt, model: str, effort: str | None
    ) -> httpx.Response:
        """Send the request; if the model rejects the effort, send it again without it.

        Args:
            client: HTTP client.
            prompt: The request.
            model: Model name.
            effort: Reasoning effort, or `None` to send none.

        Returns:
            The HTTP response, whatever its status.

        Raises:
            ActionError: On timeout or connection failure.
        """
        response = self._post(client, prompt, model, effort)
        if effort and _rejects_effort(response):
            log.info("Model %s rejected the reasoning effort; retrying without it", model)
            _NO_EFFORT.remember(model)
            response = self._post(client, prompt, model, None)
        return response

    def complete(self, prompt: Prompt, options: CallOptions | None = None) -> str:
        """Send the prompt and return the answer.

        The reasoning effort is sent only when the provider was built with
        `send_effort=True`, and never again to a model that rejected it.

        Args:
            prompt: The request.
            options: Model and reasoning effort for this call; `None` uses the configured
                model and sends no effort.

        Returns:
            The answered text, stripped.

        Raises:
            ActionError: If not configured or on any failure of the call.
        """
        self.check_ready()
        model = (options.model if options else None) or self.model
        effort = options.effort if options and self._send_effort else None
        if effort and _NO_EFFORT.rejects(model):
            effort = None
        log.info("Asking the compatible API, model %s", model)
        if self._client is not None:
            response = self._send(self._client, prompt, model, effort)
        else:
            with httpx.Client() as client:
                response = self._send(client, prompt, model, effort)
        return parse_response(response.status_code, response.text)

    def test_connection(self) -> str:
        """Make a minimal call to check the configuration.

        Returns:
            "Connection OK".

        Raises:
            ActionError: On any failure (the message says why).
        """
        self.complete(
            Prompt(instructions="Reply exactly with what is asked.", user="Reply only: OK")
        )
        return "Connection OK"
