import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

from grifo.adapters.windows.hotkey import parse_hotkey
from grifo.core.shortcuts import ActionHotkey
from grifo.ui.settings.shortcut_dialog import (
    HELP,
    REMOVED,
    UNSUPPORTED,
    ShortcutDialog,
    ask_for_shortcut,
    from_hotkey_text,
    to_hotkey_text,
)


def valid(text):
    try:
        parse_hotkey(text)
    except ValueError:
        return False
    return True


def make(qtbot, current=None):
    dialog = ShortcutDialog("Fix text", current, valid)
    qtbot.addWidget(dialog)
    return dialog


@pytest.mark.parametrize(
    ("recorded", "text"),
    [
        ("Ctrl+Shift+K", "ctrl+shift+k"),
        ("Meta+Shift+7", "win+shift+7"),
        ("Alt+F12", "alt+f12"),
        ("Ctrl+Alt+Space", "ctrl+alt+space"),
        ("Ctrl+K, Ctrl+B", "ctrl+k"),
        ("", ""),
    ],
)
def test_recorded_keys_become_grifo_text(recorded, text):
    assert to_hotkey_text(QKeySequence(recorded)) == text


def test_grifo_text_becomes_keys_the_recorder_shows():
    assert from_hotkey_text("win+shift+s") == QKeySequence("Meta+Shift+S")
    assert from_hotkey_text("ctrl+alt+space") == QKeySequence("Ctrl+Alt+Space")


def test_new_shortcut_starts_empty_with_save_and_then_disabled(qtbot):
    d = make(qtbot)
    assert d.windowTitle() == "Grifo — Shortcut for Fix text"
    assert d.hotkey_text() == "" and not d.save_button.isEnabled()
    assert not d.then.isEnabled() and d.then.currentData() == "show"
    assert [d.then.itemText(i) for i in range(2)] == ["Show result", "Replace selection"]
    assert not d.remove_button.isVisible()
    assert HELP == (
        "Global shortcuts work in every program and override that program's own shortcut."
    )


def test_recording_a_usable_shortcut_enables_save_and_returns_it(qtbot):
    d = make(qtbot)
    d.show()
    d.keys.setKeySequence(QKeySequence("Ctrl+Shift+K"))
    assert d.save_button.isEnabled() and d.then.isEnabled() and not d.problem.isVisible()
    d.then.setCurrentIndex(1)
    d.save_button.click()
    assert d.answer == ActionHotkey("ctrl+shift+k", "replace")


def test_a_shortcut_grifo_cannot_use_says_why(qtbot):
    d = make(qtbot)
    d.show()
    d.keys.setKeySequence(QKeySequence("Ctrl+,"))
    assert not d.save_button.isEnabled()
    assert d.problem.isVisible() and d.problem.text() == UNSUPPORTED


def test_editing_shows_the_current_shortcut_and_can_remove_it(qtbot):
    d = make(qtbot, ActionHotkey("ctrl+shift+k", "replace"))
    d.show()
    assert d.hotkey_text() == "ctrl+shift+k" and d.then.currentData() == "replace"
    assert d.remove_button.isVisible()
    d.remove_button.click()
    assert d.answer == REMOVED and d.answer.hotkey == ""


def _answer(button):
    def press():
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, ShortcutDialog) and widget.isVisible():
                widget.keys.setKeySequence(QKeySequence("Alt+F12"))
                getattr(widget, button).click()

    QTimer.singleShot(0, press)


def test_ask_for_shortcut_returns_the_answer_or_none(qtbot):
    _answer("save_button")
    assert ask_for_shortcut("Fix text", None, valid, None) == ActionHotkey("alt+f12")
    _answer("cancel_button")
    assert ask_for_shortcut("Fix text", None, valid, None) is None
