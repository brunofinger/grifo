# Technical plan — Grifo first version

## Stack
| Part | Choice |
|---|---|
| Language | Python 3.12 |
| Interface | PySide6 (Qt 6) |
| Project and dependencies | uv (`pyproject.toml`, `uv.lock`) |
| HTTP (AI and OAuth) | httpx (including SSE reading with `client.stream`) |
| `id_token` validation | PyJWT + cryptography (RS256 via the JWKS) |
| AI — default provider | **ChatGPT**: "Sign in with ChatGPT" (OAuth 2.0 + PKCE, open-source app) and the Responses API using the user's plan |
| AI — alternative provider | **OpenAI-compatible API** (chat completions): OpenAI with a key, OpenRouter, Ollama, LM Studio |
| Secrets (tokens, key) | file encrypted with Windows DPAPI (`CryptProtectData` via ctypes); API key also from the `GRIFO_AI_API_KEY` variable |
| Windows (shortcut, keyboard, focus) | ctypes over the Win32 API (`RegisterHotKey`, `SendInput`, `GetAsyncKeyState`) |
| Tests | pytest + pytest-qt (Qt `offscreen`) |
| Lint/format | ruff |
| Executable | PyInstaller (`--onedir`, `--windowed`) |

## Architecture
A single process (one `.exe`), in layers. Dependencies point inward:

```
ui  →  services  →  core  ←  adapters
app.py (composition root) wires the real adapters into the services
```

| Layer | Contents | Must not import |
|---|---|---|
| `core/` | pure rules: actions, prompts, search, executor, interfaces (`ports.py`) | PySide6, httpx, ctypes/winreg, adapters, services, ui |
| `adapters/` | disk (config, vault), AI (ChatGPT, compatible), Windows | PySide6, services, ui; ctypes/winreg only in `adapters/windows/` |
| `services/` | what the interface calls: run action, copy, replace, sign-in, models, save | ui, ctypes/winreg |
| `ui/` | Qt windows: palette (pop-up), settings (control panel), tray | httpx, ctypes/winreg, adapters |
| `app.py` | wires everything: picks the real adapters and hands them to the services and the UI | — |

The rules are checked by `tests/test_architecture.py`, which also requires a docstring on
every module, class and function.

## Structure
```
src/grifo/
  __init__.py, __main__.py
  app.py                    # composition root + command line
  core/
    ports.py                # Protocols: Cipher, Provider, Desktop
    actions.py              # Action, results, ActionError, default_actions, run_local
    prompts.py              # prompt_for
    textfilter.py           # normalize, filter_actions
    executor.py             # execute(key, text, languages, provider)
  adapters/
    storage/
      config.py             # Settings + JSON
      vault.py              # SecretStore (encrypted vault)
    ai/
      factory.py            # get_provider(settings, store, client)
      compatible.py         # CompatibleProvider (chat completions)
      chatgpt_auth.py       # Sign in with ChatGPT (OAuth + PKCE)
      chatgpt.py            # ChatGPTProvider (Responses API)
    windows/                # imported only on Windows
      win32.py              # DPAPI, SendInput, clipboard, HotkeyListener, registry
      hotkey.py             # parse_hotkey (pure, importable on any platform)
    selection.py            # capture_selection(desktop)
    replace.py              # replace_with(desktop, text, hide)
  services/
    palette_service.py      # actions, run, copy, replace, open URL
    settings_service.py     # load/save, sign in/out, models, test connection
    worker.py               # runs services on the QThreadPool and returns via signal
  ui/
    common/                 # theme and shared widgets
    palette/                # pop-up: window.py, action_list.py, result_view.py
    settings/               # control panel: window.py, ai_section.py,
                            #   general_section.py, chatgpt_welcome.py
    tray.py
tests/                      # mirrors src/grifo: tests/core, tests/adapters, tests/services, tests/ui
  test_architecture.py      # layers + docstrings
packaging/grifo.spec        # PyInstaller
scripts/test-windows.ps1    # tests that only run on Windows
```

Golden rules:
- **Everything that touches Windows lives in `adapters/windows/`**, behind the `Desktop`
  Protocol. Everything else receives the implementations as parameters; tests use fakes. So
  everything runs on WSL.
- **Network only through an injected `httpx.Client`.** Tests use `httpx.MockTransport`; no
  test reaches the internet, opens a browser or uses a real account/key.

