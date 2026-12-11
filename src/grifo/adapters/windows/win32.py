"""Real Windows implementations (ctypes over the Win32 API).

Import this module only when `sys.platform == "win32"`.
"""

from __future__ import annotations

import ctypes
import queue
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass, field

from grifo.adapters.windows.hotkey import parse_hotkey
from grifo.core.ports import WindowFacts

_crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32 = ctypes.WinDLL("user32", use_last_error=True)

_CRYPTPROTECT_UI_FORBIDDEN = 0x01
# Extra entropy: another program of the same user must know it to decrypt.
_ENTROPY = b"Grifo vault v1"


class _DataBlob(ctypes.Structure):
    """Win32 `DATA_BLOB` structure: size and pointer to the bytes."""

    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


_PBLOB = ctypes.POINTER(_DataBlob)
for _fn in (_crypt32.CryptProtectData, _crypt32.CryptUnprotectData):
    _fn.argtypes = [
        _PBLOB,
        wintypes.LPCWSTR,
        _PBLOB,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        _PBLOB,
    ]
    _fn.restype = wintypes.BOOL
_kernel32.LocalFree.argtypes = [ctypes.c_void_p]
_kernel32.LocalFree.restype = ctypes.c_void_p


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    """Wrap bytes in a Win32 `DATA_BLOB`.

    Args:
        data: Bytes to wrap.

    Returns:
        The blob and the buffer backing it (keep the buffer alive while using the blob).
    """
    buffer = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _take(blob: _DataBlob) -> bytes:
    """Copy the bytes of a blob allocated by Windows and free the memory.

    Args:
        blob: Blob returned by DPAPI.

    Returns:
        The copied bytes.
    """
    try:
        return ctypes.string_at(blob.pbData, blob.cbData)
    finally:
        _kernel32.LocalFree(ctypes.cast(blob.pbData, ctypes.c_void_p))


class DpapiCipher:
    """Encrypts with Windows DPAPI, scoped to the current user."""

    def protect(self, data: bytes) -> bytes:
        """Encrypt with `CryptProtectData`.

        Args:
            data: Plain bytes.

        Returns:
            The encrypted bytes.

        Raises:
            OSError: If DPAPI refuses.
        """
        data_in, _keep = _blob(data)
        entropy, _keep2 = _blob(_ENTROPY)
        out = _DataBlob()
        ok = _crypt32.CryptProtectData(
            ctypes.byref(data_in),
            "Grifo",
            ctypes.byref(entropy),
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out),
        )
        if not ok:
            raise OSError(ctypes.get_last_error() or "CryptProtectData failed")
        return _take(out)

    def unprotect(self, data: bytes) -> bytes:
        """Decrypt with `CryptUnprotectData`.

        Args:
            data: Bytes encrypted by `protect`.

        Returns:
            The plain bytes.

        Raises:
            ValueError: If the bytes belong to another user or are corrupted.
        """
        data_in, _keep = _blob(data)
        entropy, _keep2 = _blob(_ENTROPY)
        out = _DataBlob()
        ok = _crypt32.CryptUnprotectData(
            ctypes.byref(data_in),
            None,
            ctypes.byref(entropy),
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out),
        )
        if not ok:
            raise ValueError("Could not decrypt the vault (another user or a corrupted file)")
        return _take(out)


# --- clipboard and keyboard -----------------------------------------------------------

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_VK_SHIFT, _VK_CONTROL, _VK_MENU, _VK_LWIN, _VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C
_VK_C, _VK_V = 0x43, 0x56
_VK_LEFT = 0x25
_KEYEVENTF_EXTENDEDKEY = 0x0001
_OPEN_RETRIES = 10
_ACTIVATE_RETRIES = 20


class _KeybdInput(ctypes.Structure):
    """Win32 `KEYBDINPUT` structure."""

    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MouseInput(ctypes.Structure):
    """Win32 `MOUSEINPUT` structure (only to give `INPUT` its real size)."""

    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _InputUnion(ctypes.Union):
    """The union inside the Win32 `INPUT` structure."""

    _fields_ = [("ki", _KeybdInput), ("mi", _MouseInput)]


class _Input(ctypes.Structure):
    """Win32 `INPUT` structure."""

    _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]


class _GUIThreadInfo(ctypes.Structure):
    """`GUITHREADINFO`: focus and caret of a thread."""

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


