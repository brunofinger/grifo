import logging
import types

from grifo.adapters.windows.effects import (
    BACKDROP_BUILD,
    DARK_TITLE_BUILD,
    DWMSBT_TRANSIENTWINDOW,
    DWMWA_SYSTEMBACKDROP_TYPE,
    DWMWA_USE_IMMERSIVE_DARK_MODE,
    DWMWA_WINDOW_CORNER_PREFERENCE,
    DWMWCP_ROUND,
    WindowEffects,
    windows_build,
)


class FakeDwm:
    def __init__(self, result=0):
        self.calls = []
        self.result = result

    def set_attribute(self, hwnd, attribute, value):
        self.calls.append(("set", hwnd, attribute, value))
        return self.result

    def extend_frame(self, hwnd):
        self.calls.append(("extend", hwnd))
        return 0


def effects(build, result=0):
    dwm = FakeDwm(result)
    return WindowEffects(build, dwm.set_attribute, dwm.extend_frame), dwm


def test_acrylic_is_requested_only_on_windows_11():
    old, dwm = effects(BACKDROP_BUILD - 1)
    assert not old.backdrop_available and old.popup(7, True) is False
    assert dwm.calls == []


def test_popup_on_windows_11_asks_for_dark_round_acrylic():
    new, dwm = effects(BACKDROP_BUILD)
    assert new.popup(7, True) is True
    assert dwm.calls == [
        ("set", 7, DWMWA_USE_IMMERSIVE_DARK_MODE, 1),
        ("set", 7, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND),
        ("extend", 7),
        ("set", 7, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_TRANSIENTWINDOW),
    ]


def test_failed_call_falls_back_to_the_solid_background(caplog):
    new, _ = effects(BACKDROP_BUILD, result=-2147024809)  # E_INVALIDARG
    with caplog.at_level(logging.INFO):
        assert new.popup(7, False) is False
    assert "solid background" in caplog.text


def test_title_bar_follows_dark_mode_where_supported():
    new, dwm = effects(DARK_TITLE_BUILD)
    new.title_bar(9, False)
    assert dwm.calls == [("set", 9, DWMWA_USE_IMMERSIVE_DARK_MODE, 0)]
    old, dwm = effects(DARK_TITLE_BUILD - 1)
    old.title_bar(9, True)
    assert dwm.calls == []


def test_windows_build():
    assert windows_build(lambda: types.SimpleNamespace(build=22631)) == 22631
    assert windows_build(lambda: object()) == 0


def test_windows_build_without_windows_is_zero():
    import sys

    if sys.platform != "win32":
        assert windows_build() == 0
    else:
        assert windows_build() > 0
