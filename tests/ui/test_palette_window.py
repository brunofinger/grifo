import threading
import types

import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from grifo.core.actions import (
    ASK_KEY,
    COPY_KEY,
    DEFAULT_URL_ACTIONS,
    LAST_KEY,
    Action,
    ActionError,
    Kind,
    LabeledText,
    MultiResult,
    OpenUrlResult,
    SpeakResult,
    TextResult,
    default_actions,
)
from grifo.core.request import Request
from grifo.core.screen import NO_TEXT_FOUND
from grifo.services.last_result import LastResult
from grifo.services.palette_service import CHATGPT_FOOTER
from grifo.services.speech import NO_VOICE, NOTHING_TO_READ, Speaker
from grifo.ui.palette import result_view
from grifo.ui.palette.result_view import CHANGE_HINT, CHANGING, UNDO_HINT
from grifo.ui.palette.window import (
    FAVORITES_HINT,
    GONE,
    HEIGHT,
    NO_TEXT,
    UNEXPECTED,
    WIDTH,
    ActionRow,
    PaletteWindow,
    place_within,
    strip_text,
)
from tests.voices import FakeEngine, State

ACTIONS = default_actions(["English", "Spanish"])


class Calls:
    def __init__(self):
        self.run, self.copy, self.replace, self.urls, self.settings = [], [], [], [], 0
        self.requests = []
        self.toggles, self.favorites = [], []
        self.outcome = TextResult("done")
        self.last = LastResult()
        self.gate = None  # a threading.Event that run waits on, if set

    def do_run(self, request):
        self.requests.append(request)
        self.run.append((request.key, request.text))
        if self.gate is not None:
            self.gate.wait(5)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


@pytest.fixture
def calls():
    return Calls()


@pytest.fixture
def make(qtbot, calls):
    def _make(
        text="some text",
        actions=ACTIONS,
        footer_text="",
        favorites=None,
        toggle=True,
        clipboard=None,
        from_screen=False,
        speaker=None,
    ):
        calls.favorites = list(favorites or [])

        def toggle_favorite(key):
            calls.toggles.append(key)
            if key in calls.favorites:
                calls.favorites.remove(key)
            else:
                calls.favorites.append(key)
            return list(calls.favorites)

        w = PaletteWindow(
            actions=actions,
            text=text,
            run=calls.do_run,
            copy=calls.copy.append,
            replace=lambda text, hide: (calls.replace.append(text), hide()),
            open_url=calls.urls.append,
            open_settings=lambda: setattr(calls, "settings", calls.settings + 1),
            footer_text=footer_text,
            favorites=list(calls.favorites),
            toggle_favorite=toggle_favorite if toggle else None,
            clipboard=clipboard,
            last_result=calls.last.get,
            remember=calls.last.remember,
            from_screen=from_screen,
            speaker=speaker,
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


def test_typing_filters_and_offers_ask_ai(make, qtbot):
    w = make()
    qtbot.keyClicks(w.search, "xyz")
    assert w.visible_keys() == [ASK_KEY]
    assert w.list.isVisible() and not w.empty.isVisible()
    w.search.clear()
    assert w.list.isVisible() and not w.empty.isVisible()
    assert len(w.visible_keys()) == len(ACTIONS)


def test_no_actions_at_all_shows_the_empty_state(make):
    w = make(actions=[])
    assert w.empty.isVisible() and not w.list.isVisible()


def test_search_keeps_first_match_selected(make, qtbot):
    w = make()
    qtbot.keyClicks(w.search, "upper")
    assert w.visible_keys() == ["uppercase", ASK_KEY]
    assert w.list.currentRow() == 0


def test_down_and_enter_run_the_second_action(make, qtbot, calls):
    w = make(text="hello")
    qtbot.keyClick(w.search, Qt.Key.Key_Down)
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: w.result_view is not None)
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
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert calls.run == [(ACTIONS[0].key, "hello")]


def test_enter_with_no_matches_runs_ask_ai(make, qtbot, calls):
    w = make()
    qtbot.keyClicks(w.search, "zzqx")
    assert w.visible_keys() == [ASK_KEY] and w.list.currentRow() == 0
    qtbot.keyClick(w.search, Qt.Key.Key_Down)  # stays on the only row
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert calls.requests == [Request(ASK_KEY, "some text", typed="zzqx")]


def test_double_click_runs(make, qtbot, calls):
    w = make(text="hello")
    item = w.list.item(2)
    w.list.itemDoubleClicked.emit(item)
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert calls.run == [(ACTIONS[2].key, "hello")]


def test_activated_item_runs(make, qtbot, calls):
    w = make(text="hello")
    w.list.itemActivated.emit(w.list.item(3))
    qtbot.waitUntil(lambda: w.result_view is not None)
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
    # Swap the module's QCursor, never patch the Qt class itself (unsafe with Shiboken).
    fake_cursor = types.SimpleNamespace(pos=lambda: QPoint(10, 10))
    monkeypatch.setattr("grifo.ui.palette.window.QCursor", fake_cursor)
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


# --- T11: running state and results --------------------------------------------------


def key_of(name):
    return next(a.key for a in ACTIONS if a.name == name)


def run_action(w, qtbot, name):
    w.search.setText(name)
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: not w.busy)


def button_texts(view):
    return [b.text() for b in view.buttons]


@pytest.mark.parametrize(("name", "label"), [("Fix text", "Thinking…"), ("Lowercase", "Running…")])
def test_running_state_and_second_enter_ignored(make, qtbot, calls, name, label):
    calls.gate = threading.Event()
    w = make(text="hello")
    w.search.setText(name)
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    row = w.list.itemWidget(w.list.currentItem())
    assert row.description.text() == label
    assert w.busy
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    w.list.itemDoubleClicked.emit(w.list.currentItem())
    calls.gate.set()
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert calls.run == [(key_of(name), "hello")]


def test_text_result_screen(make, qtbot, calls):
    calls.outcome = TextResult("AÇÃO RÁPIDA")
    w = make(text="ação rápida")
    run_action(w, qtbot, "Uppercase")
    view = w.result_view
    assert w.stack.currentWidget() is view
    assert view.title.text() == "Uppercase"
    assert view.text.toPlainText() == "AÇÃO RÁPIDA"
    assert view.text.isReadOnly()
    assert button_texts(view) == ["Copy", "Replace", "Back"]
    assert view.buttons[0].hasFocus() or w.focusWidget() is view.buttons[0]


def test_copy_shows_copied_then_resets(make, qtbot, calls, monkeypatch):
    monkeypatch.setattr(result_view, "COPIED_MS", 20)
    calls.outcome = TextResult("AÇÃO RÁPIDA")
    w = make()
    run_action(w, qtbot, "Uppercase")
    copy = w.result_view.buttons[0]
    qtbot.mouseClick(copy, Qt.MouseButton.LeftButton)
    assert calls.copy == ["AÇÃO RÁPIDA"]
    assert copy.text() == "Copied"
    qtbot.waitUntil(lambda: copy.text() == "Copy")
    assert w.isVisible()


