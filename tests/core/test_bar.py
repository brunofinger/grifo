import pytest

from grifo.core.actions import ASK_KEY, COPY_KEY, Action, Kind
from grifo.core.bar import (
    BAR_FULL,
    MAX_BAR,
    BarItem,
    bar_items,
    clean_program,
    current_bar,
    default_bar,
    never_shows_in,
    toggle_bar,
)

FIX = Action("ai_fix", "Fix text", "", Kind.AI)
SEARCH = Action("web_search", "Search Google", "", Kind.OPEN_URL)


def test_the_default_bar_translates_to_the_first_language():
    assert default_bar(["Portuguese", "English"]) == [
        "ai_fix",
        "ai_translate:Portuguese",
        ASK_KEY,
        "web_search",
        COPY_KEY,
    ]


def test_without_languages_the_default_bar_has_no_translation():
    assert default_bar([]) == ["ai_fix", ASK_KEY, "web_search", COPY_KEY]


def test_items_keep_the_order_and_drop_actions_that_are_gone():
    items = bar_items(["web_search", "custom:gone", ASK_KEY, "ai_fix", COPY_KEY], [FIX, SEARCH])
    assert items == [
        BarItem("web_search", "Search Google", SEARCH),
        BarItem(ASK_KEY, "Ask AI"),
        BarItem("ai_fix", "Fix text", FIX),
        BarItem(COPY_KEY, "Copy"),
    ]


def test_the_bar_holds_at_most_five_items():
    assert len(bar_items([COPY_KEY] * 7, [])) == MAX_BAR


def test_the_saved_bar_wins_over_the_default():
    assert current_bar(None, ["English"]) == default_bar(["English"])
    assert current_bar(["ai_fix"], ["English"]) == ["ai_fix"]
    assert current_bar([], ["English"]) == []  # the user took every icon out


def test_toggling_adds_at_the_end_and_removes():
    assert toggle_bar(["ai_fix"], COPY_KEY) == ["ai_fix", COPY_KEY]
    assert toggle_bar(["ai_fix", COPY_KEY], "ai_fix") == [COPY_KEY]


def test_a_sixth_icon_is_refused():
    full = ["a", "b", "c", "d", "e"]
    with pytest.raises(ValueError, match="up to 5"):
        toggle_bar(full, "f")
    assert toggle_bar(full, "c") == ["a", "b", "d", "e"]
    assert BAR_FULL.startswith("The bar holds up to 5 icons")


def test_program_names():
    assert clean_program("  Code.EXE ") == "code.exe"
    assert clean_program("   ") == ""
    assert never_shows_in("Code.exe", ["code.exe"])
    assert never_shows_in("Code.exe", ["code"])
    assert not never_shows_in("Code.exe", ["notepad.exe"])
    assert not never_shows_in("", [""])
