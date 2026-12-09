from grifo.core.actions import default_actions
from grifo.core.textfilter import filter_actions, normalize

ACTIONS = default_actions(["Inglês", "Espanhol", "Português (Brasil)"])


def names(actions):
    return [a.name for a in actions]


def test_normalize():
    assert normalize("  AÇÃO Rápida ") == "  acao rapida "
    assert normalize("Maiúsculas") == "maiusculas"


def test_empty_query_returns_all_in_order():
    assert filter_actions(ACTIONS, "") == ACTIONS
    assert filter_actions(ACTIONS, "   ") == ACTIONS


def test_ignores_case_and_accents():
    assert names(filter_actions(ACTIONS, "MAIU")) == ["Maiúsculas"]
    assert names(filter_actions(ACTIONS, "maiú")) == ["Maiúsculas"]


def test_searches_description():
    assert names(filter_actions(ACTIONS, "navegador")) == ["Pesquisar no Google"]


def test_keeps_order_for_partial_match():
    result = names(filter_actions(ACTIONS, "traduzir para"))
    assert result == [
        "Traduzir para Inglês",
        "Traduzir para Espanhol",
        "Traduzir para Português (Brasil)",
        "Traduzir para todos os idiomas",
    ]


def test_no_match():
    assert filter_actions(ACTIONS, "xyz") == []
