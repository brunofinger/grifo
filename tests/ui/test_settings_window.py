import threading
import types

import httpx
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QLabel, QLineEdit

from grifo.adapters.ai.chatgpt_auth import AuthError, SignInResult
from grifo.adapters.storage import config
from grifo.adapters.storage.config import Settings
from grifo.adapters.storage.vault import ChatGPTTokens, PlainCipher, SecretStore
from grifo.core.screen import NO_OCR_LANGUAGE
from grifo.core.shortcuts import PALETTE, SCREEN_TEXT, ActionHotkey
from grifo.services.settings_service import SettingsService
from grifo.services.speech import NO_VOICE
from grifo.ui.settings.welcome import BODY, TITLE, ChatGPTWelcome
from grifo.ui.settings.window import (
    ENV_KEY_TEXT,
    ONE_LANGUAGE_HELP,
    UNSAVED_TEXT,
    VOICE_HELP,
    WAITING,
    SettingsWindow,
)

MODELS = [
    {"slug": "gpt-5", "display_name": "GPT-5", "visibility": "list"},
    {"slug": "gpt-5-mini", "display_name": "GPT-5 mini", "visibility": "list"},
]


def tokens(client_id="oaiapp_1"):
    return ChatGPTTokens(client_id, "acc", "ref", "id", 9e12, "s")


class FakeAuth:
    def __init__(self):
        self.email = "a@b.c"
        self.wait_for_cancel = False
        self.calls, self.revoked = [], 0

    def sign_in(self, client, store, *, cancel, **kwargs):
        self.calls.append(kwargs)
        if self.wait_for_cancel:
            assert cancel.wait(5)
            raise AuthError("Sign-in cancelled.")
        store.set_chatgpt(tokens())
        return SignInResult(tokens(), self.email, "oaiapp_1")

    def revoke(self, client, store):
        self.revoked += 1
        store.set_chatgpt(None)


class FakeApi:
    def __init__(self):
        self.models_status = 200
        self.chat_answer = "OK"
        self.gate = None

    def __call__(self, request):
        if self.gate is not None:
            self.gate.wait(5)
        if request.url.path == "/v1/models":
            return httpx.Response(self.models_status, json={"models": MODELS})
        if request.url.path.endswith("/chat/completions"):
            if self.chat_answer is None:
                return httpx.Response(401, json={"error": {"message": "bad key"}})
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        return httpx.Response(404)


@pytest.fixture
def store(tmp_path):
    return SecretStore(tmp_path / "vault.bin", PlainCipher())


@pytest.fixture
def path(tmp_path):
    return tmp_path / "settings.json"


@pytest.fixture
def auth():
    return FakeAuth()


@pytest.fixture
def fake_api():
    return FakeApi()


@pytest.fixture
def urls():
    return []


@pytest.fixture
def asks():
    """Answers to "Save your changes?" (`answer`) and how many times it was asked."""
    return types.SimpleNamespace(answer="discard", count=0)


@pytest.fixture
def make(qtbot, store, path, auth, fake_api, urls, asks):
    def ask():
        asks.count += 1
        return asks.answer

    def _make(environ=None, settings=None, text_languages=None, voices=None):
        if settings is not None:
            config.save(settings, path)
        service = SettingsService(
            store,
            httpx.Client(transport=httpx.MockTransport(fake_api)),
            path,
            environ=environ or {},
            sign_in_fn=auth.sign_in,
            revoke_fn=auth.revoke,
        )
        w = SettingsWindow(
            service, urls.append, ask_to_save=ask, text_languages=text_languages, voices=voices
        )
        qtbot.addWidget(w)
        w.show()
        return w

    return _make


def sign_in(w, qtbot):
    qtbot.mouseClick(w.continue_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: w.account_pages.currentIndex() == 1)
    qtbot.waitUntil(lambda: w.model.count() > 0)


def test_provider_switch_shows_one_section(make):
    w = make()
    w.tabs.setCurrentWidget(w.ai_tab)
    assert w.provider.currentText() == "ChatGPT (uses your plan)"
    assert w.chatgpt_box.isVisible() and not w.compatible_box.isVisible()
    w.provider.setCurrentIndex(1)
    assert w.provider.currentText() == "OpenAI-compatible API"
    assert w.compatible_box.isVisible() and not w.chatgpt_box.isVisible()
    for widget in (w.base_url, w.ai_model, w.api_key):
        assert widget.isVisible()
    w.provider.setCurrentIndex(0)
    assert w.chatgpt_box.isVisible() and not w.compatible_box.isVisible()


def test_opens_on_the_saved_provider(make):
    w = make(settings=Settings(ai_provider="compatible", ai_model="llama3"))
    assert w.provider_key() == "compatible" and w.ai_model.text() == "llama3"


