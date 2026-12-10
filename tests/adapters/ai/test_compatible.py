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

PROMPT = Prompt(instructions="system", user="user")


def ok_body(content: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


class Recorder:
    """Fake transport that records requests and replies with whatever the test says."""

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
    assert make(Recorder()).name == "Compatible API"


@pytest.mark.parametrize(("base_url", "model"), [("https://x/v1", "  "), ("  ", "m"), ("", "")])
def test_check_ready_requires_base_url_and_model(base_url, model):
    with pytest.raises(ActionError) as exc:
        make(Recorder(), base_url=base_url, model=model).check_ready()
    assert exc.value.kind == "not_configured"
    assert str(exc.value) == "Set up the AI in Settings"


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
            {"role": "system", "content": "system"},
            {"role": "user", "content": "user"},
        ],
        "temperature": 0.2,
        "stream": False,
    }


def test_complete_sends_request_and_strips_answer():
    rec = Recorder(httpx.Response(200, json=ok_body("  Hello \n")))
    assert make(rec, base_url="https://x/v1/", model=" m ").complete(PROMPT) == "Hello"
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
        (200, "{}", "The AI returned an empty response"),
        (200, json.dumps(ok_body("   ")), "The AI returned an empty response"),
        (200, json.dumps({"choices": []}), "The AI returned an empty response"),
        (
            200,
            json.dumps({"choices": [{"message": {"content": None}}]}),
            "The AI returned an empty response",
        ),
        (200, "x", "Invalid response from the AI"),
        (200, "[1]", "The AI returned an empty response"),
        (
            401,
            json.dumps({"error": {"message": "bad key"}}),
            "The AI returned error 401: bad key",
        ),
        (500, json.dumps({"error": "down"}), "The AI returned error 500: down"),
        (502, "Bad Gateway", "The AI returned error 502: Bad Gateway"),
        (503, "a" * 300, "The AI returned error 503: " + "a" * 200),
        (404, "", "The AI returned error 404: no details"),
        (
            400,
            json.dumps({"error": {"message": 7}}),
            'The AI returned error 400: {"error": {"message": 7}}',
        ),
        (200, json.dumps({"choices": [{"message": "text"}]}), "The AI returned an empty response"),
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
    with pytest.raises(ActionError, match="The AI returned error 401: bad key"):
        make(rec).complete(PROMPT)


def test_timeout():
    rec = Recorder(exc=httpx.ReadTimeout("slow"))
    with pytest.raises(ActionError, match="^The AI did not respond within 30 s$"):
        make(rec).complete(PROMPT)


def test_connection_error():
    rec = Recorder(exc=httpx.ConnectError("refused"))
    with pytest.raises(ActionError, match="^Could not connect to the AI: refused$"):
        make(rec).complete(PROMPT)


def test_error_messages_never_contain_the_key():
    rec = Recorder(exc=httpx.ConnectError("refused"))
    with pytest.raises(ActionError) as exc:
        make(rec, key="sk-SECRET").complete(PROMPT)
    assert "SECRET" not in str(exc.value)


def test_test_connection():
    rec = Recorder(httpx.Response(200, json=ok_body("OK")))
    assert make(rec).test_connection() == "Connection OK"
    sent = json.loads(rec.requests[0].content)
    assert sent["messages"][-1]["content"] == "Reply only: OK"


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


# --- model and reasoning effort (ask-faster T3) -----------------------------------------

from grifo.adapters.ai import compatible  # noqa: E402
from grifo.core.request import CallOptions  # noqa: E402


class Queue:
    """Fake transport that answers from a list of responses, in order."""

    def __init__(self, *responses: httpx.Response):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0)

    def bodies(self):
        return [json.loads(r.content) for r in self.requests]


def make_effort(transport, *, send_effort=True, model="m", client=True):
    http = httpx.Client(transport=httpx.MockTransport(transport)) if client else None
    return CompatibleProvider(
        base_url="https://x/v1",
        model=model,
        api_key=lambda: "k",
        client=http,
        send_effort=send_effort,
    )


