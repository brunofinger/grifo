import base64
import hashlib
import json
import socket
import threading
import time
import urllib.request
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from grifo.adapters.ai import chatgpt_auth as auth
from grifo.adapters.ai.chatgpt_auth import (
    AuthError,
    AuthRequest,
    CallbackResult,
    LoopbackServer,
    Session,
    SessionExpired,
    authorize_url,
    exchange_code,
    make_pkce,
    parse_callback,
    refresh,
    revoke,
    sign_in,
    verify_id_token,
)
from grifo.adapters.storage.vault import ChatGPTTokens, PlainCipher, SecretStore

ISSUER = "https://auth.openai.com"
JWKS_URI = "https://auth.openai.com/.well-known/jwks.json"
REVOKE_URI = "https://auth.openai.com/oauth/revoke"
ISSUED = "oaiapp_abc"
HOST = "urn:uuid:1234"
NOW = 1_800_000_000.0

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwk(key, kid="k1") -> dict:
    data = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return {**data, "kid": kid, "alg": "RS256", "use": "sig"}


def make_id_token(*, nonce, aud=ISSUED, iss=ISSUER, key=KEY, kid="k1", exp_in=3600, email="a@b.c"):
    now = int(time.time())
    claims = {"iss": iss, "aud": aud, "iat": now, "exp": now + exp_in, "nonce": nonce}
    if email is not None:
        claims["email"] = email
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


def tokens(**overrides) -> ChatGPTTokens:
    values = {
        "client_id": ISSUED,
        "access_token": "acc-1",
        "refresh_token": "ref-1",
        "id_token": "id-1",
        "expires_at": NOW + 3600,
        "scope": auth.SCOPE,
    }
    values.update(overrides)
    return ChatGPTTokens(**values)