## Quality
- **Google-style docstrings** on every module, class and function (private ones included),
  with `Args`, `Returns`, `Raises` and `Attributes` where they apply. ruff (`D` + `DOC`,
  google convention) and `test_architecture.py` fail if one is missing.
- **All new code comes with unit tests.** Minimum coverage 90% (`pytest-cov`,
  `fail_under = 90`, with branches); only `adapters/windows/win32.py` is excluded from
  measurement, and its tests run on Windows (`scripts/test-windows.ps1`).
- **Every bug found gets a regression test** that fails before the fix and passes after,
  in the same commit as the fix, named `test_bug_<short_description>`.

## Main flow
1. `HotkeyListener` receives `WM_HOTKEY` on its own thread and calls `on_triggered`; `app.py`
   turns that into a Qt signal, which Qt delivers on the main thread.
2. `app.on_hotkey()`: `text = capture_selection(desktop)`; opens the `PaletteWindow` near the
   cursor.
3. The user picks an action → `Worker` runs `executor.execute(...)` on the `QThreadPool` with
   the configured provider → result via signal → `ResultView`.
4. Copy → `QGuiApplication.clipboard().setText`; Replace → `replace_with(desktop, text)`;
   `OpenUrl` → `QDesktopServices.openUrl` and close.

## Modules

### adapters/storage/config.py
`ext_agent_host_id` is `urn:uuid:<uuid4>`, generated once (OpenAI rejects a bare UUID with
400 `invalid_authorize_request`); a bare UUID saved by an older version is upgraded on load,
keeping the same UUID.

```python
@dataclass
class Settings:
    ai_provider: str = "chatgpt"                    # "chatgpt" | "compatible"
    chatgpt_model: str = ""                          # slug chosen from the model list
    chatgpt_email: str = ""                          # only to show "Signed in as …"
    chatgpt_welcome_shown: bool = False
    ext_agent_host_id: str = ""                      # uuid4 generated on first run, never changes
    ai_base_url: str = "https://api.openai.com/v1"   # compatible provider
    ai_model: str = ""                               # compatible provider
    languages: list[str] = field(default_factory=lambda: ["English", "Spanish", "Portuguese (Brazil)"])
    hotkey: str = "ctrl+alt+space"
    start_with_windows: bool = False

def config_path() -> Path            # %APPDATA%\Grifo\config.json (or ~/.config/grifo outside Windows)
def load(path: Path | None = None) -> Settings   # missing/invalid → defaults; unknown keys ignored;
                                                 # invalid ai_provider → "chatgpt"; generates ext_agent_host_id if empty
def save(s: Settings, path: Path | None = None) -> None   # creates the folder; UTF-8 JSON, indent 2, atomic write
```
No secret goes into `config.json`.

### adapters/storage/vault.py
A single file `%APPDATA%\Grifo\vault.bin` holding JSON encrypted with Windows DPAPI (only
the same Windows user can decrypt it). Why not the Credential Manager: it limits each secret
to 2,560 bytes, and ChatGPT tokens (JWT) can exceed that.
```python
class Cipher(Protocol):
    def protect(self, data: bytes) -> bytes: ...
    def unprotect(self, data: bytes) -> bytes: ...

@dataclass
class ChatGPTTokens:
    client_id: str          # the issued ID (oaiapp_…), never "dynamic_agent_client"
    access_token: str
    refresh_token: str
    id_token: str
    expires_at: float       # epoch seconds (now + expires_in)
    scope: str

class SecretStore:
    def __init__(self, path: Path, cipher: Cipher): ...
    def get_api_key(self, environ=os.environ) -> str   # GRIFO_AI_API_KEY (stripped) first; else the saved one; else ""
    def api_key_from_env(self, environ=os.environ) -> str | None
    def set_api_key(self, key: str) -> None            # empty → delete
    def get_chatgpt(self) -> ChatGPTTokens | None
    def set_chatgpt(self, tokens: ChatGPTTokens | None) -> None   # None → delete
```
- Atomic write (temporary file + `os.replace`). A corrupted file, or one that does not
  decrypt → treated as empty with a logged warning, never an exception.
- Only `GRIFO_AI_API_KEY` is read from the environment (not `OPENAI_API_KEY`).
- Real `Cipher`: `adapters/windows/win32.py` (DPAPI). Outside Windows (development only):
  `PlainCipher`, which does not encrypt and writes with 0600 permissions. Tests use a
  reversible fake cipher and check that the plain text does not appear in the file.
- Tokens never appear in logs, error messages or URLs.

