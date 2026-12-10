import json

import httpx
import pytest

from grifo.adapters.ai import chatgpt
from grifo.adapters.ai.chatgpt import (
    ChatGPTProvider,
    build_body,
    iter_events,
    read_stream,
)
from grifo.adapters.ai.chatgpt_auth import TOKEN_URL, Session
from grifo.adapters.ai.compatible import CompatibleProvider
from grifo.adapters.ai.factory import get_provider
from grifo.adapters.storage.config import Settings
from grifo.adapters.storage.vault import ChatGPTTokens, PlainCipher, SecretStore
from grifo.core.actions import ActionError
from grifo.core.ports import Provider
from grifo.core.prompts import Prompt

NOW = 1_800_000_000.0
PROMPT = Prompt(instructions="instr", user="text")


def sse(*events: dict, done: bool = False) -> str:
    chunks = [f"event: {e.get('type', 'x')}\ndata: {json.dumps(e)}\n\n" for e in events]
    if done:
        chunks.append("data: [DONE]\n\n")
    return "".join(chunks)


def deltas(*parts: str, completed: bool = True) -> str:
    events = [{"type": "response.created"}]
    events += [{"type": "response.output_text.delta", "delta": p} for p in parts]
    if completed:
        events.append({"type": "response.completed", "response": {"status": "completed"}})
    return sse(*events)


def failed(code: str, message: str = "m") -> str:
    return sse(
        {"type": "response.failed", "response": {"error": {"code": code, "message": message}}}
    )


def tokens(**overrides) -> ChatGPTTokens:
    values = {
        "client_id": "oaiapp_1",
        "access_token": "acc-1",
        "refresh_token": "ref-1",
        "id_token": "id",
        "expires_at": NOW + 3600,
        "scope": "s",
    }
    values.update(overrides)
    return ChatGPTTokens(**values)


class FakeApi:
    """Fake API: answers /v1/responses from the response queue and refreshes tokens."""

    def __init__(self, *responses: httpx.Response):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []
        self.models_response = httpx.Response(200, json={"models": []})
        self.refresh_response = httpx.Response(
            200, json={"access_token": "acc-2", "refresh_token": "ref-2", "expires_in": 3600}
        )

    def calls(self, url: str) -> list[httpx.Request]:
        return [r for r in self.requests if str(r.url) == url]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == TOKEN_URL:
            return self.refresh_response
        if url == chatgpt.MODELS_URL:
            return self.models_response
        if url == chatgpt.RESPONSES_URL:
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response
        return httpx.Response(404)


def ok(text: str) -> httpx.Response:
    return httpx.Response(200, text=text, headers={"Content-Type": "text/event-stream"})


@pytest.fixture
def store(tmp_path):
    s = SecretStore(tmp_path / "vault.bin", PlainCipher())
    s.set_chatgpt(tokens())
    return s


def make(api: FakeApi, store: SecretStore, model: str = "gpt-x", now=lambda: NOW):
    client = httpx.Client(transport=httpx.MockTransport(api))
    sleeps: list[float] = []
    provider = ChatGPTProvider(
        model=model, session=Session(store, client, now=now), client=client, sleep=sleeps.append
    )
    return provider, sleeps


# --- readiness ------------------------------------------------------------------------


def test_is_a_provider(store):
    provider, _ = make(FakeApi(), store)
    assert isinstance(provider, Provider)
    assert provider.name == "ChatGPT"


def test_without_login(tmp_path):
    empty = SecretStore(tmp_path / "v.bin", PlainCipher())
    api = FakeApi()
    provider, _ = make(api, empty)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "sign_in"
    assert str(exc.value) == "Sign in with ChatGPT in Settings"
    assert api.requests == []


def test_without_model(store):
    api = FakeApi()
    provider, _ = make(api, store, model="  ")
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "not_configured"
    assert str(exc.value) == "Choose a ChatGPT model in Settings"
    assert api.requests == []


# --- request and stream ---------------------------------------------------------------


def test_body_follows_plan_usage_rules():
    body = build_body("gpt-x", PROMPT)
    assert body == {
        "model": "gpt-x",
        "instructions": "instr",
        "input": [{"role": "user", "content": "text"}],
        "store": False,
        "stream": True,
    }
    for forbidden in ("temperature", "max_output_tokens", "metadata", "user", "top_p"):
        assert forbidden not in body
    assert all(m["role"] != "system" for m in body["input"])


