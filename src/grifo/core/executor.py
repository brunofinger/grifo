"""Executa uma ação da paleta com o provedor de IA escolhido."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from grifo.core.actions import (
    TRANSLATE_PREFIX,
    ActionError,
    LabeledText,
    MultiResult,
    Result,
    TextResult,
    run_local,
)
from grifo.core.ports import Provider
from grifo.core.prompts import prompt_for

log = logging.getLogger(__name__)

MAX_PARALLEL = 4
_ACTIONABLE_KINDS = ("usage_limit", "sign_in")


def _require(provider: Provider | None) -> Provider:
    """Garante que há um provedor pronto para uso.

    Args:
        provider: O provedor configurado, ou `None` se não houver.

    Returns:
        O mesmo provedor.

    Raises:
        ActionError: `kind="not_configured"` sem provedor, ou o erro de `check_ready`.
    """
    if provider is None:
        raise ActionError("Configure a IA em Configurações", kind="not_configured")
    provider.check_ready()
    return provider


def _translate_one(provider: Provider, language: str, text: str) -> LabeledText | ActionError:
    """Traduz para um idioma sem deixar exceções escaparem.

    Args:
        provider: Provedor já conferido.
        language: Idioma de destino.
        text: Texto selecionado.

    Returns:
        O item traduzido, ou o `ActionError` que impediu a tradução.
    """
    prompt = prompt_for(f"{TRANSLATE_PREFIX}{language}", text)
    if prompt is None:
        return ActionError("idioma inválido")
    try:
        return LabeledText(language, provider.complete(prompt))
    except ActionError as exc:
        return exc
    except Exception:
        log.exception("Falha inesperada ao traduzir para %s", language)
        return ActionError("falha inesperada")


def _translate_all(provider: Provider, languages: list[str], text: str) -> MultiResult:
    """Traduz para todos os idiomas em paralelo.

    Args:
        provider: Provedor já conferido.
        languages: Idiomas, na ordem em que os resultados devem aparecer.
        text: Texto selecionado.

    Returns:
        Um item por idioma, na ordem da lista; itens que falharam têm o valor
        "Erro: <mensagem>".

    Raises:
        ActionError: Se todos falharem com o mesmo motivo que pede uma ação do usuário
            (limite de uso ou entrar de novo).
    """
    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(languages))) as pool:
        outcomes = list(pool.map(lambda lang: _translate_one(provider, lang, text), languages))
    errors = [o for o in outcomes if isinstance(o, ActionError)]
    if len(errors) == len(outcomes):
        kinds = {e.kind for e in errors}
        if len(kinds) == 1 and errors[0].kind in _ACTIONABLE_KINDS:
            raise errors[0]
    items = [
        o if isinstance(o, LabeledText) else LabeledText(lang, f"Erro: {o}")
        for lang, o in zip(languages, outcomes, strict=True)
    ]
    return MultiResult(items)


def execute(key: str, text: str, languages: list[str], provider: Provider | None) -> Result:
    """Executa uma ação sobre o texto selecionado.

    Args:
        key: Chave da ação (ex.: `ai_fix`, `ai_translate:Inglês`, `uppercase`).
        text: Texto selecionado.
        languages: Idiomas configurados (usados por "Traduzir para todos os idiomas").
        provider: Provedor de IA; pode ser `None` se só ações locais forem usadas.

    Returns:
        O resultado da ação: um texto, vários textos rotulados ou um endereço a abrir.

    Raises:
        ActionError: Se não houver texto, a chave for desconhecida, a IA não estiver
            pronta ou a chamada falhar.
    """
    if not text.strip():
        raise ActionError("Nenhum texto selecionado")
    if key == "ai_translate_all":
        if not languages:
            raise ActionError("Adicione idiomas em Configurações", kind="not_configured")
        return _translate_all(_require(provider), languages, text)
    prompt = prompt_for(key, text)
    if prompt is not None:
        return TextResult(_require(provider).complete(prompt))
    return run_local(key, text)
