"""Testes da DPAPI real. Só rodam no Windows (ver `scripts/test-windows.ps1`)."""

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="só no Windows")


def test_dpapi_roundtrip():
    from grifo.adapters.windows.win32 import DpapiCipher

    c = DpapiCipher()
    blob = c.protect("ação secreta".encode())
    assert b"secreta" not in blob
    assert c.unprotect(blob).decode() == "ação secreta"


def test_dpapi_rejects_garbage():
    from grifo.adapters.windows.win32 import DpapiCipher

    with pytest.raises(ValueError):
        DpapiCipher().unprotect(b"lixo")


def test_vault_with_dpapi_handles_large_tokens(tmp_path: Path):
    from grifo.adapters.storage.vault import ChatGPTTokens, SecretStore
    from grifo.adapters.windows.win32 import DpapiCipher

    store = SecretStore(tmp_path / "vault.bin", DpapiCipher())
    tokens = ChatGPTTokens("oaiapp_1", "acc", "ref-SEGREDO", "id" * 3000, 1.0, "s")
    store.set_chatgpt(tokens)
    assert b"ref-SEGREDO" not in (tmp_path / "vault.bin").read_bytes()
    assert SecretStore(tmp_path / "vault.bin", DpapiCipher()).get_chatgpt() == tokens
