"""Which actions the selection bar offers."""

from __future__ import annotations

from dataclasses import dataclass

from grifo.core.actions import ASK_KEY, COPY_KEY, TRANSLATE_PREFIX, Action

MAX_BAR = 5
WEB_SEARCH_KEY = "web_search"
ASK_NAME = "Ask AI"
COPY_NAME = "Copy"


@dataclass(frozen=True)
class BarItem:
    """One icon of the bar.

    Attributes:
        key: The action key (`ASK_KEY` and `COPY_KEY` are handled by the bar itself).
        name: Shown as the icon's tooltip.
        action: The palette action behind it; `None` for Ask AI and Copy.
    """

    key: str
    name: str
    action: Action | None = None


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
