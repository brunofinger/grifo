"""Global shortcut text parsing (pure Python; importable on any platform).

The Win32 listener that registers the shortcut lives in `win32.py`.
"""

from __future__ import annotations

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SPACE = 0x20
VK_F1 = 0x70

_MODIFIERS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
}
_NAMED_KEYS = {"space": VK_SPACE, "enter": VK_RETURN, "return": VK_RETURN, "tab": VK_TAB}
_SHOWN_MODIFIERS = ((MOD_WIN, "Win"), (MOD_CONTROL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift"))
_SHOWN_KEYS = {VK_SPACE: "Space", VK_RETURN: "Enter", VK_TAB: "Tab"}


def _virtual_key(name: str) -> int | None:
    """Map a key name to its Windows virtual-key code.

    Args:
        name: Lowercase key name (`a`, `7`, `f12`, `space`, …).

    Returns:
        The virtual-key code, or `None` if the name is not a supported key.
    """
    if name in _NAMED_KEYS:
        return _NAMED_KEYS[name]
    if len(name) == 1 and ("a" <= name <= "z" or "0" <= name <= "9"):
        return ord(name.upper())
    if name.startswith("f") and name[1:].isdigit():
        number = int(name[1:])
        if 1 <= number <= 24:
            return VK_F1 + number - 1
    return None


def parse_hotkey(text: str) -> tuple[int, int]:
    """Parse a shortcut like `ctrl+alt+space` for `RegisterHotKey`.

    Accepts the modifiers ctrl, alt, shift and win, followed by exactly one key: a letter,
    a digit, F1–F24, space, enter or tab. Case and spaces around the parts are ignored.

    Args:
        text: The shortcut text.

    Returns:
        `(modifiers, vk)`: the `MOD_*` flags (always with `MOD_NOREPEAT`) and the
        virtual-key code.

    Raises:
        ValueError: If the text is not a valid shortcut.
    """
    parts = [p.strip().lower() for p in text.split("+")]
    if len(parts) < 2 or any(not p for p in parts):
        raise ValueError(f"Invalid shortcut: {text!r}")
    modifiers = MOD_NOREPEAT
    for part in parts[:-1]:
        flag = _MODIFIERS.get(part)
        if flag is None or modifiers & flag:
            raise ValueError(f"Invalid shortcut: {text!r}")
        modifiers |= flag
    vk = _virtual_key(parts[-1])
    if vk is None:
        raise ValueError(f"Invalid shortcut: {text!r}")
    return modifiers, vk


def format_hotkey(text: str) -> str:
    """Write a shortcut the way Windows shows it, e.g. `Ctrl+Shift+K`.

    Modifiers come in a fixed order (Win, Ctrl, Alt, Shift), so the same keys always
    read the same however they were typed.

    Args:
        text: The shortcut text, e.g. `shift+ctrl+k`.

    Returns:
        The display text.

    Raises:
        ValueError: If the text is not a valid shortcut.
    """
    modifiers, vk = parse_hotkey(text)
    names = [name for flag, name in _SHOWN_MODIFIERS if modifiers & flag]
    if vk in _SHOWN_KEYS:
        key = _SHOWN_KEYS[vk]
    elif vk >= VK_F1:
        key = f"F{vk - VK_F1 + 1}"
    else:
        key = chr(vk)
    return "+".join([*names, key])
