"""ChatGPT sign-in for open-source apps (OAuth 2.0 + PKCE, public client).

Follows the official docs at
https://developers.openai.com/siwc/token-sharing-open-source/sign-in (preview feature):

- The first sign-in uses `client_id=dynamic_agent_client` with `agent_name_hint` and
  `ext_agent_host_id`; the callback returns the issued ID (`oaiapp_…`) in `client_id`.
  Later sign-ins use the issued ID, without `agent_name_hint`.
- The callback is a local server on `127.0.0.1` (never `localhost`), started before the
  browser opens. Only the port may vary between attempts.
- The code exchange uses the issued ID, the `code_verifier` and the same `redirect_uri`.
- The `id_token` is validated (JWKS signature, issuer, audience, expiry and `nonce`).
- The `refresh_token` rotates on every renewal; renewals happen one at a time.

No token appears in logs, URLs or error messages.
"""

from __future__ import annotations

import base64
import hashlib
import html
import logging
import secrets
import threading
import time
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt

from grifo.adapters.storage.vault import ChatGPTTokens, SecretStore

log = logging.getLogger(__name__)

AUTHORIZE_URL = "https://auth.openai.com/api/accounts/authorize"
TOKEN_URL = "https://auth.openai.com/api/accounts/oauth/token"
DISCOVERY_URL = "https://auth.openai.com/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
DYNAMIC_CLIENT_ID = "dynamic_agent_client"
APP_NAME = "Grifo"
CALLBACK_HOST = "127.0.0.1"
CALLBACK_PATH = "/auth/callback"
PREFERRED_PORT = 1455
HTTP_TIMEOUT_S = 30.0
REFRESH_MARGIN_S = 120.0

_SESSION_EXPIRED_CODES = {
    "invalid_grant",
    "invalid_refresh_token",
    "token_expired",
    "refresh_token_expired",
    "refresh_token_invalidated",
    "refresh_token_reused",
}


class AuthError(Exception):
    """ChatGPT sign-in or session failure, with a message for the user."""


class SessionExpired(AuthError):
    """The session is over for good: the user must sign in again.

    Attributes:
        reset_registration: Whether the app registration (the issued ID) is also invalid
            and the next sign-in must start over with `dynamic_agent_client`.
    """

    def __init__(self, message: str, reset_registration: bool = False):
        """Create the error.

        Args:
            message: Message for the user.
            reset_registration: Whether the issued ID must be discarded too.
        """
        super().__init__(message)
        self.reset_registration = reset_registration


# --- PKCE and authorization URL --------------------------------------------------------


@dataclass(frozen=True)
class Pkce:
    """PKCE pair of one sign-in attempt.

    Attributes:
        verifier: Random secret kept by the app.
        challenge: `base64url(sha256(verifier))`, without `=`, sent on authorization.
    """

    verifier: str
    challenge: str


def _b64url(data: bytes) -> str:
    """Encode as base64url without `=` padding.

    Args:
        data: Bytes to encode.

    Returns:
        The encoded text.
    """
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_pkce() -> Pkce:
    """Generate a new PKCE pair (S256).

    Returns:
        The verifier and the challenge.
    """
    verifier = secrets.token_urlsafe(64)
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return Pkce(verifier, challenge)


@dataclass(frozen=True)
class AuthRequest:
    """A sign-in attempt in progress.

    Attributes:
        client_id: `dynamic_agent_client` on the first sign-in; afterwards, the issued ID.
        redirect_uri: Local callback URL of this attempt.
        state: Random value to check the callback.
        nonce: Random value that must come back inside the `id_token`.
        pkce: PKCE pair of this attempt.
    """

    client_id: str
    redirect_uri: str
    state: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    nonce: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    pkce: Pkce = field(default_factory=make_pkce)

    @property
    def first_time(self) -> bool:
        """Whether this attempt is the app's first registration.

        Returns:
            `True` when the `client_id` is `dynamic_agent_client`.
        """
        return self.client_id == DYNAMIC_CLIENT_ID


