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
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, fields
from functools import partial
from pathlib import Path
from typing import Any

from grifo.core.actions import (
    CUSTOM_PREFIX,
    DEFAULT_CUSTOM_ICON,
    DEFAULT_URL_ACTIONS,
    GOOGLE_KEY,
    ICON_NAMES,
    ActionError,
    CustomAction,
    check_url,
)
from grifo.core.bar import MAX_BAR, clean_program
from grifo.core.recognize import METRIC, UNIT_SYSTEMS
from grifo.core.request import DEFAULT_SPEED, SPEEDS
from grifo.core.shortcuts import THEN_OPTIONS, THEN_SHOW, ActionHotkey

log = logging.getLogger(__name__)

PROVIDERS = ("chatgpt", "compatible")
DEFAULT_LANGUAGES = ("English", "Spanish", "Portuguese (Brazil)")
MAX_NAME = 60
MAX_DESCRIPTION = 120
MAX_INSTRUCTIONS = 4000
MAX_URL = 2000
# Key of the old built-in "Search Google", now the `GOOGLE_KEY` link action.
OLD_SEARCH_KEY = "web_search"
MAX_HOTKEY = 60
MAX_MODEL = 120
MAX_LANGUAGE_TAG = 60
MAX_VOICE = 120
MAX_NEVER = 50  # programs in the selection bar's "never show in" list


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
        custom_actions: The user's AI and link actions, in creation order.
        favorites: Keys of the actions the palette shows when the search is empty, in
            display order; empty means every action.
        action_hotkeys: Global shortcut of each action that has one, by action key.
        speed: How long the AI may think: a `SPEEDS` key (`fast`, `balanced`,
            `thorough` or `default`, which sends no reasoning effort).
        compatible_effort: Whether the OpenAI-compatible provider sends the reasoning
            effort (only some servers accept it).
        action_models: Model override of each action that has one, by action key and
            then by provider (`chatgpt` or `compatible`).
        screen_hotkey: Global shortcut of "Text from screen"; empty means none.
        ocr_language: Tag of the language text on the screen is read in (e.g. `pt-BR`);
            empty means Automatic, the first one Windows can read.
        voice: Name of the voice that reads aloud (e.g. `Microsoft Zira`); empty means
            Automatic, the default voice of Windows.
        bar_enabled: Whether the selection bar shows over text the user selects.
        bar_actions: The keys of the bar's icons, in order; `None` until the user changes
            them (the bar then shows `default_bar`).
        bar_never: Programs where the bar never shows (lowercase file names, e.g.
            `code.exe`).
        units: The unit system recognized quantities are converted to: `metric` or
            `imperial`.
        url_actions_added: Whether the links Grifo comes with were added to the custom
            actions (once, so a deleted one does not come back).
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
    custom_actions: list[CustomAction] = field(default_factory=list)
    favorites: list[str] = field(default_factory=list)
    action_hotkeys: dict[str, ActionHotkey] = field(default_factory=dict)
    speed: str = DEFAULT_SPEED
    compatible_effort: bool = False
    action_models: dict[str, dict[str, str]] = field(default_factory=dict)
    screen_hotkey: str = ""
    ocr_language: str = ""
    voice: str = ""
    bar_enabled: bool = True
    bar_actions: list[str] | None = None
    bar_never: list[str] = field(default_factory=list)
    units: str = METRIC
    url_actions_added: bool = False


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


def _text(value: Any, limit: int) -> str | None:
    """Read a trimmed string field, cut to a maximum length.

    Args:
        value: Value read from the JSON.
        limit: Maximum number of characters kept.

    Returns:
        The trimmed text, cut to `limit`, or `None` if the value is not a string.
    """
    if not isinstance(value, str):
        return None
    return value.strip()[:limit]


