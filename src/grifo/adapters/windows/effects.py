"""Windows 11 window effects: acrylic behind the palette and title bars that follow dark mode.

The DWM calls are injected, so the rules here are tested on any system.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

log = logging.getLogger(__name__)

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMWCP_ROUND = 2
DWMSBT_TRANSIENTWINDOW = 3  # acrylic, meant for pop-ups
BACKDROP_BUILD = 22621  # Windows 11 22H2: first build with DWMWA_SYSTEMBACKDROP_TYPE
DARK_TITLE_BUILD = 19041  # Windows 10 2004: DWMWA_USE_IMMERSIVE_DARK_MODE = 20

SetAttribute = Callable[[int, int, int], int]


def windows_build(get_version: Callable[[], object] | None = None) -> int:
    """Read the Windows build number.

    Args:
        get_version: `sys.getwindowsversion`; defaults to it when it exists.

    Returns:
        The build, or 0 when this is not Windows.
    """
    get_version = get_version or getattr(sys, "getwindowsversion", None)
    return getattr(get_version(), "build", 0) if get_version else 0


ExtendFrame = Callable[[int], int]


class WindowEffects:
    """Asks Windows for the effects each build supports.

    Attributes:
        build: The Windows build number.
    """

    def __init__(self, build: int, set_attribute: SetAttribute, extend_frame: ExtendFrame):
        """Create the effects for one Windows build.

        Args:
            build: `sys.getwindowsversion().build`.
            set_attribute: `DwmSetWindowAttribute` for integer values; returns an `HRESULT`.
            extend_frame: `DwmExtendFrameIntoClientArea` with all margins -1.
        """
        self.build = build
        self._set = set_attribute
        self._extend = extend_frame

    @property
    def backdrop_available(self) -> bool:
        """Whether this build has system backdrops (Mica/acrylic).

        Returns:
            `True` on Windows 11 22H2 and later.
        """
        return self.build >= BACKDROP_BUILD

    def popup(self, hwnd: int, dark: bool) -> bool:
        """Put acrylic and rounded corners behind a frameless pop-up.

        Args:
            hwnd: Window handle.
            dark: Whether the theme is dark (tints the acrylic).

        Returns:
            Whether every call worked; `False` (solid background) on older builds.
        """
        if not self.backdrop_available:
            return False
        results = [
            self._set(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, int(dark)),
            self._set(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND),
            self._extend(hwnd),
            self._set(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_TRANSIENTWINDOW),
        ]
        ok = all(result == 0 for result in results)
        if not ok:
            log.info("Acrylic not available here; using the solid background")
        return ok

    def title_bar(self, hwnd: int, dark: bool) -> None:
        """Make a normal window's title bar dark or light like the theme.

        Args:
            hwnd: Window handle.
            dark: Whether the theme is dark.
        """
        if self.build >= DARK_TITLE_BUILD:
            self._set(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, int(dark))
