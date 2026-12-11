import json
import re
import threading

import httpx
import pytest

from grifo.adapters.ai.chatgpt_auth import AuthError, SignInResult
from grifo.adapters.storage import config
from grifo.adapters.storage.config import Settings
from grifo.adapters.storage.vault import ChatGPTTokens, PlainCipher, SecretStore
from grifo.core.actions import DEFAULT_URL_ACTIONS, ActionError
from grifo.core.shortcuts import PALETTE, SCREEN_TEXT, ActionHotkey
from grifo.services.settings_service import (
    HotkeyError,
    SettingsService,
    SignInOutcome,
    add_language,
)


def tokens(client_id="oaiapp_1"):
    return ChatGPTTokens(client_id, "acc-SECRET", "ref-SECRET", "id", 9e12, "s")


class FakeAuth:
    def __init__(self, store, email="a@b.c", issued="oaiapp_1", error=None):
        self.store, self.email, self.issued, self.error = store, email, issued, error
        self.sign_in_calls, self.revoked = [], 0

    def sign_in(self, client, store, **kwargs):
        self.sign_in_calls.append(kwargs)
        if self.error:
            raise self.error
        store.set_chatgpt(tokens(self.issued))
        return SignInResult(tokens(self.issued), self.email, self.issued)

    def revoke(self, client, store):
        self.revoked += 1
        store.set_chatgpt(None)


def api(request):
    if request.url.path == "/v1/models":
        return httpx.Response(
            200,
            json={"models": [{"slug": "gpt-5", "display_name": "GPT-5", "visibility": "list"}]},
        )
    if request.url.path.endswith("/chat/completions"):
        body = json.loads(request.content)
        assert request.headers.get("authorization") == "Bearer typed-key"
        assert body["model"] == "llama3"
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
    return httpx.Response(404)


LINK_IDS = {a.id for a in DEFAULT_URL_ACTIONS}


def mine(actions):
    """The custom actions a test made, without the links Grifo comes with."""
    return [a for a in actions if a.id not in LINK_IDS]


@pytest.fixture
def store(tmp_path):
    return SecretStore(tmp_path / "vault.bin", PlainCipher())


@pytest.fixture
def path(tmp_path):
    return tmp_path / "settings.json"


@pytest.fixture
def auth(store):
    return FakeAuth(store)


@pytest.fixture
def make(store, path, auth):
    def _make(environ=None, on_saved=None, register_hotkeys=None):
        return SettingsService(
            store,
            httpx.Client(transport=httpx.MockTransport(api)),
            path,
            environ=environ or {},
            sign_in_fn=auth.sign_in,
            revoke_fn=auth.revoke,
            on_saved=on_saved,
            register_hotkeys=register_hotkeys,
        )

    return _make


def test_loads_settings_and_returns_copies(make):
    svc = make()
    copy = svc.settings
    copy.languages.append("Klingon")
    assert "Klingon" not in svc.settings.languages
    assert svc.settings.ext_agent_host_id


def test_copies_include_the_action_lists(make, path):
    from grifo.core.actions import CustomAction
    from grifo.core.shortcuts import ActionHotkey

    config.save(
        Settings(
            custom_actions=[CustomAction("custom:ab12cd34", "Bullets", "", "Make a list")],
            favorites=["ai_fix"],
            action_hotkeys={"ai_fix": ActionHotkey("ctrl+shift+k")},
        ),
        path,
    )
    svc = make()
    copy = svc.settings
    copy.custom_actions.clear()
    copy.favorites.append("uppercase")
    copy.action_hotkeys.clear()
    fresh = svc.settings
    assert len(mine(fresh.custom_actions)) == 1
    assert fresh.favorites == ["ai_fix"]
    assert fresh.action_hotkeys == {"ai_fix": ActionHotkey("ctrl+shift+k")}


def test_copies_include_the_action_models(make, path):
    config.save(Settings(action_models={"ai_fix": {"chatgpt": "gpt-fast"}}), path)
    svc = make()
    copy = svc.settings
    copy.action_models["ai_fix"]["chatgpt"] = "changed"
    copy.action_models["uppercase"] = {"chatgpt": "m"}
    assert svc.settings.action_models == {"ai_fix": {"chatgpt": "gpt-fast"}}