def test_replace_button_calls_replace_and_closes(make, qtbot, calls):
    calls.outcome = TextResult("NEW")
    w = make()
    run_action(w, qtbot, "Uppercase")
    qtbot.mouseClick(w.result_view.buttons[1], Qt.MouseButton.LeftButton)
    assert calls.replace == ["NEW"]
    assert not w.isVisible()


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_ctrl_enter_replaces(make, qtbot, calls, key):
    calls.outcome = TextResult("NEW")
    w = make()
    w.activateWindow()
    run_action(w, qtbot, "Uppercase")
    qtbot.keyClick(w.result_view.text, key, Qt.KeyboardModifier.ControlModifier)
    assert calls.replace == ["NEW"]


def test_replace_failure_shows_the_error(make, qtbot, calls):
    calls.outcome = TextResult("NEW")
    w = make()

    def failing(text, hide):
        hide()
        raise ActionError("Replace is only available on Windows")

    w._replace = failing
    run_action(w, qtbot, "Uppercase")
    qtbot.mouseClick(w.result_view.buttons[1], Qt.MouseButton.LeftButton)
    assert w.isVisible()
    assert w.result_view.message.text() == "Replace is only available on Windows"


def test_back_returns_to_list_with_empty_search(make, qtbot, calls):
    w = make()
    run_action(w, qtbot, "Uppercase")
    qtbot.mouseClick(w.result_view.buttons[-1], Qt.MouseButton.LeftButton)
    assert w.result_view is None
    assert w.stack.currentWidget() is w.list_page
    assert w.search.text() == ""
    assert w.visible_keys() == [LAST_KEY, *(a.key for a in ACTIONS)]
    row = w.list.itemWidget(w.list.item(1))
    assert row.description.text() == ACTIONS[0].description


def test_backspace_goes_back(make, qtbot, calls):
    w = make()
    w.activateWindow()
    run_action(w, qtbot, "Uppercase")
    qtbot.keyClick(w.result_view.buttons[0], Qt.Key.Key_Backspace)
    assert w.result_view is None


def test_multi_result(make, qtbot, calls):
    calls.outcome = MultiResult([LabeledText("English", "Hello"), LabeledText("Spanish", "Hola")])
    w = make()
    run_action(w, qtbot, "Translate to all languages")
    view = w.result_view
    labels = [lbl.text() for lbl in view.findChildren(QLabel, "blockLabel")]
    texts = [lbl.text() for lbl in view.findChildren(QLabel, "blockText")]
    assert labels == ["English", "Spanish"] and texts == ["Hello", "Hola"]
    assert len(view.copy_buttons) == 2
    assert button_texts(view) == ["Back"]
    qtbot.mouseClick(view.copy_buttons[1], Qt.MouseButton.LeftButton)
    assert calls.copy == ["Hola"]


def test_open_url_result_opens_and_closes(make, qtbot, calls):
    calls.outcome = OpenUrlResult("https://www.google.com/search?q=hi")
    w = make(text="hi")
    run_action(w, qtbot, "Search Google")
    assert calls.urls == ["https://www.google.com/search?q=hi"]
    assert not w.isVisible()


@pytest.mark.parametrize(
    ("kind", "buttons"),
    [
        ("not_configured", ["Open Settings", "Back"]),
        ("sign_in", ["Sign in with ChatGPT", "Back"]),
        ("usage_limit", ["Manage usage", "Back"]),
        ("generic", ["Back"]),
    ],
)
def test_error_buttons_by_kind(make, qtbot, calls, kind, buttons):
    calls.outcome = ActionError("Something failed", kind=kind)
    w = make()
    run_action(w, qtbot, "Fix text")
    view = w.result_view
    assert w.isVisible()
    assert view.message.text() == "Something failed"
    assert button_texts(view) == buttons


@pytest.mark.parametrize("kind", ["not_configured", "sign_in"])
def test_error_button_opens_settings(make, qtbot, calls, kind):
    calls.outcome = ActionError("Set up the AI in Settings", kind=kind)
    w = make()
    run_action(w, qtbot, "Fix text")
    qtbot.mouseClick(w.result_view.buttons[0], Qt.MouseButton.LeftButton)
    assert calls.settings == 1
    assert not w.isVisible()


def test_usage_limit_opens_usage_page(make, qtbot, calls):
    calls.outcome = ActionError("Your ChatGPT plan usage limit was reached", kind="usage_limit")
    w = make()
    run_action(w, qtbot, "Fix text")
    button = w.result_view.buttons[0]
    assert button.isDefault()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert calls.urls == ["https://chatgpt.com/settings/usage"]
    assert w.isVisible()


def test_unexpected_exception_shows_generic_message(make, qtbot, calls, caplog):
    calls.outcome = RuntimeError("token=SECRET")
    w = make()
    run_action(w, qtbot, "Fix text")
    assert w.result_view.message.text() == UNEXPECTED
    assert "SECRET" not in caplog.text
    assert "RuntimeError" in caplog.text


def test_result_after_close_is_ignored(make, qtbot, calls):
    calls.gate = threading.Event()
    w = make()
    w.search.setText("Fix text")
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    w.close()
    calls.gate.set()
    qtbot.waitUntil(lambda: not w.busy)
    assert w.result_view is None


def test_second_result_replaces_the_first(make, qtbot, calls):
    w = make()
    run_action(w, qtbot, "Uppercase")
    first = w.result_view
    w.show_result("Other", TextResult("x"))
    assert w.result_view is not first
    assert w.stack.count() == 2


# --- T15: look ---------------------------------------------------------------------------


def make_bare(qtbot, calls, backdrop=None):
    w = PaletteWindow(
        actions=ACTIONS,
        text="some text",
        run=calls.do_run,
        copy=calls.copy.append,
        replace=lambda text, hide: None,
        open_url=calls.urls.append,
        open_settings=lambda: None,
        backdrop=backdrop,
    )
    qtbot.addWidget(w)
    return w


def test_each_action_row_has_an_icon(make):
    from grifo.ui.icon import IconView, icon_name

    w = make()
    for i, action in enumerate(ACTIONS):
        row = w.list.itemWidget(w.list.item(i))
        assert isinstance(row.icon, IconView) and not row.icon.pixmap.isNull()
        assert row.icon_name == icon_name(action)
    w.repaint()  # paints the icons


def test_selected_icon_is_drawn_in_the_text_on_accent_color(make):
    from grifo.ui import theme

    w = make()
    row = w.list.itemWidget(w.list.item(0))
    image = row.icon.pixmap.toImage()
    painted = {
        image.pixelColor(x, y).name().upper()
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).alpha() == 255
    }
    assert painted == {theme.current().on_accent}


def test_palette_fades_in_to_full_opacity(make, qtbot):
    from grifo.ui.palette.window import FADE_MS

    w = make()
    w.show_near_cursor()
    assert w._fade.duration() == FADE_MS
    qtbot.waitUntil(lambda: w.windowOpacity() == 1.0, timeout=2000)


def test_solid_palette_has_a_rounded_card_with_a_shadow(qtbot, calls):
    from PySide6.QtWidgets import QGraphicsDropShadowEffect

    w = make_bare(qtbot, calls)
    assert not w.has_backdrop and w.card.property("backdrop") is False
    assert isinstance(w.card.graphicsEffect(), QGraphicsDropShadowEffect)
    assert w.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)


