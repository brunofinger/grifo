# Tasks — Grifo first version

Each task has criteria that can be verified by tests. Mark `[x]` when done.
Verification commands (always): `uv run pytest` (includes coverage ≥ 90% and the
architecture/docstring rules) and `uv run ruff check .`. Tasks that touch
`adapters/windows/` also run `scripts/test-windows.ps1` on Windows.

Rules for every task: Google docstrings everywhere, unit tests for all new code and, for
every bug found, a regression test `test_bug_<short_description>` in the same commit as the
fix.
No test reaches the network, opens a browser, uses a real account/key or touches the real
keyboard and clipboard.

## T1 — Python project skeleton  ·  [x]
- `pyproject.toml` (uv, Python 3.12, PySide6, httpx; dev: pytest, pytest-qt, ruff), package
  `src/grifo`, entrypoint `grifo`, `python -m grifo --version`.
- Acceptance:
  - `uv run grifo --version` prints `grifo 0.1.0`.
  - `uv run pytest` and `uv run ruff check .` exit with code 0.

## T2 — Settings (`adapters/storage/config.py`)  ·  [x]
- Acceptance:
  - `load()` with a missing file returns the plan's defaults, with `ai_provider == "chatgpt"`
    and a generated UUID `ext_agent_host_id`.
  - `save()` + `load()` on the same path returns the same values (accents in UTF-8) and the
    same `ext_agent_host_id`.
  - Invalid JSON or unknown keys → defaults / keys ignored, no exception;
    `ai_provider: "xyz"` becomes `"chatgpt"`.
  - The saved JSON has no key or token field.

## T3 — Secret vault (`adapters/storage/vault.py`)  ·  [x]
- Acceptance (reversible fake cipher, temporary folder):
  - `set_api_key("k")` → `get_api_key()` returns `"k"`; the text `k`/tokens do not appear in
    plain text in `vault.bin`; `set_api_key("")` deletes it.
  - With `GRIFO_AI_API_KEY=" env-k "`, `get_api_key()` returns `"env-k"` even with another key
    saved; empty/missing variable → uses the saved one; `OPENAI_API_KEY` is ignored.
  - `set_chatgpt(tokens)` → `get_chatgpt()` returns the same fields; `set_chatgpt(None)`
    deletes them without losing the API key.
  - A corrupted file, or one that does not decrypt → `get_chatgpt() is None` and
    `get_api_key() == ""`, no exception.
  - The write is atomic (no half-written file if `os.replace` does not run).

## T4 — Local actions and filter (`core/actions.py`, `core/textfilter.py`)  ·  [x]
- Acceptance:
  - `default_actions(["English", "Spanish"])` starts with `ai_fix`, `ai_translate:English`,
    `ai_translate:Spanish`, `ai_translate_all` and ends with `uppercase`, `lowercase`,
    `remove_line_breaks`, `web_search`.
  - `default_actions(["English"])` has no `ai_translate_all`.
  - `run_local("uppercase", "ação rápida") == TextResult("AÇÃO RÁPIDA")`.
  - `run_local("remove_line_breaks", "line one\r\nline  two\nend ") == TextResult("line one line two end")`.
  - `run_local("web_search", "fibra & saúde")` → `OpenUrlResult` starting with
    `https://www.google.com/search?q=` with no literal space or `&` in the text.
  - `filter_actions(actions, "UPPER")` and `"úpper"` → only "Uppercase"; `"browser"` →
    "Search Google"; `""` → all in order.
  - `ActionError("x", kind="usage_limit").kind == "usage_limit"`; default `"generic"`.

## T4.1 — Layered architecture, docstrings and coverage  ·  [x]
- Move the modules into `core/` and `adapters/`, with `tests/` mirroring `src/grifo`.
- Acceptance:
  - `tests/test_architecture.py` fails if a layer imports something it must not, or if any
    module, class or function lacks a docstring.
  - ruff with `D` + `DOC` (google convention) has no errors.
  - `uv run pytest` fails with coverage below 90%.
  - `scripts/test-windows.ps1` runs the DPAPI tests on Windows.

