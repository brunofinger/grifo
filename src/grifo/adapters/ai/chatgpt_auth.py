"""Login "Sign in with ChatGPT" para apps open-source (OAuth 2.0 + PKCE, cliente público).

Segue a documentação oficial em
https://developers.openai.com/siwc/token-sharing-open-source/sign-in (recurso em preview):

- O primeiro login usa `client_id=dynamic_agent_client` com `agent_name_hint` e
  `ext_agent_host_id`; o callback devolve o ID emitido (`oaiapp_…`) em `client_id`. Os
  logins seguintes usam o ID emitido, sem `agent_name_hint`.
- O callback é um servidor local em `127.0.0.1` (nunca `localhost`), que sobe antes de
  abrir o navegador. Só a porta pode variar entre tentativas.
- A troca do código usa o ID emitido, o `code_verifier` e o mesmo `redirect_uri`.
- O `id_token` é validado (assinatura pelo JWKS, emissor, audiência, expiração e `nonce`).
- O `refresh_token` muda a cada renovação; as renovações são feitas uma por vez.

Nenhum token aparece em logs, URLs ou mensagens de erro.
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
    """Falha no login ou na sessão do ChatGPT, com mensagem para o usuário."""


class SessionExpired(AuthError):
    """A sessão acabou de vez: é preciso entrar de novo.

    Attributes:
        reset_registration: Se o registro do app (o ID emitido) também ficou inválido e o
            próximo login deve começar do zero com `dynamic_agent_client`.
    """

    def __init__(self, message: str, reset_registration: bool = False):
        """Cria o erro.

        Args:
            message: Mensagem para o usuário.
            reset_registration: Se o ID emitido também deve ser descartado.
        """
        super().__init__(message)
        self.reset_registration = reset_registration


# --- PKCE e URL de autorização ---------------------------------------------------------


@dataclass(frozen=True)
class Pkce:
    """Par PKCE de uma tentativa de login.

    Attributes:
        verifier: Segredo aleatório que fica com o app.
        challenge: `base64url(sha256(verifier))`, sem `=`, enviado na autorização.
    """

    verifier: str
    challenge: str


def _b64url(data: bytes) -> str:
    """Codifica em base64url sem o preenchimento `=`.

    Args:
        data: Bytes a codificar.

    Returns:
        O texto codificado.
    """
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_pkce() -> Pkce:
    """Gera um par PKCE novo (S256).

    Returns:
        O verificador e o desafio.
    """
    verifier = secrets.token_urlsafe(64)
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return Pkce(verifier, challenge)


@dataclass(frozen=True)
class AuthRequest:
    """Uma tentativa de login em andamento.

    Attributes:
        client_id: `dynamic_agent_client` no primeiro login; depois, o ID emitido.
        redirect_uri: Endereço do callback local desta tentativa.
        state: Valor aleatório para conferir o callback.
        nonce: Valor aleatório que precisa voltar dentro do `id_token`.
        pkce: Par PKCE desta tentativa.
    """

    client_id: str
    redirect_uri: str
    state: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    nonce: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    pkce: Pkce = field(default_factory=make_pkce)

    @property
    def first_time(self) -> bool:
        """Se esta tentativa é o primeiro registro do app.

        Returns:
            `True` quando o `client_id` é `dynamic_agent_client`.
        """
        return self.client_id == DYNAMIC_CLIENT_ID


def authorize_url(req: AuthRequest, host_id: str, login_hint: str | None = None) -> str:
    """Monta o endereço que o navegador abre para o login.

    Args:
        req: A tentativa de login.
        host_id: O `ext_agent_host_id` estável desta instalação.
        login_hint: E-mail da conta, para pré-preencher nos logins seguintes.

    Returns:
        A URL completa de autorização.

    Raises:
        ValueError: Se `host_id` estiver vazio.
    """
    if not host_id.strip():
        raise ValueError("ext_agent_host_id vazio")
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
    """O que voltou no callback depois do login.

    Attributes:
        code: Código de autorização, trocado por tokens.
        client_id: ID emitido para esta instalação.
    """

    code: str
    client_id: str


def _first(query: dict[str, list[str]], name: str) -> str:
    """Pega o primeiro valor de um parâmetro da query.

    Args:
        query: Query já decodificada por `parse_qs`.
        name: Nome do parâmetro.

    Returns:
        O valor, ou `""` se faltar.
    """
    values = query.get(name)
    return values[0] if values else ""


def parse_callback(query_string: str, req: AuthRequest) -> CallbackResult:
    """Confere o callback e extrai o código e o ID emitido.

    Args:
        query_string: A parte depois do `?` no endereço do callback.
        req: A tentativa de login a que o callback deve corresponder.

    Returns:
        O código e o ID emitido.

    Raises:
        AuthError: Se o `state` não bater, se o login tiver sido negado ou se faltar o
            código ou o ID emitido.
    """
    query = parse_qs(query_string, keep_blank_values=True)
    if not secrets.compare_digest(_first(query, "state"), req.state):
        raise AuthError("Resposta de login inválida (state diferente). Tente de novo.")
    error = _first(query, "error")
    if error == "access_denied":
        raise AuthError("Login cancelado no navegador.")
    if error:
        raise AuthError(f"O login do ChatGPT falhou: {error}")
    code = _first(query, "code")
    if not code:
        raise AuthError("Resposta de login sem código. Tente de novo.")
    returned_id = _first(query, "client_id")
    if req.first_time:
        if not returned_id or returned_id == DYNAMIC_CLIENT_ID:
            raise AuthError("Registro do Grifo no ChatGPT incompleto. Tente de novo.")
        client_id = returned_id
    else:
        if returned_id and returned_id != req.client_id:
            raise AuthError("Resposta de login de outro registro. Tente de novo.")
        client_id = req.client_id
    return CallbackResult(code=code, client_id=client_id)


_PAGE = (
    "<!doctype html><html lang='pt-BR'><meta charset='utf-8'><title>Grifo</title>"
    "<body style='font-family:system-ui;text-align:center;padding-top:4em'>"
    "<h1>{title}</h1><p>{body}</p></body></html>"
)


class LoopbackServer:
    """Servidor HTTP local que recebe o callback do login.

    Escuta em `127.0.0.1`, na porta 1455 se estiver livre, senão numa porta livre
    qualquer. Responde uma página simples e guarda a primeira query recebida no caminho
    do callback; outros caminhos recebem 404 e são ignorados.

    Attributes:
        redirect_uri: O endereço a usar como `redirect_uri` nesta tentativa.
    """

    def __init__(self, preferred_port: int = PREFERRED_PORT):
        """Sobe o servidor numa thread.

        Args:
            preferred_port: Porta tentada primeiro.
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
        """Cria a classe que atende as requisições deste servidor.

        Returns:
            A classe de handler ligada a esta instância.
        """
        server = self

        class Handler(BaseHTTPRequestHandler):
            """Atende o callback e responde a página de conclusão."""

            def do_GET(self) -> None:  # noqa: N802 (nome exigido pelo http.server)
                """Recebe o callback; outros caminhos dão 404."""
                parts = urlsplit(self.path)
                if parts.path != CALLBACK_PATH:
                    self.send_error(404)
                    return
                ok = "code=" in parts.query and "error=" not in parts.query
                title = "Pronto!" if ok else "Login não concluído"
                body = (
                    "Pode fechar esta janela e voltar ao Grifo."
                    if ok
                    else "Volte ao Grifo para ver o que aconteceu."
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
                """Silencia o log padrão, que mostraria o código na URL.

                Args:
                    format: Formato da mensagem (ignorado).
                    *args: Valores da mensagem (ignorados).
                """

        return Handler

    def wait(self, timeout_s: float, cancel: threading.Event | None = None) -> str:
        """Espera o callback chegar.

        Args:
            timeout_s: Tempo máximo de espera, em segundos.
            cancel: Evento que, quando ligado, interrompe a espera.

        Returns:
            A query string recebida.

        Raises:
            AuthError: Se o tempo acabar ou o login for cancelado.
        """
        deadline = time.monotonic() + timeout_s
        while not self._received.wait(0.1):
            if cancel is not None and cancel.is_set():
                raise AuthError("Login cancelado.")
            if time.monotonic() >= deadline:
                raise AuthError("Tempo de login esgotado. Tente de novo.")
        return self._query or ""

    def close(self) -> None:
        """Para o servidor e libera a porta."""
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


# --- descoberta, id_token e tokens -------------------------------------------------------


def _get_json(client: httpx.Client, url: str) -> dict[str, Any]:
    """Faz um GET e devolve o JSON.

    Args:
        client: Cliente HTTP.
        url: Endereço.

    Returns:
        O objeto JSON da resposta.

    Raises:
        AuthError: Em falha de rede, status diferente de 2xx ou corpo que não é objeto.
    """
    try:
        response = client.get(url, timeout=HTTP_TIMEOUT_S)
    except httpx.HTTPError:
        raise AuthError(
            "Não foi possível falar com o login do ChatGPT. Verifique a internet."
        ) from None
    if not response.is_success:
        raise AuthError(f"O login do ChatGPT respondeu com erro {response.status_code}.")
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise AuthError("Resposta inválida do login do ChatGPT.")
    return data


def discover(client: httpx.Client) -> dict[str, Any]:
    """Lê a configuração OpenID do login do ChatGPT.

    Args:
        client: Cliente HTTP.

    Returns:
        O documento de descoberta (`issuer`, `jwks_uri`, `revocation_endpoint`, …).

    Raises:
        AuthError: Se não for possível ler ou se faltar `issuer` ou `jwks_uri`.
    """
    data = _get_json(client, DISCOVERY_URL)
    if not isinstance(data.get("issuer"), str) or not isinstance(data.get("jwks_uri"), str):
        raise AuthError("Configuração do login do ChatGPT incompleta.")
    return data


def verify_id_token(
    id_token: str, *, jwks: dict[str, Any], issuer: str, client_id: str, nonce: str
) -> dict[str, Any]:
    """Valida o `id_token` e devolve seus dados.

    Confere a assinatura pelo JWKS, o emissor, a audiência (o ID emitido), a expiração e
    o `nonce` desta tentativa.

    Args:
        id_token: O token OpenID recebido.
        jwks: Conjunto de chaves públicas (`{"keys": [...]}`).
        issuer: Emissor esperado.
        client_id: ID emitido, que deve ser a audiência.
        nonce: `nonce` enviado na autorização.

    Returns:
        As declarações (claims) do token.

    Raises:
        AuthError: Se qualquer conferência falhar.
    """
    try:
        kid = jwt.get_unverified_header(id_token).get("kid")
        key_set = jwt.PyJWKSet.from_dict(jwks)
        key = next((k for k in key_set.keys if kid is None or k.key_id == kid), None)
        if key is None:
            raise AuthError("Chave de assinatura do login desconhecida. Tente de novo.")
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
        raise AuthError("Resposta de login inválida (id_token). Tente de novo.") from None
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise AuthError("Resposta de login inválida (nonce). Tente de novo.")
    return claims


def _oauth_error_code(response: httpx.Response) -> str:
    """Extrai o código de erro OAuth de uma resposta.

    Args:
        response: Resposta do endpoint de tokens.

    Returns:
        O código (`error` ou `error.code`), ou `""` se não houver.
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
    """Envia um formulário ao endpoint de tokens.

    Args:
        client: Cliente HTTP.
        form: Campos do formulário.

    Returns:
        A resposta, qualquer que seja o status.

    Raises:
        AuthError: Em falha de rede.
    """
    try:
        return client.post(TOKEN_URL, data=form, timeout=HTTP_TIMEOUT_S)
    except httpx.HTTPError:
        raise AuthError(
            "Não foi possível falar com o login do ChatGPT. Verifique a internet."
        ) from None


def _token_json(response: httpx.Response) -> dict[str, Any]:
    """Lê o JSON de uma resposta de tokens bem-sucedida.

    Args:
        response: Resposta 2xx do endpoint de tokens.

    Returns:
        O objeto JSON.

    Raises:
        AuthError: Se o corpo não for um objeto com `access_token` e `expires_in`.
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
        raise AuthError("Resposta inválida do login do ChatGPT.")
    return data


@dataclass(frozen=True)
class SignInResult:
    """Resultado de um login bem-sucedido.

    Attributes:
        tokens: Os tokens, já salvos no cofre.
        email: E-mail da conta (pode ser vazio).
        client_id: ID emitido, para guardar nas configurações.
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
    """Troca o código de autorização por tokens e valida o `id_token`.

    Args:
        client: Cliente HTTP.
        req: A tentativa de login (dá o `code_verifier`, o `redirect_uri` e o `nonce`).
        callback: O que voltou no callback.
        discovery: Documento de descoberta (para o JWKS e o emissor).
        now: Relógio (injetável nos testes).

    Returns:
        Os tokens, o e-mail e o ID emitido.

    Raises:
        AuthError: Se a troca falhar, se o `id_token` for inválido, se faltar o
            `refresh_token` ou se o uso do plano não tiver sido autorizado.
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
        raise AuthError(f"O login do ChatGPT falhou ({code}). Tente de novo.")
    data = _token_json(response)
    scope = data.get("scope") if isinstance(data.get("scope"), str) else ""
    if PLAN_SCOPE not in scope.split():
        raise AuthError("Você não autorizou o uso do plano do ChatGPT no Grifo.")
    id_token = data.get("id_token")
    refresh_token = data.get("refresh_token")
    if not isinstance(id_token, str) or not isinstance(refresh_token, str):
        raise AuthError("Resposta inválida do login do ChatGPT.")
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
    """Renova o `access_token` usando o `refresh_token`.

    Args:
        client: Cliente HTTP.
        tokens: Tokens atuais (o `client_id` emitido vai junto).
        now: Relógio (injetável nos testes).

    Returns:
        Os tokens novos, com o `refresh_token` substituto. Campos que a resposta não
        trouxer (`id_token`, `scope`) ficam como estavam.

    Raises:
        SessionExpired: Se o servidor disser que a sessão ou o registro acabaram.
        AuthError: Em falha de rede, erro temporário ou resposta inválida (os tokens
            continuam válidos para tentar de novo).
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
            raise SessionExpired("Sua sessão do ChatGPT expirou. Entre de novo em Configurações.")
        if code == "invalid_client":
            raise SessionExpired(
                "O registro do Grifo no ChatGPT não vale mais. Entre de novo em Configurações.",
                reset_registration=True,
            )
        raise AuthError(
            f"Não foi possível renovar a sessão do ChatGPT (erro {response.status_code})."
        )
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
    """Mantém o `access_token` válido, renovando uma vez por vez.

    O `refresh_token` muda a cada renovação; duas renovações ao mesmo tempo invalidariam a
    sessão (`refresh_token_reused`). Por isso tudo passa por um lock.
    """

    def __init__(
        self,
        store: SecretStore,
        client: httpx.Client,
        now: Callable[[], float] = time.time,
        margin_s: float = REFRESH_MARGIN_S,
    ):
        """Cria a sessão.

        Args:
            store: Cofre onde ficam os tokens.
            client: Cliente HTTP.
            now: Relógio (injetável nos testes).
            margin_s: Renova quando faltar menos que isso para expirar.
        """
        self._store = store
        self._client = client
        self._now = now
        self._margin_s = margin_s
        self._lock = threading.Lock()

    def _renew(self, tokens: ChatGPTTokens) -> ChatGPTTokens:
        """Renova e salva; se a sessão acabou, apaga os tokens.

        Args:
            tokens: Tokens atuais.

        Returns:
            Os tokens renovados.

        Raises:
            SessionExpired: Se a sessão acabou (os tokens são apagados do cofre).
        """
        try:
            fresh = refresh(self._client, tokens, self._now)
        except SessionExpired:
            self._store.set_chatgpt(None)
            raise
        self._store.set_chatgpt(fresh)
        return fresh

    def signed_in(self) -> bool:
        """Diz se há login salvo, sem renovar nada.

        Returns:
            `True` se o cofre tem tokens do ChatGPT.
        """
        return self._store.get_chatgpt() is not None

    def clear(self) -> None:
        """Apaga os tokens locais (a sessão foi recusada de vez pela API)."""
        with self._lock:
            self._store.set_chatgpt(None)

    def tokens(self) -> ChatGPTTokens | None:
        """Devolve tokens válidos, renovando antes se estiverem para expirar.

        Returns:
            Os tokens, ou `None` se não houver login.

        Raises:
            SessionExpired: Se a sessão acabou.
            AuthError: Se a renovação falhar por um motivo temporário.
        """
        with self._lock:
            current = self._store.get_chatgpt()
            if current is None:
                return None
            if current.expires_at - self._now() >= self._margin_s:
                return current
            return self._renew(current)

    def force_refresh(self, rejected_access_token: str) -> ChatGPTTokens | None:
        """Renova depois que a API recusou um `access_token` (401).

        Se outra thread já renovou enquanto esta esperava o lock, devolve os tokens novos
        sem renovar de novo.

        Args:
            rejected_access_token: O token que recebeu 401.

        Returns:
            Os tokens renovados, ou `None` se não houver login.

        Raises:
            SessionExpired: Se a sessão acabou.
            AuthError: Se a renovação falhar por um motivo temporário.
        """
        with self._lock:
            current = self._store.get_chatgpt()
            if current is None:
                return None
            if current.access_token != rejected_access_token:
                return current
            return self._renew(current)


def revoke(client: httpx.Client, store: SecretStore) -> None:
    """Sai da conta: revoga o `refresh_token` e apaga os tokens locais.

    Os tokens locais são apagados mesmo se a revogação falhar (ela é registrada no log,
    sem o token).

    Args:
        client: Cliente HTTP.
        store: Cofre com os tokens.
    """
    tokens = store.get_chatgpt()
    store.set_chatgpt(None)
    if tokens is None:
        return
    try:
        endpoint = discover(client).get("revocation_endpoint")
        if not isinstance(endpoint, str):
            log.warning("Login do ChatGPT sem revocation_endpoint; token não revogado")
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
            log.warning("Revogação do token do ChatGPT falhou: HTTP %s", response.status_code)
    except (AuthError, httpx.HTTPError) as exc:
        log.warning("Revogação do token do ChatGPT falhou: %s", type(exc).__name__)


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
    """Faz o login completo: callback local, navegador, troca do código e cofre.

    Args:
        client: Cliente HTTP.
        store: Cofre onde os tokens são salvos.
        host_id: O `ext_agent_host_id` desta instalação.
        client_id: ID emitido num login anterior; vazio no primeiro login.
        login_hint: E-mail da conta, para pré-preencher.
        open_browser: Função que abre a URL no navegador.
        timeout_s: Tempo máximo de espera pelo callback.
        cancel: Evento que interrompe a espera.
        now: Relógio (injetável nos testes).
        preferred_port: Porta tentada primeiro para o callback.

    Returns:
        Os tokens (já salvos), o e-mail e o ID emitido.

    Raises:
        AuthError: Se qualquer etapa falhar (nada é salvo nesse caso).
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
