import dataclasses
import functools
import logging
import subprocess
import sys
import threading
import types
import uuid

import httpx
import pytest
import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from grifo import __version__, app
from grifo.adapters.storage import config
from grifo.adapters.storage.config import Settings
from grifo.adapters.storage.vault import PlainCipher, SecretStore
from grifo.app import GrifoApp, WindowsParts, autostart_command, main
from grifo.core.shortcuts import THEN_REPLACE, THEN_SHOW, ActionHotkey
from grifo.services.single_instance import SingleInstance
from grifo.ui.palette.busy_bar import MARGIN
from grifo.ui.settings.options_dialog import ActionOptions
from tests.fakes import FakeDesktop
from tests.screens import FakeScreen, drag
from tests.voices import MARIA, FakeEngine, State


class FakeListener:
    """Behaves like `win32.HotkeyListener`: a taken shortcut fails and keeps the old one."""

    def __init__(self, on_triggered, taken=()):
        self.on_triggered, self.taken = on_triggered, set(taken)
        self.active, self.started, self.stopped = {}, [], 0

    def start(self, bindings):
        self.started.append(dict(bindings))
        failures = {}
        for bid in [bid for bid in self.active if bid not in bindings]:
            del self.active[bid]
        for bid, text in bindings.items():
            if self.active.get(bid) == text:
                continue
            if text in self.taken:
                failures[bid] = "Another program is using this shortcut."
            else:
                self.active[bid] = text
        return failures

    def stop(self):
        self.stopped += 1
        self.active = {}


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    # Both: Windows reads %APPDATA%, so XDG alone left the user's real settings in use.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    monkeypatch.delenv("GRIFO_AI_API_KEY", raising=False)


@pytest.fixture
def store(tmp_path):
    return SecretStore(tmp_path / "vault.bin", PlainCipher())


@pytest.fixture
def client():
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))) as c:
        yield c


@pytest.fixture
def make(qtbot, store, client, tmp_path):
    made = []

    def _make(
        desktop=None,
        ok=True,
        autostart=None,
        taken=(),
        recognizer=None,
        engine=None,
        watcher=None,
        reader=None,
    ):
        holder = {}
        copied = []
        taken = set(taken) | (set() if ok else {"ctrl+alt+space"})

        def factory(on_triggered):
            holder["listener"] = FakeListener(on_triggered, taken)
            return holder["listener"]

        grifo = GrifoApp(
            store,
            client,
            desktop=desktop,
            listener_factory=factory,
            autostart=autostart,
            recognizer=recognizer,
            make_engine=lambda: engine,
            config_file=tmp_path / "settings.json",
            open_url=lambda url: None,
            copy=copied.append,
            input_watcher=watcher,
            reader=reader,
        )
        grifo.listener = holder["listener"]
        grifo.copied = copied
        made.append(grifo)
        return grifo

    yield _make
    for grifo in made:
        grifo.close_windows()


# --- command line ------------------------------------------------------------------


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"grifo {__version__}"


def test_without_windows_explains_demo(capsys):
    assert main([], platform="linux") == 2
    assert "--demo" in capsys.readouterr().err


def test_main_on_windows_runs_the_tray(monkeypatch):
    monkeypatch.setattr(app, "run_windows", lambda: 7)
    assert main([], platform="win32") == 7


def test_main_demo(monkeypatch):
    monkeypatch.setattr(app, "run_demo", lambda text: len(text))
    assert main(["--demo", "hello"]) == 5


@pytest.mark.parametrize(
    ("frozen", "expected"),
    [(True, '"C:\\Grifo\\Grifo.exe"'), (False, '"C:\\Grifo\\Grifo.exe" -m grifo')],
)
def test_autostart_command(frozen, expected):
    assert autostart_command(frozen, "C:\\Grifo\\Grifo.exe") == expected


# --- tray and shortcut ---------------------------------------------------------------


def test_start_shows_tray_and_registers_shortcut(make, caplog):
    caplog.set_level(logging.INFO)
    grifo = make()
    grifo.start()
    assert "Shortcut ctrl+alt+space registered" in caplog.text
    assert grifo.listener.started == [{"palette": "ctrl+alt+space"}]
    assert grifo.tray.toolTip() == "Grifo — Ctrl+Alt+Space"
    texts = [a.text() for a in grifo.tray.menu.actions() if a.isVisible() and a.text()]
    assert texts == ["Open palette", "Text from screen", "Settings", "Quit"]


def test_shortcut_captures_selection_and_opens_palette(make, qtbot):
    desktop = FakeDesktop(clipboard="old", copied="selected words")
    grifo = make(desktop=desktop)
    grifo.start()
    # The real listener calls back on its own thread.
    threading.Thread(target=grifo.listener.on_triggered, args=("palette",)).start()
    qtbot.waitUntil(lambda: grifo.palette is not None and grifo.palette.isVisible())
    assert grifo.palette.strip.text().startswith("selected words")
    assert ("send_copy", 0) in desktop.calls
    assert desktop.clipboard == "old"


def test_selection_error_opens_empty_palette(make):
    desktop = FakeDesktop()

    def broken():
        raise OSError("busy")

    desktop.get_clipboard = broken
    grifo = make(desktop=desktop)
    grifo.on_hotkey()
    assert grifo.palette.has_text is False


def test_shortcut_without_desktop_opens_empty_palette(make):
    grifo = make()
    grifo.on_hotkey()
    assert grifo.palette.has_text is False


def test_bug_taken_shortcut_is_logged_and_shown_in_settings(make, qtbot, caplog):
    # When another program owned Ctrl+Alt+Space, Grifo only showed a tray balloon (which
    # Windows may hide) and logged nothing: pressing the shortcut silently did nothing.
    # Now the failure is logged and Settings opens with the problem next to the shortcut.
    grifo = make(ok=False)
    messages = []
    grifo.tray.notify = messages.append
    caplog.set_level(logging.WARNING)
    grifo.start()
    qtbot.waitUntil(lambda: grifo.settings_window is not None)
    window = grifo.settings_window
    assert window.isVisible()
    assert window.hotkey_error.isVisible()
    assert "ctrl+alt+space" in window.hotkey_error.text()
    assert window.save_button.isEnabled()  # the user must be able to pick another one
    assert messages and "ctrl+alt+space" in messages[0]
    assert "ctrl+alt+space" in caplog.text


def test_editing_the_shortcut_clears_the_problem(make, qtbot):
    grifo = make(ok=False)
    grifo.tray.notify = lambda message: None
    grifo.start()
    qtbot.waitUntil(lambda: grifo.settings_window is not None)
    window = grifo.settings_window
    window.hotkey.setText("ctrl+shift+space")
    assert not window.hotkey_error.isVisible()
    window.hotkey.setText("ctrl+")
    assert window.hotkey_error.text() == "Invalid shortcut"


def test_bug_saving_a_taken_shortcut_keeps_the_old_one(make, tmp_path):
    # Save used to write a shortcut another program owned, unregister the working one
    # first, and close Settings over the error: no shortcut worked, and the next start
    # failed again, so the new shortcut looked like it had not been saved.
    grifo = make(taken={"ctrl+shift+k"})
    grifo.tray.notify = lambda message: None
    grifo.start()
    window = grifo.open_settings()
    window.hotkey.setText("ctrl+shift+k")
    window.save_button.click()
    assert window.isVisible()
    assert window.hotkey_error.isVisible() and "ctrl+shift+k" in window.hotkey_error.text()
    assert grifo.listener.active == {"palette": "ctrl+alt+space"}
    assert config.load(tmp_path / "settings.json").hotkey == "ctrl+alt+space"
    assert grifo.tray.toolTip() == "Grifo — Ctrl+Alt+Space"


def test_saving_a_free_shortcut_switches_to_it(make, tmp_path):
    grifo = make()
    grifo.start()
    window = grifo.open_settings()
    window.hotkey.setText("ctrl+shift+k")
    window.save_button.click()
    assert not window.isVisible()
    assert grifo.listener.active == {"palette": "ctrl+shift+k"}
    assert config.load(tmp_path / "settings.json").hotkey == "ctrl+shift+k"


def test_saving_the_same_shortcut_retries_after_a_failed_start(make, qtbot):
    # The other program was closed: saving without changes registers the shortcut now.
    grifo = make(ok=False)
    grifo.tray.notify = lambda message: None
    grifo.start()
    qtbot.waitUntil(lambda: grifo.settings_window is not None)
    assert grifo.listener.active == {}
    grifo.listener.taken.clear()
    grifo.settings_window.save_button.click()
    assert grifo.listener.active == {"palette": "ctrl+alt+space"}