def test_complete_joins_deltas(store):
    api = FakeApi(ok(deltas("Hello", ", world ")))
    provider, _ = make(api, store)
    assert provider.complete(PROMPT) == "Hello, world"
    (req,) = api.calls(chatgpt.RESPONSES_URL)
    assert req.headers["Authorization"] == "Bearer acc-1"
    assert json.loads(req.content) == build_body("gpt-x", PROMPT)


def test_stream_without_completed_is_an_error():
    with pytest.raises(ActionError, match="interrupted"):
        read_stream(iter(deltas("middle", completed=False).splitlines()))


def test_completed_without_text_is_empty():
    with pytest.raises(ActionError, match="^The AI returned an empty response$"):
        read_stream(iter(deltas("  ").splitlines()))


def test_incomplete_event():
    text = sse(
        {
            "type": "response.incomplete",
            "response": {"incomplete_details": {"reason": "max_output_tokens"}},
        }
    )
    with pytest.raises(ActionError, match=r"incomplete \(max_output_tokens\)"):
        read_stream(iter(text.splitlines()))


def test_incomplete_event_without_details():
    with pytest.raises(ActionError, match=r"incomplete \(no reason given\)"):
        read_stream(iter(sse({"type": "response.incomplete"}).splitlines()))


def test_error_event():
    text = sse({"type": "error", "code": "server_error", "message": "down"})
    with pytest.raises(ActionError, match="^ChatGPT did not finish the response: down$"):
        read_stream(iter(text.splitlines()))


def test_failed_event_generic():
    with pytest.raises(ActionError, match="did not finish the response: broke"):
        read_stream(iter(failed("server_error", "broke").splitlines()))


def test_iter_events_ignores_noise():
    lines = [
        ": comment",
        "event: x",
        "data: not json",
        "",
        "data: [DONE]",
        "",
        "data: [1]",
        "",
        'data: {"type": "a"}',
    ]
    assert list(iter_events(iter(lines))) == [{"type": "a"}]


def test_iter_events_multiline_data():
    lines = ['data: {"type":', 'data: "b"}', ""]
    assert list(iter_events(iter(lines))) == [{"type": "b"}]


# --- plan errors -----------------------------------------------------------------------


