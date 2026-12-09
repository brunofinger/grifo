import base64
import json
import stat
import sys
from pathlib import Path

import pytest

from grifo.adapters.storage import vault
from grifo.adapters.storage.vault import ChatGPTTokens, PlainCipher, SecretStore


class FakeCipher:
    """Cifra reversível de mentira: base64 invertido com prefixo."""

    def protect(self, data: bytes) -> bytes:
        return b"FAKE" + base64.b64encode(data)[::-1]

    def unprotect(self, data: bytes) -> bytes:
        if not data.startswith(b"FAKE"):
            raise ValueError("não é um cofre falso")
        return base64.b64decode(data[4:][::-1])


def make_tokens(**overrides) -> ChatGPTTokens:
    values = {
        "client_id": "oaiapp_123",
        "access_token": "access-SEGREDO",
        "refresh_token": "refresh-SEGREDO",
        "id_token": "id-SEGREDO",
        "expires_at": 1_700_000_000.5,
        "scope": "openid chatgpt.tokens.use.direct",
    }
    values.update(overrides)
    return ChatGPTTokens(**values)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "Grifo" / "vault.bin"


@pytest.fixture
def store(path) -> SecretStore:
    return SecretStore(path, FakeCipher())


NO_ENV: dict[str, str] = {}


def test_empty_store(store):
    assert store.get_api_key(NO_ENV) == ""
    assert store.get_chatgpt() is None


def test_api_key_roundtrip_and_encrypted_on_disk(store, path):
    store.set_api_key("sk-SEGREDO")
    assert store.get_api_key(NO_ENV) == "sk-SEGREDO"
    raw = path.read_bytes()
    assert b"sk-SEGREDO" not in raw
    # um novo objeto lendo o mesmo arquivo vê a mesma chave
    assert SecretStore(path, FakeCipher()).get_api_key(NO_ENV) == "sk-SEGREDO"


def test_set_empty_api_key_deletes_it(store):
    store.set_api_key("sk-1")
    store.set_api_key("")
    assert store.get_api_key(NO_ENV) == ""


def test_api_key_is_stripped(store):
    store.set_api_key("  sk-1 \n")
    assert store.get_api_key(NO_ENV) == "sk-1"


def test_env_var_wins_over_saved_key(store):
    store.set_api_key("salva")
    assert store.get_api_key({"GRIFO_AI_API_KEY": " env-k "}) == "env-k"
    assert store.api_key_from_env({"GRIFO_AI_API_KEY": " env-k "}) == "env-k"


def test_empty_env_var_uses_saved_key(store):
    store.set_api_key("salva")
    assert store.get_api_key({"GRIFO_AI_API_KEY": "   "}) == "salva"
    assert store.api_key_from_env({"GRIFO_AI_API_KEY": "   "}) is None
    assert store.api_key_from_env({}) is None


def test_openai_api_key_env_is_ignored(store):
    assert store.get_api_key({"OPENAI_API_KEY": "sk-openai"}) == ""


def test_chatgpt_tokens_roundtrip(store, path):
    tokens = make_tokens()
    store.set_chatgpt(tokens)
    assert store.get_chatgpt() == tokens
    assert SecretStore(path, FakeCipher()).get_chatgpt() == tokens
    raw = path.read_bytes()
    for secret in (b"access-SEGREDO", b"refresh-SEGREDO", b"id-SEGREDO"):
        assert secret not in raw


def test_clearing_chatgpt_keeps_api_key(store):
    store.set_api_key("sk-1")
    store.set_chatgpt(make_tokens())
    store.set_chatgpt(None)
    assert store.get_chatgpt() is None
    assert store.get_api_key(NO_ENV) == "sk-1"


def test_setting_api_key_keeps_chatgpt(store):
    store.set_chatgpt(make_tokens())
    store.set_api_key("sk-1")
    assert store.get_chatgpt() == make_tokens()


def test_tokens_repr_hides_secrets():
    text = repr(make_tokens())
    assert "SEGREDO" not in text
    assert "oaiapp_123" in text


def test_corrupted_file_is_treated_as_empty(store, path):
    path.parent.mkdir(parents=True)
    path.write_bytes(b"lixo que nao decifra")
    assert store.get_chatgpt() is None
    assert store.get_api_key(NO_ENV) == ""


def test_valid_cipher_but_bad_json_is_empty(store, path):
    path.parent.mkdir(parents=True)
    path.write_bytes(FakeCipher().protect(b"{nao json"))
    assert store.get_api_key(NO_ENV) == ""


def test_malformed_chatgpt_entry_is_ignored(store, path):
    path.parent.mkdir(parents=True)
    payload = {"api_key": "sk-1", "chatgpt": {"client_id": "x"}}
    path.write_bytes(FakeCipher().protect(json.dumps(payload).encode()))
    assert store.get_chatgpt() is None
    assert store.get_api_key(NO_ENV) == "sk-1"


def test_corrupted_file_can_be_overwritten(store, path):
    path.parent.mkdir(parents=True)
    path.write_bytes(b"lixo")
    store.set_api_key("sk-novo")
    assert store.get_api_key(NO_ENV) == "sk-novo"


def test_write_is_atomic(store, path, monkeypatch):
    store.set_api_key("antiga")

    def boom(*args, **kwargs):
        raise OSError("disco cheio")

    monkeypatch.setattr(vault.os, "replace", boom)
    with pytest.raises(OSError):
        store.set_api_key("nova")
    monkeypatch.undo()

    assert store.get_api_key(NO_ENV) == "antiga"
    assert list(path.parent.iterdir()) == [path]


def test_plain_cipher_is_identity():
    assert PlainCipher().unprotect(PlainCipher().protect(b"abc")) == b"abc"


@pytest.mark.skipif(sys.platform == "win32", reason="permissões POSIX")
def test_file_is_private(store, path):
    store.set_api_key("sk-1")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_vault_path_next_to_config(tmp_path):
    env = {"APPDATA": str(tmp_path)}
    assert vault.vault_path(env, platform="win32") == tmp_path / "Grifo" / "vault.bin"


def test_default_cipher_outside_windows_is_plain():
    assert isinstance(vault.default_cipher(platform="linux"), PlainCipher)


def test_default_cipher_on_windows_uses_dpapi(monkeypatch):
    import types

    fake_module = types.ModuleType("grifo.adapters.windows.win32")

    class DpapiCipher:
        pass

    fake_module.DpapiCipher = DpapiCipher
    monkeypatch.setitem(sys.modules, "grifo.adapters.windows.win32", fake_module)
    assert isinstance(vault.default_cipher(platform="win32"), DpapiCipher)


@pytest.mark.parametrize(
    "entry",
    [
        {**vars(make_tokens()), "access_token": 123},
        {**vars(make_tokens()), "expires_at": "amanhã"},
        "não é dict",
    ],
)
def test_chatgpt_entry_with_wrong_types_is_ignored(store, path, entry):
    path.parent.mkdir(parents=True)
    path.write_bytes(FakeCipher().protect(json.dumps({"chatgpt": entry}).encode()))
    assert store.get_chatgpt() is None


def test_unreadable_file_is_treated_as_empty(store, path):
    path.mkdir(parents=True)  # um diretório no lugar do arquivo: read_bytes dá OSError
    assert store.get_api_key(NO_ENV) == ""