def test_signed_out_shows_continue_with_chatgpt(make):
    w = make()
    w.tabs.setCurrentWidget(w.ai_tab)
    assert w.account_pages.currentIndex() == 0
    assert w.continue_button.isVisible()
    assert w.continue_button.text() == "Continue with ChatGPT"
    assert not w.waiting.isVisible() and not w.cancel_sign_in.isVisible()


def test_sign_in_waits_and_cancel_interrupts(make, qtbot, auth):
    auth.wait_for_cancel = True
    w = make()
    w.tabs.setCurrentWidget(w.ai_tab)
    qtbot.mouseClick(w.continue_button, Qt.MouseButton.LeftButton)
    assert w.waiting.isVisible() and w.waiting.text() == WAITING
    assert w.cancel_sign_in.isVisible() and not w.continue_button.isVisible()
    qtbot.mouseClick(w.cancel_sign_in, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: w.continue_button.isVisible())
    assert w.sign_in_error.text() == "Sign-in cancelled."
    assert w.account_pages.currentIndex() == 0


def test_cancel_without_sign_in_is_harmless(make):
    w = make()
    w._cancel_sign_in()
    assert w.account_pages.currentIndex() == 0


def test_sign_in_ok_shows_account_and_models(make, qtbot):
    w = make()
    w.tabs.setCurrentWidget(w.ai_tab)
    sign_in(w, qtbot)
    assert w.signed_in_label.text() == "Signed in as a@b.c"
    assert [w.model.itemText(i) for i in range(w.model.count())] == ["GPT-5", "GPT-5 mini"]
    assert w.usage_button.isVisible() and w.sign_out_button.isVisible()


def test_usage_link_opens_usage_page(make, qtbot, urls):
    w = make()
    sign_in(w, qtbot)
    w.welcome.accept()
    qtbot.mouseClick(w.usage_button, Qt.MouseButton.LeftButton)
    assert urls == ["https://chatgpt.com/settings/usage"]


def test_signed_in_without_email(make, qtbot, auth):
    auth.email = ""
    w = make()
    sign_in(w, qtbot)
    assert w.signed_in_label.text() == "Signed in"


def test_welcome_once_only(make, qtbot, path):
    w = make()
    sign_in(w, qtbot)
    assert isinstance(w.welcome, ChatGPTWelcome)
    assert w.welcome.windowTitle() == TITLE
    qtbot.mouseClick(w.welcome.got_it, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: w.welcome is None)
    assert config.load(path).chatgpt_welcome_shown is True
    qtbot.mouseClick(w.sign_out_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: w.account_pages.currentIndex() == 0)
    sign_in(w, qtbot)
    assert w.welcome is None


def test_welcome_text_and_manage_usage(qtbot, urls):
    dialog = ChatGPTWelcome(urls.append)
    qtbot.addWidget(dialog)
    assert dialog.got_it.text() == "Got it" and dialog.manage_usage.text() == "Manage usage"
    labels = [label.text() for label in dialog.findChildren(QLabel)]
    assert TITLE in labels and BODY in labels
    dialog.open()
    qtbot.mouseClick(dialog.manage_usage, Qt.MouseButton.LeftButton)
    assert urls == ["https://chatgpt.com/settings/usage"]
    assert not dialog.isVisible()


def test_sign_out_revokes_and_returns_to_signed_out(make, qtbot, auth):
    w = make()
    sign_in(w, qtbot)
    qtbot.mouseClick(w.sign_out_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: w.account_pages.currentIndex() == 0)
    assert auth.revoked == 1
    assert w.model.count() == 0 and w.sign_out_button.isEnabled()


def test_sign_out_failure_still_shows_signed_out(make, qtbot, auth):
    w = make()
    sign_in(w, qtbot)

    def boom(client, store):
        raise OSError("disk")

    w._service._revoke = boom
    qtbot.mouseClick(w.sign_out_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: w.account_pages.currentIndex() == 0)


def test_opens_signed_in_and_keeps_saved_model(make, qtbot, store):
    store.set_chatgpt(tokens())
    w = make(settings=Settings(chatgpt_email="a@b.c", chatgpt_model="gpt-5-mini"))
    assert w.account_pages.currentIndex() == 1
    qtbot.waitUntil(lambda: w.model.count() == 2)
    assert w.model.currentData() == "gpt-5-mini"
    assert w.draft().chatgpt_model == "gpt-5-mini"


def test_refresh_keeps_current_choice(make, qtbot, store):
    store.set_chatgpt(tokens())
    w = make()
    qtbot.waitUntil(lambda: w.model.count() == 2)
    w.model.setCurrentIndex(1)
    qtbot.mouseClick(w.refresh_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: w.refresh_button.isEnabled())
    assert w.model.currentData() == "gpt-5-mini"


