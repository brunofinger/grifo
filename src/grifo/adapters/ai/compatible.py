"""AI provider for any OpenAI-compatible API (chat completions).

Works with OpenAI with a key, OpenRouter, Ollama, LM Studio and others. No streaming.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx

from grifo.core.actions import ActionError
from grifo.core.prompts import Prompt
from grifo.core.request import CallOptions

TIMEOUT_S = 30.0
_CHAT_PATH = "/chat/completions"


def endpoint(base_url: str) -> str:
    """Build the chat completions URL from the base URL.

    Args:
        base_url: Base URL (e.g. `https://api.openai.com/v1`).

    Returns:
        The URL ending in `/chat/completions` (not duplicated if it already ends so).
    """
    url = base_url.strip().rstrip("/")
    return url if url.endswith(_CHAT_PATH) else url + _CHAT_PATH


def build_body(model: str, prompt: Prompt) -> dict[str, Any]:
    """Build the JSON request body.

    Args:
        model: Model name.
        prompt: The request.

    Returns:
        The body with the model, the system and user messages, `temperature` 0.2 and
        `stream` false.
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
    ):
        """Create the provider.

        Args:
            base_url: API base URL.
            model: Model name.
            api_key: Function returning the current key (read on every call; empty means
                no `Authorization`, useful for Ollama).
            client: HTTP client to use; without it, each call creates and closes its own.
        """
        self.base_url = base_url.strip()
        self.model = model.strip()
        self._api_key = api_key
        self._client = client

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

    def _post(self, client: httpx.Client, prompt: Prompt) -> httpx.Response:
        """Send the request, turning network failures into user messages.

        Args:
            client: HTTP client.
            prompt: The request.

        Returns:
            The HTTP response, whatever its status.

        Raises:
            ActionError: On timeout or connection failure.
        """
        try:
            return client.post(
                endpoint(self.base_url),
                headers=self._headers(),
                json=build_body(self.model, prompt),
                timeout=TIMEOUT_S,
            )
        except httpx.TimeoutException:
            raise ActionError("The AI did not respond within 30 s") from None
        except httpx.TransportError as exc:
            raise ActionError(f"Could not connect to the AI: {exc}") from None

    def complete(self, prompt: Prompt, options: CallOptions | None = None) -> str:
        """Send the prompt and return the answer.

        Args:
            prompt: The request.
            options: Model and reasoning effort for this call (not applied yet).

        Returns:
            The answered text, stripped.

        Raises:
            ActionError: If not configured or on any failure of the call.
        """
        self.check_ready()
        if self._client is not None:
            response = self._post(self._client, prompt)
        else:
            with httpx.Client() as client:
                response = self._post(client, prompt)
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
