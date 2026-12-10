# Technical plan — ask, faster

Builds on `docs/epics/actions-and-shortcuts/plan.md`. Layers, docstrings, test and
regression-test rules are unchanged (see `CLAUDE.md`).

## Design

### Core (`core/`)
- `core/actions.py`
  - `ASK_KEY = "ai_ask"`: key of the typed instruction ("Ask AI"). Never in `all_actions`.
  - `ask_action(typed: str) -> Action`: synthetic `Action(ASK_KEY, typed, "Ask AI", Kind.AI,
    "sparkles")`, so the palette's run / result / replace code works unchanged.
  - `CLIPBOARD_EMPTY = "Copy something first: this action uses the clipboard"`.
- `core/request.py` (new)
  - `Request(key, text, clipboard: str | None = None, ask: str = "", typed: str = "")`,
    frozen. Replaces the growing argument list of `execute`.
  - `CallOptions(model: str | None = None, effort: str | None = None)`, frozen.
  - `SPEEDS = {"fast": "low", "balanced": "medium", "thorough": "high", "default": None}`;
    `effort_for(speed) -> str | None` (unknown → `"low"`).
  - `MAX_CLIPBOARD = 20_000`.
- `core/prompts.py`
  - `PLACEHOLDERS = ("clipboard", "ask")`; `placeholders_in(instruction) -> set[str]`.
  - `fill_placeholders(instruction, values: Mapping[str, str]) -> str`: one `re.sub` with
    `\{(clipboard|ask)\}` over the **instruction only**; unknown `{...}` untouched; never
    `str.format`.
  - `prompt_for(request, custom)`: for `ASK_KEY` the task is `request.typed`; for a custom
    action the task is its instruction filled from `request` (`clipboard` cut to
    `MAX_CLIPBOARD`). The selected text is appended afterwards, as today. Raises
    `ActionError(CLIPBOARD_EMPTY)` when the instruction uses `{clipboard}` and
    `request.clipboard` is `None` or blank.
- `core/executor.py`: `execute(request, languages, provider, custom, options:
  Mapping[str, CallOptions] | CallOptions | None)`; passes the options to
  `provider.complete(prompt, options)`. "Translate to all languages" uses the
  `ai_translate_all` options for every parallel call.
- `core/ports.py`: `Provider.complete(prompt, options: CallOptions | None = None) -> str`.

### Adapters
- `adapters/ai/chatgpt.py`: `build_body(model, prompt, effort=None)` adds
  `"reasoning": {"effort": effort}` only when `effort` is set. `complete` uses
  `options.model or self.model`. On HTTP 400 (or `subscription_sharing_unsupported_capability`)
  whose `param` starts with `reasoning` or whose message mentions `reasoning`, it retries once
  without effort and adds the model to the module-level `_NO_EFFORT` set (session memory,
  `reset_effort_memory()` for tests). Providers are built per run, so the memory cannot live
  on the instance.
- `adapters/ai/compatible.py`: same, with `"reasoning_effort": effort`, sent only when the
  provider was built with `send_effort=True` (`Settings.compatible_effort`).
- `adapters/ai/factory.py`: passes `compatible_effort`.
- `adapters/storage/config.py`: new `Settings` fields with defaults:
  - `speed: str = "fast"` (unknown → `"fast"`),
  - `compatible_effort: bool = False`,
  - `action_models: dict[str, dict[str, str]]` = `{action key: {"chatgpt" | "compatible":
    model}}`; empty models and unknown providers dropped on load; models cut to 120 chars.
