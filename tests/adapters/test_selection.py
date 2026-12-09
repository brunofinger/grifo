import pytest

from grifo.adapters.selection import capture_selection, wait_for_modifiers
from tests.fakes import FakeDesktop


def test_returns_copied_text_and_restores_clipboard():
    d = FakeDesktop(clipboard="old", copied="new")
    assert capture_selection(d) == "new"
    assert d.calls[-1] == ("set_clipboard", "old")
    assert d.clipboard == "old"


def test_waits_for_modifiers_before_copying():
    d = FakeDesktop(clipboard="old", copied="new", modifiers_ms=100)
    assert capture_selection(d) == "new"
    copy_at = next(c[1] for c in d.calls if c[0] == "send_copy")
    assert copy_at >= 100


def test_modifier_wait_gives_up_after_timeout():
    d = FakeDesktop(modifiers_ms=10_000)
    wait_for_modifiers(d, timeout_ms=500)
    assert d.now == 500


def test_copy_that_arrives_late_but_in_time():
    d = FakeDesktop(clipboard="old", copied="new", copy_delay_ms=200)
    assert capture_selection(d, timeout_ms=400) == "new"
    assert d.clipboard == "old"


@pytest.mark.parametrize("copied", [None, "too late"])
def test_nothing_copied_before_timeout(copied):
    d = FakeDesktop(clipboard="old", copied=copied, copy_delay_ms=1000)
    assert capture_selection(d, timeout_ms=400) == ""
    assert d.calls[-1] == ("set_clipboard", "old")
    assert d.now == 400


def test_original_clipboard_without_text_is_cleared():
    d = FakeDesktop(clipboard=None, copied="new")
    assert capture_selection(d) == "new"
    assert d.calls[-1] == "clear_clipboard"
    assert d.clipboard is None


def test_copy_of_non_text_returns_empty():
    d = FakeDesktop(clipboard=None, copied=None)
    d.send_copy = lambda: setattr(d, "seq", d.seq + 1)  # clipboard changed, but no text
    assert capture_selection(d) == ""
    assert d.calls[-1] == "clear_clipboard"