def test_usage_limit_in_stream(store):
    provider, _ = make(FakeApi(ok(failed("subscription_sharing_usage_limit_exceeded"))), store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "usage_limit"
    assert str(exc.value) == "Your ChatGPT plan usage limit was reached"


def test_usage_limit_http_429(store):
    body = {"error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "x"}}
    provider, _ = make(FakeApi(httpx.Response(429, json=body)), store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "usage_limit"


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (
            403,
            {"error": {"code": "subscription_sharing_user_not_eligible"}},
            "Your ChatGPT account can't use its plan in Grifo",
        ),
        (
            400,
            {
                "error": {
                    "code": "subscription_sharing_unsupported_capability",
                    "param": "temperature",
                }
            },
            "Feature not supported by the plan: temperature",
        ),
        (
            400,
            {"error": {"code": "subscription_sharing_unsupported_capability"}},
            "Feature not supported by the plan: unknown",
        ),
        (403, {"detail": "region blocked"}, "ChatGPT refused the request: region blocked"),
        (500, {"error": {"message": "failed"}}, "ChatGPT returned error 500: failed"),
        (502, "Bad Gateway", "ChatGPT returned error 502: Bad Gateway"),
        (500, "", "ChatGPT returned error 500: no details"),
    ],
)
def test_http_errors(store, status, body, message):
    response = (
        httpx.Response(status, json=body)
        if isinstance(body, dict)
        else httpx.Response(status, text=body)
    )
    provider, _ = make(FakeApi(response), store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert str(exc.value) == message
    assert exc.value.kind == "generic"


def test_invalid_user_asks_to_sign_in(store):
    body = {"error": {"code": "subscription_sharing_invalid_user"}}
    provider, _ = make(FakeApi(httpx.Response(401, json=body)), store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "sign_in"


@pytest.mark.parametrize(
    "code", ["subscription_sharing_usage_unavailable", "subscription_sharing_user_unavailable"]
)
def test_unavailable_retries_once_then_succeeds(store, code):
    api = FakeApi(httpx.Response(503, json={"error": {"code": code}}), ok(deltas("ok")))
    provider, sleeps = make(api, store)
    assert provider.complete(PROMPT) == "ok"
    assert sleeps == [1.0]
    assert len(api.calls(chatgpt.RESPONSES_URL)) == 2


def test_unavailable_twice_gives_message(store):
    unavailable = {"error": {"code": "subscription_sharing_usage_unavailable"}}
    api = FakeApi(
        httpx.Response(503, json=unavailable), ok(failed("subscription_sharing_usage_unavailable"))
    )
    provider, sleeps = make(api, store)
    with pytest.raises(ActionError, match="unavailable right now"):
        provider.complete(PROMPT)
    assert sleeps == [1.0]


# --- tokens -----------------------------------------------------------------------------


def test_refreshes_before_call_when_near_expiry(store):
    store.set_chatgpt(tokens(expires_at=NOW + 60))
    api = FakeApi(ok(deltas("ok")))
    provider, _ = make(api, store)
    provider.complete(PROMPT)
    assert len(api.calls(TOKEN_URL)) == 1
    assert api.calls(chatgpt.RESPONSES_URL)[0].headers["Authorization"] == "Bearer acc-2"
    assert store.get_chatgpt().refresh_token == "ref-2"


def test_401_refreshes_and_retries(store):
    api = FakeApi(httpx.Response(401, json={"error": {"message": "expired"}}), ok(deltas("ok")))
    provider, _ = make(api, store)
    assert provider.complete(PROMPT) == "ok"
    auths = [r.headers["Authorization"] for r in api.calls(chatgpt.RESPONSES_URL)]
    assert auths == ["Bearer acc-1", "Bearer acc-2"]


def test_401_detail_also_retries(store):
    api = FakeApi(httpx.Response(401, json={"detail": "unauthorized"}), ok(deltas("ok")))
    provider, _ = make(api, store)
    assert provider.complete(PROMPT) == "ok"


def test_second_401_clears_tokens(store):
    api = FakeApi(httpx.Response(401, json={}), httpx.Response(401, json={}))
    provider, _ = make(api, store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "sign_in"
    assert "expired" in str(exc.value)
    assert store.get_chatgpt() is None


def test_expired_session_during_refresh(store):
    store.set_chatgpt(tokens(expires_at=NOW))
    api = FakeApi()
    api.refresh_response = httpx.Response(400, json={"error": "invalid_grant"})
    provider, _ = make(api, store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "sign_in"
    assert api.calls(chatgpt.RESPONSES_URL) == []


def test_temporary_refresh_failure(store):
    store.set_chatgpt(tokens(expires_at=NOW))
    api = FakeApi()
    api.refresh_response = httpx.Response(503)
    provider, _ = make(api, store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "generic"
    assert "renew" in str(exc.value)
    assert store.get_chatgpt() is not None


def test_tokens_disappear_between_check_and_call(store, monkeypatch):
    provider, _ = make(FakeApi(), store)
    monkeypatch.setattr(Session, "tokens", lambda self: None)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "sign_in"


# --- network ----------------------------------------------------------------------------


def test_timeout(store):
    provider, _ = make(FakeApi(httpx.ReadTimeout("slow")), store)
    with pytest.raises(ActionError, match="^ChatGPT did not respond within 60 s$"):
        provider.complete(PROMPT)


def test_connection_error(store):
    provider, _ = make(FakeApi(httpx.ConnectError("refused")), store)
    with pytest.raises(ActionError, match="^Could not connect to ChatGPT: refused$"):
        provider.complete(PROMPT)


def test_errors_never_contain_tokens(store):
    store.set_chatgpt(tokens(access_token="acc-SECRET"))
    provider, _ = make(FakeApi(httpx.ConnectError("refused")), store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert "SECRET" not in str(exc.value)


# --- models and connection test --------------------------------------------------------


def test_list_models_filters_visibility(store):
    api = FakeApi()
    api.models_response = httpx.Response(
        200,
        json={
            "models": [
                {"slug": "gpt-a", "display_name": "GPT A", "visibility": "list"},
                {"slug": "gpt-hidden", "display_name": "Hidden", "visibility": "hide"},
                {"slug": "gpt-b", "visibility": "list"},
                {"slug": "", "visibility": "list"},
                {"display_name": "no slug", "visibility": "list"},
                "junk",
            ]
        },
    )
    provider, _ = make(api, store)
    assert provider.list_models() == [("gpt-a", "GPT A"), ("gpt-b", "gpt-b")]
    (req,) = api.calls(chatgpt.MODELS_URL)
    assert req.headers["Authorization"] == "Bearer acc-1"


def test_list_models_without_login(tmp_path):
    provider, _ = make(FakeApi(), SecretStore(tmp_path / "v.bin", PlainCipher()))
    with pytest.raises(ActionError) as exc:
        provider.list_models()
    assert exc.value.kind == "sign_in"


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(500, json={"error": {"message": "x"}}), "error 500: x"),
        (httpx.Response(401, json={}), "expired"),
        (httpx.Response(200, text="x"), "Invalid response from ChatGPT"),
        (httpx.Response(200, json={"models": "x"}), "Invalid response from ChatGPT"),
    ],
)
def test_list_models_errors(store, response, message):
    api = FakeApi()
    api.models_response = response
    provider, _ = make(api, store)
    with pytest.raises(ActionError, match=message):
        provider.list_models()


def test_list_models_network_error(store):
    def boom(request):
        raise httpx.ConnectError("no network")

    client = httpx.Client(transport=httpx.MockTransport(boom))
    provider = ChatGPTProvider("m", Session(store, client, now=lambda: NOW), client)
    with pytest.raises(ActionError, match="Could not connect"):
        provider.list_models()


def test_test_connection(store):
    api = FakeApi(ok(deltas("OK")))
    provider, _ = make(api, store)
    assert provider.test_connection() == "Connection OK"
    body = json.loads(api.calls(chatgpt.RESPONSES_URL)[0].content)
    assert body["input"][0]["content"] == "Reply only: OK"


# --- factory ----------------------------------------------------------------------------


def test_get_provider_compatible(store):
    settings = Settings(ai_provider="compatible", ai_base_url="http://x/v1", ai_model="llama")
    provider = get_provider(settings, store, httpx.Client())
    assert isinstance(provider, CompatibleProvider)
    assert provider.base_url == "http://x/v1" and provider.model == "llama"


def test_get_provider_compatible_reads_key_from_store(store, monkeypatch):
    monkeypatch.delenv("GRIFO_AI_API_KEY", raising=False)
    store.set_api_key("sk-1")
    provider = get_provider(Settings(ai_provider="compatible"), store)
    assert provider._api_key() == "sk-1"


def test_get_provider_chatgpt(store):
    provider = get_provider(Settings(ai_provider="chatgpt", chatgpt_model="gpt-x"), store)
    assert isinstance(provider, ChatGPTProvider)
    assert provider.model == "gpt-x"
    provider.check_ready()  # tokens are in the vault and a model is chosen


# --- model and reasoning effort (ask-faster T3) -----------------------------------------

from grifo.core.request import CallOptions  # noqa: E402


def effort_rejected(param="reasoning.effort", message="Unsupported parameter"):
    error = {"error": {"code": "unsupported_parameter", "message": message, "param": param}}
    return httpx.Response(400, json=error)


def bodies(api):
    return [json.loads(r.content) for r in api.calls(chatgpt.RESPONSES_URL)]


def test_body_without_effort_has_no_reasoning():
    assert "reasoning" not in build_body("m", PROMPT)
    assert "reasoning" not in build_body("m", PROMPT, None)


def test_body_with_effort():
    assert build_body("m", PROMPT, "low")["reasoning"] == {"effort": "low"}


def test_complete_uses_the_options_model_and_effort(store):
    api = FakeApi(ok(deltas("ok")))
    provider, _ = make(api, store)
    assert provider.complete(PROMPT, CallOptions("gpt-fast", "low")) == "ok"
    assert bodies(api) == [build_body("gpt-fast", PROMPT, "low")]


def test_options_without_model_keep_the_chosen_model(store):
    api = FakeApi(ok(deltas("ok")))
    provider, _ = make(api, store)
    provider.complete(PROMPT, CallOptions(None, "high"))
    assert bodies(api) == [build_body("gpt-x", PROMPT, "high")]


def test_no_options_send_no_effort(store):
    api = FakeApi(ok(deltas("ok")))
    provider, _ = make(api, store)
    provider.complete(PROMPT)
    assert bodies(api) == [build_body("gpt-x", PROMPT)]


def test_bug_effort_rejected_retries_without_it(store):
    api = FakeApi(effort_rejected(), ok(deltas("ok")), ok(deltas("again")))
    provider, sleeps = make(api, store)
    assert provider.complete(PROMPT, CallOptions(None, "low")) == "ok"
    assert [("reasoning" in b) for b in bodies(api)] == [True, False]
    assert sleeps == []
    assert provider.complete(PROMPT, CallOptions(None, "low")) == "again"
    assert [("reasoning" in b) for b in bodies(api)] == [True, False, False]


def test_effort_memory_is_per_model(store):
    api = FakeApi(effort_rejected(), ok(deltas("ok")), ok(deltas("ok")))
    provider, _ = make(api, store)
    provider.complete(PROMPT, CallOptions(None, "low"))
    provider.complete(PROMPT, CallOptions("gpt-thinking", "low"))
    assert bodies(api)[-1] == build_body("gpt-thinking", PROMPT, "low")


def test_reset_effort_memory_sends_effort_again(store):
    api = FakeApi(effort_rejected(), ok(deltas("ok")), ok(deltas("ok")))
    provider, _ = make(api, store)
    provider.complete(PROMPT, CallOptions(None, "low"))
    chatgpt.reset_effort_memory()
    provider.complete(PROMPT, CallOptions(None, "low"))
    assert "reasoning" in bodies(api)[-1]


def test_effort_rejection_found_in_the_message(store):
    api = FakeApi(effort_rejected(param="", message="reasoning is not supported"), ok(deltas("ok")))
    provider, _ = make(api, store)
    assert provider.complete(PROMPT, CallOptions(None, "medium")) == "ok"


def test_reasoning_error_without_effort_sent_is_not_retried(store):
    api = FakeApi(effort_rejected())
    provider, _ = make(api, store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert str(exc.value) == "ChatGPT returned error 400: Unsupported parameter"
    assert len(api.calls(chatgpt.RESPONSES_URL)) == 1


def test_effort_rejected_twice_shows_the_error(store):
    api = FakeApi(effort_rejected(), effort_rejected())
    provider, _ = make(api, store)
    with pytest.raises(ActionError, match="error 400"):
        provider.complete(PROMPT, CallOptions(None, "low"))
    assert len(api.calls(chatgpt.RESPONSES_URL)) == 2


def test_other_400_is_not_retried(store):
    error = {"error": {"code": "invalid_value", "message": "Bad model", "param": "model"}}
    api = FakeApi(httpx.Response(400, json=error))
    provider, _ = make(api, store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT, CallOptions(None, "low"))
    assert str(exc.value) == "ChatGPT returned error 400: Bad model"
    assert len(api.calls(chatgpt.RESPONSES_URL)) == 1


def test_unsupported_capability_for_reasoning_retries(store):
    error = {
        "error": {
            "code": "subscription_sharing_unsupported_capability",
            "message": "no",
            "param": "reasoning",
        }
    }
    api = FakeApi(httpx.Response(403, json=error), ok(deltas("ok")))
    provider, _ = make(api, store)
    assert provider.complete(PROMPT, CallOptions(None, "low")) == "ok"


def test_effort_retry_logs_no_secrets(store, caplog):
    caplog.set_level("DEBUG")
    api = FakeApi(effort_rejected(), ok(deltas("ok")))
    provider, _ = make(api, store)
    provider.complete(Prompt("instr", "SECRET TEXT"), CallOptions(None, "low"))
    assert "rejected the reasoning effort" in caplog.text
    for secret in ("SECRET TEXT", "acc-1", "ref-1"):
        assert secret not in caplog.text


def test_get_provider_compatible_passes_the_effort_setting(store):
    on = get_provider(Settings(ai_provider="compatible", compatible_effort=True), store)
    off = get_provider(Settings(ai_provider="compatible"), store)
    assert on._send_effort is True and off._send_effort is False


def test_bug_the_log_names_the_model_but_never_the_text(store, caplog):
    caplog.set_level("INFO")
    api = FakeApi(ok(deltas("ANSWER")), ok(deltas("ANSWER")))
    provider, _ = make(api, store)
    provider.complete(Prompt("INSTRUCTIONS", "SELECTED"), CallOptions("gpt-fast", "low"))
    assert "Asking ChatGPT, model gpt-fast" in caplog.text
    provider.complete(Prompt("INSTRUCTIONS", "SELECTED"))
    assert f"Asking ChatGPT, model {provider.model}" in caplog.text
    for text in ("INSTRUCTIONS", "SELECTED", "ANSWER"):
        assert text not in caplog.text
