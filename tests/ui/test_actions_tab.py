import logging
import re

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer

from grifo.core.catalog import all_actions
from grifo.ui import theme
from grifo.ui.settings.actions_tab import (
    ADD_FAVORITE,
    NO_FAVORITES,
    REMOVE_FAVORITE,
    ActionsTab,
)
from grifo.ui.settings.options_dialog import ActionOptions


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


def test_lists_every_action_with_icon_and_name(make, languages):
    tab, _ = make()
    actions = all_actions(languages, [])
    assert order(tab) == [a.key for a in actions]
    for action in actions:
        item = tab.items[action.key]
        assert not item.icon.pixmap.isNull()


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
    assert tab.items["ai_fix"].grip.cursor().shape() == Qt.CursorShape.OpenHandCursor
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


# --- custom actions ----------------------------------------------------------------------

from grifo.adapters.storage import config  # noqa: E402
from grifo.adapters.storage.config import Settings  # noqa: E402
from grifo.adapters.storage.vault import PlainCipher, SecretStore  # noqa: E402
from grifo.core.actions import CustomAction, Kind  # noqa: E402
from grifo.services.settings_service import SettingsService  # noqa: E402
from grifo.ui.settings.action_dialog import ActionFields  # noqa: E402


class Asked:
    """Scripted answers for the dialog and the delete question, and what was asked."""

    def __init__(self):
        self.fields = None
        self.confirm = True
        self.dialogs, self.questions = [], []

    def ask_fields(self, action, parent, link=False):
        self.dialogs.append("link" if link else action)
        return self.fields

    def confirm_delete(self, question, parent):
        self.questions.append(question)
        return self.confirm


@pytest.fixture
def custom(qtbot, tmp_path):
    path = tmp_path / "settings.json"
    config.save(Settings(languages=["English"], url_actions_added=True), path)
    service = SettingsService(
        SecretStore(tmp_path / "vault", PlainCipher()), None, path, environ={}
    )
    asked = Asked()
    tab = ActionsTab(
        lambda: all_actions(["English"], service.settings.custom_actions),
        lambda: service.settings.favorites,
        service.set_favorites,
        custom=service,
        ask_fields=asked.ask_fields,
        confirm_delete=asked.confirm_delete,
    )
    qtbot.addWidget(tab)
    tab.show()
    return tab, service, asked, path


def add(tab, asked, name="Bullets", instructions="Make bullets", icon="list-details"):
    asked.fields = ActionFields(name, "As a list", instructions, icon)
    tab.new_action()
    return next(k for k, item in tab.items.items() if item.action.name == name)


def test_new_action_adds_a_row_saved_at_once(custom, qtbot):
    tab, service, asked, path = custom
    assert tab.new_button.isVisible()
    qtbot.mouseClick(tab.new_button, Qt.MouseButton.LeftButton)  # cancelled: no answer
    assert asked.dialogs == [None] and not service.custom_actions()
    key = add(tab, asked)
    assert re.fullmatch(r"custom:[0-9a-f]{8}", key)
    item = tab.items[key]
    assert item.isVisible()
    assert item.edit_button.isVisible() and item.delete_button.isVisible()
    assert config.load(path).custom_actions == [
        CustomAction(key, "Bullets", "As a list", "Make bullets", "list-details")
    ]


def test_built_in_rows_have_no_edit_or_delete(custom):
    tab, *_ = custom
    assert tab.items["ai_fix"].edit_button is None and tab.items["uppercase"].delete_button is None


def test_without_a_store_there_is_no_new_action_button(make):
    tab, _ = make()
    assert not tab.new_button.isVisible()


def test_edit_opens_the_action_and_keeps_its_id(custom, qtbot):
    tab, service, asked, path = custom
    key = add(tab, asked)
    old_row = tab.items[key]
    asked.fields = ActionFields("Bullet list", "", "Make a bullet list", "wand")
    qtbot.mouseClick(old_row.edit_button, Qt.MouseButton.LeftButton)
    assert asked.dialogs[-1] == CustomAction(
        key, "Bullets", "As a list", "Make bullets", "list-details"
    )
    saved = config.load(path).custom_actions
    assert [(a.id, a.name, a.instructions, a.icon) for a in saved] == [
        (key, "Bullet list", "Make a bullet list", "wand")
    ]
    assert tab.items[key] is not old_row and tab.items[key].action.name == "Bullet list"
    assert not old_row.isVisible()


def test_cancelled_edit_changes_nothing(custom):
    tab, service, asked, path = custom
    key = add(tab, asked)
    asked.fields = None
    tab.edit_action(key)
    assert config.load(path).custom_actions[0].name == "Bullets"


