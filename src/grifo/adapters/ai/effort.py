"""Reasoning effort: telling when a model rejects it, and remembering those models."""

from __future__ import annotations

import threading

_UNSUPPORTED_CAPABILITY = "subscription_sharing_unsupported_capability"


def is_effort_rejection(status: int | None, code: str, message: str, param: str) -> bool:
    """Tell whether an API error means the model does not accept a reasoning effort.

    Args:
        status: HTTP status code, or `None` for an error inside a stream.
        code: The API's `error.code`.
        message: The API's `error.message`.
        param: The API's `error.param`.

    Returns:
        `True` for a 400 (or the ChatGPT plan's "unsupported capability" error) that names
        the reasoning parameter in `param` or in the message.
    """
    if status != 400 and code != _UNSUPPORTED_CAPABILITY:
        return False
    return param.startswith("reasoning") or "reasoning" in message.lower()


class EffortMemory:
    """The models that rejected a reasoning effort during this session.

    Providers are built for every action, so the memory lives outside them (one per
    provider module) and lasts until Grifo quits. Safe to use from several threads
    ("Translate to all languages" calls the AI in parallel).
    """

    def __init__(self) -> None:
        """Create an empty memory."""
        self._models: set[str] = set()
        self._lock = threading.Lock()

    def rejects(self, model: str) -> bool:
        """Tell whether a model already rejected the effort.

        Args:
            model: Model name.

        Returns:
            `True` if the effort must not be sent to it.
        """
        with self._lock:
            return model in self._models

    def remember(self, model: str) -> None:
        """Record that a model rejected the effort.

        Args:
            model: Model name.
        """
        with self._lock:
            self._models.add(model)

    def clear(self) -> None:
        """Forget every model (the next calls send the effort again)."""
        with self._lock:
            self._models.clear()