### core/actions.py
```python
class Kind(StrEnum): LOCAL = "local"; AI = "ai"; OPEN_URL = "open_url"

@dataclass(frozen=True)
class Action: key: str; name: str; description: str; kind: Kind

@dataclass(frozen=True)
class TextResult: value: str
@dataclass(frozen=True)
class LabeledText: label: str; value: str
@dataclass(frozen=True)
class MultiResult: items: list[LabeledText]
@dataclass(frozen=True)
class OpenUrlResult: url: str

class ActionError(Exception):
    def __init__(self, message: str, kind: str = "generic"): ...
    # kind: "generic" | "not_configured" | "sign_in" | "usage_limit"
    # the UI uses kind to pick the button (Open Settings / Sign in / Manage usage)

def default_actions(languages: list[str]) -> list[Action]
def run_local(key: str, text: str) -> TextResult | OpenUrlResult
def remove_line_breaks(text: str) -> str
def search_url(text: str) -> str
```
Order of `default_actions` (key · name · description):
1. `ai_fix` · Fix text · Fixes spelling and grammar
2. for each language `L`: `ai_translate:L` · Translate to L · AI translation
3. `ai_translate_all` · Translate to all languages · One translation per language
   — only when there are 2 or more languages
4. `ai_improve` · Improve text · Makes the text clearer
5. `ai_formal` · More formal · Rewrites in a formal tone
6. `ai_casual` · More casual · Rewrites in a casual tone
7. `ai_summarize` · Summarize · Short summary
8. `ai_explain` · Explain · Explains in plain language
9. `uppercase` · Uppercase · Converts to UPPERCASE (LOCAL)
10. `lowercase` · Lowercase · Converts to lowercase (LOCAL)
11. `remove_line_breaks` · Remove line breaks · Joins the lines into one paragraph (LOCAL)
12. `web_search` · Search Google · Opens the search in the browser (OPEN_URL)

Rules: `remove_line_breaks` replaces any run of whitespace (`\r\n`, `\n`, `\r`, tabs,
spaces) with a single space and applies `strip()`. `search_url` =
`https://www.google.com/search?q=` + `urllib.parse.quote_plus`.

### core/prompts.py
```python
@dataclass(frozen=True)
class Prompt: instructions: str; user: str
def prompt_for(key: str, text: str) -> Prompt | None
```
`instructions` is always:
`"You are a writing assistant. Reply only with the requested text, without explanations, quotes or markdown, unless the instruction asks otherwise."`
`user` = the action's instruction + `\n"""\n<text>\n"""`:
- `ai_fix`: "Fix the spelling, typos, accents and grammar of the text below. Keep the language, tone, formatting and line breaks. If there are no mistakes, return the text unchanged."
- `ai_translate:L`: "Translate the text below into L. Keep the formatting and line breaks."
- `ai_improve`: "Rewrite the text below to make it clearer and more fluent, in the same language and with the same meaning."
- `ai_formal`: "Rewrite the text below in a formal, professional tone, in the same language."
- `ai_casual`: "Rewrite the text below in a casual, friendly tone, in the same language."
- `ai_summarize`: "Summarize the text below in up to 3 sentences, in the same language as the text."
- `ai_explain`: "Explain the text below in plain language, in up to 5 sentences, in the same language as the text."
- Other keys → `None`.

### core/ports.py (Provider) and adapters/ai/factory.py
```python
class Provider(Protocol):
    name: str                                   # "ChatGPT" | "Compatible API"
    def check_ready(self) -> None: ...          # raises ActionError if it cannot be called
    def complete(self, prompt: Prompt) -> str: ...
    def test_connection(self) -> str: ...       # "Connection OK"

def get_provider(settings, store: SecretStore, client: httpx.Client | None = None) -> Provider
```

### adapters/ai/compatible.py — OpenAI-compatible API (chat completions)
`CompatibleProvider(base_url, model, api_key: Callable[[], str], client=None)` — the key is
read on every call (environment variable or vault); without `client`, each call creates and
closes its own `httpx.Client`. Pure functions: `endpoint`, `build_body(model, prompt)`,
`parse_response`.
- `check_ready`: empty `ai_base_url` or `ai_model` →
  `ActionError("Set up the AI in Settings", kind="not_configured")`. An empty key is
  accepted (Ollama).
- `endpoint(base_url)`: strips the trailing `/` and appends `/chat/completions` (kept if
  already present).
