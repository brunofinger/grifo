import threading

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

from grifo.adapters.windows.hotkey import parse_hotkey
from grifo.core.shortcuts import ActionHotkey
from grifo.ui.settings.options_dialog import (
    DEFAULT_MODEL,
    DEFAULT_MODEL_HINT,
    HELP,
    UNSUPPORTED,
    ActionOptions,
    ActionOptionsDialog,
    ask_for_options,
    from_hotkey_text,
    to_hotkey_text,
)

MODELS = [("gpt-6.2-sol", "GPT-6.2-Sol"), ("gpt-6.1-terra", "GPT-6.1 Terra")]


def valid(text):
    try:
        parse_hotkey(text)
    except ValueError:
        return False
    return True


def make(qtbot, current=None, **kwargs):
    dialog = ActionOptionsDialog("Fix text", current or ActionOptions(), valid, None, **kwargs)
    qtbot.addWidget(dialog)
    return dialog


def items(combo):
    return [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]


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


# --- shortcut ----------------------------------------------------------------------------


def test_new_options_start_without_a_shortcut(qtbot):
    d = make(qtbot, models=[])
    d.show()
    assert d.windowTitle() == "Grifo — Options for Fix text"
    assert d.hotkey_text() == "" and d.save_button.isEnabled()
    assert not d.then.isEnabled() and d.then.currentData() == "show"
    assert [d.then.itemText(i) for i in range(2)] == ["Show result", "Replace selection"]
    assert not d.remove_button.isVisible()
    assert HELP == (
        "Global shortcuts work in every program and override that program's own shortcut."
    )


def test_saving_without_changes_keeps_no_shortcut_and_default_model(qtbot):
    d = make(qtbot, models=[])
    d.save_button.click()
    assert d.answer == ActionOptions(None, "")


def test_recording_a_usable_shortcut_returns_it(qtbot):
    d = make(qtbot, models=[])
    d.show()
    d.keys.setKeySequence(QKeySequence("Ctrl+Shift+K"))
    assert d.save_button.isEnabled() and d.then.isEnabled() and not d.problem.isVisible()
    assert d.remove_button.isVisible()
    d.then.setCurrentIndex(1)
    d.save_button.click()
    assert d.answer == ActionOptions(ActionHotkey("ctrl+shift+k", "replace"), "")


def test_a_shortcut_grifo_cannot_use_says_why_and_blocks_save(qtbot):
    d = make(qtbot, models=[])
    d.show()
    d.keys.setKeySequence(QKeySequence("Ctrl+,"))
    assert not d.save_button.isEnabled() and not d.then.isEnabled()
    assert d.problem.isVisible() and d.problem.text() == UNSUPPORTED


def test_remove_shortcut_clears_it_and_save_returns_none(qtbot):
    d = make(qtbot, ActionOptions(ActionHotkey("ctrl+shift+k", "replace")), models=[])
    d.show()
    assert d.hotkey_text() == "ctrl+shift+k" and d.then.currentData() == "replace"
    d.remove_button.click()
    assert d.hotkey_text() == "" and not d.remove_button.isVisible()
    assert d.isVisible()  # removing only clears the field
    d.save_button.click()
    assert d.answer == ActionOptions(None, "")


def test_cancel_has_no_answer(qtbot):
    d = make(qtbot, models=[])
    d.cancel_button.click()
    assert d.answer is None


# --- model (ChatGPT) ---------------------------------------------------------------------


def test_chatgpt_models_list_default_first_with_the_current_selected(qtbot):
    d = make(qtbot, ActionOptions(model="gpt-6.1-terra"), models=MODELS)
    assert d.model_field is None
    assert items(d.model_box) == [
        (DEFAULT_MODEL, ""),
        ("GPT-6.2-Sol", "gpt-6.2-sol"),
        ("GPT-6.1 Terra", "gpt-6.1-terra"),
    ]
    assert d.model_box.currentData() == "gpt-6.1-terra"


def test_choosing_a_model_returns_it_and_default_returns_empty(qtbot):
    d = make(qtbot, models=MODELS)
    d.model_box.setCurrentIndex(1)
    d.save_button.click()
    assert d.answer == ActionOptions(None, "gpt-6.2-sol")
    d2 = make(qtbot, ActionOptions(model="gpt-6.2-sol"), models=MODELS)
    d2.model_box.setCurrentIndex(0)
    d2.save_button.click()
    assert d2.answer.model == ""


def test_a_saved_model_missing_from_the_list_is_kept(qtbot):
    d = make(qtbot, ActionOptions(model="gpt-old"), models=MODELS)
    assert items(d.model_box)[-1] == ("gpt-old", "gpt-old")
    assert d.model_box.currentData() == "gpt-old"


