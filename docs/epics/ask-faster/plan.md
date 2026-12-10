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
  - `prompt_for(request, custom)`: for `ASK_KEY` the task is `request.typed` filled with
    `{clipboard}` only (`{ask}` stays literal); for a custom
    action the task is its instruction filled from `request` (`clipboard` cut to
    `MAX_CLIPBOARD`). The selected text is appended afterwards, as today. Raises
    `ActionError(CLIPBOARD_EMPTY)` when the instruction (or the typed text) uses
    `{clipboard}` and `request.clipboard` is `None` or blank.
- `core/executor.py`: `execute(request, languages, provider, custom, options:
  Mapping[str, CallOptions] | CallOptions | None)`; passes the options to
  `provider.complete(prompt, options)`. "Translate to all languages" uses the
  `ai_translate_all` options for every parallel call.
- `core/ports.py`: `Provider.complete(prompt, options: CallOptions | None = None) -> str`;
  `Desktop` gains `foreground_window() -> int` and `activate_window(handle: int) -> None`
  (used by the `{ask}` box to give the focus back).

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
- `adapters/windows/win32.py`: `foreground_window` (`GetForegroundWindow`) and
  `activate_window` (`SetForegroundWindow`, falling back to `AllowSetForegroundWindow` +
  retry); Grifo holds the foreground right while answering its own hotkey.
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
  - `{ask}` picked in the palette: before starting, show an input page (one `QLineEdit`,
    hint = the instruction). Enter starts the run with the answer; Esc goes back to the list.
- `ui/palette/ask_box.py` (new): `AskBox`, a small frameless, always-on-top input (one
  `QLineEdit`, ~320 px wide, the action name as placeholder) placed with `anchor_for(caret)`
  and kept on screen with `place_within`. `app.on_hotkey` shows it before an `{ask}` action
  runs from its shortcut (both Then options): it remembers `desktop.foreground_window()`,
  takes the focus, and on Enter closes, calls `activate_window(previous)` and continues the
  normal flow (`run_quietly` with the busy bar, or `run_now` in the palette) with the answer.
  Esc or losing the focus closes it without running.
  - Last result: row at the top while the search is empty and `last_result()` is not `None`;
    Ctrl+Z opens it when `search.isUndoAvailable()` is false. `_finished` calls
    `remember(title, outcome)` for every `TextResult` / `MultiResult`, quiet runs included.
- `ui/settings/`: no Speed control (T9 dropped after measuring it). `shortcut_dialog.py`
  becomes `options_dialog.py` with
  `ActionOptionsDialog`: Model ("Default" + the provider's models loaded in the background;
  a free-text field for the compatible provider), Shortcut, Then. Each Actions row gets an
  **Options…** link; the shortcut chip opens the same dialog, and the row shows the model
  name when one is set. The action dialog shows placeholder help.
- `app.py`: passes the `Capture` clipboard and `LastResult` into the palette.

## Decisions
| Decision | Alternatives | Reason |
|---|---|---|
| Speed maps to `low` / `medium` / `high` | Expose `minimal` / `none` too | Those names differ between model generations; `low` is accepted by every current reasoning model |
| Default Speed = Fast | Model default (send nothing) | Chosen to make Fix text faster; measured afterwards to make no difference, kept because it is harmless and `config.json` can change it |
| No Speed control in Settings (T9 dropped) | Speed combo in Settings → AI | Measured on `gpt-6.2-sol`: Fix 1.39–1.73 s and Summarize 2.80–3.46 s (medians) at every level, no level consistently faster. Model comparison at medium effort: Fix 1.59 s Terra, 1.70 s Sol, 2.32 s Luna. `scripts/bench_effort.py` reproduces both |
| Retry once without effort, remember per model | Ask the models endpoint which models accept effort | The models list does not say; one extra call on the first failure is cheap |
| Effort is opt-in for the compatible provider | Always send it | Ollama / LM Studio / OpenRouter treat the field differently; some reject it |
| Model override per provider | One override for both | A ChatGPT slug sent to Ollama would always fail |
| `Request` dataclass | More keyword arguments on `execute` | `execute` already has 5 arguments; clipboard, ask and typed would make 8 |
| Placeholders by regex over the instruction only | `str.format`, or replace over the whole prompt | `str.format` breaks on JSON braces; replacing over the prompt would expand `{clipboard}` written inside the selected text |
| Clipboard = value read before Ctrl+C | Read the clipboard when the action runs | By then Grifo has restored it, but during capture it holds the selection; the earlier read is the user's real clipboard |
| Last result in memory only | History file (encrypted) | Win+V already keeps selections and Ctrl+Z undoes a Replace; a file of selected text on disk is a privacy cost with little use |
| Ctrl+Z opens Last result only when the search has no undo | Ctrl+R | Ctrl+Z means "get back what I lost"; checking `isUndoAvailable()` keeps text undo working |
| Typed instruction is one-off | Save as custom action | Smaller scope; can be added later |
| Typed instruction accepts `{clipboard}` | No placeholders in typed text | Same code path as custom actions; "reply covering {clipboard}" is a common one-off |
| Model lives in a per-action Options dialog with shortcut and Then | A Model combo on every row | The Actions row already has star, name, shortcut and Then; one dialog keeps per-action settings together |
| `{ask}` from a shortcut uses a tiny box at the text cursor | Reveal the palette for the input | Feels like part of the program you are typing in; the palette version is kept for actions picked in the palette |
| Effort-rejecting models remembered only until Grifo quits | Save them in `config.json` | Models change; the cost is one extra request per model per session |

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
- **The `{ask}` box steals the focus** and the paste lands in Grifo or the wrong window →
  the box remembers the foreground window and calls `activate_window` before the run;
  `replace_with` still hides Grifo before pasting. Manual check on Windows (Notepad, a
  browser, VS Code) in the last task.
- **Windows refuses `SetForegroundWindow`** (foreground lock) → Grifo has the right while
  handling its own hotkey; if it still fails, the box shows "Click your text and try again"
  instead of pasting blindly; `test-windows.ps1` covers the call.
- **The box opens off screen** near the screen edge or with mixed DPI → `place_within` on the
  screen that holds the anchor; test with anchors at the four edges.
- **No caret in browsers / Electron** → the box goes above the mouse pointer, as the busy bar
  does.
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
  Thorough is only reachable by editing `config.json`.
- **Clipboard, typed text or the last result in logs** → logs keep only keys and error
  types; test that `grifo.log` content never contains the test strings.

## Delivery
Three pull requests, each with all checks green and its own Windows check:
1. **Speed and models:** T1, T2, T3, T4, T10 (T9 dropped).
2. **Ask AI and placeholders:** T5, T6, T7, T8.
3. **Ask box from shortcuts and docs:** T11, T12.

## Task order
T1 → T2 → T3 → T4 → T10 ‖ T4 → T5 → T6 → T7 → T8 ‖ T7 → T11 → T12
