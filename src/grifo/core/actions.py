"""Ações da paleta: a lista padrão, os tipos de resultado e as ações locais (sem IA)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import quote_plus


class Kind(StrEnum):
    """Tipo de uma ação, usado pela interface para rótulos e comportamento."""

    LOCAL = "local"
    AI = "ai"
    OPEN_URL = "open_url"


@dataclass(frozen=True)
class Action:
    """Uma ação que aparece na paleta.

    Attributes:
        key: Identificador estável (ex.: `ai_fix`, `ai_translate:Inglês`).
        name: Nome mostrado na lista.
        description: Texto curto abaixo do nome; também entra na busca.
        kind: Tipo da ação.
    """

    key: str
    name: str
    description: str
    kind: Kind


@dataclass(frozen=True)
class TextResult:
    """Resultado com um único texto (pode ser copiado ou substituir a seleção).

    Attributes:
        value: O texto resultante.
    """

    value: str


@dataclass(frozen=True)
class LabeledText:
    """Um item de um resultado múltiplo.

    Attributes:
        label: Rótulo do item (ex.: o idioma).
        value: O texto do item.
    """

    label: str
    value: str


@dataclass(frozen=True)
class MultiResult:
    """Resultado com vários textos rotulados (ex.: Traduzir para todos os idiomas).

    Attributes:
        items: Os itens, na ordem em que devem ser mostrados.
    """

    items: list[LabeledText]


@dataclass(frozen=True)
class OpenUrlResult:
    """Resultado que pede para abrir um endereço no navegador.

    Attributes:
        url: O endereço a abrir.
    """

    url: str


Result = TextResult | MultiResult | OpenUrlResult

ERROR_KINDS = ("generic", "not_configured", "sign_in", "usage_limit")


class ActionError(Exception):
    """Erro mostrado ao usuário na paleta.

    Attributes:
        kind: Qual botão a interface oferece: `generic` (nenhum), `not_configured`
            (Abrir configurações), `sign_in` (Entrar com o ChatGPT) ou `usage_limit`
            (Gerenciar uso).
    """

    def __init__(self, message: str, kind: str = "generic"):
        """Cria o erro.

        Args:
            message: Mensagem em português, mostrada como está.
            kind: Um dos valores de `ERROR_KINDS`.

        Raises:
            ValueError: Se `kind` não for um dos valores conhecidos.
        """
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
    """Monta a lista de ações da paleta, na ordem em que aparecem.

    Args:
        languages: Idiomas configurados para tradução; cada um vira uma ação
            "Traduzir para <idioma>".

    Returns:
        As ações de IA primeiro e as locais no fim. "Traduzir para todos os idiomas"
        só aparece com 2 ou mais idiomas.
    """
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
    """Junta as linhas num parágrafo só.

    Args:
        text: Texto com quebras de linha, tabs ou espaços repetidos.

    Returns:
        O texto com cada sequência de espaços em branco trocada por um espaço, sem
        espaços nas pontas.
    """
    return re.sub(r"\s+", " ", text).strip()


def search_url(text: str) -> str:
    """Monta o endereço de busca do Google para o texto.

    Args:
        text: Texto a pesquisar.

    Returns:
        `https://www.google.com/search?q=` seguido do texto codificado.
    """
    return "https://www.google.com/search?q=" + quote_plus(text.strip())


def run_local(key: str, text: str) -> TextResult | OpenUrlResult:
    """Executa uma ação que não usa IA.

    Args:
        key: Chave da ação (`uppercase`, `lowercase`, `remove_line_breaks` ou `web_search`).
        text: Texto selecionado.

    Returns:
        O texto transformado ou, para `web_search`, o endereço a abrir.

    Raises:
        ActionError: Se a chave não for de uma ação local.
    """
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
