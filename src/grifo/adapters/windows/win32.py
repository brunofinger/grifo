"""Real Windows implementations (ctypes over the Win32 API).

Import this module only when `sys.platform == "win32"`.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

_crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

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
