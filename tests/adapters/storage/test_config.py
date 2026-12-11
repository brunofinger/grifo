import json
import uuid
from dataclasses import asdict
from pathlib import Path

import pytest

from grifo.adapters.storage import config
from grifo.adapters.storage.config import Settings
from grifo.core.actions import DEFAULT_URL_ACTIONS


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "Grifo" / "config.json"


def test_load_missing_file_returns_defaults(path):
    s = config.load(path)
    assert s.ai_provider == "chatgpt"
    assert s.chatgpt_model == ""
    assert s.chatgpt_email == ""
    assert s.chatgpt_client_id == ""
    assert s.chatgpt_welcome_shown is False
    assert s.ai_base_url == "https://api.openai.com/v1"
    assert s.ai_model == ""
    assert s.languages == ["English", "Spanish", "Portuguese (Brazil)"]
    assert s.hotkey == "ctrl+alt+space"
    assert s.start_with_windows is False
    assert s.ext_agent_host_id.startswith("urn:uuid:")
    assert uuid.UUID(s.ext_agent_host_id.removeprefix("urn:uuid:")).version == 4


def test_bug_host_id_uses_the_urn_uuid_format(path):
    # OpenAI's authorize endpoint rejects a bare UUID as ext_agent_host_id with
    # 400 invalid_authorize_request (param ext_agent_host_id); the documented form is
    # "urn:uuid:<uuid>". Before the fix, Grifo generated a bare UUID and sign-in failed.
    host_id = config.load(path).ext_agent_host_id
    assert host_id.startswith("urn:uuid:")
    assert str(uuid.UUID(host_id.removeprefix("urn:uuid:"))) == host_id.removeprefix("urn:uuid:")


def test_bug_saved_bare_uuid_host_id_is_upgraded_and_saved(path):
    # Installs made before the fix saved a bare UUID; keep the same UUID, add the prefix.
    bare = "d0072124-00fd-4fbd-97d4-0c4c81373cf7"
    config.save(Settings(ext_agent_host_id=bare), path)
    assert config.load(path).ext_agent_host_id == f"urn:uuid:{bare}"
    assert json.loads(path.read_text(encoding="utf-8"))["ext_agent_host_id"] == f"urn:uuid:{bare}"


@pytest.mark.parametrize("host_id", ["urn:uuid:abc", "custom-host"])
def test_other_host_ids_are_kept(path, host_id):
    config.save(Settings(ext_agent_host_id=host_id), path)
    assert config.load(path).ext_agent_host_id == host_id


def test_host_id_is_stable_across_loads(path):
    first = config.load(path)
    second = config.load(path)
    assert first.ext_agent_host_id == second.ext_agent_host_id


def test_save_and_load_roundtrip(path):
    s = config.load(path)
    s.ai_provider = "compatible"
    s.ai_model = "llama3"
    s.ai_base_url = "http://localhost:11434/v1"
    s.languages = ["Français", "Deutsch", "Portuguese (Brazil)"]
    s.chatgpt_email = "ação@example.com"
    s.start_with_windows = True
    config.save(s, path)

    loaded = config.load(path)
    assert loaded == s
    assert "Français" in path.read_text(encoding="utf-8")  # UTF-8 without escapes


def test_save_creates_folder(path):
    assert not path.parent.exists()
    config.save(Settings(ext_agent_host_id="x"), path)
    assert path.exists()


def test_invalid_json_returns_defaults(path):
    path.parent.mkdir(parents=True)
    path.write_text("{this is not json", encoding="utf-8")
    s = config.load(path)
    assert s.ai_provider == "chatgpt"
    assert s.ext_agent_host_id


def test_json_that_is_not_an_object_returns_defaults(path):
    path.parent.mkdir(parents=True)
    path.write_text("[1, 2]", encoding="utf-8")
    assert config.load(path).hotkey == "ctrl+alt+space"


def test_unknown_keys_are_ignored(path):
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"hotkey": "ctrl+shift+g", "nothing": 1}), encoding="utf-8")
    s = config.load(path)
    assert s.hotkey == "ctrl+shift+g"
    assert not hasattr(s, "nothing")


def test_invalid_provider_falls_back_to_chatgpt(path):
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"ai_provider": "xyz"}), encoding="utf-8")
    assert config.load(path).ai_provider == "chatgpt"


