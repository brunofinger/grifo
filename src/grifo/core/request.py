"""What one action run needs: the request from the palette and the options for the AI call."""

from __future__ import annotations

from dataclasses import dataclass

# Most clipboard characters a `{clipboard}` placeholder sends to the AI (plan usage).
MAX_CLIPBOARD = 20_000

# Speed setting → reasoning effort sent to the AI; `None` sends nothing (model default).
SPEEDS: dict[str, str | None] = {
    "fast": "low",
    "balanced": "medium",
    "thorough": "high",
    "default": None,
}
DEFAULT_SPEED = "fast"


@dataclass(frozen=True)
class Request:
    """One action to run on the selected text.

    Attributes:
        key: Action key (e.g. `ai_fix`, `custom:ab12cd34`, `ai_ask`).
        text: Selected text.
        clipboard: What the clipboard held before Grifo copied the selection, or `None`
            when it held no text; fills `{clipboard}`.
        ask: The user's answer to `{ask}`; empty when the action does not ask.
        typed: The instruction typed in the palette (the "Ask AI" action only).
    """

    key: str
    text: str
    clipboard: str | None = None
    ask: str = ""
    typed: str = ""


@dataclass(frozen=True)
class CallOptions:
    """How to call the AI for one action.

    Attributes:
        model: Model to use instead of the provider's own; `None` keeps the provider's.
        effort: Reasoning effort (`low`, `medium`, `high`); `None` sends none.
    """

    model: str | None = None
    effort: str | None = None


def effort_for(speed: str) -> str | None:
    """Turn the Speed setting into the reasoning effort sent to the AI.

    Args:
        speed: One of the `SPEEDS` keys; anything else counts as `DEFAULT_SPEED`.

    Returns:
        The effort, or `None` for "Model default".
    """
    return SPEEDS.get(speed, SPEEDS[DEFAULT_SPEED])
