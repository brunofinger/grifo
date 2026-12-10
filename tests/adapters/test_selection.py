import pytest

from grifo.adapters.selection import (
    Capture,
    capture_selection,
    capture_selection_or_word,
    wait_for_modifiers,
)
from tests.fakes import FakeDesktop


def test_returns_copied_text_and_restores_clipboard():
    d = FakeDesktop(clipboard="old", copied="new")
    assert capture_selection(d).text == "new"
    assert d.calls[-1] == ("set_clipboard", "old")
    assert d.clipboard == "old"


def test_waits_for_modifiers_before_copying():
    d = FakeDesktop(clipboard="old", copied="new", modifiers_ms=100)
    assert capture_selection(d).text == "new"
    copy_at = next(c[1] for c in d.calls if c[0] == "send_copy")
    assert copy_at >= 100


def test_modifier_wait_gives_up_after_timeout():
    d = FakeDesktop(modifiers_ms=10_000)
    wait_for_modifiers(d, timeout_ms=500)
    assert d.now == 500


def test_copy_that_arrives_late_but_in_time():
    d = FakeDesktop(clipboard="old", copied="new", copy_delay_ms=200)
    assert capture_selection(d, timeout_ms=400).text == "new"
    assert d.clipboard == "old"


@pytest.mark.parametrize("copied", [None, "too late"])
def test_nothing_copied_before_timeout(copied):
    d = FakeDesktop(clipboard="old", copied=copied, copy_delay_ms=1000)
    assert capture_selection(d, timeout_ms=400).text == ""
    assert d.calls[-1] == ("set_clipboard", "old")
    assert d.now == 400


def test_original_clipboard_without_text_is_cleared():
    d = FakeDesktop(clipboard=None, copied="new")
    assert capture_selection(d).text == "new"
    assert d.calls[-1] == "clear_clipboard"
    assert d.clipboard is None


def test_copy_of_non_text_returns_empty():
    d = FakeDesktop(clipboard=None, copied=None)
    d.send_copy = lambda: setattr(d, "seq", d.seq + 1)  # clipboard changed, but no text
    assert capture_selection(d).text == ""
    assert d.calls[-1] == "clear_clipboard"


def test_selection_or_word_uses_the_selection_when_there_is_one():
    d = FakeDesktop(clipboard="old", copied="the selection", word="word")
    assert capture_selection_or_word(d).text == "the selection"
    assert "send_select_word_left" not in d.calls


def test_selection_or_word_selects_the_word_just_typed_when_nothing_is_selected():
    d = FakeDesktop(clipboard="old", copied=None, word="helo ")
    assert capture_selection_or_word(d).text == "helo "
    assert d.calls.count("send_select_word_left") == 1
    assert d.clipboard == "old"  # the user's clipboard is given back


def test_selection_or_word_returns_nothing_when_there_is_no_word():
    d = FakeDesktop(clipboard="old", copied=None, word=None)
    assert capture_selection_or_word(d).text == ""


def test_capture_keeps_the_users_clipboard_not_the_selection():
    d = FakeDesktop(clipboard="notes", copied="selected")
    assert capture_selection(d) == Capture("selected", "notes")
    assert d.clipboard == "notes"


def test_selection_or_word_keeps_the_clipboard_from_before_the_first_copy():
    d = FakeDesktop(clipboard="notes", copied=None, word="helo ")
    assert capture_selection_or_word(d) == Capture("helo ", "notes")


def test_selection_or_word_with_a_selection_keeps_the_clipboard():
    d = FakeDesktop(clipboard="notes", copied="the selection")
    assert capture_selection_or_word(d) == Capture("the selection", "notes")


def test_a_clipboard_without_text_is_none():
    d = FakeDesktop(clipboard=None, copied="selected")
    assert capture_selection(d) == Capture("selected", None)


def test_bug_clipboard_read_between_emptied_and_filled():
    # A program empties the clipboard (it changes) and only then puts the text there.
    d = FakeDesktop(clipboard="old", copied="new", copy_delay_ms=40, fill_delay_ms=60)
    assert capture_selection(d) == Capture("new", "old")
    assert d.clipboard == "old"


def test_bug_shortcut_held_for_a_second_still_copies():
    # With Ctrl+Shift still down, the simulated Ctrl+C would be Ctrl+Shift+C.
    d = FakeDesktop(clipboard="old", copied="new", modifiers_ms=1000)
    assert capture_selection(d).text == "new"


@pytest.mark.parametrize(
    ("desktop", "reason"),
    [
        ({"clipboard": "PRIVATE"}, "the clipboard did not change"),
        ({"clipboard": "PRIVATE", "copied": ""}, "the clipboard has no text"),
        (
            {"clipboard": "PRIVATE", "copied": "PRIVATE", "modifiers_ms": 60_000},
            "the shortcut keys were still held",
        ),
    ],
)
def test_the_log_says_why_nothing_was_captured_but_never_the_text(desktop, reason, caplog):
    caplog.set_level("DEBUG")
    assert capture_selection(FakeDesktop(**desktop)).text == ""
    assert reason in caplog.text and "PRIVATE" not in caplog.text


def test_a_capture_that_works_logs_nothing(caplog):
    caplog.set_level("DEBUG")
    capture_selection(FakeDesktop(clipboard="old", copied="new"))
    assert caplog.text == ""
