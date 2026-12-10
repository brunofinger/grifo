"""The full action list: built-in, translations and the user's custom actions."""

from __future__ import annotations

from grifo.core.actions import Action, CustomAction, Kind, default_actions


def all_actions(languages: list[str], custom: list[CustomAction]) -> list[Action]:
    """Build every action, in the order the palette and Settings show them.

    Args:
        languages: Languages configured for translation.
        custom: The user's custom actions, in creation order.

    Returns:
        The built-in AI actions (translations included), then the custom actions, then the
        local ones. Without custom actions, the same list as `default_actions`.
    """
    builtin = default_actions(languages)
    at = next((i for i, a in enumerate(builtin) if a.kind != Kind.AI), len(builtin))
    return builtin[:at] + [c.to_action() for c in custom] + builtin[at:]


def known_keys(actions: list[Action]) -> set[str]:
    """Collect the keys of a list of actions.

    Args:
        actions: Actions, e.g. from `all_actions`.

    Returns:
        Their keys, to drop favorites and shortcuts of actions that no longer exist.
    """
    return {a.key for a in actions}