def test_ctrl_d_in_the_palette_saves_the_favorite(make, qtbot, tmp_path):
    from PySide6.QtCore import Qt

    grifo = make()
    palette = grifo.open_palette("x")
    qtbot.keyClick(palette.search, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert config.load(tmp_path / "settings.json").favorites == ["ai_fix"]
    assert grifo.open_palette("y").visible_keys() == ["ai_fix"]


def test_new_palette_replaces_the_open_one(make):
    grifo = make()
    first = grifo.open_palette("one")
    second = grifo.open_palette("two")
    assert not first.isVisible() and second.isVisible()


def _run_deferred_deletes():
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_bug_replaced_windows_are_deleted(make):
    # Closed windows used to stay alive until exit, where they were destroyed after
    # QApplication and crashed Grifo on Quit.
    grifo = make()
    palette = grifo.open_palette("one")
    grifo.open_palette("two")
    settings = grifo.open_settings()
    settings.close()
    grifo.open_settings()
    _run_deferred_deletes()
    assert not shiboken6.isValid(palette)
    assert not shiboken6.isValid(settings)


def test_bug_quit_deletes_windows_and_tray(make):
    grifo = make()
    grifo._quit_app = lambda: None
    palette = grifo.open_palette("x")
    settings = grifo.open_settings()
    tray, menu = grifo.tray, grifo.tray.menu
    grifo.quit()
    _run_deferred_deletes()
    assert grifo.palette is None and grifo.settings_window is None
    for obj in (palette, settings, tray, menu):
        assert not shiboken6.isValid(obj)
    grifo.close_windows()  # a second call does nothing


def test_quit_does_not_ask_about_unsaved_settings(make, qtbot):
    from PySide6.QtCore import QTimer

    grifo = make()
    grifo._quit_app = lambda: None
    grifo.open_settings().hotkey.setText("ctrl+shift+k")
    asked = []

    def dismiss():
        box = QApplication.activeModalWidget()
        if box is not None:
            asked.append(box)
            box.reject()

    QTimer.singleShot(0, dismiss)
    grifo.quit()
    qtbot.wait(20)
    assert asked == []


REOPEN_AND_QUIT = """
import os, tempfile
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["XDG_CONFIG_HOME"] = os.environ["APPDATA"] = tempfile.mkdtemp()
import httpx
from PySide6.QtWidgets import QApplication
from grifo.adapters.storage.vault import PlainCipher, SecretStore
from grifo.app import GrifoApp
app = QApplication([])
tmp = Path(tempfile.mkdtemp())
with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))) as client:
    grifo = GrifoApp(SecretStore(tmp / "v.bin", PlainCipher()), client,
                     config_file=tmp / "s.json", quit_app=lambda: None)
    for _ in range(10):
        grifo.open_palette("hello")
        app.processEvents()
        grifo.palette.close()
        grifo.open_settings()
        app.processEvents()
        grifo.settings_window.close()
        app.processEvents()
    grifo.quit()
print("left:", len(app.topLevelWidgets()))
"""


def test_bug_quit_after_reopening_windows_does_not_crash():
    # A session that opened the palette and Settings 10 times segfaulted on exit.
    done = subprocess.run(
        [sys.executable, "-c", REOPEN_AND_QUIT],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert "left: 0" in done.stdout


def test_tray_open_uses_clipboard_text(make):
    grifo = make(desktop=FakeDesktop(clipboard="from clipboard"))
    grifo.open_palette_from_tray()
    assert grifo.palette.strip.text().startswith("from clipboard")


def test_tray_open_without_desktop_or_with_error(make):
    grifo = make()
    grifo.open_palette_from_tray()
    assert grifo.palette.has_text is False
    desktop = FakeDesktop()
    desktop.get_clipboard = lambda: (_ for _ in ()).throw(OSError("busy"))
    grifo = make(desktop=desktop)
    grifo.open_palette_from_tray()
    assert grifo.palette.has_text is False


def test_tray_open_with_empty_clipboard(make):
    grifo = make(desktop=FakeDesktop(clipboard=None))
    grifo.open_palette_from_tray()
    assert grifo.palette.has_text is False


def test_settings_window_is_reused_while_open(make):
    grifo = make()
    first = grifo.open_settings()
    assert grifo.open_settings() is first
    first.close()
    assert grifo.open_settings() is not first


def test_palette_open_settings(make):
    grifo = make()
    palette = grifo.open_palette("x")
    palette._go_to_settings()
    assert grifo.settings_window.isVisible() and not palette.isVisible()


# --- action shortcuts ------------------------------------------------------------------


def _with_action_shortcut(tmp_path, then, hotkey="ctrl+shift+u", key="uppercase"):
    config.save(
        Settings(action_hotkeys={key: ActionHotkey(hotkey, then)}), tmp_path / "settings.json"
    )


def test_start_registers_the_action_shortcuts(make, tmp_path):
    _with_action_shortcut(tmp_path, THEN_SHOW)
    grifo = make()
    grifo.start()
    assert grifo.listener.active == {
        "palette": "ctrl+alt+space",
        "action:uppercase": "ctrl+shift+u",
    }


def test_action_shortcut_with_replace_fixes_the_word_just_typed(make, tmp_path, qtbot):
    _with_action_shortcut(tmp_path, THEN_REPLACE)
    desktop = FakeDesktop(clipboard="old", word="helo ", caret=(400, 300))
    grifo = make(desktop=desktop)
    grifo.start()
    threading.Thread(target=grifo.listener.on_triggered, args=("action:uppercase",)).start()
    qtbot.waitUntil(lambda: grifo.palette is not None)
    seen = {"palette": False}

    def check():
        seen["palette"] |= grifo.palette.isVisible()
        return any(c[0] == "send_paste" for c in desktop.calls)

    qtbot.waitUntil(check)
    assert not seen["palette"]  # only the tiny bar shows, never the palette
    assert "send_select_word_left" in desktop.calls and "caret_position" in desktop.calls
    assert ("set_clipboard", "HELO ") in desktop.calls


def test_quiet_run_puts_the_bar_above_the_caret(make, tmp_path, qtbot):
    _with_action_shortcut(tmp_path, THEN_REPLACE)
    grifo = make(desktop=FakeDesktop(copied="text", caret=(400, 300)))
    grifo.on_hotkey("action:uppercase")
    bar = grifo.palette.busy_bar
    assert bar.isVisible() and bar.x() == 400 - MARGIN and bar.geometry().bottom() < 300
    assert not grifo.palette.isVisible()
    qtbot.waitUntil(lambda: not grifo.palette._busy)


def test_quiet_run_without_a_desktop_says_nothing_is_selected(make, tmp_path):
    _with_action_shortcut(tmp_path, THEN_REPLACE)
    grifo = make()
    grifo.on_hotkey("action:uppercase")
    assert grifo.palette.isVisible() and grifo.palette.result_view is not None
    assert grifo.palette.busy_bar is None


def test_action_shortcut_with_show_opens_the_result(make, tmp_path, qtbot):
    _with_action_shortcut(tmp_path, THEN_SHOW)
    desktop = FakeDesktop(clipboard="old", copied="some text")
    grifo = make(desktop=desktop)
    grifo.on_hotkey("action:uppercase")
    qtbot.waitUntil(lambda: grifo.palette.result_view is not None)
    assert grifo.palette.isVisible()
    assert all(c[0] != "send_paste" for c in desktop.calls if isinstance(c, tuple))


def test_bug_taken_action_shortcut_at_start_is_reported(make, tmp_path, qtbot):
    _with_action_shortcut(tmp_path, THEN_REPLACE, hotkey="ctrl+shift+k", key="ai_fix")
    grifo = make(taken={"ctrl+shift+k"})
    messages = []
    grifo.tray.notify = messages.append
    grifo.start()
    qtbot.waitUntil(lambda: grifo.settings_window is not None)
    window = grifo.settings_window
    assert messages == [
        "Could not register Ctrl+Shift+K for Fix text: another program is using it."
    ]
    assert window.tabs.currentWidget() is window.actions_tab
    problem = window.actions_tab.items["ai_fix"].problem
    assert "used by another program" in problem.text()
    assert grifo.listener.active == {"palette": "ctrl+alt+space"}


def test_saving_a_taken_action_shortcut_keeps_settings_open(make, tmp_path):
    grifo = make(taken={"ctrl+shift+k"})
    grifo.start()
    window = grifo.open_settings()
    window.actions_tab._ask_options = lambda *args, **kwargs: ActionOptions(
        ActionHotkey("ctrl+shift+k")
    )
    window.actions_tab.edit_options("ai_fix")
    window.save_button.click()
    assert window.isVisible()
    assert window.tabs.currentWidget() is window.actions_tab
    assert "used by another program" in window.actions_tab.items["ai_fix"].problem.text()
    assert config.load(tmp_path / "settings.json").action_hotkeys == {}
    assert grifo.listener.active == {"palette": "ctrl+alt+space"}


def test_palette_problem_wins_over_action_problems(make):
    grifo = make()
    window = grifo.open_settings()
    window.show_hotkey_problems({"palette": "Taken", "action:ai_fix": "Also taken"})
    assert window.tabs.currentWidget() is not window.actions_tab
    assert window.hotkey_error.text() == "Taken"


def test_saving_settings_reapplies_shortcut_and_autostart(make, tmp_path):
    switches = []
    grifo = make(autostart=switches.append)
    grifo.start()
    new = grifo.settings.settings
    new.hotkey = "ctrl+shift+g"
    new.start_with_windows = True
    grifo.settings.save(new, None)
    assert grifo.listener.started == [{"palette": "ctrl+alt+space"}, {"palette": "ctrl+shift+g"}]
    assert grifo.tray.toolTip() == "Grifo — Ctrl+Shift+G"
    assert switches == [True]
    assert config.load(tmp_path / "settings.json").hotkey == "ctrl+shift+g"


def test_autostart_failure_is_reported(make):
    def broken(enabled):
        raise PermissionError("registry")

    grifo = make(autostart=broken)
    messages = []
    grifo.tray.notify = messages.append
    grifo.settings.save(grifo.settings.settings, None)
    assert messages == ["Could not change Start with Windows."]


def test_quit_stops_listener(make):
    quits = []
    grifo = make()
    grifo._quit_app = lambda: quits.append(1)
    grifo.start()
    grifo.quit()
    assert grifo.listener.stopped == 1 and quits == [1]


def test_app_without_listener(store, client, tmp_path):
    grifo = GrifoApp(store, client, config_file=tmp_path / "s.json", quit_app=lambda: None)
    grifo.start()
    grifo.settings.save(grifo.settings.settings, None)
    grifo.quit()


# --- demo and Windows run --------------------------------------------------------------


def test_run_demo_opens_palette(monkeypatch, qapp):
    seen = {}

    def fake_exec(application):
        visible = [w for w in application.topLevelWidgets() if w.isVisible()]
        seen["strips"] = [w.strip.text() for w in visible if type(w).__name__ == "PaletteWindow"]
        for widget in visible:
            widget.close()
        return 0

    monkeypatch.setattr(app, "_exec", fake_exec)
    assert app.run_demo("hello") == 0
    assert seen["strips"] and seen["strips"][0].startswith("hello")


def fake_parts(listeners):
    def factory(on_triggered):
        listener = FakeListener(on_triggered)
        listeners.append(listener)
        return listener

    return WindowsParts(desktop=FakeDesktop(), listener_factory=factory, autostart=lambda e: None)


@pytest.fixture
def unique_guard(monkeypatch):
    name = f"grifo-test-{uuid.uuid4().hex}"
    monkeypatch.setattr(app, "SingleInstance", functools.partial(SingleInstance, name=name))
    return name


@pytest.fixture
def restore_logging():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    for handler in root.handlers:
        handler.close()
    root.handlers[:] = handlers
    root.setLevel(level)


def test_run_windows_starts_and_second_run_shows_settings(
    monkeypatch, qapp, unique_guard, restore_logging, tmp_path
):
    listeners = []
    seen = {}

    def fake_exec(application):
        # A second Grifo starts: it must give up and make this one show the settings.
        seen["second"] = SingleInstance(lambda: None, unique_guard).acquire()
        deadline = 50
        while deadline and not any(
            type(w).__name__ == "SettingsWindow" and w.isVisible()
            for w in application.topLevelWidgets()
        ):
            QTest.qWait(20)
            deadline -= 1
        seen["settings_shown"] = deadline > 0
        for widget in application.topLevelWidgets():
            widget.close()
        return 0

    monkeypatch.setattr(app, "_exec", fake_exec)
    assert app.run_windows(fake_parts(listeners)) == 0
    # Inside one process Windows cannot deliver the message to the running Grifo; the real
    # two-process case is tested in test_single_instance.py.
    assert seen == {"second": False, "settings_shown": sys.platform != "win32"}
    assert listeners[0].started == [{"palette": "ctrl+alt+space"}]
    log_file = tmp_path / "cfg" / "grifo" / "grifo.log"
    for handler in logging.getLogger().handlers:
        handler.flush()
    assert f"Grifo {__version__} started" in log_file.read_text(encoding="utf-8")


def test_run_windows_exits_when_already_running(monkeypatch, qapp, unique_guard, restore_logging):
    first = SingleInstance(lambda: None, unique_guard)
    assert first.acquire()
    try:
        monkeypatch.setattr(app, "_exec", lambda application: pytest.fail("must not run"))
        assert app.run_windows(fake_parts([])) == 0
    finally:
        first.release()


def test_windows_parts_uses_win32(monkeypatch):
    fake = types.ModuleType("grifo.adapters.windows.win32")
    calls = []
    fake.Win32Desktop = lambda: "desktop"
    fake.HotkeyListener = "listener-class"
    fake.dwm_set_attribute = lambda hwnd, attribute, value: 0
    fake.dwm_extend_frame = lambda hwnd: 0
    monkeypatch.setitem(sys.modules, "grifo.adapters.windows.win32", fake)
    monkeypatch.setattr(
        "grifo.adapters.windows.autostart.set_autostart",
        lambda enabled, command: calls.append((enabled, command)),
    )
    ocr = types.ModuleType("grifo.adapters.windows.ocr")
    ocr.WindowsTextRecognizer = lambda: "recognizer"
    monkeypatch.setitem(sys.modules, "grifo.adapters.windows.ocr", ocr)
    uia = types.ModuleType("grifo.adapters.windows.uia")
    uia.UiaSelectionReader = lambda: "reader"
    monkeypatch.setitem(sys.modules, "grifo.adapters.windows.uia", uia)
    watch = types.ModuleType("grifo.adapters.windows.input_watch")
    watch.WindowsInputWatcher = lambda: "watcher"
    monkeypatch.setitem(sys.modules, "grifo.adapters.windows.input_watch", watch)
    import grifo.adapters.windows as windows_pkg

    monkeypatch.setattr("grifo.adapters.windows.effects.windows_build", lambda: 0)

    monkeypatch.setattr(windows_pkg, "win32", fake, raising=False)
    parts = app.windows_parts()
    assert parts.desktop == "desktop" and parts.listener_factory == "listener-class"
    assert parts.recognizer == "recognizer" and parts.input_watcher == "watcher"
    assert parts.reader == "reader"
    parts.autostart(True)
    assert calls == [(True, f'"{sys.executable}" -m grifo')]
    assert parts.effects.popup(1, False) is False  # not Windows 11 here: build 0


def test_qt_helpers(monkeypatch, qapp):
    # Replace the module's reference, never a method of a Qt class: patching Qt
    # (Shiboken) classes corrupted memory now and then.
    opened = []
    fake = types.SimpleNamespace(openUrl=lambda url: opened.append(url.toString()))
    monkeypatch.setattr(app, "QDesktopServices", fake)
    app.open_url("https://example.com")
    assert opened == ["https://example.com"]
    app.copy_text("copied")
    assert QApplication.clipboard().text() == "copied"


def test_exec_runs_the_event_loop(qapp):
    from PySide6.QtCore import QTimer

    QTimer.singleShot(0, qapp.quit)
    assert app._exec(qapp) == 0


class FakeEffects:
    def __init__(self):
        self.popups, self.title_bars = [], []

    def popup(self, hwnd, dark):
        self.popups.append(hwnd)
        return True

    def title_bar(self, hwnd, dark):
        self.title_bars.append(hwnd)


def test_effects_reach_the_palette_and_settings(store, client, tmp_path):
    effects = FakeEffects()
    grifo = GrifoApp(
        store,
        client,
        effects=effects,
        config_file=tmp_path / "s.json",
        open_url=lambda url: None,
        quit_app=lambda: None,
    )
    palette = grifo.open_palette("hi")
    assert palette.has_backdrop and len(effects.popups) == 1
    grifo.open_settings()
    assert len(effects.title_bars) == 1
    grifo.close_windows()


def test_qt_app_applies_the_theme_once(qapp):
    from grifo.ui.theme import Theme

    app._qt_app()
    app._qt_app()
    assert len(qapp.findChildren(Theme)) == 1
    assert qapp.styleSheet()


# --- {clipboard} placeholder ---------------------------------------------------------

REPLY = "custom:0000c11b"


class RecordingProvider:
    """Answers "ok" and keeps every prompt it was sent."""

    def __init__(self):
        self.prompts = []

    def check_ready(self):
        pass

    def complete(self, prompt, options=None):
        self.prompts.append(prompt)
        return "ok"


def _with_reply_action(tmp_path):
    from grifo.core.actions import CustomAction

    config.save(
        Settings(
            custom_actions=[CustomAction(REPLY, "Reply", "", "Reply covering: {clipboard}", "")],
            action_hotkeys={REPLY: ActionHotkey("ctrl+shift+r", THEN_SHOW)},
        ),
        tmp_path / "settings.json",
    )


def _recording(grifo):
    provider = RecordingProvider()
    grifo.palette_service._factory = lambda settings, store: provider
    return provider


def test_bug_clipboard_placeholder_is_not_the_selection(make, tmp_path, qtbot, caplog):
    caplog.set_level(logging.DEBUG)
    _with_reply_action(tmp_path)
    desktop = FakeDesktop(clipboard="notes", copied="selected")
    grifo = make(desktop=desktop)
    provider = _recording(grifo)
    grifo.on_hotkey(f"action:{REPLY}")
    qtbot.waitUntil(lambda: bool(provider.prompts))
    sent = str(provider.prompts[0])
    assert "Reply covering: notes" in sent and "Reply covering: selected" not in sent
    assert desktop.clipboard == "notes"
    qtbot.waitUntil(lambda: grifo.palette.result_view is not None)
    assert "notes" not in caplog.text  # the clipboard never reaches the log


def test_an_empty_clipboard_stops_a_clipboard_action_before_the_ai(make, tmp_path, qtbot):
    from grifo.core.actions import CLIPBOARD_EMPTY

    _with_reply_action(tmp_path)
    grifo = make(desktop=FakeDesktop(clipboard=None, copied="selected"))
    provider = _recording(grifo)
    grifo.on_hotkey(f"action:{REPLY}")
    qtbot.waitUntil(lambda: grifo.palette.result_view is not None)
    assert grifo.palette.result_view.message.text() == CLIPBOARD_EMPTY
    assert provider.prompts == []


def test_the_palette_shortcut_passes_the_clipboard_too(make, qtbot):
    grifo = make(desktop=FakeDesktop(clipboard="notes", copied="selected"))
    grifo.on_hotkey()
    assert grifo.palette._request(grifo.palette._actions[0]).clipboard == "notes"


def test_tray_open_uses_the_clipboard_for_the_placeholder(make):
    grifo = make(desktop=FakeDesktop(clipboard="from clipboard"))
    grifo.open_palette_from_tray()
    assert grifo.palette._request(grifo.palette._actions[0]).clipboard == "from clipboard"


def _ask_with_ctrl_enter(grifo, typed):
    from PySide6.QtCore import Qt

    grifo.palette.search.setText(typed)
    QTest.keyClick(grifo.palette.search, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)


def test_a_typed_instruction_fills_clipboard(make, qtbot):
    grifo = make(desktop=FakeDesktop(clipboard="Monday", copied="selected"))
    provider = _recording(grifo)
    grifo.on_hotkey()
    _ask_with_ctrl_enter(grifo, "reply covering {clipboard}")
    qtbot.waitUntil(lambda: bool(provider.prompts))
    sent = str(provider.prompts[0])
    assert "reply covering Monday" in sent and "selected" in sent
    assert sent.index("reply covering Monday") < sent.index("selected")


def test_a_typed_clipboard_instruction_with_no_clipboard_says_so(make, qtbot):
    from grifo.core.actions import CLIPBOARD_EMPTY

    grifo = make(desktop=FakeDesktop(clipboard=None, copied="selected"))
    provider = _recording(grifo)
    grifo.on_hotkey()
    _ask_with_ctrl_enter(grifo, "reply covering {clipboard}")
    qtbot.waitUntil(lambda: grifo.palette.result_view is not None)
    assert grifo.palette.result_view.message.text() == CLIPBOARD_EMPTY
    assert provider.prompts == []


def test_the_ask_answer_reaches_the_provider(make, tmp_path, qtbot):
    from PySide6.QtCore import Qt

    from grifo.core.actions import CustomAction

    rewrite = CustomAction("custom:0000a5c0", "Rewrite", "", "Rewrite this {ask}", "")
    config.save(Settings(custom_actions=[rewrite]), tmp_path / "settings.json")
    grifo = make(desktop=FakeDesktop(copied="selected"))
    provider = _recording(grifo)
    grifo.on_hotkey()
    palette = grifo.palette
    palette.list.setCurrentRow(palette.visible_keys().index(rewrite.id))
    QTest.keyClick(palette.search, Qt.Key.Key_Return)
    assert palette.ask_field is not None
    QTest.keyClicks(grifo.palette.ask_field, "shorter")
    QTest.keyClick(grifo.palette.ask_field, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: bool(provider.prompts))
    assert "Rewrite this shorter" in str(provider.prompts[0])


# --- last result ------------------------------------------------------------------


def test_the_last_result_lives_in_memory_until_grifo_quits(make, tmp_path, qtbot, caplog):
    from grifo.core.actions import LAST_KEY, TextResult

    caplog.set_level(logging.DEBUG)
    _with_action_shortcut(tmp_path, THEN_REPLACE)
    grifo = make(desktop=FakeDesktop(copied="zebra crossing"))
    grifo.on_hotkey("action:uppercase")
    qtbot.waitUntil(lambda: grifo.last_result.get() is not None)
    assert grifo.last_result.get() == ("Uppercase", TextResult("ZEBRA CROSSING"))
    grifo.on_hotkey()
    assert grifo.palette.visible_keys()[0] == LAST_KEY
    grifo.palette.show_last_result()
    assert grifo.palette.result_view.text.toPlainText() == "ZEBRA CROSSING"
    grifo.quit()

    assert "ZEBRA" not in caplog.text
    written = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert written and all(b"ZEBRA" not in p.read_bytes() for p in written)
    restarted = make(desktop=FakeDesktop(copied="text"))
    restarted.on_hotkey()
    assert restarted.last_result.get() is None
    assert LAST_KEY not in restarted.palette.visible_keys()


def test_bug_late_result_of_a_deleted_palette_does_not_raise(make, qtbot):
    from grifo.core.actions import TextResult

    gate = threading.Event()
    grifo = make(desktop=FakeDesktop(copied="text"))

    def run(request):
        gate.wait(5)
        return TextResult("late")

    grifo.palette_service.run = run
    old = grifo.open_palette("text")
    old._activate()
    grifo.open_palette("other")
    _run_deferred_deletes()
    assert not shiboken6.isValid(old)
    gate.set()
    qtbot.waitUntil(lambda: grifo.last_result.get() is not None)
    assert grifo.last_result.get()[1] == TextResult("late")
    assert grifo.palette.result_view is None


# --- the {ask} box of an action shortcut ----------------------------------------------

REWRITE = "custom:0000a5c0"


def _with_rewrite_shortcut(tmp_path, then):
    from grifo.core.actions import CustomAction

    rewrite = CustomAction(REWRITE, "Rewrite", "", "Rewrite this {ask}", "")
    hotkeys = {REWRITE: ActionHotkey("ctrl+shift+r", then)}
    config.save(
        Settings(custom_actions=[rewrite], action_hotkeys=hotkeys), tmp_path / "settings.json"
    )


def _answer(grifo, text):
    from PySide6.QtCore import Qt

    QTest.keyClicks(grifo.ask_box.field, text)
    QTest.keyClick(grifo.ask_box.field, Qt.Key.Key_Return)


def _pasted(desktop):
    return any(c[0] == "send_paste" for c in desktop.calls if isinstance(c, tuple))


def test_an_ask_shortcut_with_replace_asks_then_pastes(make, tmp_path, qtbot):
    _with_rewrite_shortcut(tmp_path, THEN_REPLACE)
    desktop = FakeDesktop(clipboard="old", copied="selected", caret=(400, 300))
    grifo = make(desktop=desktop)
    provider = _recording(grifo)
    grifo.on_hotkey(f"action:{REWRITE}")
    assert grifo.ask_box.isVisible() and grifo.palette is None
    assert grifo.ask_box.geometry().bottom() < 300  # above the text cursor
    assert provider.prompts == []
    _answer(grifo, "shorter")
    assert not grifo.ask_box.isVisible()
    assert ("activate_window", desktop.foreground) in desktop.calls
    bar = grifo.palette.busy_bar
    assert bar.isVisible() and bar.x() == 400 - MARGIN and not grifo.palette.isVisible()
    qtbot.waitUntil(lambda: _pasted(desktop))
    assert "Rewrite this shorter" in str(provider.prompts[0])
    assert ("set_clipboard", "ok") in desktop.calls
    names = [c[0] if isinstance(c, tuple) else c for c in desktop.calls]
    assert names.index("activate_window") < names.index("send_paste")


def test_an_ask_shortcut_with_show_opens_the_palette_after_the_answer(make, tmp_path, qtbot):
    _with_rewrite_shortcut(tmp_path, THEN_SHOW)
    desktop = FakeDesktop(clipboard="old", copied="selected")
    grifo = make(desktop=desktop)
    provider = _recording(grifo)
    grifo.on_hotkey(f"action:{REWRITE}")
    assert grifo.palette is None
    _answer(grifo, "shorter")
    assert grifo.palette.isVisible() and grifo.palette.running_row is not None
    qtbot.waitUntil(lambda: grifo.palette.result_view is not None)
    assert "Rewrite this shorter" in str(provider.prompts[0]) and not _pasted(desktop)


@pytest.mark.parametrize("leave", ["esc", "focus"])
def test_leaving_the_ask_box_runs_nothing(make, tmp_path, leave):
    from PySide6.QtCore import Qt

    _with_rewrite_shortcut(tmp_path, THEN_REPLACE)
    desktop = FakeDesktop(copied="selected")
    grifo = make(desktop=desktop)
    provider = _recording(grifo)
    grifo.on_hotkey(f"action:{REWRITE}")
    if leave == "esc":
        QTest.keyClick(grifo.ask_box.field, Qt.Key.Key_Escape)
    else:
        QApplication.sendEvent(grifo.ask_box, QEvent(QEvent.Type.WindowDeactivate))
    assert not grifo.ask_box.isVisible() and grifo.palette is None
    assert provider.prompts == [] and not _pasted(desktop)
    assert ("activate_window", desktop.foreground) not in desktop.calls


@pytest.mark.parametrize("then", [THEN_REPLACE, THEN_SHOW])
def test_bug_paste_does_not_go_to_grifo(make, tmp_path, then, caplog):
    _with_rewrite_shortcut(tmp_path, then)
    desktop = FakeDesktop(copied="selected", can_activate=False)
    grifo = make(desktop=desktop)
    provider = _recording(grifo)
    grifo.on_hotkey(f"action:{REWRITE}")
    _answer(grifo, "shorter")
    assert grifo.palette.isVisible()
    assert grifo.palette.result_view.message.text() == "Click your text and try again"
    assert provider.prompts == [] and not _pasted(desktop)
    assert "shorter" not in caplog.text and "selected" not in caplog.text


def test_an_ask_shortcut_without_text_says_so_instead_of_asking(make, tmp_path):
    _with_rewrite_shortcut(tmp_path, THEN_REPLACE)
    grifo = make(desktop=FakeDesktop())
    grifo.on_hotkey(f"action:{REWRITE}")
    assert grifo.ask_box is None
    assert grifo.palette.isVisible() and grifo.palette.result_view is not None


def test_an_action_without_ask_runs_from_its_shortcut_without_the_box(make, tmp_path, qtbot):
    _with_action_shortcut(tmp_path, THEN_REPLACE)
    desktop = FakeDesktop(copied="text")
    grifo = make(desktop=desktop)
    grifo.on_hotkey("action:uppercase")
    assert grifo.ask_box is None and "foreground_window" not in desktop.calls
    qtbot.waitUntil(lambda: not grifo.palette.busy)


@pytest.mark.parametrize("binding", ["palette", f"action:{REWRITE}"])
def test_a_shortcut_pressed_in_the_ask_box_does_not_read_it(make, tmp_path, binding):
    _with_rewrite_shortcut(tmp_path, THEN_REPLACE)
    desktop = FakeDesktop(copied="selected")
    grifo = make(desktop=desktop)
    grifo.on_hotkey(f"action:{REWRITE}")
    box, calls = grifo.ask_box, list(desktop.calls)
    grifo.on_hotkey(binding)
    assert grifo.ask_box is box and box.isVisible()
    assert desktop.calls == calls and grifo.palette is None


def test_a_quiet_run_still_going_does_not_paste_into_the_ask_box(make, tmp_path, qtbot):
    from grifo.core.actions import TextResult

    _with_rewrite_shortcut(tmp_path, THEN_REPLACE)
    desktop = FakeDesktop(copied="selected")
    grifo = make(desktop=desktop)
    gate = threading.Event()

    def run(request):
        gate.wait(5)
        return TextResult("late")

    grifo.palette_service.run = run
    running = grifo.open_palette("text", show=False)
    running.run_quietly("ai_fix", grifo._anchor())
    grifo.on_hotkey(f"action:{REWRITE}")
    gate.set()
    qtbot.waitUntil(lambda: not running.busy)
    assert grifo.ask_box.isVisible() and not _pasted(desktop)


def test_a_new_ask_box_replaces_the_old_one_and_quitting_deletes_it(make, tmp_path):
    _with_rewrite_shortcut(tmp_path, THEN_REPLACE)
    grifo = make(desktop=FakeDesktop(copied="selected"))
    grifo.on_hotkey(f"action:{REWRITE}")
    first = grifo.ask_box
    first.close()
    grifo.on_hotkey(f"action:{REWRITE}")
    second = grifo.ask_box
    _run_deferred_deletes()
    assert not shiboken6.isValid(first) and second.isVisible()
    grifo.quit()
    assert not shiboken6.isValid(second) and grifo.ask_box is None


# --- text from the screen ----------------------------------------------------------------


class FakeRecognizer:
    def __init__(self, error=None, text="Text in the picture"):
        self.error, self.text = error, text
        self.gate = None  # a threading.Event that recognize waits on, if set
        self.images = []

    def recognize(self, image, language):
        self.images.append(image)
        if self.gate is not None:
            self.gate.wait(5)
        if isinstance(self.text, Exception):
            raise self.text
        return self.text

    def languages(self):
        if self.error is not None:
            raise self.error
        return [("en-US", "English"), ("pt-BR", "Portuguese")]


def test_settings_lists_the_languages_windows_can_read(make):
    box = make(recognizer=FakeRecognizer()).open_settings().text_language
    assert [box.itemData(i) for i in range(box.count())] == ["", "en-US", "pt-BR"]


def test_settings_open_when_the_languages_cannot_be_listed(make):
    window = make(recognizer=FakeRecognizer(OSError("no WinRT"))).open_settings()
    assert window.isVisible() and window.text_language.count() == 1
    assert not window.text_language_help.isVisible()


def test_taken_text_from_screen_shortcut_is_reported_at_start(make, tmp_path):
    config.save(Settings(screen_hotkey="ctrl+shift+o"), tmp_path / "settings.json")
    grifo = make(taken={"ctrl+shift+o"})
    grifo.start()
    assert grifo.listener.active == {"palette": "ctrl+alt+space"}
    assert "used by another program" in grifo.settings_window.screen_hotkey_error.text()


@pytest.fixture
def screens(monkeypatch):
    """The screens the picker sees (never the real ones)."""
    found = [FakeScreen(x=100, y=100)]
    monkeypatch.setattr(app, "ScreenPicker", functools.partial(app.ScreenPicker, screens=found))
    return found


def _draw_box(grifo):
    drag(grifo.picker.windows[0], (20, 30), (80, 60))


def _opened(grifo):
    return grifo.palette is not None and grifo.palette.isVisible()


def test_the_shortcut_picks_text_and_opens_the_palette_with_it(make, screens, qtbot):
    from grifo.core.actions import COPY_KEY

    desktop = FakeDesktop(clipboard="notes")
    recognizer = FakeRecognizer()
    recognizer.gate = threading.Event()
    grifo = make(desktop=desktop, recognizer=recognizer)
    grifo.on_hotkey("screen_text")
    window = grifo.picker.windows[0]
    assert window.isVisible() and grifo.palette is None
    _draw_box(grifo)
    assert window.isVisible()  # frozen while the text is read
    bar = grifo.reading_bar
    assert bar.isVisible() and bar.x() == 120 - MARGIN and bar.geometry().bottom() < 130
    assert grifo.palette is None
    recognizer.gate.set()
    qtbot.waitUntil(lambda: _opened(grifo))
    assert grifo.picker is None and not (shiboken6.isValid(window) and window.isVisible())
    assert grifo.reading_bar is None and not (shiboken6.isValid(bar) and bar.isVisible())
    assert (recognizer.images[0].width, recognizer.images[0].height) == (60, 30)
    assert grifo.palette.visible_keys()[0] == COPY_KEY
    assert "Text in the picture" in grifo.palette.strip.text()
    request = grifo.palette._request(grifo.palette._actions[0])
    assert request.text == "Text in the picture" and request.clipboard == "notes"
    assert "send_copy" not in desktop.calls and not _pasted(desktop)


def test_shortcuts_do_nothing_while_the_picker_is_open(make, screens):
    desktop = FakeDesktop(copied="selected")
    grifo = make(desktop=desktop, recognizer=FakeRecognizer())
    grifo.on_hotkey("screen_text")
    picker, calls = grifo.picker, list(desktop.calls)
    for binding in ("screen_text", "palette", "action:uppercase"):
        grifo.on_hotkey(binding)
    grifo.pick_text_from_tray()
    assert grifo.picker is picker and picker.windows[0].isVisible()
    assert desktop.calls == calls and grifo.palette is None


def test_cancelling_the_picker_gives_the_focus_back_and_reads_nothing(make, screens):
    from PySide6.QtCore import Qt

    desktop, recognizer = FakeDesktop(), FakeRecognizer()
    grifo = make(desktop=desktop, recognizer=recognizer)
    grifo.on_hotkey("screen_text")
    QTest.keyClick(grifo.picker.windows[0], Qt.Key.Key_Escape)
    assert desktop.calls[-1] == ("activate_window", desktop.foreground)
    assert grifo.picker is None and grifo.palette is None and grifo.reading_bar is None
    assert recognizer.images == []
    grifo.on_hotkey("screen_text")  # it can be opened again
    assert grifo.picker.windows[0].isVisible()


def test_the_palette_opens_before_the_screen_is_unfrozen(make, screens, qtbot):
    """Grifo keeps the focus for it: Windows may refuse it to a program that gave it away."""
    desktop = FakeDesktop()
    grifo = make(desktop=desktop, recognizer=FakeRecognizer())
    seen = []
    open_palette = grifo.open_palette

    def watched(*args, **kwargs):
        seen.append(grifo.picker.windows[0].isVisible())
        return open_palette(*args, **kwargs)

    grifo.open_palette = watched
    grifo.on_hotkey("screen_text")
    _draw_box(grifo)
    qtbot.waitUntil(lambda: _opened(grifo))
    assert seen == [True] and ("activate_window", desktop.foreground) not in desktop.calls


def test_a_focus_that_cannot_be_given_back_is_logged(make, screens, caplog):
    grifo = make(desktop=FakeDesktop(can_activate=False), recognizer=FakeRecognizer())
    grifo.on_hotkey("screen_text")
    grifo.picker.cancel()
    assert grifo.picker is None and "Could not give the focus back" in caplog.text


def _no_languages():
    recognizer = FakeRecognizer()
    recognizer.languages = lambda: []
    return recognizer


@pytest.mark.parametrize(
    ("recognizer", "message"),
    [
        (lambda: FakeRecognizer(text="  "), "No text found in that area"),
        (_no_languages, "Windows has no language that can read text"),
        (lambda: None, "only available on Windows"),
        (lambda: FakeRecognizer(text=RuntimeError("Text in the picture")), "Something went wrong"),
    ],
)
def test_the_palette_says_why_there_is_no_text(make, screens, qtbot, caplog, recognizer, message):
    grifo = make(desktop=FakeDesktop(), recognizer=recognizer())
    grifo.on_hotkey("screen_text")
    _draw_box(grifo)
    qtbot.waitUntil(lambda: _opened(grifo))
    view = grifo.palette.result_view
    assert message in view.message.text() and view.title.text() == "Text from screen"
    assert grifo.reading_bar is None and "Text in the picture" not in caplog.text


def test_the_tray_opens_the_picker_once_its_menu_is_gone(make, screens, qtbot):
    desktop = FakeDesktop()
    grifo = make(desktop=desktop, recognizer=FakeRecognizer())
    next(a for a in grifo.tray.menu.actions() if a.text() == "Text from screen").trigger()
    picker = grifo.picker
    assert picker.windows == [] and screens[0].windows_when_grabbed is None
    grifo.on_hotkey("screen_text")  # not twice
    assert grifo.picker is picker
    qtbot.waitUntil(lambda: bool(picker.windows))
    _draw_box(grifo)
    qtbot.waitUntil(lambda: _opened(grifo))
    assert "foreground_window" not in desktop.calls  # the taskbar had the focus


def test_an_open_palette_closes_before_the_screen_is_frozen(make, screens, qtbot):
    grifo = make(desktop=FakeDesktop(), recognizer=FakeRecognizer())
    palette = grifo.open_palette("text")
    grifo.on_hotkey("screen_text")
    assert not palette.isVisible() and screens[0].windows_when_grabbed is None
    qtbot.waitUntil(lambda: bool(grifo.picker.windows))


def test_a_quiet_run_still_going_does_not_paste_into_the_picker(make, screens, qtbot):
    from grifo.core.actions import TextResult

    desktop = FakeDesktop()
    grifo = make(desktop=desktop, recognizer=FakeRecognizer())
    gate = threading.Event()

    def run(request):
        gate.wait(5)
        return TextResult("late")

    grifo.palette_service.run = run
    running = grifo.open_palette("text", show=False)
    running.run_quietly("ai_fix", grifo._anchor())
    grifo.on_hotkey("screen_text")
    gate.set()
    qtbot.waitUntil(lambda: not running.busy)
    assert grifo.picker.windows[0].isVisible() and not _pasted(desktop)


@pytest.mark.parametrize("text", ["late", RuntimeError("late")])
def test_cancelling_while_the_text_is_read_opens_nothing(make, screens, qtbot, text):
    recognizer = FakeRecognizer(text=text)
    recognizer.gate = threading.Event()
    desktop = FakeDesktop()
    grifo = make(desktop=desktop, recognizer=recognizer)
    grifo.on_hotkey("screen_text")
    _draw_box(grifo)
    grifo.on_hotkey("palette")  # ignored: the screen is still frozen
    assert grifo.palette is None
    qtbot.waitUntil(lambda: bool(recognizer.images))
    grifo.picker.cancel()
    assert grifo.picker is None and grifo.reading_bar is None
    assert desktop.calls[-1] == ("activate_window", desktop.foreground)
    recognizer.gate.set()
    QTest.qWait(100)
    assert grifo.palette is None


@pytest.mark.parametrize("from_tray", [True, False])
def test_quitting_closes_the_picker(make, screens, from_tray):
    grifo = make(desktop=FakeDesktop(), recognizer=FakeRecognizer())
    grifo.pick_text(from_tray=from_tray)
    picker = grifo.picker
    grifo.quit()
    QTest.qWait(app.VANISH_MS + 50)
    assert grifo.picker is None and picker.windows == []


def test_quitting_drops_a_reading(make, screens):
    recognizer = FakeRecognizer()
    recognizer.gate = threading.Event()
    grifo = make(desktop=FakeDesktop(), recognizer=recognizer)
    grifo.on_hotkey("screen_text")
    _draw_box(grifo)
    grifo.quit()
    recognizer.gate.set()
    QTest.qWait(50)
    assert grifo.palette is None and grifo.reading_bar is None


def test_the_text_of_the_screen_reaches_neither_the_log_nor_the_disk(
    make, screens, qtbot, tmp_path, caplog
):
    with caplog.at_level(logging.DEBUG):
        grifo = make(desktop=FakeDesktop(), recognizer=FakeRecognizer(text="private words"))
        grifo.on_hotkey("screen_text")
        _draw_box(grifo)
        qtbot.waitUntil(lambda: _opened(grifo))
    assert "13 characters read in en-US" in caplog.text and "private" not in caplog.text
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert not any(b"private" in p.read_bytes() for p in files)


# --- read aloud --------------------------------------------------------------------------


@pytest.fixture
def engine(qapp):
    return FakeEngine()


@pytest.mark.parametrize("then", [THEN_SHOW, THEN_REPLACE])
def test_the_read_aloud_shortcut_speaks_and_then_stops(make, tmp_path, qtbot, engine, then):
    _with_action_shortcut(tmp_path, then, key="read_aloud")
    desktop = FakeDesktop(clipboard="old", copied="selected words")
    grifo = make(desktop=desktop, engine=engine)
    seen = {"palette": False}

    def speaking():
        seen["palette"] |= grifo.palette.isVisible()
        return grifo.speaker.speaking

    grifo.on_hotkey("action:read_aloud")
    qtbot.waitUntil(speaking)
    assert [text for text, _ in engine.said] == ["selected words"]
    assert not seen["palette"] and not grifo.palette.isVisible() and not _pasted(desktop)
    assert desktop.clipboard == "old"
    calls = list(desktop.calls)
    grifo.on_hotkey("action:read_aloud")
    assert not grifo.speaker.speaking
    assert desktop.calls == calls  # the selection was not copied again


def test_read_aloud_does_not_select_the_word_just_typed(make, tmp_path, engine):
    _with_action_shortcut(tmp_path, THEN_SHOW, key="read_aloud")
    desktop = FakeDesktop(word="helo ")
    grifo = make(desktop=desktop, engine=engine)
    grifo.on_hotkey("action:read_aloud")
    assert "send_select_word_left" not in desktop.calls and engine.said == []
    assert "No text selected" in grifo.palette.result_view.message.text()


def test_the_read_aloud_shortcut_stops_even_with_the_picker_open(make, screens, engine):
    grifo = make(desktop=FakeDesktop(), recognizer=FakeRecognizer(), engine=engine)
    grifo.speaker.speak("hi")
    grifo.on_hotkey("screen_text")
    grifo.on_hotkey("action:read_aloud")
    assert not grifo.speaker.speaking and grifo.picker is not None


def test_the_speech_goes_on_without_the_palette_and_the_tray_stops_it(make, engine):
    grifo = make(engine=engine)
    stop = grifo.tray.stop_action
    palette = grifo.open_palette("text")
    grifo.speaker.speak("hi")
    palette.close()
    assert grifo.speaker.speaking and stop.isVisible()
    stop.trigger()
    assert not grifo.speaker.speaking and not stop.isVisible()


def test_a_speech_failure_is_told_by_the_tray(make, engine, monkeypatch):
    from PySide6.QtTextToSpeech import QTextToSpeech

    messages = []
    monkeypatch.setattr(app.Tray, "notify", lambda self, message: messages.append(message))
    grifo = make(engine=engine)
    grifo.speaker.speak("hi")
    engine.errorOccurred.emit(QTextToSpeech.ErrorReason.Playback, "")
    assert messages == ["Windows could not read the text aloud"]
    assert not grifo.tray.stop_action.isVisible()


def test_the_voice_of_the_settings_is_listed_and_used(make, tmp_path, engine):
    config.save(Settings(voice=MARIA.name()), tmp_path / "settings.json")
    grifo = make(engine=engine)
    assert grifo.open_settings().voice.currentText() == "Microsoft Maria — Portuguese (Brazil)"
    grifo.speaker.speak("olá")
    assert engine.said == [("olá", "Microsoft Maria")]


def test_quitting_stops_the_speech_and_deletes_the_engine(make, engine):
    grifo = make(engine=engine)
    grifo.speaker.speak("hi")
    engine.become(State.Speaking)
    stopped = []
    grifo.speaker.speaking_changed.connect(stopped.append)
    grifo.quit()
    assert stopped == [False] and not shiboken6.isValid(engine)


def test_the_text_read_aloud_reaches_neither_the_log_nor_the_disk(
    make, tmp_path, qtbot, engine, caplog
):
    _with_action_shortcut(tmp_path, THEN_SHOW, key="read_aloud")
    with caplog.at_level(logging.DEBUG):
        grifo = make(desktop=FakeDesktop(copied="private words"), engine=engine)
        grifo.on_hotkey("action:read_aloud")
        qtbot.waitUntil(lambda: grifo.speaker.speaking)
    assert "private" not in caplog.text
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert not any(b"private" in p.read_bytes() for p in files)


# --- selection bar ------------------------------------------------------------------


def _bar_app(make, desktop=None, reader=None, **kw):
    from tests.fakes import FakeInputWatcher

    watcher = FakeInputWatcher(**kw)
    grifo = make(
        desktop=desktop or FakeDesktop(clipboard="old", copied="selected"),
        watcher=watcher,
        reader=reader,
    )
    grifo.start()
    return grifo, watcher


def _bar_keys(grifo):
    return [b.toolTip() for b in grifo.bar.buttons]


def test_a_selection_shows_the_bar_with_the_default_actions(make):
    grifo, watcher = _bar_app(make)
    assert watcher.watching and grifo.tray.bar_action.isChecked()
    assert grifo.tray.bar_action.isVisible()
    watcher.select()
    assert grifo.bar.isVisible()
    assert _bar_keys(grifo) == [
        "Fix text",
        "Translate to English",
        "Ask AI",
        "Search Google",
        "Copy",
        "More actions",
    ]
    assert grifo.bar.geometry().bottom() < 100  # above the selection


def test_a_plain_click_shows_no_bar(make):
    from grifo.core.gesture import DOWN, UP, MouseEvent

    grifo, watcher = _bar_app(make)
    watcher.on_mouse(MouseEvent(DOWN, 100, 100, 0, ibeam=True))
    watcher.on_mouse(MouseEvent(UP, 100, 100, 50))
    assert grifo.bar is None


@pytest.mark.parametrize("how", ["key", "wheel", "click elsewhere"])
def test_the_bar_hides_on_a_key_the_wheel_or_a_click_elsewhere(make, how):
    from grifo.core.gesture import DOWN, OTHER, MouseEvent

    grifo, watcher = _bar_app(make)
    watcher.select()
    if how == "key":
        watcher.press_key()
    elif how == "wheel":
        watcher.on_mouse(MouseEvent(OTHER, 0, 0, 200))
    else:
        watcher.on_mouse(MouseEvent(DOWN, 700, 500, 200))
    assert not grifo.bar.isVisible()


def test_a_press_on_the_bar_keeps_it(make):
    from grifo.core.gesture import DOWN, MouseEvent

    grifo, watcher = _bar_app(make)
    watcher.select()
    center = grifo.bar.geometry().center()
    watcher.on_mouse(MouseEvent(DOWN, center.x(), center.y(), 200))
    assert grifo.bar.isVisible()


def test_the_bar_hides_by_itself(make, qtbot):
    grifo, watcher = _bar_app(make)
    watcher.select()
    grifo.bar.hide_timer.setInterval(10)
    grifo.bar.hide_timer.start()
    qtbot.waitUntil(lambda: not grifo.bar.isVisible())


def test_clicking_fix_text_runs_it_on_the_selection(make, qtbot):
    grifo, watcher = _bar_app(make)
    provider = _recording(grifo)
    watcher.select()
    grifo.bar.buttons[0].click()
    assert not grifo.bar.isVisible()
    qtbot.waitUntil(lambda: grifo.palette is not None and grifo.palette.result_view is not None)
    assert "selected" in str(provider.prompts[0])


def test_clicking_copy_copies_the_selection(make):
    grifo, watcher = _bar_app(make)
    watcher.select()
    grifo.bar.buttons[4].click()
    assert grifo.copied == ["selected"] and grifo.palette is None


def test_copy_with_nothing_selected_copies_nothing(make):
    grifo, watcher = _bar_app(make, desktop=FakeDesktop(clipboard="old"))
    watcher.select()
    grifo.bar.buttons[4].click()
    assert grifo.copied == []


def test_more_opens_the_palette_with_the_selection(make):
    grifo, watcher = _bar_app(make)
    watcher.select()
    grifo.bar.buttons[-1].click()
    assert grifo.palette.isVisible() and grifo.palette._text == "selected"


def test_ask_ai_from_the_bar_asks_then_shows_the_answer(make, qtbot):
    from PySide6.QtCore import Qt

    desktop = FakeDesktop(clipboard="old", copied="selected")
    grifo, watcher = _bar_app(make, desktop=desktop)
    provider = _recording(grifo)
    watcher.select()
    grifo.bar.buttons[2].click()
    assert grifo.ask_box.isVisible() and grifo.palette is None
    watcher.select()  # selecting while the box is open shows no bar
    assert not grifo.bar.isVisible()
    grifo.ask_box.field.setText("make it a haiku")
    QTest.keyClick(grifo.ask_box.field, Qt.Key.Key_Return)
    assert ("activate_window", desktop.foreground) in desktop.calls
    qtbot.waitUntil(lambda: grifo.palette.result_view is not None)
    sent = str(provider.prompts[0])
    assert "make it a haiku" in sent and "selected" in sent


def test_ask_ai_from_the_bar_runs_nothing_if_the_focus_cannot_go_back(make):
    from PySide6.QtCore import Qt

    desktop = FakeDesktop(copied="selected", can_activate=False)
    grifo, watcher = _bar_app(make, desktop=desktop)
    provider = _recording(grifo)
    watcher.select()
    grifo.bar.buttons[2].click()
    grifo.ask_box.field.setText("shorter")
    QTest.keyClick(grifo.ask_box.field, Qt.Key.Key_Return)
    assert grifo.palette.result_view.message.text() == "Click your text and try again"
    assert provider.prompts == []


def test_a_second_ask_from_the_bar_replaces_the_box(make):
    grifo, watcher = _bar_app(make)
    watcher.select()
    grifo.bar.buttons[2].click()
    first = grifo.ask_box
    first.close()
    watcher.select()
    grifo.bar.buttons[2].click()
    assert grifo.ask_box is not first


def test_no_bar_while_the_screen_picker_is_open(make):
    grifo, watcher = _bar_app(make)
    grifo.picker = object()
    watcher.select()
    grifo.picker = None
    assert grifo.bar is None


def test_no_bar_for_text_selected_in_a_grifo_window(make, monkeypatch):
    grifo, watcher = _bar_app(make)
    # Replace the module's reference, never a method of a Qt class (see test_qt_helpers).
    monkeypatch.setattr(app, "QApplication", types.SimpleNamespace(activeWindow=lambda: object()))
    watcher.select()
    assert grifo.bar is None


def test_the_tray_turns_the_bar_off_and_on_and_saves_it(make, tmp_path):
    grifo, watcher = _bar_app(make)
    watcher.select()
    grifo.tray.bar_action.trigger()  # off
    assert not watcher.watching and not grifo.bar.isVisible()
    assert config.load(tmp_path / "settings.json").bar_enabled is False
    grifo.tray.bar_action.trigger()  # on
    assert watcher.watching and watcher.starts == 2
    assert config.load(tmp_path / "settings.json").bar_enabled is True


def test_a_bar_turned_off_starts_nothing(make, tmp_path):
    from tests.fakes import FakeInputWatcher

    config.save(Settings(bar_enabled=False), tmp_path / "settings.json")
    watcher = FakeInputWatcher()
    grifo = make(watcher=watcher)
    grifo.start()
    assert not watcher.watching and not grifo.tray.bar_action.isChecked()
    grifo.set_bar_enabled(False)  # already off: nothing to stop
    assert watcher.stops == 0


def test_a_refused_hook_is_reported(make, monkeypatch):
    notes = []
    from tests.fakes import FakeInputWatcher

    grifo = make(watcher=FakeInputWatcher(fail=True))
    monkeypatch.setattr(grifo.tray, "notify", notes.append)
    grifo.start()
    assert notes == ["Could not start the selection bar."]


def test_the_bar_still_turns_off_when_the_setting_cannot_be_saved(make, monkeypatch):
    grifo, watcher = _bar_app(make)

    def fail(enabled):
        raise OSError("disk full")

    monkeypatch.setattr(grifo.settings, "set_bar_enabled", fail)
    grifo.set_bar_enabled(False)
    assert not watcher.watching


def test_quitting_removes_the_hooks(make):
    grifo, watcher = _bar_app(make)
    watcher.select()
    grifo.quit()
    assert watcher.stops == 1 and grifo.bar is None


def test_without_a_watcher_the_tray_has_no_bar_item(make):
    grifo = make()
    grifo.start()
    assert not grifo.tray.bar_action.isVisible()
    grifo.dismiss_bar()  # nothing shown: nothing happens


def test_a_selection_made_with_the_keyboard_shows_the_bar_at_the_text_cursor(make):
    desktop = FakeDesktop(clipboard="old", copied="selected", caret=(400, 300))
    grifo, watcher = _bar_app(make, desktop=desktop)
    watcher.select_with_keys()
    assert grifo.bar.isVisible()
    assert grifo.bar.geometry().bottom() < 300 and abs(grifo.bar.x() - 400) < 10


def test_a_keyboard_selection_without_a_caret_uses_the_mouse_pointer(make):
    grifo, watcher = _bar_app(make)  # browsers report no caret
    watcher.select_with_keys()
    assert grifo.bar.isVisible()


def test_selecting_more_with_keys_hides_the_bar_until_shift_goes_up(make):
    from grifo.core.gesture import SELECT_KEY

    desktop = FakeDesktop(clipboard="old", copied="selected", caret=(400, 300))
    grifo, watcher = _bar_app(make, desktop=desktop)
    watcher.select_with_keys()
    watcher.on_key(SELECT_KEY)
    assert not grifo.bar.isVisible()


def test_letting_shift_go_after_a_mouse_selection_keeps_the_bar(make):
    from grifo.core.gesture import MODS_UP

    grifo, watcher = _bar_app(make)
    watcher.select()
    watcher.on_key(MODS_UP)
    assert grifo.bar.isVisible()


def test_no_bar_in_a_program_on_the_never_list(make, tmp_path):
    config.save(Settings(bar_never=["notepad"]), tmp_path / "settings.json")
    grifo, watcher = _bar_app(make, desktop=FakeDesktop(copied="x", program="Notepad.exe"))
    watcher.select()
    assert grifo.bar is None


def test_no_bar_in_a_full_screen_window(make):
    grifo, watcher = _bar_app(make, desktop=FakeDesktop(copied="x", fullscreen=True))
    watcher.select()
    assert grifo.bar is None


def test_the_bar_shows_the_icons_the_user_chose(make, tmp_path):
    config.save(Settings(bar_actions=["copy_text", "uppercase"]), tmp_path / "settings.json")
    grifo, watcher = _bar_app(make)
    watcher.select()
    assert _bar_keys(grifo) == ["Copy", "Uppercase", "More actions"]


def test_saving_settings_turns_the_bar_off_and_on(make):
    grifo, watcher = _bar_app(make)
    current = grifo.settings.settings
    grifo.settings.save(dataclasses.replace(current, bar_enabled=False), None)
    assert not watcher.watching and not grifo.tray.bar_action.isChecked()
    grifo.settings.save(dataclasses.replace(current, bar_enabled=True), None)
    assert watcher.watching and grifo.tray.bar_action.isChecked()


def test_without_a_desktop_the_bar_still_shows(make):
    from tests.fakes import FakeInputWatcher

    watcher = FakeInputWatcher()
    grifo = make(watcher=watcher)
    grifo.start()
    watcher.select()
    assert grifo.bar.isVisible()


# --- selection bar: text read through UI Automation ---------------------------------


def _read_app(make, text, desktop=None, **kw):
    from tests.fakes import FakeSelectionReader

    reader = FakeSelectionReader(text, **kw)
    desktop = desktop or FakeDesktop(clipboard="old", copied="copied")
    grifo, watcher = _bar_app(make, desktop=desktop, reader=reader)
    opened = []
    grifo._open_url = opened.append
    grifo.opened = opened
    return grifo, watcher, reader, desktop


def test_recognized_text_puts_its_icon_first(make):
    grifo, watcher, reader, _ = _read_app(make, "12*1.15")
    watcher.select()
    assert reader.reads == 1
    assert _bar_keys(grifo)[0] == "Copy 13.8" and grifo.bar.buttons[0].text() == "= 13.8"
    assert len(grifo.bar.buttons) == 6  # still five icons and **…**


def test_text_that_is_nothing_special_keeps_the_usual_icons(make):
    grifo, watcher, _, _ = _read_app(make, "just some words")
    watcher.select()
    assert _bar_keys(grifo)[0] == "Fix text"


def test_clicking_the_recognized_value_copies_it_without_ctrl_c(make):
    grifo, watcher, _, desktop = _read_app(make, "5 mi")
    watcher.select()
    grifo.bar.buttons[0].click()
    assert grifo.copied == ["8.05 km"]
    assert not any(call[0] == "send_copy" for call in desktop.calls)


@pytest.mark.parametrize(
    ("text", "opened"),
    [("https://example.com", "https://example.com"), ("a@b.co", "mailto:a@b.co")],
)
def test_clicking_a_link_or_an_email_opens_it(make, text, opened):
    grifo, watcher, _, _ = _read_app(make, text)
    watcher.select()
    grifo.bar.buttons[0].click()
    assert grifo.opened == [opened]


def test_clicking_open_folder_opens_the_folder_of_the_path(make):
    grifo, watcher, _, _ = _read_app(make, "C:\\Users\\x\\notes.txt")
    watcher.select()
    grifo.bar.buttons[0].click()
    assert len(grifo.opened) == 1 and grifo.opened[0].startswith("file:")


def test_clicking_format_json_shows_it_formatted(make):
    grifo, watcher, _, _ = _read_app(make, '{"a":1}')
    watcher.select()
    grifo.bar.buttons[0].click()
    assert grifo.palette.isVisible() and grifo.palette._text == '{"a":1}'
    assert grifo.palette.result_view.text.toPlainText() == '{\n  "a": 1\n}'


def test_an_action_uses_the_text_read_and_sends_no_ctrl_c(make, qtbot):
    grifo, watcher, _, desktop = _read_app(make, "read text")
    provider = _recording(grifo)
    watcher.select()
    grifo.bar.buttons[0].click()  # Fix text
    qtbot.waitUntil(lambda: grifo.palette is not None and grifo.palette.result_view is not None)
    assert "read text" in str(provider.prompts[0])
    assert not any(call[0] == "send_copy" for call in desktop.calls)


def test_copy_and_more_use_the_text_read(make):
    grifo, watcher, _, desktop = _read_app(make, "read text")
    watcher.select()
    grifo.bar.buttons[4].click()  # Copy
    watcher.select()
    grifo.bar.buttons[-1].click()  # **…**
    assert grifo.copied == ["read text"] and grifo.palette._text == "read text"
    assert not any(call[0] == "send_copy" for call in desktop.calls)


def test_when_nothing_could_be_read_a_click_copies_the_selection(make):
    grifo, watcher, _, desktop = _read_app(make, None)
    watcher.select()
    grifo.bar.buttons[4].click()  # Copy
    assert grifo.copied == ["copied"]
    assert any(call[0] == "send_copy" for call in desktop.calls)


def test_no_bar_on_a_password_field(make):
    grifo, watcher, _, _ = _read_app(make, None, password=True)
    watcher.select()
    assert grifo.bar is None


def test_a_password_field_hides_a_bar_already_shown(make):
    grifo, watcher, reader, _ = _read_app(make, "x")
    watcher.select()
    reader.password = True
    watcher.select()
    assert not grifo.bar.isVisible()


def test_the_text_read_is_forgotten_when_the_bar_hides(make, qtbot):
    grifo, watcher, _, _ = _read_app(make, "secret words")
    watcher.select()
    grifo.dismiss_bar()
    assert grifo._read.text is None and grifo._recognized is None
    watcher.select()
    grifo.bar.hide_timer.setInterval(10)
    grifo.bar.hide_timer.start()
    qtbot.waitUntil(lambda: not grifo.bar.isVisible())
    assert grifo._read.text is None


def test_the_text_read_is_forgotten_after_a_click(make):
    grifo, watcher, _, _ = _read_app(make, "12*2")
    watcher.select()
    grifo.bar.buttons[0].click()
    assert grifo._read.text is None and grifo._recognized is None


def test_a_recognized_key_without_a_recognized_text_does_nothing(make):
    grifo, watcher, _, _ = _read_app(make, "12*2")
    watcher.select()
    grifo.dismiss_bar()
    grifo.on_bar_picked("copy_value")  # a click that arrives after the bar hid
    assert grifo.copied == [] and grifo.palette is None


def test_the_units_setting_chooses_the_conversion(make, tmp_path):
    config.save(Settings(units="imperial"), tmp_path / "settings.json")
    grifo, watcher, _, _ = _read_app(make, "8 km")
    watcher.select()
    assert grifo.bar.buttons[0].text().endswith("mi")


def test_the_log_says_how_the_selection_was_read_but_never_the_text(make, caplog):
    caplog.set_level(logging.INFO)
    grifo, watcher, reader, _ = _read_app(make, "secret words")
    watcher.select()
    reader.text = None
    watcher.select()
    reader.password = True
    watcher.select()
    assert "Selection in notepad.exe: read" in caplog.text
    assert "notepad.exe: not read" in caplog.text
    assert "notepad.exe: password field" in caplog.text
    assert "secret" not in caplog.text


def test_without_a_desktop_the_log_names_no_program(make, caplog):
    from tests.fakes import FakeInputWatcher, FakeSelectionReader

    caplog.set_level(logging.INFO)
    watcher = FakeInputWatcher()
    grifo = make(watcher=watcher, reader=FakeSelectionReader("hi"))
    grifo.start()
    watcher.select()
    assert "Selection in ?: read" in caplog.text


def test_bug_a_triple_click_keeps_the_bar(make):
    from grifo.core.gesture import DOWN, UP, MouseEvent

    grifo, watcher = _bar_app(make)
    # A triple click selects the line. Windows reported no I-beam at the third press, once
    # the bar had shown after the second.
    for clicked_at, ibeam in ((0, True), (150, True), (300, False)):
        watcher.on_mouse(MouseEvent(DOWN, 100, 100, clicked_at, ibeam=ibeam))
        watcher.on_mouse(MouseEvent(UP, 100, 100, clicked_at + 50))
    assert grifo.bar.isVisible()
