"""Rules that turn raw mouse and key events into "the user may have just selected text".

Pure Python: the Windows hooks (`adapters/windows/input_watch.py`) feed events in, and the
selection bar shows where a `Gesture` comes out. Keys are only sorted into kinds; which key
was typed never leaves `key_kind`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

DOWN = "down"
UP = "up"
OTHER = "other"  # another button or the wheel: whatever was going on is not a selection

MIN_DRAG = 6  # pixels the mouse must move between press and release to count as a drag
CLICK_SLOP = 4  # pixels two clicks may be apart and still count as a double click

DRAG = "drag"
DOUBLE = "double"
TRIPLE = "triple"
SHIFT = "shift"
KEYS = "keys"  # selected with the keyboard: Shift+arrows, Shift+Home…, Ctrl+A

# Kinds of key events (`key_kind`).
SELECT_KEY = "select_key"  # a key that selects text: Shift+navigation key, Ctrl+A
OTHER_KEY = "other_key"  # any other key going down (typing, shortcuts)
MODS_UP = "mods_up"  # Shift or Ctrl went up and neither is held any more

# Windows virtual-key codes.
VK_SHIFT, VK_CONTROL = 0x10, 0x11
VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL = 0xA0, 0xA1, 0xA2, 0xA3
VK_LEFT = 0x25
VK_A = 0x41
SHIFT_KEYS = frozenset({VK_SHIFT, VK_LSHIFT, VK_RSHIFT})
CTRL_KEYS = frozenset({VK_CONTROL, VK_LCONTROL, VK_RCONTROL})
# Page Up, Page Down, End, Home, Left, Up, Right, Down.
NAVIGATION_KEYS = frozenset(range(0x21, 0x29))
# Keys that only change others: Shift, Ctrl, Alt (both sides), Win, Caps Lock.
MODIFIER_KEYS = SHIFT_KEYS | CTRL_KEYS | frozenset({0x12, 0xA4, 0xA5, 0x5B, 0x5C, 0x14})


def key_kind(vk: int, down: bool, shift: bool, ctrl: bool, alt: bool) -> str | None:
    """Sort a key event into what matters for the selection bar.

    Args:
        vk: The virtual-key code.
        down: Whether the key went down (else up).
        shift: Whether a Shift key is held (counting this key, if it is one).
        ctrl: Whether a Ctrl key is held (counting this key, if it is one).
        alt: Whether an Alt key is held.

    Returns:
        `SELECT_KEY`, `OTHER_KEY` or `MODS_UP`; `None` when the event says nothing (a
        modifier going down, a key going up, Shift going up while Ctrl is held).
    """
    if not down:
        if vk in SHIFT_KEYS:
            return None if ctrl else MODS_UP
        if vk in CTRL_KEYS:
            return None if shift else MODS_UP
        return None
    if vk in MODIFIER_KEYS:
        return None
    if shift and vk in NAVIGATION_KEYS:
        return SELECT_KEY
    if ctrl and not shift and not alt and vk == VK_A:
        return SELECT_KEY
    return OTHER_KEY


@dataclass(frozen=True)
class MouseEvent:
    """One event of the left mouse button (or `OTHER` for anything that cancels).

    Attributes:
        kind: `DOWN`, `UP` or `OTHER`.
        x: Screen x, in physical pixels.
        y: Screen y, in physical pixels.
        time_ms: When it happened, in milliseconds (any steady clock).
        ibeam: Whether the pointer was the text cursor (I-beam) at that moment.
        shift: Whether Shift was held.
    """

    kind: str
    x: int
    y: int
    time_ms: int
    ibeam: bool = False
    shift: bool = False


@dataclass(frozen=True)
class Gesture:
    """The end of what was probably a text selection.

    Attributes:
        x: Screen x of the mouse release, in physical pixels; `None` for `KEYS`.
        y: Screen y of the mouse release, in physical pixels; `None` for `KEYS`.
        kind: `DRAG`, `DOUBLE`, `TRIPLE`, `SHIFT` or `KEYS`.
    """

    x: int | None
    y: int | None
    kind: str


class GestureTracker:
    """Follows the left button and the keys, and tells when a selection likely ended.

    A mouse gesture needs the press to start on the text cursor (I-beam), which leaves out
    moving windows, dragging files and drawing. Then it is a drag of at least `MIN_DRAG`
    pixels, a double or triple click, or a Shift+click. A keyboard gesture is one or more
    selecting keys (`SELECT_KEY`), ended by letting Shift and Ctrl go (`MODS_UP`).

    Attributes:
        double_click_ms: Longest time between two presses of a double click (the system's).
    """

    def __init__(self, double_click_ms: int):
        """Create the tracker.

        Args:
            double_click_ms: Longest time between two presses of a double click.
        """
        self.double_click_ms = double_click_ms
        self._press: MouseEvent | None = None
        self._last_press: MouseEvent | None = None
        self._clicks = 0
        self._keys_selecting = False

    def feed_key(self, kind: str) -> Gesture | None:
        """Take one key event, already sorted by `key_kind`.

        Args:
            kind: `SELECT_KEY`, `OTHER_KEY` or `MODS_UP`.

        Returns:
            A `KEYS` gesture when the modifiers went up after selecting keys, else `None`.
        """
        if kind == SELECT_KEY:
            self._keys_selecting = True
            return None
        selecting, self._keys_selecting = self._keys_selecting, False
        if kind == MODS_UP and selecting:
            return Gesture(None, None, KEYS)
        return None

    def feed(self, event: MouseEvent) -> Gesture | None:
        """Take one event.

        Args:
            event: The next mouse event, in order.

        Returns:
            A gesture when this release ended a likely selection, else `None`.
        """
        if event.kind == DOWN:
            self._down(event)
            return None
        press, self._press = self._press, None
        if event.kind != UP:
            self._last_press = None
            return None
        if press is None:
            return None
        return self._gesture(press, event)

    def _down(self, event: MouseEvent) -> None:
        """Start a press, counting it as the next click of a double or triple click.

        A press that goes on with a multi-click on the text counts as on the text too:
        Windows may report another cursor by then (the bar has just shown).

        Args:
            event: The `DOWN` event.
        """
        last = self._last_press
        if last is not None and self._close(last, event):
            self._clicks += 1
            if last.ibeam and not event.ibeam:
                event = replace(event, ibeam=True)
        else:
            self._clicks = 1
        self._press = self._last_press = event

    def _close(self, first: MouseEvent, second: MouseEvent) -> bool:
        """Tell whether two presses are near enough in time and place to be one double click.

        Args:
            first: The earlier press.
            second: The later press.

        Returns:
            `True` when they belong to the same multi-click.
        """
        return (
            second.time_ms - first.time_ms <= self.double_click_ms
            and _distance(first, second) <= CLICK_SLOP
        )

    def _gesture(self, press: MouseEvent, release: MouseEvent) -> Gesture | None:
        """Decide what a press and its release were.

        Args:
            press: The `DOWN` event.
            release: The `UP` event.

        Returns:
            The gesture, or `None` when it was not a selection.
        """
        if not press.ibeam:
            return None
        if _distance(press, release) >= MIN_DRAG:
            return Gesture(release.x, release.y, DRAG)
        if self._clicks >= 3:
            return Gesture(release.x, release.y, TRIPLE)
        if self._clicks == 2:
            return Gesture(release.x, release.y, DOUBLE)
        if press.shift:
            return Gesture(release.x, release.y, SHIFT)
        return None


def _distance(a: MouseEvent, b: MouseEvent) -> int:
    """Measure how far apart two events are (the larger of the two axes).

    Args:
        a: One event.
        b: The other event.

    Returns:
        The distance in pixels.
    """
    return max(abs(a.x - b.x), abs(a.y - b.y))
