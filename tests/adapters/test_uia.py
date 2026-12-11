"""UI Automation reading with fake COM objects (the real one is in tests/adapters/windows)."""

import logging
import threading
import time
import types

from grifo.adapters.windows import uia
from grifo.adapters.windows.uia import MAX_CHARS, UiaSelectionReader, _read_focused
from grifo.core.ports import SelectionInfo


class Range:
    def __init__(self, text):
        self.text = text

    def GetText(self, limit):  # noqa: N802 (COM name)
        return self.text[:limit]


class Ranges:
    def __init__(self, *texts):
        self.items = [Range(t) for t in texts]
        self.Length = len(self.items)

    def GetElement(self, i):  # noqa: N802 (COM name)
        return self.items[i]


class Pattern:
    def __init__(self, ranges):
        self.ranges = ranges

    def QueryInterface(self, interface):  # noqa: N802 (COM name)
        assert interface == "text-pattern"
        return self

    def GetSelection(self):  # noqa: N802 (COM name)
        return self.ranges


class Element:
    def __init__(self, pattern=None, password=False):
        self.pattern, self.CurrentIsPassword = pattern, password

    def GetCurrentPattern(self, pattern_id):  # noqa: N802 (COM name)
        assert pattern_id == 10014
        return self.pattern


class Automation:
    def __init__(self, element):
        self.element = element

    def GetFocusedElement(self):  # noqa: N802 (COM name)
        if isinstance(self.element, Exception):
            raise self.element
        return self.element


UIA = types.SimpleNamespace(IUIAutomationTextPattern="text-pattern")


def read(element):
    return _read_focused(Automation(element), UIA)


def test_it_reads_the_selected_text_of_every_range():
    assert read(Element(Pattern(Ranges("Hello ", "world")))).text == "Hello world"


def test_a_long_selection_is_cut():
    assert len(read(Element(Pattern(Ranges("x" * (MAX_CHARS + 10))))).text) == MAX_CHARS


def test_what_cannot_be_read_is_unknown():
    assert read(None) == SelectionInfo()
    assert read(Element(None)) == SelectionInfo()
    assert read(Element(Pattern(None))) == SelectionInfo()
    assert read(Element(Pattern(Ranges()))) == SelectionInfo()  # nothing selected


def test_a_password_field_is_never_read():
    info = read(Element(Pattern(Ranges("secret")), password=True))
    assert info == SelectionInfo(password=True) and info.text is None


def test_the_text_is_not_in_the_repr():
    assert "secret" not in repr(SelectionInfo("secret"))


def test_the_reader_answers_from_its_own_thread():
    threads = []

    def connect():
        threads.append(threading.current_thread().name)
        return Automation(Element(Pattern(Ranges("Hi")))), UIA

    reader = UiaSelectionReader(timeout_s=2, connect=connect)
    assert reader.read().text == "Hi"
    assert reader.read().text == "Hi"  # one thread, created once
    assert threads == ["uia"]


def test_a_failing_program_or_a_missing_uia_gives_unknown(caplog):
    reader = UiaSelectionReader(timeout_s=2, connect=lambda: (Automation(OSError()), UIA))
    assert reader.read() == SelectionInfo()

    def broken():
        raise OSError("no COM")

    assert UiaSelectionReader(timeout_s=2, connect=broken).read() == SelectionInfo()
    assert "not available: OSError" in caplog.text


def test_a_slow_read_answers_unknown_and_the_next_one_waits_its_turn(caplog):
    caplog.set_level(logging.INFO)
    release = threading.Event()

    class Slow(Automation):
        def GetFocusedElement(self):  # noqa: N802 (COM name)
            release.wait(2)
            return Element(Pattern(Ranges("late")))

    reader = UiaSelectionReader(timeout_s=0.01, connect=lambda: (Slow(None), UIA))
    assert reader.read() == SelectionInfo()
    assert reader.read() == SelectionInfo()  # the first one is still running
    release.set()
    for _ in range(200):  # until the slow read finished in the background
        if not reader._busy.is_set():
            break
        time.sleep(0.01)
    reader._timeout_s = 2
    assert reader.read().text == "late"
    assert "took too long" in caplog.text


def test_the_module_imports_nothing_from_windows():
    assert not hasattr(uia, "comtypes")


class Null:
    """A NULL COM pointer as comtypes gives it: falsy, and any call raises ValueError."""

    def __bool__(self):
        return False

    def __getattr__(self, name):
        raise ValueError("NULL COM pointer access")


def test_null_pointers_are_unknown():
    assert read(Null()) == SelectionInfo()
    assert read(Element(Null())) == SelectionInfo()
    assert read(Element(Pattern(Null()))) == SelectionInfo()


def test_bug_a_password_field_is_seen_on_a_browsers_first_read():
    # Chromium builds its UI Automation tree only once a client asks: the first answer
    # named an element without text, and the bar showed over a password field in Edge.
    class Waking(Automation):
        def __init__(self):
            self.answers = [Element(Null()), Element(password=True)]

        def GetFocusedElement(self):  # noqa: N802 (COM name)
            return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    reader = UiaSelectionReader(timeout_s=2, connect=lambda: (Waking(), UIA))
    assert reader.read() == SelectionInfo(password=True)


def test_an_unknown_selection_is_asked_twice_then_left_unknown(caplog):
    caplog.set_level(logging.INFO)
    asked = []

    class Failing(Automation):
        def GetFocusedElement(self):  # noqa: N802 (COM name)
            asked.append(1)
            raise OSError("broken")

    reader = UiaSelectionReader(timeout_s=2, connect=lambda: (Failing(None), UIA))
    assert reader.read() == SelectionInfo() and len(asked) == 2
    assert caplog.text.count("could not read the selection: OSError") == 2
