"""Run a palette action with the chosen AI provider."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor

from grifo.core.actions import (
    TRANSLATE_PREFIX,
    ActionError,
    CustomAction,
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
    """Make sure there is a provider ready to use.

    Args:
        provider: The configured provider, or `None` if there is none.

    Returns:
        The same provider.

    Raises:
        ActionError: `kind="not_configured"` without a provider, or the `check_ready` error.
    """
    if provider is None:
        raise ActionError("Set up the AI in Settings", kind="not_configured")
    provider.check_ready()
    return provider


def _translate_one(provider: Provider, language: str, text: str) -> LabeledText | ActionError:
    """Translate into one language without letting exceptions escape.

    Args:
        provider: Provider already checked.
        language: Target language.
        text: Selected text.

    Returns:
        The translated item, or the `ActionError` that prevented the translation.
    """
    prompt = prompt_for(f"{TRANSLATE_PREFIX}{language}", text)
    if prompt is None:
        return ActionError("invalid language")
    try:
        return LabeledText(language, provider.complete(prompt))
    except ActionError as exc:
        return exc
    except Exception:
        log.exception("Unexpected failure translating into %s", language)
        return ActionError("unexpected failure")


def _translate_all(provider: Provider, languages: list[str], text: str) -> MultiResult:
    """Translate into every language in parallel.

    Args:
        provider: Provider already checked.
        languages: Languages, in the order the results must appear.
        text: Selected text.

    Returns:
        One item per language, in list order; failed items have the value
        "Error: <message>".

    Raises:
        ActionError: If every translation fails for the same reason that needs the user
            to act (usage limit reached or sign in again).
    """
    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(languages))) as pool:
        outcomes = list(pool.map(lambda lang: _translate_one(provider, lang, text), languages))
    errors = [o for o in outcomes if isinstance(o, ActionError)]
    if len(errors) == len(outcomes):
        kinds = {e.kind for e in errors}
        if len(kinds) == 1 and errors[0].kind in _ACTIONABLE_KINDS:
            raise errors[0]
    items = [
        o if isinstance(o, LabeledText) else LabeledText(lang, f"Error: {o}")
        for lang, o in zip(languages, outcomes, strict=True)
    ]
    return MultiResult(items)


def execute(
    key: str,
    text: str,
    languages: list[str],
    provider: Provider | None,
    custom: Mapping[str, CustomAction] | None = None,
) -> Result:
    """Run an action on the selected text.

    Args:
        key: Action key (e.g. `ai_fix`, `ai_translate:English`, `uppercase`,
            `custom:ab12cd34`).
        text: Selected text.
        languages: Configured languages (used by "Translate to all languages").
        provider: AI provider; may be `None` when only local actions are used.
        custom: The user's custom actions, by key.

    Returns:
        The action result: one text, several labeled texts or an address to open.

    Raises:
        ActionError: If there is no text, the key is unknown, the AI is not ready or the
            call fails.
    """
    if not text.strip():
        raise ActionError("No text selected")
    if key == "ai_translate_all":
        if not languages:
            raise ActionError("Add languages in Settings", kind="not_configured")
        return _translate_all(_require(provider), languages, text)
    prompt = prompt_for(key, text, custom)
    if prompt is not None:
        return TextResult(_require(provider).complete(prompt))
    return run_local(key, text)
