from grifo.core.actions import default_actions
from grifo.core.textfilter import filter_actions, normalize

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
    assert names(filter_actions(ACTIONS, "browser")) == ["Search Google"]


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
