"""Busca da paleta: ignora maiúsculas e acentos."""

from __future__ import annotations

import unicodedata

from grifo.actions import Action


def normalize(s: str) -> str:
    decomposed = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def filter_actions(actions: list[Action], query: str) -> list[Action]:
    q = normalize(query.strip())
    if not q:
        return list(actions)
    return [a for a in actions if q in normalize(f"{a.name} {a.description}")]
