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
PROMPT = Prompt(instructions="instr", user="texto")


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
    """API falsa: responde /v1/responses com a fila de respostas e renova tokens."""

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


# --- prontidão ------------------------------------------------------------------------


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
    assert str(exc.value) == "Entre com o ChatGPT em Configurações"
    assert api.requests == []


def test_without_model(store):
    api = FakeApi()
    provider, _ = make(api, store, model="  ")
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "not_configured"
    assert str(exc.value) == "Escolha um modelo do ChatGPT em Configurações"
    assert api.requests == []


# --- pedido e stream -------------------------------------------------------------------


def test_body_follows_plan_usage_rules():
    body = build_body("gpt-x", PROMPT)
    assert body == {
        "model": "gpt-x",
        "instructions": "instr",
        "input": [{"role": "user", "content": "texto"}],
        "store": False,
        "stream": True,
    }
    for forbidden in ("temperature", "max_output_tokens", "metadata", "user", "top_p"):
        assert forbidden not in body
    assert all(m["role"] != "system" for m in body["input"])


def test_complete_joins_deltas(store):
    api = FakeApi(ok(deltas("Olá", ", mundo ")))
    provider, _ = make(api, store)
    assert provider.complete(PROMPT) == "Olá, mundo"
    (req,) = api.calls(chatgpt.RESPONSES_URL)
    assert req.headers["Authorization"] == "Bearer acc-1"
    assert json.loads(req.content) == build_body("gpt-x", PROMPT)


def test_stream_without_completed_is_an_error():
    with pytest.raises(ActionError, match="interrompida"):
        read_stream(iter(deltas("meio", completed=False).splitlines()))


def test_completed_without_text_is_empty():
    with pytest.raises(ActionError, match="^A IA devolveu uma resposta vazia$"):
        read_stream(iter(deltas("  ").splitlines()))


def test_incomplete_event():
    text = sse(
        {
            "type": "response.incomplete",
            "response": {"incomplete_details": {"reason": "max_output_tokens"}},
        }
    )
    with pytest.raises(ActionError, match=r"incompleta \(max_output_tokens\)"):
        read_stream(iter(text.splitlines()))


def test_incomplete_event_without_details():
    with pytest.raises(ActionError, match=r"incompleta \(sem motivo\)"):
        read_stream(iter(sse({"type": "response.incomplete"}).splitlines()))


def test_error_event():
    text = sse({"type": "error", "code": "server_error", "message": "caiu"})
    with pytest.raises(ActionError, match="^O ChatGPT não concluiu a resposta: caiu$"):
        read_stream(iter(text.splitlines()))


def test_failed_event_generic():
    with pytest.raises(ActionError, match="não concluiu a resposta: quebrou"):
        read_stream(iter(failed("server_error", "quebrou").splitlines()))


def test_iter_events_ignores_noise():
    lines = [
        ": comentário",
        "event: x",
        "data: não json",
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


# --- erros do plano ---------------------------------------------------------------------


def test_usage_limit_in_stream(store):
    provider, _ = make(FakeApi(ok(failed("subscription_sharing_usage_limit_exceeded"))), store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "usage_limit"
    assert str(exc.value) == "Limite de uso do seu plano do ChatGPT atingido"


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
            "Sua conta do ChatGPT não pode usar o plano no Grifo",
        ),
        (
            400,
            {
                "error": {
                    "code": "subscription_sharing_unsupported_capability",
                    "param": "temperature",
                }
            },
            "Recurso não suportado pelo plano: temperature",
        ),
        (
            400,
            {"error": {"code": "subscription_sharing_unsupported_capability"}},
            "Recurso não suportado pelo plano: desconhecido",
        ),
        (403, {"detail": "região bloqueada"}, "O ChatGPT recusou o pedido: região bloqueada"),
        (500, {"error": {"message": "falhou"}}, "O ChatGPT respondeu com erro 500: falhou"),
        (502, "Bad Gateway", "O ChatGPT respondeu com erro 502: Bad Gateway"),
        (500, "", "O ChatGPT respondeu com erro 500: sem detalhes"),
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
    with pytest.raises(ActionError, match="indisponível agora"):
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
    assert "expirou" in str(exc.value)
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
    assert "renovar" in str(exc.value)
    assert store.get_chatgpt() is not None


def test_tokens_disappear_between_check_and_call(store, monkeypatch):
    provider, _ = make(FakeApi(), store)
    monkeypatch.setattr(Session, "tokens", lambda self: None)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert exc.value.kind == "sign_in"


# --- rede -------------------------------------------------------------------------------


def test_timeout(store):
    provider, _ = make(FakeApi(httpx.ReadTimeout("lento")), store)
    with pytest.raises(ActionError, match="^O ChatGPT não respondeu em 60 s$"):
        provider.complete(PROMPT)


def test_connection_error(store):
    provider, _ = make(FakeApi(httpx.ConnectError("recusada")), store)
    with pytest.raises(ActionError, match="^Não foi possível conectar ao ChatGPT: recusada$"):
        provider.complete(PROMPT)


def test_errors_never_contain_tokens(store):
    store.set_chatgpt(tokens(access_token="acc-SEGREDO"))
    provider, _ = make(FakeApi(httpx.ConnectError("recusada")), store)
    with pytest.raises(ActionError) as exc:
        provider.complete(PROMPT)
    assert "SEGREDO" not in str(exc.value)


# --- modelos e teste de conexão ---------------------------------------------------------


def test_list_models_filters_visibility(store):
    api = FakeApi()
    api.models_response = httpx.Response(
        200,
        json={
            "models": [
                {"slug": "gpt-a", "display_name": "GPT A", "visibility": "list"},
                {"slug": "gpt-hidden", "display_name": "Oculto", "visibility": "hide"},
                {"slug": "gpt-b", "visibility": "list"},
                {"slug": "", "visibility": "list"},
                {"display_name": "sem slug", "visibility": "list"},
                "lixo",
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
        (httpx.Response(500, json={"error": {"message": "x"}}), "erro 500: x"),
        (httpx.Response(401, json={}), "expirou"),
        (httpx.Response(200, text="x"), "Resposta inválida do ChatGPT"),
        (httpx.Response(200, json={"models": "x"}), "Resposta inválida do ChatGPT"),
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
        raise httpx.ConnectError("sem rede")

    client = httpx.Client(transport=httpx.MockTransport(boom))
    provider = ChatGPTProvider("m", Session(store, client, now=lambda: NOW), client)
    with pytest.raises(ActionError, match="Não foi possível conectar"):
        provider.list_models()


def test_test_connection(store):
    api = FakeApi(ok(deltas("OK")))
    provider, _ = make(api, store)
    assert provider.test_connection() == "Conexão OK"
    body = json.loads(api.calls(chatgpt.RESPONSES_URL)[0].content)
    assert body["input"][0]["content"] == "Responda apenas: OK"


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
    provider.check_ready()  # há tokens no cofre e modelo escolhido
