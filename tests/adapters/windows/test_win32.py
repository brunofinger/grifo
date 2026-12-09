"""Tests of the real DPAPI. They only run on Windows (see `scripts/test-windows.ps1`)."""

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_dpapi_roundtrip():
    from grifo.adapters.windows.win32 import DpapiCipher

    c = DpapiCipher()
    blob = c.protect("secret ação".encode())
    assert b"secret" not in blob
    assert c.unprotect(blob).decode() == "secret ação"


def test_dpapi_rejects_garbage():
    from grifo.adapters.windows.win32 import DpapiCipher

    with pytest.raises(ValueError):
        DpapiCipher().unprotect(b"garbage")


def test_vault_with_dpapi_handles_large_tokens(tmp_path: Path):
    from grifo.adapters.storage.vault import ChatGPTTokens, SecretStore
    from grifo.adapters.windows.win32 import DpapiCipher

    store = SecretStore(tmp_path / "vault.bin", DpapiCipher())
    tokens = ChatGPTTokens("oaiapp_1", "acc", "ref-SECRET", "id" * 3000, 1.0, "s")
    store.set_chatgpt(tokens)
    assert b"ref-SECRET" not in (tmp_path / "vault.bin").read_bytes()
    assert SecretStore(tmp_path / "vault.bin", DpapiCipher()).get_chatgpt() == tokens
