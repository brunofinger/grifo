import os

import pytest

# The interface tests run without a display (WSL/CI).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from grifo.adapters.ai import chatgpt, compatible  # noqa: E402 (after the Qt platform)


@pytest.fixture(autouse=True)
def _forget_effort_rejections():
    """Each test starts with no model remembered as rejecting the reasoning effort."""
    chatgpt.reset_effort_memory()
    compatible.reset_effort_memory()
    yield
    chatgpt.reset_effort_memory()
    compatible.reset_effort_memory()
