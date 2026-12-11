import threading
import time

import pytest

from grifo.core.actions import (
    ASK_KEY,
    CLIPBOARD_EMPTY,
    ActionError,
    CustomAction,
    LabeledText,
    MultiResult,
    OpenUrlResult,
    TextResult,
)
from grifo.core.executor import execute
from grifo.core.prompts import Prompt
from grifo.core.request import CallOptions, Request

LANGS = ["English", "Spanish", "Portuguese (Brazil)"]


class FakeProvider:
    """Fake provider: answers by language/action and records the calls."""

    name = "Fake"

    def __init__(self, answer=None, errors=None, ready_error=None, delay=0.0):
        self.answer = answer or (lambda prompt: "answer")
        self.errors = errors or {}  # prompt fragment -> exception
        self.ready_error = ready_error
        self.delay = delay
        self.prompts: list[Prompt] = []
        self.options: list[CallOptions | None] = []
        self.ready_calls = 0
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0

    def check_ready(self):
        self.ready_calls += 1
        if self.ready_error:
            raise self.ready_error

    def complete(self, prompt: Prompt, options: CallOptions | None = None) -> str:
        with self.lock:
            self.prompts.append(prompt)
            self.options.append(options)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            time.sleep(self.delay)
            for fragment, exc in self.errors.items():
                if fragment in prompt.user:
                    raise exc
            return self.answer(prompt)
        finally:
            with self.lock:
                self.active -= 1

    def test_connection(self):
        return "Connection OK"


def translate_answer(prompt: Prompt) -> str:
    for lang, word in [("English", "Hi"), ("Spanish", "Hola"), ("Portuguese (Brazil)", "Oi")]:
        if f"into {lang}." in prompt.user:
            return word
    return "?"


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_empty_text(text):
    provider = FakeProvider()
    with pytest.raises(ActionError, match="^No text selected$"):
        execute(Request("ai_fix", text), LANGS, provider)
    assert provider.prompts == []


def test_unknown_key():
    with pytest.raises(ActionError, match="^Unknown action: xyz$"):
        execute(Request("xyz", "hi"), LANGS, FakeProvider())


def test_translate_with_empty_language_is_unknown():
    with pytest.raises(ActionError, match="Unknown action"):
        execute(Request("ai_translate:", "hi"), LANGS, FakeProvider())


def test_ai_action_returns_text():
    provider = FakeProvider(answer=lambda p: "fixed text")
    assert execute(Request("ai_fix", "wrong text"), LANGS, provider) == TextResult("fixed text")
    (prompt,) = provider.prompts
    assert "Fix the spelling" in prompt.user and "wrong text" in prompt.user
    assert provider.ready_calls == 1


def test_check_ready_failure_happens_before_any_call():
    err = ActionError("Set up the AI in Settings", kind="not_configured")
    provider = FakeProvider(ready_error=err)
    with pytest.raises(ActionError) as exc:
        execute(Request("ai_fix", "hi"), LANGS, provider)
    assert exc.value is err
    assert provider.prompts == []


def test_check_ready_failure_for_translate_all():
    provider = FakeProvider(ready_error=ActionError("Sign in", kind="sign_in"))
    with pytest.raises(ActionError, match="Sign in"):
        execute(Request("ai_translate_all", "hi"), LANGS, provider)
    assert provider.prompts == []


def test_provider_error_propagates():
    provider = FakeProvider(errors={"Fix the spelling": ActionError("went down")})
    with pytest.raises(ActionError, match="went down"):
        execute(Request("ai_fix", "hi"), LANGS, provider)


def test_translate_all_returns_items_in_language_order():
    provider = FakeProvider(answer=translate_answer, delay=0.05)
    result = execute(Request("ai_translate_all", "hello"), LANGS, provider)
    assert result == MultiResult(
        [
            LabeledText("English", "Hi"),
            LabeledText("Spanish", "Hola"),
            LabeledText("Portuguese (Brazil)", "Oi"),
        ]
    )
    assert len(provider.prompts) == 3
    assert provider.ready_calls == 1


def test_translate_all_runs_in_parallel():
    provider = FakeProvider(answer=translate_answer, delay=0.1)
    execute(Request("ai_translate_all", "hello"), LANGS, provider)
    assert provider.max_active >= 2


def test_translate_all_limits_parallel_calls_to_four():
    langs = [f"Language {i}" for i in range(8)]
    provider = FakeProvider(delay=0.05)
    execute(Request("ai_translate_all", "hello"), langs, provider)
    assert provider.max_active <= 4


def test_translate_all_one_failure_only_affects_that_item():
    provider = FakeProvider(
        answer=translate_answer,
        errors={"into Spanish.": ActionError("The AI returned error 500: x")},
    )
    result = execute(Request("ai_translate_all", "hello"), LANGS, provider)
    assert [i.value for i in result.items] == ["Hi", "Error: The AI returned error 500: x", "Oi"]


def test_translate_all_unexpected_exception_becomes_item_error():
    provider = FakeProvider(answer=translate_answer, errors={"into English.": RuntimeError("bug")})
    result = execute(Request("ai_translate_all", "hello"), LANGS, provider)
    assert result.items[0].value == "Error: unexpected failure"
    assert result.items[1].value == "Hola"