def test_saved_model_missing_selects_first(make, qtbot, store):
    store.set_chatgpt(tokens())
    w = make(settings=Settings(chatgpt_model="gone"))
    qtbot.waitUntil(lambda: w.model.count() == 2)
    assert w.model.currentData() == "gpt-5"


def test_model_list_error_is_shown(make, qtbot, store, fake_api):
    store.set_chatgpt(tokens())
    fake_api.models_status = 500
    w = make()
    qtbot.waitUntil(lambda: w.models_error.text() != "")
    assert "500" in w.models_error.text()
    assert w.refresh_button.isEnabled()


def test_unexpected_error_is_generic(make, qtbot, store, caplog):
    store.set_chatgpt(tokens())
    w = make()
    qtbot.waitUntil(lambda: w.model.count() == 2)

    def boom():
        raise RuntimeError("token=SECRET")

    w._service.list_models = boom
    qtbot.mouseClick(w.refresh_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: w.models_error.text() != "")
    assert w.models_error.text() == "Something went wrong. Try again."
    assert "SECRET" not in caplog.text and "RuntimeError" in caplog.text


def test_api_key_is_a_password_with_show(make, qtbot, store):
    store.set_api_key("saved-key")
    w = make(settings=Settings(ai_provider="compatible"))
    assert w.api_key.echoMode() == QLineEdit.EchoMode.Password
    assert w.api_key.text() == "saved-key"
    qtbot.mouseClick(w.show_key, Qt.MouseButton.LeftButton)
    assert w.api_key.echoMode() == QLineEdit.EchoMode.Normal and w.show_key.text() == "Hide"
    qtbot.mouseClick(w.show_key, Qt.MouseButton.LeftButton)
    assert w.api_key.echoMode() == QLineEdit.EchoMode.Password and w.show_key.text() == "Show"


def test_env_key_disables_field_and_save_does_not_store(make, qtbot, store):
    store.set_api_key("old")
    w = make(environ={"GRIFO_AI_API_KEY": "env-key"}, settings=Settings(ai_provider="compatible"))
    assert not w.api_key.isEnabled() and not w.show_key.isEnabled()
    assert w.api_key.placeholderText() == ENV_KEY_TEXT
    assert w.api_key.text() == ""
    qtbot.mouseClick(w.save_button, Qt.MouseButton.LeftButton)
    assert store.get_api_key({}) == "old"


def test_languages_add_and_remove(make, qtbot):
    w = make(settings=Settings(languages=["English"]))

    def items():
        return [w.languages.item(i).text() for i in range(w.languages.count())]

    qtbot.keyClicks(w.new_language, " French ")
    qtbot.mouseClick(w.add_language_button, Qt.MouseButton.LeftButton)
    assert items() == ["English", "French"] and w.new_language.text() == ""
    qtbot.keyClicks(w.new_language, "english")
    qtbot.keyClick(w.new_language, Qt.Key.Key_Return)
    assert items() == ["English", "French"]
    qtbot.mouseClick(w.add_language_button, Qt.MouseButton.LeftButton)  # empty
    assert items() == ["English", "French"]
    w.languages.setCurrentRow(0)
    qtbot.mouseClick(w.remove_language_button, Qt.MouseButton.LeftButton)
    assert items() == ["French"] and w.draft().languages == ["French"]


def test_remove_without_selection_does_nothing(make, qtbot):
    w = make(settings=Settings(languages=["English"]))
    w.languages.setCurrentRow(-1)
    qtbot.mouseClick(w.remove_language_button, Qt.MouseButton.LeftButton)
    assert w.languages.count() == 1


def test_invalid_shortcut_disables_save(make, qtbot):
    w = make()
    w.hotkey.setText("ctrl+")
    assert not w.save_button.isEnabled()
    assert w.hotkey_error.isVisible() and w.hotkey_error.text() == "Invalid shortcut"
    w.hotkey.setText("ctrl+shift+g")
    assert w.save_button.isEnabled() and not w.hotkey_error.isVisible()


def test_test_connection_compatible(make, qtbot, fake_api):
    fake_api.gate = threading.Event()
    w = make(settings=Settings(ai_provider="compatible"))
    w.base_url.setText("http://localhost:11434/v1")
    w.ai_model.setText("llama3")
    qtbot.mouseClick(w.test_button, Qt.MouseButton.LeftButton)
    assert w.test_status.text() == "Testing…" and not w.test_button.isEnabled()
    fake_api.gate.set()
    qtbot.waitUntil(lambda: w.test_status.text() == "Connection OK")
    assert w.test_button.isEnabled()


def test_test_connection_error(make, qtbot, fake_api):
    fake_api.chat_answer = None
    w = make(settings=Settings(ai_provider="compatible"))
    w.base_url.setText("http://x/v1")
    w.ai_model.setText("m")
    qtbot.mouseClick(w.test_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: w.test_status.text() not in ("", "Testing…"))
    assert w.test_status.text() == "The AI returned error 401: bad key"