- Body: `{"model", "messages": [{"role":"system","content":instructions},{"role":"user","content":user}], "temperature": 0.2, "stream": False}`.
- `Authorization: Bearer <key>` only with a non-empty key (`api_key()`, which the factory
  wires to `store.get_api_key`).
- Response: 2xx → `choices[0].message.content.strip()`; empty → "The AI returned an empty
  response"; non-JSON → "Invalid response from the AI"; any other status → "The AI returned
  error <status>: <error.message or first 200 characters>".
- 30 s timeout → "The AI did not respond within 30 s"; connection error → "Could not connect
  to the AI: <error>".

### adapters/ai/chatgpt_auth.py — Sign in with ChatGPT (open-source app)
Based on the official documentation (`developers.openai.com/siwc/token-sharing-open-source/…`):
```python
AUTHORIZE_URL = "https://auth.openai.com/api/accounts/authorize"
TOKEN_URL     = "https://auth.openai.com/api/accounts/oauth/token"
DISCOVERY_URL = "https://auth.openai.com/.well-known/openid-configuration"   # revocation_endpoint
RESOURCE      = "https://api.openai.com/v1"
SCOPE         = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
DYNAMIC_CLIENT_ID = "dynamic_agent_client"
APP_NAME      = "Grifo"
PLAN_SCOPE    = "chatgpt.tokens.use.direct"

@dataclass(frozen=True)
class Pkce: verifier: str; challenge: str
def make_pkce() -> Pkce                     # random verifier (secrets.token_urlsafe(64)); challenge = base64url(sha256), no "="
def authorize_url(*, client_id, redirect_uri, state, nonce, pkce, host_id, first_time: bool,
                  login_hint: str | None = None) -> str
def parse_callback(path: str, expected_state: str) -> str   # returns the code; mismatched state or error=… → AuthError
def exchange_code(client, *, client_id, code, verifier, redirect_uri) -> tuple[ChatGPTTokens, str]  # (tokens, email from the id_token)
def refresh(client, tokens: ChatGPTTokens) -> ChatGPTTokens
def revoke(client, tokens: ChatGPTTokens) -> None
def sign_in(client, store, settings, open_browser, timeout_s=300) -> ChatGPTTokens   # orchestrates everything

class AuthError(Exception): ...
class SessionExpired(AuthError): ...        # must sign in again
```
Rules:
- `authorize_url`: `response_type=code`, `client_id`, `redirect_uri`, `scope=SCOPE`,
  `resource=RESOURCE`, `state`, `nonce`, `code_challenge`, `code_challenge_method=S256`,
  `ext_agent_host_id=<settings.ext_agent_host_id>`; the **first time**
  `client_id=dynamic_agent_client` and `agent_name_hint=Grifo`; afterwards, the issued
  `client_id`, without `agent_name_hint`, with `login_hint=<email>` when available.
- Local callback: `http.server` on a thread at `127.0.0.1` (never `localhost`), path
  `/auth/callback`. Preferred port `1455`; if taken, a free port (only the port may vary).
  The server starts **before** the browser opens. It answers with a simple "Done!" page
  ("You can close this window and go back to Grifo.") and shuts down. 5 min timeout →
  `AuthError("Sign-in timed out. Try again.")`.
- `exchange_code`: form POST to `TOKEN_URL` with `grant_type=authorization_code`,
  `client_id`, `code`, `code_verifier`, the **same** `redirect_uri` and `resource`. The
  issued `client_id` (`oaiapp_…`) comes in the callback of the first registration and is
  kept in `ChatGPTTokens.client_id`. If the returned `scope` does not contain
  `chatgpt.tokens.use.direct` →
  `AuthError("You did not allow Grifo to use your ChatGPT plan.")`.
  The `id_token` is **validated** (required by the official docs): RS256 signature via the
  JWKS at the discovery `jwks_uri`, issuer, audience = issued ID, expiration and this
  attempt's `nonce` (PyJWT with `cryptography`). The email comes from the validated claims.
- The issued ID is kept in `Settings.chatgpt_client_id` (it is not a secret), so it survives
  a sign-out or an expired session; the re-authorization callback may omit `client_id`, and a
  `client_id` different from the pending one is rejected. `invalid_client` on refresh
  discards the registration (`SessionExpired(reset_registration=True)`) and the next sign-in
  starts over with `dynamic_agent_client`.
- `Session(store, client)` keeps the `access_token` valid: `tokens()` refreshes when less
  than 120 s remain; `force_refresh(rejected_token)` refreshes after a 401, without
  refreshing again if another thread already did. An expired session deletes the tokens; a
  temporary error keeps them.
