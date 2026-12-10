"""Palette search (ignores case and accents) and the favorites shown before typing."""

from __future__ import annotations

import unicodedata

from grifo.core.actions import Action


def normalize(s: str) -> str:
    """Prepare text for comparison in the search.

    Args:
        s: Any text.

    Returns:
        The text in lowercase and without accents (e.g. "Ação" becomes "acao").
    """
    decomposed = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def filter_actions(actions: list[Action], query: str) -> list[Action]:
    """Filter the actions by what the user typed.

    Args:
        actions: Actions in palette order.
        query: Text typed in the search box.

    Returns:
        All actions when the query is empty; otherwise those whose name or description
        contains the query, keeping the original order.
    """
    q = normalize(query.strip())
    if not q:
        return list(actions)
    return [a for a in actions if q in normalize(f"{a.name} {a.description}")]


def palette_actions(actions: list[Action], favorites: list[str], query: str) -> list[Action]:
    """Choose what the palette lists: the favorites, or the search results.

    Args:
        actions: Every action, in palette order.
        favorites: Keys of the favorite actions, in the order the user chose.
        query: Text typed in the search box.

    Returns:
        With a query, the matches among **all** actions (as `filter_actions`). With an
        empty query, the favorites that still exist, in `favorites` order; or every action
        when there are none.
    """
    if query.strip():
        return filter_actions(actions, query)
    by_key = {a.key: a for a in actions}
    shown = [by_key[key] for key in favorites if key in by_key]
    return shown or list(actions)


def keep_spacing(original: str, new: str) -> str:
    """Give a replacement the spaces and line breaks around the text it replaces.

    The AI trims its answers, so replacing "helo " with "hello" would eat the space.

    Args:
        original: The selected text.
        new: The text that replaces it.

    Returns:
        `new` without its own outer whitespace, between the original's leading and
        trailing whitespace; a blank `new` is returned as it is, and a blank original
        adds nothing.
    """
    core = new.strip()
    if not core:
        return new
    if not original.strip():
        return core
    lead = original[: len(original) - len(original.lstrip())]
    trail = original[len(original.rstrip()) :]
    return f"{lead}{core}{trail}"