def test_test_connection_chatgpt_signed_out(make, qtbot):
    w = make()
    qtbot.mouseClick(w.test_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: w.test_status.text() not in ("", "Testing…"))
    assert w.test_status.text() == "Sign in with ChatGPT in Settings"


def test_save_calls_save_with_new_values(make, qtbot, path, store):
    w = make()
    calls = []
    original = w._service.save
    w._service.save = lambda new, key: (calls.append((new, key)), original(new, key))
    w.provider.setCurrentIndex(1)
    w.base_url.setText("http://localhost:11434/v1")
    w.ai_model.setText("llama3")
    w.api_key.setText("typed")
    w.hotkey.setText("ctrl+shift+g")
    w.start_with_windows.setChecked(True)
    qtbot.mouseClick(w.save_button, Qt.MouseButton.LeftButton)
    new, key = calls[0]
    assert key == "typed"
    assert (new.ai_provider, new.ai_base_url, new.ai_model) == (
        "compatible",
        "http://localhost:11434/v1",
        "llama3",
    )
    assert new.hotkey == "ctrl+shift+g" and new.start_with_windows is True
    assert config.load(path).ai_model == "llama3"
    assert store.get_api_key({}) == "typed"
    assert not w.isVisible()


def test_save_failure_stays_open(make, qtbot):
    w = make()

    def fail(new, key):
        raise OSError("read-only disk")

    w._service.save = fail
    qtbot.mouseClick(w.save_button, Qt.MouseButton.LeftButton)
    assert w.isVisible() and w.save_error.isVisible()
    assert w.save_error.text() == "Could not save: read-only disk"


def test_cancel_closes_without_saving(make, qtbot, path):
    w = make()
    w.ai_model.setText("changed")
    qtbot.mouseClick(w.cancel_button, Qt.MouseButton.LeftButton)
    assert not w.isVisible()
    assert config.load(path).ai_model == ""


def test_title_bar_follows_the_theme(qtbot, store, path, fake_api):
    seen = []
    service = SettingsService(
        store, httpx.Client(transport=httpx.MockTransport(fake_api)), path, environ={}
    )
    w = SettingsWindow(service, lambda url: None, title_bar=lambda h, d: seen.append((h, d)))
    qtbot.addWidget(w)
    assert len(seen) == 1 and isinstance(seen[0][0], int) and seen[0][1] is False
    assert w.objectName() == "settings"


def test_bug_closed_settings_window_is_not_kept_alive_by_its_own_signals(
    qapp, store, path, auth, fake_api, urls
):
    # See the palette test of the same name: a self-capturing lambda leaked every window.
    import gc
    import weakref

    service = SettingsService(
        store,
        httpx.Client(transport=httpx.MockTransport(fake_api)),
        path,
        environ={},
        sign_in_fn=auth.sign_in,
        revoke_fn=auth.revoke,
    )
    w = SettingsWindow(service, urls.append)
    w.show()
    w.close()
    ref = weakref.ref(w)
    del w
    gc.collect()
    assert ref() is None


# --- closing with unsaved changes ------------------------------------------------------


def test_closing_without_changes_does_not_ask(make, asks):
    w = make()
    w.close()
    assert not w.isVisible() and asks.count == 0


def test_bug_closing_with_unsaved_changes_asks_and_can_save(make, asks, path):
    # Closing Settings with the window's X used to drop the edits without a word, so a
    # changed shortcut was silently lost.
    w = make()
    w.hotkey.setText("ctrl+shift+k")
    asks.answer = "save"
    w.close()
    assert asks.count == 1 and not w.isVisible()
    assert config.load(path).hotkey == "ctrl+shift+k"


def test_discarding_unsaved_changes_closes_without_saving(make, asks, path):
    w = make()
    w.start_with_windows.setChecked(True)
    w.close()
    assert asks.count == 1 and not w.isVisible()
    assert config.load(path).start_with_windows is False


def test_cancelling_the_question_keeps_the_window_and_the_edits(make, asks, path):
    w = make()
    w.ai_model.setText("llama3")
    asks.answer = "cancel"
    w.close()
    assert w.isVisible() and w.ai_model.text() == "llama3"
    assert config.load(path).ai_model == ""


def test_saving_from_the_question_can_fail_and_stays_open(make, asks, path):
    w = make()
    w.hotkey.setText("ctrl+")
    asks.answer = "save"
    w.close()
    assert w.isVisible() and w.save_error.isVisible()
    assert config.load(path).hotkey == "ctrl+alt+space"


