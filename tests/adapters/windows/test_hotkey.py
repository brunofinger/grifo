import pytest

from grifo.adapters.windows.hotkey import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    MOD_WIN,
    VK_RETURN,
    VK_SPACE,
    VK_TAB,
    parse_hotkey,
)


def test_default_shortcut():
    assert parse_hotkey("ctrl+alt+space") == (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_SPACE)


def test_function_key_and_case():
    assert parse_hotkey("ctrl+shift+F12") == (MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, 0x7B)


def test_win_and_letter():
    assert parse_hotkey("win+g") == (MOD_WIN | MOD_NOREPEAT, ord("G"))


@pytest.mark.parametrize(
    ("text", "vk"),
    [
        ("alt+7", ord("7")),
        ("ctrl+f1", 0x70),
        ("ctrl+F24", 0x87),
        ("alt+enter", VK_RETURN),
        ("alt+return", VK_RETURN),
        ("ctrl+tab", VK_TAB),
        (" Control + Space ", VK_SPACE),
    ],
)
def test_supported_keys(text, vk):
    assert parse_hotkey(text)[1] == vk


@pytest.mark.parametrize(
    "text",
    [
        "ctrl+",
        "foo+a",
        "",
        "a",
        "ctrl",
        "ctrl+alt",
        "ctrl+ctrl+a",
        "ctrl+f0",
        "ctrl+f25",
        "ctrl+fx",
        "ctrl+ab",
        "ctrl+é",
        "ctrl++a",
    ],
)
def test_invalid(text):
    with pytest.raises(ValueError, match="Invalid shortcut"):
        parse_hotkey(text)


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("ctrl+shift+k", "Ctrl+Shift+K"),
        ("alt+f12", "Alt+F12"),
        ("ctrl+alt+space", "Ctrl+Alt+Space"),
        ("Alt + CONTROL + Space", "Ctrl+Alt+Space"),
        ("win+shift+7", "Win+Shift+7"),
        ("ctrl+return", "Ctrl+Enter"),
        ("alt+tab", "Alt+Tab"),
    ],
)
def test_format_hotkey_normalizes_for_display(text, shown):
    from grifo.adapters.windows.hotkey import format_hotkey

    assert format_hotkey(text) == shown


@pytest.mark.parametrize("text", ["", "ctrl+", "k", "ctrl+ctrl+k", "hyper+k"])
def test_format_hotkey_rejects_invalid_text(text):
    from grifo.adapters.windows.hotkey import format_hotkey

    with pytest.raises(ValueError, match="Invalid shortcut"):
        format_hotkey(text)
