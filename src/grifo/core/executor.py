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
    OpenUrlResult,
    Result,
    TextResult,
    fill_url,
    run_local,
)
from grifo.core.ports import Provider
from grifo.core.prompts import prompt_for
from grifo.core.request import CallOptions, Request

Options = CallOptions | Mapping[str, CallOptions] | None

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


def _options_for(key: str, options: Options) -> CallOptions | None:
    """Pick the AI call options of one action.

    Args:
        key: Action key.
        options: One `CallOptions` for every action, a mapping by action key, or `None`.

    Returns:
        The action's options, or `None` when there are none.
    """
    if options is None or isinstance(options, CallOptions):
        return options
    return options.get(key)


def _translate_one(
    provider: Provider, language: str, text: str, options: CallOptions | None
) -> LabeledText | ActionError:
    """Translate into one language without letting exceptions escape.

    Args:
        provider: Provider already checked.
        language: Target language.
        text: Selected text.
        options: AI call options.

    Returns:
        The translated item, or the `ActionError` that prevented the translation.
    """
    prompt = prompt_for(Request(f"{TRANSLATE_PREFIX}{language}", text))
    if prompt is None:
        return ActionError("invalid language")
    try:
        return LabeledText(language, provider.complete(prompt, options))
    except ActionError as exc:
        return exc
    except Exception:
        log.exception("Unexpected failure translating into %s", language)
        return ActionError("unexpected failure")


def _translate_all(
    provider: Provider, languages: list[str], text: str, options: CallOptions | None
) -> MultiResult:
    """Translate into every language in parallel.

    Args:
        provider: Provider already checked.
        languages: Languages, in the order the results must appear.
        text: Selected text.
        options: AI call options, the same for every language.

    Returns:
        One item per language, in list order; failed items have the value
        "Error: <message>".

    Raises:
        ActionError: If every translation fails for the same reason that needs the user
            to act (usage limit reached or sign in again).
    """
    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(languages))) as pool:
        outcomes = list(
            pool.map(lambda lang: _translate_one(provider, lang, text, options), languages)
        )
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
    request: Request,
    languages: list[str],
    provider: Provider | None,
    custom: Mapping[str, CustomAction] | None = None,
    options: Options = None,
) -> Result:
    """Run an action on the selected text.

    Args:
        request: The run: action key (e.g. `ai_fix`, `ai_translate:English`, `uppercase`,
            `custom:ab12cd34`, `ai_ask`), selected text, clipboard, `{ask}` answer and
            typed instruction.
        languages: Configured languages (used by "Translate to all languages").
        provider: AI provider; may be `None` when only local actions are used.
        custom: The user's custom actions, by key.
        options: AI call options: one `CallOptions` for every action, or a mapping by
            action key ("Translate to all languages" uses the `ai_translate_all` entry
            for each of its calls).

    Returns:
        The action result: one text, several labeled texts, a text to speak or an address to
        open.

    Raises:
        ActionError: If there is no text, the key is unknown, the clipboard a placeholder
            needs is empty, the AI is not ready or the call fails.
    """
    key = request.key
    if not request.text.strip():
        raise ActionError("No text selected")
    link = (custom or {}).get(key)
    if link is not None and link.url:
        return OpenUrlResult(fill_url(link.url, request.text))
    call_options = _options_for(key, options)
    if key == "ai_translate_all":
        if not languages:
            raise ActionError("Add languages in Settings", kind="not_configured")
        return _translate_all(_require(provider), languages, request.text, call_options)
    prompt = prompt_for(request, custom)
    if prompt is not None:
        return TextResult(_require(provider).complete(prompt, call_options))
    return run_local(key, request.text)