_user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(_GUIThreadInfo)]
_user32.GetGUIThreadInfo.restype = wintypes.BOOL
_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.SetForegroundWindow.restype = wintypes.BOOL
_user32.IsWindow.argtypes = [wintypes.HWND]
_user32.IsWindow.restype = wintypes.BOOL
_user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
_user32.ClientToScreen.restype = wintypes.BOOL
_user32.OpenClipboard.argtypes = [wintypes.HWND]
_user32.OpenClipboard.restype = wintypes.BOOL
_user32.CloseClipboard.restype = wintypes.BOOL
_user32.EmptyClipboard.restype = wintypes.BOOL
_user32.GetClipboardData.argtypes = [wintypes.UINT]
_user32.GetClipboardData.restype = wintypes.HANDLE
_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE
_user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
_user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
_user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
_user32.RegisterClipboardFormatW.restype = wintypes.UINT
_user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
_user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_user32.GetAsyncKeyState.restype = ctypes.c_short
_user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
_user32.SendInput.restype = wintypes.UINT
_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalUnlock.restype = wintypes.BOOL
_kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalFree.restype = wintypes.HGLOBAL

# Formats that ask Windows clipboard history (Win+V) and cloud sync to skip our writes.
_NO_HISTORY_FORMATS = (
    "ExcludeClipboardContentFromMonitorProcessing",
    "CanIncludeInClipboardHistory",
    "CanUploadToCloudClipboard",
)


def _global_copy(data: bytes) -> int:
    """Copy bytes into a movable global memory block, as the clipboard requires.

    Args:
        data: Bytes to copy.

    Returns:
        The block handle.

    Raises:
        OSError: If the memory cannot be allocated.
    """
    handle = _kernel32.GlobalAlloc(_GMEM_MOVEABLE, max(len(data), 1))
    if not handle:
        raise OSError(ctypes.get_last_error(), "GlobalAlloc failed")
    pointer = _kernel32.GlobalLock(handle)
    if not pointer:
        _kernel32.GlobalFree(handle)
        raise OSError(ctypes.get_last_error(), "GlobalLock failed")
    try:
        ctypes.memmove(pointer, data, len(data))
    finally:
        _kernel32.GlobalUnlock(handle)
    return handle


def _set_data(fmt: int, data: bytes) -> None:
    """Put one format on the open clipboard (the clipboard takes ownership of the memory).

    Args:
        fmt: Clipboard format.
        data: The format's bytes.

    Raises:
        OSError: If Windows refuses the data.
    """
    handle = _global_copy(data)
    if not _user32.SetClipboardData(fmt, handle):
        _kernel32.GlobalFree(handle)
        raise OSError(ctypes.get_last_error(), "SetClipboardData failed")


class _OpenClipboard:
    """Context manager that opens the clipboard, retrying while another program holds it."""

    def __enter__(self) -> _OpenClipboard:
        """Open the clipboard.

        Returns:
            This object.

        Raises:
            OSError: If the clipboard stays busy.
        """
        for _ in range(_OPEN_RETRIES):
            if _user32.OpenClipboard(None):
                return self
            time.sleep(0.01)
        raise OSError(ctypes.get_last_error(), "The clipboard is busy")

    def __exit__(self, *exc: object) -> None:
        """Close the clipboard.

        Args:
            *exc: Exception information (ignored).
        """
        _user32.CloseClipboard()


def _key_input(vk: int, up: bool, extended: bool = False) -> _Input:
    """Build one keyboard event for `SendInput`.

    Args:
        vk: Virtual-key code.
        up: `True` for key release, `False` for key press.
        extended: Whether it is an extended key (the arrows), so programs read the arrow
            and not the number pad.

    Returns:
        The `INPUT` structure.
    """
    flags = (_KEYEVENTF_KEYUP if up else 0) | (_KEYEVENTF_EXTENDEDKEY if extended else 0)
    event = _Input(type=_INPUT_KEYBOARD)
    event.u.ki = _KeybdInput(wVk=vk, dwFlags=flags)
    return event


def _send(events: list[_Input]) -> None:
    """Send keyboard events to the focused program.

    Args:
        events: The events, in order.

    Raises:
        OSError: If Windows blocked the input (for example, an elevated program is focused).
    """
    array = (_Input * len(events))(*events)
    if _user32.SendInput(len(events), array, ctypes.sizeof(_Input)) != len(events):
        raise OSError(ctypes.get_last_error(), "SendInput was blocked")


