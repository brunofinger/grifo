"""Keep one Grifo per user: a second run tells the first one and exits."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SERVER_NAME = "grifo-single-instance"
_CONNECT_MS = 500
_MESSAGE = b"activate"


class SingleInstance(QObject):
    """Owns a local server while this process is the running Grifo."""

    def __init__(self, on_activated: Callable[[], None], name: str = SERVER_NAME):
        """Create the guard (nothing happens until `acquire`).

        Args:
            on_activated: Called when another run asks this one to show itself.
            name: Server name (tests use a unique one).
        """
        super().__init__()
        self._name = name
        self._on_activated = on_activated
        self._server: QLocalServer | None = None

    def acquire(self) -> bool:
        """Become the running Grifo, or tell the running one and give up.

        Returns:
            `True` if this process is now the only Grifo; `False` if another one is
            running (it was asked to show itself).
        """
        probe = QLocalSocket()
        probe.connectToServer(self._name)
        if probe.waitForConnected(_CONNECT_MS):
            probe.write(_MESSAGE)
            probe.waitForBytesWritten(_CONNECT_MS)
            probe.disconnectFromServer()
            return False
        QLocalServer.removeServer(self._name)  # a crashed run may leave a stale socket
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(self._name):
            return False
        server.newConnection.connect(self._accept)
        self._server = server
        return True

    def _accept(self) -> None:
        """Answer another run: read its message and show this one."""
        assert self._server is not None
        while (socket := self._server.nextPendingConnection()) is not None:
            # The server owns its sockets and frees them when it closes; deleting them
            # here as well (deleteLater) crashed when the server closed right after.
            socket.readyRead.connect(lambda s=socket: self._read(s))

    def _read(self, socket: QLocalSocket) -> None:
        """Handle the bytes from another run.

        Args:
            socket: The connection from the other run.
        """
        if bytes(socket.readAll().data()).startswith(_MESSAGE):
            self._on_activated()

    def release(self) -> None:
        """Stop the server so a new run can start."""
        if self._server is not None:
            self._server.close()
            self._server = None
