"""Interfaces (portas) que o núcleo usa e os adaptadores implementam."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from grifo.core.prompts import Prompt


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


@runtime_checkable
class Provider(Protocol):
    """Um serviço de IA (plano do ChatGPT ou API compatível com OpenAI).

    Attributes:
        name: Nome mostrado ao usuário (ex.: "ChatGPT", "API compatível").
    """

    name: str

    def check_ready(self) -> None:
        """Confere se dá para chamar a IA agora, sem fazer requisição.

        Raises:
            ActionError: Com `kind` `not_configured` ou `sign_in` quando falta algo.
        """
        ...

    def complete(self, prompt: Prompt) -> str:
        """Envia o prompt e devolve a resposta.

        Args:
            prompt: O pedido.

        Returns:
            O texto respondido, sem espaços nas pontas.

        Raises:
            ActionError: Com a mensagem para o usuário em qualquer falha.
        """
        ...

    def test_connection(self) -> str:
        """Faz uma chamada mínima para conferir a configuração.

        Returns:
            "Conexão OK".

        Raises:
            ActionError: Com a mensagem para o usuário em qualquer falha.
        """
        ...
