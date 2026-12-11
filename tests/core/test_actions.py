from urllib.parse import parse_qs, urlparse

import pytest

from grifo.core.actions import (
    DEFAULT_URL_ACTIONS,
    GOOGLE_KEY,
    ICON_NAMES,
    LINK_NEEDS_TEXT,
    LINK_NEEDS_WEB,
    Action,
    ActionError,
    CustomAction,
    Kind,
    SpeakResult,
    TextResult,
    check_url,
    default_actions,
    fill_url,
    remove_line_breaks,
    run_local,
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
    for a in by_key.values():
        assert a.kind == (Kind.AI if a.key.startswith("ai_") else Kind.LOCAL), a.key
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


def test_fill_url_encodes_the_text():
    url = fill_url("https://www.youtube.com/results?search_query={text}", "cat videos")
    assert url.endswith("search_query=cat%20videos")
    google = fill_url(DEFAULT_URL_ACTIONS[0].url, "  fibra & saúde \n")
    assert google.startswith("https://www.google.com/search?q=")
    assert "&" not in google.split("?q=", 1)[1]
    assert parse_qs(urlparse(google).query)["q"] == ["fibra & saúde"]


def test_check_url_needs_a_web_address_with_text():
    assert check_url("  https://x.com/?q={text} ") == "https://x.com/?q={text}"
    assert check_url("HTTP://x.com/{text}") == "HTTP://x.com/{text}"
    with pytest.raises(ActionError, match="needs {text}"):
        check_url("https://x.com/?q=")
    with pytest.raises(ActionError) as error:
        check_url("javascript:alert('{text}')")
    assert str(error.value) == LINK_NEEDS_WEB
    assert LINK_NEEDS_TEXT == "The link needs {text} where the text goes"


def test_a_custom_action_with_a_link_opens_a_url():
    link = CustomAction("custom:a", "YouTube", "", "", "player-play", "https://y.com/{text}")
    assert link.to_action().kind == Kind.OPEN_URL
    assert CustomAction("custom:b", "AI", "", "Do it").to_action().kind == Kind.AI


def test_the_links_grifo_comes_with():
    names = [a.name for a in DEFAULT_URL_ACTIONS]
    assert names == ["Search Google", "Search YouTube", "Search Wikipedia", "Search Google Maps"]
    assert DEFAULT_URL_ACTIONS[0].id == GOOGLE_KEY
    for action in DEFAULT_URL_ACTIONS:
        assert check_url(action.url) == action.url and action.icon in ICON_NAMES
        assert action.id.startswith("custom:") and not action.instructions


def test_run_local_rejects_ai_and_unknown_keys():
    with pytest.raises(ActionError, match="Unknown action: web_search"):
        run_local("web_search", "x")  # Search Google is a link action now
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
