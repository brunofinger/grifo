"""Interfaces (ports) that the core uses and the adapters implement."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from grifo.core.prompts import Prompt


class Cipher(Protocol):
    """Reversible cipher used by the secrets vault."""

    def protect(self, data: bytes) -> bytes:
        """Encrypt the bytes.

        Args:
            data: Plain bytes.

        Returns:
            The encrypted bytes.
        """
        ...

    def unprotect(self, data: bytes) -> bytes:
        """Decrypt the bytes.

        Args:
            data: Bytes encrypted by `protect`.

        Returns:
            The plain bytes.

        Raises:
            ValueError: If the bytes cannot be decrypted.
        """
        ...


@runtime_checkable
class Provider(Protocol):
    """An AI service (ChatGPT plan or OpenAI-compatible API).

    Attributes:
        name: Name shown to the user (e.g. "ChatGPT", "Compatible API").
    """

    name: str

    def check_ready(self) -> None:
        """Check that the AI can be called now, without making a request.

        Raises:
            ActionError: With `kind` `not_configured` or `sign_in` when something is missing.
        """
        ...

    def complete(self, prompt: Prompt) -> str:
        """Send the prompt and return the answer.

        Args:
            prompt: The request.

        Returns:
            The answered text, trimmed.

        Raises:
            ActionError: With the message for the user on any failure.
        """
        ...

    def test_connection(self) -> str:
        """Make a minimal call to check the configuration.

        Returns:
            "Connection OK".

        Raises:
            ActionError: With the message for the user on any failure.
        """
        ...