## T5 — Prompts and compatible provider (`core/prompts.py`, `core/ports.py`, `adapters/ai/compatible.py`)  ·  [x]
- Acceptance (`httpx.MockTransport`):
  - `prompt_for("ai_translate:English", "hi")` → `Prompt` with the plan's `instructions` and a
    `user` containing "Translate the text below into English" and "hi";
    `prompt_for("uppercase", "hi") is None`.
  - `check_ready` with model `"  "` → `ActionError(kind="not_configured")`; an empty key is
    accepted.
  - `endpoint("https://api.openai.com/v1/")` → `.../v1/chat/completions`; an already complete
    one is returned unchanged.
  - The body sent has `model`, system+user messages, `temperature` 0.2 and `stream` False.
  - 200 with content `"  Hello "` → `"Hello"`; `{}` → "The AI returned an empty response";
    non-JSON → "Invalid response from the AI"; 401 `{"error":{"message":"bad key"}}` → "The
    AI returned error 401: bad key".
  - Key `"k"` → `Authorization: Bearer k`; empty key → no `Authorization`.
  - Timeout → "The AI did not respond within 30 s"; connection error → starts with "Could not
    connect to the AI".

## T6 — Sign in with ChatGPT (`adapters/ai/chatgpt_auth.py`)  ·  [x]
- Acceptance (`httpx.MockTransport`, fake browser):
  - `make_pkce()`: `challenge == base64url(sha256(verifier))` without `=`; two different PKCEs.
  - `authorize_url(first_time=True)` has `client_id=dynamic_agent_client`,
    `agent_name_hint=Grifo`, `ext_agent_host_id`, `response_type=code`, the plan's exact
    `scope`, `resource=https://api.openai.com/v1`, `code_challenge_method=S256`, `state`,
    `nonce` and a `redirect_uri` with `127.0.0.1` and `/auth/callback`.
  - `authorize_url(first_time=False, client_id="oaiapp_x", login_hint="a@b.c")` has no
    `agent_name_hint` and has `client_id=oaiapp_x` and `login_hint`.
  - `parse_callback` with a different `state` or `error=access_denied` → `AuthError`.
  - `exchange_code` sends a form with `grant_type=authorization_code`, `code_verifier`, the
    same `redirect_uri` and `resource`; returns tokens with `expires_at = now + expires_in`
    and the email from the `id_token`.
  - Returned scope without `chatgpt.tokens.use.direct` →
    `AuthError("You did not allow Grifo to use your ChatGPT plan.")`.
  - `refresh` sends `grant_type=refresh_token` with the issued `client_id` (never
    `dynamic_agent_client`), without `scope`, and returns the **new** `refresh_token`.
  - `refresh` with `invalid_grant` or `refresh_token_reused` → `SessionExpired`; 503 or a
    network failure → `AuthError` (not `SessionExpired`).
  - Two threads calling the protected refresh at the same time make **one** request.
  - `revoke` reads the `revocation_endpoint` from the discovery and sends `token`,
    `token_type_hint`, `client_id`; a network failure still deletes the local tokens.
  - End-to-end `sign_in`: the local server starts before `open_browser` is called; the fake
    browser GETs the `redirect_uri` with the right `code` and `state`; the tokens go into the
    vault; port 1455 taken → uses another port.
  - No token appears in error messages (check the exception text).
  - `id_token` with a wrong `nonce`, audience, issuer, signature or expiration → `AuthError`.
  - A re-authorization callback without `client_id` uses the pending one; with another
    `client_id` → `AuthError`.
  - `invalid_client` on refresh → `SessionExpired(reset_registration=True)`.
  - `Settings.chatgpt_client_id` keeps the issued ID between sign-ins.

## T7 — ChatGPT provider on the Responses API (`adapters/ai/chatgpt.py`, `adapters/ai/factory.py`)  ·  [x]
- Acceptance (`httpx.MockTransport` returning SSE):
  - No tokens → `ActionError(kind="sign_in")`; no model → `ActionError(kind="not_configured")`.
  - The body sent has `model`, `instructions`, `input` with 1 user message, `store` False and
    `stream` True, and does **not** have `temperature`, `max_output_tokens`, `metadata` or
    `role: system`.
  - SSE with deltas "Hello", ", world" and `response.completed` → `"Hello, world"`.
  - SSE that ends without `response.completed` → error; `response.failed` with
    `subscription_sharing_usage_limit_exceeded` → `ActionError(kind="usage_limit")`.
  - HTTP 429 with that code → `ActionError(kind="usage_limit")`; 403 `not_eligible` →
    "Your ChatGPT account can't use its plan in Grifo"; 503 `usage_unavailable` → retries
    once and then gives the unavailable message; `{"detail": "x"}` → "ChatGPT refused the
    request: x".
  - Token 60 s from expiring → refreshes before the call and saves the new tokens.
  - 401 on the first call → refresh and retry; 401 again → `kind="sign_in"` and tokens
    deleted.
  - `list_models` returns only those with `visibility == "list"`, as `(slug, display_name)`.
  - `get_provider` (in `adapters/ai/factory.py`) returns `CompatibleProvider` with
    `ai_provider="compatible"` and `ChatGPTProvider` with `"chatgpt"`.