def test_acrylic_palette_drops_the_shadow(qtbot, calls):
    seen = []
    w = make_bare(qtbot, calls, backdrop=lambda hwnd, dark: seen.append((hwnd, dark)) or True)
    assert seen and isinstance(seen[0][0], int) and isinstance(seen[0][1], bool)
    assert w.has_backdrop and w.card.property("backdrop") is True
    assert w.card.graphicsEffect() is None
    assert w.layout().contentsMargins().left() == 0


def test_refused_acrylic_keeps_the_shadow(qtbot, calls):
    w = make_bare(qtbot, calls, backdrop=lambda hwnd, dark: False)
    assert not w.has_backdrop and w.card.graphicsEffect() is not None


def test_bug_closed_palette_is_not_kept_alive_by_its_own_signals(qapp, calls):
    # Lambdas that capture `self`, connected to the window's own widgets, made a cycle
    # through C++ that the garbage collector cannot see: every palette leaked, and the
    # leftovers were destroyed after QApplication at exit (segfault).
    import gc
    import weakref

    w = PaletteWindow(
        actions=ACTIONS,
        text="x",
        run=calls.do_run,
        copy=calls.copy.append,
        replace=lambda text, hide: None,
        open_url=calls.urls.append,
        open_settings=lambda: None,
        footer_text=CHATGPT_FOOTER,
    )
    w.show()
    w.close()
    ref = weakref.ref(w)
    del w
    gc.collect()
    assert ref() is None


def test_bug_back_by_shortcut_then_closing_the_palette_does_not_crash(qapp, calls):
    # Back from the result's own Backspace shortcut used `deleteLater` on the view; if the
    # palette was destroyed before that deletion ran, the next event crashed Qt.
    w = PaletteWindow(
        actions=ACTIONS,
        text="x",
        run=calls.do_run,
        copy=calls.copy.append,
        replace=lambda text, hide: None,
        open_url=calls.urls.append,
        open_settings=lambda: None,
        footer_text="",
    )
    w.show()
    w.search.setText("Uppercase")
    QTest.keyClick(w.search, Qt.Key.Key_Return)
    deadline = 250
    while w.busy and deadline:
        QTest.qWait(20)
        deadline -= 1
    QTest.keyClick(w.result_view.buttons[0], Qt.Key.Key_Backspace)
    assert w.result_view is None
    del w
    qapp.processEvents()


# --- favorites ------------------------------------------------------------------------


def ctrl_d(w, qtbot):
    qtbot.keyClick(w.search, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)


def test_favorites_are_listed_first_in_their_order_with_a_hint(make):
    w = make(favorites=["ai_translate:English", "ai_fix"])
    assert w.visible_keys() == ["ai_translate:English", "ai_fix"]
    assert w.favorites_hint.isVisibleTo(w) and w.favorites_hint.text() == FAVORITES_HINT
    assert FAVORITES_HINT == "Favorites · type to search all actions"


def test_without_favorites_every_action_and_no_hint(make):
    w = make()
    assert w.visible_keys() == [a.key for a in ACTIONS]
    assert not w.favorites_hint.isVisibleTo(w)


def test_search_covers_every_action_and_clearing_goes_back_to_favorites(make):
    w = make(favorites=["ai_fix"])
    w.search.setText("upper")
    assert w.visible_keys() == ["uppercase", ASK_KEY]
    assert not w.favorites_hint.isVisibleTo(w)
    w.search.clear()
    assert w.visible_keys() == ["ai_fix"] and w.favorites_hint.isVisibleTo(w)


def test_favorite_rows_show_a_star(make):
    w = make(favorites=["ai_fix"])
    w.search.setText("fix")
    rows = {
        w.list.item(i).data(Qt.ItemDataRole.UserRole): w.list.itemWidget(w.list.item(i))
        for i in range(w.list.count())
    }
    assert rows["ai_fix"].star is not None
    w.search.setText("upper")
    only = w.list.itemWidget(w.list.item(0))
    assert only.star is None


def test_ctrl_d_stars_the_selected_action_and_keeps_it_selected(make, qtbot, calls):
    w = make()
    w.search.setText("summ")
    ctrl_d(w, qtbot)
    assert calls.toggles == ["ai_summarize"]
    current = w.list.itemWidget(w.list.currentItem())
    assert w.list.currentItem().data(Qt.ItemDataRole.UserRole) == "ai_summarize"
    assert current.star is not None
    w.search.clear()
    assert w.visible_keys() == ["ai_summarize"]


def test_ctrl_d_again_removes_the_star(make, qtbot, calls):
    w = make(favorites=["ai_fix", "uppercase"])
    ctrl_d(w, qtbot)  # ai_fix is selected first
    assert calls.toggles == ["ai_fix"]
    assert w.visible_keys() == ["uppercase"]
    assert w.list.currentRow() == 0


def test_removing_the_last_favorite_shows_every_action(make, qtbot):
    w = make(favorites=["ai_fix"])
    ctrl_d(w, qtbot)
    assert w.visible_keys() == [a.key for a in ACTIONS]
    assert not w.favorites_hint.isVisibleTo(w)


def test_ctrl_d_without_favorites_support_does_nothing(make, qtbot, calls):
    w = make(toggle=False)
    ctrl_d(w, qtbot)
    assert calls.toggles == [] and w.visible_keys() == [a.key for a in ACTIONS]


def test_ctrl_d_with_nothing_listed_does_nothing(make, qtbot, calls):
    w = make(actions=[])
    ctrl_d(w, qtbot)
    assert calls.toggles == []


def test_ctrl_d_on_the_ask_ai_row_does_nothing(make, qtbot, calls):
    w = make()
    w.search.setText("xyz")
    assert w.list.currentItem().data(Qt.ItemDataRole.UserRole) == ASK_KEY
    ctrl_d(w, qtbot)
    assert calls.toggles == []


def test_custom_icon_is_used_by_the_row():
    row = ActionRow(Action("custom:ab12cd34", "Bullets", "", Kind.AI, "wand"))
    assert row.icon_name == "wand"


# --- run an action directly (an action's own shortcut) -----------------------------------


def test_run_now_shows_only_the_running_action_then_the_result(make, calls, qtbot):
    calls.gate = threading.Event()
    w = make(text="helo")
    w.run_now("ai_fix")
    assert not w.list.isVisible() and not w.search.isVisible()
    assert w.running_row.isVisible() and w.running_row.description.text() == "Thinking…"
    calls.gate.set()
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert calls.run == [("ai_fix", "helo")]
    labels = [b.text() for b in w.result_view.buttons]
    assert any("Copy" in t for t in labels) and any("Back" in t for t in labels)
    assert calls.replace == []


@pytest.fixture
def hidden(qtbot, calls):
    """A palette as an action shortcut set to "Replace selection" makes it: never shown."""

    def _hidden(text="helo ", replace=None, speaker=None):
        w = PaletteWindow(
            actions=ACTIONS,
            text=text,
            run=calls.do_run,
            copy=calls.copy.append,
            replace=replace or (lambda text, hide: (calls.replace.append(text), hide())),
            open_url=calls.urls.append,
            open_settings=lambda: None,
            last_result=calls.last.get,
            remember=calls.last.remember,
            speaker=speaker,
        )
        qtbot.addWidget(w)
        return w

    return _hidden


ANCHOR = QPoint(300, 300)