- `refresh`: form POST `grant_type=refresh_token`, issued `client_id`, `refresh_token`,
  `resource`; no `scope`. **Always** stores the new `refresh_token`. Errors `invalid_grant`,
  `invalid_refresh_token`, `token_expired`, `refresh_token_expired`,
  `refresh_token_invalidated`, `refresh_token_reused` → `SessionExpired`; network failure or
  5xx → `AuthError` without deleting the tokens.
- A `threading.Lock` ensures one refresh at a time (token rotation does not tolerate races).
- `revoke` (Sign out button): reads `revocation_endpoint` from the discovery and sends a form
  POST with `token=<refresh_token>`, `token_type_hint=refresh_token`, `client_id`. An empty
  200 = ok. Then deletes the local tokens even if revocation fails due to the network (and
  logs a warning).

### adapters/ai/chatgpt.py — Responses API with the ChatGPT plan
```python
class ChatGPTProvider:
    def __init__(self, model: str, session: Session, client: httpx.Client, sleep=time.sleep): ...
    def list_models(self) -> list[tuple[str, str]]   # [(slug, display_name)] with visibility == "list"
```
- Tokens come from T6's `Session` (refresh and lock live there); `get_provider` builds
  `Session(store, client)`.
- `check_ready`: no tokens → `ActionError("Sign in with ChatGPT in Settings", kind="sign_in")`;
  no `chatgpt_model` → `ActionError("Choose a ChatGPT model in Settings", kind="not_configured")`.
- Before each call: if `expires_at - now() < 120` → `refresh` and save. `SessionExpired`
  → deletes the tokens and `ActionError("Your ChatGPT session expired. Sign in again in Settings", kind="sign_in")`.
- `complete`: `POST https://api.openai.com/v1/responses`, `Authorization: Bearer <access>`,
  `Content-Type: application/json`, body
  `{"model": chatgpt_model, "instructions": prompt.instructions, "input": [{"role": "user", "content": prompt.user}], "store": False, "stream": True}`.
  Do **not** send `temperature`, `max_output_tokens`, `metadata`, `user`, or messages with
  `role: system`. Reads the SSE with `client.stream(...)`: joins the `delta`s from
  `response.output_text.delta`; success **only** with `response.completed`;
  `response.failed`, `response.incomplete` or `error` → error. Empty response → "The AI
  returned an empty response". 60 s total timeout.
- 401 on the first attempt → one refresh and one retry; another 401 → expired session.
- Error map (code in `error.code`, in the HTTP body or in the `response.failed` event):
  - `subscription_sharing_usage_limit_exceeded` (429) →
    `ActionError("Your ChatGPT plan usage limit was reached", kind="usage_limit")`
  - `subscription_sharing_user_not_eligible` (403) → "Your ChatGPT account can't use its plan in Grifo"
  - `subscription_sharing_usage_unavailable` / `subscription_sharing_user_unavailable` (503) →
    one retry after 1 s; then "ChatGPT plan usage is unavailable right now. Try again"
  - `subscription_sharing_unsupported_capability` (400) → "Feature not supported by the plan: <error.param>"
  - `subscription_sharing_invalid_user` (401) → expired session (kind="sign_in")
  - `{"detail": "..."}` body before the stream → "ChatGPT refused the request: <detail>"
  - others → "ChatGPT returned error <status>: <message>"
- `list_models`: `GET https://api.openai.com/v1/models` with the token; the response has
  `models` with `slug`, `display_name`, `visibility`; keeps only `visibility == "list"`.
  Never hard-code a model name.
- `test_connection`: `complete(Prompt(instructions=..., user="Reply only: OK"))` → "Connection OK".

### core/executor.py
`execute(key, text, languages, provider) -> TextResult | MultiResult | OpenUrlResult`
(takes `languages` rather than `Settings`, because the core does not import adapters;
`provider` may be `None`, in which case only local actions work)
- Empty/whitespace-only text → `ActionError("No text selected")`; unknown key →
  `ActionError("Unknown action: <key>")`.
- Keys with a `prompt_for` → `provider.check_ready()` → `provider.complete` → `TextResult`.
- `ai_translate_all` → `check_ready()` once; one call per language in parallel
  (`ThreadPoolExecutor`, at most 4 at a time), in list order; no languages →
  `ActionError("Add languages in Settings", kind="not_configured")`; an unexpected exception
  in one language becomes "Error: unexpected failure"; a failure in one language becomes
  `"Error: <message>"` in that item only. If **all** fail with `usage_limit` or `sign_in`,
  that `ActionError` is propagated (so the UI shows the right button).