- `adapters/selection.py`: `Capture(text: str, clipboard: str | None)`;
  `capture_selection` and `capture_selection_or_word` return it. `clipboard` is the value read
  **before** `send_copy` (the first capture's, for `_or_word`).

### Services
- `services/palette_service.py`
  - `run(request) -> Result`; builds `CallOptions` from `settings.speed` and
    `settings.action_models[key][settings.ai_provider]`.
  - `clipboard_now() -> str | None` for a palette opened from the tray (no capture).
- `services/last_result.py` (new): `LastResult` holds `(title, TextResult | MultiResult)`
  in memory; `remember`, `get`, `clear`. One instance on `GrifoApp`.
- `services/settings_service.py`: on save, drops `action_models` entries for keys no longer
  in `known_keys` (same rule as favorites and hotkeys); `models_for_picker()` loads
  `list_models` in the background.

### UI
- `ui/palette/window.py`
  - `run` becomes `Callable[[Request], Result]`; the window builds the `Request` from its
    text, the captured clipboard, the `{ask}` answer and the typed text.
  - Ask row: appended after the matches whenever the search is non-blank; selected only when
    there are no matches. Ctrl+Enter in the search field runs it. It uses `ask_action(typed)`
    directly — never a lookup in `self._actions` (that `next(...)` raises `StopIteration`).
  - `{ask}`: before starting a custom action whose instruction uses `{ask}`, show an input
    page (one `QLineEdit`, hint = the instruction). Enter starts the run with the answer; Esc
    goes back (palette) or closes (shortcut). From `run_quietly`, the palette is revealed for
    the input, then hidden again and the busy bar shown before the run starts.
  - Last result: row at the top while the search is empty and `last_result()` is not `None`;
    Ctrl+Z opens it when `search.isUndoAvailable()` is false. `_finished` calls
    `remember(title, outcome)` for every `TextResult` / `MultiResult`, quiet runs included.
- `ui/settings/`: AI tab gets the Speed combo and, for the compatible provider, "Send
  reasoning effort"; Actions tab rows get a Model combo ("Default" + the provider's models);
  the action dialog shows placeholder help.
- `app.py`: passes the `Capture` clipboard and `LastResult` into the palette.

## Decisions
| Decision | Alternatives | Reason |
|---|---|---|
| Speed maps to `low` / `medium` / `high` | Expose `minimal` / `none` too | Those names differ between model generations; `low` is accepted by every current reasoning model |
| Default Speed = Fast | Model default (send nothing) | The main goal is faster Fix text; Settings can turn it off |
| Retry once without effort, remember per model | Ask the models endpoint which models accept effort | The models list does not say; one extra call on the first failure is cheap |
| Effort is opt-in for the compatible provider | Always send it | Ollama / LM Studio / OpenRouter treat the field differently; some reject it |
| Model override per provider | One override for both | A ChatGPT slug sent to Ollama would always fail |
| `Request` dataclass | More keyword arguments on `execute` | `execute` already has 5 arguments; clipboard, ask and typed would make 8 |
| Placeholders by regex over the instruction only | `str.format`, or replace over the whole prompt | `str.format` breaks on JSON braces; replacing over the prompt would expand `{clipboard}` written inside the selected text |
| Clipboard = value read before Ctrl+C | Read the clipboard when the action runs | By then Grifo has restored it, but during capture it holds the selection; the earlier read is the user's real clipboard |
| Last result in memory only | History file (encrypted) | Win+V already keeps selections and Ctrl+Z undoes a Replace; a file of selected text on disk is a privacy cost with little use |
| Ctrl+Z opens Last result only when the search has no undo | Ctrl+R | Ctrl+Z means "get back what I lost"; checking `isUndoAvailable()` keeps text undo working |
| Typed instruction is one-off | Save as custom action | Smaller scope; can be added later |

## Risks
- **Effort rejected (HTTP 400)** for non-reasoning models → retry once without it and
  remember the model; regression test `test_bug_effort_rejected_retries_without_it`.
- **Compatible servers differ** → opt-in checkbox, off by default.
- **Changing `Provider.complete` breaks the fakes** and many tests → update the fake providers
  in the same task (T3) and keep `options` optional.
- **`{clipboard}` reads the selection** if read after Ctrl+C → `Capture` keeps the value read
  before `send_copy`; test with a `FakeDesktop` whose clipboard changes on copy.
- **Clipboard holds an image or files** (`get_clipboard()` → `None`) → `CLIPBOARD_EMPTY`,
  AI not called.
- **Large clipboard** spends plan usage → cut to `MAX_CLIPBOARD`.
- **`{ask}` with Replace selection steals focus** → the palette is hidden before the run and
  `replace_with` hides it again before pasting; manual check on Windows in T11.
- **Enter runs Ask AI by accident** → the Ask row is selected only with no matches; test
  "fix" + Enter runs `ai_fix`.
- **`StopIteration` for the synthetic action** in `_action` / `_startable` → pass the
  `Action` object; test that Ask AI never shows "GONE".
- **Placeholder injection** from the selected text → substitution happens before the text is
  appended; test with a selection containing `{clipboard}`.
- **JSON braces in an instruction** → regex only matches the known names; test
  `{"name": 1}` survives.
- **Dangling model overrides** after deleting an action or removing a language → dropped on
  save like favorites; test.
- **Model list offline / slow** in Settings → loaded in the background; the combo shows
  "Default" (and the saved model) until it arrives or fails.
- **Usage cost** with Thorough + Translate to all languages (4 parallel calls) → default Fast;
  noted in the Speed help text.
- **Clipboard, typed text or the last result in logs** → logs keep only keys and error
  types; test that `grifo.log` content never contains the test strings.

## Task order
T1 → T2 → T3 → T4 → (T5, T6, T8, T9) ; T5 → T7 ; T6 → T7 ; T4 → T10 ; all → T11
