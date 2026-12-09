"""Interfaces (portas) que o núcleo usa e os adaptadores implementam."""

from __future__ import annotations

from typing import Protocol


class Cipher(Protocol):
    """Cifra reversível usada pelo cofre de segredos."""

    def protect(self, data: bytes) -> bytes:
        """Cifra os bytes.

        Args:
            data: Bytes em claro.

        Returns:
            Os bytes cifrados.
        """
        ...

    def unprotect(self, data: bytes) -> bytes:
        """Decifra os bytes.

        Args:
            data: Bytes cifrados por `protect`.

        Returns:
            Os bytes em claro.

        Raises:
            ValueError: Se os bytes não puderem ser decifrados.
        """
        ...