def test_edit_of_an_action_deleted_meanwhile_just_refreshes(custom):
    tab, service, asked, _ = custom
    key = add(tab, asked)
    service.delete_custom_action(key)
    tab.edit_action(key)
    assert asked.dialogs == [None] and key not in tab.items


def test_delete_asks_and_removes_the_row_and_its_star(custom, qtbot):
    tab, service, asked, path = custom
    key = add(tab, asked)
    tab.toggle(key)
    asked.confirm = False
    qtbot.mouseClick(tab.items[key].delete_button, Qt.MouseButton.LeftButton)
    assert asked.questions == ["Delete “Bullets”?"] and key in tab.items
    asked.confirm = True
    qtbot.mouseClick(tab.items[key].delete_button, Qt.MouseButton.LeftButton)
    on_disk = config.load(path)
    assert on_disk.custom_actions == [] and on_disk.favorites == []
    assert key not in tab.items and tab.no_favorites.isVisible()


def test_a_rejected_change_shows_why_and_a_good_one_clears_it(custom):
    tab, service, asked, _ = custom
    asked.fields = ActionFields("  ", "", "Make bullets", "wand")
    tab.new_action()
    assert tab.error.isVisible() and not service.custom_actions()
    assert tab.error.text() == "A custom action needs a name and an instruction."
    add(tab, asked)
    assert not tab.error.isVisible()


def test_a_failed_write_shows_could_not_save(custom, monkeypatch):
    tab, service, asked, _ = custom

    def fail(*args):
        raise OSError("read-only disk")

    monkeypatch.setattr(service, "add_custom_action", fail)
    asked.fields = ActionFields("Bullets", "", "Make bullets", "wand")
    tab.new_action()
    assert tab.error.text() == "Could not save: read-only disk"


def test_default_delete_question_is_a_message_box(qtbot):
    from PySide6.QtWidgets import QApplication, QMessageBox

    def answer(button_text):
        def press():
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, QMessageBox) and widget.isVisible():
                    assert widget.text() == "Delete “Bullets”?"
                    for button in widget.buttons():
                        if button.text().replace("&", "") == button_text:
                            button.click()

        QTimer.singleShot(0, press)

    answer("Delete")
    assert ActionsTab._confirm_with_dialog("Delete “Bullets”?", None) is True
    answer("Cancel")
    assert ActionsTab._confirm_with_dialog("Delete “Bullets”?", None) is False


# --- action shortcuts --------------------------------------------------------------------

from grifo.core.shortcuts import ActionHotkey  # noqa: E402
from grifo.ui.settings.actions_tab import CLICK_HELP  # noqa: E402


class Rules:
    @staticmethod
    def valid_hotkey(text):
        return SettingsService.valid_hotkey(text)


@pytest.fixture
def shortcuts(qtbot):
    answers, changes = [], []

    def ask(name, current, valid, parent, **kwargs):
        answers.append((name, current.hotkey))
        answer = answers_queue.pop(0)
        if answer is None:
            return None
        return ActionOptions(answer if answer.hotkey else None, "")

    answers_queue = []
    tab = ActionsTab(
        lambda: all_actions(["English"], []),
        lambda: [],
        lambda favorites: None,
        shortcuts=Rules(),
        hotkeys={"ai_fix": ActionHotkey("shift+ctrl+k"), "gone": ActionHotkey("alt+g")},
        on_hotkeys_changed=lambda: changes.append(1),
        ask_options=ask,
    )
    qtbot.addWidget(tab)
    tab.show()
    return tab, answers, answers_queue, changes


def test_rows_are_clickable_and_say_so(shortcuts):
    tab, *_ = shortcuts
    item = tab.items["uppercase"]
    assert item.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert item.property("clickable") is True and item.toolTip().startswith("Click for options")
    assert tab.help.isVisible() and tab.help.text() == CLICK_HELP
    assert tab.hotkeys() == {"ai_fix": ActionHotkey("shift+ctrl+k")}  # "gone" is not listed


def test_setting_a_shortcut_keeps_it_in_the_draft_and_tells_the_window(shortcuts, qtbot):
    tab, answers, queue, changes = shortcuts
    queue.append(ActionHotkey("alt+u", "replace"))
    qtbot.mouseClick(tab.items["uppercase"], Qt.MouseButton.LeftButton, pos=QPoint(60, 10))
    assert answers == [("Uppercase", None)]
    assert tab.hotkeys()["uppercase"] == ActionHotkey("alt+u", "replace")
    assert changes == [1]


def test_removing_and_cancelling(shortcuts):
    tab, answers, queue, changes = shortcuts
    queue.append(None)  # cancel
    tab.edit_options("ai_fix")
    assert answers == [("Fix text", ActionHotkey("shift+ctrl+k"))] and changes == []
    queue.append(ActionHotkey(""))  # removed
    tab.edit_options("ai_fix")
    assert "ai_fix" not in tab.hotkeys() and changes == [1]


