"""Replace the selection in the program the user came from, by simulating Ctrl+V."""

from __future__ import annotations

from collections.abc import Callable

from grifo.adapters.selection import restore_clipboard, wait_for_modifiers
from grifo.core.actions import ActionError
from grifo.core.ports import Desktop

FOCUS_DELAY_MS = 150
PASTE_DELAY_MS = 400


def replace_with(desktop: Desktop, text: str, hide: Callable[[], None]) -> None:
    """Paste `text` over the selection and give the user's clipboard back.

    Args:
        desktop: The desktop.
        text: The text to paste.
        hide: Hides the palette so the focus goes back to the previous program.

    Raises:
        ActionError: If `text` is empty.
    """
    if not text:
        raise ActionError("Nothing to replace")
    old = desktop.get_clipboard()
    desktop.set_clipboard(text)
    hide()
    desktop.sleep(FOCUS_DELAY_MS)
    wait_for_modifiers(desktop)  # Ctrl+V with Shift still held would be something else
    desktop.send_paste()
    desktop.sleep(PASTE_DELAY_MS)
    restore_clipboard(desktop, old)