@pytest.mark.parametrize(
    "edit",
    [
        lambda w: w.provider.setCurrentIndex(1),
        lambda w: w.base_url.setText("http://localhost:11434/v1"),
        lambda w: (w.new_language.setText("French"), w.add_language_button.click()),
        lambda w: w.api_key.setText("typed-key"),
    ],
)
def test_each_edit_counts_as_a_change(make, asks, edit):
    w = make()
    edit(w)
    assert w.has_unsaved_changes()


def test_whitespace_only_edits_do_not_count(make):
    w = make()
    w.hotkey.setText(" ctrl+alt+space ")
    w.ai_model.setText("  ")
    assert not w.has_unsaved_changes()


def test_cancel_button_discards_without_asking(make, qtbot, asks, path):
    w = make()
    w.hotkey.setText("ctrl+shift+k")
    qtbot.mouseClick(w.cancel_button, Qt.MouseButton.LeftButton)
    assert not w.isVisible() and asks.count == 0
    assert config.load(path).hotkey == "ctrl+alt+space"


def test_save_button_closes_without_asking(make, qtbot, asks):
    w = make()
    w.hotkey.setText("ctrl+shift+k")
    qtbot.mouseClick(w.save_button, Qt.MouseButton.LeftButton)
    assert not w.isVisible() and asks.count == 0


def test_close_quietly_drops_edits_without_asking(make, asks):
    w = make()
    w.hotkey.setText("ctrl+shift+k")
    w.close_quietly()
    assert not w.isVisible() and asks.count == 0


def test_models_loaded_after_sign_in_are_not_a_change(make, qtbot, asks):
    w = make()
    sign_in(w, qtbot)
    assert w.model.count() > 0
    assert not w.has_unsaved_changes()
    w.model.setCurrentIndex(w.model.count() - 1)
    assert w.has_unsaved_changes() == (w.model.count() > 1)


def test_default_question_offers_save_discard_and_cancel(qapp, store, path, auth, fake_api, urls):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    service = SettingsService(
        store,
        httpx.Client(transport=httpx.MockTransport(fake_api)),
        path,
        environ={},
        sign_in_fn=auth.sign_in,
        revoke_fn=auth.revoke,
    )
    w = SettingsWindow(service, urls.append)
    w.show()
    w.hotkey.setText("ctrl+shift+k")
    seen = {}

    def answer():
        box = QApplication.activeModalWidget()
        seen["text"] = box.text()
        seen["buttons"] = [b.text().replace("&", "") for b in box.buttons()]
        box.button(QMessageBox.StandardButton.Discard).click()

    QTimer.singleShot(0, answer)
    w.close()
    assert not w.isVisible()
    assert seen["text"] == UNSAVED_TEXT
    assert {"Save", "Cancel"} <= set(seen["buttons"]) and len(seen["buttons"]) == 3
    w.deleteLater()


def test_settings_are_split_in_general_ai_and_actions_tabs(make):
    w = make()
    assert [w.tabs.tabText(i) for i in range(w.tabs.count())] == ["General", "AI", "Actions"]
    assert w.tabs.currentWidget() is w.general_tab
    assert w.hotkey.isVisible() and not w.provider.isVisible()
    assert w.save_button.isVisible() and w.cancel_button.isVisible()
    w.tabs.setCurrentWidget(w.ai_tab)
    assert w.provider.isVisible() and w.test_button.isVisible() and not w.hotkey.isVisible()
    assert w.save_button.isVisible() and w.cancel_button.isVisible()


def test_hotkey_problem_switches_to_the_general_tab(make):
    w = make()
    w.tabs.setCurrentWidget(w.ai_tab)
    w.show_hotkey_problem("Another program already uses this shortcut")
    assert w.tabs.currentWidget() is w.general_tab
    assert w.hotkey_error.isVisible()


def test_actions_tab_lists_actions_with_unsaved_languages(make, qtbot):
    w = make(settings=Settings(languages=["English"]))
    assert "ai_translate:French" not in w.actions_tab.items
    w.new_language.setText("French")
    w.add_language_button.click()
    w.tabs.setCurrentWidget(w.actions_tab)
    item = w.actions_tab.items["ai_translate:French"]
    assert item.isVisible() and not item.favorite


def test_stars_save_at_once_and_are_not_unsaved_changes(make, qtbot, path, asks):
    w = make()
    w.tabs.setCurrentWidget(w.actions_tab)
    qtbot.mouseClick(w.actions_tab.items["ai_fix"].star, Qt.MouseButton.LeftButton)
    assert config.load(path).favorites == ["ai_fix"]
    assert not w.has_unsaved_changes()
    qtbot.mouseClick(w.cancel_button, Qt.MouseButton.LeftButton)
    assert config.load(path).favorites == ["ai_fix"] and asks.count == 0