def test_models_load_in_the_background(qtbot):
    gate = threading.Event()
    remembered = []

    def load():
        gate.wait(5)
        return MODELS

    d = make(
        qtbot,
        ActionOptions(model="gpt-6.1-terra"),
        load_models=load,
        on_models=remembered.append,
    )
    assert items(d.model_box) == [(DEFAULT_MODEL, ""), ("gpt-6.1-terra", "gpt-6.1-terra")]
    assert d.model_box.currentData() == "gpt-6.1-terra"
    gate.set()
    qtbot.waitUntil(lambda: d.model_box.count() == 3)
    assert d.model_box.currentData() == "gpt-6.1-terra"
    assert remembered == [MODELS]


def test_models_load_without_anyone_to_remember_them(qtbot):
    d = make(qtbot, load_models=lambda: MODELS)
    qtbot.waitUntil(lambda: d.model_box.count() == 3)


def test_ai_actions_say_they_use_the_ai(qtbot):
    assert make(qtbot, models=[]).kind.text().startswith("AI")


def test_cached_models_are_not_loaded_again(qtbot):
    calls = []
    d = make(qtbot, models=MODELS, load_models=lambda: calls.append(1) or MODELS)
    assert d.model_box.count() == 3
    qtbot.wait(50)
    assert calls == []


def test_a_failed_model_list_keeps_default_and_the_saved_model(qtbot, caplog):
    caplog.set_level("INFO")

    def load():
        raise OSError("offline SECRET")

    d = make(qtbot, ActionOptions(model="gpt-6.2-sol"), load_models=load)
    qtbot.waitUntil(lambda: "Could not list the models" in caplog.text)
    assert items(d.model_box) == [(DEFAULT_MODEL, ""), ("gpt-6.2-sol", "gpt-6.2-sol")]
    assert "SECRET" not in caplog.text
    d.save_button.click()
    assert d.answer.model == "gpt-6.2-sol"


def test_a_model_list_arriving_after_closing_is_ignored(qtbot):
    remembered = []
    d = make(qtbot, models=[], on_models=remembered.append)
    d.cancel_button.click()
    d._models_loaded(MODELS)
    assert remembered == [MODELS]
    assert d.model_box.count() == 1


# --- model (compatible) and local actions ------------------------------------------------


def test_compatible_provider_types_the_model(qtbot):
    d = make(qtbot, ActionOptions(model="llama3"), provider="compatible")
    assert d.model_box is None
    assert d.model_field.text() == "llama3"
    assert d.model_field.placeholderText() == DEFAULT_MODEL_HINT
    d.model_field.setText("  qwen  ")
    d.save_button.click()
    assert d.answer == ActionOptions(None, "qwen")


def test_local_actions_have_no_model(qtbot):
    d = make(qtbot, uses_ai=False, load_models=lambda: pytest.fail("no list for local"))
    assert d.model_box is None and d.model_field is None
    assert d.model_text() == "" and d.kind.text().startswith("Local")
    d.save_button.click()
    assert d.answer == ActionOptions(None, "")


# --- ask_for_options ---------------------------------------------------------------------


def _answer(button):
    def press():
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, ActionOptionsDialog) and widget.isVisible():
                widget.keys.setKeySequence(QKeySequence("Alt+F12"))
                getattr(widget, button).click()

    QTimer.singleShot(0, press)


def test_ask_for_options_returns_the_answer_or_none(qtbot):
    _answer("save_button")
    answer = ask_for_options("Fix text", ActionOptions(), valid, None, models=[])
    assert answer == ActionOptions(ActionHotkey("alt+f12"), "")
    _answer("cancel_button")
    assert ask_for_options("Fix text", ActionOptions(), valid, None, models=[]) is None


def test_show_in_bar_starts_as_saved_and_is_answered(qtbot):
    from grifo.ui.settings.options_dialog import IN_BAR

    dialog = make(qtbot, ActionOptions(None, "", in_bar=True))
    assert dialog.in_bar.text() == IN_BAR and dialog.in_bar.isChecked()
    dialog.in_bar.setChecked(False)
    dialog._save()
    assert dialog.answer == ActionOptions(None, "", in_bar=False)


def test_a_full_bar_cannot_take_one_more(qtbot):
    from grifo.core.bar import BAR_FULL

    dialog = make(qtbot, bar_full=True)
    assert not dialog.in_bar.isEnabled() and not dialog.bar_full.isHidden()
    assert dialog.bar_full.text() == BAR_FULL


def test_an_action_in_a_full_bar_can_still_leave_it(qtbot):
    dialog = make(qtbot, ActionOptions(in_bar=True), bar_full=True)
    assert dialog.in_bar.isEnabled() and dialog.bar_full.isHidden()
