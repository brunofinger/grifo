import pytest

from grifo.core.actions import (
    ASK_KEY,
    CLIPBOARD_EMPTY,
    ActionError,
    CustomAction,
    Kind,
    ask_action,
    default_actions,
)
from grifo.core.prompts import INSTRUCTIONS, Prompt, fill_placeholders, placeholders_in, prompt_for
from grifo.core.request import MAX_CLIPBOARD, Request

AI_KEYS = [a.key for a in default_actions(["English", "Spanish"]) if a.key.startswith("ai_")]


def test_translate_prompt():
    p = prompt_for(Request("ai_translate:English", "hi"))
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
    p = prompt_for(Request(key, "text"))
    assert p is not None
    assert expected in p.user
    assert '"""\ntext\n"""' in p.user


@pytest.mark.parametrize("key", [k for k in AI_KEYS if k != "ai_translate_all"])
def test_every_single_call_ai_action_has_a_prompt(key):
    assert prompt_for(Request(key, "x")) is not None


@pytest.mark.parametrize("key", ["uppercase", "web_search", "ai_translate_all", "xyz"])
def test_non_prompt_keys_return_none(key):
    assert prompt_for(Request(key, "hi")) is None


def test_empty_language_returns_none():
    assert prompt_for(Request("ai_translate:", "hi")) is None


def test_text_is_kept_verbatim():
    text = '  line 1\n"quotes"\n'
    assert prompt_for(Request("ai_fix", text)).user.endswith(f'\n"""\n{text}\n"""')


def test_custom_prompt_uses_its_instruction_and_the_shared_instructions():
    from grifo.core.actions import CustomAction

    c = CustomAction("custom:ab12cd34", "Bullets", "", "Turn the text below into a bulleted list")
    p = prompt_for(Request(c.id, "hi"), {c.id: c})
    assert p == Prompt(INSTRUCTIONS, 'Turn the text below into a bulleted list\n"""\nhi\n"""')


def test_unknown_custom_key_has_no_prompt():
    assert prompt_for(Request("custom:missing", "hi"), {}) is None
    assert prompt_for(Request("custom:x", "hi")) is None


def custom(instructions):
    c = CustomAction("custom:ab12cd34", "Reply", "", instructions)
    return c, {c.id: c}


def test_fill_placeholders_replaces_clipboard():
    assert (
        fill_placeholders("Reply covering: {clipboard}", {"clipboard": "Monday"})
        == "Reply covering: Monday"
    )


def test_fill_placeholders_leaves_other_braces_untouched():
    text = 'Return {"name": 1} and {date}'
    assert fill_placeholders(text, {"clipboard": "x"}) == text


def test_fill_placeholders_keeps_placeholders_without_a_value():
    assert fill_placeholders("a {ask} b", {"clipboard": "x"}) == "a {ask} b"


def test_fill_placeholders_does_not_rescan_values():
    assert fill_placeholders("{clipboard} {ask}", {"clipboard": "{ask}", "ask": "B"}) == "{ask} B"


def test_placeholders_in():
    assert placeholders_in("Rewrite this {ask} using {clipboard}") == {"ask", "clipboard"}
    assert placeholders_in("No {placeholders} here") == set()


def test_custom_prompt_fills_clipboard_and_ask():
    c, actions = custom("Rewrite this {ask} covering {clipboard}")
    p = prompt_for(Request(c.id, "msg", clipboard="Monday", ask="shorter"), actions)
    assert p.user == 'Rewrite this shorter covering Monday\n"""\nmsg\n"""'


def test_bug_selection_placeholder_is_not_expanded():
    c, actions = custom("Turn into a list")
    p = prompt_for(Request(c.id, "hi {clipboard}", clipboard="SECRET"), actions)
    assert p.user == 'Turn into a list\n"""\nhi {clipboard}\n"""'
    assert "SECRET" not in p.user


@pytest.mark.parametrize("clipboard", [None, "", "  \n"])
def test_clipboard_placeholder_without_clipboard_text_fails(clipboard):
    c, actions = custom("Reply covering: {clipboard}")
    with pytest.raises(ActionError) as err:
        prompt_for(Request(c.id, "msg", clipboard=clipboard), actions)
    assert str(err.value) == CLIPBOARD_EMPTY


def test_no_clipboard_needed_when_not_used():
    c, actions = custom("Turn into a list")
    assert prompt_for(Request(c.id, "msg", clipboard=None), actions) is not None


def test_long_clipboard_is_cut():
    c, actions = custom("{clipboard}")
    p = prompt_for(Request(c.id, "msg", clipboard="x" * 30_000), actions)
    assert p.user == "x" * MAX_CLIPBOARD + '\n"""\nmsg\n"""'


def test_typed_instruction_prompt():
    p = prompt_for(Request(ASK_KEY, "Hello", typed="make it shout"))
    assert p == Prompt(INSTRUCTIONS, 'make it shout\n"""\nHello\n"""')


def test_typed_instruction_is_trimmed():
    p = prompt_for(Request(ASK_KEY, "Hello", typed="  make it shout \n"))
    assert p.user.startswith('make it shout\n"""')


@pytest.mark.parametrize("typed", ["", "   "])
def test_blank_typed_instruction_has_no_prompt(typed):
    assert prompt_for(Request(ASK_KEY, "Hello", typed=typed)) is None


def test_typed_instruction_fills_clipboard_but_not_ask():
    p = prompt_for(Request(ASK_KEY, "msg", clipboard="Monday", ask="x", typed="{ask} {clipboard}"))
    assert p.user.startswith('{ask} Monday\n"""')


def test_typed_instruction_with_clipboard_and_no_clipboard_text_fails():
    with pytest.raises(ActionError, match=CLIPBOARD_EMPTY):
        prompt_for(Request(ASK_KEY, "msg", clipboard=None, typed="reply covering {clipboard}"))


def test_ask_action():
    a = ask_action("make it shout")
    assert (a.key, a.name, a.kind, a.icon) == (ASK_KEY, "make it shout", Kind.AI, "sparkles")
    assert a.description == "Ask AI"