def test_save_keeps_stars_and_drops_favorites_of_removed_languages(make, qtbot, path):
    w = make(settings=Settings(languages=["English", "French"], favorites=["ai_fix"]))
    w.tabs.setCurrentWidget(w.actions_tab)
    qtbot.mouseClick(w.actions_tab.items["ai_translate:French"].star, Qt.MouseButton.LeftButton)
    w.tabs.setCurrentWidget(w.general_tab)
    w.languages.setCurrentRow(1)
    w.remove_language_button.click()
    qtbot.mouseClick(w.save_button, Qt.MouseButton.LeftButton)
    assert config.load(path).favorites == ["ai_fix"]


def test_coming_to_the_front_reloads_favorites_set_in_the_palette(make, qtbot):
    from PySide6.QtCore import QEvent

    w = make()
    w._service.set_favorites(["uppercase"])  # Ctrl+D in the palette
    assert not w.actions_tab.items["uppercase"].favorite
    w.isActiveWindow = lambda: False  # going to the back: nothing to reload
    w.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert not w.actions_tab.items["uppercase"].favorite
    w.isActiveWindow = lambda: True
    w.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert w.actions_tab.items["uppercase"].favorite


def test_custom_actions_save_at_once_and_are_not_unsaved_changes(make, path, asks, qtbot):
    from grifo.ui.settings.action_dialog import ActionFields

    w = make()
    w.actions_tab._ask_fields = lambda action, parent, link=False: ActionFields(
        "Bullets", "", "Do it", "wand"
    )
    w.tabs.setCurrentWidget(w.actions_tab)
    qtbot.mouseClick(w.actions_tab.new_button, Qt.MouseButton.LeftButton)
    assert [a.name for a in config.load(path).custom_actions][-1] == "Bullets"
    assert not w.has_unsaved_changes()


def _answer_shortcut(w, *answers):
    from grifo.ui.settings.options_dialog import ActionOptions

    queue = list(answers)

    def ask(name, current, valid, parent, **kwargs):
        answer = queue.pop(0)
        return ActionOptions(answer if answer.hotkey else None, current.model)

    w.actions_tab._ask_options = ask


def test_setting_an_action_shortcut_is_saved_with_save(make, qtbot, path):
    from grifo.core.shortcuts import ActionHotkey

    w = make()
    _answer_shortcut(w, ActionHotkey("ctrl+shift+k", "replace"))
    w.tabs.setCurrentWidget(w.actions_tab)
    qtbot.mouseClick(w.actions_tab.items["ai_fix"], Qt.MouseButton.LeftButton, pos=QPoint(60, 10))
    assert w.draft().action_hotkeys == {"ai_fix": ActionHotkey("ctrl+shift+k", "replace")}
    assert w.has_unsaved_changes() and config.load(path).action_hotkeys == {}
    qtbot.mouseClick(w.save_button, Qt.MouseButton.LeftButton)
    assert config.load(path).action_hotkeys == {"ai_fix": ActionHotkey("ctrl+shift+k", "replace")}


def test_clashing_shortcuts_show_on_both_sides_and_block_save(make, qtbot):
    from grifo.core.shortcuts import ActionHotkey

    w = make()
    _answer_shortcut(w, ActionHotkey("shift+ctrl+k"), ActionHotkey("ctrl+shift+k"))
    w.actions_tab.edit_options("ai_fix")
    assert w.save_button.isEnabled()
    w.actions_tab.edit_options("uppercase")
    tab = w.actions_tab
    assert tab.items["ai_fix"].problem.text() == "Already used by Uppercase"
    assert tab.items["uppercase"].problem.text() == "Already used by Fix text"
    assert not w.save_button.isEnabled()
    w.hotkey.setText("ctrl+shift+k")  # the palette joins the clash
    assert w.hotkey_error.text() == "Already used by Fix text"
    w.hotkey.setText("ctrl+alt+space")
    _answer_shortcut(w, ActionHotkey(""))
    tab.edit_options("uppercase")  # fixing one side re-enables Save
    assert w.save_button.isEnabled() and not tab.items["ai_fix"].problem.isVisible()


def test_saved_problems_show_when_the_window_opens(make):
    from grifo.core.shortcuts import ActionHotkey

    w = make(settings=Settings(action_hotkeys={"ai_fix": ActionHotkey("ctrl+alt+space")}))
    assert w.actions_tab.items["ai_fix"].problem.text() == "Already used by the palette"
    assert w.hotkey_error.text() == "Already used by Fix text"
    assert not w.save_button.isEnabled()


def test_removing_a_language_drops_its_shortcut_problem(make):
    from grifo.core.shortcuts import ActionHotkey

    w = make(
        settings=Settings(
            languages=["English", "French"],
            action_hotkeys={"ai_translate:French": ActionHotkey("ctrl+alt+space")},
        )
    )
    assert not w.save_button.isEnabled()
    w.languages.setCurrentRow(1)
    w.remove_language_button.click()
    assert w.save_button.isEnabled() and "ai_translate:French" not in w.actions_tab.items