- Everything else → `run_local`.

### core/textfilter.py
`normalize(s)`: lowercase + strip accents (`unicodedata` NFD, drop category `Mn`).
`filter_actions(actions, query)`: empty query → all in order; otherwise those where
`normalize(query.strip())` is contained in `normalize(name + " " + description)`.

### adapters/windows/
```python
class Desktop(Protocol):
    def get_clipboard(self) -> str | None: ...
    def set_clipboard(self, text: str) -> None: ...
    def clear_clipboard(self) -> None: ...
    def clipboard_sequence(self) -> int: ...  # GetClipboardSequenceNumber
    def modifiers_down(self) -> bool: ...  # Ctrl/Alt/Shift/Win still pressed?
    def send_copy(self) -> None: ...  # Ctrl+C via SendInput
    def send_paste(self) -> None: ...  # Ctrl+V via SendInput
    def sleep(self, ms: int) -> None: ...
```
`win32.py` also implements `DpapiCipher` (`CryptProtectData`/`CryptUnprotectData` via
ctypes, user scope). The `HKCU\...\Run` entry lives in `autostart.py`, which takes the
registry module as a parameter so it is tested with a fake `winreg` on any system.
- `hotkey.parse_hotkey("ctrl+alt+space") -> (modifiers, vk)`: accepts ctrl, alt, shift, win,
  letters, digits, F1–F24, space, enter, tab; invalid → `ValueError`. Always `MOD_NOREPEAT`.
- `win32.HotkeyListener(on_triggered, on_failed)`: `start(hotkey) -> bool`, `stop()`. It runs
  `RegisterHotKey` and a `GetMessageW` loop on its own thread; `stop` posts `WM_QUIT`. When
  `RegisterHotKey` fails it calls `on_failed(message)` (shortcut taken → tray notification).
  It takes plain callbacks, not Qt signals, because adapters must not import PySide6
  (`test_architecture.py`); `app.py` bridges the callbacks to Qt signals.
- `win32.Win32Desktop` implements `Desktop` (`CF_UNICODETEXT`, `GetClipboardSequenceNumber`,
  `GetAsyncKeyState`, `SendInput`). Its writes also set the clipboard formats that keep them out
  of clipboard history (Win+V) and cloud sync.
- `autostart.autostart_enabled()` / `set_autostart(enabled, command)`: the `Grifo` value in
  `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`.
- Packaging: `packaging/grifo.spec` (PyInstaller one-folder, windowed, `grifo.ico`) drops Qt
  parts Grifo never uses; `scripts/build-windows.ps1` exports the runtime pins from
  `uv.lock`, builds in `%TEMP%` (fast even from a WSL share) and copies `dist\Grifo` back.

### adapters/selection.py
`capture_selection(desktop, timeout_ms=400) -> str`:
1. waits up to 500 ms for the modifiers to be released (otherwise Ctrl+C becomes Ctrl+Alt+C);
2. `old = get_clipboard()`; `seq = clipboard_sequence()`;
3. `send_copy()`; waits (20 ms steps) until `clipboard_sequence() != seq` or timeout;
4. if it changed, `text = get_clipboard() or ""`, otherwise `""`;
5. restores: `old` not `None` → `set_clipboard(old)`, otherwise `clear_clipboard()`;
6. returns `text`.

### adapters/replace.py
`replace_with(desktop, text, hide)`: `old = get_clipboard()`; `set_clipboard(text)`;
`hide()` (closes the palette); `sleep(150)`; `send_paste()`; `sleep(400)`; restores `old` as
above. Empty → `ActionError("Nothing to replace")`.

### ui/palette/ (pop-up)
`PaletteWindow(QWidget)`: `Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint`,
560×440, placed near the cursor within the screen; closes on focus loss or Esc.
- List state: `QLineEdit` (focused, placeholder "Search actions…"), text strip (first 60
  characters + "…" and "· N characters"), `QListWidget` with name + description + an "AI"
  tag, first item selected, arrows/Enter/double-click, empty state
  "No actions found for “<query>”", and with no text:
  "No text selected — select some text and press the shortcut again." (does not run).
