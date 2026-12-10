"""AI provider that uses the ChatGPT plan through the Responses API.

Rules from the official docs (https://developers.openai.com/siwc/token-sharing-open-source/):
`POST /v1/responses` with `store: false` and `stream: true`; no `temperature`,
`max_output_tokens`, `metadata` or `role: system` messages (the instructions go in
`instructions`); success only with the `response.completed` event; models come from
`GET /v1/models`.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from grifo.adapters.ai.chatgpt_auth import AuthError, Session, SessionExpired
from grifo.adapters.ai.effort import EffortMemory, is_effort_rejection
from grifo.core.actions import ActionError
from grifo.core.prompts import Prompt
from grifo.core.request import CallOptions

log = logging.getLogger(__name__)

API_BASE = "https://api.openai.com/v1"
RESPONSES_URL = f"{API_BASE}/responses"
MODELS_URL = f"{API_BASE}/models"
USAGE_URL = "https://chatgpt.com/settings/usage"
TIMEOUT_S = 60.0
RETRY_DELAY_S = 1.0

_SIGN_IN = "Sign in with ChatGPT in Settings"
_EXPIRED = "Your ChatGPT session expired. Sign in again in Settings"
# Models that rejected a reasoning effort since Grifo started.
_NO_EFFORT = EffortMemory()
_UNAVAILABLE_CODES = {
    "subscription_sharing_usage_unavailable",
    "subscription_sharing_user_unavailable",
}


class _Retry(Exception):
    """Internal signal: the request may be retried.

    Reasons: a 401, temporary unavailability, or a rejected reasoning effort.
    """

    def __init__(self, reason: str, error: ActionError):
        """Create the signal.

        Args:
            reason: `unauthorized`, `unavailable` or `effort`.
            error: Error to show if the request cannot be retried.
        """
        super().__init__(reason)
        self.reason = reason
        self.error = error


def reset_effort_memory() -> None:
    """Forget which models rejected a reasoning effort (the next calls send it again)."""
    _NO_EFFORT.clear()


def build_body(model: str, prompt: Prompt, effort: str | None = None) -> dict[str, Any]:
    """Build the Responses API request body.

    Args:
        model: Model slug.
        prompt: The request.
        effort: Reasoning effort (`low`, `medium`, `high`); `None` sends none.

    Returns:
        The body with `model`, `instructions`, one user message in `input`, `store`
        false, `stream` true and, with an effort, `reasoning.effort`.
    """
    body: dict[str, Any] = {
        "model": model,
        "instructions": prompt.instructions,
        "input": [{"role": "user", "content": prompt.user}],
        "store": False,
        "stream": True,
    }
    if effort:
        body["reasoning"] = {"effort": effort}
    return body


def _error_fields(data: Any) -> tuple[str, str, str]:
    """Extract code, message and parameter from an API error object.

    Args:
        data: Object that may hold `error: {code, message, param}`.

    Returns:
        `(code, message, param)`, with `""` for anything missing.
    """
    error = data.get("error") if isinstance(data, dict) else None
    if not isinstance(error, dict):
        return "", "", ""
    return tuple(  # type: ignore[return-value]
        error.get(k) if isinstance(error.get(k), str) else "" for k in ("code", "message", "param")
    )


def map_error(status: int | None, code: str, message: str, param: str = "") -> ActionError | _Retry:
    """Map a ChatGPT API error to what the interface shows.

    Args:
        status: HTTP status code, or `None` if the error came mid-stream.
        code: The API's `error.code`.
        message: The API's `error.message`.
        param: The API's `error.param`.

    Returns:
        The `ActionError` to show, or a `_Retry` when the request is worth retrying once.
    """
    if code == "subscription_sharing_usage_limit_exceeded":
        return ActionError("Your ChatGPT plan usage limit was reached", kind="usage_limit")
    if code == "subscription_sharing_user_not_eligible":
        return ActionError("Your ChatGPT account can't use its plan in Grifo")
    if code in _UNAVAILABLE_CODES:
        return _Retry(
            "unavailable",
            ActionError("ChatGPT plan usage is unavailable right now. Try again"),
        )
    if code == "subscription_sharing_unsupported_capability":
        return ActionError(f"Feature not supported by the plan: {param or 'unknown'}")
    if code == "subscription_sharing_invalid_user":
        return ActionError(_EXPIRED, kind="sign_in")
    if status == 401:
        return _Retry("unauthorized", ActionError(_EXPIRED, kind="sign_in"))
    detail = message or code or "no details"
    if status is None:
        return ActionError(f"ChatGPT did not finish the response: {detail}")
    return ActionError(f"ChatGPT returned error {status}: {detail}")


def _http_error(response: httpx.Response) -> ActionError | _Retry:
    """Interpret a failed HTTP response.

    Args:
        response: Response already read, with a non-2xx status.

    Returns:
        The error to show or the retry signal (`effort` when the model rejected the
        reasoning effort).
    """
    try:
        data = json.loads(response.text)
    except ValueError:
        data = None
    code, message, param = _error_fields(data)
    if not code and isinstance(data, dict) and isinstance(data.get("detail"), str):
        if response.status_code == 401:
            return _Retry("unauthorized", ActionError(_EXPIRED, kind="sign_in"))
        return ActionError(f"ChatGPT refused the request: {data['detail']}")
    if not message and not code:
        message = response.text.strip()[:200]
    error = map_error(response.status_code, code, message, param)
    if is_effort_rejection(response.status_code, code, message, param):
        return _Retry("effort", error if isinstance(error, ActionError) else error.error)
    return error


def iter_events(lines: Iterator[str]) -> Iterator[dict[str, Any]]:
    """Read an SSE stream and yield each JSON event.

    Args:
        lines: Lines of the response body.

    Yields:
        The JSON object of each event (with `type`). `data: [DONE]` lines, comments and
        non-JSON data are skipped.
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
    """Join the text of a Responses API stream.

    Args:
        lines: Lines of the response body.

    Returns:
        The answered text, stripped.

    Raises:
        ActionError: If the stream fails, is incomplete, ends without
            `response.completed` or has no text.
        _Retry: If the failure is a temporary unavailability.
    """
    parts: list[str] = []
    for event in iter_events(lines):
        kind = event.get("type")
        if kind == "response.output_text.delta" and isinstance(event.get("delta"), str):
            parts.append(event["delta"])
        elif kind == "response.completed":
            text = "".join(parts).strip()
            if not text:
                raise ActionError("The AI returned an empty response")
            return text
        elif kind == "response.failed":
            response = event.get("response")
            raise_error(map_error(None, *_error_fields(response)))
        elif kind == "response.incomplete":
            response = event.get("response") if isinstance(event.get("response"), dict) else {}
            details = response.get("incomplete_details")
            reason = details.get("reason") if isinstance(details, dict) else None
            raise ActionError(
                f"The ChatGPT response was incomplete ({reason or 'no reason given'})"
            )
        elif kind == "error":
            code = event.get("code") if isinstance(event.get("code"), str) else ""
            message = event.get("message") if isinstance(event.get("message"), str) else ""
            raise_error(map_error(None, code, message))
    raise ActionError("The ChatGPT response was interrupted. Try again")