def test_run_quietly_shows_only_the_bar_then_pastes_and_closes(hidden, calls, qtbot):
    calls.gate = threading.Event()
    calls.outcome = TextResult(" hello ")
    w = hidden()
    w.run_quietly("ai_fix", ANCHOR)
    assert not w.isVisible()
    bar = w.busy_bar
    assert bar.isVisible() and bar.animation.state() == bar.animation.State.Running
    assert bar.geometry().bottom() < ANCHOR.y()  # above the text cursor
    calls.gate.set()
    qtbot.waitUntil(lambda: bool(calls.replace))
    assert calls.replace == ["hello "]  # the space after the word is kept
    assert w.busy_bar is None
    assert not w.isVisible()


@pytest.mark.parametrize(
    ("key", "outcome"),
    [
        ("ai_fix", ActionError("The AI is busy")),
        (
            "ai_translate_all",
            MultiResult([LabeledText("English", "Hello"), LabeledText("Spanish", "Hola")]),
        ),
    ],
)
def test_run_quietly_shows_the_palette_for_what_it_cannot_paste(hidden, calls, qtbot, key, outcome):
    calls.outcome = outcome
    w = hidden()
    w.run_quietly(key, ANCHOR)
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert calls.replace == [] and w.isVisible() and w.busy_bar is None


def test_run_quietly_opens_urls_without_the_palette(hidden, calls, qtbot):
    calls.outcome = OpenUrlResult("https://www.google.com/search?q=hi")
    w = hidden()
    w._actions = [*ACTIONS, DEFAULT_URL_ACTIONS[0].to_action()]  # Search Google, a link
    w.run_quietly("custom:google", ANCHOR)
    qtbot.waitUntil(lambda: bool(calls.urls))
    assert calls.urls == ["https://www.google.com/search?q=hi"] and not w.isVisible()


def test_run_quietly_without_text_shows_why_and_runs_nothing(hidden, calls):
    w = hidden(text="  ")
    w.run_quietly("ai_fix", ANCHOR)
    assert calls.run == [] and w.busy_bar is None
    assert w.isVisible() and w.result_view is not None
    assert NO_TEXT in " ".join(label.text() for label in w.result_view.findChildren(QLabel))


def test_run_now_of_an_unknown_action_says_it_is_gone(make, calls):
    w = make()
    w.run_now("custom:00000000")
    assert calls.run == []
    texts = " ".join(label.text() for label in w.result_view.findChildren(QLabel))
    assert "no longer exists" in texts


def test_failed_quiet_paste_shows_the_palette_with_the_error(hidden, calls, qtbot):
    def fail(text, hide):
        hide()
        raise ActionError("Replace is only available on Windows")

    w = hidden(replace=fail)
    w.run_quietly("ai_fix", ANCHOR)
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert w.isVisible()
    texts = " ".join(label.text() for label in w.result_view.findChildren(QLabel))
    assert "only available on Windows" in texts


def test_failed_paste_from_a_shown_palette_comes_back_where_it_was(make, calls, qtbot):
    def fail(text, hide):
        hide()
        raise ActionError("Replace is only available on Windows")

    w = make(text="helo")
    w._replace = fail
    w.show_near_cursor()
    where = w.pos()
    w._replace_result("hello")
    assert w.isVisible() and w.pos() == where and w.result_view is not None


def test_a_palette_closed_during_a_quiet_run_drops_the_result(hidden, calls, qtbot):
    calls.gate = threading.Event()
    w = hidden()
    w.run_quietly("ai_fix", ANCHOR)
    bar = w.busy_bar
    w.close()  # a new shortcut press replaced it
    assert w.busy_bar is None and not bar.isVisible()
    calls.gate.set()
    qtbot.waitUntil(lambda: not w._busy)
    assert calls.replace == [] and not w.isVisible()


def test_manual_replace_also_keeps_the_spacing(make, calls, qtbot):
    calls.outcome = TextResult("hello")
    w = make(text="  helo\n")
    w.run_now("ai_fix")
    qtbot.waitUntil(lambda: w.result_view is not None)
    w._replace_result("hello")
    assert calls.replace == ["  hello\n"]


# --- the palette runs a Request (ask-faster T4) -----------------------------------------


def test_palette_sends_a_request_with_the_key_and_text(qtbot, calls, make):
    from grifo.core.request import Request

    w = make(text="ação")
    w.search.setText("upper")
    QTest.keyClick(w.search, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: bool(calls.requests))
    assert calls.requests == [Request("uppercase", "ação")]


def test_run_now_sends_a_request(qtbot, calls, make):
    from grifo.core.request import Request

    w = make(text="hi")
    w.run_now("ai_fix")
    qtbot.waitUntil(lambda: bool(calls.requests))
    assert calls.requests == [Request("ai_fix", "hi")]


# --- Ask AI ------------------------------------------------------------------------


def test_search_fix_and_enter_runs_fix_not_ask_ai(make, qtbot, calls):
    w = make()
    qtbot.keyClicks(w.search, "fix")
    assert w.visible_keys()[-1] == ASK_KEY
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert [r.key for r in calls.requests] == ["ai_fix"]


