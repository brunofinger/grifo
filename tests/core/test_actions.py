from urllib.parse import parse_qs, urlparse

import pytest

from grifo.core.actions import (
    Action,
    ActionError,
    Kind,
    OpenUrlResult,
    SpeakResult,
    TextResult,
    default_actions,
    remove_line_breaks,
    run_local,
    search_url,
)

LANGS = ["English", "Spanish"]


def keys(actions: list[Action]) -> list[str]:
    return [a.key for a in actions]


def test_default_actions_order():
    assert keys(default_actions(LANGS)) == [
        "ai_fix",
        "ai_translate:English",
        "ai_translate:Spanish",
        "ai_translate_all",
        "ai_improve",
        "ai_formal",
        "ai_casual",
        "ai_summarize",
        "ai_explain",
        "uppercase",
        "lowercase",
        "remove_line_breaks",
        "read_aloud",
        "web_search",
    ]


def test_translate_all_needs_two_languages():
    assert "ai_translate_all" not in keys(default_actions(["English"]))
    assert "ai_translate_all" not in keys(default_actions([]))
    assert "ai_translate:English" in keys(default_actions(["English"]))


def test_names_and_kinds():
    by_key = {a.key: a for a in default_actions(LANGS)}
    assert by_key["ai_fix"].name == "Fix text"
    assert by_key["ai_translate:Spanish"].name == "Translate to Spanish"
    assert by_key["ai_translate_all"].name == "Translate to all languages"
    assert by_key["uppercase"].name == "Uppercase"
    assert by_key["web_search"].name == "Search Google"
    assert by_key["web_search"].description == "Opens the search in the browser"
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
    assert run_local("remove_line_breaks", "line one\r\nline  two\nend ") == TextResult(
        "line one line two end"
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
    assert run_local("web_search", "  hi \n").url.endswith("q=hi")


def test_run_local_rejects_ai_and_unknown_keys():
    with pytest.raises(ActionError, match="Unknown action: ai_fix"):
        run_local("ai_fix", "hi")
    with pytest.raises(ActionError, match="Unknown action: xyz"):
        run_local("xyz", "hi")


def test_action_error_kind():
    assert ActionError("x").kind == "generic"
    err = ActionError("Limit", kind="usage_limit")
    assert err.kind == "usage_limit"
    assert str(err) == "Limit"


def test_action_error_rejects_unknown_kind():
    with pytest.raises(ValueError):
        ActionError("x", kind="other")


def test_action_icon_defaults_to_empty():
    from grifo.core.actions import Action, Kind

    assert Action("k", "Name", "Desc", Kind.LOCAL).icon == ""
    assert all(a.icon == "" for a in default_actions(["English"]))


def test_custom_action_to_action():
    from grifo.core.actions import CUSTOM_PREFIX, Action, CustomAction, Kind

    c = CustomAction("custom:ab12cd34", "Bullets", "As a list", "Turn the text below into a list")
    assert CUSTOM_PREFIX == "custom:"
    assert c.icon == "sparkles"
    assert c.to_action() == Action("custom:ab12cd34", "Bullets", "As a list", Kind.AI, "sparkles")


def test_read_aloud_asks_to_speak_the_text_as_it_is():
    assert run_local("read_aloud", "hi") == SpeakResult("hi")