class FakeRegistrar:
    """Records each registration and refuses the shortcut texts in `taken`."""

    def __init__(self, taken=(), path=None):
        self.taken = set(taken)
        self.path = path
        self.calls = []

    def __call__(self, wanted):
        on_disk = config.load(self.path).hotkey if self.path else None
        self.calls.append((dict(wanted), on_disk))
        return {bid: "taken" for bid, text in wanted.items() if text in self.taken}

    @property
    def wanted(self):
        return [call[0] for call in self.calls]


def test_bug_taken_shortcut_is_not_saved(make, path, store):
    saved = []
    registrar = FakeRegistrar(taken={"ctrl+shift+k"})
    svc = make(on_saved=saved.append, register_hotkeys=registrar)
    with pytest.raises(HotkeyError, match="ctrl\\+shift\\+k: another program") as caught:
        svc.save(Settings(hotkey=" ctrl+shift+k ", ai_model="m"), "typed-key")
    assert list(caught.value.failures) == [PALETTE]
    on_disk = config.load(path)
    assert on_disk.hotkey == "ctrl+alt+space" and on_disk.ai_model == ""
    assert svc.settings.hotkey == "ctrl+alt+space"
    assert store.get_api_key({}) == "" and saved == []
    assert registrar.wanted[-1] == {PALETTE: "ctrl+alt+space"}  # the old one is put back


def test_shortcut_is_registered_before_the_file_is_written(make, path):
    registrar = FakeRegistrar(path=path)
    svc = make(register_hotkeys=registrar)
    svc.save(Settings(hotkey=" ctrl+shift+k "), None)
    assert registrar.calls == [({PALETTE: "ctrl+shift+k"}, "ctrl+alt+space")]
    assert config.load(path).hotkey == "ctrl+shift+k"


def test_failed_write_goes_back_to_the_previous_shortcut(make, path, monkeypatch):
    registrar = FakeRegistrar()
    svc = make(register_hotkeys=registrar)

    def broken(settings, target):
        raise OSError("disk full")

    monkeypatch.setattr(config, "save", broken)
    with pytest.raises(OSError):
        svc.save(Settings(hotkey="ctrl+shift+k"), None)
    assert registrar.wanted == [{PALETTE: "ctrl+shift+k"}, {PALETTE: "ctrl+alt+space"}]
    assert svc.settings.hotkey == "ctrl+alt+space"


def test_save_registers_the_action_shortcuts_with_the_palette(make, path):
    registrar = FakeRegistrar()
    svc = make(register_hotkeys=registrar)
    svc.save(Settings(action_hotkeys={"ai_fix": ActionHotkey("ctrl+shift+u", "replace")}), None)
    assert registrar.wanted == [{PALETTE: "ctrl+alt+space", "action:ai_fix": "ctrl+shift+u"}]
    assert config.load(path).action_hotkeys == {"ai_fix": ActionHotkey("ctrl+shift+u", "replace")}


def test_bug_taken_action_shortcut_is_not_saved(make, path):
    registrar = FakeRegistrar(taken={"ctrl+shift+k"})
    svc = make(register_hotkeys=registrar)
    with pytest.raises(HotkeyError) as caught:
        svc.save(Settings(action_hotkeys={"ai_fix": ActionHotkey("ctrl+shift+k")}), None)
    assert caught.value.failures == {
        "action:ai_fix": "Ctrl+Shift+K is used by another program. Choose another one."
    }
    assert config.load(path).action_hotkeys == {}
    assert registrar.wanted[-1] == {PALETTE: "ctrl+alt+space"}


def test_failure_notice_names_the_action_or_the_palette(make):
    svc = make()
    settings = Settings(hotkey="ctrl+q", action_hotkeys={"ai_fix": ActionHotkey("ctrl+shift+k")})
    assert svc.failure_notice("action:ai_fix", settings) == (
        "Could not register Ctrl+Shift+K for Fix text: another program is using it."
    )
    assert "Could not register the shortcut ctrl+q" in svc.failure_notice(PALETTE, settings)
    assert svc.failure_notice("action:gone", settings).startswith("Could not register  for")


