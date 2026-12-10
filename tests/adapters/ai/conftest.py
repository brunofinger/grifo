import pytest

from grifo.adapters.ai import chatgpt, compatible


@pytest.fixture(autouse=True)
def _forget_effort_rejections():
    """Each test starts with no model remembered as rejecting the reasoning effort."""
    chatgpt.reset_effort_memory()
    compatible.reset_effort_memory()
    yield
    chatgpt.reset_effort_memory()
    compatible.reset_effort_memory()
