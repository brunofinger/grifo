"""Tray icon: the app's only permanent presence, with its menu."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from grifo.ui.icon import app_icon


def pretty_hotkey(hotkey: str) -> str:
    """Write a shortcut the way Windows shows it.

    Args:
        hotkey: Shortcut text, e.g. `ctrl+alt+space`.

    Returns:
        E.g. `Ctrl+Alt+Space`; F-keys in capitals (`F12`).
    """
    parts = [p.strip() for p in hotkey.split("+")]
    return "+".join(
        p.upper() if len(p) <= 3 and p[:1] in "fF" and p[1:].isdigit() else p.capitalize()
        for p in parts
    )


class Tray(QSystemTrayIcon):
    """Tray icon with "Open palette", "Text from screen", "Selection bar", "Settings", "Quit".

    Attributes:
        menu: The context menu.
        stop_action: "Stop reading", shown only while a text is read aloud.
        bar_action: "Selection bar", checked while the bar is on.
    """

    def __init__(
        self,
        hotkey: str,
        on_open: Callable[[], None],
        on_screen_text: Callable[[], None],
        on_stop_reading: Callable[[], None],
        on_settings: Callable[[], None],
        on_quit: Callable[[], None],
        bar_enabled: bool = False,
        on_bar: Callable[[bool], None] | None = None,
    ):
        """Create the tray icon (call `show()` to display it).

        Args:
            hotkey: The current shortcut, for the tooltip.
            on_open: Opens the palette.
            on_screen_text: Lets the user pick text from the screen.
            on_stop_reading: Stops reading aloud.
            on_settings: Opens the settings.
            on_quit: Quits Grifo.
            bar_enabled: Whether the selection bar is on.
            on_bar: Called with the new state when "Selection bar" is clicked; `None`
                leaves the item out (no bar outside Windows).
        """
        super().__init__(app_icon())
        self.menu = QMenu()
        self.menu.addAction("Open palette", on_open)
        self.menu.addAction("Text from screen", on_screen_text)
        self.stop_action = self.menu.addAction("Stop reading", on_stop_reading)
        self.stop_action.setVisible(False)
        self.bar_action = self.menu.addAction("Selection bar")
        self.bar_action.setCheckable(True)
        self.bar_action.setChecked(bar_enabled)
        self.bar_action.setVisible(on_bar is not None)
        if on_bar is not None:
            self.bar_action.toggled.connect(on_bar)
        self.menu.addAction("Settings", on_settings)
        self.menu.addSeparator()
        self.menu.addAction("Quit", on_quit)
        self.setContextMenu(self.menu)
        self.set_hotkey(hotkey)
        self._on_open = on_open
        self.activated.connect(self._activated)

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        """Open the palette on a plain click of the icon.

        Args:
            reason: How the icon was activated.
        """
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._on_open()

    def dispose(self) -> None:
        """Hide the icon and delete it and its menu (the menu has no Qt parent)."""
        self.hide()
        self.menu.deleteLater()
        self.deleteLater()

    def set_hotkey(self, hotkey: str) -> None:
        """Update the tooltip with the shortcut.

        Args:
            hotkey: Shortcut text.
        """
        self.setToolTip(f"Grifo — {pretty_hotkey(hotkey)}")

    def set_bar_enabled(self, enabled: bool) -> None:
        """Tick or clear "Selection bar" without calling back (the settings changed it).

        Args:
            enabled: Whether the bar is on.
        """
        blocked = self.bar_action.blockSignals(True)
        self.bar_action.setChecked(enabled)
        self.bar_action.blockSignals(blocked)

    def set_speaking(self, speaking: bool) -> None:
        """Offer "Stop reading" only while there is something to stop.

        Args:
            speaking: Whether a text is being read aloud.
        """
        self.stop_action.setVisible(speaking)

    def notify(self, message: str) -> None:
        """Show a balloon message from the tray.

        Args:
            message: The text.
        """
        self.showMessage("Grifo", message, QSystemTrayIcon.MessageIcon.Warning)
