import pytest

from grifo.core.actions import default_actions
from grifo.core.prompts import INSTRUCTIONS, Prompt, prompt_for

AI_KEYS = [a.key for a in default_actions(["English", "Spanish"]) if a.key.startswith("ai_")]


def test_translate_prompt():
    p = prompt_for("ai_translate:English", "hi")
    assert isinstance(p, Prompt)
    assert p.instructions == INSTRUCTIONS
    assert "Translate the text below into English" in p.user
    assert p.user.endswith('\n"""\nhi\n"""')


def test_instructions_text():
    assert INSTRUCTIONS.startswith("You are a writing assistant.")
    assert "or markdown" in INSTRUCTIONS


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("ai_fix", "Fix the spelling, typos, accents and grammar"),
        ("ai_improve", "clearer and more fluent"),
        ("ai_formal", "formal, professional tone"),
        ("ai_casual", "casual, friendly tone"),
        ("ai_summarize", "Summarize the text below in up to 3 sentences"),
        ("ai_explain", "in plain language, in up to 5 sentences"),
    ],
)
def test_each_ai_action_has_its_instruction(key, expected):
    p = prompt_for(key, "text")
    assert p is not None
    assert expected in p.user
    assert '"""\ntext\n"""' in p.user


@pytest.mark.parametrize("key", [k for k in AI_KEYS if k != "ai_translate_all"])
def test_every_single_call_ai_action_has_a_prompt(key):
    assert prompt_for(key, "x") is not None


@pytest.mark.parametrize("key", ["uppercase", "web_search", "ai_translate_all", "xyz"])
def test_non_prompt_keys_return_none(key):
    assert prompt_for(key, "hi") is None


def test_empty_language_returns_none():
    assert prompt_for("ai_translate:", "hi") is None


def test_text_is_kept_verbatim():
    text = '  line 1\n"quotes"\n'
    assert prompt_for("ai_fix", text).user.endswith(f'\n"""\n{text}\n"""')