def _custom_action(item: Any) -> CustomAction | None:
    """Read one custom action from the file.

    Args:
        item: One element of the `custom_actions` list.

    Returns:
        The action, or `None` if it has no usable id or name, or neither an instruction
        nor a valid link. A missing description becomes empty and an unknown icon becomes
        the default one.
    """
    if not isinstance(item, dict):
        return None
    action_id = item.get("id")
    if not isinstance(action_id, str) or not action_id.startswith(CUSTOM_PREFIX):
        return None
    if action_id == CUSTOM_PREFIX:
        return None
    name = _text(item.get("name"), MAX_NAME)
    instructions = _text(item.get("instructions"), MAX_INSTRUCTIONS)
    url = _link(item.get("url"))
    if not name or not (instructions or url):
        return None
    icon = item.get("icon")
    return CustomAction(
        id=action_id,
        name=name,
        description=_text(item.get("description"), MAX_DESCRIPTION) or "",
        instructions="" if url else instructions or "",
        icon=icon if icon in ICON_NAMES else DEFAULT_CUSTOM_ICON,
        url=url,
    )


def _link(value: Any) -> str:
    """Read the link of a link action.

    Args:
        value: The `url` value of a custom action.

    Returns:
        The link when it is a valid one (see `check_url`), else `""`.
    """
    url = _text(value, MAX_URL)
    if not url:
        return ""
    try:
        return check_url(url)
    except ActionError:
        return ""


def _clean_custom_actions(value: Any) -> list[CustomAction] | None:
    """Clean the custom action list read from the file.

    Args:
        value: Value read from the JSON.

    Returns:
        The usable actions in file order (the first of a repeated id wins), or `None` if
        the value is not a list.
    """
    if not isinstance(value, list):
        return None
    actions: dict[str, CustomAction] = {}
    for item in value:
        action = _custom_action(item)
        if action is not None and action.id not in actions:
            actions[action.id] = action
    return list(actions.values())


def _clean_favorites(value: Any) -> list[str] | None:
    """Clean the favorite list read from the file.

    Keys of actions that no longer exist are kept here; saving the settings drops them.

    Args:
        value: Value read from the JSON.

    Returns:
        The non-empty keys, trimmed, without repeats, in order; or `None` if the value is
        not a list.
    """
    if not isinstance(value, list):
        return None
    keys = [v.strip() for v in value if isinstance(v, str) and v.strip()]
    return list(dict.fromkeys(keys))


def _clean_bar_actions(value: Any) -> list[str] | None:
    """Clean the bar's keys read from the file.

    Args:
        value: Value read from the JSON.

    Returns:
        At most `MAX_BAR` non-empty keys, trimmed, without repeats; or `None` (the default
        bar) if the value is not a list.
    """
    keys = _clean_favorites(value)
    return None if keys is None else keys[:MAX_BAR]


def _clean_bar_never(value: Any) -> list[str] | None:
    """Clean the "never show in" program list read from the file.

    Args:
        value: Value read from the JSON.

    Returns:
        The non-blank names, lowercase, without repeats, at most `MAX_NEVER`; or `None` if
        the value is not a list.
    """
    if not isinstance(value, list):
        return None
    names = [clean_program(v) for v in value if isinstance(v, str)]
    return list(dict.fromkeys(n for n in names if n))[:MAX_NEVER]


def _clean_action_hotkeys(value: Any) -> dict[str, ActionHotkey] | None:
    """Clean the per-action shortcuts read from the file.

    Whether a shortcut is valid is checked when saving, not here.

    Args:
        value: Value read from the JSON.

    Returns:
        The entries with a key and a non-empty shortcut (an unknown `then` becomes
        `show`), or `None` if the value is not an object.
    """
    if not isinstance(value, dict):
        return None
    hotkeys: dict[str, ActionHotkey] = {}
    for key, entry in value.items():
        if not key.strip() or not isinstance(entry, dict):
            continue
        hotkey = _text(entry.get("hotkey"), MAX_HOTKEY)
        if not hotkey:
            continue
        then = entry.get("then")
        hotkeys[key.strip()] = ActionHotkey(hotkey, then if then in THEN_OPTIONS else THEN_SHOW)
    return hotkeys


