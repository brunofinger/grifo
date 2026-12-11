"""The real UI Automation. Only on Windows (see `scripts/test-windows.ps1`).

It never selects anything: it only checks that UI Automation answers in time.
"""

import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_ui_automation_connects_on_a_new_thread():
    import threading

    from grifo.adapters.windows.uia import _connect

    found = []

    def run():
        automation, _ = _connect()
        found.append(automation.GetFocusedElement() is not None)

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(10)
    assert found == [True]


def test_ui_automation_answers_for_the_focused_program(caplog):
    from grifo.adapters.windows.uia import UiaSelectionReader
    from grifo.core.ports import SelectionInfo

    reader = UiaSelectionReader(timeout_s=5)  # the first read creates UI Automation
    first = reader.read()
    assert isinstance(first, SelectionInfo)
    reader._timeout_s = 0.15
    started = time.perf_counter()
    reader.read()
    assert time.perf_counter() - started < 0.5
    assert "not available" not in caplog.text
