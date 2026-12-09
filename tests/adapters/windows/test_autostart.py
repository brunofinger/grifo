import contextlib

import pytest

from grifo.adapters.windows.autostart import (
    APP_VALUE,
    RUN_KEY,
    autostart_enabled,
    set_autostart,
)


class FakeWinreg:
    """In-memory stand-in for `winreg` with just what autostart uses."""

    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1

    def __init__(self, fail=False):
        self.keys: dict[tuple[str, str], dict[str, tuple[int, str]]] = {}
        self.fail = fail

    @contextlib.contextmanager
    def OpenKey(self, root, path):  # noqa: N802 (winreg name)
        if (root, path) not in self.keys:
            raise FileNotFoundError(path)
        yield (root, path)

    @contextlib.contextmanager
    def CreateKey(self, root, path):  # noqa: N802
        if self.fail:
            raise PermissionError("access denied")
        self.keys.setdefault((root, path), {})
        yield (root, path)

    def QueryValueEx(self, key, name):  # noqa: N802
        values = self.keys[key]
        if name not in values:
            raise FileNotFoundError(name)
        return values[name]

    def SetValueEx(self, key, name, reserved, kind, value):  # noqa: N802
        self.keys[key][name] = (kind, value)

    def DeleteValue(self, key, name):  # noqa: N802
        if name not in self.keys[key]:
            raise FileNotFoundError(name)
        del self.keys[key][name]


def test_turning_on_writes_the_grifo_value():
    reg = FakeWinreg()
    set_autostart(True, '"C:\\Grifo\\Grifo.exe"', reg=reg)
    assert reg.keys[("HKCU", RUN_KEY)][APP_VALUE] == (reg.REG_SZ, '"C:\\Grifo\\Grifo.exe"')
    assert autostart_enabled(reg=reg)


def test_turning_off_deletes_the_value():
    reg = FakeWinreg()
    set_autostart(True, "x", reg=reg)
    set_autostart(False, "", reg=reg)
    assert APP_VALUE not in reg.keys[("HKCU", RUN_KEY)]
    assert not autostart_enabled(reg=reg)


def test_turning_off_when_absent_is_harmless():
    reg = FakeWinreg()
    set_autostart(False, "", reg=reg)
    assert not autostart_enabled(reg=reg)


def test_enabled_without_run_key():
    assert autostart_enabled(reg=FakeWinreg()) is False


def test_registry_refusal_raises_oserror():
    with pytest.raises(OSError):
        set_autostart(True, "x", reg=FakeWinreg(fail=True))


def test_other_value_names_are_untouched():
    reg = FakeWinreg()
    set_autostart(True, "a", reg=reg)
    set_autostart(True, "b", name="Other", reg=reg)
    set_autostart(False, "", reg=reg)
    assert reg.keys[("HKCU", RUN_KEY)] == {"Other": (reg.REG_SZ, "b")}


def test_uses_the_real_winreg_module_by_default(monkeypatch):
    import sys

    reg = FakeWinreg()
    monkeypatch.setitem(sys.modules, "winreg", reg)
    set_autostart(True, "x")
    assert autostart_enabled()
