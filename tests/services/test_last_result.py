import pytest

from grifo.core.actions import (
    ActionError,
    LabeledText,
    MultiResult,
    OpenUrlResult,
    SpeakResult,
    TextResult,
)
from grifo.services.last_result import LastResult


def test_starts_empty():
    assert LastResult().get() is None


@pytest.mark.parametrize("result", [TextResult("ok"), MultiResult([LabeledText("English", "Hi")])])
def test_remembers_the_latest_text_result(result):
    last = LastResult()
    last.remember("Old", TextResult("old"))
    last.remember("Fix text", result)
    assert last.get() == ("Fix text", result)


@pytest.mark.parametrize(
    "outcome",
    [
        ActionError("no"),
        OpenUrlResult("https://example.com"),
        SpeakResult("hi"),
        RuntimeError("x"),
    ],
)
def test_ignores_anything_without_text(outcome):
    last = LastResult()
    last.remember("Fix text", TextResult("ok"))
    last.remember("Other", outcome)
    assert last.get() == ("Fix text", TextResult("ok"))


def test_clear_forgets():
    last = LastResult()
    last.remember("Fix text", TextResult("ok"))
    last.clear()
    assert last.get() is None
