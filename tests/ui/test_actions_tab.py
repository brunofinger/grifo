import logging

import pytest
from PySide6.QtCore import Qt

from grifo.core.catalog import all_actions
from grifo.ui import theme
from grifo.ui.settings.actions_tab import (
    ADD_FAVORITE,
    NO_FAVORITES,
    REMOVE_FAVORITE,
    ActionsTab,
)


class Saved:
    """The favorites "on disk", with an optional write failure."""

    def __init__(self, favorites=()):
        self.favorites = list(favorites)
        self.writes = []
        self.fail = False

    def load(self):
        return list(self.favorites)

    def save(self, favorites):
        if self.fail:
            raise OSError("read-only disk")
        self.writes.append(list(favorites))
        self.favorites = list(favorites)


@pytest.fixture
def languages():
    return ["English"]


@pytest.fixture
def make(qtbot, languages):
    def _make(favorites=()):
        saved = Saved(favorites)
        tab = ActionsTab(lambda: all_actions(languages, []), saved.load, saved.save)
        qtbot.addWidget(tab)
        tab.show()
        return tab, saved

    return _make


def order(tab):
    """Keys of the visible rows, top to bottom."""
    rows = tab._rows
    widgets = (rows.itemAt(i).widget() for i in range(rows.count()))
    return [w.key for w in widgets if w is not None and hasattr(w, "key") and w.isVisible()]


def test_lists_every_action_with_icon_name_and_ai_tag(make, languages):
    tab, _ = make()
    actions = all_actions(languages, [])
    assert order(tab) == [a.key for a in actions]
    for action in actions:
        item = tab.items[action.key]
        assert not item.icon.pixmap.isNull()
        assert (item.tag is not None) == (action.kind.value == "ai")
    assert tab.items["ai_fix"].tag.text() == "AI" and tab.items["uppercase"].tag is None


def test_without_favorites_says_the_palette_shows_everything(make):
    tab, _ = make()
    assert tab.no_favorites.isVisible() and tab.no_favorites.text() == NO_FAVORITES
    assert not any(item.favorite for item in tab.items.values())
    assert not tab.items["ai_fix"].up.isVisible()


def test_favorites_come_first_in_order_with_filled_gold_stars(make):
    tab, _ = make(["uppercase", "ai_fix"])
    assert order(tab)[:2] == ["uppercase", "ai_fix"]
    assert not tab.no_favorites.isVisible()
    fav, other = tab.items["uppercase"], tab.items["ai_improve"]
    assert fav.favorite and not other.favorite
    assert fav.star.accessibleName() == REMOVE_FAVORITE
    assert other.star.accessibleName() == ADD_FAVORITE
    assert fav.up.isVisible() and fav.down.isVisible() and not other.up.isVisible()


def test_star_color_is_the_favorite_token(make):
    tab, _ = make(["ai_fix"])
    gold = theme.current().favorite.lower()

    def center(item):
        image = item.star.icon().pixmap(18, 18).toImage()
        return image.pixelColor(image.width() // 2, image.height() // 2)

    assert center(tab.items["ai_fix"]).name() == gold
    assert center(tab.items["ai_improve"]).alpha() == 0  # empty star: hollow middle


def test_clicking_a_star_toggles_and_saves_at_once(make, qtbot):
    tab, saved = make()
    qtbot.mouseClick(tab.items["ai_summarize"].star, Qt.MouseButton.LeftButton)
    assert saved.favorites == ["ai_summarize"] and tab.favorites() == ["ai_summarize"]
    assert order(tab)[0] == "ai_summarize" and tab.items["ai_summarize"].favorite
    qtbot.mouseClick(tab.items["ai_summarize"].star, Qt.MouseButton.LeftButton)
    assert saved.favorites == [] and tab.no_favorites.isVisible()


def test_space_on_a_focused_star_toggles_it(make, qtbot):
    tab, saved = make()
    star = tab.items["ai_fix"].star
    star.setFocus()
    qtbot.keyClick(star, Qt.Key.Key_Space)
    assert saved.favorites == ["ai_fix"]
    assert tab.focusWidget() is star  # the row is reused, so the focus stays on the star


def test_arrows_reorder_favorites_and_save(make, qtbot):
    tab, saved = make(["ai_fix", "ai_summarize", "uppercase"])
    qtbot.mouseClick(tab.items["uppercase"].up, Qt.MouseButton.LeftButton)
    assert saved.favorites == ["ai_fix", "uppercase", "ai_summarize"]
    qtbot.mouseClick(tab.items["ai_fix"].down, Qt.MouseButton.LeftButton)
    assert saved.favorites == ["uppercase", "ai_fix", "ai_summarize"]
    assert order(tab)[:3] == ["uppercase", "ai_fix", "ai_summarize"]


def test_first_up_and_last_down_are_disabled_and_do_nothing(make):
    tab, saved = make(["ai_fix", "uppercase"])
    first, last = tab.items["ai_fix"], tab.items["uppercase"]
    assert not first.up.isEnabled() and first.down.isEnabled()
    assert last.up.isEnabled() and not last.down.isEnabled()
    tab.move("ai_fix", -1)
    tab.move("uppercase", 1)
    assert saved.writes == [] and saved.favorites == ["ai_fix", "uppercase"]


def test_refresh_picks_up_new_languages_and_outside_favorite_changes(make, languages):
    tab, saved = make()
    languages.append("French")
    saved.favorites = ["ai_translate:French"]
    tab.refresh()
    assert "ai_translate:French" in tab.items
    assert order(tab)[0] == "ai_translate:French"


def test_removed_actions_lose_their_rows_and_unknown_favorites_are_not_shown(
    make, languages, qtbot
):
    languages.append("French")
    tab, saved = make(["ai_translate:French", "gone"])
    gone = tab.items["ai_translate:French"]
    languages.remove("French")
    tab.refresh()
    assert "ai_translate:French" not in tab.items and not gone.isVisible()
    assert "gone" not in order(tab) and tab.no_favorites.isVisible()


def test_failed_write_is_logged_and_shows_what_is_saved(make, qtbot, caplog):
    tab, saved = make(["ai_fix"])
    saved.fail = True
    with caplog.at_level(logging.ERROR):
        qtbot.mouseClick(tab.items["uppercase"].star, Qt.MouseButton.LeftButton)
    assert tab.favorites() == ["ai_fix"] and not tab.items["uppercase"].favorite
    assert "Could not save the favorites: OSError" in caplog.text
    assert "read-only" not in caplog.text


def test_all_favorites_hide_the_other_actions_heading(qtbot):
    actions = all_actions([], [])
    saved = Saved([a.key for a in actions])
    tab = ActionsTab(lambda: actions, saved.load, saved.save)
    qtbot.addWidget(tab)
    tab.show()
    assert not tab.others_title.isVisible() and not tab.no_favorites.isVisible()