def test_deleting_an_action_with_a_shortcut_releases_it(make):
    registrar = FakeRegistrar()
    svc = make(register_hotkeys=registrar)
    action = svc.add_custom_action("Bullets", "", "Turn into bullets", "wand")
    plain = svc.add_custom_action("Plain", "", "Plain text", "wand")
    svc._commit(action_hotkeys={action.id: ActionHotkey("ctrl+shift+b")})
    svc.delete_custom_action(plain.id)  # no shortcut: nothing to release
    assert registrar.wanted == []
    svc.delete_custom_action(action.id)
    assert registrar.wanted == [{PALETTE: "ctrl+alt+space"}]


def test_failed_write_without_a_listener_changes_nothing(make, monkeypatch):
    svc = make()

    def broken(settings, target):
        raise OSError("disk full")

    monkeypatch.setattr(config, "save", broken)
    with pytest.raises(OSError):
        svc.save(Settings(hotkey="ctrl+shift+k"), None)
    assert svc.settings.hotkey == "ctrl+alt+space"


def test_set_favorites_saves_only_the_favorites(make, path):
    saved = []
    svc = make(on_saved=saved.append)
    svc.set_favorites(["ai_fix", "uppercase"])
    assert config.load(path).favorites == ["ai_fix", "uppercase"]
    assert svc.settings.favorites == ["ai_fix", "uppercase"] and saved == []


def test_save_from_the_window_keeps_favorites_set_in_the_palette(make, path):
    svc = make()
    window_copy = svc.settings  # Settings opened before the palette changed favorites
    svc.set_favorites(["ai_fix"])
    svc.save(window_copy, None)
    assert config.load(path).favorites == ["ai_fix"]


def test_save_prunes_favorites_of_actions_that_no_longer_exist(make, path):
    svc = make()
    svc.save(Settings(languages=["English", "French"]), None)
    svc.set_favorites(["ai_translate:French", "ai_fix", "gone", "uppercase"])
    svc.save(Settings(languages=["English"]), None)
    assert config.load(path).favorites == ["ai_fix", "uppercase"]
    assert svc.settings.favorites == ["ai_fix", "uppercase"]


def test_save_writes_file_key_and_calls_on_saved(make, path, store):
    saved = []
    svc = make(on_saved=saved.append)
    new = Settings(
        ai_provider="compatible",
        ai_base_url=" http://localhost:11434/v1 ",
        ai_model=" llama3 ",
        languages=["French"],
        hotkey=" ctrl+shift+g ",
        start_with_windows=True,
        chatgpt_email="hacker@x",  # account fields are ignored
    )
    svc.save(new, "typed-key")
    on_disk = config.load(path)
    assert on_disk.ai_provider == "compatible"
    assert on_disk.ai_base_url == "http://localhost:11434/v1" and on_disk.ai_model == "llama3"
    assert on_disk.languages == ["French"] and on_disk.hotkey == "ctrl+shift+g"
    assert on_disk.start_with_windows is True
    assert on_disk.chatgpt_email == ""
    assert store.get_api_key({}) == "typed-key"
    assert saved == [svc.settings]


def test_save_with_none_key_keeps_saved_key(make, store):
    store.set_api_key("old")
    make().save(Settings(), None)
    assert store.get_api_key({}) == "old"


def test_save_rejects_invalid_hotkey(make, path):
    with pytest.raises(ValueError):
        make().save(Settings(hotkey="ctrl+"), None)


def test_env_key_wins_and_is_not_stored(make, store):
    svc = make(environ={"GRIFO_AI_API_KEY": "env-key"})
    store.set_api_key("old")
    assert svc.env_api_key() is True
    assert svc.saved_api_key() == ""
    svc.save(Settings(), "typed")
    assert store.get_api_key({}) == "old"


