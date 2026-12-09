"""Configurações do Grifo, guardadas em JSON.

Nenhum segredo (token, chave de API) passa por aqui: eles ficam no `vault`.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
import uuid
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

PROVIDERS = ("chatgpt", "compatible")
DEFAULT_LANGUAGES = ("Inglês", "Espanhol", "Português (Brasil)")


@dataclass
class Settings:
    ai_provider: str = "chatgpt"
    chatgpt_model: str = ""
    chatgpt_email: str = ""
    chatgpt_welcome_shown: bool = False
    ext_agent_host_id: str = ""
    ai_base_url: str = "https://api.openai.com/v1"
    ai_model: str = ""
    languages: list[str] = field(default_factory=lambda: list(DEFAULT_LANGUAGES))
    hotkey: str = "ctrl+alt+space"
    start_with_windows: bool = False


def config_path(environ: Mapping[str, str] = os.environ, platform: str = sys.platform) -> Path:
    """`%APPDATA%\\Grifo\\config.json` no Windows; `~/.config/grifo/config.json` fora dele."""
    if platform == "win32" and environ.get("APPDATA"):
        return Path(environ["APPDATA"]) / "Grifo" / "config.json"
    base = environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "grifo" / "config.json"


def _clean_languages(value: Any) -> list[str] | None:
    if not isinstance(value, list):
        return None
    return [v.strip() for v in value if isinstance(v, str) and v.strip()]


def _from_dict(data: Mapping[str, Any]) -> Settings:
    s = Settings()
    for f in fields(Settings):
        if f.name not in data:
            continue
        value = data[f.name]
        default = getattr(s, f.name)
        if f.name == "languages":
            cleaned = _clean_languages(value)
            if cleaned is not None:
                s.languages = cleaned
        elif isinstance(default, bool):
            if isinstance(value, bool):
                setattr(s, f.name, value)
        elif isinstance(default, str) and isinstance(value, str):
            setattr(s, f.name, value)
    if s.ai_provider not in PROVIDERS:
        s.ai_provider = "chatgpt"
    return s


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Configuração ilegível em %s, usando padrões: %s", path, exc)
        return {}
    if not isinstance(data, dict):
        log.warning("Configuração em %s não é um objeto JSON, usando padrões", path)
        return {}
    return data


def load(path: Path | None = None) -> Settings:
    """Lê as configurações. Arquivo ausente ou inválido vira os padrões.

    Na primeira execução gera o `ext_agent_host_id` e já salva, para ele nunca mudar.
    """
    path = path or config_path()
    s = _from_dict(_read(path))
    if not s.ext_agent_host_id:
        s.ext_agent_host_id = str(uuid.uuid4())
        try:
            save(s, path)
        except OSError as exc:
            log.warning("Não foi possível salvar a configuração em %s: %s", path, exc)
    return s


def save(s: Settings, path: Path | None = None) -> None:
    """Grava em JSON UTF-8 de forma atômica (temporário + `os.replace`)."""
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(asdict(s), ensure_ascii=False, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
