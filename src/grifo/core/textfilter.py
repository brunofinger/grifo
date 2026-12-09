"""Palette search: ignores case and accents."""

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
