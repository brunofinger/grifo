import json

import httpx
import pytest

from grifo.adapters.ai.compatible import (
    CompatibleProvider,
    build_body,
    endpoint,
    parse_response,
)
from grifo.core.actions import ActionError
from grifo.core.ports import Provider
from grifo.core.prompts import Prompt

PROMPT = Prompt(instructions="sistema", user="usuário")


def ok_body(content: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


class Recorder:
    """Transporte falso que guarda as requisições e responde o que o teste mandar."""

    def __init__(self, response=None, exc: Exception | None = None):
        self.requests: list[httpx.Request] = []
        self.response = response or httpx.Response(200, json=ok_body("ok"))
        self.exc = exc

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.exc:
            raise self.exc
        return self.response


def make(recorder: Recorder, *, base_url="https://api.openai.com/v1", model="m", key="k"):
    client = httpx.Client(transport=httpx.MockTransport(recorder))
    return CompatibleProvider(base_url=base_url, model=model, api_key=lambda: key, client=client)


def test_is_a_provider():
    assert isinstance(make(Recorder()), Provider)
    assert make(Recorder()).name == "API compatível"


@pytest.mark.parametrize(("base_url", "model"), [("https://x/v1", "  "), ("  ", "m"), ("", "")])
def test_check_ready_requires_base_url_and_model(base_url, model):
    with pytest.raises(ActionError) as exc:
        make(Recorder(), base_url=base_url, model=model).check_ready()
    assert exc.value.kind == "not_configured"
    assert str(exc.value) == "Configure a IA em Configurações"


def test_check_ready_accepts_empty_key():
    make(Recorder(), key="").check_ready()


def test_not_configured_makes_no_request():
    rec = Recorder()
    with pytest.raises(ActionError):
        make(rec, model="").complete(PROMPT)
    assert rec.requests == []


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("https://api.openai.com/v1/", "https://api.openai.com/v1/chat/completions"),
        ("https://api.openai.com/v1", "https://api.openai.com/v1/chat/completions"),
        ("http://x/v1/chat/completions", "http://x/v1/chat/completions"),
        ("  http://localhost:11434/v1  ", "http://localhost:11434/v1/chat/completions"),
    ],
)
def test_endpoint(base, expected):
    assert endpoint(base) == expected


def test_build_body():
    assert build_body("m", PROMPT) == {
        "model": "m",
        "messages": [
            {"role": "system", "content": "sistema"},
            {"role": "user", "content": "usuário"},
        ],
        "temperature": 0.2,
        "stream": False,
    }


def test_complete_sends_request_and_strips_answer():
    rec = Recorder(httpx.Response(200, json=ok_body("  Olá \n")))
    assert make(rec, base_url="https://x/v1/", model=" m ").complete(PROMPT) == "Olá"
    (req,) = rec.requests
    assert req.method == "POST"
    assert str(req.url) == "https://x/v1/chat/completions"
    assert req.headers["Authorization"] == "Bearer k"
    assert req.headers["Content-Type"] == "application/json"
    assert json.loads(req.content) == build_body("m", PROMPT)


def test_empty_key_sends_no_authorization():
    rec = Recorder()
    make(rec, key="").complete(PROMPT)
    assert "Authorization" not in rec.requests[0].headers


def test_key_is_read_on_each_call():
    rec = Recorder()
    keys = iter(["k1", "k2"])
    client = httpx.Client(transport=httpx.MockTransport(rec))
    p = CompatibleProvider("https://x/v1", "m", api_key=lambda: next(keys), client=client)
    p.complete(PROMPT)
    p.complete(PROMPT)
    assert [r.headers["Authorization"] for r in rec.requests] == ["Bearer k1", "Bearer k2"]


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (200, "{}", "A IA devolveu uma resposta vazia"),
        (200, json.dumps(ok_body("   ")), "A IA devolveu uma resposta vazia"),
        (200, json.dumps({"choices": []}), "A IA devolveu uma resposta vazia"),
        (
            200,
            json.dumps({"choices": [{"message": {"content": None}}]}),
            "A IA devolveu uma resposta vazia",
        ),
        (200, "x", "Resposta inválida da IA"),
        (200, "[1]", "A IA devolveu uma resposta vazia"),
        (
            401,
            json.dumps({"error": {"message": "bad key"}}),
            "A IA respondeu com erro 401: bad key",
        ),
        (500, json.dumps({"error": "caiu"}), "A IA respondeu com erro 500: caiu"),
        (502, "Bad Gateway", "A IA respondeu com erro 502: Bad Gateway"),
        (503, "a" * 300, "A IA respondeu com erro 503: " + "a" * 200),
        (404, "", "A IA respondeu com erro 404: sem detalhes"),
        (
            400,
            json.dumps({"error": {"message": 7}}),
            'A IA respondeu com erro 400: {"error": {"message": 7}}',
        ),
        (200, json.dumps({"choices": [{"message": "texto"}]}), "A IA devolveu uma resposta vazia"),
    ],
)
def test_parse_response(status, body, message):
    with pytest.raises(ActionError) as exc:
        parse_response(status, body)
    assert str(exc.value) == message
    assert exc.value.kind == "generic"


def test_parse_response_ok():
    assert parse_response(201, json.dumps(ok_body(" a "))) == "a"


def test_http_error_from_server_is_reported():
    rec = Recorder(httpx.Response(401, json={"error": {"message": "bad key"}}))
    with pytest.raises(ActionError, match="A IA respondeu com erro 401: bad key"):
        make(rec).complete(PROMPT)


def test_timeout():
    rec = Recorder(exc=httpx.ReadTimeout("lento"))
    with pytest.raises(ActionError, match="^A IA não respondeu em 30 s$"):
        make(rec).complete(PROMPT)


def test_connection_error():
    rec = Recorder(exc=httpx.ConnectError("recusada"))
    with pytest.raises(ActionError, match="^Não foi possível conectar à IA: recusada$"):
        make(rec).complete(PROMPT)


def test_error_messages_never_contain_the_key():
    rec = Recorder(exc=httpx.ConnectError("recusada"))
    with pytest.raises(ActionError) as exc:
        make(rec, key="sk-SEGREDO").complete(PROMPT)
    assert "SEGREDO" not in str(exc.value)


def test_test_connection():
    rec = Recorder(httpx.Response(200, json=ok_body("OK")))
    assert make(rec).test_connection() == "Conexão OK"
    sent = json.loads(rec.requests[0].content)
    assert sent["messages"][-1]["content"] == "Responda apenas: OK"


def test_without_client_creates_and_closes_one(monkeypatch):
    rec = Recorder()
    created = []

    class FakeClient(httpx.Client):
        def __init__(self, **kwargs):
            super().__init__(transport=httpx.MockTransport(rec), **kwargs)
            created.append(self)

    monkeypatch.setattr("grifo.adapters.ai.compatible.httpx.Client", FakeClient)
    p = CompatibleProvider("https://x/v1", "m", api_key=lambda: "k")
    assert p.complete(PROMPT) == "ok"
    assert len(created) == 1 and created[0].is_closed