def _send_ctrl(vk: int) -> None:
    """Simulate Ctrl plus one key in the focused program.

    Args:
        vk: The key pressed together with Ctrl.

    Raises:
        OSError: If Windows blocked the input (for example, an elevated program is focused).
    """
    _send(
        [
            _key_input(_VK_CONTROL, False),
            _key_input(vk, False),
            _key_input(vk, True),
            _key_input(_VK_CONTROL, True),
        ]
    )


class Win32Desktop:
    """Real clipboard and keyboard of the current Windows session (implements `Desktop`)."""

    def get_clipboard(self) -> str | None:
        """Read the clipboard text.

        Returns:
            The text, or `None` if the clipboard holds no text.

        Raises:
            OSError: If the clipboard stays busy.
        """
        if not _user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
            return None
        with _OpenClipboard():
            handle = _user32.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return None
            pointer = _kernel32.GlobalLock(handle)
            if not pointer:
                return None
            try:
                return ctypes.wstring_at(pointer)
            finally:
                _kernel32.GlobalUnlock(handle)

    def set_clipboard(self, text: str) -> None:
        """Put text on the clipboard, kept out of clipboard history.

        Args:
            text: The text to put.

        Raises:
            OSError: If the clipboard stays busy or refuses the data.
        """
        with _OpenClipboard():
            _user32.EmptyClipboard()
            _set_data(_CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))
            for name in _NO_HISTORY_FORMATS:
                fmt = _user32.RegisterClipboardFormatW(name)
                if fmt:
                    _set_data(fmt, (0).to_bytes(4, "little"))

    def clear_clipboard(self) -> None:
        """Empty the clipboard.

        Raises:
            OSError: If the clipboard stays busy.
        """
        with _OpenClipboard():
            _user32.EmptyClipboard()

    def clipboard_sequence(self) -> int:
        """Return `GetClipboardSequenceNumber`.

        Returns:
            The clipboard sequence number.
        """
        return int(_user32.GetClipboardSequenceNumber())

    def modifiers_down(self) -> bool:
        """Tell whether Ctrl, Alt, Shift or Win is still pressed.

        Returns:
            `True` while any modifier key is down.
        """
        keys = (_VK_SHIFT, _VK_CONTROL, _VK_MENU, _VK_LWIN, _VK_RWIN)
        return any(_user32.GetAsyncKeyState(vk) & 0x8000 for vk in keys)

    def send_copy(self) -> None:
        """Simulate Ctrl+C in the focused program."""
        _send_ctrl(_VK_C)

    def send_paste(self) -> None:
        """Simulate Ctrl+V in the focused program."""
        _send_ctrl(_VK_V)

    def caret_position(self) -> tuple[int, int] | None:
        """Find the top-left corner of the text cursor in the focused program.

        Classic Windows programs (Notepad, Word) report it; most browsers and Electron
        programs do not.

        Returns:
            The point in physical screen pixels, or `None` when no caret is reported.
        """
        info = _GUIThreadInfo(cbSize=ctypes.sizeof(_GUIThreadInfo))
        if not _user32.GetGUIThreadInfo(0, ctypes.byref(info)) or not info.hwndCaret:
            return None
        point = wintypes.POINT(info.rcCaret.left, info.rcCaret.top)
        if not _user32.ClientToScreen(info.hwndCaret, ctypes.byref(point)):
            return None
        return point.x, point.y

    def foreground_window(self) -> int:
        """Return `GetForegroundWindow`.

        Returns:
            The window handle, or `0` when no window has the focus.
        """
        return int(_user32.GetForegroundWindow() or 0)

    def window_facts(self, handle: int) -> WindowFacts:
        """Describe a window: its program's file name and whether it is full screen.

        Full screen means the window covers its whole monitor (taskbar included) and has
        no title bar, which leaves out maximized windows.

        Args:
            handle: A handle from `foreground_window`.

        Returns:
            The facts; empty ones when the window cannot be read.
        """
        if not handle or not _user32.IsWindow(handle):
            return WindowFacts()
        return WindowFacts(_program_of(handle), _covers_its_monitor(handle))

    def activate_window(self, handle: int) -> bool:
        """Give the focus back to a window with `SetForegroundWindow`.

        Windows may refuse (foreground lock) or take a moment to switch, so the result
        comes from asking which window has the focus, for up to 200 ms.

        Args:
            handle: A handle from `foreground_window`.

        Returns:
            Whether that window has the focus now.
        """
        if not handle or not _user32.IsWindow(handle):
            return False
        if self.foreground_window() == handle:
            return True
        _user32.SetForegroundWindow(handle)
        for _ in range(_ACTIVATE_RETRIES):
            if self.foreground_window() == handle:
                return True
            time.sleep(0.01)
        return False

    def send_select_word_left(self) -> None:
        """Simulate Ctrl+Shift+Left: select the word before the cursor."""
        _send(
            [
                _key_input(_VK_CONTROL, False),
                _key_input(_VK_SHIFT, False),
                _key_input(_VK_LEFT, False, extended=True),
                _key_input(_VK_LEFT, True, extended=True),
                _key_input(_VK_SHIFT, True),
                _key_input(_VK_CONTROL, True),
            ]
        )

    def sleep(self, ms: int) -> None:
        """Wait.

        Args:
            ms: Milliseconds to wait.
        """
        time.sleep(ms / 1000)