def authorize_url(req: AuthRequest, host_id: str, login_hint: str | None = None) -> str:
    """Build the URL the browser opens to sign in.

    Args:
        req: The sign-in attempt.
        host_id: The stable `ext_agent_host_id` of this installation.
        login_hint: Account email, to prefill on later sign-ins.

    Returns:
        The full authorization URL.

    Raises:
        ValueError: If `host_id` is empty.
    """
    if not host_id.strip():
        raise ValueError("empty ext_agent_host_id")
    params = {
        "response_type": "code",
        "client_id": req.client_id,
        "redirect_uri": req.redirect_uri,
        "scope": SCOPE,
        "resource": RESOURCE,
        "state": req.state,
        "nonce": req.nonce,
        "code_challenge": req.pkce.challenge,
        "code_challenge_method": "S256",
        "ext_agent_host_id": host_id,
    }
    if req.first_time:
        params["agent_name_hint"] = APP_NAME
    elif login_hint:
        params["login_hint"] = login_hint
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


# --- callback ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CallbackResult:
    """What came back in the callback after sign-in.

    Attributes:
        code: Authorization code, exchanged for tokens.
        client_id: ID issued to this installation.
    """

    code: str
    client_id: str


def _first(query: dict[str, list[str]], name: str) -> str:
    """Get the first value of a query parameter.

    Args:
        query: Query already decoded by `parse_qs`.
        name: Parameter name.

    Returns:
        The value, or `""` if missing.
    """
    values = query.get(name)
    return values[0] if values else ""


def parse_callback(query_string: str, req: AuthRequest) -> CallbackResult:
    """Check the callback and extract the code and the issued ID.

    Args:
        query_string: The part after `?` in the callback URL.
        req: The sign-in attempt the callback must match.

    Returns:
        The code and the issued ID.

    Raises:
        AuthError: If the `state` does not match, the sign-in was denied, or the code or
            the issued ID is missing.
    """
    query = parse_qs(query_string, keep_blank_values=True)
    if not secrets.compare_digest(_first(query, "state"), req.state):
        raise AuthError("Invalid sign-in response (state mismatch). Try again.")
    error = _first(query, "error")
    if error == "access_denied":
        raise AuthError("Sign-in was cancelled in the browser.")
    if error:
        raise AuthError(f"ChatGPT sign-in failed: {error}")
    code = _first(query, "code")
    if not code:
        raise AuthError("Sign-in response has no code. Try again.")
    returned_id = _first(query, "client_id")
    if req.first_time:
        if not returned_id or returned_id == DYNAMIC_CLIENT_ID:
            raise AuthError("Grifo's registration with ChatGPT is incomplete. Try again.")
        client_id = returned_id
    else:
        if returned_id and returned_id != req.client_id:
            raise AuthError("Sign-in response belongs to another registration. Try again.")
        client_id = req.client_id
    return CallbackResult(code=code, client_id=client_id)


_PAGE = (
    "<!doctype html><html lang='en'><meta charset='utf-8'><title>Grifo</title>"
    "<body style='font-family:system-ui;text-align:center;padding-top:4em'>"
    "<h1>{title}</h1><p>{body}</p></body></html>"
)