- Footer: with the ChatGPT provider signed in, "Using ChatGPT plan · Manage usage" (link to
  `https://chatgpt.com/settings/usage`), required by OpenAI's guidelines; with the compatible
  provider, "AI: <model>".
- Running: the item shows "Thinking…" (AI) or "Running…" and ignores new clicks.
- Receives by injection: `actions`, `run(key, text)`, `copy(text)`, `replace(text)`,
  `open_url(url)`, `open_settings()`, `footer_text` — so it can be tested without Windows or
  network.
- `services/palette_service.PaletteService(settings, store, desktop, client)`: `actions()`,
  `run(key, text)` (blocking; the worker calls it), `replace(text, hide)` and `footer_text()`
  (`CHATGPT_FOOTER` = "Using ChatGPT plan" when signed in, `"AI: <model>"` for the
  compatible provider). It reads the settings through a getter, so saved changes apply at
  once. It re-exports `USAGE_URL` so the UI never imports adapters.

### ui/palette/result_view.py
- `TextResult`: title (action name), text in a read-only `QPlainTextEdit`, buttons
  **Copy** (becomes "Copied" for 1.5 s), **Replace**, **Back**; `Ctrl+Enter` replaces,
  `Backspace` goes back.
- `MultiResult`: one block per item (bold label, text, Copy), Back at the end, no Replace.
- `OpenUrlResult`: `open_url(url)` and the palette closes. Replace hides the palette, pastes
  and closes it; if replace fails, its error is shown instead.
- An exception that is not an `ActionError` shows "Something went wrong. Try again." and is
  logged by type only (its message could contain a secret).
- `services/worker.run_in_background(fn, *args, on_done, on_error)`: runs `fn` on the
  `QThreadPool` and calls back on the main thread through a main-thread `QObject` bridge.
  The palette passes `run(key, text) -> Result` (blocking) and
  `replace(text, hide)`; results that arrive after the palette closed are ignored.
- Error: shows the `ActionError` message; button by `kind`:
  `not_configured` → "Open Settings"; `sign_in` → "Sign in with ChatGPT" (opens Settings);
  `usage_limit` → **"Manage usage"** as the primary action (opens
  `https://chatgpt.com/settings/usage`). The palette stays open.

### ui/settings/ (control panel)
- **AI provider**: option "ChatGPT (uses your plan)" or "OpenAI-compatible API".
- ChatGPT section:
  - Signed out: **"Continue with ChatGPT"** button (button text per OpenAI's guidelines) →
    `Worker` runs `chatgpt_auth.sign_in(...)` opening the browser; while it waits, "Waiting
    for sign-in in the browser…" and a Cancel button.
  - Signed in: "Signed in as <email>", model list (`list_models`, loaded on sign-in and on
    the Refresh button), "Manage usage" link, "Sign out" button (revokes and deletes).
  - On the first sign-in with the plan, opens `ChatGPTWelcome` (once only,
    `chatgpt_welcome_shown`): title "You're using your ChatGPT plan", text "Grifo's requests
    use your ChatGPT plan. You can limit or track this usage in your ChatGPT settings.",
    buttons "Got it" and "Manage usage".
- Compatible API section: API address, Model, API key (password field with show/hide).
  With `GRIFO_AI_API_KEY` set, the key field is disabled with the text "Using the
  GRIFO_AI_API_KEY environment variable" and Save does not store a key.
- Common: Translation languages (add/remove; no empty or case-insensitive duplicates),
  Shortcut (validated with `parse_hotkey`), Start with Windows, Test connection (for the
  selected provider), Save, Cancel. Save writes the JSON, the key in the `SecretStore` and
  re-registers the shortcut.
- `services/settings_service.SettingsService(store, client, path, environ, sign_in_fn,
  revoke_fn, on_saved)`: `settings`, `save(new, api_key)` (account fields are never taken
  from the window), `env_api_key()`, `saved_api_key()`, `valid_hotkey()`, and the blocking
  `sign_in(cancel)`, `sign_out()`, `list_models()`, `test_connection(draft, key)` that the
  window runs on the worker. `sign_in` turns `AuthError` into `ActionError`, so the UI only
  knows core types. `on_saved` lets `app.py` re-register the shortcut and apply autostart.
- When a refresh gets `invalid_client`, the vault remembers `chatgpt_registration_reset`;
  the next sign-in then registers again with `dynamic_agent_client` instead of reusing the
  dead client ID, and clears the flag.

### ui/tray.py, services/ and app.py
Tray with an icon, tooltip "Grifo — Ctrl+Alt+Space", menu "Open palette", "Settings",
"Quit". Single instance with `QLocalServer`/`QLocalSocket` (`services/single_instance.py`):
a second run asks the first one to show the Settings and exits with code 0. `app.main()`
wires everything; outside Windows, it runs only the demo palette (`--demo "text"`) for
development on WSLg, and without `--demo` it explains that and exits with code 2.
- `app.GrifoApp` is the composition root. The listener's callbacks only emit the Qt signals
  `hotkey_pressed` / `hotkey_failed`, which Qt delivers on the main thread; there the
  shortcut runs `capture_selection` and opens a new palette near the cursor.
- "Open palette" from the tray uses the clipboard text (clicking the tray moved the focus,
  so there is no selection to copy).
- Saving the settings re-registers the shortcut, updates the tooltip and applies "Start
  with Windows" (`win32.set_autostart` with the quoted `.exe` path, or `python -m grifo`
  from source); a registry failure shows a tray message.
