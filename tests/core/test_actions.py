from urllib.parse import parse_qs, urlparse

import pytest

from grifo.core.actions import (
    Action,
    ActionError,
    Kind,
    OpenUrlResult,
    TextResult,
    default_actions,
    remove_line_breaks,
    run_local,
    search_url,
)

LANGS = ["Inglês", "Espanhol"]


def keys(actions: list[Action]) -> list[str]:
    return [a.key for a in actions]


def test_default_actions_order():
    assert keys(default_actions(LANGS)) == [
        "ai_fix",
        "ai_translate:Inglês",
        "ai_translate:Espanhol",
        "ai_translate_all",
        "ai_improve",
        "ai_formal",
        "ai_casual",
        "ai_summarize",
        "ai_explain",
        "uppercase",
        "lowercase",
        "remove_line_breaks",
        "web_search",
    ]


def test_translate_all_needs_two_languages():
    assert "ai_translate_all" not in keys(default_actions(["Inglês"]))
    assert "ai_translate_all" not in keys(default_actions([]))
    assert "ai_translate:Inglês" in keys(default_actions(["Inglês"]))


def test_names_and_kinds():
    by_key = {a.key: a for a in default_actions(LANGS)}
    assert by_key["ai_fix"].name == "Corrigir texto"
    assert by_key["ai_translate:Espanhol"].name == "Traduzir para Espanhol"
    assert by_key["ai_translate_all"].name == "Traduzir para todos os idiomas"
    assert by_key["uppercase"].name == "Maiúsculas"
    assert by_key["web_search"].name == "Pesquisar no Google"
    assert by_key["web_search"].description == "Abre a busca no navegador"
    for a in by_key.values():
        expected = (
            Kind.AI
            if a.key.startswith("ai_")
            else Kind.OPEN_URL
            if a.key == "web_search"
            else Kind.LOCAL
        )
        assert a.kind == expected, a.key
        assert a.description


def test_uppercase_unicode():
    assert run_local("uppercase", "ação rápida") == TextResult("AÇÃO RÁPIDA")


def test_lowercase_unicode():
    assert run_local("lowercase", "AÇÃO") == TextResult("ação")


def test_remove_line_breaks():
    assert run_local("remove_line_breaks", "linha um\r\nlinha  dois\nfim ") == TextResult(
        "linha um linha dois fim"
    )
    assert remove_line_breaks("a\rb\t\tc") == "a b c"


def test_web_search_encodes_text():
    result = run_local("web_search", "fibra & saúde")
    assert isinstance(result, OpenUrlResult)
    assert result.url.startswith("https://www.google.com/search?q=")
    query = result.url.split("?q=", 1)[1]
    assert " " not in query and "&" not in query
    assert parse_qs(urlparse(result.url).query)["q"] == ["fibra & saúde"]
    assert search_url("x") == "https://www.google.com/search?q=x"


def test_web_search_strips_text():
    assert run_local("web_search", "  oi \n").url.endswith("q=oi")


def test_run_local_rejects_ai_and_unknown_keys():
    with pytest.raises(ActionError, match="Ação desconhecida: ai_fix"):
        run_local("ai_fix", "oi")
    with pytest.raises(ActionError, match="Ação desconhecida: xyz"):
        run_local("xyz", "oi")


def test_action_error_kind():
    assert ActionError("x").kind == "generic"
    err = ActionError("Limite", kind="usage_limit")
    assert err.kind == "usage_limit"
    assert str(err) == "Limite"


def test_action_error_rejects_unknown_kind():
    with pytest.raises(ValueError):
        ActionError("x", kind="outro")
