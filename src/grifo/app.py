"""Grifo entry point and composition root: builds the services, windows and Windows hooks."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QApplication

from grifo import __version__
from grifo.adapters.selection import Capture, capture_selection, capture_selection_or_word
from grifo.adapters.storage import config
from grifo.adapters.storage.config import Settings
from grifo.adapters.storage.vault import SecretStore
from grifo.core.actions import Action, ActionError
from grifo.core.ports import Desktop, TextRecognizer
from grifo.core.shortcuts import ACTION_PREFIX, PALETTE, SCREEN_TEXT, THEN_REPLACE, bindings
from grifo.services.last_result import LastResult
from grifo.services.palette_service import PaletteService
from grifo.services.settings_service import SettingsService
from grifo.services.single_instance import SingleInstance
from grifo.ui.icon import app_icon
from grifo.ui.palette.ask_box import AskBox
from grifo.ui.palette.busy_bar import anchor_for
from grifo.ui.palette.window import PaletteWindow
from grifo.ui.settings.window import SettingsWindow
from grifo.ui.theme import Theme
from grifo.ui.tray import Tray

log = logging.getLogger(__name__)

NOT_WINDOWS = 'Grifo runs on Windows. To try the palette here, use: grifo --demo "some text"'
FOCUS_LOST = "Click your text and try again"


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
    """

    desktop: Desktop
    listener_factory: ListenerFactory
    autostart: Callable[[bool], None]
    effects: Effects | None = None
    recognizer: TextRecognizer | None = None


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
    from grifo.adapters.windows.ocr import WindowsTextRecognizer

    command = autostart_command(bool(getattr(sys, "frozen", False)), sys.executable)
    build = windows_build()
    return WindowsParts(
        desktop=win32.Win32Desktop(),
        listener_factory=win32.HotkeyListener,
        autostart=lambda enabled: set_autostart(enabled, command),
        effects=WindowEffects(build, win32.dwm_set_attribute, win32.dwm_extend_frame),
        recognizer=WindowsTextRecognizer(),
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

    The shortcut listener calls back on its own thread; its callback only emits
    `hotkey_pressed`, which Qt delivers on the main thread.

    Attributes:
        hotkey_pressed: Emitted with the binding id when the user presses a shortcut.
        last_result: The last text result of any palette, in memory until Grifo quits.
        palette: The open palette, if any.
        ask_box: The last `{ask}` box of an action shortcut, if any (maybe closed).
        settings_window: The settings window, if it was opened.
    """

    hotkey_pressed = Signal(str)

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
            config_file: Settings file; defaults to the standard path.
            open_url: Opens an address in the browser.
            copy: Puts text on the clipboard.
            quit_app: Leaves the Qt event loop.
        """
        super().__init__()
        self._desktop = desktop
        self._autostart = autostart
        self._effects = effects
        self._recognizer = recognizer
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
        self.last_result = LastResult()
        self.palette: PaletteWindow | None = None
        self.ask_box: AskBox | None = None
        self.settings_window: SettingsWindow | None = None
        self._closed = False
        self.tray = Tray(
            self.settings.settings.hotkey,
            on_open=self.open_palette_from_tray,
            on_settings=self.open_settings,
            on_quit=self.quit,
        )
        self.hotkey_pressed.connect(self.on_hotkey)
        self._listener = (
            listener_factory(self.hotkey_pressed.emit) if listener_factory is not None else None
        )

    def start(self) -> None:
        """Show the tray icon and register every shortcut."""
        self.tray.show()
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
        """Apply saved settings: tooltip and "Start with Windows".

        The shortcut is already active: `SettingsService.save` registers it before writing.

        Args:
            saved: The settings just saved.
        """
        self.tray.set_hotkey(saved.hotkey)
        if self._autostart is not None:
            try:
                self._autostart(saved.start_with_windows)
            except OSError as exc:
                log.warning("Could not change Start with Windows: %s", type(exc).__name__)
                self.tray.notify("Could not change Start with Windows.")

    def on_hotkey(self, binding: str = PALETTE) -> None:
        """Answer a shortcut: open the palette, or run an action on the selection.

        An action that uses `{ask}` first shows the ask box. While that box is open every
        shortcut only brings it back to the front: the selection would be read from it.

        Args:
            binding: The binding id: `palette`, `screen_text`, or `action:<key>` for an
                action's own shortcut. With nothing selected, an action runs on the word
                just typed.
        """
        if binding == SCREEN_TEXT:
            return  # the screen picker comes with T5 of docs/epics/screen-text
        if self.ask_box is not None and self.ask_box.isVisible():
            self.ask_box.take_focus()
            return
        key = binding.removeprefix(ACTION_PREFIX)
        if binding == PALETTE or key == binding:
            captured = self._capture(capture_selection)
            self.open_palette(captured.text, clipboard=captured.clipboard)
            return
        shortcut = self.settings.settings.action_hotkeys.get(key)
        captured = self._capture(capture_selection_or_word)
        quiet = shortcut is not None and shortcut.then == THEN_REPLACE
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
        self, text: str, show: bool = True, clipboard: str | None = None
    ) -> PaletteWindow:
        """Open a new palette for the text (closing any open one).

        Args:
            text: The selected text.
            show: Whether to show it now; an action shortcut that replaces the text keeps
                it hidden, with only a progress bar, so the focus stays in the user's
                program.
            clipboard: The user's clipboard text for `{clipboard}`, or `None` if it held
                no text.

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
        )
        if show:
            self.palette.show_near_cursor()
        return self.palette

    def _text_languages(self) -> list[tuple[str, str]] | None:
        """List the languages Windows can read from the screen, for Settings.

        Returns:
            `(tag, name)` pairs, the user's first; `None` when they cannot be known.
        """
        if self._recognizer is None:
            return None
        try:
            return self._recognizer.languages()
        except OSError as exc:
            log.warning("Could not list the text languages: %s", type(exc).__name__)
            return None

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
                text_languages=self._text_languages(),
            )
        self.settings_window.show()
        self.settings_window.raise_()
        self.settings_window.activateWindow()
        return self.settings_window

    def close_windows(self) -> None:
        """Close and delete the palette, the ask box, the settings window and the tray icon.

        Qt widgets must be destroyed while the `QApplication` still exists: left to the
        interpreter's exit, they are destroyed after it and Grifo crashes on the way out.
        Safe to call more than once. Deletion happens at once when called outside the
        event loop, otherwise as soon as control returns to it.
        """
        if self.palette is not None:
            self.palette.close()
            self.palette.deleteLater()
        if self.ask_box is not None:
            self.ask_box.close()
            self.ask_box.deleteLater()
        if self.settings_window is not None:
            self.settings_window.close_quietly()  # quitting does not ask about edits
            self.settings_window.deleteLater()
        self.palette = None
        self.ask_box = None
        self.settings_window = None
        if not self._closed:
            self._closed = True
            self.tray.dispose()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def quit(self) -> None:
        """Unregister the shortcut, delete the windows and tray, and leave the event loop."""
        if self._listener is not None:
            self._listener.stop()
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
