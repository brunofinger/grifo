import threading

import pytest

from grifo.adapters.ai.effort import EffortMemory, is_effort_rejection


@pytest.mark.parametrize(
    ("status", "code", "message", "param"),
    [
        (400, "", "Unsupported parameter", "reasoning.effort"),
        (400, "unsupported_parameter", "", "reasoning_effort"),
        (400, "", "This model does not support Reasoning effort", ""),
        (403, "subscription_sharing_unsupported_capability", "", "reasoning"),
    ],
)
def test_effort_rejections(status, code, message, param):
    assert is_effort_rejection(status, code, message, param)


@pytest.mark.parametrize(
    ("status", "code", "message", "param"),
    [
        (400, "", "Invalid model", "model"),
        (500, "", "reasoning failed", "reasoning.effort"),
        (None, "server_error", "reasoning", ""),
        (429, "rate_limit", "", ""),
        (403, "subscription_sharing_unsupported_capability", "", "tools"),
    ],
)
def test_other_errors_are_not_effort_rejections(status, code, message, param):
    assert not is_effort_rejection(status, code, message, param)


def test_memory_remembers_and_clears():
    memory = EffortMemory()
    assert not memory.rejects("m")
    memory.remember("m")
    assert memory.rejects("m") and not memory.rejects("other")
    memory.clear()
    assert not memory.rejects("m")


def test_memory_is_safe_across_threads():
    memory = EffortMemory()
    threads = [threading.Thread(target=memory.remember, args=(f"m{i}",)) for i in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(memory.rejects(f"m{i}") for i in range(50))