def _clean_speed(value: Any) -> str:
    """Read the Speed setting.

    Args:
        value: Value read from the JSON.

    Returns:
        The value when it is a `SPEEDS` key, otherwise `DEFAULT_SPEED`.
    """
    return value if isinstance(value, str) and value in SPEEDS else DEFAULT_SPEED


def _clean_action_models(value: Any) -> dict[str, dict[str, str]] | None:
    """Clean the per-action model overrides read from the file.

    Keys of actions that no longer exist are kept here; saving the settings drops them.

    Args:
        value: Value read from the JSON.

    Returns:
        The entries with a known provider and a non-empty model (trimmed, cut to
        `MAX_MODEL`); actions left with no model are dropped. `None` if the value is not
        an object.
    """
    if not isinstance(value, dict):
        return None
    models: dict[str, dict[str, str]] = {}
    for key, entry in value.items():
        if not key.strip() or not isinstance(entry, dict):
            continue
        by_provider = {
            provider: model
            for provider, raw in entry.items()
            if provider in PROVIDERS and (model := _text(raw, MAX_MODEL))
        }
        if by_provider:
            models[key.strip()] = by_provider
    return models


_CLEANERS: dict[str, Callable[[Any], Any]] = {
    "languages": _clean_languages,
    "custom_actions": _clean_custom_actions,
    "favorites": _clean_favorites,
    "action_hotkeys": _clean_action_hotkeys,
    "speed": _clean_speed,
    "action_models": _clean_action_models,
    "screen_hotkey": partial(_text, limit=MAX_HOTKEY),
    "ocr_language": partial(_text, limit=MAX_LANGUAGE_TAG),
    "voice": partial(_text, limit=MAX_VOICE),
    "bar_actions": _clean_bar_actions,
    "bar_never": _clean_bar_never,
    "units": lambda value: value if value in UNIT_SYSTEMS else None,
}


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
        if f.name in _CLEANERS:
            cleaned = _CLEANERS[f.name](value)
            if cleaned is not None:
                setattr(s, f.name, cleaned)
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


def _add_url_actions(s: Settings) -> bool:
    """Add the links Grifo comes with, once; the old "Search Google" becomes one of them.

    Its star, bar icon, shortcut and model move from `web_search` to `GOOGLE_KEY`.

    Args:
        s: The settings read; changed in place.

    Returns:
        Whether anything changed (the settings then need saving).
    """
    if s.url_actions_added:
        return False
    taken = {a.id for a in s.custom_actions}
    s.custom_actions = [*s.custom_actions, *(a for a in DEFAULT_URL_ACTIONS if a.id not in taken)]

    def moved(key: str) -> str:
        """Give an action key its new name.

        Args:
            key: The key.

        Returns:
            `GOOGLE_KEY` for `web_search`; any other key unchanged.
        """
        return GOOGLE_KEY if key == OLD_SEARCH_KEY else key

    s.favorites = list(dict.fromkeys(moved(k) for k in s.favorites))
    if s.bar_actions is not None:
        s.bar_actions = list(dict.fromkeys(moved(k) for k in s.bar_actions))
    s.action_hotkeys = {moved(k): v for k, v in s.action_hotkeys.items()}
    s.action_models = {moved(k): v for k, v in s.action_models.items()}
    s.url_actions_added = True
    return True


def load(path: Path | None = None) -> Settings:
    """Read the settings; a missing or invalid file gives the defaults.

    On the first run, generates `ext_agent_host_id` and saves right away so it never
    changes. A bare UUID saved by an older version gets the `urn:uuid:` prefix (same
    UUID) and is saved again. The links Grifo comes with are added once, and saved.

    Args:
        path: File path; defaults to `config_path()`.

    Returns:
        The settings read.
    """
    path = path or config_path()
    s = _from_dict(_read(path))
    upgraded = _upgraded_host_id(s.ext_agent_host_id)
    links_added = _add_url_actions(s)
    if not s.ext_agent_host_id or upgraded != s.ext_agent_host_id or links_added:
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