def rejected(param="reasoning_effort", message="Unrecognized request argument"):
    return httpx.Response(400, json={"error": {"message": message, "param": param}})


def test_body_effort():
    assert "reasoning_effort" not in build_body("m", PROMPT)
    assert build_body("m", PROMPT, "high")["reasoning_effort"] == "high"


def test_options_model_and_effort_are_sent():
    q = Queue(httpx.Response(200, json=ok_body("ok")))
    assert make_effort(q).complete(PROMPT, CallOptions("qwen", "low")) == "ok"
    assert q.bodies() == [build_body("qwen", PROMPT, "low")]


def test_effort_is_not_sent_without_send_effort():
    q = Queue(httpx.Response(200, json=ok_body("ok")))
    make_effort(q, send_effort=False).complete(PROMPT, CallOptions("qwen", "high"))
    assert q.bodies() == [build_body("qwen", PROMPT)]


def test_no_options_use_the_configured_model_without_effort():
    q = Queue(httpx.Response(200, json=ok_body("ok")))
    make_effort(q).complete(PROMPT)
    assert q.bodies() == [build_body("m", PROMPT)]


def test_bug_compatible_effort_rejected_retries_without_it():
    q = Queue(
        rejected(), httpx.Response(200, json=ok_body("ok")), httpx.Response(200, json=ok_body("b"))
    )
    provider = make_effort(q)
    assert provider.complete(PROMPT, CallOptions(None, "low")) == "ok"
    assert provider.complete(PROMPT, CallOptions(None, "low")) == "b"
    assert [("reasoning_effort" in b) for b in q.bodies()] == [True, False, False]


def test_effort_retry_without_a_shared_client(monkeypatch):
    q = Queue(rejected(), httpx.Response(200, json=ok_body("ok")))
    real = httpx.Client
    monkeypatch.setattr(compatible.httpx, "Client", lambda: real(transport=httpx.MockTransport(q)))
    assert make_effort(None, client=False).complete(PROMPT, CallOptions(None, "low")) == "ok"
    assert len(q.requests) == 2


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(400, json={"error": "reasoning_effort is not supported"}),
        httpx.Response(400, text="unknown field reasoning_effort"),
        httpx.Response(
            400, json={"error": {"code": "x", "message": "", "param": "reasoning_effort"}}
        ),
    ],
)
def test_effort_rejection_shapes(response):
    q = Queue(response, httpx.Response(200, json=ok_body("ok")))
    assert make_effort(q).complete(PROMPT, CallOptions(None, "low")) == "ok"


def test_other_400_is_not_retried_by_compatible():
    q = Queue(httpx.Response(400, json={"error": {"message": "model not found", "param": "model"}}))
    with pytest.raises(ActionError, match="error 400: model not found"):
        make_effort(q).complete(PROMPT, CallOptions(None, "low"))
    assert len(q.requests) == 1


def test_500_is_not_an_effort_rejection():
    q = Queue(httpx.Response(500, json={"error": {"message": "reasoning crashed"}}))
    with pytest.raises(ActionError, match="error 500"):
        make_effort(q).complete(PROMPT, CallOptions(None, "low"))
    assert len(q.requests) == 1


def test_compatible_reset_effort_memory():
    q = Queue(
        rejected(), httpx.Response(200, json=ok_body("ok")), httpx.Response(200, json=ok_body("ok"))
    )
    provider = make_effort(q)
    provider.complete(PROMPT, CallOptions(None, "low"))
    compatible.reset_effort_memory()
    provider.complete(PROMPT, CallOptions(None, "low"))
    assert "reasoning_effort" in q.bodies()[-1]


def test_bug_the_log_names_the_compatible_model_but_never_the_text(caplog):
    caplog.set_level("INFO")
    q = Queue(httpx.Response(200, json=ok_body("ANSWER")))
    make_effort(q).complete(Prompt("INSTRUCTIONS", "SELECTED"), CallOptions("llama-fast"))
    assert "Asking the compatible API, model llama-fast" in caplog.text
    for text in ("INSTRUCTIONS", "SELECTED", "ANSWER"):
        assert text not in caplog.text
