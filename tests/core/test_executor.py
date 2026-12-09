import threading
import time

import pytest

from grifo.core.actions import ActionError, LabeledText, MultiResult, OpenUrlResult, TextResult
from grifo.core.executor import execute
from grifo.core.prompts import Prompt

LANGS = ["Inglês", "Espanhol", "Português (Brasil)"]


class FakeProvider:
    """Provedor falso: responde por idioma/ação e registra as chamadas."""

    name = "Falso"

    def __init__(self, answer=None, errors=None, ready_error=None, delay=0.0):
        self.answer = answer or (lambda prompt: "resposta")
        self.errors = errors or {}  # trecho do prompt -> exceção
        self.ready_error = ready_error
        self.delay = delay
        self.prompts: list[Prompt] = []
        self.ready_calls = 0
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0

    def check_ready(self):
        self.ready_calls += 1
        if self.ready_error:
            raise self.ready_error

    def complete(self, prompt: Prompt) -> str:
        with self.lock:
            self.prompts.append(prompt)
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
        return "Conexão OK"


def translate_answer(prompt: Prompt) -> str:
    for lang, word in [("Inglês", "Hi"), ("Espanhol", "Hola"), ("Português (Brasil)", "Oi")]:
        if f"para {lang}." in prompt.user:
            return word
    return "?"


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_empty_text(text):
    provider = FakeProvider()
    with pytest.raises(ActionError, match="^Nenhum texto selecionado$"):
        execute("ai_fix", text, LANGS, provider)
    assert provider.prompts == []


def test_unknown_key():
    with pytest.raises(ActionError, match="^Ação desconhecida: xyz$"):
        execute("xyz", "oi", LANGS, FakeProvider())


def test_translate_with_empty_language_is_unknown():
    with pytest.raises(ActionError, match="Ação desconhecida"):
        execute("ai_translate:", "oi", LANGS, FakeProvider())


def test_ai_action_returns_text():
    provider = FakeProvider(answer=lambda p: "texto certo")
    assert execute("ai_fix", "texto errado", LANGS, provider) == TextResult("texto certo")
    (prompt,) = provider.prompts
    assert "Corrija ortografia" in prompt.user and "texto errado" in prompt.user
    assert provider.ready_calls == 1


def test_check_ready_failure_happens_before_any_call():
    err = ActionError("Configure a IA em Configurações", kind="not_configured")
    provider = FakeProvider(ready_error=err)
    with pytest.raises(ActionError) as exc:
        execute("ai_fix", "oi", LANGS, provider)
    assert exc.value is err
    assert provider.prompts == []


def test_check_ready_failure_for_translate_all():
    provider = FakeProvider(ready_error=ActionError("Entre", kind="sign_in"))
    with pytest.raises(ActionError, match="Entre"):
        execute("ai_translate_all", "oi", LANGS, provider)
    assert provider.prompts == []


def test_provider_error_propagates():
    provider = FakeProvider(errors={"Corrija": ActionError("caiu")})
    with pytest.raises(ActionError, match="caiu"):
        execute("ai_fix", "oi", LANGS, provider)


def test_translate_all_returns_items_in_language_order():
    provider = FakeProvider(answer=translate_answer, delay=0.05)
    result = execute("ai_translate_all", "olá", LANGS, provider)
    assert result == MultiResult(
        [
            LabeledText("Inglês", "Hi"),
            LabeledText("Espanhol", "Hola"),
            LabeledText("Português (Brasil)", "Oi"),
        ]
    )
    assert len(provider.prompts) == 3
    assert provider.ready_calls == 1


def test_translate_all_runs_in_parallel():
    provider = FakeProvider(answer=translate_answer, delay=0.1)
    execute("ai_translate_all", "olá", LANGS, provider)
    assert provider.max_active >= 2


def test_translate_all_limits_parallel_calls_to_four():
    langs = [f"Idioma {i}" for i in range(8)]
    provider = FakeProvider(delay=0.05)
    execute("ai_translate_all", "olá", langs, provider)
    assert provider.max_active <= 4


def test_translate_all_one_failure_only_affects_that_item():
    provider = FakeProvider(
        answer=translate_answer,
        errors={"para Espanhol.": ActionError("A IA respondeu com erro 500: x")},
    )
    result = execute("ai_translate_all", "olá", LANGS, provider)
    assert [i.value for i in result.items] == ["Hi", "Erro: A IA respondeu com erro 500: x", "Oi"]


def test_translate_all_unexpected_exception_becomes_item_error():
    provider = FakeProvider(answer=translate_answer, errors={"para Inglês.": RuntimeError("bug")})
    result = execute("ai_translate_all", "olá", LANGS, provider)
    assert result.items[0].value == "Erro: falha inesperada"
    assert result.items[1].value == "Hola"


@pytest.mark.parametrize("kind", ["usage_limit", "sign_in"])
def test_translate_all_all_failing_with_actionable_kind_raises(kind):
    err = ActionError("Limite", kind=kind)
    provider = FakeProvider(errors={"Traduza": err})
    with pytest.raises(ActionError) as exc:
        execute("ai_translate_all", "olá", LANGS, provider)
    assert exc.value.kind == kind


def test_translate_all_all_failing_with_generic_errors_returns_items():
    provider = FakeProvider(errors={"Traduza": ActionError("caiu")})
    result = execute("ai_translate_all", "olá", LANGS, provider)
    assert [i.value for i in result.items] == ["Erro: caiu"] * 3


def test_translate_all_mixed_kinds_returns_items():
    provider = FakeProvider(
        errors={
            "para Inglês.": ActionError("Limite", kind="usage_limit"),
            "para Espanhol.": ActionError("caiu"),
            "para Português": ActionError("Limite", kind="usage_limit"),
        }
    )
    result = execute("ai_translate_all", "olá", LANGS, provider)
    assert [i.value for i in result.items] == ["Erro: Limite", "Erro: caiu", "Erro: Limite"]


def test_translate_all_without_languages():
    provider = FakeProvider()
    with pytest.raises(ActionError) as exc:
        execute("ai_translate_all", "olá", [], provider)
    assert exc.value.kind == "not_configured"
    assert provider.prompts == []


def test_local_action_does_not_call_provider():
    provider = FakeProvider(ready_error=ActionError("não devia chamar"))
    assert execute("uppercase", "ação", LANGS, provider) == TextResult("AÇÃO")
    assert isinstance(execute("web_search", "x", LANGS, provider), OpenUrlResult)
    assert provider.ready_calls == 0


def test_local_action_works_without_provider():
    assert execute("lowercase", "AÇÃO", LANGS, None) == TextResult("ação")


def test_ai_action_without_provider():
    with pytest.raises(ActionError) as exc:
        execute("ai_fix", "oi", LANGS, None)
    assert exc.value.kind == "not_configured"


def test_translate_all_blank_language_becomes_item_error():
    provider = FakeProvider(answer=translate_answer)
    result = execute("ai_translate_all", "olá", ["Inglês", "  "], provider)
    assert [i.value for i in result.items] == ["Hi", "Erro: idioma inválido"]
    assert len(provider.prompts) == 1
