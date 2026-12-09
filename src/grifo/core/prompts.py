"""Prompts das ações de IA, iguais para todos os provedores."""

from __future__ import annotations

from dataclasses import dataclass

from grifo.core.actions import TRANSLATE_PREFIX

INSTRUCTIONS = (
    "Você é um assistente de escrita. Responda somente com o texto pedido, sem explicações, "
    "sem aspas e sem markdown, a não ser que a instrução peça outra coisa."
)

_TASKS = {
    "ai_fix": (
        "Corrija ortografia, digitação, acentuação e gramática do texto abaixo. Mantenha o "
        "idioma, o tom, a formatação e as quebras de linha. Se não houver erros, devolva o "
        "texto igual."
    ),
    "ai_improve": (
        "Reescreva o texto abaixo para ficar mais claro e fluido, no mesmo idioma e com o "
        "mesmo sentido."
    ),
    "ai_formal": "Reescreva o texto abaixo num tom formal e profissional, no mesmo idioma.",
    "ai_casual": "Reescreva o texto abaixo num tom informal e amigável, no mesmo idioma.",
    "ai_summarize": "Resuma o texto abaixo em até 3 frases, no mesmo idioma do texto.",
    "ai_explain": (
        "Explique o texto abaixo em linguagem simples, em português do Brasil, em até 5 frases."
    ),
}


@dataclass(frozen=True)
class Prompt:
    """O pedido enviado à IA.

    Attributes:
        instructions: Instruções gerais (vão como mensagem de sistema ou `instructions`).
        user: A tarefa e o texto, como mensagem do usuário.
    """

    instructions: str
    user: str


def _task_for(key: str) -> str | None:
    """Acha a instrução da tarefa de uma ação.

    Args:
        key: Chave da ação.

    Returns:
        A instrução, ou `None` se a chave não for de uma ação de IA com chamada única.
    """
    if key.startswith(TRANSLATE_PREFIX):
        language = key.removeprefix(TRANSLATE_PREFIX).strip()
        if not language:
            return None
        return (
            f"Traduza o texto abaixo para {language}. Mantenha a formatação e as quebras de linha."
        )
    return _TASKS.get(key)


def prompt_for(key: str, text: str) -> Prompt | None:
    """Monta o prompt de uma ação de IA.

    Args:
        key: Chave da ação (ex.: `ai_fix`, `ai_translate:Inglês`).
        text: Texto selecionado, enviado sem alterações entre aspas triplas.

    Returns:
        O prompt, ou `None` para ações que não são uma chamada única à IA (as locais,
        `ai_translate_all` e chaves desconhecidas).
    """
    task = _task_for(key)
    if task is None:
        return None
    return Prompt(instructions=INSTRUCTIONS, user=f'{task}\n"""\n{text}\n"""')