def raise_error(error: ActionError | _Retry) -> None:
    """Raise the mapped error.

    Args:
        error: The error or the retry signal.

    Raises:
        ActionError: When `error` is an `ActionError`.
        _Retry: When `error` is a `_Retry`.
    """
    raise error


class ChatGPTProvider:
    """Uses the user's ChatGPT plan through the Responses API.

    Attributes:
        name: Name shown to the user.
    """

    name = "ChatGPT"

    def __init__(
        self,
        model: str,
        session: Session,
        client: httpx.Client,
        sleep: Callable[[float], None] = time.sleep,
    ):
        """Create the provider.

        Args:
            model: Slug of the chosen model.
            session: Session that provides and renews the tokens.
            client: HTTP client.
            sleep: Pause before retrying (injectable in tests).
        """
        self.model = model.strip()
        self._session = session
        self._client = client
        self._sleep = sleep

    def check_ready(self) -> None:
        """Check that there is a sign-in and a model, without making a request.

        Raises:
            ActionError: `kind="sign_in"` when signed out; `kind="not_configured"` with no
                model.
        """
        if not self._session.signed_in():
            raise ActionError(_SIGN_IN, kind="sign_in")
        if not self.model:
            raise ActionError("Choose a ChatGPT model in Settings", kind="not_configured")

    def _access_token(self, rejected: str | None = None) -> str:
        """Get a valid `access_token`, renewing it if needed.

        Args:
            rejected: Token that just got a 401, to force the renewal.

        Returns:
            The access token.

        Raises:
            ActionError: `kind="sign_in"` if signed out or the session ended; generic if
                the renewal fails for a temporary reason.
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

    def _attempt(self, token: str, prompt: Prompt, model: str, effort: str | None) -> str:
        """Make one streaming request.

        Args:
            token: Access token.
            prompt: The request.
            model: Model slug.
            effort: Reasoning effort, or `None` to send none.

        Returns:
            The answered text.

        Raises:
            ActionError: On a failure not worth retrying.
            _Retry: On 401, temporary unavailability or a rejected reasoning effort.
        """
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        try:
            with self._client.stream(
                "POST",
                RESPONSES_URL,
                headers=headers,
                json=build_body(model, prompt, effort),
                timeout=TIMEOUT_S,
            ) as response:
                if not response.is_success:
                    response.read()
                    raise_error(_http_error(response))
                return read_stream(response.iter_lines())
        except httpx.TimeoutException:
            raise ActionError("ChatGPT did not respond within 60 s") from None
        except httpx.TransportError as exc:
            raise ActionError(f"Could not connect to ChatGPT: {exc}") from None

    def complete(self, prompt: Prompt, options: CallOptions | None = None) -> str:
        """Send the prompt using the ChatGPT plan.

        Retries once after renewing the token if the API returns 401, and once after 1 s
        if plan usage is temporarily unavailable. A second 401 clears the tokens. If the
        model rejects the reasoning effort, retries once without it and stops sending it
        to that model until Grifo quits.

        Args:
            prompt: The request.
            options: Model and reasoning effort for this call; `None` uses the chosen
                model and sends no effort.

        Returns:
            The answered text, stripped.

        Raises:
            ActionError: With the right message and `kind` for the interface.
        """
        self.check_ready()
        model = (options.model if options else None) or self.model
        effort = options.effort if options else None
        if effort and _NO_EFFORT.rejects(model):
            effort = None
        log.info("Asking ChatGPT, model %s", model)
        token = self._access_token()
        retried: set[str] = set()
        while True:
            try:
                return self._attempt(token, prompt, model, effort)
            except _Retry as signal:
                if signal.reason == "effort":
                    if not effort:
                        raise signal.error from None
                    log.info("Model %s rejected the reasoning effort; retrying without it", model)
                    _NO_EFFORT.remember(model)
                    effort = None
                    continue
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
        """List the models the account can use through the plan.

        Returns:
            `(slug, display name)` pairs of the models with `visibility == "list"`, in
            API order.

        Raises:
            ActionError: When signed out, the session expired or the API fails.
        """
        if not self._session.signed_in():
            raise ActionError(_SIGN_IN, kind="sign_in")
        token = self._access_token()
        try:
            response = self._client.get(
                MODELS_URL, headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT_S
            )
        except httpx.HTTPError as exc:
            raise ActionError(f"Could not connect to ChatGPT: {exc}") from None
        if not response.is_success:
            error = _http_error(response)
            raise error.error if isinstance(error, _Retry) else error
        try:
            data = response.json()
        except ValueError:
            raise ActionError("Invalid response from ChatGPT") from None
        models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(models, list):
            raise ActionError("Invalid response from ChatGPT")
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
        """Make a minimal request to check the sign-in and model.

        Returns:
            "Connection OK".

        Raises:
            ActionError: On any failure (the message says why).
        """
        self.complete(
            Prompt(instructions="Reply exactly with what is asked.", user="Reply only: OK")
        )
        return "Connection OK"
