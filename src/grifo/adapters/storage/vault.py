"""Secrets vault: ChatGPT tokens and the API key.

A single file (`vault.bin`, next to `config.json`) holding encrypted JSON. On Windows the
cipher is DPAPI (only the same Windows user can decrypt it). Outside Windows, which is
for development only, the file is not encrypted but has 0600 permissions.

Nothing from here may end up in logs, error messages or URLs.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from grifo.adapters.storage.config import config_path
from grifo.core.ports import Cipher

log = logging.getLogger(__name__)

API_KEY_ENV = "GRIFO_AI_API_KEY"


class PlainCipher:
    """Does not encrypt. Only for development outside Windows."""

    def protect(self, data: bytes) -> bytes:
        """Return the bytes unencrypted.

        Args:
            data: Plain bytes.

        Returns:
            The same bytes.
        """
        return data

    def unprotect(self, data: bytes) -> bytes:
        """Return the bytes as they are.

        Args:
            data: Bytes written by `protect`.

        Returns:
            The same bytes.
        """
        return data


def default_cipher(platform: str = sys.platform) -> Cipher:
    """Choose the vault cipher for the current system.

    Args:
        platform: Value of `sys.platform` (injectable in tests).

    Returns:
        `DpapiCipher` on Windows; `PlainCipher` on other systems.
    """
    if platform == "win32":
        from grifo.adapters.windows.win32 import DpapiCipher

        return DpapiCipher()
    return PlainCipher()


def vault_path(environ: Mapping[str, str] = os.environ, platform: str = sys.platform) -> Path:
    """Tell where the vault lives: `vault.bin` in the same folder as `config.json`.

    Args:
        environ: Environment variables (injectable in tests).
        platform: Value of `sys.platform` (injectable in tests).

    Returns:
        The path of `vault.bin`.
    """
    return config_path(environ, platform).with_name("vault.bin")


@dataclass
class ChatGPTTokens:
    """Tokens of the "Sign in with ChatGPT" session.

    Secret fields are left out of `repr`, so they never end up in logs.

    Attributes:
        client_id: The ID issued to this installation (`oaiapp_…`), never
            `dynamic_agent_client`.
        access_token: Access token (valid for about 1 hour).
        refresh_token: Refresh token (30 days; changes on every refresh).
        id_token: OpenID token with the account details.
        expires_at: When `access_token` expires, in seconds since the Unix epoch.
        scope: Granted scopes, separated by spaces.
    """

    client_id: str
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    id_token: str = field(repr=False)
    expires_at: float
    scope: str

    @classmethod
    def from_dict(cls, data: Any) -> ChatGPTTokens | None:
        """Rebuild the tokens from what was stored in the vault.

        Args:
            data: Value read from the vault.

        Returns:
            The tokens, or `None` if a field is missing or has the wrong type.
        """
        if not isinstance(data, dict):
            return None
        try:
            values = {f.name: data[f.name] for f in fields(cls)}
        except KeyError:
            return None
        if not all(isinstance(values[k], str) for k in values if k != "expires_at"):
            return None
        if not isinstance(values["expires_at"], int | float):
            return None
        values["expires_at"] = float(values["expires_at"])
        return cls(**values)


class SecretStore:
    """Read and write Grifo's secrets in an encrypted file.

    Every operation reads the file again, so two objects on the same path see the same
    data. A missing, corrupted or other-user file is treated as an empty vault.
    """

    def __init__(self, path: Path | None = None, cipher: Cipher | None = None):
        """Create the vault.

        Args:
            path: File path; defaults to `vault_path()`.
            cipher: Cipher to use; defaults to `default_cipher()`.
        """
        self.path = path or vault_path()
        self.cipher = cipher or default_cipher()

    # --- reading and writing the file -------------------------------------------------

    def _read(self) -> dict[str, Any]:
        """Read and decrypt the file without ever raising.

        Returns:
            The vault content, or `{}` if it does not exist or cannot be read.
        """
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return {}
        except OSError as exc:
            log.warning("Could not read the vault: %s", type(exc).__name__)
            return {}
        try:
            data = json.loads(self.cipher.unprotect(raw).decode("utf-8"))
        except Exception:  # wrong cipher, corrupted file, invalid JSON
            log.warning("Unreadable vault at %s; treating it as empty", self.path)
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, data: dict[str, Any]) -> None:
        """Encrypt and write the vault atomically (temporary file + `os.replace`).

        Args:
            data: Full vault content.

        Raises:
            OSError: If the file cannot be written. The previous file stays intact.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        blob = self.cipher.protect(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        # mkstemp creates the file with 0600 permissions
        fd, tmp = tempfile.mkstemp(prefix=".vault-", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(blob)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _update(self, key: str, value: Any) -> None:
        """Replace one vault item and write, leaving the others untouched.

        Args:
            key: Item name (`api_key`, `chatgpt` or `chatgpt_registration_reset`).
            value: New value; `None` deletes the item.
        """
        data = self._read()
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
        self._write(data)

    # --- API key ----------------------------------------------------------------------

    def api_key_from_env(self, environ: Mapping[str, str] = os.environ) -> str | None:
        """Read the key from the `GRIFO_AI_API_KEY` variable.

        Args:
            environ: Environment variables (injectable in tests).

        Returns:
            The trimmed key, or `None` if the variable is missing or empty.
        """
        value = environ.get(API_KEY_ENV, "").strip()
        return value or None

    def get_api_key(self, environ: Mapping[str, str] = os.environ) -> str:
        """Return the key of the OpenAI-compatible API.

        The `GRIFO_AI_API_KEY` variable takes priority; `OPENAI_API_KEY` is ignored.

        Args:
            environ: Environment variables (injectable in tests).

        Returns:
            The key from the variable, else the one saved in the vault, else `""`.
        """
        env = self.api_key_from_env(environ)
        if env:
            return env
        saved = self._read().get("api_key")
        return saved if isinstance(saved, str) else ""

    def set_api_key(self, key: str) -> None:
        """Save the API key in the vault.

        Args:
            key: The key; empty (or only spaces) deletes the saved key.
        """
        key = key.strip()
        self._update("api_key", key or None)

    # --- ChatGPT tokens ---------------------------------------------------------------

    def get_chatgpt(self) -> ChatGPTTokens | None:
        """Return the saved ChatGPT tokens.

        Returns:
            The tokens, or `None` if there is no sign-in or the record is invalid.
        """
        return ChatGPTTokens.from_dict(self._read().get("chatgpt"))

    def set_chatgpt(self, tokens: ChatGPTTokens | None) -> None:
        """Save or delete the ChatGPT tokens, leaving the API key untouched.

        Args:
            tokens: The new tokens, or `None` to sign out.
        """
        self._update("chatgpt", asdict(tokens) if tokens else None)

    def registration_reset(self) -> bool:
        """Tell whether ChatGPT rejected Grifo's registration (`invalid_client`).

        When `True`, the next sign-in must start over with `dynamic_agent_client` instead of
        reusing the issued client ID.

        Returns:
            Whether the registration must be redone.
        """
        return self._read().get("chatgpt_registration_reset") is True

    def set_registration_reset(self, value: bool) -> None:
        """Remember (or forget, after a new registration) that the registration is invalid.

        Args:
            value: `True` when ChatGPT rejected the registration; `False` once a new sign-in
                registered again.
        """
        self._update("chatgpt_registration_reset", True if value else None)
