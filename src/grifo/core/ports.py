"""Interfaces (ports) that the core uses and the adapters implement."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from grifo.core.gesture import MouseEvent
from grifo.core.prompts import Prompt
from grifo.core.request import CallOptions
from grifo.core.screen import ScreenImage


class Cipher(Protocol):
    """Reversible cipher used by the secrets vault."""

    def protect(self, data: bytes) -> bytes:
        """Encrypt the bytes.

        Args:
            data: Plain bytes.

        Returns:
            The encrypted bytes.
        """
        ...

    def unprotect(self, data: bytes) -> bytes:
        """Decrypt the bytes.

        Args:
            data: Bytes encrypted by `protect`.

        Returns:
            The plain bytes.

        Raises:
            ValueError: If the bytes cannot be decrypted.
        """
        ...


@runtime_checkable
class Provider(Protocol):
    """An AI service (ChatGPT plan or OpenAI-compatible API).

    Attributes:
        name: Name shown to the user (e.g. "ChatGPT", "Compatible API").
    """

    name: str

    def check_ready(self) -> None:
        """Check that the AI can be called now, without making a request.

        Raises:
            ActionError: With `kind` `not_configured` or `sign_in` when something is missing.
        """
        ...

    def complete(self, prompt: Prompt, options: CallOptions | None = None) -> str:
        """Send the prompt and return the answer.

        Args:
            prompt: The request.
            options: Model and reasoning effort for this call; `None` uses the provider's
                model and sends no effort.

        Returns:
            The answered text, trimmed.

        Raises:
            ActionError: With the message for the user on any failure.
        """
        ...

    def test_connection(self) -> str:
        """Make a minimal call to check the configuration.

        Returns:
            "Connection OK".

        Raises:
            ActionError: With the message for the user on any failure.
        """
        ...


class TextRecognizer(Protocol):
    """Reads the text of an image, on this computer."""

    def languages(self) -> list[tuple[str, str]]:
        """List the languages it can read.

        Returns:
            `(tag, name)` pairs, e.g. `("pt-BR", "Portuguese (Brazil)")`, the user's first.
        """
        ...

    def recognize(self, image: ScreenImage, language: str) -> str:
        """Read the text of an image (blocking; call it off the UI thread).

        Args:
            image: The image.
            language: A tag from `languages`.

        Returns:
            The text, one line per line read; `""` when there is none.

        Raises:
            ActionError: With the message for the user when it cannot be read.
        """
        ...


class InputWatcher(Protocol):
    """Watches the mouse and keyboard of the whole desktop, to show the selection bar.

    It only tells the *kind* of a key event (`core.gesture.key_kind`), never which key, so
    no typing can be recorded.
    """

    def double_click_ms(self) -> int:
        """Read the system's double-click time.

        Returns:
            The longest time between the two presses of a double click, in milliseconds.
        """
        ...

    def start(self, on_mouse: Callable[[MouseEvent], None], on_key: Callable[[str], None]) -> None:
        """Start watching (does nothing if already watching).

        Both callbacks run on the watcher's own thread and must return at once (for
        example, by emitting a Qt signal).

        Args:
            on_mouse: Called with each left-button event, or an `OTHER` event for another
                button or the wheel.
            on_key: Called with the kind of each key event that says something
                (`SELECT_KEY`, `OTHER_KEY` or `MODS_UP`).
        """
        ...

    def stop(self) -> None:
        """Stop watching and remove the hooks (does nothing if not watching)."""
        ...


@dataclass(frozen=True)
class WindowFacts:
    """What the selection bar needs to know about the window the user works in.

    Attributes:
        program: The file name of its program, e.g. `Code.exe`; `""` when unknown.
        fullscreen: Whether it covers its whole screen without a title bar (a video, a
            game, a slideshow).
    """

    program: str = ""
    fullscreen: bool = False


@dataclass(frozen=True)
class SelectionInfo:
    """What UI Automation could tell about the selection, without copying it.

    Attributes:
        text: The selected text; `None` when the program does not say (then it is copied
            on click, as a shortcut does).
        password: Whether a password field has the focus.
    """

    text: str | None = field(default=None, repr=False)
    password: bool = False


class SelectionReader(Protocol):
    """Reads the selection of the focused program without the clipboard (UI Automation)."""

    def read(self) -> SelectionInfo:
        """Read the selection; blocking for at most a short time (150 ms on Windows).

        Returns:
            What could be read; an empty `SelectionInfo` when nothing could.
        """
        ...


class Desktop(Protocol):
    """The operating system's clipboard and keyboard, as the selection features need them."""

    def get_clipboard(self) -> str | None:
        """Read the clipboard text.

        Returns:
            The text, or `None` if the clipboard holds no text.
        """
        ...

    def set_clipboard(self, text: str) -> None:
        """Put text on the clipboard.

        Args:
            text: The text to put.
        """
        ...

    def clear_clipboard(self) -> None:
        """Empty the clipboard."""
        ...

    def clipboard_sequence(self) -> int:
        """Return a number that changes every time the clipboard changes.

        Returns:
            The clipboard sequence number.
        """
        ...

    def modifiers_down(self) -> bool:
        """Tell whether Ctrl, Alt, Shift or Win is still pressed.

        Returns:
            `True` while any modifier key is down.
        """
        ...

    def send_copy(self) -> None:
        """Simulate Ctrl+C in the focused program."""
        ...

    def send_paste(self) -> None:
        """Simulate Ctrl+V in the focused program."""
        ...

    def caret_position(self) -> tuple[int, int] | None:
        """Find the text cursor in the focused program.

        Returns:
            Its top-left corner in physical screen pixels, or `None` when the program does
            not report one.
        """
        ...

    def foreground_window(self) -> int:
        """Find the window the user is working in.

        Returns:
            Its handle, or `0` when no window has the focus.
        """
        ...

    def window_facts(self, handle: int) -> WindowFacts:
        """Describe a window: its program and whether it is full screen.

        Args:
            handle: A handle from `foreground_window`.

        Returns:
            The facts; empty ones when the window cannot be read.
        """
        ...

    def activate_window(self, handle: int) -> bool:
        """Give the focus back to a window.

        Args:
            handle: A handle from `foreground_window`.

        Returns:
            Whether that window has the focus now.
        """
        ...

    def send_select_word_left(self) -> None:
        """Simulate Ctrl+Shift+Left: select the word before the cursor."""
        ...

    def sleep(self, ms: int) -> None:
        """Wait.

        Args:
            ms: Milliseconds to wait.
        """
        ...
