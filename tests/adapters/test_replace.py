import pytest

from grifo.adapters.replace import replace_with
from grifo.core.actions import ActionError
from tests.fakes import FakeDesktop


def test_records_exact_sequence():
    d = FakeDesktop(clipboard="old")
    replace_with(d, "new text", hide=lambda: d.calls.append("hide"))
    assert d.calls == [
        "get_clipboard",
        ("set_clipboard", "new text"),
        "hide",
        ("sleep", 150),
        "send_paste",
        ("sleep", 400),
        ("set_clipboard", "old"),
    ]


def test_clipboard_without_text_is_cleared_after_paste():
    d = FakeDesktop(clipboard=None)
    replace_with(d, "x", hide=lambda: None)
    assert d.calls[-1] == "clear_clipboard"


def test_empty_text():
    d = FakeDesktop(clipboard="old")
    hidden = []
    with pytest.raises(ActionError, match="Nothing to replace"):
        replace_with(d, "", hide=lambda: hidden.append(1))
    assert d.calls == [] and hidden == []
