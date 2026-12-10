"""The full action list: built-in, translations and the user's custom actions."""

from __future__ import annotations

from dataclasses import replace

from grifo.core.actions import Action, CustomAction, Kind, default_actions
from grifo.core.prompts import placeholders_in


def all_actions(languages: list[str], custom: list[CustomAction]) -> list[Action]:
    """Build every action, in the order the palette and Settings show them.

    Args:
        languages: Languages configured for translation.
        custom: The user's custom actions, in creation order.

    Returns:
        The built-in AI actions (translations included), then the custom actions, then the
        local ones. Without custom actions, the same list as `default_actions`. A custom
        action whose instruction uses `{ask}` carries it as `ask_hint`.
    """
    builtin = default_actions(languages)
    at = next((i for i, a in enumerate(builtin) if a.kind != Kind.AI), len(builtin))
    return builtin[:at] + [_palette_action(c) for c in custom] + builtin[at:]


def _palette_action(custom: CustomAction) -> Action:
    """Turn a custom action into a palette action, noting when it asks for `{ask}`.

    Args:
        custom: The custom action.

    Returns:
        Its palette action, with `ask_hint` set to the instruction when it uses `{ask}`.
    """
    action = custom.to_action()
    if "ask" in placeholders_in(custom.instructions):
        return replace(action, ask_hint=custom.instructions)
    return action


def known_keys(actions: list[Action]) -> set[str]:
    """Collect the keys of a list of actions.

    Args:
        actions: Actions, e.g. from `all_actions`.

    Returns:
        Their keys, to drop favorites and shortcuts of actions that no longer exist.
    """
    return {a.key for a in actions}