def test_ctrl_enter_runs_the_typed_text_even_with_matches(make, qtbot, calls):
    w = make(clipboard="Monday")
    qtbot.keyClicks(w.search, " fix ")
    qtbot.keyClick(w.search, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert calls.requests == [Request(ASK_KEY, "some text", clipboard="Monday", typed="fix")]


@pytest.mark.parametrize("search", ["", "   "])
def test_blank_search_has_no_ask_row_and_ctrl_enter_does_nothing(make, qtbot, calls, search):
    w = make()
    w.search.setText(search)
    assert ASK_KEY not in w.visible_keys()
    qtbot.keyClick(w.search, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    qtbot.wait(20)
    assert calls.requests == [] and w.result_view is None


def test_bug_ask_row_does_not_show_gone(make, qtbot, calls):
    w = make()
    qtbot.keyClicks(w.search, "make it rhyme")
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert w.result_view.title.text() == "make it rhyme"
    assert GONE not in [label.text() for label in w.result_view.findChildren(QLabel)]


def test_ask_ai_without_selected_text_does_not_run(make, qtbot, calls):
    w = make(text="")
    qtbot.keyClicks(w.search, "zzqx")
    qtbot.keyClick(w.search, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    qtbot.wait(20)
    assert calls.requests == []


def test_ask_row_says_what_runs_and_cuts_long_text(make):
    w = make()
    w.search.setText("x" * 80)
    row = w.list.itemWidget(w.list.item(w.list.count() - 1))
    names = [label.text() for label in row.findChildren(QLabel)]
    assert any(n.startswith("Ask AI: “xxx") and n.endswith("…”") for n in names)
    assert row.tag is not None


def test_arrows_on_an_empty_list_do_nothing(make, qtbot):
    w = make(actions=[])
    qtbot.keyClick(w.search, Qt.Key.Key_Down)
    assert w.list.currentRow() == -1


# --- {ask} input page ----------------------------------------------------------------

REWRITE = Action("custom:0000a5c0", "Rewrite", "", Kind.AI, "wand", ask_hint="Rewrite this {ask}")


def pick_rewrite(make, qtbot):
    w = make(actions=[REWRITE, *ACTIONS])
    qtbot.keyClick(w.search, Qt.Key.Key_Return)  # Rewrite is the first row
    return w


def test_picking_an_ask_action_shows_the_input_page_and_does_not_run(make, qtbot, calls):
    w = pick_rewrite(make, qtbot)
    assert w.stack.currentWidget() is w.ask_page
    assert w.ask_field.placeholderText() == "Rewrite this {ask}"
    assert w.focusWidget() is w.ask_field
    qtbot.wait(20)
    assert calls.requests == []


def test_the_answer_runs_the_action_once(make, qtbot, calls):
    w = pick_rewrite(make, qtbot)
    qtbot.keyClicks(w.ask_field, " shorter ")
    qtbot.keyClick(w.ask_field, Qt.Key.Key_Return)
    assert w.ask_status.text() == "Thinking…" and w.ask_field.isReadOnly()
    qtbot.keyClick(w.ask_field, Qt.Key.Key_Return)  # a second Enter while it runs: ignored
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert calls.requests == [Request(REWRITE.key, "some text", ask="shorter")]


def test_a_blank_answer_does_nothing(make, qtbot, calls):
    w = pick_rewrite(make, qtbot)
    qtbot.keyClicks(w.ask_field, "   ")
    qtbot.keyClick(w.ask_field, Qt.Key.Key_Enter)
    qtbot.wait(20)
    assert calls.requests == [] and w.stack.currentWidget() is w.ask_page


def test_esc_goes_back_to_the_list_with_the_search_kept(make, qtbot, calls):
    w = make(actions=[REWRITE, *ACTIONS])
    qtbot.keyClicks(w.search, "rewr")
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    qtbot.keyClick(w.ask_field, Qt.Key.Key_Escape)
    assert w.stack.currentWidget() is w.list_page and w.ask_page is None
    assert w.search.text() == "rewr" and w.isVisible()
    assert calls.requests == []


def test_esc_while_the_answer_runs_stays_on_the_page(make, qtbot, calls):
    calls.gate = threading.Event()
    w = pick_rewrite(make, qtbot)
    qtbot.keyClicks(w.ask_field, "shorter")
    qtbot.keyClick(w.ask_field, Qt.Key.Key_Return)
    field = w.ask_field
    qtbot.keyClick(field, Qt.Key.Key_Escape)
    assert w.stack.currentWidget() is w.ask_page
    calls.gate.set()
    qtbot.waitUntil(lambda: w.result_view is not None)


def test_back_from_the_result_drops_the_ask_page(make, qtbot, calls):
    w = pick_rewrite(make, qtbot)
    qtbot.keyClicks(w.ask_field, "shorter")
    qtbot.keyClick(w.ask_field, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: w.result_view is not None)
    w.back()
    assert w.ask_page is None and w.stack.currentWidget() is w.list_page


def test_other_keys_reach_the_ask_field(make, qtbot):
    w = pick_rewrite(make, qtbot)
    qtbot.keyClicks(w.ask_field, "ab")
    qtbot.keyClick(w.ask_field, Qt.Key.Key_Backspace)
    assert w.ask_field.text() == "a"


def test_an_action_without_ask_runs_as_before(make, qtbot, calls):
    w = make(actions=[REWRITE, *ACTIONS])
    qtbot.keyClick(w.search, Qt.Key.Key_Down)
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert w.ask_page is None and calls.requests[0].ask == ""


# --- last result ------------------------------------------------------------------


def ctrl_z(w, qtbot):
    qtbot.keyClick(w.search, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)


def current_key(w):
    return w.list.currentItem().data(Qt.ItemDataRole.UserRole)


def test_a_new_palette_lists_the_last_result_first(make, qtbot, calls):
    calls.outcome = TextResult("ok")
    run_action(make(), qtbot, "Fix text")
    qtbot.waitUntil(lambda: calls.last.get() is not None)
    w = make()
    assert w.visible_keys() == [LAST_KEY, *(a.key for a in ACTIONS)]
    assert current_key(w) == ACTIONS[0].key  # Enter still runs the first action
    row = w.list.itemWidget(w.list.item(0))
    assert row.description.text() == "Fix text · Ctrl+Z" and row.icon_name == "history"
    qtbot.keyClick(w.search, Qt.Key.Key_Up)
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    assert w.result_view.text.toPlainText() == "ok"
    assert w.result_view.title.text() == "Fix text"
    assert button_texts(w.result_view) == ["Copy", "Replace", "Back"]
    assert len(calls.run) == 1  # only the first palette ran something


def test_the_last_result_can_replace_the_selection(make, calls):
    calls.last.remember("Fix text", TextResult("ok"))
    w = make()
    w.show_last_result()
    w.result_view.buttons[1].click()
    assert calls.replace == ["ok"] and not w.isVisible()


def test_back_lists_the_result_just_shown(make, qtbot):
    w = make()
    assert LAST_KEY not in w.visible_keys()
    run_action(w, qtbot, "Fix text")
    qtbot.waitUntil(lambda: w.result_view is not None)
    w.back()
    assert w.visible_keys()[0] == LAST_KEY and w.list.currentRow() == 1


def test_a_quiet_run_is_remembered(hidden, calls, qtbot):
    calls.outcome = TextResult("hello")
    hidden().run_quietly("ai_fix", ANCHOR)
    qtbot.waitUntil(lambda: bool(calls.replace))
    assert calls.last.get() == ("Fix text", TextResult("hello"))


def test_a_result_that_arrives_after_closing_is_remembered(make, qtbot, calls):
    calls.gate = threading.Event()
    w = make()
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    w.close()
    calls.gate.set()
    qtbot.waitUntil(lambda: not w.busy)
    assert calls.last.get() == ("Fix text", TextResult("done")) and w.result_view is None


def test_errors_keep_the_result_before(make, qtbot, calls):
    calls.last.remember("Fix text", TextResult("ok"))
    calls.outcome = ActionError("no")
    w = make()
    run_action(w, qtbot, "Summarize")
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert calls.last.get() == ("Fix text", TextResult("ok"))


def test_ctrl_z_opens_the_last_result_only_with_nothing_to_undo(make, qtbot, calls):
    calls.last.remember("Fix text", TextResult("ok"))
    w = make()
    qtbot.keyClicks(w.search, "ab")
    ctrl_z(w, qtbot)
    assert w.search.text() == "" and w.result_view is None
    ctrl_z(w, qtbot)
    assert w.result_view.text.toPlainText() == "ok" and calls.run == []


def test_ctrl_z_without_a_last_result_does_nothing(make, qtbot):
    w = make()
    ctrl_z(w, qtbot)
    assert w.result_view is None


def test_ctrl_z_while_an_action_runs_does_nothing(make, qtbot, calls):
    calls.last.remember("Fix text", TextResult("ok"))
    calls.gate = threading.Event()
    w = make()
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    ctrl_z(w, qtbot)
    assert w.busy and w.result_view is None
    calls.gate.set()
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert w.result_view.text.toPlainText() == "done"


def test_a_search_hides_the_last_result(make, calls):
    calls.last.remember("Fix text", TextResult("ok"))
    w = make()
    w.search.setText("upper")
    assert w.visible_keys() == ["uppercase", ASK_KEY] and w.list.currentRow() == 0
    w.search.clear()
    assert w.visible_keys()[0] == LAST_KEY


def test_the_last_result_is_selected_when_it_is_the_only_row(make, qtbot, calls):
    calls.last.remember("Fix text", TextResult("ok"))
    w = make(text="", actions=[])  # no selected text either: it can still be shown
    assert w.visible_keys() == [LAST_KEY] and w.list.currentRow() == 0
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    assert w.result_view.text.toPlainText() == "ok"


def test_activating_the_last_result_twice_shows_it_once(make, calls):
    calls.last.remember("Fix text", TextResult("ok"))
    w = make()
    w.list.itemActivated.emit(w.list.item(0))
    view = w.result_view
    w.list.itemDoubleClicked.emit(w.list.item(0))  # a double click sends both signals
    assert view is not None and w.result_view is view


def test_a_multi_result_is_shown_again_with_one_copy_per_item(make, calls):
    items = [LabeledText("English", "Hello"), LabeledText("Spanish", "Hola")]
    calls.last.remember("Translate to all languages", MultiResult(items))
    w = make()
    w.show_last_result()
    for button in w.result_view.copy_buttons:
        button.click()
    assert calls.copy == ["Hello", "Hola"]


def test_ctrl_d_with_a_last_result(make, qtbot, calls):
    calls.last.remember("Fix text", TextResult("ok"))
    w = make(favorites=["ai_fix", "uppercase", "lowercase"])
    w.list.setCurrentRow(2)  # uppercase
    ctrl_d(w, qtbot)
    assert calls.toggles == ["uppercase"]
    assert current_key(w) == "lowercase"  # the one that took its place
    w.list.setCurrentRow(0)
    ctrl_d(w, qtbot)
    assert calls.toggles == ["uppercase"]  # the Last result row has no star


def test_a_long_title_is_cut_in_the_last_result_row(make, calls):
    calls.last.remember("make it\n" + "x" * 80, TextResult("ok"))
    w = make()
    shown = w.list.itemWidget(w.list.item(0)).description.text()
    assert shown == "make it " + "x" * 42 + "… · Ctrl+Z"


# --- text from the screen ---------------------------------------------------------


def test_copy_text_is_first_and_selected_for_text_from_the_screen(make, qtbot, calls):
    w = make(text="An error\noccurred", from_screen=True)
    assert w.visible_keys() == [COPY_KEY, *(a.key for a in ACTIONS)]
    assert current_key(w) == COPY_KEY
    row = w.list.itemWidget(w.list.item(0))
    assert row.icon_name == "copy" and row.tag is None and row.property("selected")
    qtbot.keyClick(w.search, Qt.Key.Key_Return)
    assert calls.copy == ["An error\noccurred"] and not w.isVisible() and calls.run == []


def test_a_normal_palette_has_no_copy_text(make):
    assert COPY_KEY not in make().visible_keys()


def test_the_last_result_comes_after_copy_text(make, calls):
    calls.last.remember("Fix text", TextResult("ok"))
    w = make(from_screen=True)
    assert w.visible_keys() == [COPY_KEY, LAST_KEY, *(a.key for a in ACTIONS)]
    assert current_key(w) == COPY_KEY


def test_a_search_hides_copy_text(make):
    w = make(from_screen=True)
    w.search.setText("upper")
    assert w.visible_keys() == ["uppercase", ASK_KEY] and current_key(w) == "uppercase"
    w.search.clear()
    assert current_key(w) == COPY_KEY


def test_ctrl_d_with_copy_text(make, qtbot, calls):
    calls.last.remember("Fix text", TextResult("ok"))
    w = make(favorites=["ai_fix", "uppercase", "lowercase"], from_screen=True)
    ctrl_d(w, qtbot)
    assert calls.toggles == [] and current_key(w) == COPY_KEY  # it has no star
    w.list.setCurrentRow(3)  # uppercase
    ctrl_d(w, qtbot)
    assert calls.toggles == ["uppercase"]
    assert current_key(w) == "lowercase"  # the one that took its place


def test_ctrl_d_on_the_first_action_does_not_jump_to_copy_text(make, qtbot):
    w = make(favorites=["ai_fix", "uppercase"], from_screen=True)
    w.list.setCurrentRow(1)  # Fix text
    ctrl_d(w, qtbot)
    assert current_key(w) == "uppercase"


def test_activating_copy_text_twice_copies_once(make, calls):
    w = make(from_screen=True)
    w.list.itemActivated.emit(w.list.item(0))
    w.list.itemDoubleClicked.emit(w.list.item(0))  # a double click sends both signals
    assert calls.copy == ["some text"]


def test_copy_text_waits_for_a_running_action(make, qtbot, calls):
    calls.gate = threading.Event()
    w = make(from_screen=True)
    w._activate(w.list.item(1))
    w._activate(w.list.item(0))
    assert w.isVisible() and calls.copy == []
    calls.gate.set()
    qtbot.waitUntil(lambda: w.result_view is not None)


def test_copy_text_is_back_after_a_result(make, qtbot):
    w = make(from_screen=True)
    run_action(w, qtbot, "Fix text")
    qtbot.waitUntil(lambda: w.result_view is not None)
    w.back()
    assert w.visible_keys()[:2] == [COPY_KEY, LAST_KEY] and current_key(w) == COPY_KEY


@pytest.mark.parametrize(("from_screen", "label"), [(True, "Paste"), (False, "Replace")])
def test_a_result_is_pasted_when_nothing_was_selected(make, qtbot, calls, from_screen, label):
    w = make(from_screen=from_screen)
    run_action(w, qtbot, "Fix text")
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert button_texts(w.result_view) == ["Copy", label, "Back"]
    w.result_view.buttons[1].click()
    assert calls.replace == ["done"] and not w.isVisible()


def test_the_strip_says_the_text_came_from_the_screen(make):
    w = make(text="a" * 80, from_screen=True)
    assert w.strip.text() == "a" * 40 + "…  · 80 characters · from the screen"


@pytest.mark.parametrize("text", ["", " \n"])
def test_no_text_on_the_screen_has_nothing_to_copy(make, text):
    w = make(text=text, from_screen=True)
    assert w.strip.text() == NO_TEXT_FOUND and COPY_KEY not in w.visible_keys()


# --- read aloud ---------------------------------------------------------------------


@pytest.fixture
def engine(qapp):
    return FakeEngine()


@pytest.fixture
def speaker(engine):
    return Speaker(lambda: engine)


def said(engine):
    return [text for text, _ in engine.said]


def test_read_aloud_speaks_and_closes_the_palette(make, qtbot, calls, speaker, engine):
    calls.outcome = SpeakResult("some text")
    w = make(speaker=speaker)
    run_action(w, qtbot, "Read aloud")
    qtbot.waitUntil(lambda: not w.isVisible())
    assert said(engine) == ["some text"] and speaker.speaking  # it goes on
    assert calls.replace == [] and calls.copy == [] and calls.last.get() is None


def test_read_aloud_again_on_the_same_text_stops(make, qtbot, calls, speaker, engine):
    calls.outcome = SpeakResult("some text")
    speaker.speak("some text")
    w = make(speaker=speaker)
    run_action(w, qtbot, "Read aloud")
    qtbot.waitUntil(lambda: not w.isVisible())
    assert not speaker.speaking and len(engine.said) == 1


def test_read_aloud_runs_quietly_without_showing_the_palette(hidden, qtbot, calls, speaker, engine):
    calls.outcome = SpeakResult("some text")
    w = hidden(speaker=speaker)
    w.run_quietly("read_aloud", ANCHOR)
    qtbot.waitUntil(lambda: bool(engine.said))
    assert not w.isVisible() and w.busy_bar is None and calls.replace == []


def test_the_palette_says_why_it_cannot_read_aloud(hidden, qtbot, calls):
    calls.outcome = SpeakResult("some text")
    w = hidden(speaker=Speaker(lambda: None))
    w.run_quietly("read_aloud", ANCHOR)
    qtbot.waitUntil(lambda: w.result_view is not None)
    assert w.isVisible() and w.result_view.message.text() == NO_VOICE


def test_a_result_can_be_read_aloud_and_stopped(make, qtbot, calls, speaker, engine):
    w = make(speaker=speaker)
    w.show_result("Summarize", TextResult("short version"))
    button = w.result_view.speak_button
    assert button.text() == "Read aloud"
    assert button_texts(w.result_view) == ["Copy", "Replace", "Back"]
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert said(engine) == ["short version"] and button.text() == "Stop reading"
    assert w.isVisible()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert not speaker.speaking and button.text() == "Read aloud"
    button.click()
    engine.become(State.Speaking)
    engine.become(State.Ready)  # the text ended
    assert button.text() == "Read aloud"


def test_a_result_shown_while_speaking_can_stop_it(make, speaker, engine):
    speaker.speak("another text")
    w = make(speaker=speaker)
    w.show_result("Summarize", TextResult("short version"))
    assert w.result_view.speak_button.text() == "Stop reading"
    w.result_view.speak_button.click()
    assert not speaker.speaking and said(engine) == ["another text"]


@pytest.mark.parametrize(
    "outcome", [MultiResult([LabeledText("English", "Hello")]), ActionError("no")]
)
def test_only_a_text_result_can_be_read_aloud(make, speaker, outcome):
    w = make(speaker=speaker)
    w.show_result("Other", outcome)
    assert w.result_view.speak_button is None


def test_a_result_without_words_says_so(make, speaker):
    w = make(speaker=speaker)
    w.show_result("Uppercase", TextResult("..."))
    w.result_view.speak_button.click()
    assert w.result_view.message.text() == NOTHING_TO_READ
    assert w.result_view.title.text() == "Uppercase"


def test_a_closed_result_does_not_follow_the_speech(make, qtbot, speaker, engine):
    w = make(speaker=speaker)
    w.show_result("Summarize", TextResult("short version"))
    w.result_view.speak_button.click()
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    engine.become(State.Speaking)
    engine.become(State.Ready)
    assert not speaker.speaking


# --- readable rows ----------------------------------------------------------------


def label_colors(row, tokens):
    """The color of each text of a row, under the real style sheet."""
    from grifo.ui import theme

    row.setStyleSheet(theme.stylesheet(tokens=tokens))
    row.ensurePolished()
    labels = row.findChildren(QLabel)
    for label in labels:
        label.ensurePolished()
    return {la.objectName(): la.palette().windowText().color().name().upper() for la in labels}


@pytest.mark.parametrize(("dark", "accent"), [(False, "#B3341F"), (True, "#4CC2FF")])
def test_bug_every_text_of_the_selected_row_is_readable(make, dark, accent):
    from grifo.ui import theme

    tokens = theme.make_tokens(dark, accent)
    w = make(favorites=["ai_fix"])  # with the star and the AI tag
    colors = label_colors(w.list.itemWidget(w.list.item(0)), tokens)
    assert set(colors) == {"actionName", "actionDescription", "favoriteStar", "aiTag"}
    assert set(colors.values()) == {tokens.on_accent.upper()}


@pytest.mark.parametrize(("dark", "accent"), [(False, "#B3341F"), (True, "#4CC2FF")])
def test_bug_the_running_row_is_readable_without_the_accent_behind_it(
    make, qtbot, calls, dark, accent
):
    from grifo.ui import theme

    tokens = theme.make_tokens(dark, accent)
    calls.gate = threading.Event()
    w = make()
    w.run_now("ai_fix")
    colors = label_colors(w.running_row, tokens)
    calls.gate.set()
    qtbot.waitUntil(lambda: not w.busy)
    assert colors["actionName"] == tokens.text.upper()
    assert colors["actionDescription"] == colors["aiTag"] == tokens.muted.upper()


# --- change a result --------------------------------------------------------------

CTRL = Qt.KeyboardModifier.ControlModifier


def ask_change(w, qtbot, typed):
    """Type a change and press Enter, without waiting for it."""
    qtbot.keyClicks(w.result_view.change_field, typed)
    qtbot.keyClick(w.result_view.change_field, Qt.Key.Key_Return)


def change(w, qtbot, calls, typed, outcome):
    """Change the result on screen and wait for the new version."""
    calls.outcome = TextResult(outcome)
    before = w.result_view
    ask_change(w, qtbot, typed)
    qtbot.waitUntil(lambda: w.result_view is not before)


@pytest.fixture
def summary(make, qtbot, calls):
    """A palette that shows the result "long" of an AI action."""

    def _summary(**options):
        w = make(**options)
        calls.outcome = TextResult("long")
        run_action(w, qtbot, "Summarize")
        calls.requests.clear()
        return w

    return _summary


def shown(w):
    return w.result_view.text.toPlainText()


def test_an_ai_result_has_a_field_to_change_it(summary):
    w = summary()
    field = w.result_view.change_field
    assert field.isVisible() and field.placeholderText() == CHANGE_HINT
    assert not w.result_view.change_status.isVisible()
    assert not w.result_view.change_error.isVisible()
    assert w.focusWidget() is w.result_view.buttons[0]  # Copy, as before


def test_a_change_is_asked_about_the_result_not_the_selection(summary, qtbot, calls):
    w = summary(text="the selection", clipboard="copied")
    change(w, qtbot, calls, "  shorter ", "short")
    assert calls.requests == [Request(ASK_KEY, "long", clipboard="copied", typed="shorter")]
    assert shown(w) == "short" and w.result_view.title.text() == "Summarize"
    assert w.focusWidget() is w.result_view.change_field
    assert w.result_view.change_field.text() == ""
    assert w.result_view.change_status.text() == UNDO_HINT


def test_each_change_starts_from_the_version_on_screen(summary, qtbot, calls):
    w = summary()
    change(w, qtbot, calls, "shorter", "short")
    change(w, qtbot, calls, "friendly", "short :)")
    assert [r.text for r in calls.requests] == ["long", "short"]
    assert shown(w) == "short :)"


def test_the_buttons_use_the_version_on_screen(summary, qtbot, calls, speaker, engine):
    w = summary(text="  the selection\n", speaker=speaker)
    change(w, qtbot, calls, "shorter", "short")
    w.result_view.speak_button.click()
    assert said(engine) == ["short"]
    w.result_view.buttons[0].click()
    assert calls.copy == ["short"]
    qtbot.keyClick(w.result_view.change_field, Qt.Key.Key_Return, CTRL)
    assert calls.replace == ["  short\n"]  # with the spacing of the selection
    assert len(calls.requests) == 1 and not w.isVisible()


def test_ctrl_z_goes_back_one_version_at_a_time(summary, qtbot, calls):
    w = summary()
    change(w, qtbot, calls, "shorter", "short")
    change(w, qtbot, calls, "friendly", "short :)")
    qtbot.keyClick(w.result_view.change_field, Qt.Key.Key_Z, CTRL)
    assert shown(w) == "short" and w.result_view.change_status.isVisible()
    qtbot.keyClick(w.result_view.change_field, Qt.Key.Key_Z, CTRL)
    assert shown(w) == "long" and not w.result_view.change_status.isVisible()
    qtbot.keyClick(w.result_view.change_field, Qt.Key.Key_Z, CTRL)
    assert shown(w) == "long"
    change(w, qtbot, calls, "formal", "formal")
    assert calls.requests[-1].text == "long"


@pytest.mark.parametrize("where", ["text", "button"])
def test_ctrl_z_works_from_the_text_and_the_buttons(summary, qtbot, calls, where):
    w = summary()
    change(w, qtbot, calls, "shorter", "short")
    target = w.result_view.text if where == "text" else w.result_view.buttons[0]
    target.setFocus()
    qtbot.keyClick(target, Qt.Key.Key_Z, CTRL)
    assert shown(w) == "long"


def test_ctrl_z_undoes_the_typing_first(summary, qtbot, calls):
    w = summary()
    change(w, qtbot, calls, "shorter", "short")
    field = w.result_view.change_field
    qtbot.keyClicks(field, "x")
    qtbot.keyClick(field, Qt.Key.Key_Z, CTRL)
    assert field.text() == "" and shown(w) == "short"
    qtbot.keyClick(field, Qt.Key.Key_Z, CTRL)
    assert shown(w) == "long"


def test_a_blank_change_does_nothing(summary, qtbot, calls):
    w = summary()
    ask_change(w, qtbot, "  ")
    assert calls.requests == [] and not w.result_view.change_field.isReadOnly()


def test_while_changing_it_says_so_and_ignores_more_changes(summary, qtbot, calls):
    w = summary()
    change(w, qtbot, calls, "shorter", "short")
    calls.gate = threading.Event()
    calls.outcome = TextResult("new")
    before = w.result_view
    ask_change(w, qtbot, "friendly")
    assert before.change_status.isVisible() and before.change_status.text() == CHANGING
    qtbot.keyClick(before.change_field, Qt.Key.Key_Return)
    qtbot.keyClick(before.change_field, Qt.Key.Key_Z, CTRL)
    qtbot.keyClick(before.change_field, Qt.Key.Key_Backspace)
    assert w.result_view is before and shown(w) == "short"
    calls.gate.set()
    qtbot.waitUntil(lambda: w.result_view is not before)
    assert shown(w) == "new" and len(calls.requests) == 2


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ActionError("No connection."), "No connection."),
        (ValueError("private text"), UNEXPECTED),
        (SpeakResult("x"), UNEXPECTED),  # never from Ask AI
    ],
)
def test_a_failed_change_keeps_the_result_and_the_typing(
    summary, qtbot, calls, caplog, error, message
):
    w = summary()
    calls.outcome = error
    ask_change(w, qtbot, "shorter")
    view = w.result_view
    qtbot.waitUntil(view.change_error.isVisible)
    assert view.change_error.text() == message and not view.change_status.isVisible()
    assert shown(w) == "long" and view.change_field.text() == "shorter"
    assert "private text" not in caplog.text
    calls.outcome = TextResult("short")
    qtbot.keyClick(view.change_field, Qt.Key.Key_Return)  # try again
    assert not view.change_error.isVisible()
    qtbot.waitUntil(lambda: w.result_view is not view)
    assert shown(w) == "short"


