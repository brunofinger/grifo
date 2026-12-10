"""Prompts of the AI actions, the same for every provider."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from grifo.core.actions import CUSTOM_PREFIX, TRANSLATE_PREFIX, CustomAction

INSTRUCTIONS = (
    "You are a writing assistant. Reply only with the requested text, without explanations, "
    "quotes or markdown, unless the instruction asks otherwise."
)

_TASKS = {
    "ai_fix": (
        "Fix the spelling, typos, accents and grammar of the text below. Keep the language, "
        "tone, formatting and line breaks. If there are no mistakes, return the text unchanged."
    ),
    "ai_improve": (
        "Rewrite the text below to make it clearer and more fluent, in the same language and "
        "with the same meaning."
    ),
    "ai_formal": "Rewrite the text below in a formal, professional tone, in the same language.",
    "ai_casual": "Rewrite the text below in a casual, friendly tone, in the same language.",
    "ai_summarize": (
        "Summarize the text below in up to 3 sentences, in the same language as the text."
    ),
    "ai_explain": (
        "Explain the text below in plain language, in up to 5 sentences, in the same language "
        "as the text."
    ),
}


@dataclass(frozen=True)
class Prompt:
    """The request sent to the AI.

    Attributes:
        instructions: General instructions (sent as a system message or `instructions`).
        user: The task and the text, sent as the user message.
    """

    instructions: str
    user: str


def _task_for(key: str, custom: Mapping[str, CustomAction]) -> str | None:
    """Find the task instruction of an action.

    Args:
        key: Action key.
        custom: The user's custom actions, by key.

    Returns:
        The instruction, or `None` if the key is not a single-call AI action.
    """
    if key.startswith(CUSTOM_PREFIX):
        action = custom.get(key)
        return action.instructions if action is not None else None
    if key.startswith(TRANSLATE_PREFIX):
        language = key.removeprefix(TRANSLATE_PREFIX).strip()
        if not language:
            return None
        return f"Translate the text below into {language}. Keep the formatting and line breaks."
    return _TASKS.get(key)


def prompt_for(
    key: str, text: str, custom: Mapping[str, CustomAction] | None = None
) -> Prompt | None:
    """Build the prompt of an AI action.

    Args:
        key: Action key (e.g. `ai_fix`, `ai_translate:English`, `custom:ab12cd34`).
        text: Selected text, sent unchanged between triple quotes.
        custom: The user's custom actions, by key; a custom action's instruction takes
            the place of the built-in task.

    Returns:
        The prompt, or `None` for actions that are not a single AI call (the local ones,
        `ai_translate_all` and unknown keys, custom ones included).
    """
    task = _task_for(key, custom or {})
    if task is None:
        return None
    return Prompt(instructions=INSTRUCTIONS, user=f'{task}\n"""\n{text}\n"""')
