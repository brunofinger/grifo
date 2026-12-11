"""Global shortcuts that run an action directly (pure: no Windows API here)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

THEN_SHOW = "show"
THEN_REPLACE = "replace"
THEN_OPTIONS = (THEN_SHOW, THEN_REPLACE)


@dataclass(frozen=True)
class ActionHotkey:
    """The global shortcut of one action and what to do with its result.

    Attributes:
        hotkey: Shortcut text, e.g. `ctrl+shift+k`.
        then: `show` opens the palette on the result; `replace` pastes a text result over
            the selection at once.
    """

    hotkey: str
    then: str = THEN_SHOW


PALETTE = "palette"
SCREEN_TEXT = "screen_text"
ACTION_PREFIX = "action:"


class HotkeySettings(Protocol):
    """What `bindings` reads from the settings.

    Attributes:
        hotkey: The palette shortcut.
        screen_hotkey: The shortcut of "Text from screen"; blank means none.
        action_hotkeys: Action key → its shortcut.
    """

    hotkey: str
    screen_hotkey: str
    action_hotkeys: Mapping[str, ActionHotkey]


def binding_id(action_key: str) -> str:
    """Name the global shortcut of an action.

    Args:
        action_key: The action key, e.g. `ai_fix`.

    Returns:
        The binding id, e.g. `action:ai_fix` (the palette's is `PALETTE`).
    """
    return ACTION_PREFIX + action_key


def bindings(settings: HotkeySettings) -> dict[str, str]:
    """List every global shortcut to register.

    Args:
        settings: The settings (the palette, "Text from screen" and action shortcuts).

    Returns:
        Binding id → shortcut text, trimmed: the palette first, then "Text from screen",
        then each action, in settings order. Except for the palette, blank shortcuts are
        left out.
    """
    found = {PALETTE: settings.hotkey.strip()}
    if settings.screen_hotkey.strip():
        found[SCREEN_TEXT] = settings.screen_hotkey.strip()
    for key, action_hotkey in settings.action_hotkeys.items():
        if action_hotkey.hotkey.strip():
            found[binding_id(key)] = action_hotkey.hotkey.strip()
    return found


def conflicts(
    bindings: Mapping[str, str], parse: Callable[[str], tuple[int, int]]
) -> dict[str, str]:
    """Find shortcuts that are the same keys, however they are written.

    Args:
        bindings: Binding id → shortcut text, e.g. from `bindings`.
        parse: Turns a text into comparable keys (`parse_hotkey`), raising `ValueError`
            when it is invalid; injected so the core does not depend on adapters.

    Returns:
        Binding id → the first other binding id with the same keys, for each binding that
        collides. Invalid texts are skipped (the caller reports them on their own).
    """
    first: dict[tuple[int, int], str] = {}
    found: dict[str, str] = {}
    for bid, text in bindings.items():
        try:
            keys = parse(text)
        except ValueError:
            continue
        if keys not in first:
            first[keys] = bid
            continue
        owner = first[keys]
        found[bid] = owner
        found.setdefault(owner, bid)
    return found
