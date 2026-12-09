"""Busca da paleta: ignora maiúsculas e acentos."""

from __future__ import annotations

import unicodedata

from grifo.core.actions import Action


def normalize(s: str) -> str:
    """Deixa o texto pronto para comparar na busca.

    Args:
        s: Texto qualquer.

    Returns:
        O texto em minúsculas e sem acentos (ex.: "Ação" vira "acao").
    """
    decomposed = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def filter_actions(actions: list[Action], query: str) -> list[Action]:
    """Filtra as ações pelo que o usuário digitou.

    Args:
        actions: Ações na ordem da paleta.
        query: Texto digitado na busca.

    Returns:
        Todas as ações se a busca estiver vazia; senão, as que têm a busca no nome ou
        na descrição, mantendo a ordem original.
    """
    q = normalize(query.strip())
    if not q:
        return list(actions)
    return [a for a in actions if q in normalize(f"{a.name} {a.description}")]
