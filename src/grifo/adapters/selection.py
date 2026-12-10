"""Capture the text selected in any program, by simulating Ctrl+C."""

from __future__ import annotations

from grifo.core.ports import Desktop

STEP_MS = 20
MODIFIERS_TIMEOUT_MS = 500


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


def wait_for_modifiers(desktop: Desktop, timeout_ms: int = MODIFIERS_TIMEOUT_MS) -> None:
    """Wait until the user releases Ctrl/Alt/Shift/Win, or the timeout ends.

    Otherwise the simulated Ctrl+C would become, for example, Ctrl+Alt+C.

    Args:
        desktop: The desktop.
        timeout_ms: Maximum wait.
    """
    waited = 0
    while desktop.modifiers_down() and waited < timeout_ms:
        desktop.sleep(STEP_MS)
        waited += STEP_MS


def capture_selection(desktop: Desktop, timeout_ms: int = 400) -> str:
    """Copy the current selection and give the user's clipboard back.

    Args:
        desktop: The desktop.
        timeout_ms: How long to wait for the focused program to update the clipboard.

    Returns:
        The selected text, or `""` if nothing was copied in time.
    """
    wait_for_modifiers(desktop)
    old = desktop.get_clipboard()
    seq = desktop.clipboard_sequence()
    desktop.send_copy()
    waited = 0
    changed = desktop.clipboard_sequence() != seq
    while not changed and waited < timeout_ms:
        desktop.sleep(STEP_MS)
        waited += STEP_MS
        changed = desktop.clipboard_sequence() != seq
    text = (desktop.get_clipboard() or "") if changed else ""
    restore_clipboard(desktop, old)
    return text


def capture_selection_or_word(desktop: Desktop, timeout_ms: int = 400) -> str:
    """Copy the selection; with nothing selected, select the word just typed and copy it.

    Used by action shortcuts, so a typo can be fixed right after typing it.

    Args:
        desktop: The desktop.
        timeout_ms: How long to wait for each copy.

    Returns:
        The selected text, the word before the cursor, or `""` if neither was copied.
    """
    text = capture_selection(desktop, timeout_ms)
    if text.strip():
        return text
    desktop.send_select_word_left()
    return capture_selection(desktop, timeout_ms)
