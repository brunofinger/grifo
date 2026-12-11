"""Which actions the selection bar offers."""

from __future__ import annotations

from dataclasses import dataclass

from grifo.core.actions import ASK_KEY, COPY_KEY, TRANSLATE_PREFIX, Action
from grifo.core.recognize import COPY_VALUE, Recognized

MAX_BAR = 5
WEB_SEARCH_KEY = "web_search"
ASK_NAME = "Ask AI"
COPY_NAME = "Copy"
BAR_FULL = "The bar holds up to 5 icons. Take one out first."
MAX_PROGRAM = 100  # characters of one program name in the "never show in" list


@dataclass(frozen=True)
class BarItem:
    """One icon of the bar.

    Attributes:
        key: The action key (`ASK_KEY`, `COPY_KEY` and the recognized actions are handled
            by the bar itself).
        name: Shown as the icon's tooltip.
        action: The palette action behind it; `None` for Ask AI, Copy and recognized text.
        kind: For recognized text, what it is (`recognize.LINK`…); `""` otherwise.
        text: Shown next to the icon (a result such as `= 13.8`); `""` for none.
    """

    key: str
    name: str
    action: Action | None = None
    kind: str = ""
    text: str = ""


def default_bar(languages: list[str]) -> list[str]:
    """List the bar's actions before the user chooses any.

    Args:
        languages: The translation languages; the first one gets a Translate icon.

    Returns:
        Fix text, Translate to the first language (when there is one), Ask AI, Search
        Google and Copy.
    """
    keys = ["ai_fix"]
    if languages:
        keys.append(f"{TRANSLATE_PREFIX}{languages[0]}")
    return [*keys, ASK_KEY, WEB_SEARCH_KEY, COPY_KEY][:MAX_BAR]


def bar_items(keys: list[str], actions: list[Action]) -> list[BarItem]:
    """Turn the bar's keys into icons, leaving out actions that no longer exist.

    Args:
        keys: Action keys, in bar order.
        actions: Every action the palette offers.

    Returns:
        At most `MAX_BAR` items, in the same order.
    """
    by_key = {a.key: a for a in actions}
    items: list[BarItem] = []
    for key in keys:
        if key == ASK_KEY:
            items.append(BarItem(key, ASK_NAME))
        elif key == COPY_KEY:
            items.append(BarItem(key, COPY_NAME))
        elif key in by_key:
            items.append(BarItem(key, by_key[key].name, by_key[key]))
    return items[:MAX_BAR]


def current_bar(saved: list[str] | None, languages: list[str]) -> list[str]:
    """Find the bar's keys: the user's choice, or the default before there is one.

    Args:
        saved: The keys saved in the settings; `None` until the user changes the bar.
        languages: The translation languages, for the default bar.

    Returns:
        The keys, in bar order.
    """
    return list(saved) if saved is not None else default_bar(languages)


def toggle_bar(keys: list[str], key: str) -> list[str]:
    """Put an action in the bar (at the end) or take it out.

    Args:
        keys: The bar's keys now.
        key: The action to add or remove.

    Returns:
        The new keys.

    Raises:
        ValueError: With `BAR_FULL` when adding to a bar that already holds `MAX_BAR`.
    """
    if key in keys:
        return [k for k in keys if k != key]
    if len(keys) >= MAX_BAR:
        raise ValueError(BAR_FULL)
    return [*keys, key]


def clean_program(name: str) -> str:
    """Write a program name the way the "never show in" list keeps it.

    Args:
        name: As typed, e.g. ` Code.EXE `.

    Returns:
        Trimmed and lowercase, e.g. `code.exe`; `""` for a blank name.
    """
    return name.strip().lower()[:MAX_PROGRAM]


def never_shows_in(program: str, never: list[str]) -> bool:
    """Tell whether the bar must stay away from a program.

    Args:
        program: The program's file name, e.g. `Code.exe`.
        never: The "never show in" list (clean names, with or without `.exe`).

    Returns:
        `True` when the program is on the list.
    """
    name = clean_program(program)
    stem = name.removesuffix(".exe")
    return bool(name) and any(entry in (name, stem) for entry in never)


def with_recognized(items: list[BarItem], found: Recognized | None) -> list[BarItem]:
    """Put the icon for recognized text first, keeping the bar at `MAX_BAR` icons.

    Args:
        items: The bar's icons.
        found: What the selection was recognized as, or `None`.

    Returns:
        The icons: the recognized one first (the last chosen one makes room), or `items`
        unchanged.
    """
    if found is None:
        return items
    if found.key == COPY_VALUE:
        first = BarItem(found.key, f"Copy {found.value}", kind=found.kind, text=found.label)
    else:
        first = BarItem(found.key, found.label, kind=found.kind)
    return [first, *items[: MAX_BAR - 1]]