def test_saved_api_key(make, store):
    store.set_api_key("saved")
    svc = make()
    assert svc.env_api_key() is False and svc.saved_api_key() == "saved"


@pytest.mark.parametrize(("text", "ok"), [("ctrl+alt+space", True), ("ctrl+", False)])
def test_valid_hotkey(text, ok):
    assert SettingsService.valid_hotkey(text) is ok


def test_first_sign_in_shows_welcome_then_not_again(make, auth, path):
    svc = make()
    host = svc.settings.ext_agent_host_id
    first = svc.sign_in(threading.Event())
    assert first == SignInOutcome("a@b.c", show_welcome=True)
    call = auth.sign_in_calls[0]
    assert call["host_id"] == host and call["client_id"] == "" and call["login_hint"] == ""
    on_disk = config.load(path)
    assert on_disk.chatgpt_email == "a@b.c"
    assert on_disk.chatgpt_client_id == "oaiapp_1"
    assert on_disk.chatgpt_welcome_shown is True
    assert svc.signed_in()
    second = svc.sign_in(threading.Event())
    assert second.show_welcome is False
    assert auth.sign_in_calls[1]["client_id"] == "oaiapp_1"
    assert auth.sign_in_calls[1]["login_hint"] == "a@b.c"


def test_sign_in_failure_changes_nothing(make, auth, path):
    auth.error = AuthError("Sign-in cancelled.")
    svc = make()
    with pytest.raises(ActionError, match="cancelled"):
        svc.sign_in(threading.Event())
    assert config.load(path).chatgpt_welcome_shown is False
    assert not svc.signed_in()


def test_sign_in_passes_the_cancel_event(make, auth):
    cancel = threading.Event()
    make().sign_in(cancel)
    assert auth.sign_in_calls[0]["cancel"] is cancel


def test_bug_rejected_registration_signs_in_with_a_new_registration(make, auth, store, path):
    # After ChatGPT rejects the issued client ID (invalid_client), the next sign-in must
    # not reuse it: it registers again and stores the new ID.
    svc = make()
    svc.sign_in(threading.Event())
    store.set_chatgpt(None)
    store.set_registration_reset(True)
    auth.issued = "oaiapp_2"
    svc.sign_in(threading.Event())
    assert auth.sign_in_calls[1]["client_id"] == ""
    assert store.registration_reset() is False
    assert config.load(path).chatgpt_client_id == "oaiapp_2"


def test_sign_out_revokes_and_clears_email(make, auth, path):
    svc = make()
    svc.sign_in(threading.Event())
    svc.sign_out()
    assert auth.revoked == 1
    assert not svc.signed_in()
    on_disk = config.load(path)
    assert on_disk.chatgpt_email == "" and on_disk.chatgpt_client_id == "oaiapp_1"


def test_list_models(make, store):
    store.set_chatgpt(tokens())
    assert make().list_models() == [("gpt-5", "GPT-5")]


def test_list_models_signed_out(make):
    with pytest.raises(ActionError, match="Sign in"):
        make().list_models()


def test_test_connection_compatible_uses_typed_values(make):
    draft = Settings(ai_provider="compatible", ai_base_url="http://x/v1", ai_model="llama3")
    assert make().test_connection(draft, " typed-key ") == "Connection OK"


def test_test_connection_compatible_prefers_env_key(make):
    svc = make(environ={"GRIFO_AI_API_KEY": "typed-key"})
    draft = Settings(ai_provider="compatible", ai_base_url="http://x/v1", ai_model="llama3")
    assert svc.test_connection(draft, "ignored") == "Connection OK"


def test_test_connection_chatgpt_signed_out(make):
    with pytest.raises(ActionError, match="Sign in"):
        make().test_connection(Settings(ai_provider="chatgpt", chatgpt_model="gpt-5"), "")


@pytest.mark.parametrize(
    ("languages", "text", "expected"),
    [
        (["English"], " French ", ["English", "French"]),
        (["English"], "english", ["English"]),
        (["English"], "   ", ["English"]),
        (["English"], "Portuguese   (Brazil)", ["English", "Portuguese (Brazil)"]),
    ],
)
def test_add_language(languages, text, expected):
    assert add_language(languages, text) == expected


