"""Grifo entry point and composition root: builds the services, windows and Windows hooks."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QTimer, QUrl, Signal
from PySide6.QtGui import QCursor, QDesktopServices, QGuiApplication
from PySide6.QtTextToSpeech import QTextToSpeech
from PySide6.QtWidgets import QApplication

from grifo import __version__
from grifo.adapters.selection import Capture, capture_selection, capture_selection_or_word
from grifo.adapters.storage import config
from grifo.adapters.storage.config import Settings
from grifo.adapters.storage.vault import SecretStore
from grifo.core.actions import ASK_KEY, COPY_KEY, SPEAK_KEY, Action, ActionError, TextResult
from grifo.core.bar import ASK_NAME, bar_items, current_bar, never_shows_in, with_recognized
from grifo.core.gesture import DOWN, MODS_UP, UP, Gesture, GestureTracker, MouseEvent
from grifo.core.ports import Desktop, InputWatcher, SelectionInfo, SelectionReader, TextRecognizer
from grifo.core.recognize import (
    COPY_VALUE,
    FORMAT_JSON,
    OPEN_FOLDER,
    RECOGNIZED_KEYS,
    Recognized,
    recognize,
)
from grifo.core.screen import ScreenImage
from grifo.core.shortcuts import ACTION_PREFIX, PALETTE, SCREEN_TEXT, THEN_REPLACE, bindings
from grifo.services.last_result import LastResult
from grifo.services.palette_service import PaletteService
from grifo.services.screen_text import ScreenTextService
from grifo.services.settings_service import SCREEN_TEXT_NAME, SettingsService
from grifo.services.single_instance import SingleInstance
from grifo.services.speech import Speaker, windows_engine
from grifo.services.worker import run_in_background
from grifo.ui.bar.selection_bar import SelectionBar
from grifo.ui.capture.screen_picker import ScreenPicker
from grifo.ui.icon import app_icon
from grifo.ui.palette.ask_box import AskBox
from grifo.ui.palette.busy_bar import BusyBar, anchor_for, logical_point
from grifo.ui.palette.window import UNEXPECTED, PaletteWindow
from grifo.ui.settings.window import SettingsWindow
from grifo.ui.theme import Theme
from grifo.ui.tray import Tray

log = logging.getLogger(__name__)

NOT_WINDOWS = 'Grifo runs on Windows. To try the palette here, use: grifo --demo "some text"'
FOCUS_LOST = "Click your text and try again"
VANISH_MS = 200  # for a menu or palette just closed to leave the screen before its picture


class Listener(Protocol):
    """The global shortcut listener (`win32.HotkeyListener` on Windows)."""

    def start(self, bindings: dict[str, str]) -> dict[str, str]:
        """Switch to these shortcuts, keeping the old one of any that cannot be had.

        Args:
            bindings: Binding id → shortcut text.

        Returns:
            Binding id → why it could not be registered, for those that failed.
        """
        ...

    def stop(self) -> None:
        """Unregister every shortcut."""
        ...


ListenerFactory = Callable[[Callable[[str], None]], Listener]


class Effects(Protocol):
    """Windows window effects (`effects.WindowEffects` on Windows)."""

    def popup(self, hwnd: int, dark: bool) -> bool:
        """Put acrylic behind a pop-up.

        Args:
            hwnd: Window handle.
            dark: Whether the theme is dark.

        Returns:
            Whether the acrylic is on.
        """
        ...

    def title_bar(self, hwnd: int, dark: bool) -> None:
        """Match a window's title bar to the theme.

        Args:
            hwnd: Window handle.
            dark: Whether the theme is dark.
        """
        ...


@dataclass
class WindowsParts:
    """The pieces that only exist on Windows.

    Attributes:
        desktop: Real clipboard and keyboard.
        listener_factory: Builds the shortcut listener from its callback.
        autostart: Turns "Start with Windows" on or off.
        effects: Acrylic and title bar effects, if available.
        recognizer: Reads the text of images, if available.
        input_watcher: Watches the mouse and keyboard for the selection bar, if available.
        reader: Reads the selection without the clipboard (UI Automation), if available.
    """

    desktop: Desktop
    listener_factory: ListenerFactory
    autostart: Callable[[bool], None]
    effects: Effects | None = None
    recognizer: TextRecognizer | None = None
    input_watcher: InputWatcher | None = None
    reader: SelectionReader | None = None


def autostart_command(frozen: bool, executable: str) -> str:
    """Build the command line that starts Grifo at sign-in.

    Args:
        frozen: Whether this is the packaged `.exe` (`sys.frozen`).
        executable: `sys.executable`.

    Returns:
        The quoted `.exe` path, or the Python interpreter with `-m grifo` when running from
        source.
    """
    return f'"{executable}"' if frozen else f'"{executable}" -m grifo'


def windows_parts() -> WindowsParts:
    """Load the Windows implementations (import only on Windows).

    Returns:
        Every piece, ready to use.
    """
    from grifo.adapters.windows import win32
    from grifo.adapters.windows.autostart import set_autostart
    from grifo.adapters.windows.effects import WindowEffects, windows_build
    from grifo.adapters.windows.input_watch import WindowsInputWatcher
    from grifo.adapters.windows.ocr import WindowsTextRecognizer
    from grifo.adapters.windows.uia import UiaSelectionReader

    command = autostart_command(bool(getattr(sys, "frozen", False)), sys.executable)
    build = windows_build()
    return WindowsParts(
        desktop=win32.Win32Desktop(),
        listener_factory=win32.HotkeyListener,
        autostart=lambda enabled: set_autostart(enabled, command),
        effects=WindowEffects(build, win32.dwm_set_attribute, win32.dwm_extend_frame),
        recognizer=WindowsTextRecognizer(),
        input_watcher=WindowsInputWatcher(),
        reader=UiaSelectionReader(),
    )


def open_url(url: str) -> None:
    """Open an address in the default browser.

    Args:
        url: The address.
    """
    QDesktopServices.openUrl(QUrl(url))


def copy_text(text: str) -> None:
    """Put text on the clipboard through Qt.

    Args:
        text: The text.
    """
    QGuiApplication.clipboard().setText(text)


class GrifoApp(QObject):
    """Everything that runs while Grifo is in the tray.

    The shortcut listener and the input watcher call back on their own threads; their
    callbacks only emit signals, which Qt delivers on the main thread.

    Attributes:
        hotkey_pressed: Emitted with the binding id when the user presses a shortcut.
        mouse_seen: Emitted with each `MouseEvent` from the input watcher.
        key_seen: Emitted with the kind of each key event the input watcher reports.
        speaker: Reads text aloud; goes on after the palette closes.
        last_result: The last text result of any palette, in memory until Grifo quits.
        palette: The open palette, if any.
        ask_box: The last `{ask}` box of an action shortcut, if any (maybe closed).
        settings_window: The settings window, if it was opened.
        picker: The screen picker, while it is open (or about to open).
        reading_bar: The progress bar, while the text of the screen is read.
        bar: The selection bar, once it was shown.
    """

    hotkey_pressed = Signal(str)
    mouse_seen = Signal(object)
    key_seen = Signal(str)

    def __init__(
        self,
        store: SecretStore,
        client: httpx.Client,
        *,
        desktop: Desktop | None = None,
        listener_factory: ListenerFactory | None = None,
        autostart: Callable[[bool], None] | None = None,
        effects: Effects | None = None,
        recognizer: TextRecognizer | None = None,
        input_watcher: InputWatcher | None = None,
        reader: SelectionReader | None = None,
        make_engine: Callable[[], QTextToSpeech | None] = windows_engine,
        config_file: Path | None = None,
        open_url: Callable[[str], None] = open_url,
        copy: Callable[[str], None] = copy_text,
        quit_app: Callable[[], None] = QApplication.quit,
    ):
        """Build the services, the tray and the listener (nothing is shown yet).

        Args:
            store: Vault.
            client: Shared HTTP client.
            desktop: Real clipboard and keyboard; `None` outside Windows.
            listener_factory: Builds the shortcut listener; `None` disables the shortcut.
            autostart: Applies "Start with Windows"; `None` outside Windows.
            effects: Windows 11 window effects; `None` keeps the solid look.
            recognizer: Reads the text of images; `None` outside Windows.
            input_watcher: Watches the mouse and keyboard for the selection bar; `None`
                leaves the bar out.
            reader: Reads the selection when the bar shows (to recognize it and to skip
                Ctrl+C on a click); `None` copies it on click.
            make_engine: Starts the speech engine on first use.
            config_file: Settings file; defaults to the standard path.
            open_url: Opens an address in the browser.
            copy: Puts text on the clipboard.
            quit_app: Leaves the Qt event loop.
        """
        super().__init__()
        self._desktop = desktop
        self._autostart = autostart
        self._effects = effects
        self._open_url = open_url
        self._copy = copy
        self._quit_app = quit_app
        self.settings = SettingsService(
            store,
            client,
            config_file,
            on_saved=self._apply,
            register_hotkeys=self.register_hotkeys,
        )
        self.palette_service = PaletteService(
            lambda: self.settings.settings,
            store,
            desktop,
            client,
            save_favorites=self.settings.set_favorites,
        )
        self.screen_text = ScreenTextService(lambda: self.settings.settings, recognizer)
        self.speaker = Speaker(make_engine, lambda: self.settings.settings.voice)
        self.last_result = LastResult()
        self.palette: PaletteWindow | None = None
        self.ask_box: AskBox | None = None
        self.settings_window: SettingsWindow | None = None
        self.picker: ScreenPicker | None = None
        self.reading_bar: BusyBar | None = None
        self.bar: SelectionBar | None = None
        self._watcher = input_watcher
        self._reader = reader
        self._read: SelectionInfo = SelectionInfo()  # forgotten as soon as the bar hides
        self._recognized: Recognized | None = None
        self._watching = False
        self._tracker = (
            GestureTracker(input_watcher.double_click_ms()) if input_watcher is not None else None
        )
        self._closed = False
        self.tray = Tray(
            self.settings.settings.hotkey,
            on_open=self.open_palette_from_tray,
            on_screen_text=self.pick_text_from_tray,
            on_stop_reading=self.speaker.stop,
            on_settings=self.open_settings,
            on_quit=self.quit,
            bar_enabled=self.settings.settings.bar_enabled,
            on_bar=self.set_bar_enabled if input_watcher is not None else None,
        )
        self.speaker.speaking_changed.connect(self.tray.set_speaking)
        self.speaker.failed.connect(self.tray.notify)
        self.hotkey_pressed.connect(self.on_hotkey)
        self.mouse_seen.connect(self.on_mouse)
        self.key_seen.connect(self.on_key)
        self._listener = (
            listener_factory(self.hotkey_pressed.emit) if listener_factory is not None else None
        )

    def start(self) -> None:
        """Show the tray icon, register every shortcut and watch for selections."""
        self.tray.show()
        if self.settings.settings.bar_enabled:
            self._watch(True)
        current = self.settings.settings
        failures = self.register_hotkeys(bindings(current))
        if failures:
            self._hotkeys_failed(failures, current)

    def register_hotkeys(self, wanted: dict[str, str]) -> dict[str, str]:
        """Switch to these shortcuts, keeping the old one of any that cannot be had.

        Args:
            wanted: Binding id → shortcut text.

        Returns:
            Binding id → why it could not be registered (empty when all are active, or
            when there is no listener).
        """
        if self._listener is None:
            return {}
        failures = self._listener.start(wanted)
        for bid, text in wanted.items():
            if bid in failures:
                log.warning("Could not register %s for %s: %s", text, bid, failures[bid])
            else:
                log.info("Shortcut %s registered", text)
        return failures

    def _hotkeys_failed(self, failures: dict[str, str], current: Settings) -> None:
        """Make taken shortcuts impossible to miss: tray message and Settings.

        Args:
            failures: Binding id → why it could not be registered.
            current: The settings the shortcuts come from.
        """
        for bid in failures:
            self.tray.notify(self.settings.failure_notice(bid, current))
        messages = self.settings.failure_messages(failures, current)
        self.open_settings().show_hotkey_problems(messages)

    def _apply(self, saved: Settings) -> None:
        """Apply saved settings: tooltip, the selection bar and "Start with Windows".

        The shortcut is already active: `SettingsService.save` registers it before writing.

        Args:
            saved: The settings just saved.
        """
        self.tray.set_hotkey(saved.hotkey)
        self.tray.set_bar_enabled(saved.bar_enabled)
        self._watch(saved.bar_enabled)
        if self._autostart is not None:
            try:
                self._autostart(saved.start_with_windows)
            except OSError as exc:
                log.warning("Could not change Start with Windows: %s", type(exc).__name__)
                self.tray.notify("Could not change Start with Windows.")

    def on_hotkey(self, binding: str = PALETTE) -> None:
        """Answer a shortcut: open the palette or the screen picker, or run an action.

        An action that uses `{ask}` first shows the ask box. While that box is open every
        shortcut only brings it back to the front: the selection would be read from it.
        While the screen picker is open, shortcuts do nothing, for the same reason.

        Read aloud's own shortcut stops a text being read. It never shows the palette, and
        reads only a selection: taking the word just typed would leave it selected.

        Args:
            binding: The binding id: `palette`, `screen_text`, or `action:<key>` for an
                action's own shortcut. With nothing selected, an action runs on the word
                just typed.
        """
        key = binding.removeprefix(ACTION_PREFIX)
        if key == SPEAK_KEY and self.speaker.speaking:
            self.speaker.stop()
            return
        if self.picker is not None:
            return
        if self.ask_box is not None and self.ask_box.isVisible():
            self.ask_box.take_focus()
            return
        if binding == SCREEN_TEXT:
            self.pick_text()
            return
        if binding == PALETTE or key == binding:
            captured = self._capture(capture_selection)
            self.open_palette(captured.text, clipboard=captured.clipboard)
            return
        shortcut = self.settings.settings.action_hotkeys.get(key)
        speak = key == SPEAK_KEY
        captured = self._capture(capture_selection if speak else capture_selection_or_word)
        quiet = speak or (shortcut is not None and shortcut.then == THEN_REPLACE)
        action = next((a for a in self.palette_service.actions() if a.key == key), None)
        if (
            self._desktop is not None
            and action is not None
            and action.ask_hint
            and captured.text.strip()
        ):
            self._ask_then_run(self._desktop, action, captured, quiet)
        else:
            self._run_action(key, captured, self._anchor() if quiet else None)

    # --- selection bar -----------------------------------------------------------------

    def _watch(self, on: bool) -> None:
        """Start or stop watching the mouse and keyboard.

        Args:
            on: Whether to watch.
        """
        watcher = self._watcher
        if watcher is None or on == self._watching:
            return
        if not on:
            watcher.stop()
            self._watching = False
            self.dismiss_bar()
            return
        try:
            watcher.start(self.mouse_seen.emit, self.key_seen.emit)
        except OSError as exc:
            log.warning("Could not start the selection bar: %s", type(exc).__name__)
            self.tray.notify("Could not start the selection bar.")
            return
        self._watching = True

    def set_bar_enabled(self, enabled: bool) -> None:
        """Turn the selection bar on or off and save it (the tray item).

        Args:
            enabled: Whether the bar shows.
        """
        try:
            self.settings.set_bar_enabled(enabled)
        except OSError as exc:
            log.warning("Could not save the selection bar setting: %s", type(exc).__name__)
        self._watch(enabled)

    def on_mouse(self, event: MouseEvent) -> None:
        """Follow the mouse: hide the bar on a click elsewhere, show it after a selection.

        Args:
            event: The event from the input watcher.
        """
        bar = self.bar
        if event.kind != UP and bar is not None and bar.isVisible():
            on_bar = event.kind == DOWN and bar.contains(logical_point(event.x, event.y))
            if not on_bar:
                self.dismiss_bar()
        assert self._tracker is not None  # events only come from the watcher
        gesture = self._tracker.feed(event)
        if gesture is not None:
            self._show_bar(gesture)

    def on_key(self, kind: str) -> None:
        """Follow the keys: hide the bar on a key, show it after a keyboard selection.

        Letting Shift or Ctrl go does not hide the bar: a Shift+click ends with it.

        Args:
            kind: The kind of key event (`SELECT_KEY`, `OTHER_KEY` or `MODS_UP`).
        """
        if kind != MODS_UP:
            self.dismiss_bar()
        assert self._tracker is not None  # events only come from the watcher
        gesture = self._tracker.feed_key(kind)
        if gesture is not None:
            self._show_bar(gesture)

    def dismiss_bar(self) -> None:
        """Hide the selection bar, if it is shown, and forget the text it read."""
        self._forget()
        if self.bar is not None:
            self.bar.dismiss()

    def _forget(self) -> None:
        """Drop the selection read for the bar (it stays in memory only while shown)."""
        self._read = SelectionInfo()
        self._recognized = None

    def _bar_program(self) -> str | None:
        """Tell whether the bar may show now, and in which program.

        Returns:
            `None` while a Grifo window has the focus (text selected in Grifo itself), the
            screen picker or an ask box is open, or the bar is off; and in a full-screen
            window or a program on the "never show in" list. Otherwise the program's file
            name (`""` when unknown).
        """
        current = self.settings.settings
        if not current.bar_enabled or self.picker is not None:
            return None
        if self.ask_box is not None and self.ask_box.isVisible():
            return None
        if QApplication.activeWindow() is not None:
            return None
        if self._desktop is None:
            return ""
        facts = self._desktop.window_facts(self._desktop.foreground_window())
        if facts.fullscreen or never_shows_in(facts.program, current.bar_never):
            return None
        return facts.program

    def _read_selection(self, program: str) -> SelectionInfo:
        """Read the selection through the reader, logging how it went (never the text).

        Args:
            program: The program it is in, for the log.

        Returns:
            What could be read; empty without a reader.
        """
        if self._reader is None:
            return SelectionInfo()
        started = time.perf_counter()
        info = self._reader.read()
        elapsed_ms = (time.perf_counter() - started) * 1000
        how = "password field" if info.password else "read" if info.text else "not read"
        log.info("Selection in %s: %s (%.0f ms)", program or "?", how, elapsed_ms)
        return info

    def _show_bar(self, gesture: Gesture) -> None:
        """Show the bar where a selection ended.

        A keyboard selection has no mouse point: the bar goes above the text cursor, or
        the mouse pointer when the program reports no caret (most browsers).

        Args:
            gesture: Where and how the selection ended.
        """
        self._forget()
        program = self._bar_program()
        if program is None:
            return
        info = self._read_selection(program)
        if info.password:
            self.dismiss_bar()
            return
        if self.bar is None:
            self.bar = SelectionBar()
            self.bar.picked.connect(self.on_bar_picked)
            self.bar.more.connect(self.on_bar_more)
            self.bar.hide_timer.timeout.connect(self._forget)
        current = self.settings.settings
        self._read = info
        self._recognized = recognize(info.text, current.units) if info.text else None
        keys = current_bar(current.bar_actions, current.languages)
        items = with_recognized(bar_items(keys, self.palette_service.actions()), self._recognized)
        if gesture.x is None or gesture.y is None:
            anchor = self._anchor()
        else:
            anchor = logical_point(gesture.x, gesture.y)
        self.bar.show_items(items, anchor)

    def on_bar_picked(self, key: str) -> None:
        """Run what the clicked icon stands for on the selection.

        The bar never took the focus, so the selection is still there to copy; when it was
        read through UI Automation, no Ctrl+C is sent at all.

        Args:
            key: The item's key.
        """
        found = self._recognized
        captured = self._bar_capture()
        if key in RECOGNIZED_KEYS:
            if found is not None and found.key == key:
                self._run_recognized(found, captured)
            return
        if key == COPY_KEY:
            if captured.text:
                self._copy(captured.text)
            return
        if key == ASK_KEY:
            self._ask_from_bar(captured)
            return
        self._run_action(key, captured, None)

    def on_bar_more(self) -> None:
        """Open the palette with the selection (the bar's **…**)."""
        captured = self._bar_capture()
        self.open_palette(captured.text, clipboard=captured.clipboard)

    def _bar_capture(self) -> Capture:
        """Take the selection for a click on the bar, then forget what was read.

        Returns:
            The text read when the bar showed, or else the selection copied with Ctrl+C;
            with the user's clipboard.
        """
        text = self._read.text
        self._forget()
        if text is not None:
            return Capture(text, self.palette_service.clipboard_now())
        return self._capture(capture_selection)

    def _run_recognized(self, found: Recognized, captured: Capture) -> None:
        """Run the action of a recognized selection (the bar's first icon).

        Args:
            found: What the selection was recognized as.
            captured: The selection and the user's clipboard.
        """
        if found.key == COPY_VALUE:
            self._copy(found.value)
        elif found.key == FORMAT_JSON:
            palette = self.open_palette(captured.text, clipboard=captured.clipboard)
            palette.show_result(found.label, TextResult(found.value))
        elif found.key == OPEN_FOLDER:
            self._open_url(QUrl.fromLocalFile(found.value).toString())
        else:  # OPEN_LINK and WRITE_EMAIL: the value is the address to open
            self._open_url(found.value)

    def _ask_from_bar(self, captured: Capture) -> None:
        """Ask for an instruction next to the bar, then show the AI's answer in the palette.

        Args:
            captured: The selected text and the user's clipboard.
        """
        desktop = self._desktop
        previous = desktop.foreground_window() if desktop is not None else 0
        anchor = QCursor.pos()

        def answered(typed: str) -> None:
            """Give the focus back (so Replace pastes in the right place) and run.

            Args:
                typed: The instruction.
            """
            palette_text = captured.text
            if desktop is not None and not desktop.activate_window(previous):
                log.warning("Could not give the focus back before Ask AI")
                palette = self.open_palette(palette_text, clipboard=captured.clipboard)
                palette.show_result(ASK_NAME, ActionError(FOCUS_LOST))
                return
            palette = self.open_palette(palette_text, clipboard=captured.clipboard)
            palette.run_now(ASK_KEY, typed=typed)

        if self.ask_box is not None:
            self.ask_box.deleteLater()
        self.ask_box = AskBox(ASK_NAME, answered)
        self.ask_box.show_at(anchor)

    # --- text from the screen ----------------------------------------------------------

    def pick_text_from_tray(self) -> None:
        """Let the user pick text from the screen, from the tray menu."""
        self.pick_text(from_tray=True)

    def pick_text(self, from_tray: bool = False) -> None:
        """Freeze the screen and let the user drag a box; its text opens in the palette.

        Any palette closes first: a quiet run still going would paste into the picker.
        Nothing happens while the picker is already open.

        Args:
            from_tray: Whether the tray menu has the focus. It is not worth giving back:
                Windows returns it to the program below when the picker closes.
        """
        if self.picker is not None:
            return
        palette_shown = self.palette is not None and self.palette.isVisible()
        if self.palette is not None:
            self.palette.close()
        clipboard = self.palette_service.clipboard_now()
        desktop = self._desktop
        previous = desktop.foreground_window() if desktop is not None and not from_tray else 0

        def cancelled() -> None:
            """Forget the picker and give the focus back, while Grifo still has it."""
            self._drop_picker()
            if desktop is not None and previous and not desktop.activate_window(previous):
                log.warning("Could not give the focus back after the screen picker")

        self.picker = ScreenPicker(
            lambda image, corner: self._read_screen(image, corner, clipboard), cancelled
        )
        if from_tray or palette_shown:
            QTimer.singleShot(VANISH_MS, self.picker.start)
        else:
            self.picker.start()

    def _read_screen(self, image: ScreenImage, corner: QPoint, clipboard: str | None) -> None:
        """Read the text of an image in the background and open the palette with it.

        The screen stays frozen meanwhile, so Grifo keeps the focus for the palette; the
        user's program gets it when the palette closes.

        Args:
            image: The image.
            corner: Where the progress bar goes meanwhile.
            clipboard: The user's clipboard text for `{clipboard}`.
        """
        picker = self.picker
        self.reading_bar = BusyBar()
        self.reading_bar.show_at(corner)

        def show(text: str, error: ActionError | None = None) -> None:
            """Open the palette over the frozen screen, then unfreeze it.

            Args:
                text: The text read.
                error: Why there is none, if so.
            """
            if picker is None or self.picker is not picker:
                return  # cancelled meanwhile
            palette = self.open_palette(text, clipboard=clipboard, from_screen=True)
            if error is not None:
                palette.show_result(SCREEN_TEXT_NAME, error)
            self._drop_picker()
            picker.close()

        def failed(exc: Exception) -> None:
            """Say in the palette why there is no text.

            Args:
                exc: What went wrong.
            """
            if not isinstance(exc, ActionError):
                log.error("Text from screen failed: %s", type(exc).__name__)
                exc = ActionError(UNEXPECTED)
            show("", exc)

        run_in_background(self.screen_text.read, image, on_done=show, on_error=failed)

    def _drop_picker(self) -> None:
        """Forget the picker and remove its progress bar; a reading still going is ignored."""
        self.picker = None
        if self.reading_bar is not None:
            self.reading_bar.stop()
            self.reading_bar = None

    def _anchor(self) -> QPoint:
        """Find where the small windows of a shortcut run go.

        Returns:
            The top of the text cursor, or the mouse pointer, in Qt's coordinates.
        """
        return anchor_for(self._desktop.caret_position() if self._desktop is not None else None)

    def _run_action(
        self, key: str, captured: Capture, quiet_at: QPoint | None, ask: str = ""
    ) -> None:
        """Run an action from its shortcut.

        Args:
            key: The action key.
            captured: The selected text and the user's clipboard.
            quiet_at: Where the progress bar goes when the result replaces the selection;
                `None` shows the result in the palette.
            ask: The `{ask}` answer, if the action asked for one.
        """
        show = quiet_at is None
        palette = self.open_palette(captured.text, show=show, clipboard=captured.clipboard)
        if quiet_at is None:
            palette.run_now(key, ask)
        else:
            palette.run_quietly(key, quiet_at, ask)

    def _ask_then_run(
        self, desktop: Desktop, action: Action, captured: Capture, quiet: bool
    ) -> None:
        """Show the `{ask}` box at the text cursor; run the action once it is answered.

        The focus goes back to the user's program before the run. If it cannot, nothing
        runs: the result could be pasted into the wrong window.

        Args:
            desktop: The desktop.
            action: The action, which uses `{ask}`.
            captured: The selected text and the user's clipboard.
            quiet: Whether the result replaces the selection instead of being shown.
        """
        previous = desktop.foreground_window()
        anchor = self._anchor()

        def answered(ask: str) -> None:
            """Give the focus back and run.

            Args:
                ask: The answer.
            """
            if desktop.activate_window(previous):
                self._run_action(action.key, captured, anchor if quiet else None, ask)
                return
            log.warning("Could not give the focus back before running %s", action.key)
            palette = self.open_palette(captured.text, clipboard=captured.clipboard)
            palette.show_result(action.name, ActionError(FOCUS_LOST))

        if self.palette is not None:
            self.palette.close()  # a quiet run still going would paste into the box
        if self.ask_box is not None:
            self.ask_box.deleteLater()
        self.ask_box = AskBox(action.name, answered)
        self.ask_box.show_at(anchor)

    def _capture(self, capture: Callable[[Desktop], Capture]) -> Capture:
        """Copy the selection of the focused program.

        Args:
            capture: How (the selection only, or the word just typed when nothing is).

        Returns:
            The text and the user's clipboard; empty outside Windows or when the
            selection could not be read.
        """
        if self._desktop is None:
            return Capture("")
        try:
            return capture(self._desktop)
        except OSError as exc:
            log.warning("Could not read the selection: %s", type(exc).__name__)
            return Capture("")

    def open_palette_from_tray(self) -> None:
        """Open the palette from the tray, with the clipboard text (nothing is selected).

        The clipboard is both the text and what `{clipboard}` uses.
        """
        clipboard = self.palette_service.clipboard_now()
        self.open_palette(clipboard or "", clipboard=clipboard)

    def open_palette(
        self,
        text: str,
        show: bool = True,
        clipboard: str | None = None,
        from_screen: bool = False,
    ) -> PaletteWindow:
        """Open a new palette for the text (closing any open one).

        Args:
            text: The selected text, or the text read from the screen.
            show: Whether to show it now; an action shortcut that replaces the text keeps
                it hidden, with only a progress bar, so the focus stays in the user's
                program.
            clipboard: The user's clipboard text for `{clipboard}`, or `None` if it held
                no text.
            from_screen: Whether the text was read from the screen.

        Returns:
            The palette.
        """
        if self.palette is not None:
            self.palette.close()
            self.palette.deleteLater()
        service = self.palette_service
        self.palette = PaletteWindow(
            actions=service.actions(),
            text=text,
            run=service.run,
            copy=self._copy,
            replace=service.replace,
            open_url=self._open_url,
            open_settings=self.open_settings,
            footer_text=service.footer_text(),
            backdrop=self._effects.popup if self._effects is not None else None,
            favorites=service.favorites(),
            toggle_favorite=service.toggle_favorite,
            clipboard=clipboard,
            last_result=self.last_result.get,
            remember=self.last_result.remember,
            from_screen=from_screen,
            speaker=self.speaker,
        )
        if show:
            self.palette.show_near_cursor()
        return self.palette

    def open_settings(self) -> SettingsWindow:
        """Show the settings window, reusing it while it is open.

        Returns:
            The settings window.
        """
        if self.settings_window is None or not self.settings_window.isVisible():
            if self.settings_window is not None:
                self.settings_window.deleteLater()
            self.settings_window = SettingsWindow(
                self.settings,
                self._open_url,
                title_bar=self._effects.title_bar if self._effects is not None else None,
                text_languages=self.screen_text.languages(),
                voices=self.speaker.voices(),
            )
        self.settings_window.show()
        self.settings_window.raise_()
        self.settings_window.activateWindow()
        return self.settings_window

    def close_windows(self) -> None:
        """Close and delete every window and the tray icon, and stop reading aloud.

        Qt widgets must be destroyed while the `QApplication` still exists: left to the
        interpreter's exit, they are destroyed after it and Grifo crashes on the way out.
        Safe to call more than once. Deletion happens at once when called outside the
        event loop, otherwise as soon as control returns to it.
        """
        if self.picker is not None:
            self.picker.cancel()
        if self.palette is not None:
            self.palette.close()
            self.palette.deleteLater()
        if self.ask_box is not None:
            self.ask_box.close()
            self.ask_box.deleteLater()
        if self.settings_window is not None:
            self.settings_window.close_quietly()  # quitting does not ask about edits
            self.settings_window.deleteLater()
        if self.bar is not None:
            self.bar.close()
            self.bar.deleteLater()
        self.palette = None
        self.ask_box = None
        self.settings_window = None
        self.bar = None
        if not self._closed:
            self._closed = True
            self.speaker.stop()
            self.speaker.deleteLater()  # with its engine, which must not outlive Qt either
            self.tray.dispose()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def quit(self) -> None:
        """Unregister the shortcut, delete the windows and tray, and leave the event loop."""
        if self._listener is not None:
            self._listener.stop()
        self._watch(False)
        self.close_windows()
        self._quit_app()


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns:
        The parser with the `--version` and `--demo` options.
    """
    parser = argparse.ArgumentParser(
        prog="grifo", description="Quick actions on the selected text."
    )
    parser.add_argument("--version", action="version", version=f"grifo {__version__}")
    parser.add_argument(
        "--demo", metavar="TEXT", help="open only the palette with TEXT (works on any system)"
    )
    return parser


def _qt_app() -> QApplication:
    """Return the Qt application with Grifo's theme, creating it if needed.

    Returns:
        The application.
    """
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Grifo")
    app.setWindowIcon(app_icon())
    if app.findChild(Theme) is None:
        tokens = Theme(app).apply()
        log.info("Theme: %s, accent %s", "dark" if tokens.dark else "light", tokens.accent)
    return app  # type: ignore[return-value]


def _exec(app: QApplication) -> int:
    """Run the Qt event loop (tests replace this).

    Args:
        app: The application.

    Returns:
        The exit code.
    """
    return app.exec()


def _setup_logging() -> None:
    """Log to `grifo.log` next to the settings (the `.exe` has no console)."""
    path = config.config_path().with_name("grifo.log")
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        path, maxBytes=512_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def run_demo(text: str) -> int:
    """Open only the palette with the text; quit when it closes.

    Args:
        text: The text to act on.

    Returns:
        The exit code.
    """
    app = _qt_app()
    app.setQuitOnLastWindowClosed(True)
    with httpx.Client() as client:
        grifo = GrifoApp(SecretStore(), client)
        grifo.open_palette(text)
        try:
            return _exec(app)
        finally:
            grifo.close_windows()


def run_windows(parts: WindowsParts | None = None) -> int:
    """Run Grifo in the tray with the global shortcut (one instance per user).

    Args:
        parts: The Windows pieces; defaults to `windows_parts()`.

    Returns:
        The exit code (0 also when another Grifo is already running).
    """
    _setup_logging()
    app = _qt_app()
    app.setQuitOnLastWindowClosed(False)
    holder: list[GrifoApp] = []
    guard = SingleInstance(lambda: holder[0].open_settings() if holder else None)
    if not guard.acquire():
        log.info("Grifo is already running; asked it to show the settings")
        return 0
    parts = parts or windows_parts()
    with httpx.Client() as client:
        grifo = GrifoApp(
            SecretStore(),
            client,
            desktop=parts.desktop,
            listener_factory=parts.listener_factory,
            autostart=parts.autostart,
            effects=parts.effects,
            recognizer=parts.recognizer,
            input_watcher=parts.input_watcher,
            reader=parts.reader,
        )
        holder.append(grifo)
        grifo.start()
        log.info("Grifo %s started", __version__)
        try:
            return _exec(app)
        finally:
            grifo.close_windows()
            guard.release()


def main(argv: list[str] | None = None, platform: str = sys.platform) -> int:
    """Entry point of the `grifo` command.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.
        platform: Value of `sys.platform` (injectable in tests).

    Returns:
        The process exit code.
    """
    args = build_parser().parse_args(argv)
    if args.demo is not None:
        return run_demo(args.demo)
    if platform != "win32":
        print(NOT_WINDOWS, file=sys.stderr)
        return 2
    return run_windows()
