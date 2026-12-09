import pytest

from grifo.core.actions import default_actions
from grifo.core.prompts import INSTRUCTIONS, Prompt, prompt_for

AI_KEYS = [a.key for a in default_actions(["Inglês", "Espanhol"]) if a.key.startswith("ai_")]


def test_translate_prompt():
    p = prompt_for("ai_translate:Inglês", "oi")
    assert isinstance(p, Prompt)
    assert p.instructions == INSTRUCTIONS
    assert "Traduza o texto abaixo para Inglês" in p.user
    assert p.user.endswith('\n"""\noi\n"""')


def test_instructions_text():
    assert INSTRUCTIONS.startswith("Você é um assistente de escrita.")
    assert "sem markdown" in INSTRUCTIONS


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("ai_fix", "Corrija ortografia, digitação, acentuação e gramática"),
        ("ai_improve", "mais claro e fluido"),
        ("ai_formal", "tom formal e profissional"),
        ("ai_casual", "tom informal e amigável"),
        ("ai_summarize", "Resuma o texto abaixo em até 3 frases"),
        ("ai_explain", "em português do Brasil, em até 5 frases"),
    ],
)
def test_each_ai_action_has_its_instruction(key, expected):
    p = prompt_for(key, "texto")
    assert p is not None
    assert expected in p.user
    assert '"""\ntexto\n"""' in p.user


@pytest.mark.parametrize("key", [k for k in AI_KEYS if k != "ai_translate_all"])
def test_every_single_call_ai_action_has_a_prompt(key):
    assert prompt_for(key, "x") is not None


@pytest.mark.parametrize("key", ["uppercase", "web_search", "ai_translate_all", "xyz"])
def test_non_prompt_keys_return_none(key):
    assert prompt_for(key, "oi") is None


def test_empty_language_returns_none():
    assert prompt_for("ai_translate:", "oi") is None


def test_text_is_kept_verbatim():
    text = '  linha 1\n"aspas"\n'
    assert prompt_for("ai_fix", text).user.endswith(f'\n"""\n{text}\n"""')
