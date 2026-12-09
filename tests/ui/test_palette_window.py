import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QLabel

from grifo.core.actions import Action, Kind, default_actions
from grifo.services.palette_service import CHATGPT_FOOTER
from grifo.ui.palette.window import (
    HEIGHT,
    NO_TEXT,
    WIDTH,
    ActionRow,
    PaletteWindow,
    place_within,
    strip_text,
)

ACTIONS = default_actions(["English", "Spanish"])


class Calls:
    def __init__(self):
        self.run, self.copy, self.replace, self.urls, self.settings = [], [], [], [], 0


@pytest.fixture
def calls():
    return Calls()


@pytest.fixture
def make(qtbot, calls):
    def _make(text="some text", actions=ACTIONS, footer_text=""):
        w = PaletteWindow(
            actions=actions,
            text=text,
            run=lambda key, t: calls.run.append((key, t)),
            copy=calls.copy.append,
            replace=calls.replace.append,
            open_url=calls.urls.append,
            open_settings=lambda: setattr(calls, "settings", calls.settings + 1),
            footer_text=footer_text,
        )
        qtbot.addWidget(w)
        w.show()
        return w

    return _make


def test_search_field_and_all_actions(make):
    w = make()
    assert w.search.placeholderText() == "Search actions…"
    assert w.visible_keys() == [a.key for a in ACTIONS]
    assert w.list.currentRow() == 0


def test_window_shape(make):
    w = make()
    flags = w.windowFlags()
    assert flags & Qt.WindowType.FramelessWindowHint
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert flags & Qt.WindowType.Tool
    assert (w.width(), w.height()) == (WIDTH, HEIGHT)


def test_strip_with_80_characters(make):
    text = "a" * 80
    w = make(text=text)
    assert w.strip.text() == "a" * 60 + "…  · 80 characters"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("x", "x  · 1 character"),
        ("line one\nline  two", "line one line two  · 18 characters"),
        ("a" * 60, "a" * 60 + "  · 60 characters"),
        ("   ", NO_TEXT),
        ("", NO_TEXT),
    ],
)
def test_strip_text(text, expected):
    assert strip_text(text) == expected


def test_typing_filters_and_shows_empty_state(make, qtbot):
    w = make()
    qtbot.keyClicks(w.search, "xyz")
    assert w.visible_keys() == []
    assert w.empty.isVisible() and not w.list.isVisible()
    assert w.empty.text() == "No actions found for “xyz”"
    w.search.clear()
    assert w.list.isVisible() and not w.empty.isVisible()
    assert len(w.visible_keys()) == len(ACTIONS)


def test_search_keeps_first_match_selected(make, qtbot):
    w = make()
    qtbot.keyClicks(w.search, "upper")
    assert w.visible_keys() == ["uppercase"]
    assert w.list.currentRow() == 0


def test_down_and_enter_run_the_second_action(make, qtbot, calls):
    w = make(text="hello")
    qtbot.keyClick(w.search, Qt.Key.Key_Down)
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    assert calls.run == [(ACTIONS[1].key, "hello")]


def test_arrows_stop_at_the_ends(make, qtbot):
    w = make()
    qtbot.keyClick(w.search, Qt.Key.Key_Up)
    assert w.list.currentRow() == 0
    for _ in range(len(ACTIONS) + 3):
        qtbot.keyClick(w.search, Qt.Key.Key_Down)
    assert w.list.currentRow() == len(ACTIONS) - 1


def test_keypad_enter_runs(make, qtbot, calls):
    w = make(text="hello")
    qtbot.keyClick(w.search, Qt.Key.Key_Enter)
    assert calls.run == [(ACTIONS[0].key, "hello")]


def test_enter_with_no_matches_does_nothing(make, qtbot, calls):
    w = make()
    qtbot.keyClicks(w.search, "xyz")
    qtbot.keyClick(w.search, Qt.Key.Key_Down)
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    assert calls.run == []


def test_double_click_runs(make, qtbot, calls):
    w = make(text="hello")
    item = w.list.item(2)
    w.list.itemDoubleClicked.emit(item)
    assert calls.run == [(ACTIONS[2].key, "hello")]


