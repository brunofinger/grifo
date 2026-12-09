"""Cofre de segredos: tokens do ChatGPT e chave da API.

Um único arquivo (`vault.bin`, ao lado do `config.json`) com um JSON cifrado. No Windows a
cifra é a DPAPI (só o mesmo usuário do Windows decifra). Fora do Windows, que é só para
desenvolvimento, o arquivo não é cifrado, mas fica com permissão 0600.

Nada daqui pode ir para logs, mensagens de erro ou URLs.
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
from typing import Any, Protocol

from grifo.config import config_path

log = logging.getLogger(__name__)

API_KEY_ENV = "GRIFO_AI_API_KEY"


class Cipher(Protocol):
    def protect(self, data: bytes) -> bytes: ...
    def unprotect(self, data: bytes) -> bytes: ...


class PlainCipher:
    """Não cifra. Só para desenvolvimento fora do Windows."""

    def protect(self, data: bytes) -> bytes:
        return data

    def unprotect(self, data: bytes) -> bytes:
        return data


def default_cipher(platform: str = sys.platform) -> Cipher:
    if platform == "win32":
        from grifo.platform.windows import DpapiCipher

        return DpapiCipher()
    return PlainCipher()


def vault_path(environ: Mapping[str, str] = os.environ, platform: str = sys.platform) -> Path:
    return config_path(environ, platform).with_name("vault.bin")


@dataclass
class ChatGPTTokens:
    client_id: str  # o ID emitido (oaiapp_…), nunca "dynamic_agent_client"
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    id_token: str = field(repr=False)
    expires_at: float  # epoch em segundos
    scope: str

    @classmethod
    def from_dict(cls, data: Any) -> ChatGPTTokens | None:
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
    def __init__(self, path: Path | None = None, cipher: Cipher | None = None):
        self.path = path or vault_path()
        self.cipher = cipher or default_cipher()

    # --- leitura e escrita do arquivo -------------------------------------------------

    def _read(self) -> dict[str, Any]:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return {}
        except OSError as exc:
            log.warning("Não foi possível ler o cofre: %s", type(exc).__name__)
            return {}
        try:
            data = json.loads(self.cipher.unprotect(raw).decode("utf-8"))
        except Exception:  # cifra errada, arquivo corrompido, JSON inválido
            log.warning("Cofre ilegível em %s; tratando como vazio", self.path)
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        blob = self.cipher.protect(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        # mkstemp cria o arquivo com permissão 0600
        fd, tmp = tempfile.mkstemp(prefix=".vault-", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(blob)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _update(self, key: str, value: Any) -> None:
        data = self._read()
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
        self._write(data)

    # --- chave da API -----------------------------------------------------------------

    def api_key_from_env(self, environ: Mapping[str, str] = os.environ) -> str | None:
        value = environ.get(API_KEY_ENV, "").strip()
        return value or None

    def get_api_key(self, environ: Mapping[str, str] = os.environ) -> str:
        env = self.api_key_from_env(environ)
        if env:
            return env
        saved = self._read().get("api_key")
        return saved if isinstance(saved, str) else ""

    def set_api_key(self, key: str) -> None:
        key = key.strip()
        self._update("api_key", key or None)

    # --- tokens do ChatGPT ------------------------------------------------------------

    def get_chatgpt(self) -> ChatGPTTokens | None:
        return ChatGPTTokens.from_dict(self._read().get("chatgpt"))

    def set_chatgpt(self, tokens: ChatGPTTokens | None) -> None:
        self._update("chatgpt", asdict(tokens) if tokens else None)