def test_a_failed_change_still_tells_about_ctrl_z(summary, qtbot, calls):
    w = summary()
    change(w, qtbot, calls, "shorter", "short")
    calls.outcome = ActionError("no")
    ask_change(w, qtbot, "friendly")
    qtbot.waitUntil(w.result_view.change_error.isVisible)
    assert w.result_view.change_status.text() == UNDO_HINT
    qtbot.keyClick(w.result_view.text, Qt.Key.Key_Z, CTRL)
    assert shown(w) == "long"


@pytest.mark.parametrize("leave", ["back", "close"])
def test_a_change_that_arrives_after_leaving_is_only_remembered(summary, qtbot, calls, leave):
    w = summary()
    calls.gate = threading.Event()
    calls.outcome = TextResult("short")
    ask_change(w, qtbot, "shorter")
    getattr(w, leave)()
    view = w.result_view
    calls.gate.set()
    qtbot.waitUntil(lambda: calls.last.get() == ("Summarize", TextResult("short")))
    assert w.result_view is view and w.isVisible() == (leave == "back")


def test_a_late_change_does_not_touch_another_result(summary, qtbot, calls):
    w = summary()
    calls.gate = threading.Event()
    calls.outcome = TextResult("short")
    ask_change(w, qtbot, "shorter")
    w.back()
    w.show_result("Improve", TextResult("another"))
    calls.gate.set()
    qtbot.waitUntil(lambda: calls.last.get() == ("Summarize", TextResult("short")))
    assert shown(w) == "another" and w.result_view.change_field.text() == ""


