from types import SimpleNamespace

from grifo.adapters.windows.hotkey import parse_hotkey
from grifo.core.shortcuts import (
    PALETTE,
    SCREEN_TEXT,
    ActionHotkey,
    binding_id,
    bindings,
    conflicts,
)


def settings(hotkey="ctrl+alt+space", screen_hotkey="", **action_hotkeys):
    return SimpleNamespace(
        hotkey=hotkey, screen_hotkey=screen_hotkey, action_hotkeys=action_hotkeys
    )


def test_binding_id_prefixes_the_action_key():
    assert binding_id("ai_fix") == "action:ai_fix"
    assert binding_id("ai_translate:French") == "action:ai_translate:French"
    assert PALETTE == "palette"


def test_bindings_list_the_palette_and_each_action_with_a_hotkey():
    s = settings(ai_fix=ActionHotkey("ctrl+shift+k"), uppercase=ActionHotkey(" alt+u "))
    assert bindings(s) == {
        "palette": "ctrl+alt+space",
        "action:ai_fix": "ctrl+shift+k",
        "action:uppercase": "alt+u",
    }


def test_actions_without_a_hotkey_are_absent():
    s = settings(ai_fix=ActionHotkey(""), uppercase=ActionHotkey("  "))
    assert bindings(s) == {"palette": "ctrl+alt+space"}


def test_same_keys_written_differently_conflict_both_ways():
    found = conflicts(
        {"palette": "ctrl+alt+space", "action:ai_fix": "Alt+Ctrl+Space"}, parse_hotkey
    )
    assert found == {"palette": "action:ai_fix", "action:ai_fix": "palette"}


def test_three_equal_shortcuts_all_point_to_the_first_other_one():
    found = conflicts(
        {"palette": "ctrl+k", "action:a": "Ctrl+K", "action:b": "ctrl + k"},
        parse_hotkey,
    )
    assert found == {"palette": "action:a", "action:a": "palette", "action:b": "palette"}


def test_different_shortcuts_do_not_conflict():
    assert (
        conflicts({"palette": "ctrl+alt+space", "action:ai_fix": "ctrl+shift+k"}, parse_hotkey)
        == {}
    )


def test_invalid_text_is_skipped_not_raised():
    found = conflicts(
        {"palette": "ctrl+alt+space", "action:a": "ctrl+", "action:b": "nonsense"}, parse_hotkey
    )
    assert found == {}


def test_text_from_screen_is_bound_only_with_a_shortcut():
    s = settings(screen_hotkey=" ctrl+shift+o ", ai_fix=ActionHotkey("ctrl+shift+k"))
    assert list(bindings(s).items()) == [
        ("palette", "ctrl+alt+space"),
        ("screen_text", "ctrl+shift+o"),
        ("action:ai_fix", "ctrl+shift+k"),
    ]
    assert SCREEN_TEXT not in bindings(settings(screen_hotkey="  "))