# --- custom actions ----------------------------------------------------------------------


from grifo.core.actions import CustomAction  # noqa: E402
from grifo.services.settings_service import new_custom_action  # noqa: E402


def test_new_custom_action_trims_and_gets_a_custom_id():
    action = new_custom_action(
        " Bullets ", " As a list ", " Turn into bullets ", "list-details", []
    )
    assert re.fullmatch(r"custom:[0-9a-f]{8}", action.id)
    assert (action.name, action.description, action.instructions, action.icon) == (
        "Bullets",
        "As a list",
        "Turn into bullets",
        "list-details",
    )


def test_new_custom_action_retries_when_the_id_is_taken():
    tokens = iter(["aaaaaaaa", "aaaaaaaa", "bbbbbbbb"])
    taken = [CustomAction("custom:aaaaaaaa", "Old", "", "x")]
    action = new_custom_action("New", "", "Do it", "wand", taken, token=lambda: next(tokens))
    assert action.id == "custom:bbbbbbbb"


@pytest.mark.parametrize(("name", "instructions"), [("", "Do it"), ("  ", "Do it"), ("N", " ")])
def test_new_custom_action_needs_a_name_and_an_instruction(name, instructions):
    with pytest.raises(ActionError, match="needs a name and an instruction"):
        new_custom_action(name, "", instructions, "wand", [])


def test_unknown_icon_falls_back_and_long_texts_are_cut():
    action = new_custom_action("N" * 99, "D" * 999, "I" * 9999, "no-such-icon", [])
    assert action.icon == "sparkles"
    assert (len(action.name), len(action.description), len(action.instructions)) == (
        60,
        120,
        4000,
    )


def test_add_custom_action_saves_at_once(make, path):
    svc = make()
    action = svc.add_custom_action("Bullets", "", "Turn into bullets", "list-details")
    assert mine(config.load(path).custom_actions) == [action]
    assert mine(svc.custom_actions()) == [action]


def test_update_custom_action_keeps_the_id_and_position(make, path):
    svc = make()
    first = svc.add_custom_action("A", "", "Do A", "wand")
    second = svc.add_custom_action("B", "", "Do B", "wand")
    edited = svc.update_custom_action(first.id, " A2 ", "new", " Do A2 ", "bulb")
    assert edited == CustomAction(first.id, "A2", "new", "Do A2", "bulb")
    assert mine(config.load(path).custom_actions) == [edited, second]


def test_update_of_an_unknown_custom_action_fails(make):
    with pytest.raises(ActionError, match="no longer exists"):
        make().update_custom_action("custom:00000000", "A", "", "Do", "wand")


def test_delete_custom_action_drops_its_star_and_shortcut(make, path):
    svc = make()
    action = svc.add_custom_action("Bullets", "", "Turn into bullets", "wand")
    svc.set_favorites(["ai_fix", action.id])
    svc._commit(
        action_hotkeys={action.id: ActionHotkey("ctrl+shift+b"), "ai_fix": ActionHotkey("alt+f")}
    )
    svc.delete_custom_action(action.id)
    on_disk = config.load(path)
    assert mine(on_disk.custom_actions) == [] and on_disk.favorites == ["ai_fix"]
    assert list(on_disk.action_hotkeys) == ["ai_fix"]
    svc.delete_custom_action(action.id)  # already gone: nothing happens


def test_save_keeps_favorites_of_custom_actions(make, path):
    svc = make()
    action = svc.add_custom_action("Bullets", "", "Turn into bullets", "wand")
    svc.set_favorites([action.id])
    svc.save(svc.settings, None)
    assert config.load(path).favorites == [action.id]


# --- action shortcuts --------------------------------------------------------------------


def test_hotkey_problems_are_empty_for_good_shortcuts(make):
    svc = make()
    draft = Settings(action_hotkeys={"ai_fix": ActionHotkey("ctrl+shift+k")})
    assert svc.hotkey_problems(draft) == {}


