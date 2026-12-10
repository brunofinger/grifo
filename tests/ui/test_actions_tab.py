import logging

import pytest
from PySide6.QtCore import QPoint, Qt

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
    assert not tab.items["ai_fix"].grip.isVisible()


def test_favorites_come_first_in_order_with_filled_gold_stars(make):
    tab, _ = make(["uppercase", "ai_fix"])
    assert order(tab)[:2] == ["uppercase", "ai_fix"]
    assert not tab.no_favorites.isVisible()
    fav, other = tab.items["uppercase"], tab.items["ai_improve"]
    assert fav.favorite and not other.favorite
    assert fav.star.accessibleName() == REMOVE_FAVORITE
    assert other.star.accessibleName() == ADD_FAVORITE
    assert fav.grip.isVisible() and not other.grip.isVisible()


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


def drag(qtbot, tab, key, to_key, below=True):
    """Press on a favorite, drag it past another row and release."""
    item, target = tab.items[key], tab.items[to_key]
    start = QPoint(item.width() // 2, item.height() // 2)
    offset = target.height() // 2 + 2 if below else -(target.height() // 2 + 2)
    end_in_body = target.geometry().center() + QPoint(0, offset)
    qtbot.mousePress(item, Qt.MouseButton.LeftButton, pos=start)
    for step in (0.25, 0.5, 0.75, 1.0):
        here = item.mapFrom(tab.body, item.mapTo(tab.body, start) * (1 - step) + end_in_body * step)
        qtbot.mouseMove(item, here)
    qtbot.mouseRelease(item, Qt.MouseButton.LeftButton, pos=item.mapFrom(tab.body, end_in_body))


def test_dragging_a_favorite_down_reorders_and_saves(make, qtbot):
    tab, saved = make(["ai_fix", "ai_summarize", "uppercase"])
    drag(qtbot, tab, "ai_fix", "uppercase")
    assert saved.favorites == ["ai_summarize", "uppercase", "ai_fix"]
    assert order(tab)[:3] == ["ai_summarize", "uppercase", "ai_fix"]
    assert saved.writes == [saved.favorites]  # saved once, on release
    assert not tab.items["ai_fix"].property("dragging")


def test_dragging_a_favorite_up_reorders_and_saves(make, qtbot):
    tab, saved = make(["ai_fix", "ai_summarize", "uppercase"])
    drag(qtbot, tab, "uppercase", "ai_fix", below=False)
    assert saved.favorites == ["uppercase", "ai_fix", "ai_summarize"]


def test_rows_move_while_dragging_and_save_only_on_release(make, qtbot):
    tab, saved = make(["ai_fix", "ai_summarize"])
    item, other = tab.items["ai_fix"], tab.items["ai_summarize"]
    qtbot.mousePress(item, Qt.MouseButton.LeftButton, pos=QPoint(40, 5))
    qtbot.mouseMove(item, QPoint(40, item.height() + other.height()))
    assert order(tab)[:2] == ["ai_summarize", "ai_fix"] and item.property("dragging")
    assert saved.writes == []
    qtbot.mouseRelease(item, Qt.MouseButton.LeftButton)
    assert saved.writes == [["ai_summarize", "ai_fix"]]


def test_a_click_or_tiny_move_is_not_a_drag(make, qtbot):
    tab, saved = make(["ai_fix", "ai_summarize"])
    item = tab.items["ai_fix"]
    qtbot.mousePress(item, Qt.MouseButton.LeftButton, pos=QPoint(40, 10))
    qtbot.mouseMove(item, QPoint(40, 11))
    qtbot.mouseRelease(item, Qt.MouseButton.LeftButton, pos=QPoint(40, 11))
    assert saved.writes == [] and order(tab)[:2] == ["ai_fix", "ai_summarize"]


def test_dropping_where_it_started_saves_nothing(make, qtbot):
    tab, saved = make(["ai_fix", "ai_summarize"])
    item = tab.items["ai_fix"]
    qtbot.mousePress(item, Qt.MouseButton.LeftButton, pos=QPoint(40, 10))
    qtbot.mouseMove(item, QPoint(40, -30))  # above the first row: still first
    qtbot.mouseRelease(item, Qt.MouseButton.LeftButton)
    assert saved.writes == []


def test_only_favorites_drag_and_show_the_grip(make, qtbot):
    tab, saved = make(["ai_fix"])
    assert tab.items["ai_fix"].grip.isVisible() and not tab.items["uppercase"].grip.isVisible()
    assert tab.items["ai_fix"].cursor().shape() == Qt.CursorShape.OpenHandCursor
    item = tab.items["uppercase"]
    qtbot.mousePress(item, Qt.MouseButton.LeftButton, pos=QPoint(40, 10))
    qtbot.mouseMove(item, QPoint(40, -200))
    qtbot.mouseRelease(item, Qt.MouseButton.LeftButton)
    assert saved.writes == [] and order(tab)[0] == "ai_fix"


def test_right_button_does_not_drag(make, qtbot):
    tab, saved = make(["ai_fix", "ai_summarize"])
    item = tab.items["ai_fix"]
    qtbot.mousePress(item, Qt.MouseButton.RightButton, pos=QPoint(40, 10))
    tab.drag_to(500)
    tab.release()
    assert saved.writes == []


def test_alt_arrows_on_a_focused_star_move_the_favorite(make, qtbot):
    tab, saved = make(["ai_fix", "ai_summarize", "uppercase"])
    star = tab.items["uppercase"].star
    star.setFocus()
    qtbot.keyClick(star, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    assert saved.favorites == ["ai_fix", "uppercase", "ai_summarize"]
    assert tab.focusWidget() is star
    qtbot.keyClick(star, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    assert saved.favorites == ["ai_fix", "ai_summarize", "uppercase"]
    qtbot.keyClick(star, Qt.Key.Key_Up)  # no Alt: not a move
    qtbot.keyClick(tab.items["ai_improve"].star, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    assert saved.favorites == ["ai_fix", "ai_summarize", "uppercase"]


def test_moves_past_either_end_do_nothing(make):
    tab, saved = make(["ai_fix", "uppercase"])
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
