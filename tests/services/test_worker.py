import threading

from grifo.services import worker
from grifo.services.worker import run_in_background


def test_result_arrives_on_the_main_thread(qtbot):
    main = threading.get_ident()
    seen = {}

    def work(a, b):
        seen["thread"] = threading.get_ident()
        return a + b

    def done(value):
        seen["value"] = value
        seen["callback_thread"] = threading.get_ident()

    run_in_background(work, 2, 3, on_done=done, on_error=lambda e: None)
    qtbot.waitUntil(lambda: "value" in seen)
    assert seen["value"] == 5
    assert seen["thread"] != main
    assert seen["callback_thread"] == main


def test_error_arrives_on_the_main_thread(qtbot):
    main = threading.get_ident()
    errors = []

    def work():
        raise ValueError("boom")

    def failed(exc):
        errors.append((exc, threading.get_ident()))

    run_in_background(work, on_done=lambda v: None, on_error=failed)
    qtbot.waitUntil(lambda: bool(errors))
    exc, thread = errors[0]
    assert isinstance(exc, ValueError) and str(exc) == "boom"
    assert thread == main


def test_bridge_is_shared():
    assert worker._get_bridge() is worker._get_bridge()