## T8 — Executor (`core/executor.py`)  ·  [x]
- Acceptance (fake provider):
  - Text `"   "` → `ActionError("No text selected")`; key `"xyz"` →
    `ActionError("Unknown action: xyz")`.
  - `ai_fix` with the provider answering "fixed text" → `TextResult("fixed text")`.
  - `ai_translate_all` with 3 languages → `MultiResult` with 3 items in order; the provider
    gets 3 calls.
  - One language with an error → that item starts with "Error: ", the others are normal.
  - All with `usage_limit` → propagates `ActionError(kind="usage_limit")`.
  - `check_ready` failing → error before any `complete`.
  - `uppercase` goes to `run_local` without calling the provider.

## T9 — Windows layer and selection capture (`adapters/windows/`, `adapters/selection.py`, `adapters/replace.py`)  ·  [x]
- Acceptance (with `FakeDesktop`):
  - `parse_hotkey("ctrl+alt+space")` → `(MOD_CONTROL|MOD_ALT|MOD_NOREPEAT, VK_SPACE)`;
    `"ctrl+shift+F12"` and `"win+g"` valid; `"ctrl+"`, `"foo+a"` → `ValueError`.
  - `capture_selection` waits for the modifiers to be released before `send_copy`; clipboard
    "old" and copy "new" → returns "new" and ends with `set_clipboard("old")`.
  - Clipboard sequence does not change until the timeout → returns `""` and restores.
  - Original clipboard `None` → ends with `clear_clipboard()`.
  - `replace_with` records exactly: get_clipboard, set_clipboard(text), hide, sleep(150),
    send_paste, sleep(400), set_clipboard(old); empty → `ActionError("Nothing to replace")`.
  - `adapters/windows/win32.py` is imported only on Windows (tests on Linux don't break).
  - Manual on Windows: `DpapiCipher().unprotect(DpapiCipher().protect(b"x")) == b"x"`.
  - On Windows (`scripts/test-windows.ps1`): the shortcut registers and stops, a taken shortcut
    calls `on_failed`, a posted `WM_HOTKEY` calls `on_triggered`, and autostart round-trips
    with a test value name. No test touches the real clipboard or keyboard.
  - Manual on Windows: select text in Notepad and check that capture and replace work and the
    clipboard is restored (needs the palette, T13).

## T10 — Palette: list, search and navigation (`ui/palette/`, `services/palette_service.py`)  ·  [x]
- Acceptance (pytest-qt, offscreen):
  - Field with placeholder "Search actions…" and all the actions; first item selected.
  - 80-character text → strip with the first 60 + "…" and "· 80 characters".
  - Typing "xyz" → "No actions found for “xyz”".
  - Down arrow + Enter calls `run` with the second action and the selected text.
  - AI actions show the "AI" tag; local ones don't.
  - No text: shows "No text selected — …" and Enter does not call `run`.
  - Footer shows "Using ChatGPT plan" and the "Manage usage" link when `footer_text` is
    ChatGPT's; clicking the link calls `open_url("https://chatgpt.com/settings/usage")`.
  - Esc closes the window.

## T11 — Results in the palette (`ui/palette/result_view.py`, `services/worker.py`)  ·  [x]
- Acceptance (pytest-qt):
  - Until the worker finishes, the item shows "Thinking…" (AI) / "Running…" (local) and a
    second Enter does not call `run` again.
  - `TextResult("AÇÃO RÁPIDA")` → title "Uppercase", text, Copy, Replace, Back buttons in that
    order; Copy calls `copy` and shows "Copied"; Replace and Ctrl+Enter call `replace`; Back
    returns to the list with an empty search.
  - `MultiResult` English/Spanish → two blocks, two Copy buttons, no Replace; the second Copy
    calls `copy("Hola")`.
  - `OpenUrlResult` calls `open_url(url)` and closes the palette.
  - Error `kind="not_configured"` → "Open Settings" button; `kind="sign_in"` → "Sign in with
    ChatGPT"; `kind="usage_limit"` → "Manage usage" (opens the usage page); any other error
    → just the message. In all cases the palette stays open.

## T12 — Settings window (`ui/settings/`, `services/settings_service.py`)  ·  [x]
- Acceptance (pytest-qt, fake providers and sign-in):
  - Choosing "OpenAI-compatible API" shows API address/Model/API key and hides the ChatGPT
    section; and vice versa.
  - Signed out: "Continue with ChatGPT" button; clicking runs the sign-in on the worker and
    shows "Waiting for sign-in in the browser…"; Cancel interrupts it.
  - Sign-in ok → "Signed in as a@b.c", model list filled by `list_models`, "Manage usage"
    link and "Sign out" button.
  - The first sign-in opens the "You're using your ChatGPT plan" notice once only
    (`chatgpt_welcome_shown` becomes True); it does not open on the second sign-in.
  - "Sign out" calls `revoke` and returns to the signed-out state.
  - The key is a password field and becomes text when show is clicked; with
    `GRIFO_AI_API_KEY` set, the field is disabled with "Using the GRIFO_AI_API_KEY
    environment variable" and Save does not store a key.
  - Languages: adding " French " includes "French"; a repeated "english" or an empty one
    changes nothing; remove takes the item out.
  - An invalid shortcut disables Save and shows "Invalid shortcut".
  - Test connection shows "Testing…" and then "Connection OK" (or the error) from the chosen
    provider.
  - Save calls `save()` with the new values.

## T13 — Tray, global shortcut and app (`ui/tray.py`, `adapters/windows/hotkey.py`, `app.py`)  ·  [x]
- Acceptance:
  - The tray menu has "Open palette", "Settings", "Quit" (pytest-qt).
  - The listener's `triggered` signal calls `capture_selection` and opens the palette with
    the text (fake listener and desktop).
  - Failing to register the shortcut shows a tray message with the shortcut.
  - A second instance detects the first via `QLocalServer` and exits with code 0.
  - `uv run grifo --demo "text"` opens the palette on Linux (offscreen smoke test).
  - Manual on Windows: Ctrl+Alt+Space in Notepad opens the palette with the text.

## T14 — Executable and start with Windows  ·  [x]
- `packaging/grifo.spec` (PyInstaller `--onedir --windowed`, icon), script
  `scripts/build-windows.ps1`, Start with Windows option via `HKCU\...\Run`.
- Acceptance:
  - Turning "Start with Windows" on/off writes/deletes the `Grifo` value (fake registry).
  - Manual: `scripts/build-windows.ps1` produces `dist/Grifo/Grifo.exe`, which passes the
    brief's "How to test at the end" script, including signing in with ChatGPT and Fix text
    using the plan.
  - Done: `adapters/windows/autostart.py` tested with a fake `winreg` (and the real registry on
    Windows); the build gives a 78 MB `dist/Grifo` (unused Qt parts filtered in the spec);
    a smoke run of `Grifo.exe` stays up, writes `grifo.log`, and a second run exits with 0.
    The brief's end-to-end script (real ChatGPT sign-in, Notepad) is the user's manual check.

## T15 — UI polish: theme and effects (`ui/theme.py`, `ui/palette/`, `ui/settings/`, `adapters/windows/`)  ·  [x]
Goal: a modern Windows 11 look for the palette and the settings, keeping PySide6 and no
new heavy dependency (QFluentWidgets is the fallback if our own theme is not enough).
Before building, show a short design direction (colors, spacing, effects) for approval.
- Theme in `ui/theme.py`: design tokens (colors, radius, spacing, fonts) applied as one Qt
  Style Sheet; light and dark that follow the Windows setting.
- Palette: rounded frameless window with a soft shadow, fade-in on open, hover/selected
  states, an icon per action, keyboard focus always visible.
- Windows 11: Mica/acrylic behind the palette via `DwmSetWindowAttribute`
  (`adapters/windows/`), with a solid background on Windows 10 and Linux.
- Settings: consistent spacing, sections as cards, link-style buttons, clear error colors.
- Acceptance:
  - `theme.stylesheet(dark=False)` and `stylesheet(dark=True)` contain the token colors;
    switching the system mode re-applies the theme (pytest-qt, fake color scheme).
  - The palette fades in (`QPropertyAnimation` on `windowOpacity`, ends at 1.0) and has a
    shadow effect; each action row has an icon.
  - Mica is requested only on Windows 11 builds (fake version check); other systems get the
    solid background.
  - All earlier T10–T12 tests still pass unchanged (behavior is the same).
  - Manual on Windows: screenshots of light and dark palette and settings approved by the
    user.