def test_problems_show_under_their_rows(shortcuts):
    tab, *_ = shortcuts
    tab.show_problems({"ai_fix": "Already used by the palette"})
    assert tab.items["ai_fix"].problem.isVisible()
    assert tab.items["ai_fix"].problem.text() == "Already used by the palette"
    assert not tab.items["uppercase"].problem.isVisible()
    tab.show_problems({})
    assert not tab.items["ai_fix"].problem.isVisible()


def test_without_rules_rows_have_no_shortcut(make):
    tab, _ = make()
    item = tab.items["ai_fix"]
    assert item.property("clickable") is False and not tab.help.isVisible()
    assert item.cursor().shape() != Qt.CursorShape.PointingHandCursor
    tab.show_problems({"ai_fix": "x"})  # nothing to show it on
    assert not tab.items["ai_fix"].problem.isVisible()


def make_models_tab(qtbot, answers, provider="chatgpt", seen=None):
    def ask(name, current, valid, parent, **kwargs):
        if seen is not None:
            seen.append((current.model, kwargs))
        return answers.pop(0)

    tab = ActionsTab(
        lambda: all_actions(["English"], []),
        lambda: [],
        lambda favorites: None,
        shortcuts=Rules(),
        ask_options=ask,
        models={"ai_fix": {"chatgpt": "gpt-6-luna", "compatible": "llama"}, "gone": {"x": "y"}},
        provider=lambda: provider,
        list_models=lambda: [("gpt-6-luna", "Luna")],
    )
    qtbot.addWidget(tab)
    tab.show()
    return tab


def test_rows_show_the_model_of_the_current_provider(qtbot):
    tab = make_models_tab(qtbot, [])
    assert tab.items["ai_fix"].model_label.text() == "gpt-6-luna"
    assert tab.items["ai_fix"].model_label.isVisible()
    assert not tab.items["uppercase"].model_label.isVisible()
    assert "gone" not in tab.action_models()


def test_options_store_the_model_per_provider(qtbot):
    seen = []
    tab = make_models_tab(qtbot, [ActionOptions(None, "gpt-6.1-terra")], seen=seen)
    tab.edit_options("ai_fix")
    assert seen[0][0] == "gpt-6-luna" and seen[0][1]["uses_ai"] is True
    assert tab.action_models()["ai_fix"] == {"chatgpt": "gpt-6.1-terra", "compatible": "llama"}
    assert tab.items["ai_fix"].model_label.text() == "gpt-6.1-terra"


def test_clearing_the_model_keeps_the_other_provider(qtbot):
    tab = make_models_tab(qtbot, [ActionOptions(None, "")])
    tab.edit_options("ai_fix")
    assert tab.action_models()["ai_fix"] == {"compatible": "llama"}
    assert not tab.items["ai_fix"].model_label.isVisible()


def test_clearing_the_last_model_drops_the_action(qtbot):
    tab = make_models_tab(qtbot, [ActionOptions(None, ""), ActionOptions(None, "")])
    tab.edit_options("ai_fix")  # clears chatgpt, compatible is left
    tab._provider = lambda: "compatible"
    tab.edit_options("ai_fix")  # clears compatible: nothing is left
    assert "ai_fix" not in tab.action_models()


def test_loaded_models_are_reused_by_the_next_dialog(qtbot):
    seen = []
    tab = make_models_tab(qtbot, [ActionOptions(None, "x"), ActionOptions(None, "x")], seen=seen)
    tab.edit_options("ai_fix")
    assert seen[0][1]["models"] is None
    seen[0][1]["on_models"]([("gpt-6-luna", "Luna")])
    tab.edit_options("ai_fix")
    assert seen[1][1]["models"] == [("gpt-6-luna", "Luna")]


def test_enter_or_space_on_a_focused_row_opens_the_options(qtbot):
    seen = []
    tab = make_models_tab(qtbot, [None, None], seen=seen)
    item = tab.items["ai_fix"]
    assert item.focusPolicy() == Qt.FocusPolicy.TabFocus
    qtbot.keyClick(item, Qt.Key.Key_Return)
    qtbot.keyClick(item, Qt.Key.Key_Space)
    qtbot.keyClick(item, Qt.Key.Key_A)  # other keys do nothing
    assert len(seen) == 2


