"""Implementações reais para o Windows (ctypes sobre a API Win32).

Importe este módulo só quando `sys.platform == "win32"`.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

_crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_CRYPTPROTECT_UI_FORBIDDEN = 0x01
# Entropia extra: outro programa do mesmo usuário precisa conhecê-la para decifrar.
_ENTROPY = b"Grifo vault v1"


class _DataBlob(ctypes.Structure):
    """Estrutura `DATA_BLOB` da Win32: tamanho e ponteiro para os bytes."""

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
    """Embala bytes num `DATA_BLOB` da Win32.

    Args:
        data: Bytes a embalar.

    Returns:
        O blob e o buffer que o sustenta (guarde o buffer enquanto usar o blob).
    """
    buffer = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _take(blob: _DataBlob) -> bytes:
    """Copia os bytes de um blob alocado pelo Windows e libera a memória.

    Args:
        blob: Blob devolvido pela DPAPI.

    Returns:
        Os bytes copiados.
    """
    try:
        return ctypes.string_at(blob.pbData, blob.cbData)
    finally:
        _kernel32.LocalFree(ctypes.cast(blob.pbData, ctypes.c_void_p))


class DpapiCipher:
    """Cifra com a DPAPI do Windows, no escopo do usuário atual."""

    def protect(self, data: bytes) -> bytes:
        """Cifra com `CryptProtectData`.

        Args:
            data: Bytes em claro.

        Returns:
            Os bytes cifrados.

        Raises:
            OSError: Se a DPAPI recusar.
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
            raise OSError(ctypes.get_last_error() or "CryptProtectData falhou")
        return _take(out)

    def unprotect(self, data: bytes) -> bytes:
        """Decifra com `CryptUnprotectData`.

        Args:
            data: Bytes cifrados por `protect`.

        Returns:
            Os bytes em claro.

        Raises:
            ValueError: Se os bytes forem de outro usuário ou estiverem corrompidos.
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
            raise ValueError(
                "Não foi possível decifrar o cofre (outro usuário ou arquivo corrompido)"
            )
        return _take(out)
