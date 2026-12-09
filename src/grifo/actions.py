"""Ações da paleta: a lista padrão e as ações locais (sem IA)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import quote_plus


class Kind(StrEnum):
    LOCAL = "local"
    AI = "ai"
    OPEN_URL = "open_url"


@dataclass(frozen=True)
class Action:
    key: str
    name: str
    description: str
    kind: Kind


@dataclass(frozen=True)
class TextResult:
    value: str


@dataclass(frozen=True)
class LabeledText:
    label: str
    value: str


@dataclass(frozen=True)
class MultiResult:
    items: list[LabeledText]


@dataclass(frozen=True)
class OpenUrlResult:
    url: str


Result = TextResult | MultiResult | OpenUrlResult

ERROR_KINDS = ("generic", "not_configured", "sign_in", "usage_limit")


class ActionError(Exception):
    """Erro mostrado ao usuário. `kind` diz qual botão a interface oferece."""

    def __init__(self, message: str, kind: str = "generic"):
        if kind not in ERROR_KINDS:
            raise ValueError(f"kind inválido: {kind}")
        super().__init__(message)
        self.kind = kind


TRANSLATE_PREFIX = "ai_translate:"

_AI_BEFORE_LANGUAGES = [("ai_fix", "Corrigir texto", "Corrige ortografia e gramática")]
_AI_AFTER_LANGUAGES = [
    ("ai_improve", "Melhorar texto", "Deixa o texto mais claro"),
    ("ai_formal", "Mais formal", "Reescreve em tom formal"),
    ("ai_casual", "Mais informal", "Reescreve em tom informal"),
    ("ai_summarize", "Resumir", "Resumo curto"),
    ("ai_explain", "Explicar", "Explica em linguagem simples"),
]
_LOCAL = [
    ("uppercase", "Maiúsculas", "Converte para MAIÚSCULAS", Kind.LOCAL),
    ("lowercase", "Minúsculas", "Converte para minúsculas", Kind.LOCAL),
    ("remove_line_breaks", "Remover quebras de linha", "Junta as linhas num parágrafo", Kind.LOCAL),
    ("web_search", "Pesquisar no Google", "Abre a busca no navegador", Kind.OPEN_URL),
]


def default_actions(languages: list[str]) -> list[Action]:
    actions = [Action(k, n, d, Kind.AI) for k, n, d in _AI_BEFORE_LANGUAGES]
    actions += [
        Action(f"{TRANSLATE_PREFIX}{lang}", f"Traduzir para {lang}", "Tradução por IA", Kind.AI)
        for lang in languages
    ]
    if len(languages) >= 2:
        actions.append(
            Action(
                "ai_translate_all",
                "Traduzir para todos os idiomas",
                "Uma tradução por idioma",
                Kind.AI,
            )
        )
    actions += [Action(k, n, d, Kind.AI) for k, n, d in _AI_AFTER_LANGUAGES]
    actions += [Action(k, n, d, kind) for k, n, d, kind in _LOCAL]
    return actions


def remove_line_breaks(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def search_url(text: str) -> str:
    return "https://www.google.com/search?q=" + quote_plus(text.strip())


def run_local(key: str, text: str) -> TextResult | OpenUrlResult:
    match key:
        case "uppercase":
            return TextResult(text.upper())
        case "lowercase":
            return TextResult(text.lower())
        case "remove_line_breaks":
            return TextResult(remove_line_breaks(text))
        case "web_search":
            return OpenUrlResult(search_url(text))
    raise ActionError(f"Ação desconhecida: {key}")