class LoopbackServer:
    """Local HTTP server that receives the sign-in callback.

    Listens on `127.0.0.1`, on port 1455 if free, otherwise on any free port. Replies
    with a simple page and keeps the first query received on the callback path; other
    paths get 404 and are ignored.

    Attributes:
        redirect_uri: The URL to use as `redirect_uri` in this attempt.
    """

    def __init__(self, preferred_port: int = PREFERRED_PORT):
        """Start the server in a thread.

        Args:
            preferred_port: Port tried first.
        """
        self._query: str | None = None
        self._received = threading.Event()
        handler = self._make_handler()
        try:
            self._httpd = ThreadingHTTPServer((CALLBACK_HOST, preferred_port), handler)
        except OSError:
            self._httpd = ThreadingHTTPServer((CALLBACK_HOST, 0), handler)
        port = self._httpd.server_address[1]
        self.redirect_uri = f"http://{CALLBACK_HOST}:{port}{CALLBACK_PATH}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        """Create the class that serves this server's requests.

        Returns:
            The handler class bound to this instance.
        """
        server = self

        class Handler(BaseHTTPRequestHandler):
            """Serves the callback and replies with the completion page."""

            def do_GET(self) -> None:  # noqa: N802 (name required by http.server)
                """Receive the callback; other paths get 404."""
                parts = urlsplit(self.path)
                if parts.path != CALLBACK_PATH:
                    self.send_error(404)
                    return
                ok = "code=" in parts.query and "error=" not in parts.query
                title = "Done!" if ok else "Sign-in not completed"
                body = (
                    "You can close this window and go back to Grifo."
                    if ok
                    else "Go back to Grifo to see what happened."
                )
                page = _PAGE.format(title=html.escape(title), body=html.escape(body))
                data = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                if not server._received.is_set():
                    server._query = parts.query
                    server._received.set()

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                """Silence the default log, which would show the code in the URL.

                Args:
                    format: Message format (ignored).
                    *args: Message values (ignored).
                """

        return Handler

    def wait(self, timeout_s: float, cancel: threading.Event | None = None) -> str:
        """Wait for the callback to arrive.

        Args:
            timeout_s: Maximum wait, in seconds.
            cancel: Event that, when set, stops the wait.

        Returns:
            The received query string.

        Raises:
            AuthError: If time runs out or the sign-in is cancelled.
        """
        deadline = time.monotonic() + timeout_s
        while not self._received.wait(0.1):
            if cancel is not None and cancel.is_set():
                raise AuthError("Sign-in cancelled.")
            if time.monotonic() >= deadline:
                raise AuthError("Sign-in timed out. Try again.")
        return self._query or ""

    def close(self) -> None:
        """Stop the server and free the port."""
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


# --- discovery, id_token and tokens -----------------------------------------------------


def _get_json(client: httpx.Client, url: str) -> dict[str, Any]:
    """Make a GET and return the JSON.

    Args:
        client: HTTP client.
        url: URL.

    Returns:
        The response JSON object.

    Raises:
        AuthError: On network failure, a non-2xx status or a body that is not an object.
    """
    try:
        response = client.get(url, timeout=HTTP_TIMEOUT_S)
    except httpx.HTTPError:
        raise AuthError(
            "Could not reach ChatGPT sign-in. Check your internet connection."
        ) from None
    if not response.is_success:
        raise AuthError(f"ChatGPT sign-in returned error {response.status_code}.")
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise AuthError("Invalid response from ChatGPT sign-in.")
    return data


def discover(client: httpx.Client) -> dict[str, Any]:
    """Read the OpenID configuration of ChatGPT sign-in.

    Args:
        client: HTTP client.

    Returns:
        The discovery document (`issuer`, `jwks_uri`, `revocation_endpoint`, …).

    Raises:
        AuthError: If it cannot be read or `issuer` or `jwks_uri` is missing.
    """
    data = _get_json(client, DISCOVERY_URL)
    if not isinstance(data.get("issuer"), str) or not isinstance(data.get("jwks_uri"), str):
        raise AuthError("ChatGPT sign-in configuration is incomplete.")
    return data


def verify_id_token(
    id_token: str, *, jwks: dict[str, Any], issuer: str, client_id: str, nonce: str
) -> dict[str, Any]:
    """Validate the `id_token` and return its data.

    Checks the JWKS signature, the issuer, the audience (the issued ID), the expiry and
    this attempt's `nonce`.

    Args:
        id_token: The received OpenID token.
        jwks: Public key set (`{"keys": [...]}`).
        issuer: Expected issuer.
        client_id: Issued ID, which must be the audience.
        nonce: `nonce` sent on authorization.

    Returns:
        The token claims.

    Raises:
        AuthError: If any check fails.
    """
    try:
        kid = jwt.get_unverified_header(id_token).get("kid")
        key_set = jwt.PyJWKSet.from_dict(jwks)
        key = next((k for k in key_set.keys if kid is None or k.key_id == kid), None)
        if key is None:
            raise AuthError("Unknown sign-in signing key. Try again.")
        claims = jwt.decode(
            id_token,
            key=key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=issuer,
            leeway=60,
            options={"require": ["exp", "iat", "iss", "aud"]},
        )
    except AuthError:
        raise
    except jwt.PyJWTError:
        raise AuthError("Invalid sign-in response (id_token). Try again.") from None
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise AuthError("Invalid sign-in response (nonce). Try again.")
    return claims


def _oauth_error_code(response: httpx.Response) -> str:
    """Extract the OAuth error code from a response.

    Args:
        response: Token endpoint response.

    Returns:
        The code (`error` or `error.code`), or `""` if there is none.
    """
    try:
        data = response.json()
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    error = data.get("error")
    if isinstance(error, str):
        return error
    if isinstance(error, dict) and isinstance(error.get("code"), str):
        return error["code"]
    return ""


def _post_token(client: httpx.Client, form: dict[str, str]) -> httpx.Response:
    """Send a form to the token endpoint.

    Args:
        client: HTTP client.
        form: Form fields.

    Returns:
        The response, whatever its status.

    Raises:
        AuthError: On network failure.
    """
    try:
        return client.post(TOKEN_URL, data=form, timeout=HTTP_TIMEOUT_S)
    except httpx.HTTPError:
        raise AuthError(
            "Could not reach ChatGPT sign-in. Check your internet connection."
        ) from None


def _token_json(response: httpx.Response) -> dict[str, Any]:
    """Read the JSON of a successful token response.

    Args:
        response: 2xx response from the token endpoint.

    Returns:
        The JSON object.

    Raises:
        AuthError: If the body is not an object with `access_token` and `expires_in`.
    """
    try:
        data = response.json()
    except ValueError:
        data = None
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("access_token"), str)
        or not isinstance(data.get("expires_in"), int | float)
    ):
        raise AuthError("Invalid response from ChatGPT sign-in.")
    return data


@dataclass(frozen=True)
class SignInResult:
    """Result of a successful sign-in.

    Attributes:
        tokens: The tokens, already saved in the vault.
        email: Account email (may be empty).
        client_id: Issued ID, to keep in the settings.
    """

    tokens: ChatGPTTokens
    email: str
    client_id: str


def exchange_code(
    client: httpx.Client,
    *,
    req: AuthRequest,
    callback: CallbackResult,
    discovery: dict[str, Any],
    now: Callable[[], float] = time.time,
) -> SignInResult:
    """Exchange the authorization code for tokens and validate the `id_token`.

    Args:
        client: HTTP client.
        req: The sign-in attempt (gives the `code_verifier`, `redirect_uri` and `nonce`).
        callback: What came back in the callback.
        discovery: Discovery document (for the JWKS and the issuer).
        now: Clock (injectable in tests).

    Returns:
        The tokens, the email and the issued ID.

    Raises:
        AuthError: If the exchange fails, the `id_token` is invalid, the `refresh_token`
            is missing or plan usage was not allowed.
    """
    response = _post_token(
        client,
        {
            "grant_type": "authorization_code",
            "client_id": callback.client_id,
            "code": callback.code,
            "code_verifier": req.pkce.verifier,
            "redirect_uri": req.redirect_uri,
            "resource": RESOURCE,
        },
    )
    if not response.is_success:
        code = _oauth_error_code(response) or str(response.status_code)
        raise AuthError(f"ChatGPT sign-in failed ({code}). Try again.")
    data = _token_json(response)
    scope = data.get("scope") if isinstance(data.get("scope"), str) else ""
    if PLAN_SCOPE not in scope.split():
        raise AuthError("You did not allow Grifo to use your ChatGPT plan.")
    id_token = data.get("id_token")
    refresh_token = data.get("refresh_token")
    if not isinstance(id_token, str) or not isinstance(refresh_token, str):
        raise AuthError("Invalid response from ChatGPT sign-in.")
    jwks = _get_json(client, discovery["jwks_uri"])
    claims = verify_id_token(
        id_token,
        jwks=jwks,
        issuer=discovery["issuer"],
        client_id=callback.client_id,
        nonce=req.nonce,
    )
    tokens = ChatGPTTokens(
        client_id=callback.client_id,
        access_token=data["access_token"],
        refresh_token=refresh_token,
        id_token=id_token,
        expires_at=now() + float(data["expires_in"]),
        scope=scope,
    )
    email = claims.get("email")
    return SignInResult(tokens, email if isinstance(email, str) else "", callback.client_id)


def refresh(
    client: httpx.Client, tokens: ChatGPTTokens, now: Callable[[], float] = time.time
) -> ChatGPTTokens:
    """Renew the `access_token` using the `refresh_token`.

    Args:
        client: HTTP client.
        tokens: Current tokens (the issued `client_id` goes along).
        now: Clock (injectable in tests).

    Returns:
        The new tokens, with the replacement `refresh_token`. Fields the response does
        not carry (`id_token`, `scope`) stay as they were.

    Raises:
        SessionExpired: If the server says the session or the registration is over.
        AuthError: On network failure, a temporary error or an invalid response (the
            tokens stay valid for another try).
    """
    response = _post_token(
        client,
        {
            "grant_type": "refresh_token",
            "client_id": tokens.client_id,
            "refresh_token": tokens.refresh_token,
            "resource": RESOURCE,
        },
    )
    if not response.is_success:
        code = _oauth_error_code(response)
        if code in _SESSION_EXPIRED_CODES:
            raise SessionExpired("Your ChatGPT session expired. Sign in again in Settings.")
        if code == "invalid_client":
            raise SessionExpired(
                "Grifo's ChatGPT registration is no longer valid. Sign in again in Settings.",
                reset_registration=True,
            )
        raise AuthError(f"Could not renew the ChatGPT session (error {response.status_code}).")
    data = _token_json(response)
    new_refresh = data.get("refresh_token")
    new_id = data.get("id_token")
    new_scope = data.get("scope")
    return ChatGPTTokens(
        client_id=tokens.client_id,
        access_token=data["access_token"],
        refresh_token=new_refresh if isinstance(new_refresh, str) else tokens.refresh_token,
        id_token=new_id if isinstance(new_id, str) else tokens.id_token,
        expires_at=now() + float(data["expires_in"]),
        scope=new_scope if isinstance(new_scope, str) else tokens.scope,
    )


class Session:
    """Keeps the `access_token` valid, renewing one at a time.

    The `refresh_token` rotates on every renewal; two simultaneous renewals would
    invalidate the session (`refresh_token_reused`). That is why everything goes through a
    lock.
    """

    def __init__(
        self,
        store: SecretStore,
        client: httpx.Client,
        now: Callable[[], float] = time.time,
        margin_s: float = REFRESH_MARGIN_S,
    ):
        """Create the session.

        Args:
            store: Vault holding the tokens.
            client: HTTP client.
            now: Clock (injectable in tests).
            margin_s: Renew when less than this remains before expiry.
        """
        self._store = store
        self._client = client
        self._now = now
        self._margin_s = margin_s
        self._lock = threading.Lock()

    def _renew(self, tokens: ChatGPTTokens) -> ChatGPTTokens:
        """Renew and save; if the session is over, delete the tokens.

        Args:
            tokens: Current tokens.

        Returns:
            The renewed tokens.

        Raises:
            SessionExpired: If the session is over (the tokens are deleted from the vault;
                if the registration was rejected too, the vault remembers it so the next
                sign-in registers again).
        """
        try:
            fresh = refresh(self._client, tokens, self._now)
        except SessionExpired as exc:
            self._store.set_chatgpt(None)
            if exc.reset_registration:
                self._store.set_registration_reset(True)
            raise
        self._store.set_chatgpt(fresh)
        return fresh

    def signed_in(self) -> bool:
        """Tell whether a sign-in is saved, without renewing anything.

        Returns:
            `True` if the vault holds ChatGPT tokens.
        """
        return self._store.get_chatgpt() is not None

    def clear(self) -> None:
        """Delete the local tokens (the API rejected the session for good)."""
        with self._lock:
            self._store.set_chatgpt(None)

    def tokens(self) -> ChatGPTTokens | None:
        """Return valid tokens, renewing first if they are about to expire.

        Returns:
            The tokens, or `None` if signed out.

        Raises:
            SessionExpired: If the session is over.
            AuthError: If the renewal fails for a temporary reason.
        """
        with self._lock:
            current = self._store.get_chatgpt()
            if current is None:
                return None
            if current.expires_at - self._now() >= self._margin_s:
                return current
            return self._renew(current)

    def force_refresh(self, rejected_access_token: str) -> ChatGPTTokens | None:
        """Renew after the API rejected an `access_token` (401).

        If another thread already renewed while this one waited for the lock, return the
        new tokens without renewing again.

        Args:
            rejected_access_token: The token that got 401.

        Returns:
            The renewed tokens, or `None` if signed out.

        Raises:
            SessionExpired: If the session is over.
            AuthError: If the renewal fails for a temporary reason.
        """
        with self._lock:
            current = self._store.get_chatgpt()
            if current is None:
                return None
            if current.access_token != rejected_access_token:
                return current
            return self._renew(current)


def revoke(client: httpx.Client, store: SecretStore) -> None:
    """Sign out: revoke the `refresh_token` and delete the local tokens.

    The local tokens are deleted even if the revocation fails (the failure is logged,
    without the token).

    Args:
        client: HTTP client.
        store: Vault with the tokens.
    """
    tokens = store.get_chatgpt()
    store.set_chatgpt(None)
    if tokens is None:
        return
    try:
        endpoint = discover(client).get("revocation_endpoint")
        if not isinstance(endpoint, str):
            log.warning("ChatGPT sign-in has no revocation_endpoint; token not revoked")
            return
        response = client.post(
            endpoint,
            data={
                "token": tokens.refresh_token,
                "token_type_hint": "refresh_token",
                "client_id": tokens.client_id,
            },
            timeout=HTTP_TIMEOUT_S,
        )
        if not response.is_success:
            log.warning("ChatGPT token revocation failed: HTTP %s", response.status_code)
    except (AuthError, httpx.HTTPError) as exc:
        log.warning("ChatGPT token revocation failed: %s", type(exc).__name__)


def sign_in(
    client: httpx.Client,
    store: SecretStore,
    *,
    host_id: str,
    client_id: str = "",
    login_hint: str = "",
    open_browser: Callable[[str], object] = webbrowser.open,
    timeout_s: float = 300.0,
    cancel: threading.Event | None = None,
    now: Callable[[], float] = time.time,
    preferred_port: int = PREFERRED_PORT,
) -> SignInResult:
    """Run the full sign-in: local callback, browser, code exchange and vault.

    Args:
        client: HTTP client.
        store: Vault where the tokens are saved.
        host_id: The `ext_agent_host_id` of this installation.
        client_id: ID issued on a previous sign-in; empty on the first sign-in.
        login_hint: Account email, to prefill.
        open_browser: Function that opens the URL in the browser.
        timeout_s: Maximum wait for the callback.
        cancel: Event that stops the wait.
        now: Clock (injectable in tests).
        preferred_port: Port tried first for the callback.

    Returns:
        The tokens (already saved), the email and the issued ID.

    Raises:
        AuthError: If any step fails (nothing is saved in that case).
    """
    discovery = discover(client)
    server = LoopbackServer(preferred_port)
    try:
        req = AuthRequest(
            client_id=client_id or DYNAMIC_CLIENT_ID, redirect_uri=server.redirect_uri
        )
        open_browser(authorize_url(req, host_id, login_hint or None))
        query = server.wait(timeout_s, cancel)
    finally:
        server.close()
    callback = parse_callback(query, req)
    result = exchange_code(client, req=req, callback=callback, discovery=discovery, now=now)
    store.set_chatgpt(result.tokens)
    return result