def test_hotkey_problems_report_invalid_shortcuts(make):
    svc = make()
    draft = Settings(hotkey="ctrl+", action_hotkeys={"ai_fix": ActionHotkey("nonsense")})
    assert svc.hotkey_problems(draft) == {
        "palette": "Invalid shortcut",
        "action:ai_fix": "Invalid shortcut",
    }


def test_hotkey_problems_name_the_other_action_or_the_palette(make):
    svc = make()
    draft = Settings(
        hotkey="ctrl+alt+space",
        action_hotkeys={
            "ai_fix": ActionHotkey("ctrl+shift+k"),
            "uppercase": ActionHotkey("Shift+Ctrl+K"),
            "lowercase": ActionHotkey("alt+ctrl+space"),
        },
    )
    assert svc.hotkey_problems(draft) == {
        "action:ai_fix": "Already used by Uppercase",
        "action:uppercase": "Already used by Fix text",
        "palette": "Already used by Lowercase",
        "action:lowercase": "Already used by the palette",
    }


def test_hotkey_problems_ignore_actions_that_no_longer_exist(make):
    svc = make()
    draft = Settings(action_hotkeys={"gone": ActionHotkey("ctrl+alt+space")})
    assert svc.hotkey_problems(draft) == {}


def test_save_writes_action_shortcuts_trimmed_and_pruned(make, path):
    svc = make()
    new = Settings(
        action_hotkeys={
            "ai_fix": ActionHotkey(" ctrl+shift+k ", "replace"),
            "gone": ActionHotkey("ctrl+shift+g"),
        }
    )
    svc.save(new, None)
    assert config.load(path).action_hotkeys == {"ai_fix": ActionHotkey("ctrl+shift+k", "replace")}


def test_save_refuses_a_conflict_that_slipped_past_the_window(make, path):
    svc = make()
    new = Settings(action_hotkeys={"ai_fix": ActionHotkey("ctrl+alt+space")})
    with pytest.raises(ActionError, match="Fix text: Already used by the palette"):
        svc.save(new, None)
    assert config.load(path).action_hotkeys == {}


def test_save_refuses_an_invalid_action_shortcut(make):
    with pytest.raises(ActionError, match="Fix text: Invalid shortcut"):
        make().save(Settings(action_hotkeys={"ai_fix": ActionHotkey("ctrl+")}), None)


def test_display_hotkey_writes_shortcuts_like_windows():
    assert SettingsService.display_hotkey("shift+ctrl+k") == "Ctrl+Shift+K"
    assert SettingsService.display_hotkey(" ctrl+, ") == "ctrl+,"


def test_save_keeps_action_models_of_known_actions_only(make, path):
    svc = make()
    models = {
        "ai_fix": {"chatgpt": " gpt-6.1-terra ", "compatible": "  "},
        "gone": {"chatgpt": "gpt-6-luna"},
    }
    svc.save(Settings(action_models=models), None)
    assert config.load(path).action_models == {"ai_fix": {"chatgpt": "gpt-6.1-terra"}}


def test_delete_custom_action_drops_its_model(make, path):
    svc = make()
    action = svc.add_custom_action("Bullets", "", "Turn into bullets", "wand")
    svc._commit(action_models={action.id: {"chatgpt": "gpt-6-luna"}})
    svc.delete_custom_action(action.id)
    assert config.load(path).action_models == {}


# --- text from the screen ----------------------------------------------------------------


def test_save_registers_and_writes_the_text_from_screen_settings(make, path):
    registrar = FakeRegistrar()
    svc = make(register_hotkeys=registrar)
    svc.save(Settings(screen_hotkey=" ctrl+shift+o ", ocr_language="pt-BR"), None)
    assert registrar.wanted == [{PALETTE: "ctrl+alt+space", SCREEN_TEXT: "ctrl+shift+o"}]
    saved = config.load(path)
    assert saved.screen_hotkey == "ctrl+shift+o" and saved.ocr_language == "pt-BR"