def test_wrong_types_fall_back_to_defaults(path):
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "languages": "English",
                "start_with_windows": "yes",
                "hotkey": 5,
                "ai_model": "gpt",
            }
        ),
        encoding="utf-8",
    )
    s = config.load(path)
    assert s.languages == ["English", "Spanish", "Portuguese (Brazil)"]
    assert s.start_with_windows is False
    assert s.hotkey == "ctrl+alt+space"
    assert s.ai_model == "gpt"


def test_languages_with_non_strings_are_cleaned(path):
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"languages": ["English", 3, "  ", "Spanish"]}), encoding="utf-8")
    assert config.load(path).languages == ["English", "Spanish"]


def test_saved_json_has_no_secrets(path):
    config.save(config.load(path), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == set(asdict(Settings()))
    for key in data:
        assert "token" not in key
        assert "api_key" not in key
        assert "secret" not in key


def test_save_is_atomic(path, monkeypatch):
    config.save(Settings(hotkey="ctrl+alt+space", ext_agent_host_id="x"), path)

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(config.os, "replace", boom)
    with pytest.raises(OSError):
        config.save(Settings(hotkey="ctrl+shift+x", ext_agent_host_id="x"), path)

    assert json.loads(path.read_text(encoding="utf-8"))["hotkey"] == "ctrl+alt+space"
    assert list(path.parent.iterdir()) == [path]  # no temporary file left behind


def test_config_path_on_windows(tmp_path):
    env = {"APPDATA": str(tmp_path)}
    assert config.config_path(env, platform="win32") == tmp_path / "Grifo" / "config.json"


def test_config_path_elsewhere(tmp_path):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    assert config.config_path(env, platform="linux") == tmp_path / "grifo" / "config.json"


def test_config_path_without_xdg_uses_home(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Path, "home", lambda: tmp_path)
    assert (
        config.config_path({}, platform="linux") == tmp_path / ".config" / "grifo" / "config.json"
    )


def test_load_still_works_when_saving_the_host_id_fails(path, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("read-only")

    monkeypatch.setattr(config, "save", boom)
    s = config.load(path)
    assert s.ext_agent_host_id
    assert not path.exists()


# --- custom actions, favorites and action shortcuts -----------------------------------

from grifo.core.actions import CustomAction  # noqa: E402
from grifo.core.shortcuts import ActionHotkey  # noqa: E402

FIRST_VERSION_JSON = {
    "ai_provider": "compatible",
    "chatgpt_model": "gpt-5",
    "chatgpt_email": "a@b.c",
    "chatgpt_client_id": "oaiapp_1",
    "chatgpt_welcome_shown": True,
    "ext_agent_host_id": "urn:uuid:d0072124-00fd-4fbd-97d4-0c4c81373cf7",
    "ai_base_url": "http://localhost:11434/v1",
    "ai_model": "llama3",
    "languages": ["English", "Français"],
    "hotkey": "ctrl+shift+space",
    "start_with_windows": True,
}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_first_version_config_loads_unchanged(path):
    write(path, FIRST_VERSION_JSON)
    s = config.load(path)
    assert s.custom_actions == list(DEFAULT_URL_ACTIONS)  # the links Grifo comes with
    assert s.favorites == [] and s.action_hotkeys == {}
    for key, value in FIRST_VERSION_JSON.items():
        assert getattr(s, key) == value


def test_new_fields_roundtrip(path):
    s = Settings(
        custom_actions=[
            CustomAction("custom:ab12cd34", "Lista em tópicos", "Ação", "Transforme em lista"),
            CustomAction("custom:00ff00ff", "Reply", "", "Reply politely", icon="mood-smile"),
        ],
        favorites=["custom:ab12cd34", "ai_fix", "ai_translate:English"],
        action_hotkeys={
            "ai_fix": ActionHotkey("ctrl+shift+k", "replace"),
            "uppercase": ActionHotkey("ctrl+shift+u"),
        },
        url_actions_added=True,
    )
    config.save(s, path)
    assert "Lista em tópicos" in path.read_text(encoding="utf-8")
    loaded = config.load(path)
    assert loaded.custom_actions == s.custom_actions
    assert loaded.favorites == s.favorites
    assert loaded.action_hotkeys == s.action_hotkeys
    assert loaded.action_hotkeys["uppercase"].then == "show"


def test_bad_custom_actions_are_dropped(path):
    good = {"id": "custom:ab12cd34", "name": " Bullets ", "instructions": " Make a list "}
    write(
        path,
        {
            "custom_actions": [
                good,
                "not an object",
                {"id": "custom:00000001", "instructions": "no name"},
                {"id": "custom:00000002", "name": "No instructions", "instructions": "  "},
                {"id": "ai_fix", "name": "Wrong id", "instructions": "x"},
                {"id": "custom:", "name": "Empty id", "instructions": "x"},
                {"id": 7, "name": "Id not a string", "instructions": "x"},
                {"id": "custom:ab12cd34", "name": "Repeated id", "instructions": "x"},
                {"id": "custom:00000003", "name": 5, "instructions": "x"},
            ],
            "url_actions_added": True,
        },
    )
    assert config.load(path).custom_actions == [
        CustomAction("custom:ab12cd34", "Bullets", "", "Make a list", "sparkles")
    ]


def test_custom_actions_not_a_list(path):
    write(path, {"custom_actions": {"id": "custom:ab12cd34"}, "url_actions_added": True})
    assert config.load(path).custom_actions == []


def test_custom_action_fields_are_cleaned(path):
    write(
        path,
        {
            "custom_actions": [
                {
                    "id": "custom:ab12cd34",
                    "name": "N" * 80,
                    "description": "D" * 200,
                    "instructions": "I" * 5000,
                    "icon": "no-such-icon",
                },
                {"id": "custom:00ff00ff", "name": "x", "instructions": "y", "description": 3},
            ],
            "url_actions_added": True,
        },
    )
    first, second = config.load(path).custom_actions
    assert (len(first.name), len(first.description), len(first.instructions)) == (60, 120, 4000)
    assert first.icon == "sparkles"
    assert second.description == "" and second.icon == "sparkles"


def test_favorites_are_cleaned(path):
    write(path, {"favorites": [" ai_fix ", 3, "", "uppercase", "ai_fix", None, "custom:gone"]})
    assert config.load(path).favorites == ["ai_fix", "uppercase", "custom:gone"]


def test_favorites_not_a_list(path):
    write(path, {"favorites": "ai_fix"})
    assert config.load(path).favorites == []


def test_bad_action_hotkeys_are_dropped(path):
    write(
        path,
        {
            "action_hotkeys": {
                "ai_fix": {"hotkey": " ctrl+shift+k ", "then": "xyz"},
                "uppercase": "ctrl+u",
                "lowercase": {"hotkey": "  "},
                "remove_line_breaks": {"then": "replace"},
                "web_search": {"hotkey": 5},
                " ": {"hotkey": "ctrl+1"},
                "custom:gone": {"hotkey": "ctrl+2", "then": "replace"},
            }
        },
    )
    assert config.load(path).action_hotkeys == {
        "ai_fix": ActionHotkey("ctrl+shift+k", "show"),
        "custom:gone": ActionHotkey("ctrl+2", "replace"),
    }


def test_action_hotkeys_not_an_object(path):
    write(path, {"action_hotkeys": ["ctrl+shift+k"]})
    assert config.load(path).action_hotkeys == {}


# --- speed, compatible effort and per-action models (ask-faster T2) ----------------------

ACTIONS_EPIC_JSON = {
    **FIRST_VERSION_JSON,
    "custom_actions": [{"id": "custom:ab12cd34", "name": "Bullets", "instructions": "List"}],
    "favorites": ["ai_fix"],
    "action_hotkeys": {"ai_fix": {"hotkey": "ctrl+shift+k", "then": "replace"}},
}


def test_previous_epic_config_loads_with_new_defaults(path):
    write(path, ACTIONS_EPIC_JSON)
    s = config.load(path)
    assert s.speed == "fast"
    assert s.compatible_effort is False
    assert s.action_models == {}
    for key, value in FIRST_VERSION_JSON.items():
        assert getattr(s, key) == value
    assert s.favorites == ["ai_fix"]
    assert s.action_hotkeys == {"ai_fix": ActionHotkey("ctrl+shift+k", "replace")}
    assert [c.id for c in s.custom_actions] == ["custom:ab12cd34", *LINK_IDS]


def test_speed_effort_and_models_roundtrip(path):
    s = Settings(
        speed="thorough",
        compatible_effort=True,
        action_models={
            "ai_fix": {"chatgpt": "gpt-fast", "compatible": "llama3"},
            "custom:ab12cd34": {"compatible": "qwen"},
        },
    )
    config.save(s, path)
    loaded = config.load(path)
    assert loaded.speed == "thorough"
    assert loaded.compatible_effort is True
    assert loaded.action_models == s.action_models


@pytest.mark.parametrize("speed", ["fast", "balanced", "thorough", "default"])
def test_every_speed_loads(path, speed):
    write(path, {"speed": speed})
    assert config.load(path).speed == speed


@pytest.mark.parametrize("speed", ["turbo", "", "FAST", 3, None, ["fast"]])
def test_unknown_speed_loads_as_fast(path, speed):
    write(path, {"speed": speed})
    assert config.load(path).speed == "fast"


@pytest.mark.parametrize("value", ["yes", 1, None, "true"])
def test_compatible_effort_must_be_a_bool(path, value):
    write(path, {"compatible_effort": value})
    assert config.load(path).compatible_effort is False


def test_bad_action_models_are_dropped(path):
    write(
        path,
        {
            "action_models": {
                "ai_fix": {"chatgpt": " gpt-fast ", "gemini": "x", "compatible": ""},
                "ai_improve": {"chatgpt": 5},
                "ai_formal": "gpt-5",
                "ai_casual": {"compatible": "   "},
                "  ": {"chatgpt": "m"},
                " uppercase ": {"compatible": "m" * 200},
            }
        },
    )
    assert config.load(path).action_models == {
        "ai_fix": {"chatgpt": "gpt-fast"},
        "uppercase": {"compatible": "m" * config.MAX_MODEL},
    }


@pytest.mark.parametrize("value", [[], "x", 3, None])
def test_action_models_not_an_object(path, value):
    write(path, {"action_models": value})
    assert config.load(path).action_models == {}


def test_action_models_for_unknown_keys_are_kept_on_load(path):
    write(path, {"action_models": {"custom:gone0000": {"chatgpt": "m"}}})
    assert config.load(path).action_models == {"custom:gone0000": {"chatgpt": "m"}}


# --- text from the screen ----------------------------------------------------------------


def test_older_config_loads_without_text_from_screen(path):
    write(path, FIRST_VERSION_JSON)
    s = config.load(path)
    assert s.screen_hotkey == "" and s.ocr_language == ""


def test_text_from_screen_settings_roundtrip(path):
    config.save(Settings(screen_hotkey="ctrl+shift+o", ocr_language="pt-BR"), path)
    s = config.load(path)
    assert s.screen_hotkey == "ctrl+shift+o" and s.ocr_language == "pt-BR"


@pytest.mark.parametrize("value", [5, None, True, ["ctrl+k"], {"a": 1}])
def test_text_from_screen_settings_of_the_wrong_type_load_empty(path, value):
    write(path, {"screen_hotkey": value, "ocr_language": value})
    s = config.load(path)
    assert s.screen_hotkey == "" and s.ocr_language == ""


def test_text_from_screen_settings_are_trimmed_and_cut(path):
    write(path, {"screen_hotkey": " ctrl+k ", "ocr_language": "x" * 500})
    s = config.load(path)
    assert s.screen_hotkey == "ctrl+k" and len(s.ocr_language) == config.MAX_LANGUAGE_TAG


def test_voice_roundtrips_and_is_automatic_in_an_older_config(path):
    write(path, FIRST_VERSION_JSON)
    assert config.load(path).voice == ""
    config.save(Settings(voice="Microsoft Zira"), path)
    assert config.load(path).voice == "Microsoft Zira"


@pytest.mark.parametrize("value", [5, None, True, ["Zira"]])
def test_voice_of_the_wrong_type_loads_as_automatic(path, value):
    write(path, {"voice": value})
    assert config.load(path).voice == ""


def test_an_older_config_gets_the_default_bar(path):
    write(path, FIRST_VERSION_JSON)
    s = config.load(path)
    assert s.bar_enabled is True and s.bar_actions is None and s.bar_never == []


def test_bar_settings_roundtrip(path):
    config.save(
        Settings(bar_enabled=False, bar_actions=["ai_fix", "copy_text"], bar_never=["code.exe"]),
        path,
    )
    s = config.load(path)
    assert s.bar_enabled is False
    assert s.bar_actions == ["ai_fix", "copy_text"] and s.bar_never == ["code.exe"]


def test_an_empty_bar_is_kept(path):
    config.save(Settings(bar_actions=[]), path)
    assert config.load(path).bar_actions == []


@pytest.mark.parametrize("value", [5, None, "ai_fix", {"a": 1}])
def test_bar_lists_of_the_wrong_type_load_as_defaults(path, value):
    write(path, {"bar_enabled": "yes", "bar_actions": value, "bar_never": value})
    s = config.load(path)
    assert s.bar_enabled is True and s.bar_actions is None and s.bar_never == []


def test_bar_lists_are_cleaned(path):
    write(
        path,
        {
            "bar_actions": [" a ", "a", "", 3, "b", "c", "d", "e", "f"],
            "bar_never": [" Code.EXE ", "code.exe", "", 7] + [f"p{i}" for i in range(60)],
        },
    )
    s = config.load(path)
    assert s.bar_actions == ["a", "b", "c", "d", "e"]
    assert s.bar_never[0] == "code.exe" and len(s.bar_never) == config.MAX_NEVER


def test_units_roundtrip_and_default(path):
    assert Settings().units == "metric"
    config.save(Settings(units="imperial"), path)
    assert config.load(path).units == "imperial"


def test_unknown_units_fall_back_to_metric(path):
    write(path, {"units": "furlongs"})
    assert config.load(path).units == "metric"


LINK_IDS = [a.id for a in DEFAULT_URL_ACTIONS]


def test_an_old_config_gets_the_links_once_and_search_google_moves(path):
    write(
        path,
        {
            **ACTIONS_EPIC_JSON,
            "favorites": ["web_search", "ai_fix"],
            "bar_actions": ["web_search", "copy_text"],
            "action_hotkeys": {"web_search": {"hotkey": "ctrl+shift+g", "then": "show"}},
            "action_models": {"web_search": {"chatgpt": "m"}},
        },
    )
    s = config.load(path)
    assert [c.id for c in s.custom_actions] == ["custom:ab12cd34", *LINK_IDS]
    assert s.favorites == ["custom:google", "ai_fix"]
    assert s.bar_actions == ["custom:google", "copy_text"]
    assert s.action_hotkeys == {"custom:google": ActionHotkey("ctrl+shift+g")}
    assert s.action_models == {"custom:google": {"chatgpt": "m"}}
    assert s.url_actions_added is True
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["url_actions_added"] is True and len(saved["custom_actions"]) == 5


def test_a_deleted_link_does_not_come_back(path):
    s = config.load(path)
    s.custom_actions = [a for a in s.custom_actions if a.id != "custom:youtube"]
    config.save(s, path)
    assert "custom:youtube" not in [c.id for c in config.load(path).custom_actions]


def test_a_default_link_already_there_is_kept_as_the_user_left_it(path):
    mine = {"id": "custom:google", "name": "Google BR", "url": "https://google.com.br/?q={text}"}
    write(path, {"custom_actions": [mine]})
    actions = config.load(path).custom_actions
    assert actions[0].name == "Google BR" and [a.id for a in actions] == LINK_IDS


def test_link_actions_roundtrip_and_bad_links_are_dropped(path):
    link = CustomAction("custom:aa", "YouTube", "", "", "player-play", "https://y.com/?q={text}")
    write(
        path,
        {
            "custom_actions": [
                {**asdict(link), "instructions": "ignored for a link"},
                {"id": "custom:bb", "name": "No text", "url": "https://y.com/"},
                {"id": "custom:cc", "name": "Not web", "url": "file:///{text}"},
                {"id": "custom:dd", "name": "Not a string", "url": 7},
                {"id": "custom:ee", "name": "Bad link, but AI", "url": "x", "instructions": "Do"},
            ],
            "url_actions_added": True,
        },
    )
    actions = config.load(path).custom_actions
    assert actions[0] == link
    assert [(a.id, a.url) for a in actions[1:]] == [("custom:ee", "")]