class FakeOpenAI:
    """Fake OAuth server (via httpx.MockTransport)."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.nonce = ""
        self.token_response: httpx.Response | None = None
        self.refresh_response: httpx.Response | None = None
        self.revoke_exc: Exception | None = None
        self.discovery = {
            "issuer": ISSUER,
            "jwks_uri": JWKS_URI,
            "revocation_endpoint": REVOKE_URI,
        }
        self.refresh_delay = 0.0

    def forms(self, url: str) -> list[dict[str, str]]:
        return [
            {k: v[0] for k, v in parse_qs(r.content.decode()).items()}
            for r in self.requests
            if str(r.url) == url
        ]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == auth.DISCOVERY_URL:
            return httpx.Response(200, json=self.discovery)
        if url == JWKS_URI:
            return httpx.Response(200, json={"keys": [jwk(KEY)]})
        if url == REVOKE_URI:
            if self.revoke_exc:
                raise self.revoke_exc
            return httpx.Response(200)
        if url == auth.TOKEN_URL:
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if form["grant_type"] == "authorization_code":
                return self.token_response or httpx.Response(
                    200,
                    json={
                        "access_token": "acc-new",
                        "refresh_token": "ref-new",
                        "id_token": make_id_token(nonce=self.nonce),
                        "token_type": "Bearer",
                        "expires_in": 3600,
                        "scope": "openid profile email offline_access resource.invoke "
                        "chatgpt.tokens.use.direct",
                    },
                )
            time.sleep(self.refresh_delay)
            return self.refresh_response or httpx.Response(
                200,
                json={"access_token": "acc-2", "refresh_token": "ref-2", "expires_in": 3600},
            )
        return httpx.Response(404)


@pytest.fixture
def fake():
    return FakeOpenAI()


@pytest.fixture
def client(fake):
    return httpx.Client(transport=httpx.MockTransport(fake))


@pytest.fixture
def store(tmp_path):
    return SecretStore(tmp_path / "vault.bin", PlainCipher())


def first_request(**kw) -> AuthRequest:
    return AuthRequest(
        client_id=auth.DYNAMIC_CLIENT_ID, redirect_uri="http://127.0.0.1:1455/auth/callback", **kw
    )


# --- PKCE and URL ----------------------------------------------------------------------


def test_pkce_challenge_is_s256_of_verifier():
    p = make_pkce()
    expected = base64.urlsafe_b64encode(hashlib.sha256(p.verifier.encode()).digest()).rstrip(b"=")
    assert p.challenge == expected.decode()
    assert "=" not in p.challenge
    assert 43 <= len(p.verifier) <= 128


def test_pkce_and_request_values_are_random():
    a, b = first_request(), first_request()
    assert a.pkce != b.pkce
    assert a.state != b.state and a.nonce != b.nonce


def test_authorize_url_first_time():
    req = first_request()
    url = authorize_url(req, HOST, login_hint="ignored@x")
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == auth.AUTHORIZE_URL
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert q == {
        "response_type": "code",
        "client_id": "dynamic_agent_client",
        "redirect_uri": "http://127.0.0.1:1455/auth/callback",
        "scope": "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct",
        "resource": "https://api.openai.com/v1",
        "state": req.state,
        "nonce": req.nonce,
        "code_challenge": req.pkce.challenge,
        "code_challenge_method": "S256",
        "ext_agent_host_id": HOST,
        "agent_name_hint": "Grifo",
    }


def test_authorize_url_reauthorization():
    req = AuthRequest(client_id=ISSUED, redirect_uri="http://127.0.0.1:5000/auth/callback")
    q = {k: v[0] for k, v in parse_qs(urlsplit(authorize_url(req, HOST, "a@b.c")).query).items()}
    assert q["client_id"] == ISSUED
    assert q["login_hint"] == "a@b.c"
    assert "agent_name_hint" not in q
    assert q["ext_agent_host_id"] == HOST


def test_authorize_url_without_login_hint():
    req = AuthRequest(client_id=ISSUED, redirect_uri="http://127.0.0.1:5000/auth/callback")
    assert "login_hint" not in authorize_url(req, HOST)


def test_authorize_url_requires_host_id():
    with pytest.raises(ValueError):
        authorize_url(first_request(), "  ")


# --- callback ------------------------------------------------------------------------


def qs(**params) -> str:
    return urlencode(params)


def test_parse_callback_first_time():
    req = first_request()
    result = parse_callback(qs(code="c1", state=req.state, client_id=ISSUED, scope="x"), req)
    assert result == CallbackResult(code="c1", client_id=ISSUED)


def test_parse_callback_state_mismatch():
    req = first_request()
    with pytest.raises(AuthError, match="state"):
        parse_callback(qs(code="c1", state="other", client_id=ISSUED), req)


def test_parse_callback_access_denied():
    req = first_request()
    with pytest.raises(AuthError, match="Sign-in was cancelled in the browser"):
        parse_callback(qs(error="access_denied", state=req.state), req)


def test_parse_callback_other_error():
    req = first_request()
    with pytest.raises(AuthError, match="server_error"):
        parse_callback(qs(error="server_error", state=req.state), req)


def test_parse_callback_without_code():
    req = first_request()
    with pytest.raises(AuthError, match="has no code"):
        parse_callback(qs(state=req.state, client_id=ISSUED), req)


@pytest.mark.parametrize("returned", ["", "dynamic_agent_client"])
def test_parse_callback_first_time_needs_issued_id(returned):
    req = first_request()
    params = {"code": "c", "state": req.state}
    if returned:
        params["client_id"] = returned
    with pytest.raises(AuthError, match="registration with ChatGPT is incomplete"):
        parse_callback(qs(**params), req)


def test_parse_callback_reauth_may_omit_client_id():
    req = AuthRequest(client_id=ISSUED, redirect_uri="http://127.0.0.1:1/auth/callback")
    assert parse_callback(qs(code="c", state=req.state), req).client_id == ISSUED


def test_parse_callback_reauth_rejects_other_client_id():
    req = AuthRequest(client_id=ISSUED, redirect_uri="http://127.0.0.1:1/auth/callback")
    with pytest.raises(AuthError, match="another registration"):
        parse_callback(qs(code="c", state=req.state, client_id="oaiapp_other"), req)


# --- id_token ------------------------------------------------------------------------


def verify(token, nonce="n1", client_id=ISSUED, jwks=None):
    return verify_id_token(
        token, jwks=jwks or {"keys": [jwk(KEY)]}, issuer=ISSUER, client_id=client_id, nonce=nonce
    )


def test_verify_id_token_ok():
    assert verify(make_id_token(nonce="n1"))["email"] == "a@b.c"


@pytest.mark.parametrize(
    "token_kwargs",
    [
        {"nonce": "other"},
        {"nonce": "n1", "aud": "oaiapp_other"},
        {"nonce": "n1", "iss": "https://malicious"},
        {"nonce": "n1", "key": OTHER_KEY},
        {"nonce": "n1", "exp_in": -3600},
    ],
    ids=["nonce", "audience", "issuer", "signature", "expired"],
)
def test_verify_id_token_rejects(token_kwargs):
    with pytest.raises(AuthError, match="Invalid sign-in response"):
        verify(make_id_token(**token_kwargs))


def test_verify_id_token_unknown_kid():
    with pytest.raises(AuthError, match="Unknown sign-in signing key"):
        verify(make_id_token(nonce="n1", kid="unknown"))


def test_verify_id_token_garbage():
    with pytest.raises(AuthError, match="Invalid sign-in response"):
        verify("this.is.not-jwt")


# --- code exchange -------------------------------------------------------------------


def exchange(client, fake, req=None):
    req = req or first_request()
    fake.nonce = req.nonce
    callback = CallbackResult(code="c1", client_id=ISSUED)
    return req, exchange_code(
        client, req=req, callback=callback, discovery=fake.discovery, now=lambda: NOW
    )


def test_exchange_code_sends_form_and_returns_tokens(client, fake):
    req, result = exchange(client, fake)
    (form,) = fake.forms(auth.TOKEN_URL)
    assert form == {
        "grant_type": "authorization_code",
        "client_id": ISSUED,
        "code": "c1",
        "code_verifier": req.pkce.verifier,
        "redirect_uri": req.redirect_uri,
        "resource": "https://api.openai.com/v1",
    }
    assert result.client_id == ISSUED
    assert result.email == "a@b.c"
    assert result.tokens.client_id == ISSUED
    assert result.tokens.access_token == "acc-new"
    assert result.tokens.refresh_token == "ref-new"
    assert result.tokens.expires_at == NOW + 3600
    assert "chatgpt.tokens.use.direct" in result.tokens.scope


def test_exchange_code_without_plan_scope(client, fake):
    fake.token_response = httpx.Response(
        200,
        json={
            "access_token": "a",
            "refresh_token": "r",
            "id_token": "i",
            "expires_in": 1,
            "scope": "openid",
        },
    )
    with pytest.raises(AuthError, match=r"^You did not allow Grifo to use your ChatGPT plan\.$"):
        exchange(client, fake)


def test_exchange_code_without_refresh_token(client, fake):
    fake.token_response = httpx.Response(
        200, json={"access_token": "a", "id_token": "i", "expires_in": 1, "scope": auth.SCOPE}
    )
    with pytest.raises(AuthError, match="Invalid response from ChatGPT sign-in"):
        exchange(client, fake)


def test_exchange_code_with_bad_id_token(client, fake):
    fake.token_response = httpx.Response(
        200,
        json={
            "access_token": "a",
            "refresh_token": "r",
            "id_token": make_id_token(nonce="other"),
            "expires_in": 1,
            "scope": auth.SCOPE,
        },
    )
    with pytest.raises(AuthError, match="nonce"):
        exchange(client, fake)


def test_exchange_code_without_email(client, fake):
    req = first_request()
    fake.token_response = httpx.Response(
        200,
        json={
            "access_token": "a",
            "refresh_token": "r",
            "id_token": make_id_token(nonce=req.nonce, email=None),
            "expires_in": 1,
            "scope": auth.SCOPE,
        },
    )
    _, result = exchange(client, fake, req)
    assert result.email == ""


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(400, json={"error": "invalid_grant"}),
        httpx.Response(500, text="error"),
    ],
)
def test_exchange_code_error(client, fake, response):
    fake.token_response = response
    with pytest.raises(AuthError, match="ChatGPT sign-in failed"):
        exchange(client, fake)


@pytest.mark.parametrize("body", ["not json", json.dumps([1]), json.dumps({"access_token": "a"})])
def test_exchange_code_invalid_body(client, fake, body):
    fake.token_response = httpx.Response(200, text=body)
    with pytest.raises(AuthError, match="Invalid response from ChatGPT sign-in"):
        exchange(client, fake)


# --- refresh -------------------------------------------------------------------------


def test_refresh_sends_issued_client_id_and_returns_new_refresh_token(client, fake):
    new = refresh(client, tokens(), now=lambda: NOW)
    (form,) = fake.forms(auth.TOKEN_URL)
    assert form == {
        "grant_type": "refresh_token",
        "client_id": ISSUED,
        "refresh_token": "ref-1",
        "resource": "https://api.openai.com/v1",
    }
    assert "scope" not in form
    assert new.access_token == "acc-2"
    assert new.refresh_token == "ref-2"
    assert new.expires_at == NOW + 3600
    assert new.id_token == "id-1" and new.scope == auth.SCOPE  # kept


def test_refresh_keeps_old_refresh_token_when_absent(client, fake):
    fake.refresh_response = httpx.Response(
        200, json={"access_token": "a", "expires_in": 10, "id_token": "id-2", "scope": "s"}
    )
    new = refresh(client, tokens(), now=lambda: NOW)
    assert new.refresh_token == "ref-1" and new.id_token == "id-2" and new.scope == "s"


@pytest.mark.parametrize(
    "code",
    [
        "invalid_grant",
        "invalid_refresh_token",
        "token_expired",
        "refresh_token_expired",
        "refresh_token_invalidated",
        "refresh_token_reused",
    ],
)
def test_refresh_session_expired(client, fake, code):
    fake.refresh_response = httpx.Response(400, json={"error": code})
    with pytest.raises(SessionExpired) as exc:
        refresh(client, tokens())
    assert exc.value.reset_registration is False


def test_refresh_error_as_object(client, fake):
    fake.refresh_response = httpx.Response(401, json={"error": {"code": "refresh_token_reused"}})
    with pytest.raises(SessionExpired):
        refresh(client, tokens())


def test_refresh_invalid_client_resets_registration(client, fake):
    fake.refresh_response = httpx.Response(401, json={"error": "invalid_client"})
    with pytest.raises(SessionExpired) as exc:
        refresh(client, tokens())
    assert exc.value.reset_registration is True


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, text="down"),
        httpx.Response(500, json=[1]),
        httpx.Response(400, json={"error": 3}),
    ],
)
def test_refresh_temporary_errors_are_not_session_expired(client, fake, response):
    fake.refresh_response = response
    with pytest.raises(AuthError) as exc:
        refresh(client, tokens())
    assert not isinstance(exc.value, SessionExpired)


def test_refresh_network_error_is_not_session_expired():
    def boom(request):
        raise httpx.ConnectError("no network")

    client = httpx.Client(transport=httpx.MockTransport(boom))
    with pytest.raises(AuthError) as exc:
        refresh(client, tokens())
    assert not isinstance(exc.value, SessionExpired)


def test_errors_never_contain_tokens(client, fake):
    fake.refresh_response = httpx.Response(400, json={"error": "invalid_grant", "ref-1": "acc-1"})
    with pytest.raises(AuthError) as exc:
        refresh(client, tokens(refresh_token="ref-SECRET", access_token="acc-SECRET"))
    assert "SECRET" not in str(exc.value)


# --- Session -------------------------------------------------------------------------


def test_session_without_login(client, store):
    assert Session(store, client, now=lambda: NOW).tokens() is None
    assert Session(store, client, now=lambda: NOW).force_refresh("x") is None


def test_session_returns_valid_tokens_without_refresh(client, fake, store):
    store.set_chatgpt(tokens(expires_at=NOW + 600))
    assert Session(store, client, now=lambda: NOW).tokens().access_token == "acc-1"
    assert fake.forms(auth.TOKEN_URL) == []


def test_session_refreshes_near_expiry_and_saves(client, fake, store):
    store.set_chatgpt(tokens(expires_at=NOW + 60))
    fresh = Session(store, client, now=lambda: NOW).tokens()
    assert fresh.access_token == "acc-2"
    assert store.get_chatgpt().refresh_token == "ref-2"


def test_session_expired_clears_tokens(client, fake, store):
    store.set_chatgpt(tokens(expires_at=NOW))
    fake.refresh_response = httpx.Response(400, json={"error": "invalid_grant"})
    with pytest.raises(SessionExpired):
        Session(store, client, now=lambda: NOW).tokens()
    assert store.get_chatgpt() is None


def test_bug_invalid_client_is_remembered_for_the_next_sign_in(client, fake, store):
    # The registration (issued client ID) was revoked: the session ends AND the next
    # sign-in must start over with dynamic_agent_client. Before the fix, the
    # `reset_registration` flag was raised but nobody kept it, so the next sign-in
    # reused the dead client ID and failed forever.
    store.set_chatgpt(tokens(expires_at=NOW))
    fake.refresh_response = httpx.Response(401, json={"error": "invalid_client"})
    with pytest.raises(SessionExpired) as info:
        Session(store, client, now=lambda: NOW).tokens()
    assert info.value.reset_registration is True
    assert store.get_chatgpt() is None
    assert store.registration_reset() is True


def test_session_expired_does_not_reset_the_registration(client, fake, store):
    store.set_chatgpt(tokens(expires_at=NOW))
    fake.refresh_response = httpx.Response(400, json={"error": "invalid_grant"})
    with pytest.raises(SessionExpired):
        Session(store, client, now=lambda: NOW).tokens()
    assert store.registration_reset() is False


def test_temporary_refresh_error_keeps_tokens(client, fake, store):
    store.set_chatgpt(tokens(expires_at=NOW))
    fake.refresh_response = httpx.Response(503)
    with pytest.raises(AuthError):
        Session(store, client, now=lambda: NOW).tokens()
    assert store.get_chatgpt() == tokens(expires_at=NOW)


def test_concurrent_refresh_makes_one_request(client, fake, store):
    store.set_chatgpt(tokens(expires_at=NOW))
    fake.refresh_delay = 0.2
    session = Session(store, client, now=lambda: NOW)
    results = []
    threads = [threading.Thread(target=lambda: results.append(session.tokens())) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(fake.forms(auth.TOKEN_URL)) == 1
    assert [r.access_token for r in results] == ["acc-2", "acc-2"]


def test_force_refresh_skips_when_already_renewed(client, fake, store):
    store.set_chatgpt(tokens(access_token="acc-already-new"))
    assert Session(store, client).force_refresh("acc-old").access_token == "acc-already-new"
    assert fake.forms(auth.TOKEN_URL) == []


def test_force_refresh_renews_rejected_token(client, fake, store):
    store.set_chatgpt(tokens())
    assert Session(store, client).force_refresh("acc-1").access_token == "acc-2"


# --- revoke --------------------------------------------------------------------------


def test_revoke_posts_refresh_token_and_clears(client, fake, store):
    store.set_chatgpt(tokens())
    store.set_api_key("sk")
    revoke(client, store)
    assert fake.forms(REVOKE_URI) == [
        {"token": "ref-1", "token_type_hint": "refresh_token", "client_id": ISSUED}
    ]
    assert store.get_chatgpt() is None
    assert store.get_api_key({}) == "sk"


def test_revoke_network_error_still_clears(client, fake, store):
    store.set_chatgpt(tokens())
    fake.revoke_exc = httpx.ConnectError("no network")
    revoke(client, store)
    assert store.get_chatgpt() is None


def test_revoke_without_endpoint_still_clears(client, fake, store):
    store.set_chatgpt(tokens())
    del fake.discovery["revocation_endpoint"]
    revoke(client, store)
    assert store.get_chatgpt() is None
    assert fake.forms(REVOKE_URI) == []


def test_revoke_http_error_still_clears(store):
    def handler(request):
        if str(request.url) == auth.DISCOVERY_URL:
            return httpx.Response(
                200,
                json={"issuer": ISSUER, "jwks_uri": JWKS_URI, "revocation_endpoint": REVOKE_URI},
            )
        return httpx.Response(500)

    store.set_chatgpt(tokens())
    revoke(httpx.Client(transport=httpx.MockTransport(handler)), store)
    assert store.get_chatgpt() is None


def test_revoke_without_login_does_nothing(client, fake, store):
    revoke(client, store)
    assert fake.requests == []


# --- discovery -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(200, text="x"),
        httpx.Response(200, json={"issuer": ISSUER}),
    ],
)
def test_discover_errors(response):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: response))
    with pytest.raises(AuthError):
        auth.discover(client)


def test_discover_network_error():
    def boom(request):
        raise httpx.ConnectError("x")

    with pytest.raises(AuthError, match="internet"):
        auth.discover(httpx.Client(transport=httpx.MockTransport(boom)))


# --- local server and sign_in ---------------------------------------------------------


def http_get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, ""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_loopback_server_receives_callback():
    server = LoopbackServer(preferred_port=free_port())
    try:
        assert server.redirect_uri.startswith("http://127.0.0.1:")
        assert server.redirect_uri.endswith("/auth/callback")
        assert http_get(server.redirect_uri.replace("/auth/callback", "/favicon.ico"))[0] == 404
        status, page = http_get(server.redirect_uri + "?code=c&state=s")
        assert status == 200 and "Done!" in page
        http_get(server.redirect_uri + "?code=other&state=x")  # only the first one counts
        assert server.wait(1) == "code=c&state=s"
    finally:
        server.close()


def test_loopback_server_error_page():
    server = LoopbackServer(preferred_port=free_port())
    try:
        _, page = http_get(server.redirect_uri + "?error=access_denied&state=s")
        assert "Sign-in not completed" in page
    finally:
        server.close()


def test_loopback_server_uses_other_port_when_busy():
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        server = LoopbackServer(preferred_port=port)
        try:
            assert f":{port}/" not in server.redirect_uri
        finally:
            server.close()


def test_loopback_server_timeout_and_cancel():
    server = LoopbackServer(preferred_port=free_port())
    try:
        with pytest.raises(AuthError, match="Sign-in timed out"):
            server.wait(0.2)
        cancel = threading.Event()
        cancel.set()
        with pytest.raises(AuthError, match=r"^Sign-in cancelled\.$"):
            server.wait(5, cancel)
    finally:
        server.close()


class FakeBrowser:
    """Simulates the user: reads the authorization URL and calls the local callback."""

    def __init__(self, fake: FakeOpenAI, server_ready_check: bool = True, **extra):
        self.fake = fake
        self.urls: list[str] = []
        self.extra = extra
        self.listening_when_opened = None

    def __call__(self, url: str) -> bool:
        self.urls.append(url)
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self.fake.nonce = q["nonce"]
        params = {"code": "c1", "state": q["state"], **self.extra}
        if q["client_id"] == "dynamic_agent_client":
            params.setdefault("client_id", ISSUED)
        status, _ = http_get(q["redirect_uri"] + "?" + urlencode(params))
        self.listening_when_opened = status == 200
        return True


def test_sign_in_first_time_end_to_end(client, fake, store):
    browser = FakeBrowser(fake)
    result = sign_in(
        client,
        store,
        host_id=HOST,
        open_browser=browser,
        now=lambda: NOW,
        preferred_port=free_port(),
    )
    assert browser.listening_when_opened is True  # server was up before the browser
    q = parse_qs(urlsplit(browser.urls[0]).query)
    assert q["client_id"] == ["dynamic_agent_client"]
    assert q["agent_name_hint"] == ["Grifo"]
    assert result.client_id == ISSUED
    assert result.email == "a@b.c"
    assert store.get_chatgpt() == result.tokens
    (form,) = fake.forms(auth.TOKEN_URL)
    assert form["redirect_uri"] == q["redirect_uri"][0]
    assert form["client_id"] == ISSUED


def test_sign_in_reauthorization_uses_issued_id(client, fake, store):
    browser = FakeBrowser(fake)
    result = sign_in(
        client,
        store,
        host_id=HOST,
        client_id=ISSUED,
        login_hint="a@b.c",
        open_browser=browser,
        preferred_port=free_port(),
    )
    q = parse_qs(urlsplit(browser.urls[0]).query)
    assert q["client_id"] == [ISSUED] and q["login_hint"] == ["a@b.c"]
    assert "agent_name_hint" not in q
    assert result.client_id == ISSUED


def test_sign_in_denied_saves_nothing(client, fake, store):
    browser = FakeBrowser(fake, error="access_denied")
    with pytest.raises(AuthError, match="cancelled"):
        sign_in(client, store, host_id=HOST, open_browser=browser, preferred_port=free_port())
    assert store.get_chatgpt() is None
    assert fake.forms(auth.TOKEN_URL) == []


def test_sign_in_frees_the_port(client, fake, store):
    port = free_port()
    sign_in(client, store, host_id=HOST, open_browser=FakeBrowser(fake), preferred_port=port)
    again = LoopbackServer(preferred_port=port)  # the next sign-in gets the same port
    try:
        assert f":{port}/" in again.redirect_uri
    finally:
        again.close()


def test_sign_in_timeout(client, fake, store):
    with pytest.raises(AuthError, match="Sign-in timed out"):
        sign_in(
            client,
            store,
            host_id=HOST,
            open_browser=lambda url: True,
            timeout_s=0.2,
            preferred_port=free_port(),
        )


def test_session_signed_in_and_clear(client, store):
    session = Session(store, client)
    assert session.signed_in() is False
    store.set_chatgpt(tokens())
    assert session.signed_in() is True
    session.clear()
    assert session.signed_in() is False and store.get_chatgpt() is None