def test_taken_text_from_screen_shortcut_keeps_the_old_one(make, path):
    registrar = FakeRegistrar(taken={"ctrl+shift+k"})
    svc = make(register_hotkeys=registrar)
    svc.save(Settings(screen_hotkey="ctrl+shift+o"), None)
    with pytest.raises(HotkeyError) as caught:
        svc.save(Settings(screen_hotkey="ctrl+shift+k"), None)
    assert caught.value.failures == {
        SCREEN_TEXT: "Ctrl+Shift+K is used by another program. Choose another one."
    }
    assert config.load(path).screen_hotkey == "ctrl+shift+o"
    assert registrar.wanted[-1] == {PALETTE: "ctrl+alt+space", SCREEN_TEXT: "ctrl+shift+o"}


def test_hotkey_problems_cover_text_from_screen(make):
    svc = make()
    assert svc.hotkey_problems(Settings(screen_hotkey="ctrl+")) == {SCREEN_TEXT: "Invalid shortcut"}
    assert svc.hotkey_problems(Settings(screen_hotkey="alt+ctrl+space")) == {
        PALETTE: "Already used by Text from screen",
        SCREEN_TEXT: "Already used by the palette",
    }
    draft = Settings(
        screen_hotkey="ctrl+shift+k", action_hotkeys={"ai_fix": ActionHotkey("ctrl+shift+k")}
    )
    assert svc.hotkey_problems(draft) == {
        SCREEN_TEXT: "Already used by Fix text",
        "action:ai_fix": "Already used by Text from screen",
    }


def test_save_refuses_a_bad_text_from_screen_shortcut(make, path):
    with pytest.raises(ActionError, match="Text from screen: Invalid shortcut"):
        make().save(Settings(screen_hotkey="ctrl+"), None)
    assert config.load(path).screen_hotkey == ""


def test_failure_notice_names_text_from_screen(make):
    assert make().failure_notice(SCREEN_TEXT, Settings(screen_hotkey="ctrl+shift+o")) == (
        "Could not register Ctrl+Shift+O for Text from screen: another program is using it."
    )


def test_save_keeps_the_bar_and_drops_actions_that_no_longer_exist(make, path):
    svc = make()
    keys = ["ai_translate:French", "ai_ask", "gone", "ai_fix", "ai_fix", "copy_text"]
    svc.save(
        Settings(languages=["English"], bar_enabled=False, bar_actions=keys, bar_never=[" A ", ""]),
        None,
    )
    saved = config.load(path)
    assert saved.bar_actions == ["ai_ask", "ai_fix", "copy_text"]
    assert saved.bar_enabled is False and saved.bar_never == ["a"]


def test_save_keeps_the_default_bar_as_none(make, path):
    make().save(Settings(), None)
    assert config.load(path).bar_actions is None


def test_the_tray_switch_saves_the_bar_at_once(make, path):
    svc = make()
    svc.set_bar_enabled(False)
    assert config.load(path).bar_enabled is False


def test_save_keeps_the_units(make, path):
    make().save(Settings(units="imperial"), None)
    assert config.load(path).units == "imperial"


def test_a_link_action_is_saved_and_edited(make, path):
    svc = make()
    link = svc.add_custom_action(
        " YouTube ", "", "dropped", "player-play", url=" https://y.com/?q={text} "
    )
    assert (link.name, link.instructions, link.url) == ("YouTube", "", "https://y.com/?q={text}")
    edited = svc.update_custom_action(link.id, "YT", "", "", "player-play", "https://y.com/{text}")
    assert mine(config.load(path).custom_actions) == [edited]
    assert edited.url == "https://y.com/{text}"


@pytest.mark.parametrize(
    ("name", "url", "message"),
    [
        ("YouTube", "https://y.com/?q=", "The link needs {text} where the text goes"),
        ("YouTube", "y.com/{text}", "must start with https://"),
        ("  ", "https://y.com/{text}", "needs a name and a link"),
    ],
)
def test_a_bad_link_action_is_refused(make, name, url, message):
    with pytest.raises(ActionError, match=re.escape(message)):
        make().add_custom_action(name, "", "", "search", url=url)
