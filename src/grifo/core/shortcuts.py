"""Global shortcuts that run an action directly (pure: no Windows API here)."""

from __future__ import annotations

from dataclasses import dataclass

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
