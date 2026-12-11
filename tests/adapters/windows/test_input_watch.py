"""Tests of the real low-level hooks. They only run on Windows (see `scripts/test-windows.ps1`).

They never move the mouse or press keys: they set and remove the hooks and check the thread.
"""

import sys
import threading

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def _hook_threads():
    return [t for t in threading.enumerate() if t.name == "input-watch"]


def test_double_click_time_comes_from_the_system():
    from grifo.adapters.windows.input_watch import WindowsInputWatcher

    assert 100 <= WindowsInputWatcher().double_click_ms() <= 5000


def test_start_sets_the_hooks_and_stop_removes_them():
    from grifo.adapters.windows.input_watch import WindowsInputWatcher

    watcher = WindowsInputWatcher()
    watcher.start(lambda _e: None, lambda: None)
    try:
        assert len(_hook_threads()) == 1
        watcher.start(lambda _e: None, lambda: None)  # already watching: nothing changes
        assert len(_hook_threads()) == 1
    finally:
        watcher.stop()
    assert _hook_threads() == []
    watcher.stop()  # not watching: nothing happens


def test_it_can_start_again_after_stopping():
    from grifo.adapters.windows.input_watch import WindowsInputWatcher

    watcher = WindowsInputWatcher()
    for _ in range(2):
        watcher.start(lambda _e: None, lambda: None)
        watcher.stop()
    assert _hook_threads() == []


def test_a_failing_callback_never_escapes_the_hook():
    from grifo.adapters.windows.input_watch import WindowsInputWatcher

    watcher = WindowsInputWatcher()

    def boom():
        raise RuntimeError("bad callback")

    watcher._deliver(boom, 0.0)  # logged, not raised
    assert watcher.slowest_ms > 0
