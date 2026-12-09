"""Real Windows implementations (ctypes over the Win32 API).

Import this module only when `sys.platform == "win32"`.
"""

from __future__ import annotations

import contextlib
import ctypes
import threading
import time
import winreg
from collections.abc import Callable
from ctypes import wintypes

from grifo.adapters.windows.hotkey import parse_hotkey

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
_OPEN_RETRIES = 10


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


def _key_input(vk: int, up: bool) -> _Input:
    """Build one keyboard event for `SendInput`.

    Args:
        vk: Virtual-key code.
        up: `True` for key release, `False` for key press.

    Returns:
        The `INPUT` structure.
    """
    event = _Input(type=_INPUT_KEYBOARD)
    event.u.ki = _KeybdInput(wVk=vk, dwFlags=_KEYEVENTF_KEYUP if up else 0)
    return event


def _send_ctrl(vk: int) -> None:
    """Simulate Ctrl plus one key in the focused program.

    Args:
        vk: The key pressed together with Ctrl.

    Raises:
        OSError: If Windows blocked the input (for example, an elevated program is focused).
    """
    events = (_Input * 4)(
        _key_input(_VK_CONTROL, False),
        _key_input(vk, False),
        _key_input(vk, True),
        _key_input(_VK_CONTROL, True),
    )
    if _user32.SendInput(len(events), events, ctypes.sizeof(_Input)) != len(events):
        raise OSError(ctypes.get_last_error(), "SendInput was blocked")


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

    def sleep(self, ms: int) -> None:
        """Wait.

        Args:
            ms: Milliseconds to wait.
        """
        time.sleep(ms / 1000)


# --- global shortcut -------------------------------------------------------------------

_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012
_PM_NOREMOVE = 0x0000
_HOTKEY_ID = 1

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


class HotkeyListener:
    """Registers a global shortcut with `RegisterHotKey` on its own message thread.

    The callbacks run on that thread, not on the Qt main thread: the caller must hand
    them over (for example, by emitting a Qt signal, which Qt queues across threads).
    """

    def __init__(self, on_triggered: Callable[[], None], on_failed: Callable[[str], None]):
        """Create the listener (nothing is registered until `start`).

        Args:
            on_triggered: Called every time the user presses the shortcut.
            on_failed: Called with a message for the user when the shortcut cannot be
                registered (usually because another program already uses it).
        """
        self._on_triggered = on_triggered
        self._on_failed = on_failed
        self._thread: threading.Thread | None = None
        self._thread_id = 0

    def start(self, hotkey: str) -> bool:
        """Register the shortcut, replacing any previous one.

        Args:
            hotkey: Shortcut text, e.g. `ctrl+alt+space`.

        Returns:
            `True` if the shortcut was registered; `False` if it failed (`on_failed` was
            called).

        Raises:
            ValueError: If the shortcut text is invalid.
        """
        modifiers, vk = parse_hotkey(hotkey)
        self.stop()
        ready = threading.Event()
        result: list[bool] = []
        thread = threading.Thread(
            target=self._run, args=(modifiers, vk, ready, result), daemon=True
        )
        thread.start()
        ready.wait()
        if not result[0]:
            thread.join()
            self._on_failed(
                f"Could not register the shortcut {hotkey}. Another program may be using it."
            )
            return False
        self._thread = thread
        return True

    def _run(self, modifiers: int, vk: int, ready: threading.Event, result: list[bool]) -> None:
        """Message loop of the listener thread.

        Args:
            modifiers: `MOD_*` flags.
            vk: Virtual-key code.
            ready: Set once the registration result is known.
            result: Receives whether the registration worked.
        """
        msg = wintypes.MSG()
        # Create this thread's message queue so `stop` can post WM_QUIT to it.
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, _PM_NOREMOVE)
        self._thread_id = _kernel32.GetCurrentThreadId()
        ok = bool(_user32.RegisterHotKey(None, _HOTKEY_ID, modifiers, vk))
        result.append(ok)
        ready.set()
        if not ok:
            return
        try:
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == _WM_HOTKEY and msg.wParam == _HOTKEY_ID:
                    self._on_triggered()
        finally:
            _user32.UnregisterHotKey(None, _HOTKEY_ID)

    def stop(self) -> None:
        """Unregister the shortcut and end the thread (does nothing if not running)."""
        thread = self._thread
        if thread is None:
            return
        _user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
        thread.join(timeout=5)
        self._thread = None


# --- start with Windows ----------------------------------------------------------------

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE = "Grifo"


def autostart_enabled(name: str = APP_VALUE) -> bool:
    """Tell whether Grifo starts with Windows.

    Args:
        name: Value name in the `Run` key.

    Returns:
        `True` if the current user's `Run` key has the value.
    """
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, name)
    except FileNotFoundError:
        return False
    return True


def set_autostart(enabled: bool, command: str, name: str = APP_VALUE) -> None:
    """Turn starting with Windows on or off for the current user.

    Args:
        enabled: Whether to start with Windows.
        command: Command line to run at sign-in (e.g. the quoted `.exe` path).
        name: Value name in the `Run` key.

    Raises:
        OSError: If the registry refuses the change.
    """
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)
        else:
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteValue(key, name)
