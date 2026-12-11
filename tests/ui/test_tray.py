import pytest
from PySide6.QtWidgets import QSystemTrayIcon

from grifo.ui.icon import app_icon
from grifo.ui.tray import Tray, pretty_hotkey


@pytest.fixture
def calls():
    return []


@pytest.fixture
def tray(qapp, calls):
    t = Tray(
        "ctrl+alt+space",
        on_open=lambda: calls.append("open"),
        on_screen_text=lambda: calls.append("screen text"),
        on_stop_reading=lambda: calls.append("stop reading"),
        on_settings=lambda: calls.append("settings"),
        on_quit=lambda: calls.append("quit"),
    )
    yield t
    t.hide()


def test_menu_items(tray, calls):
    texts = [a.text() for a in tray.menu.actions() if a.isVisible() and not a.isSeparator()]
    assert texts == ["Open palette", "Text from screen", "Settings", "Quit"]
    for action in tray.menu.actions():
        action.trigger()
    assert calls == ["open", "screen text", "stop reading", "settings", "quit"]


def test_tooltip_and_update(tray):
    assert tray.toolTip() == "Grifo — Ctrl+Alt+Space"
    tray.set_hotkey("ctrl+shift+f12")
    assert tray.toolTip() == "Grifo — Ctrl+Shift+F12"


def test_click_opens_palette(tray, calls):
    tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    tray.activated.emit(QSystemTrayIcon.ActivationReason.Context)
    assert calls == ["open"]


def test_notify_does_not_raise(tray):
    tray.notify("Could not register the shortcut ctrl+alt+space.")


def test_icon_has_pixels(qapp):
    icon = app_icon()
    assert not icon.isNull()
    assert icon.pixmap(32, 32).toImage().pixelColor(16, 16).alpha() == 255


@pytest.mark.parametrize(
    ("text", "pretty"),
    [
        ("ctrl+alt+space", "Ctrl+Alt+Space"),
        ("win+g", "Win+G"),
        ("ctrl+F24", "Ctrl+F24"),
        ("alt+f", "Alt+F"),
        ("shift+fx", "Shift+Fx"),
    ],
)
def test_pretty_hotkey(text, pretty):
    assert pretty_hotkey(text) == pretty


def test_stop_reading_is_offered_only_while_speaking(tray, calls):
    assert not tray.stop_action.isVisible()
    tray.set_speaking(True)
    assert tray.stop_action.isVisible() and tray.stop_action.text() == "Stop reading"
    tray.stop_action.trigger()
    assert calls == ["stop reading"]
    tray.set_speaking(False)
    assert not tray.stop_action.isVisible()


def test_the_settings_can_tick_the_bar_item_without_calling_back(qapp):
    from grifo.ui.tray import Tray

    toggled = []
    tray = Tray(
        "ctrl+alt+space",
        *(lambda: None for _ in range(5)),
        bar_enabled=True,
        on_bar=toggled.append,
    )
    tray.set_bar_enabled(False)
    assert not tray.bar_action.isChecked() and toggled == []
    tray.bar_action.trigger()
    assert toggled == [True]
    tray.dispose()