def test_a_refused_save_shows_the_reason_next_to_the_shortcut(make, monkeypatch):
    from grifo.core.actions import ActionError

    w = make()

    def refuse(settings, key):
        raise ActionError("Fix text: Already used by the palette")

    monkeypatch.setattr(w._service, "save", refuse)
    w.tabs.setCurrentWidget(w.ai_tab)
    w.save_button.click()
    assert w.isVisible() and w.tabs.currentWidget() is w.general_tab
    assert w.hotkey_error.text() == "Fix text: Already used by the palette"


def test_no_action_problems_keeps_the_current_tab(make):
    w = make()
    w.tabs.setCurrentWidget(w.ai_tab)
    w.show_hotkey_problems({})
    assert w.tabs.currentWidget() is w.ai_tab


# --- text from the screen ----------------------------------------------------------------

ENGLISH, PORTUGUESE = ("en-US", "English (United States)"), ("pt-BR", "Portuguese (Brazil)")


def language_choices(w):
    return [w.text_language.itemText(i) for i in range(w.text_language.count())]


def test_text_from_screen_settings_are_saved(make, path):
    w = make(text_languages=[ENGLISH, PORTUGUESE])
    assert w.screen_hotkey.text() == "" and not w.has_unsaved_changes()
    assert language_choices(w) == ["Automatic", ENGLISH[1], PORTUGUESE[1]]
    assert w.text_language.currentText() == "Automatic"
    assert not w.text_language_help.isVisible()
    w.text_language.setCurrentIndex(2)
    assert w.has_unsaved_changes()
    w.text_language.setCurrentIndex(0)
    w.screen_hotkey.setText(" ctrl+shift+o ")
    assert w.has_unsaved_changes()
    w.text_language.setCurrentIndex(2)
    w.save_button.click()
    saved = config.load(path)
    assert saved.screen_hotkey == "ctrl+shift+o" and saved.ocr_language == "pt-BR"


def test_saved_text_from_screen_settings_are_shown(make):
    saved = Settings(screen_hotkey="ctrl+shift+o", ocr_language="PT-br")
    w = make(settings=saved, text_languages=[ENGLISH, PORTUGUESE])
    assert w.screen_hotkey.text() == "ctrl+shift+o"
    assert w.text_language.currentText() == PORTUGUESE[1] and w.text_language.count() == 3


@pytest.mark.parametrize(
    ("installed", "help_text"), [([ENGLISH], ONE_LANGUAGE_HELP), ([], NO_OCR_LANGUAGE)]
)
def test_few_text_languages_say_how_to_add_one(make, installed, help_text):
    w = make(text_languages=installed)
    assert w.text_language_help.isVisible() and w.text_language_help.text() == help_text


@pytest.mark.parametrize(
    ("installed", "shown"), [([ENGLISH], "pt-BR (not installed)"), (None, "pt-BR")]
)
def test_a_missing_text_language_is_kept(make, path, installed, shown):
    w = make(settings=Settings(ocr_language="pt-BR"), text_languages=installed)
    assert w.text_language.currentText() == shown
    w.save_button.click()
    assert config.load(path).ocr_language == "pt-BR"


def test_text_from_screen_shortcut_problems_block_save(make):
    w = make(settings=Settings(action_hotkeys={"ai_fix": ActionHotkey("ctrl+shift+k")}))
    w.screen_hotkey.setText("ctrl+")
    assert w.screen_hotkey_error.isVisible() and not w.save_button.isEnabled()
    assert w.screen_hotkey_error.text() == "Invalid shortcut"
    w.screen_hotkey.setText("ctrl+alt+space")
    assert w.screen_hotkey_error.text() == "Already used by the palette"
    assert w.hotkey_error.text() == "Already used by Text from screen"
    w.screen_hotkey.setText("ctrl+shift+k")
    assert w.screen_hotkey_error.text() == "Already used by Fix text"
    problem = w.actions_tab.items["ai_fix"].problem
    assert problem.text() == "Already used by Text from screen"
    assert not w.hotkey_error.isVisible() and not w.save_button.isEnabled()
    w.screen_hotkey.clear()
    assert w.save_button.isEnabled() and not w.screen_hotkey_error.isVisible()