def test_a_click_on_a_favorite_opens_the_options_but_a_drag_does_not(qtbot):
    seen = []
    tab = make_models_tab(qtbot, [None], seen=seen)
    tab._favorites = ["ai_fix", "uppercase"]
    tab._lay_out()
    item = tab.items["ai_fix"]
    item.set_favorite(True)
    tab.items["uppercase"].set_favorite(True)
    qtbot.mouseClick(item, Qt.MouseButton.LeftButton, pos=QPoint(60, 10))
    assert len(seen) == 1
    qtbot.mousePress(item, Qt.MouseButton.LeftButton, pos=QPoint(60, 10))
    qtbot.mouseMove(item, QPoint(60, 200))
    qtbot.mouseRelease(item, Qt.MouseButton.LeftButton, pos=QPoint(60, 200))
    assert len(seen) == 1 and item.cursor().shape() == Qt.CursorShape.PointingHandCursor


def test_a_release_outside_the_row_or_a_right_click_does_nothing(qtbot):
    seen = []
    tab = make_models_tab(qtbot, [], seen=seen)
    item = tab.items["uppercase"]
    qtbot.mousePress(item, Qt.MouseButton.LeftButton, pos=QPoint(60, 10))
    qtbot.mouseRelease(item, Qt.MouseButton.LeftButton, pos=QPoint(60, 500))
    qtbot.mouseClick(item, Qt.MouseButton.RightButton, pos=QPoint(60, 10))
    assert seen == []


def make_bar_tab(qtbot, answers, bar, seen=None, changed=None):
    def ask(name, current, valid, parent, **kwargs):
        if seen is not None:
            seen.append((current.in_bar, kwargs["bar_full"]))
        return answers.pop(0)

    tab = ActionsTab(
        lambda: all_actions(["English"], []),
        lambda: [],
        lambda favorites: None,
        shortcuts=Rules(),
        ask_options=ask,
        bar=bar,
        on_bar_changed=(lambda: changed.append(1)) if changed is not None else None,
    )
    qtbot.addWidget(tab)
    return tab


def test_options_put_an_action_in_the_bar_and_take_it_out(qtbot):
    seen, changed = [], []
    answers = [ActionOptions(in_bar=True), ActionOptions(in_bar=False)]
    tab = make_bar_tab(qtbot, answers, ["ai_fix"], seen, changed)
    tab.edit_options("uppercase")
    assert tab.bar_actions() == ["ai_fix", "uppercase"] and changed == [1]
    tab.edit_options("ai_fix")
    assert tab.bar_actions() == ["uppercase"]
    assert seen == [(False, False), (True, False)]


def test_options_say_when_the_bar_is_full(qtbot):
    seen = []
    bar = ["ai_fix", "uppercase", "lowercase", "ai_ask", "copy_text"]
    tab = make_bar_tab(qtbot, [None], bar, seen)
    tab.edit_options("ai_summarize")
    assert seen == [(False, True)] and tab.bar_actions() == bar


def test_the_bar_keeps_ask_and_copy_but_drops_actions_that_are_gone(qtbot):
    tab = make_bar_tab(qtbot, [], ["gone", "ai_ask", "ai_fix", "copy_text"])
    assert tab.bar_actions() == ["ai_ask", "ai_fix", "copy_text"]
    tab.toggle_bar("ai_ask")
    assert tab.bar_actions() == ["ai_fix", "copy_text"]


def test_a_tab_without_a_bar_starts_empty(qtbot):
    tab = make_bar_tab(qtbot, [], None)
    assert tab.bar_actions() == []


def test_new_link_adds_a_link_action_that_opens_in_the_browser(custom, qtbot):
    tab, service, asked, path = custom
    assert tab.new_link_button.isVisible()
    url = "https://www.youtube.com/results?search_query={text}"
    asked.fields = ActionFields("YouTube", "", "", "player-play", url)
    qtbot.mouseClick(tab.new_link_button, Qt.MouseButton.LeftButton)
    assert asked.dialogs == ["link"]
    (saved,) = config.load(path).custom_actions
    assert (saved.name, saved.url, saved.instructions) == ("YouTube", url, "")
    assert tab.items[saved.id].action.kind == Kind.OPEN_URL
    asked.fields = ActionFields("YT", "", "", "player-play", url)
    qtbot.mouseClick(tab.items[saved.id].edit_button, Qt.MouseButton.LeftButton)
    assert asked.dialogs[-1] == saved  # the dialog opens it as a link (it has a url)
    assert config.load(path).custom_actions[0].name == "YT"


def test_a_link_without_text_is_refused_with_the_reason(custom, qtbot):
    tab, service, asked, path = custom
    asked.fields = ActionFields("YouTube", "", "", "player-play", "https://y.com/?q=")
    tab.new_link()
    assert tab.error.isVisible()
    assert tab.error.text() == "The link needs {text} where the text goes"
    assert service.custom_actions() == []
    asked.fields = None
    tab.new_link()  # cancelled: nothing happens
    assert service.custom_actions() == []
