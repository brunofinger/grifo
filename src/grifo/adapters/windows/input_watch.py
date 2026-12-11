"""Low-level mouse and keyboard hooks for the selection bar (Windows only).

`WH_MOUSE_LL` and `WH_KEYBOARD_LL` run on a thread of their own with a message loop, like the
shortcut listener in `win32.py`. Windows calls the hook procedures for every mouse and key
event on the desktop and waits for them, so they only read the cursor and Shift, hand a
small event to the callback and return. The key hook passes on only the kind of key event
(`core.gesture.key_kind`), never which key it was.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from collections.abc import Callable
from ctypes import wintypes

from grifo.core.gesture import DOWN, OTHER, UP, MouseEvent, key_kind

log = logging.getLogger(__name__)

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_WH_KEYBOARD_LL = 13
_WH_MOUSE_LL = 14
_WM_QUIT = 0x0012
_PM_NOREMOVE = 0x0000
_WM_KEYDOWN = 0x0100
_WM_KEYUP = 0x0101
_WM_SYSKEYDOWN = 0x0104
_WM_SYSKEYUP = 0x0105
_WM_LBUTTONDOWN = 0x0201
_WM_LBUTTONUP = 0x0202
_CANCELLING = {
    0x0204,  # WM_RBUTTONDOWN
    0x0207,  # WM_MBUTTONDOWN
    0x020A,  # WM_MOUSEWHEEL
    0x020B,  # WM_XBUTTONDOWN
    0x020E,  # WM_MOUSEHWHEEL
}
_LLKHF_INJECTED = 0x10
_IDC_IBEAM = 32513
_VK_SHIFT = 0x10
_VK_CONTROL = 0x11
_VK_MENU = 0x12  # Alt

_LRESULT = ctypes.c_ssize_t
_HOOKPROC = ctypes.WINFUNCTYPE(_LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class _MouseInfo(ctypes.Structure):
    """Win32 `MSLLHOOKSTRUCT`: one low-level mouse event."""

    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KeyInfo(ctypes.Structure):
    """Win32 `KBDLLHOOKSTRUCT`: one low-level keyboard event."""

    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _CursorInfo(ctypes.Structure):
    """Win32 `CURSORINFO`: the cursor shown right now."""

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hCursor", wintypes.HANDLE),
        ("ptScreenPos", wintypes.POINT),
    ]


_user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
_user32.SetWindowsHookExW.restype = wintypes.HHOOK
_user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
_user32.UnhookWindowsHookEx.restype = wintypes.BOOL
_user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
_user32.CallNextHookEx.restype = _LRESULT
_user32.GetCursorInfo.argtypes = [ctypes.POINTER(_CursorInfo)]
_user32.GetCursorInfo.restype = wintypes.BOOL
_user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
_user32.LoadCursorW.restype = wintypes.HANDLE
_user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_user32.GetAsyncKeyState.restype = ctypes.c_short
_user32.GetDoubleClickTime.restype = wintypes.UINT
_user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
]
_user32.GetMessageW.restype = wintypes.BOOL
_user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
    wintypes.UINT,
]
_user32.PeekMessageW.restype = wintypes.BOOL
_user32.PostThreadMessageW.argtypes = [
    wintypes.DWORD,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
_user32.PostThreadMessageW.restype = wintypes.BOOL
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD
_kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_kernel32.GetModuleHandleW.restype = wintypes.HMODULE


def _ibeam_now(ibeam: int) -> bool:
    """Tell whether the cursor on screen is the text cursor.

    Args:
        ibeam: Handle of the system I-beam cursor.

    Returns:
        `True` when the cursor shown is that I-beam.
    """
    info = _CursorInfo()
    info.cbSize = ctypes.sizeof(_CursorInfo)
    if not _user32.GetCursorInfo(ctypes.byref(info)):
        return False
    return bool(info.hCursor) and info.hCursor == ibeam


def _held(vk: int) -> bool:
    """Tell whether a key is held right now.

    Args:
        vk: The virtual-key code (`_VK_SHIFT` counts either Shift, and so on).

    Returns:
        `True` when it is down.
    """
    return bool(_user32.GetAsyncKeyState(vk) & 0x8000)


def _shift_down() -> bool:
    """Tell whether Shift is held right now.

    Returns:
        `True` when either Shift key is down.
    """
    return _held(_VK_SHIFT)


class WindowsInputWatcher:
    """`InputWatcher` over the Win32 low-level hooks.

    Attributes:
        slowest_ms: The longest a hook procedure took since `start`, in milliseconds (to
            check that the hooks never slow the mouse).
    """

    def __init__(self) -> None:
        """Create the watcher (no hook is set until `start`)."""
        self.slowest_ms = 0.0
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._failed: str | None = None
        self._on_mouse: Callable[[MouseEvent], None] = lambda _e: None
        self._on_key: Callable[[str], None] = lambda _kind: None
        # Keep the ctypes callbacks alive while the hooks exist.
        self._mouse_proc = _HOOKPROC(self._mouse_hook)
        self._key_proc = _HOOKPROC(self._key_hook)
        self._ibeam = _user32.LoadCursorW(None, ctypes.c_void_p(_IDC_IBEAM))

    def double_click_ms(self) -> int:
        """Read the system's double-click time.

        Returns:
            The longest time between the two presses of a double click, in milliseconds.
        """
        return int(_user32.GetDoubleClickTime())

    def start(self, on_mouse: Callable[[MouseEvent], None], on_key: Callable[[str], None]) -> None:
        """Set both hooks on a new thread (does nothing if already watching).

        Args:
            on_mouse: Called on the hook thread with each left-button event, or an `OTHER`
                event for another button or the wheel.
            on_key: Called on the hook thread with the kind of each key event that says
                something (`SELECT_KEY`, `OTHER_KEY` or `MODS_UP`).

        Raises:
            OSError: If Windows refuses a hook.
        """
        if self._thread is not None:
            return
        self._on_mouse, self._on_key = on_mouse, on_key
        self.slowest_ms = 0.0
        self._failed = None
        ready = threading.Event()
        thread = threading.Thread(target=self._run, args=(ready,), daemon=True, name="input-watch")
        thread.start()
        ready.wait()
        if self._failed is not None:
            thread.join(timeout=5)
            raise OSError(self._failed)
        self._thread = thread

    def stop(self) -> None:
        """Remove both hooks and end the thread (does nothing if not watching)."""
        thread = self._thread
        if thread is None:
            return
        _user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
        thread.join(timeout=5)
        self._thread = None

    def _run(self, ready: threading.Event) -> None:
        """Hook thread: set the hooks, pump messages until `WM_QUIT`, then remove them.

        Args:
            ready: Set once the hooks are set, or failed (then `_failed` says why).
        """
        msg = wintypes.MSG()
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, _PM_NOREMOVE)
        self._thread_id = _kernel32.GetCurrentThreadId()
        module = _kernel32.GetModuleHandleW(None)
        mouse = _user32.SetWindowsHookExW(_WH_MOUSE_LL, self._mouse_proc, module, 0)
        key = _user32.SetWindowsHookExW(_WH_KEYBOARD_LL, self._key_proc, module, 0)
        if not mouse or not key:
            self._failed = (
                f"Could not watch the mouse and keyboard (error {ctypes.get_last_error()})."
            )
        ready.set()
        try:
            if self._failed is None:
                while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    pass
        finally:
            for hook in (mouse, key):
                if hook:
                    _user32.UnhookWindowsHookEx(hook)

    def _mouse_hook(self, code: int, wparam: int, lparam: int) -> int:
        """Low-level mouse procedure: report left-button and cancelling events.

        Args:
            code: Hook code; only `HC_ACTION` (0) events are looked at.
            wparam: The mouse message.
            lparam: Address of the `MSLLHOOKSTRUCT`.

        Returns:
            What the next hook returns (the event always goes on).
        """
        started = time.perf_counter()
        if code == 0 and (wparam in (_WM_LBUTTONDOWN, _WM_LBUTTONUP) or wparam in _CANCELLING):
            info = _MouseInfo.from_address(lparam)
            x, y, when = info.pt.x, info.pt.y, int(info.time)
            if wparam == _WM_LBUTTONDOWN:
                event = MouseEvent(DOWN, x, y, when, _ibeam_now(self._ibeam), _shift_down())
            elif wparam == _WM_LBUTTONUP:
                event = MouseEvent(UP, x, y, when)
            else:
                event = MouseEvent(OTHER, x, y, when)
            self._deliver(lambda: self._on_mouse(event), started)
        return _user32.CallNextHookEx(None, code, wparam, lparam)

    def _key_hook(self, code: int, wparam: int, lparam: int) -> int:
        """Low-level keyboard procedure: report the kind of each real key event.

        Keys typed by programs (such as Grifo's own Ctrl+C) are left out.

        Args:
            code: Hook code; only `HC_ACTION` (0) events are looked at.
            wparam: The keyboard message.
            lparam: Address of the `KBDLLHOOKSTRUCT`.

        Returns:
            What the next hook returns (the key always goes on).
        """
        started = time.perf_counter()
        if code == 0 and wparam in (_WM_KEYDOWN, _WM_SYSKEYDOWN, _WM_KEYUP, _WM_SYSKEYUP):
            info = _KeyInfo.from_address(lparam)
            if not info.flags & _LLKHF_INJECTED:
                down = wparam in (_WM_KEYDOWN, _WM_SYSKEYDOWN)
                shift, ctrl, alt = _held(_VK_SHIFT), _held(_VK_CONTROL), _held(_VK_MENU)
                kind = key_kind(int(info.vkCode), down, shift, ctrl, alt)
                if kind is not None:
                    self._deliver(lambda: self._on_key(kind), started)
        return _user32.CallNextHookEx(None, code, wparam, lparam)

    def _deliver(self, call: Callable[[], None], started: float) -> None:
        """Run a callback without ever letting it break the hook, and time the procedure.

        Args:
            call: The callback to run.
            started: `time.perf_counter()` when the hook procedure began.
        """
        try:
            call()
        except Exception:  # a hook that raises would be dropped by Windows
            log.exception("The input watcher's callback failed")
        took = (time.perf_counter() - started) * 1000
        if took > self.slowest_ms:
            self.slowest_ms = took