def test_last_result_is_the_newest_version_and_can_be_changed(summary, make, qtbot, calls):
    w = summary()
    change(w, qtbot, calls, "shorter", "short")
    w.close()
    other = make(text="")  # works without a selection
    ctrl_z(other, qtbot)
    assert shown(other) == "short" and not other.result_view.change_status.isVisible()
    change(other, qtbot, calls, "friendly", "short :)")
    assert calls.requests[-1].text == "short" and shown(other) == "short :)"


def test_a_new_result_forgets_the_versions_before(summary, qtbot, calls):
    w = summary()
    change(w, qtbot, calls, "shorter", "short")
    w.back()
    run_action(w, qtbot, "Fix text")
    assert not w.result_view.change_status.isVisible()
    qtbot.keyClick(w.result_view.change_field, Qt.Key.Key_Z, CTRL)
    assert w.result_view.title.text() == "Fix text"


def test_an_ask_ai_result_can_be_changed(make, qtbot, calls):
    w = make()
    run_action(w, qtbot, "write a haiku")
    change(w, qtbot, calls, "funnier", "ha")
    assert calls.requests[-1].typed == "funnier" and shown(w) == "ha"


@pytest.mark.parametrize(
    ("title", "outcome"),
    [
        ("Uppercase", TextResult("X")),  # does not use the AI
        ("Other", MultiResult([LabeledText("English", "Hello")])),
        ("Summarize", ActionError("no")),
    ],
)
def test_other_results_cannot_be_changed(make, title, outcome):
    w = make()
    w.show_result(title, outcome)
    assert w.result_view.change_field is None


def test_the_usual_keys_in_the_change_field(summary, qtbot):
    w = summary()
    view = w.result_view
    qtbot.keyClick(view.change_field, Qt.Key.Key_Backspace)
    assert w.result_view is view  # edits the field, does not go back
    qtbot.keyClick(view.buttons[0], Qt.Key.Key_Backspace)
    assert w.result_view is None


def test_esc_in_the_change_field_closes(summary, qtbot):
    w = summary()
    qtbot.keyClick(w.result_view.change_field, Qt.Key.Key_Escape)
    assert not w.isVisible()


def test_shift_tab_goes_from_copy_to_the_change_field(summary, qtbot):
    w = summary()
    qtbot.keyClick(w.result_view.buttons[0], Qt.Key.Key_Backtab)
    assert w.focusWidget() is w.result_view.change_field
