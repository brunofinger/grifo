import uuid

import pytest

from grifo.services.single_instance import SingleInstance


@pytest.fixture
def name():
    return f"grifo-test-{uuid.uuid4().hex}"


def test_first_run_acquires_and_second_is_refused(name):
    # Only the answers: that the first run gets the message is checked with a real second
    # process below, since inside one process Windows cannot deliver it.
    first = SingleInstance(lambda: None, name)
    second = SingleInstance(lambda: None, name)
    try:
        assert first.acquire() is True
        assert second.acquire() is False
    finally:
        first.release()
        second.release()


def test_after_release_a_new_run_acquires(name):
    first = SingleInstance(lambda: None, name)
    assert first.acquire()
    first.release()
    again = SingleInstance(lambda: None, name)
    try:
        assert again.acquire()
    finally:
        again.release()


def test_release_twice_is_harmless(name):
    guard = SingleInstance(lambda: None, name)
    guard.release()
    assert guard.acquire()
    guard.release()
    guard.release()


def test_other_messages_are_ignored(qtbot, name):
    from PySide6.QtNetwork import QLocalSocket

    activated = []
    guard = SingleInstance(lambda: activated.append(1), name)
    try:
        assert guard.acquire()
        socket = QLocalSocket()
        socket.connectToServer(name)
        assert socket.waitForConnected(500)
        socket.write(b"hello")
        socket.waitForBytesWritten(500)
        qtbot.wait(100)
        socket.disconnectFromServer()
        assert activated == []
    finally:
        guard.release()


def test_listen_failure_returns_false(name, monkeypatch):
    # Forced, because what makes listening fail differs between Unix sockets and Windows
    # named pipes (on Windows almost any name can be listened on).
    from PySide6.QtNetwork import QLocalServer

    from grifo.services import single_instance

    class RefusingServer(QLocalServer):
        def listen(self, server_name):
            return False

    monkeypatch.setattr(single_instance, "QLocalServer", RefusingServer)
    assert SingleInstance(lambda: None, name).acquire() is False


_SECOND_RUN = """
import sys
from PySide6.QtCore import QCoreApplication
from grifo.services.single_instance import SingleInstance
app = QCoreApplication([])
sys.exit(0 if SingleInstance(lambda: None, sys.argv[1]).acquire() is False else 1)
"""


def test_a_second_grifo_process_activates_the_first_and_exits(qtbot, name):
    # The real case: another process starts, finds this one, asks it to show itself and
    # exits at once. (Inside one process Windows cannot deliver the message: the running
    # side is blocked in the same thread.)
    import os
    import subprocess
    import sys
    from pathlib import Path

    import grifo

    activated = []
    first = SingleInstance(lambda: activated.append(1), name)
    src = str(Path(grifo.__file__).parents[1])
    env = {**os.environ, "PYTHONPATH": src, "QT_QPA_PLATFORM": "offscreen"}
    try:
        assert first.acquire()
        second = subprocess.Popen([sys.executable, "-c", _SECOND_RUN, name], env=env)
        qtbot.waitUntil(lambda: second.poll() is not None, timeout=10000)
        assert second.returncode == 0  # it saw the running Grifo and gave up
        qtbot.waitUntil(lambda: activated == [1], timeout=2000)
    finally:
        first.release()


def test_bug_closing_right_after_another_run_disconnects_does_not_crash(qtbot, name):
    # The server-side socket used to be deleted twice (deleteLater on disconnect and again
    # when the server closed), which crashed the process with a segmentation fault.
    from PySide6.QtNetwork import QLocalSocket

    guard = SingleInstance(lambda: None, name)
    assert guard.acquire()
    socket = QLocalSocket()
    socket.connectToServer(name)
    assert socket.waitForConnected(500)
    socket.write(b"x")
    socket.waitForBytesWritten(500)
    qtbot.wait(50)
    socket.disconnectFromServer()
    qtbot.wait(50)
    guard.release()
    qtbot.wait(50)