def test_activated_item_runs(make, calls):
    w = make(text="hello")
    w.list.itemActivated.emit(w.list.item(3))
    assert calls.run == [(ACTIONS[3].key, "hello")]


def test_ai_tag_only_on_ai_actions(make):
    w = make()
    for i in range(w.list.count()):
        row = w.list.itemWidget(w.list.item(i))
        assert isinstance(row, ActionRow)
        is_ai = ACTIONS[i].kind == Kind.AI
        assert (row.tag is not None) == is_ai
        if is_ai:
            assert row.tag.text() == "AI"


def test_row_shows_name_and_description():
    row = ActionRow(Action("k", "Name", "Desc", Kind.LOCAL))
    assert row.tag is None
    texts = [lbl.text() for lbl in row.findChildren(QLabel)]
    assert texts == ["Name", "Desc"]


def test_no_text_shows_message_and_enter_does_not_run(make, qtbot, calls):
    w = make(text="  ")
    assert w.strip.text().startswith("No text selected — ")
    assert not w.has_text
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    w.list.itemDoubleClicked.emit(w.list.item(0))
    assert calls.run == []


def test_chatgpt_footer_with_usage_link(make, qtbot, calls):
    w = make(footer_text=CHATGPT_FOOTER)
    assert w.footer.isVisible() and "Using ChatGPT plan" in w.footer.text()
    assert w.usage_button.isVisible() and w.usage_button.text() == "Manage usage"
    qtbot.mouseClick(w.usage_button, Qt.MouseButton.LeftButton)
    assert calls.urls == ["https://chatgpt.com/settings/usage"]


def test_compatible_footer_has_no_link(make):
    w = make(footer_text="AI: llama3")
    assert w.footer.text() == "AI: llama3"
    assert w.footer.isVisible() and not w.usage_button.isVisible()


def test_no_footer(make):
    w = make(footer_text="")
    assert not w.footer.isVisible() and not w.usage_button.isVisible()


def test_esc_closes(make, qtbot):
    w = make()
    qtbot.keyClick(w.search, Qt.Key.Key_Escape)
    assert not w.isVisible()


def test_esc_closes_when_focus_is_elsewhere(make, qtbot):
    w = make()
    qtbot.keyClick(w, Qt.Key.Key_Escape)
    assert not w.isVisible()


def test_other_keys_reach_the_window(make, qtbot):
    w = make()
    qtbot.keyClick(w, Qt.Key.Key_A)
    assert w.isVisible()


def test_closes_when_it_loses_focus(make):
    w = make()
    QApplication.sendEvent(w, QEvent(QEvent.Type.WindowDeactivate))
    assert not w.isVisible()


def test_show_near_cursor(make, monkeypatch):
    w = make()
    w.hide()
    monkeypatch.setattr("grifo.ui.palette.window.QCursor.pos", lambda: QPoint(10, 10))
    w.show_near_cursor()
    area = QGuiApplication.primaryScreen().availableGeometry()
    assert w.isVisible()
    assert w.pos() == place_within(QPoint(10, 10), w.size(), area)
    assert w.focusWidget() is w.search


AREA = QRect(0, 0, 1920, 1080)
SIZE = QSize(560, 440)


@pytest.mark.parametrize(
    ("anchor", "expected"),
    [
        (QPoint(100, 100), QPoint(112, 112)),  # below and right of the cursor
        (QPoint(1900, 100), QPoint(1900 - 560 - 12, 112)),  # flips left at the right edge
        (QPoint(100, 1000), QPoint(112, 1000 - 440 - 12)),  # flips up at the bottom
        (QPoint(300, 300), QPoint(312, 312)),
    ],
)
def test_place_within(anchor, expected):
    assert place_within(anchor, SIZE, AREA) == expected


def test_place_within_clamps_to_small_area():
    area = QRect(100, 50, 600, 500)
    pos = place_within(QPoint(120, 60), SIZE, area)
    assert area.contains(QRect(pos, SIZE))


def test_selected_row_is_marked(make, qtbot):
    w = make()
    rows = [w.list.itemWidget(w.list.item(i)) for i in range(2)]
    assert rows[0].property("selected") is True
    qtbot.keyClick(w.search, Qt.Key.Key_Down)
    assert rows[0].property("selected") is False and rows[1].property("selected") is True