- Logs go to `grifo.log` (rotating, 512 KB × 3) next to `config.json`, since the `.exe`
  has no console. Errors are logged by type only.
- Tests never monkeypatch methods of Qt classes (it corrupted memory now and then);
  `test_architecture.py` enforces it.

## Decisions
| Decision | Alternatives | Reason |
|---|---|---|
| New app in Python + PySide6 | Continue the Pot fork (Rust + React) | The user's preferred language; the app's core is small |
| PySide6 | Tkinter, Flet, PyQt6 | Qt is what Crow Translate uses, has tray and frameless windows; LGPL (PyQt is GPL/commercial) |
| ctypes directly on Win32 | pynput, keyboard, pywin32 | No extra dependency; `RegisterHotKey` needs no global keyboard hook |
| Capture via simulated Ctrl+C | UI Automation | Works in almost every program; the clipboard is restored |
| ChatGPT (plan) as the default provider | API key only | The user already pays for ChatGPT; OpenAI officially lets open-source apps use the plan (DevDay 2026) |
| Keep the OpenAI-compatible provider | ChatGPT only | Allows Ollama/LM Studio (local, free) and an API key when the plan runs out |
| Two providers behind a `Provider` | One client with `if`s | Executor and UI don't know which provider it is; each is tested in isolation |
| Streaming for ChatGPT, no streaming for compatible | Streaming on both | ChatGPT requires `stream: true`; short passages don't need it on the compatible one |
| Secrets in a DPAPI file | Credential Manager (keyring); JSON | JWT tokens exceed the Credential Manager's 2,560-byte limit; DPAPI is the same protection, with no limit and no dependency |
| API key also from `GRIFO_AI_API_KEY` | Typed in the app only | Handy for those who already keep keys in variables |
| Injected `Desktop` Protocol and `httpx.Client` | Test only on Windows | Tests run on WSL and Linux CI, without network |
| PyInstaller `--onedir` | Nuitka, `--onefile` | Simple build and starts faster than onefile |

## Risks
- "Sign in with ChatGPT" is still a **preview** → endpoints and rules may change; everything
  is isolated in `adapters/ai/chatgpt*.py`, with the compatible provider as a fallback.
- The meaning of `earliest_refresh_at` is undocumented → ignored in this version; refresh
  2 min before expiry.
- Weekly per-app limit and a shared 5 h window (Plus) → `usage_limit` error with "Manage
  usage"; the user can switch to the compatible provider.
- Port 1455 taken → use another free port (only the port may vary in the `redirect_uri`).
- Sign-in opened in a browser that never returns to Grifo → 5 min timeout and a Cancel
  button.
- Simulated Ctrl+C with Ctrl/Alt still pressed becomes another shortcut → wait for the
  modifiers to be released (up to 500 ms) before sending.
- A program that copies nothing (or is slow) → 400 ms timeout and empty text, never hangs.
- Programs running as administrator don't receive `SendInput` from a normal process → the
  palette opens with no text; documented in the README.
- Shortcut taken by another program → `RegisterHotKey` fails → tray warning.
- Antivirus sometimes flags PyInstaller executables → `--onedir` build, no UPX.
- Models return quotes/markdown → `instructions` asks for the text only; `strip()`.

## Task order
See `tasks.md`. Core without interface first (T2–T8), then Windows (T9), interface
(T10–T13), packaging (T14) and UI polish (T15: own theme, light/dark, fade-in, shadow,
icons, Windows 11 Mica; behavior and tests stay the same).
