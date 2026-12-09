import json
import uuid
from dataclasses import asdict
from pathlib import Path

import pytest

from grifo.adapters.storage import config
from grifo.adapters.storage.config import Settings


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
