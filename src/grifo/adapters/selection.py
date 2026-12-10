"""Capture the text selected in any program, by simulating Ctrl+C."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from grifo.core.ports import Desktop

log = logging.getLogger(__name__)

STEP_MS = 20
MODIFIERS_TIMEOUT_MS = 500
# Longer when reading: people hold a shortcut for a second without noticing.
CAPTURE_MODIFIERS_TIMEOUT_MS = 2000


@dataclass(frozen=True)
class Capture:
    """What a capture read: the selection, and the clipboard the user had before it.

    Attributes:
        text: The selected text, or `""` if nothing was copied.
        clipboard: The user's clipboard text from before the copy (for `{clipboard}`),
            or `None` if it held no text. Never logged.
    """

    text: str
    clipboard: str | None = None


def restore_clipboard(desktop: Desktop, old: str | None) -> None:
    """Put back the clipboard the user had before.

    Args:
        desktop: The desktop.
        old: The previous clipboard text, or `None` if it held no text.
    """
    if old is None:
        desktop.clear_clipboard()
    else:
        desktop.set_clipboard(old)


def wait_for_modifiers(desktop: Desktop, timeout_ms: int = MODIFIERS_TIMEOUT_MS) -> bool:
    """Wait until the user releases Ctrl/Alt/Shift/Win, or the timeout ends.

    Otherwise the simulated Ctrl+C would become, for example, Ctrl+Alt+C.

    Args:
        desktop: The desktop.
        timeout_ms: Maximum wait.

    Returns:
        Whether they were released in time.
    """
    waited = 0
    while desktop.modifiers_down():
        if waited >= timeout_ms:
            return False
        desktop.sleep(STEP_MS)
        waited += STEP_MS
    return True


def capture_selection(desktop: Desktop, timeout_ms: int = 400) -> Capture:
    """Copy the current selection and give the user's clipboard back.

    The clipboard is read before the simulated Ctrl+C, so `Capture.clipboard` is what
    the user had copied, not the selection. A program empties the clipboard before
    filling it, so the first change may come with no text yet: the wait goes on until there
    is text. When nothing is captured, the log says why (never the text).

    Args:
        desktop: The desktop.
        timeout_ms: How long to wait for the focused program to update the clipboard.

    Returns:
        The selected text (`""` if nothing was copied in time) and the user's clipboard.
    """
    released = wait_for_modifiers(desktop, CAPTURE_MODIFIERS_TIMEOUT_MS)
    old = desktop.get_clipboard()
    seq = desktop.clipboard_sequence()
    desktop.send_copy()
    waited = 0
    while True:
        changed = desktop.clipboard_sequence() != seq
        text = (desktop.get_clipboard() or "") if changed else ""
        if text or waited >= timeout_ms:
            break
        desktop.sleep(STEP_MS)
        waited += STEP_MS
    restore_clipboard(desktop, old)
    if not text:
        if not released:
            reason = "the shortcut keys were still held"
        elif changed:
            reason = "the clipboard has no text"
        else:
            reason = "the clipboard did not change"
        log.info("No text captured after %d ms: %s", waited, reason)
    return Capture(text, old)


def capture_selection_or_word(desktop: Desktop, timeout_ms: int = 400) -> Capture:
    """Copy the selection; with nothing selected, select the word just typed and copy it.

    Used by action shortcuts, so a typo can be fixed right after typing it.

    Args:
        desktop: The desktop.
        timeout_ms: How long to wait for each copy.

    Returns:
        The selected text, the word before the cursor, or `""` if neither was copied;
        with the clipboard read before the first copy.
    """
    first = capture_selection(desktop, timeout_ms)
    if first.text.strip():
        return first
    desktop.send_select_word_left()
    return Capture(capture_selection(desktop, timeout_ms).text, first.clipboard)
