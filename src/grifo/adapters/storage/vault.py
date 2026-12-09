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
from typing import Any

from grifo.adapters.storage.config import config_path
from grifo.core.ports import Cipher

log = logging.getLogger(__name__)

API_KEY_ENV = "GRIFO_AI_API_KEY"


class PlainCipher:
    """Não cifra. Só para desenvolvimento fora do Windows."""

    def protect(self, data: bytes) -> bytes:
        """Devolve os bytes sem cifrar.

        Args:
            data: Bytes em claro.

        Returns:
            Os mesmos bytes.
        """
        return data

    def unprotect(self, data: bytes) -> bytes:
        """Devolve os bytes como estão.

        Args:
            data: Bytes gravados por `protect`.

        Returns:
            Os mesmos bytes.
        """
        return data


def default_cipher(platform: str = sys.platform) -> Cipher:
    """Escolhe a cifra do cofre conforme o sistema.

    Args:
        platform: Valor de `sys.platform` (injetável nos testes).

    Returns:
        `DpapiCipher` no Windows; `PlainCipher` nos outros sistemas.
    """
    if platform == "win32":
        from grifo.adapters.windows.win32 import DpapiCipher

        return DpapiCipher()
    return PlainCipher()


def vault_path(environ: Mapping[str, str] = os.environ, platform: str = sys.platform) -> Path:
    """Diz onde fica o cofre: `vault.bin` na mesma pasta do `config.json`.

    Args:
        environ: Variáveis de ambiente (injetável nos testes).
        platform: Valor de `sys.platform` (injetável nos testes).

    Returns:
        O caminho do `vault.bin`.
    """
    return config_path(environ, platform).with_name("vault.bin")


@dataclass
class ChatGPTTokens:
    """Tokens da sessão "Sign in with ChatGPT".

    Os campos com segredo ficam fora do `repr`, para nunca irem parar em logs.

    Attributes:
        client_id: O ID emitido para esta instalação (`oaiapp_…`), nunca
            `dynamic_agent_client`.
        access_token: Token de acesso (vale cerca de 1 hora).
        refresh_token: Token de renovação (30 dias; muda a cada renovação).
        id_token: Token OpenID com os dados da conta.
        expires_at: Quando o `access_token` expira, em segundos desde a época Unix.
        scope: Escopos concedidos, separados por espaço.
    """

    client_id: str
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    id_token: str = field(repr=False)
    expires_at: float
    scope: str

    @classmethod
    def from_dict(cls, data: Any) -> ChatGPTTokens | None:
        """Recria os tokens a partir do que foi gravado no cofre.

        Args:
            data: Valor lido do cofre.

        Returns:
            Os tokens, ou `None` se faltar algum campo ou algum tipo estiver errado.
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
    """Lê e grava os segredos do Grifo num arquivo cifrado.

    Cada operação lê o arquivo de novo, então dois objetos no mesmo caminho veem os mesmos
    dados. Arquivo ausente, corrompido ou de outro usuário é tratado como cofre vazio.
    """

    def __init__(self, path: Path | None = None, cipher: Cipher | None = None):
        """Cria o cofre.

        Args:
            path: Caminho do arquivo; padrão `vault_path()`.
            cipher: Cifra usada; padrão `default_cipher()`.
        """
        self.path = path or vault_path()
        self.cipher = cipher or default_cipher()

    # --- leitura e escrita do arquivo -------------------------------------------------

    def _read(self) -> dict[str, Any]:
        """Lê e decifra o arquivo sem nunca lançar exceção.

        Returns:
            O conteúdo do cofre, ou `{}` se ele não existir ou não puder ser lido.
        """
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
        """Cifra e grava o cofre de forma atômica (temporário + `os.replace`).

        Args:
            data: Conteúdo completo do cofre.

        Raises:
            OSError: Se não for possível gravar. O arquivo anterior fica intacto.
        """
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
        """Troca um item do cofre e grava, sem mexer nos outros.

        Args:
            key: Nome do item (`api_key` ou `chatgpt`).
            value: Novo valor; `None` apaga o item.
        """
        data = self._read()
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
        self._write(data)

    # --- chave da API -----------------------------------------------------------------

    def api_key_from_env(self, environ: Mapping[str, str] = os.environ) -> str | None:
        """Lê a chave da variável `GRIFO_AI_API_KEY`.

        Args:
            environ: Variáveis de ambiente (injetável nos testes).

        Returns:
            A chave sem espaços nas pontas, ou `None` se a variável faltar ou estiver vazia.
        """
        value = environ.get(API_KEY_ENV, "").strip()
        return value or None

    def get_api_key(self, environ: Mapping[str, str] = os.environ) -> str:
        """Devolve a chave da API compatível com OpenAI.

        A variável `GRIFO_AI_API_KEY` tem prioridade; `OPENAI_API_KEY` é ignorada.

        Args:
            environ: Variáveis de ambiente (injetável nos testes).

        Returns:
            A chave da variável, senão a salva no cofre, senão `""`.
        """
        env = self.api_key_from_env(environ)
        if env:
            return env
        saved = self._read().get("api_key")
        return saved if isinstance(saved, str) else ""

    def set_api_key(self, key: str) -> None:
        """Salva a chave da API no cofre.

        Args:
            key: A chave; vazia (ou só espaços) apaga a chave salva.
        """
        key = key.strip()
        self._update("api_key", key or None)

    # --- tokens do ChatGPT ------------------------------------------------------------

    def get_chatgpt(self) -> ChatGPTTokens | None:
        """Devolve os tokens do ChatGPT salvos.

        Returns:
            Os tokens, ou `None` se não houver login ou o registro estiver inválido.
        """
        return ChatGPTTokens.from_dict(self._read().get("chatgpt"))

    def set_chatgpt(self, tokens: ChatGPTTokens | None) -> None:
        """Salva ou apaga os tokens do ChatGPT, sem mexer na chave da API.

        Args:
            tokens: Os tokens novos, ou `None` para sair da conta.
        """
        self._update("chatgpt", asdict(tokens) if tokens else None)
