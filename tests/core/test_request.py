import pytest

from grifo.core.request import DEFAULT_SPEED, SPEEDS, CallOptions, Request, effort_for


@pytest.mark.parametrize(
    ("speed", "effort"),
    [("fast", "low"), ("balanced", "medium"), ("thorough", "high"), ("default", None)],
)
def test_effort_for_each_speed(speed, effort):
    assert effort_for(speed) == effort


@pytest.mark.parametrize("speed", ["xyz", "", "FAST"])
def test_unknown_speed_counts_as_fast(speed):
    assert effort_for(speed) == "low"


def test_defaults():
    assert DEFAULT_SPEED == "fast"
    assert list(SPEEDS) == ["fast", "balanced", "thorough", "default"]
    assert Request("ai_fix", "hi") == Request("ai_fix", "hi", None, "", "")
    assert CallOptions() == CallOptions(None, None)
