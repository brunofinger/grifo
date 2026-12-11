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
    with_recognized,
)
from grifo.core.recognize import recognize

FIX = Action("ai_fix", "Fix text", "", Kind.AI)
SEARCH = Action("custom:google", "Search Google", "", Kind.OPEN_URL)


def test_the_default_bar_translates_to_the_first_language():
    assert default_bar(["Portuguese", "English"]) == [
        "ai_fix",
        "ai_translate:Portuguese",
        ASK_KEY,
        "custom:google",
        COPY_KEY,
    ]


def test_without_languages_the_default_bar_has_no_translation():
    assert default_bar([]) == ["ai_fix", ASK_KEY, "custom:google", COPY_KEY]


def test_items_keep_the_order_and_drop_actions_that_are_gone():
    items = bar_items(["custom:google", "custom:gone", ASK_KEY, "ai_fix", COPY_KEY], [FIX, SEARCH])
    assert items == [
        BarItem("custom:google", "Search Google", SEARCH),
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


def test_recognized_text_comes_first_and_the_last_icon_makes_room():
    items = [BarItem(f"k{i}", f"n{i}") for i in range(MAX_BAR)]
    bar = with_recognized(items, recognize("https://example.com"))
    assert len(bar) == MAX_BAR and [b.key for b in bar[1:]] == ["k0", "k1", "k2", "k3"]
    assert bar[0] == BarItem("open_link", "Open link", kind="link")


def test_a_recognized_value_is_named_copy_and_shows_its_label():
    first = with_recognized([], recognize("12*2"))[0]
    assert (first.key, first.name, first.kind, first.text) == (
        "copy_value",
        "Copy 24",
        "math",
        "= 24",
    )


def test_nothing_recognized_keeps_the_bar():
    items = [BarItem("a", "A")]
    assert with_recognized(items, None) is items
