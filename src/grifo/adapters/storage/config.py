"""Grifo settings, stored as JSON.

No secret (token, API key) goes through here: secrets live in the `vault`.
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
DEFAULT_LANGUAGES = ("English", "Spanish", "Portuguese (Brazil)")


@dataclass
class Settings:
    """All user settings.

    Attributes:
        ai_provider: `chatgpt` (ChatGPT plan) or `compatible` (OpenAI-compatible API).
        chatgpt_model: Slug of the model chosen from the ChatGPT list.
        chatgpt_email: Email of the signed-in account, for display and as `login_hint`.
        chatgpt_client_id: ID issued to this installation on the first sign-in
            (`oaiapp_…`). It is not a secret and lives here (not in the vault) so it
            survives a sign-out or an expired session: the next sign-in reuses the same
            registration.
        chatgpt_welcome_shown: Whether the "You're using your ChatGPT plan" notice was shown.
        ext_agent_host_id: Identifier of this installation, required by the ChatGPT
            sign-in. Generated once and never changed.
        ai_base_url: Address of the OpenAI-compatible API.
        ai_model: Model of the OpenAI-compatible API.
        languages: Languages of the "Translate to…" actions.
        hotkey: Global shortcut that opens the palette (e.g. `ctrl+alt+space`).
        start_with_windows: Whether Grifo starts with Windows.
    """

    ai_provider: str = "chatgpt"
    chatgpt_model: str = ""
    chatgpt_email: str = ""
    chatgpt_client_id: str = ""
    chatgpt_welcome_shown: bool = False
    ext_agent_host_id: str = ""
    ai_base_url: str = "https://api.openai.com/v1"
    ai_model: str = ""
    languages: list[str] = field(default_factory=lambda: list(DEFAULT_LANGUAGES))
    hotkey: str = "ctrl+alt+space"
    start_with_windows: bool = False


def config_path(environ: Mapping[str, str] = os.environ, platform: str = sys.platform) -> Path:
    r"""Tell where the settings file lives.

    Args:
        environ: Environment variables (injectable in tests).
        platform: Value of `sys.platform` (injectable in tests).

    Returns:
        `%APPDATA%\Grifo\config.json` on Windows; `$XDG_CONFIG_HOME/grifo/config.json`
        (or `~/.config/grifo/config.json`) elsewhere.
    """
    if platform == "win32" and environ.get("APPDATA"):
        return Path(environ["APPDATA"]) / "Grifo" / "config.json"
    base = environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "grifo" / "config.json"


def _clean_languages(value: Any) -> list[str] | None:
    """Clean the language list read from the file.

    Args:
        value: Value read from the JSON.

    Returns:
        The languages that are non-empty strings, trimmed, or `None` if the value is not
        a list.
    """
    if not isinstance(value, list):
        return None
    return [v.strip() for v in value if isinstance(v, str) and v.strip()]


def _from_dict(data: Mapping[str, Any]) -> Settings:
    """Turn the JSON read from disk into `Settings`, ignoring anything unusable.

    Args:
        data: Object read from the file.

    Returns:
        The settings. Unknown keys and values of the wrong type keep the default; an
        unknown `ai_provider` becomes `chatgpt`.
    """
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
    """Read the JSON file without ever raising.

    Args:
        path: Path of `config.json`.

    Returns:
        The object read, or `{}` if the file is missing, unreadable or not a JSON object.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Unreadable settings at %s, using defaults: %s", path, exc)
        return {}
    if not isinstance(data, dict):
        log.warning("Settings at %s are not a JSON object, using defaults", path)
        return {}
    return data


HOST_ID_PREFIX = "urn:uuid:"


def new_host_id() -> str:
    """Generate an `ext_agent_host_id` in the form OpenAI's sign-in accepts.

    Returns:
        `urn:uuid:<random UUID>`. A bare UUID is rejected by the authorize endpoint
        (400 `invalid_authorize_request`, param `ext_agent_host_id`).
    """
    return f"{HOST_ID_PREFIX}{uuid.uuid4()}"


def _upgraded_host_id(value: str) -> str:
    """Add the `urn:uuid:` prefix to a bare UUID saved by older versions.

    Args:
        value: The saved host ID.

    Returns:
        `urn:uuid:<same UUID>` for a bare UUID; anything else unchanged.
    """
    if not value or value.startswith(HOST_ID_PREFIX):
        return value
    try:
        return f"{HOST_ID_PREFIX}{uuid.UUID(value)}"
    except ValueError:
        return value


def load(path: Path | None = None) -> Settings:
    """Read the settings; a missing or invalid file gives the defaults.

    On the first run, generates `ext_agent_host_id` and saves right away so it never
    changes. A bare UUID saved by an older version gets the `urn:uuid:` prefix (same
    UUID) and is saved again.

    Args:
        path: File path; defaults to `config_path()`.

    Returns:
        The settings read.
    """
    path = path or config_path()
    s = _from_dict(_read(path))
    upgraded = _upgraded_host_id(s.ext_agent_host_id)
    if not s.ext_agent_host_id or upgraded != s.ext_agent_host_id:
        s.ext_agent_host_id = upgraded or new_host_id()
        try:
            save(s, path)
        except OSError as exc:
            log.warning("Could not save the settings to %s: %s", path, exc)
    return s


def save(s: Settings, path: Path | None = None) -> None:
    """Write the settings as UTF-8 JSON, atomically.

    Writes to a temporary file in the same folder and swaps it in with `os.replace`, so a
    half-written file is never left behind.

    Args:
        s: Settings to write.
        path: File path; defaults to `config_path()`. The folder is created if missing.

    Raises:
        OSError: If the file cannot be written. The previous file stays intact.
    """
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
