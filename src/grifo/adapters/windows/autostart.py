r"""Start Grifo with Windows: the `Grifo` value in the current user's `Run` registry key.

`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`.

The registry module is injectable, so this runs (with a fake) on any system.
"""

from __future__ import annotations

import contextlib
from types import ModuleType
from typing import Any

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE = "Grifo"


def _registry(reg: Any | None) -> ModuleType | Any:
    """Return the registry module to use.

    Args:
        reg: An injected stand-in for `winreg`, or `None` for the real one.

    Returns:
        `reg`, or the real `winreg` (only importable on Windows).
    """
    if reg is not None:
        return reg
    import winreg

    return winreg


def autostart_enabled(name: str = APP_VALUE, reg: Any | None = None) -> bool:
    """Tell whether Grifo starts with Windows.

    Args:
        name: Value name in the `Run` key.
        reg: Stand-in for `winreg` (tests).

    Returns:
        `True` if the current user's `Run` key has the value.
    """
    winreg = _registry(reg)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, name)
    except FileNotFoundError:
        return False
    return True


def set_autostart(
    enabled: bool, command: str, name: str = APP_VALUE, reg: Any | None = None
) -> None:
    """Turn starting with Windows on or off for the current user.

    Args:
        enabled: Whether to start with Windows.
        command: Command line to run at sign-in (e.g. the quoted `.exe` path).
        name: Value name in the `Run` key.
        reg: Stand-in for `winreg` (tests).

    Raises:
        OSError: If the registry refuses the change.
    """
    winreg = _registry(reg)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)
        else:
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteValue(key, name)