# --- window facts ----------------------------------------------------------------------

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_MONITOR_DEFAULTTONEAREST = 2
_GWL_STYLE = -16
_WS_CAPTION = 0x00C00000


class _MonitorInfo(ctypes.Structure):
    """Win32 `MONITORINFO`: a monitor's whole area and work area."""

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowRect.restype = wintypes.BOOL
_user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
_user32.MonitorFromWindow.restype = wintypes.HMONITOR
_user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
_user32.GetMonitorInfoW.restype = wintypes.BOOL
_user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongW.restype = ctypes.c_long
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


def _program_of(handle: int) -> str:
    """Find the file name of the program that owns a window.

    Args:
        handle: The window handle.

    Returns:
        E.g. `Code.exe`; `""` when Windows does not say (e.g. an elevated program).
    """
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    process = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not process:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buffer))
        if not _kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
            return ""
        return buffer.value.rsplit("\\", 1)[-1]
    finally:
        _kernel32.CloseHandle(process)


def _covers_its_monitor(handle: int) -> bool:
    """Tell whether a window is full screen: its whole monitor, no title bar.

    Args:
        handle: The window handle.

    Returns:
        `True` for a full-screen video, game or slideshow.
    """
    if _user32.GetWindowLongW(handle, _GWL_STYLE) & _WS_CAPTION == _WS_CAPTION:
        return False
    rect = wintypes.RECT()
    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
    monitor = _user32.MonitorFromWindow(handle, _MONITOR_DEFAULTTONEAREST)
    if not _user32.GetWindowRect(handle, ctypes.byref(rect)) or not monitor:
        return False
    if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return False
    area = info.rcMonitor
    return (
        rect.left <= area.left
        and rect.top <= area.top
        and rect.right >= area.right
        and rect.bottom >= area.bottom
    )


# --- global shortcut -------------------------------------------------------------------

_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012
_PM_NOREMOVE = 0x0000
_WM_SWITCH = 0x8000 + 1  # WM_APP + 1: "change the registrations"

_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.RegisterHotKey.restype = wintypes.BOOL
_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.UnregisterHotKey.restype = wintypes.BOOL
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


TAKEN = "Another program is using this shortcut."


@dataclass
class _Switch:
    """One request to the listener thread: the bindings wanted and, once done, failures.

    Attributes:
        wanted: Binding id → parsed `(modifiers, vk)`.
        failures: Binding id → message, for those that could not be registered.
        done: Set by the listener thread when the switch is finished.
    """

    wanted: dict[str, tuple[int, int]]
    failures: dict[str, str] = field(default_factory=dict)
    done: threading.Event = field(default_factory=threading.Event)


