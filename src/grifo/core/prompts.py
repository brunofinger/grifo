"""Prompts of the AI actions, the same for every provider."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from grifo.core.actions import (
    ASK_KEY,
    CLIPBOARD_EMPTY,
    CUSTOM_PREFIX,
    TRANSLATE_PREFIX,
    ActionError,
    CustomAction,
)
from grifo.core.request import MAX_CLIPBOARD, Request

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


# Placeholders a custom action's instruction may use.
PLACEHOLDERS = ("clipboard", "ask")
_PLACEHOLDER = re.compile(r"\{(" + "|".join(PLACEHOLDERS) + r")\}")


def placeholders_in(instruction: str) -> set[str]:
    """List the placeholders an instruction uses.

    Args:
        instruction: The instruction text.

    Returns:
        The names (without braces) of the known placeholders found.
    """
    return set(_PLACEHOLDER.findall(instruction))


def fill_placeholders(instruction: str, values: Mapping[str, str]) -> str:
    """Replace the known placeholders of an instruction, in a single pass.

    Only `{clipboard}` and `{ask}` are replaced, and only when `values` has them; any other
    text in braces (e.g. JSON in the instruction) stays as it is. The replaced values are
    never scanned again, so a value containing `{ask}` stays literal.

    Args:
        instruction: The instruction text.
        values: Value of each placeholder, by name.

    Returns:
        The instruction with the placeholders filled.
    """

    def value(match: re.Match[str]) -> str:
        """Pick the value of one placeholder.

        Args:
            match: The placeholder found.

        Returns:
            Its value, or the placeholder itself when no value was given.
        """
        return values.get(match.group(1), match.group(0))

    return _PLACEHOLDER.sub(value, instruction)


@dataclass(frozen=True)
class Prompt:
    """The request sent to the AI.

    Attributes:
        instructions: General instructions (sent as a system message or `instructions`).
        user: The task and the text, sent as the user message.
    """

    instructions: str
    user: str


def _clipboard_value(clipboard: str | None) -> str:
    """Check and trim the clipboard for a `{clipboard}` placeholder.

    Args:
        clipboard: What the clipboard held, or `None` when it held no text.

    Returns:
        The clipboard text, cut to `MAX_CLIPBOARD` characters.

    Raises:
        ActionError: `CLIPBOARD_EMPTY` when there is no text to use.
    """
    if clipboard is None or not clipboard.strip():
        raise ActionError(CLIPBOARD_EMPTY)
    return clipboard[:MAX_CLIPBOARD]


def _filled(instruction: str, request: Request, names: tuple[str, ...]) -> str:
    """Fill the placeholders of an instruction from the request.

    Args:
        instruction: The instruction text.
        request: The run, with the clipboard and the `{ask}` answer.
        names: The placeholders allowed in this instruction.

    Returns:
        The filled instruction.

    Raises:
        ActionError: `CLIPBOARD_EMPTY` when it uses `{clipboard}` and there is no text.
    """
    used = placeholders_in(instruction) & set(names)
    values: dict[str, str] = {}
    if "clipboard" in used:
        values["clipboard"] = _clipboard_value(request.clipboard)
    if "ask" in used:
        values["ask"] = request.ask
    return fill_placeholders(instruction, values)


def _task_for(request: Request, custom: Mapping[str, CustomAction]) -> str | None:
    """Find the task instruction of an action, with its placeholders filled.

    Args:
        request: The run.
        custom: The user's custom actions, by key.

    Returns:
        The instruction, or `None` if the key is not a single-call AI action.

    Raises:
        ActionError: `CLIPBOARD_EMPTY` when the instruction uses `{clipboard}` and there
            is no clipboard text.
    """
    key = request.key
    if key == ASK_KEY:
        typed = request.typed.strip()
        return _filled(typed, request, ("clipboard",)) if typed else None
    if key.startswith(CUSTOM_PREFIX):
        action = custom.get(key)
        if action is None:
            return None
        return _filled(action.instructions, request, PLACEHOLDERS)
    if key.startswith(TRANSLATE_PREFIX):
        language = key.removeprefix(TRANSLATE_PREFIX).strip()
        if not language:
            return None
        return f"Translate the text below into {language}. Keep the formatting and line breaks."
    return _TASKS.get(key)


def prompt_for(request: Request, custom: Mapping[str, CustomAction] | None = None) -> Prompt | None:
    """Build the prompt of an AI action.

    The placeholders are filled in the instruction only; the selected text is added after
    it, unchanged between triple quotes, so braces in the selection are never replaced.

    Args:
        request: The run: action key (e.g. `ai_fix`, `ai_translate:English`,
            `custom:ab12cd34`, `ai_ask`), selected text, clipboard, `{ask}` answer and
            typed instruction.
        custom: The user's custom actions, by key; a custom action's instruction takes
            the place of the built-in task.

    Returns:
        The prompt, or `None` for actions that are not a single AI call (the local ones,
        `ai_translate_all`, unknown keys, custom ones included, and a blank typed
        instruction).

    Raises:
        ActionError: `CLIPBOARD_EMPTY` when the instruction uses `{clipboard}` and there
            is no clipboard text.
    """
    task = _task_for(request, custom or {})
    if task is None:
        return None
    return Prompt(instructions=INSTRUCTIONS, user=f'{task}\n"""\n{request.text}\n"""')
