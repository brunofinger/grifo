import uuid

import pytest

from grifo.services.single_instance import SingleInstance


@pytest.fixture
def name():
    return f"grifo-test-{uuid.uuid4().hex}"


def test_first_run_acquires_and_second_is_refused(qtbot, name):
    activated = []
    first = SingleInstance(lambda: activated.append(1), name)
    second = SingleInstance(lambda: None, name)
    try:
        assert first.acquire() is True
        assert second.acquire() is False
        qtbot.waitUntil(lambda: activated == [1])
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


def test_listen_failure_returns_false(tmp_path):
    # An absolute name inside a folder that does not exist cannot be listened on.
    name = str(tmp_path / "missing" / "server")
    assert SingleInstance(lambda: None, name).acquire() is False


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
