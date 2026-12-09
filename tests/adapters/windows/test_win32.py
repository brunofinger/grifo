"""Tests of the real Win32 layer. They only run on Windows (see `scripts/test-windows.ps1`).

They never touch the real clipboard or press keys; the shortcut test uses an unusual
shortcut and the autostart test uses its own registry value name.
"""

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


def test_desktop_read_only_calls():
    from grifo.adapters.windows.win32 import Win32Desktop

    d = Win32Desktop()
    assert isinstance(d.clipboard_sequence(), int)
    assert isinstance(d.modifiers_down(), bool)


def test_input_struct_has_the_windows_size():
    import ctypes

    from grifo.adapters.windows.win32 import _Input

    assert ctypes.sizeof(_Input) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)


# An unusual shortcut, so the test does not collide with one the user has.
_TEST_HOTKEY = "ctrl+alt+shift+f24"


def test_hotkey_registers_and_stops():
    from grifo.adapters.windows.win32 import HotkeyListener

    failures = []
    listener = HotkeyListener(on_triggered=lambda: None, on_failed=failures.append)
    try:
        assert listener.start(_TEST_HOTKEY) is True
        assert listener.start(_TEST_HOTKEY) is True  # restarting replaces the registration
    finally:
        listener.stop()
    listener.stop()  # stopping twice is harmless
    assert failures == []


def test_hotkey_taken_calls_on_failed():
    from grifo.adapters.windows.win32 import HotkeyListener

    first = HotkeyListener(on_triggered=lambda: None, on_failed=lambda m: None)
    failures = []
    second = HotkeyListener(on_triggered=lambda: None, on_failed=failures.append)
    try:
        assert first.start(_TEST_HOTKEY)
        assert second.start(_TEST_HOTKEY) is False
    finally:
        first.stop()
        second.stop()
    assert len(failures) == 1 and _TEST_HOTKEY in failures[0]


def test_hotkey_rejects_invalid_text():
    from grifo.adapters.windows.win32 import HotkeyListener

    with pytest.raises(ValueError):
        HotkeyListener(lambda: None, lambda m: None).start("ctrl+")


def test_autostart_roundtrip():
    from grifo.adapters.windows.autostart import autostart_enabled, set_autostart

    name = "GrifoTest"
    try:
        set_autostart(True, '"C:\\Grifo\\grifo.exe"', name=name)
        assert autostart_enabled(name)
        set_autostart(False, "", name=name)
        assert not autostart_enabled(name)
        set_autostart(False, "", name=name)  # removing twice is harmless
    finally:
        set_autostart(False, "", name=name)


def test_hotkey_message_calls_on_triggered():
    import threading

    from grifo.adapters.windows import win32

    fired = threading.Event()
    listener = win32.HotkeyListener(on_triggered=fired.set, on_failed=lambda m: None)
    try:
        assert listener.start(_TEST_HOTKEY)
        # Post the message Windows would send, instead of pressing real keys.
        win32._user32.PostThreadMessageW(listener._thread_id, win32._WM_HOTKEY, win32._HOTKEY_ID, 0)
        assert fired.wait(2)
    finally:
        listener.stop()