def test_refused_text_from_screen_shortcut_is_shown_by_its_field(make):
    w = make()
    w.screen_hotkey.setText("ctrl+shift+o")
    w.tabs.setCurrentWidget(w.ai_tab)
    w.show_hotkey_problems({SCREEN_TEXT: "taken", "action:ai_fix": "taken too"})
    assert w.tabs.currentWidget() is w.general_tab
    assert w.screen_hotkey_error.isVisible() and w.screen_hotkey_error.text() == "taken"
    assert w.screen_hotkey.selectedText() == "ctrl+shift+o"
    assert not w.hotkey_error.isVisible() and w.save_button.isEnabled()
    assert w.actions_tab.items["ai_fix"].problem.text() == "taken too"
    w.show_hotkey_problems({PALETTE: "taken", SCREEN_TEXT: "taken"})
    assert w.hotkey_error.isVisible() and w.screen_hotkey_error.isVisible()


# --- read aloud --------------------------------------------------------------------------

ZIRA = ("Microsoft Zira", "Microsoft Zira — English (United States)")


def test_the_voice_is_saved_and_shown_again(make, path):
    w = make(voices=[ZIRA])
    assert [w.voice.itemText(i) for i in range(w.voice.count())] == ["Automatic", ZIRA[1]]
    assert w.voice.currentText() == "Automatic" and not w.has_unsaved_changes()
    assert w.voice_help.text() == VOICE_HELP
    w.voice.setCurrentIndex(1)
    assert w.has_unsaved_changes()
    w.save_button.click()
    assert config.load(path).voice == "Microsoft Zira"
    assert make(voices=[ZIRA]).voice.currentText() == ZIRA[1]


def test_a_voice_that_is_gone_is_kept(make, path):
    w = make(settings=Settings(voice="Microsoft Maria"), voices=[ZIRA])
    assert w.voice.currentText() == "Microsoft Maria (not installed)"
    w.save_button.click()
    assert config.load(path).voice == "Microsoft Maria"


def test_without_voices_it_says_how_to_add_one(make):
    assert make(voices=[]).voice_help.text() == NO_VOICE


# --- selection bar ------------------------------------------------------------------


def test_the_bar_section_shows_the_default_icons(make):
    from grifo.ui.settings.window import BAR_NEVER_HINT

    w = make()
    assert w.bar_enabled.isChecked()
    assert w.bar_summary.text() == "Fix text · Translate to English · Ask AI · Search Google · Copy"
    assert w.bar_ask.isChecked() and w.bar_copy.isChecked()
    assert w.bar_ask.isEnabled()  # in the bar: can be taken out
    assert w.bar_never.placeholderText() == BAR_NEVER_HINT
    assert w.draft().bar_actions is None  # untouched: still the default bar


def test_taking_ask_ai_out_frees_a_place_and_saves_the_choice(make, path):
    w = make()
    w.bar_ask.click()
    assert not w.bar_ask.isChecked() and "Ask AI" not in w.bar_summary.text()
    assert w.has_unsaved_changes()
    w._save()
    assert config.load(path).bar_actions == [
        "ai_fix",
        "ai_translate:English",
        "custom:google",
        "copy_text",
    ]


def test_a_full_bar_disables_adding_ask_or_copy(make):
    w = make(settings=Settings(bar_actions=["ai_fix", "uppercase", "lowercase", "ai_explain"]))
    assert not w.bar_ask.isChecked() and not w.bar_copy.isChecked()
    w.bar_copy.click()
    assert w.bar_copy.isChecked() and not w.bar_ask.isEnabled()
    w.bar_copy.click()
    assert w.bar_ask.isEnabled()


def test_an_empty_bar_says_so(make):
    from grifo.ui.settings.window import BAR_EMPTY

    w = make(settings=Settings(bar_actions=[]))
    assert w.bar_summary.text() == BAR_EMPTY


def test_the_bar_switch_and_never_list_are_saved(make, path):
    w = make()
    w.bar_enabled.setChecked(False)
    w.bar_never.setPlainText(" Code.EXE \n\ncode.exe\nwhatsapp.root.exe")
    w._save()
    saved = config.load(path)
    assert saved.bar_enabled is False and saved.bar_never == ["code.exe", "whatsapp.root.exe"]
    assert saved.bar_actions is None


def test_the_general_tab_scrolls_to_a_shortcut_problem(make, qtbot):
    w = make()
    w.resize(600, 300)  # short screen: the Text from screen shortcut is below the fold
    w._point_at(w.screen_hotkey, w.screen_hotkey_error, "Invalid shortcut")
    area = w.general_tab
    qtbot.waitUntil(lambda: area.verticalScrollBar().value() > 0)
    top = w.screen_hotkey.mapTo(area.widget(), w.screen_hotkey.rect().topLeft()).y()
    assert area.verticalScrollBar().value() <= top


def test_the_units_choice_is_saved_and_counts_as_a_change(make, path):
    w = make(settings=Settings(units="imperial"))
    assert w.units.currentData() == "imperial" and not w.has_unsaved_changes()
    w.units.setCurrentIndex(w.units.findData("metric"))
    assert w.has_unsaved_changes()
    w._save()
    assert config.load(path).units == "metric"