@pytest.mark.parametrize("kind", ["usage_limit", "sign_in"])
def test_translate_all_all_failing_with_actionable_kind_raises(kind):
    err = ActionError("Limit", kind=kind)
    provider = FakeProvider(errors={"Translate the text": err})
    with pytest.raises(ActionError) as exc:
        execute(Request("ai_translate_all", "hello"), LANGS, provider)
    assert exc.value.kind == kind


def test_translate_all_all_failing_with_generic_errors_returns_items():
    provider = FakeProvider(errors={"Translate the text": ActionError("went down")})
    result = execute(Request("ai_translate_all", "hello"), LANGS, provider)
    assert [i.value for i in result.items] == ["Error: went down"] * 3


def test_translate_all_mixed_kinds_returns_items():
    provider = FakeProvider(
        errors={
            "into English.": ActionError("Limit", kind="usage_limit"),
            "into Spanish.": ActionError("went down"),
            "into Portuguese": ActionError("Limit", kind="usage_limit"),
        }
    )
    result = execute(Request("ai_translate_all", "hello"), LANGS, provider)
    assert [i.value for i in result.items] == ["Error: Limit", "Error: went down", "Error: Limit"]


def test_translate_all_without_languages():
    provider = FakeProvider()
    with pytest.raises(ActionError) as exc:
        execute(Request("ai_translate_all", "hello"), [], provider)
    assert exc.value.kind == "not_configured"
    assert provider.prompts == []


def test_local_action_does_not_call_provider():
    provider = FakeProvider(ready_error=ActionError("should not be called"))
    assert execute(Request("uppercase", "ação"), LANGS, provider) == TextResult("AÇÃO")
    assert provider.ready_calls == 0


def test_a_link_action_opens_its_link_with_the_text_without_the_ai():
    provider = FakeProvider(ready_error=ActionError("should not be called"))
    link = CustomAction("custom:yt", "YouTube", "", "", "player-play", "https://y.com/?q={text}")
    result = execute(Request(link.id, "cat videos"), LANGS, provider, {link.id: link})
    assert result == OpenUrlResult("https://y.com/?q=cat%20videos")
    assert provider.ready_calls == 0


def test_local_action_works_without_provider():
    assert execute(Request("lowercase", "AÇÃO"), LANGS, None) == TextResult("ação")


def test_ai_action_without_provider():
    with pytest.raises(ActionError) as exc:
        execute(Request("ai_fix", "hi"), LANGS, None)
    assert exc.value.kind == "not_configured"


def test_translate_all_blank_language_becomes_item_error():
    provider = FakeProvider(answer=translate_answer)
    result = execute(Request("ai_translate_all", "hello"), ["English", "  "], provider)
    assert [i.value for i in result.items] == ["Hi", "Error: invalid language"]
    assert len(provider.prompts) == 1


def test_custom_action_calls_the_provider_with_its_instruction():
    from grifo.core.actions import CustomAction

    c = CustomAction("custom:ab12cd34", "Bullets", "", "Turn the text below into a list")
    provider = FakeProvider(answer=lambda prompt: "- hi")
    assert execute(Request(c.id, "hi"), [], provider, custom={c.id: c}) == TextResult("- hi")
    assert len(provider.prompts) == 1
    assert provider.prompts[0].user.startswith("Turn the text below into a list")


def test_unknown_custom_action():
    with pytest.raises(ActionError, match="Unknown action: custom:missing"):
        execute(Request("custom:missing", "hi"), [], FakeProvider(), custom={})


def test_options_are_passed_to_the_provider():
    provider = FakeProvider()
    execute(Request("ai_fix", "hi"), [], provider, options=CallOptions("m", "low"))
    assert provider.options == [CallOptions("m", "low")]


def test_no_options_passes_none():
    provider = FakeProvider()
    execute(Request("ai_fix", "hi"), [], provider)
    assert provider.options == [None]


def test_options_mapping_is_looked_up_by_key():
    provider = FakeProvider()
    opts = {"ai_fix": CallOptions("fast", "low"), "ai_improve": CallOptions("big", "high")}
    execute(Request("ai_improve", "hi"), [], provider, options=opts)
    execute(Request("ai_summarize", "hi"), [], provider, options=opts)
    assert provider.options == [CallOptions("big", "high"), None]


def test_translate_all_uses_its_options_for_every_call():
    provider = FakeProvider(answer=translate_answer)
    opts = {"ai_translate_all": CallOptions("m", "medium"), "ai_fix": CallOptions("x")}
    execute(Request("ai_translate_all", "hello"), LANGS, provider, options=opts)
    assert provider.options == [CallOptions("m", "medium")] * len(LANGS)


def test_typed_instruction_runs_through_the_provider():
    provider = FakeProvider(answer=lambda p: "HELLO")
    result = execute(Request(ASK_KEY, "Hello", typed="make it shout"), [], provider)
    assert result == TextResult("HELLO")
    assert provider.prompts[0].user.startswith("make it shout\n")


def test_clipboard_error_does_not_call_the_provider():
    c = CustomAction("custom:ab12cd34", "Reply", "", "Reply covering {clipboard}")
    provider = FakeProvider()
    with pytest.raises(ActionError, match=CLIPBOARD_EMPTY):
        execute(Request(c.id, "msg"), [], provider, custom={c.id: c})
    assert provider.prompts == []
