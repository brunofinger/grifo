"""Run blocking work (AI calls, sign-in) off the UI thread and report back on it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QThreadPool, Signal

__all__ = ["run_in_background"]


class _Bridge(QObject):
    """Lives on the main thread; a signal emitted from any thread runs a callable here.

    Attributes:
        call: Signal carrying a no-argument callable to run on the main thread.
    """

    call = Signal(object)

    def __init__(self) -> None:
        """Create the bridge and connect the signal to the slot that runs the callable."""
        super().__init__()
        self.call.connect(self._run)

    def _run(self, fn: Callable[[], None]) -> None:
        """Run the callable on the main thread.

        Args:
            fn: The callable.
        """
        fn()


_bridge: _Bridge | None = None


def _get_bridge() -> _Bridge:
    """Return the bridge, creating it on first use (must be on the main thread).

    Returns:
        The shared bridge.
    """
    global _bridge
    if _bridge is None:
        _bridge = _Bridge()
    return _bridge


def run_in_background(
    fn: Callable[..., Any],
    *args: Any,
    on_done: Callable[[Any], None],
    on_error: Callable[[Exception], None],
    pool: QThreadPool | None = None,
) -> None:
    """Run `fn(*args)` on a pool thread; call back with the outcome on the main thread.

    Call this from the main thread.

    Args:
        fn: Blocking function to run.
        *args: Arguments for `fn`.
        on_done: Called with the return value of `fn`, on the main thread.
        on_error: Called with the exception `fn` raised, on the main thread.
        pool: Thread pool; defaults to the global one.
    """
    bridge = _get_bridge()

    def task() -> None:
        """Run `fn` and send the outcome to the main thread."""
        try:
            result = fn(*args)
        except Exception as exc:  # noqa: BLE001 (every failure goes to on_error)
            bridge.call.emit(lambda error=exc: on_error(error))
        else:
            bridge.call.emit(lambda: on_done(result))

    (pool or QThreadPool.globalInstance()).start(task)