class HotkeyListener:
    """Registers global shortcuts with `RegisterHotKey`, all on one message thread.

    Each binding (`"palette"`, `"action:ai_fix"`, …) gets a numeric hotkey id. Windows
    delivers `WM_HOTKEY` to the thread that registered the shortcut, so every registration
    happens on the listener thread: `start` hands it a request and waits for the answer.

    `on_triggered` runs on that thread, not on the Qt main thread: the caller must hand it
    over (for example, by emitting a Qt signal, which Qt queues across threads).
    """

    def __init__(self, on_triggered: Callable[[str], None]):
        """Create the listener (nothing is registered until `start`).

        Args:
            on_triggered: Called with the binding id every time its shortcut is pressed.
        """
        self._on_triggered = on_triggered
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._requests: queue.Queue[_Switch] = queue.Queue()
        # Owned by the listener thread once it runs:
        self._registered: dict[str, tuple[int, tuple[int, int]]] = {}
        self._ids: dict[int, str] = {}
        self._next_id = 1

    def start(self, bindings: dict[str, str]) -> dict[str, str]:
        """Switch to these shortcuts, keeping the old one of any that cannot be had.

        Bindings no longer wanted are released first. A new or changed binding is
        registered before its old shortcut is released, so one that another program holds
        keeps working with its old shortcut. Unchanged bindings are left alone.

        Args:
            bindings: Binding id → shortcut text, e.g. `{"palette": "ctrl+alt+space"}`.

        Returns:
            Binding id → message for each binding that could not be registered (empty when
            every shortcut is active).

        Raises:
            ValueError: If a shortcut text is invalid (nothing is changed).
        """
        wanted = {bid: parse_hotkey(text) for bid, text in bindings.items()}
        self._ensure_thread()
        request = _Switch(wanted)
        self._requests.put(request)
        _user32.PostThreadMessageW(self._thread_id, _WM_SWITCH, 0, 0)
        request.done.wait()
        return request.failures

    def _ensure_thread(self) -> None:
        """Start the listener thread and wait for its message queue, if not running."""
        if self._thread is not None:
            return
        ready = threading.Event()
        thread = threading.Thread(target=self._run, args=(ready,), daemon=True)
        thread.start()
        ready.wait()
        self._thread = thread

    def _run(self, ready: threading.Event) -> None:
        """Message loop of the listener thread.

        Args:
            ready: Set once the thread can receive requests.
        """
        msg = wintypes.MSG()
        # Create this thread's message queue so requests and WM_QUIT can be posted to it.
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, _PM_NOREMOVE)
        self._thread_id = _kernel32.GetCurrentThreadId()
        ready.set()
        try:
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == _WM_HOTKEY and msg.wParam in self._ids:
                    self._on_triggered(self._ids[msg.wParam])
                elif msg.message == _WM_SWITCH:
                    self._serve()
        finally:
            for hotkey_id in self._ids:
                _user32.UnregisterHotKey(None, hotkey_id)
            self._ids.clear()
            self._registered.clear()

    def _serve(self) -> None:
        """Carry out every waiting request (on the listener thread)."""
        while not self._requests.empty():
            request = self._requests.get_nowait()
            request.failures = self._switch(request.wanted)
            request.done.set()

    def _switch(self, wanted: dict[str, tuple[int, int]]) -> dict[str, str]:
        """Change the registrations to `wanted` (on the listener thread).

        Args:
            wanted: Binding id → parsed shortcut.

        Returns:
            Binding id → message for those that could not be registered.
        """
        for bid in [b for b in self._registered if b not in wanted]:
            hotkey_id, _ = self._registered.pop(bid)
            _user32.UnregisterHotKey(None, hotkey_id)
            del self._ids[hotkey_id]
        failures: dict[str, str] = {}
        for bid, keys in wanted.items():
            old = self._registered.get(bid)
            if old is not None and old[1] == keys:
                continue
            hotkey_id = self._next_id
            self._next_id += 1
            if not _user32.RegisterHotKey(None, hotkey_id, *keys):
                failures[bid] = TAKEN
                continue
            if old is not None:
                _user32.UnregisterHotKey(None, old[0])
                del self._ids[old[0]]
            self._registered[bid] = (hotkey_id, keys)
            self._ids[hotkey_id] = bid
        return failures

    def stop(self) -> None:
        """Unregister every shortcut and end the thread (does nothing if not running)."""
        thread = self._thread
        if thread is None:
            return
        _user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
        thread.join(timeout=5)
        self._thread = None


_dwmapi = ctypes.WinDLL("dwmapi")


class _Margins(ctypes.Structure):
    """Win32 `MARGINS` structure: how far the frame extends into the window."""

    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


def dwm_set_attribute(hwnd: int, attribute: int, value: int) -> int:
    """Set one integer DWM window attribute.

    Args:
        hwnd: Window handle.
        attribute: `DWMWA_*` attribute number.
        value: The value.

    Returns:
        The `HRESULT` (0 on success).
    """
    data = ctypes.c_int(value)
    return _dwmapi.DwmSetWindowAttribute(
        wintypes.HWND(hwnd), wintypes.DWORD(attribute), ctypes.byref(data), ctypes.sizeof(data)
    )


def dwm_extend_frame(hwnd: int) -> int:
    """Extend the DWM frame over the whole window, so the system backdrop shows through.

    Args:
        hwnd: Window handle.

    Returns:
        The `HRESULT` (0 on success).
    """
    margins = _Margins(-1, -1, -1, -1)
    return _dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(margins))
