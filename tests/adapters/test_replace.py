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
        ("send_paste", 150),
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


def test_paste_waits_until_the_shortcut_keys_are_released():
    # An action shortcut (Ctrl+Shift+K) may still be held when a fast answer arrives:
    # Ctrl+V with Shift held would be a different command.
    d = FakeDesktop(clipboard="old", modifiers_ms=300)
    replace_with(d, "fixed", hide=lambda: None)
    paste_at = next(c[1] for c in d.calls if isinstance(c, tuple) and c[0] == "send_paste")
    assert paste_at >= 300


def test_paste_gives_up_waiting_after_half_a_second():
    d = FakeDesktop(clipboard="old", modifiers_ms=10_000)
    replace_with(d, "fixed", hide=lambda: None)
    paste_at = next(c[1] for c in d.calls if isinstance(c, tuple) and c[0] == "send_paste")
    assert 150 + 500 <= paste_at < 150 + 600
