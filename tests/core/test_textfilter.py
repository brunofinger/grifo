from grifo.core.actions import default_actions
from grifo.core.textfilter import filter_actions, normalize, palette_actions

ACTIONS = default_actions(["English", "Spanish", "Portuguese (Brazil)"])


def names(actions):
    return [a.name for a in actions]


def test_normalize():
    assert normalize("  AÇÃO Rápida ") == "  acao rapida "
    assert normalize("Úpper") == "upper"


def test_empty_query_returns_all_in_order():
    assert filter_actions(ACTIONS, "") == ACTIONS
    assert filter_actions(ACTIONS, "   ") == ACTIONS


def test_ignores_case_and_accents():
    assert names(filter_actions(ACTIONS, "UPPER")) == ["Uppercase"]
    assert names(filter_actions(ACTIONS, "úpper")) == ["Uppercase"]


def test_searches_description():
    assert names(filter_actions(ACTIONS, "joins the lines")) == ["Remove line breaks"]


def test_keeps_order_for_partial_match():
    result = names(filter_actions(ACTIONS, "translate to"))
    assert result == [
        "Translate to English",
        "Translate to Spanish",
        "Translate to Portuguese (Brazil)",
        "Translate to all languages",
    ]


def test_no_match():
    assert filter_actions(ACTIONS, "xyz") == []


# --- favorites ------------------------------------------------------------------------


def keys(actions):
    return [a.key for a in actions]


def test_no_favorites_shows_every_action():
    assert palette_actions(ACTIONS, [], "") == ACTIONS


def test_favorites_show_only_them_in_their_order():
    shown = palette_actions(ACTIONS, ["ai_translate:English", "ai_fix"], "")
    assert keys(shown) == ["ai_translate:English", "ai_fix"]


def test_favorites_of_missing_actions_are_ignored():
    shown = palette_actions(ACTIONS, ["custom:gone", "uppercase", "ai_translate:French"], "")
    assert keys(shown) == ["uppercase"]


def test_only_missing_favorites_shows_every_action():
    assert palette_actions(ACTIONS, ["custom:gone"], "") == ACTIONS


def test_blank_query_still_shows_favorites():
    assert keys(palette_actions(ACTIONS, ["ai_fix"], "   ")) == ["ai_fix"]


def test_search_covers_every_action_not_only_favorites():
    assert names(palette_actions(ACTIONS, ["ai_fix"], "upper")) == ["Uppercase"]
    assert names(palette_actions(ACTIONS, ["ai_fix"], "úpper")) == ["Uppercase"]


import pytest  # noqa: E402

from grifo.core.textfilter import keep_spacing  # noqa: E402


@pytest.mark.parametrize(
    ("original", "new", "result"),
    [
        ("helo ", "hello", "hello "),
        ("  helo\n", " hello ", "  hello\n"),
        ("helo", "hello", "hello"),
        ("helo ", "", ""),
        ("   ", " x ", "x"),
    ],
)
def test_keep_spacing(original, new, result):
    assert keep_spacing(original, new) == result
