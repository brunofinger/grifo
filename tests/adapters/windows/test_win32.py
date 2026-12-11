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
    caret = d.caret_position()  # whatever is focused while the tests run
    assert caret is None or (len(caret) == 2 and all(isinstance(v, int) for v in caret))


def test_foreground_window_and_activate_window():
    from grifo.adapters.windows.win32 import Win32Desktop

    d = Win32Desktop()
    handle = d.foreground_window()
    assert isinstance(handle, int) and handle >= 0
    assert d.activate_window(0) is False
    assert d.activate_window(0x7FFFFFF1) is False  # not a window


def test_activate_window_checks_which_window_got_the_focus(monkeypatch):
    # With Windows' answers faked, so the test never takes the focus from the user.
    from grifo.adapters.windows import win32

    class User32:
        def __init__(self, focused, allowed):
            self.focused, self.allowed, self.asked = focused, allowed, []

        def IsWindow(self, handle):  # noqa: N802 (Win32 name)
            return True

        def GetForegroundWindow(self):  # noqa: N802 (Win32 name)
            return self.focused

        def SetForegroundWindow(self, handle):  # noqa: N802 (Win32 name)
            self.asked.append(handle)
            if self.allowed:
                self.focused = handle
            return True  # Windows may say yes and still only flash the taskbar

    for focused, allowed, asked, result in (
        (5, False, [], True),  # already there
        (9, True, [5], True),
        (9, False, [5], False),
        (None, False, [5], False),
    ):
        fake = User32(focused, allowed)
        monkeypatch.setattr(win32, "_user32", fake)
        assert win32.Win32Desktop().activate_window(5) is result
        assert fake.asked == asked


def test_gui_thread_info_struct_has_the_windows_size():
    import ctypes

    from grifo.adapters.windows.win32 import _GUIThreadInfo

    assert ctypes.sizeof(_GUIThreadInfo) == (72 if ctypes.sizeof(ctypes.c_void_p) == 8 else 48)


def test_input_struct_has_the_windows_size():
    import ctypes

    from grifo.adapters.windows.win32 import _Input

    assert ctypes.sizeof(_Input) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)


# An unusual shortcut, so the test does not collide with one the user has.
_TEST_HOTKEY = "ctrl+alt+shift+f24"


_OTHER_HOTKEY = "ctrl+alt+shift+f23"
_THIRD_HOTKEY = "ctrl+alt+shift+f22"


def _post_hotkey(win32, listener, bid):
    """Post the WM_HOTKEY Windows would send for a binding, instead of pressing keys."""
    hotkey_id = next(i for i, b in listener._ids.items() if b == bid)
    win32._user32.PostThreadMessageW(listener._thread_id, win32._WM_HOTKEY, hotkey_id, 0)


def test_two_bindings_register_and_each_message_names_its_binding():
    import queue

    from grifo.adapters.windows import win32

    fired = queue.Queue()
    listener = win32.HotkeyListener(on_triggered=fired.put)
    try:
        assert listener.start({"palette": _TEST_HOTKEY, "action:ai_fix": _OTHER_HOTKEY}) == {}
        _post_hotkey(win32, listener, "action:ai_fix")
        assert fired.get(timeout=2) == "action:ai_fix"
        _post_hotkey(win32, listener, "palette")
        assert fired.get(timeout=2) == "palette"
    finally:
        listener.stop()


def test_switching_keeps_unchanged_bindings_and_releases_removed_ones():
    from grifo.adapters.windows import win32

    listener = win32.HotkeyListener(on_triggered=lambda bid: None)
    probe = win32.HotkeyListener(on_triggered=lambda bid: None)
    try:
        assert listener.start({"palette": _TEST_HOTKEY, "action:a": _OTHER_HOTKEY}) == {}
        ids = dict(listener._ids)
        assert listener.start({"palette": _TEST_HOTKEY, "action:a": _OTHER_HOTKEY}) == {}
        assert listener._ids == ids  # nothing re-registered
        assert listener.start({"palette": _TEST_HOTKEY}) == {}
        assert probe.start({"x": _OTHER_HOTKEY}) == {}  # released by `listener`
        assert probe.start({"x": _TEST_HOTKEY}) == {"x": win32.TAKEN}  # still held
    finally:
        listener.stop()
        probe.stop()
    listener.stop()  # stopping twice is harmless


def test_bug_taken_new_shortcut_keeps_the_old_one_and_the_others_still_switch():
    # Switching used to unregister the working shortcut before trying the new one.
    import queue

    from grifo.adapters.windows import win32

    fired = queue.Queue()
    listener = win32.HotkeyListener(on_triggered=fired.put)
    owner = win32.HotkeyListener(on_triggered=lambda bid: None)
    try:
        assert listener.start({"palette": _TEST_HOTKEY, "action:a": _THIRD_HOTKEY}) == {}
        assert owner.start({"other program": _OTHER_HOTKEY}) == {}
        failures = listener.start({"palette": _TEST_HOTKEY, "action:a": _OTHER_HOTKEY})
        assert failures == {"action:a": win32.TAKEN}
        _post_hotkey(win32, listener, "action:a")  # still on its old shortcut
        assert fired.get(timeout=2) == "action:a"
        _post_hotkey(win32, listener, "palette")  # the other binding still works
        assert fired.get(timeout=2) == "palette"
    finally:
        listener.stop()
        owner.stop()


def test_stop_unregisters_everything():
    from grifo.adapters.windows import win32

    listener = win32.HotkeyListener(on_triggered=lambda bid: None)
    probe = win32.HotkeyListener(on_triggered=lambda bid: None)
    try:
        assert listener.start({"palette": _TEST_HOTKEY, "action:a": _OTHER_HOTKEY}) == {}
        listener.stop()
        assert probe.start({"a": _TEST_HOTKEY, "b": _OTHER_HOTKEY}) == {}
        assert listener.start({"palette": _THIRD_HOTKEY}) == {}  # can start again
    finally:
        listener.stop()
        probe.stop()


def test_hotkey_rejects_invalid_text():
    from grifo.adapters.windows.win32 import HotkeyListener

    listener = HotkeyListener(lambda bid: None)
    with pytest.raises(ValueError):
        listener.start({"palette": "ctrl+"})
    listener.stop()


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


def test_window_facts_of_the_taskbar_and_of_no_window():
    import ctypes

    from grifo.adapters.windows.win32 import Win32Desktop
    from grifo.core.ports import WindowFacts

    desktop = Win32Desktop()
    taskbar = ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None)
    facts = desktop.window_facts(taskbar)
    assert facts.program.lower() == "explorer.exe" and facts.fullscreen is False
    assert desktop.window_facts(0) == WindowFacts()
