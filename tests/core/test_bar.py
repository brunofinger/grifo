from grifo.core.actions import ASK_KEY, COPY_KEY, Action, Kind
from grifo.core.bar import MAX_BAR, BarItem, bar_items, default_bar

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
