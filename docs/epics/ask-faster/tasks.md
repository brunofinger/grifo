# Tasks — ask, faster

Same rules as [`../first-version/tasks.md`](../first-version/tasks.md): Google docstrings
everywhere, unit tests for all new code, a `test_bug_<short_description>` regression test
for every bug (in the same commit as the fix), no network / real keyboard / real clipboard
in tests. Always run `uv run pytest`, `uv run ruff check .` and
`uv run ruff format --check .`; tasks that touch `adapters/windows/` also run
`scripts/test-windows.ps1` on Windows. All earlier tests keep passing.

Delivery (see `plan.md`): **PR 1 Speed and models** T1–T4, T10 (T9 dropped) · **PR 2 Ask AI and placeholders**
T5–T8 · **PR 3 Ask box and docs** T11–T12.

## Status (handoff, 2026-12-10)

Merged into `master`:
- [brunofinger/grifo#1](https://github.com/brunofinger/grifo/pull/1): T1–T4 and T10.
- [brunofinger/grifo#2](https://github.com/brunofinger/grifo/pull/2): T5, T6 and T7.
  PR 2 went in without T8, at the user's request.
- [brunofinger/grifo#3](https://github.com/brunofinger/grifo/pull/3): T8.
- [brunofinger/grifo#4](https://github.com/brunofinger/grifo/pull/4): T11, T12 and the fix for
  "No text selected" showing when there was a selection.

**The epic is done**: every task is finished and merged, and the end-to-end check passed on
Windows. The next epic is [`../screen-text/`](../screen-text/tasks.md).

After the epic, [brunofinger/grifo#5](https://github.com/brunofinger/grifo/pull/5) (merged)
made the selected palette row and the "Thinking…" row of a shortcut run readable.

Optional cleanup, only if the user asks:
- Delete the merged branches `ask-faster-speed`, `ask-faster-ask`, `ask-faster-last-result`
  and `ask-faster-ask-box`, local and on GitHub.
- Delete the old local branch `actions-and-shortcuts`, whose remote is gone.

Workflow the user wants:
- One task at a time: implement it, stage it, and let the user review before
  committing.
- Commit, push, open a PR or merge only when the user asks.
- Install every testable version on Windows; see "Delivering a testable version" in
  `CLAUDE.md`.
- Start the Claude session in the repo folder (`~/projects/grifo`), so the app can track
  the PR. There is no CI, so the local checks are the only checks.

Things learned along the way:
- Testing end to end in `tests/test_app.py`:
  - set `grifo.palette_service._factory` to return a fake provider (see
    `RecordingProvider`); the fake needs `check_ready()`.
  - pick a row by key (`palette.visible_keys().index(key)`): built-in actions also match
    words like "rewrite". `QTest.keyClicks(None, …)` aborts Qt and crashes the whole run.
- Under offscreen Qt, `hasFocus()` is unreliable in the full run; use
  `window.focusWidget() is field`.
- `busy_bar.py` lines 161–164 randomly miss coverage in about 1 run in 4. This is known
  and does not fail the build.
- The Plane project GRF from the abandoned autodev setup still exists. Delete it only if
  the user asks.
- Leave the untracked `bruno-finger-infos.json` alone.

## T1 — Request, CallOptions and placeholders in the core (`core/request.py, core/actions.py, core/prompts.py, core/executor.py, core/ports.py`)  ·  [x]
Depends on: —

Add `core/request.py` with frozen `Request(key, text, clipboard=None, ask="", typed="")`,
`CallOptions(model=None, effort=None)`, `SPEEDS`, `effort_for(speed)` and `MAX_CLIPBOARD =
20_000`. In `core/actions.py` add `ASK_KEY = "ai_ask"`, `ask_action(typed)` and
`CLIPBOARD_EMPTY`. In `core/prompts.py` add `PLACEHOLDERS`, `placeholders_in`,
`fill_placeholders` (one regex pass over the instruction only, never `str.format`) and
change `prompt_for` to take a `Request`. Change `core/executor.py` `execute` to take a
`Request` and an optional options argument (a `CallOptions`, or a mapping of action key to
`CallOptions`) and pass it to `provider.complete(prompt, options)`; add the optional
`options` parameter to `Provider.complete` in `core/ports.py`. Update the existing callers
and tests so behavior is unchanged.
- Acceptance:
  - `effort_for("fast") == "low"`, `"balanced"` → `"medium"`, `"thorough"` → `"high"`,
    `"default"` → `None`, `"xyz"` → `"low"`
  - `fill_placeholders("Reply covering: {clipboard}", {"clipboard": "Monday"}) == "Reply
    covering: Monday"`
  - `fill_placeholders('Return {"name": 1} and {date}', {"clipboard": "x"})` returns the
    input unchanged
  - `placeholders_in("Rewrite this {ask} using {clipboard}") == {"ask", "clipboard"}`
  - `prompt_for(Request("custom:ab12cd34", "hi {clipboard}", clipboard="SECRET"), {c.id:
    c})` for an instruction without placeholders keeps `hi {clipboard}` literally in the
    user message and never contains `SECRET`
    (test_bug_selection_placeholder_is_not_expanded)
  - a custom instruction using `{clipboard}` with `clipboard=None` or `"  "` raises
    `ActionError(CLIPBOARD_EMPTY)`
  - a clipboard of 30,000 characters is cut to `MAX_CLIPBOARD` characters in the prompt
  - `prompt_for(Request(ASK_KEY, "Hello", typed="make it shout"))` → user message `'make it
    shout\n"""\nHello\n"""'` with the shared `INSTRUCTIONS`
  - `prompt_for(Request(ASK_KEY, "Hello", typed="  "))` → `None`
  - `execute(Request("ai_fix", "hi"), [], fake, options=CallOptions("m", "low"))` calls
    `fake.complete` once with that `CallOptions`
  - `execute` with an options mapping uses `options["ai_translate_all"]` for every call of
    Translate to all languages
  - all existing tests pass; `uv run pytest`, `uv run ruff check .` and `uv run ruff format
    --check .` pass

- Done: `ChatGPTProvider.complete` and `CompatibleProvider.complete` already take the
  optional `options` argument so the app keeps working, but ignore it until T3.
  `PaletteService.run` builds `Request(key, text)` (T4 adds the options). The typed
  instruction is trimmed before use.

## T2 — Speed, compatible effort and per-action models in config.json (`adapters/storage/config.py`)  ·  [x]
Depends on: T1

Add to `Settings` in `adapters/storage/config.py`: `speed: str = "fast"`,
`compatible_effort: bool = False` and `action_models: dict[str, dict[str, str]]` (`{action
key: {"chatgpt" | "compatible": model}}`), with load cleaning and save.
`SettingsService.settings` copies `action_models` like the other collections.
- Acceptance:
  - a `config.json` from the previous epic (no new keys) loads with `speed == "fast"`,
    `compatible_effort is False`, `action_models == {}` and every old value unchanged
  - `save()` + `load()` round-trips `speed`, `compatible_effort` and `action_models`
  - `speed: "turbo"` loads as `"fast"`; `compatible_effort: "yes"` loads as `False`
  - `action_models` entries with an unknown provider, an empty or non-string model, or a
    non-object value are dropped without an exception; models are cut to 120 characters
  - changing `SettingsService.settings.action_models` on the returned copy does not change
    the saved settings

- Done: `SPEEDS` and `DEFAULT_SPEED` come from `core/request.py`, so the config adapter
  checks Speed without its own copy. An action whose entries are all invalid is dropped.
  Overrides for unknown keys are kept on load; T10 drops them on save.

## T3 — Providers send the model and reasoning effort, with fallback (`adapters/ai/`)  ·  [x]
Depends on: T1

`ChatGPTProvider.complete(prompt, options)` and `CompatibleProvider.complete(prompt,
options)` use `options.model or self.model`. ChatGPT `build_body(model, prompt,
effort=None)` adds `"reasoning": {"effort": effort}` only when set. Compatible
`build_body(model, prompt, effort=None)` adds `"reasoning_effort": effort` only when set,
and the provider sends effort only when built with `send_effort=True` (factory passes
`settings.compatible_effort`). On HTTP 400 (or ChatGPT code
`subscription_sharing_unsupported_capability`) whose `param` starts with `reasoning` or
whose message mentions `reasoning`, retry once without effort and remember the model in a
module-level set (`reset_effort_memory()` for tests). Update every fake provider in `tests/`
in this same task.
- Acceptance:
  - `chatgpt.build_body("m", p)` has no `reasoning` key; `build_body("m", p,
    "low")["reasoning"] == {"effort": "low"}`
  - `compatible.build_body("m", p)` has no `reasoning_effort`; with `"high"` it has
    `"reasoning_effort": "high"`
  - ChatGPT `complete(p, CallOptions("gpt-fast", "low"))` sends model `gpt-fast`
    (MockTransport)
  - CompatibleProvider with `send_effort=False` never sends `reasoning_effort`, whatever the
    options say
  - test_bug_effort_rejected_retries_without_it: a MockTransport answering 400 with `param:
    "reasoning.effort"` to a body with `reasoning`, and 200 without it, returns the text
    after exactly 2 requests; a second `complete` with the same model makes 1 request
    without `reasoning`
  - a 400 unrelated to reasoning is not retried and shows the same error as before
  - `reset_effort_memory()` makes the next call send effort again
  - no token, key or prompt text appears in log records during these tests

- Done: the rejection check and the session memory live in the new `adapters/ai/effort.py`
  (`is_effort_rejection`, `EffortMemory`, thread-safe for Translate to all languages), with
  one memory per provider module so a model name shared by both never mixes them up.
  `tests/conftest.py` clears both memories around every test. The test fakes already took
  `options` since T1. `check_ready` still requires the provider's own model, even when an
  action has an override.

## T4 — PaletteService builds call options; palette runs a Request (`services/palette_service.py, ui/palette/window.py, app.py`)  ·  [x]
Depends on: T2, T3

`PaletteService.run(request)` builds `CallOptions` from `effort_for(settings.speed)` and
`settings.action_models.get(key, {}).get(settings.ai_provider)`, and calls `execute`. Add
`PaletteService.clipboard_now()` (desktop clipboard, `None` without a desktop).
`PaletteWindow` takes `run: Callable[[Request], Result]` and builds the `Request` itself
(only `key` and `text` for now). `app.py` wiring updated; behavior unchanged.
- Acceptance:
  - with `speed="balanced"`, `ai_provider="chatgpt"` and `action_models={"ai_fix":
    {"chatgpt": "gpt-fast"}}`, running `ai_fix` passes `CallOptions("gpt-fast", "medium")`
    to the fake provider
  - running `ai_improve` with the same settings passes `CallOptions(None, "medium")`
  - an override saved only for `compatible` is ignored while `ai_provider == "chatgpt"`
  - `speed="default"` passes `effort=None`
  - `clipboard_now()` returns the `FakeDesktop` clipboard text, and `None` when the service
    has no desktop
  - existing palette, app and action-shortcut tests pass with the new `run` signature

- Done: `PaletteService.call_options(settings, key)` is a static method so the Settings UI
  can reuse it later. `app.py` needed no change: it already passes `service.run`, which now
  takes a `Request`. The palette builds requests in one place (`_request`), where T5–T7 add
  the clipboard, the `{ask}` answer and the typed text. `clipboard_now()` logs only the
  error type when the clipboard cannot be read.

## T5 — Capture keeps the user's clipboard for {clipboard} (`adapters/selection.py, app.py`)  ·  [x]
Depends on: T4

In `adapters/selection.py` add frozen `Capture(text, clipboard)`; `capture_selection` and
`capture_selection_or_word` return it, with `clipboard` = the text read before `send_copy`
(the first capture's for `_or_word`). `app.py` passes it to the palette; a palette opened
from the tray uses `PaletteService.clipboard_now()`. The palette puts the clipboard into
every `Request`.
- Acceptance:
  - with a `FakeDesktop` whose clipboard is "notes" and becomes "selected" on copy,
    `capture_selection` returns `Capture("selected", "notes")` and the clipboard holds
    "notes" afterwards
  - test_bug_clipboard_placeholder_is_not_the_selection: running a custom action "Reply
    covering: {clipboard}" through `on_hotkey` with that desktop sends "Reply covering:
    notes" to the fake provider
  - `capture_selection_or_word` with nothing selected returns the word and the clipboard
    read before the first copy
  - a clipboard with no text (`None`) gives `Capture(text, None)` and the action shows
    `CLIPBOARD_EMPTY` without calling the provider
  - the clipboard text never appears in log records
- Done: `PaletteWindow` takes `clipboard=` and puts it into every `Request`;
  `GrifoApp.open_palette` passes it from the capture (both shortcuts) or, from the tray,
  from `PaletteService.clipboard_now()`. A failed capture gives `Capture("")`, so
  `{clipboard}` actions then say "Copy something first".

## T6 — Ask AI row and Ctrl+Enter in the palette (`ui/palette/window.py`)  ·  [x]
Depends on: T5

While the search has non-blank text, `_refresh` appends an "Ask AI: “<typed>”" row after the
matches (key `ASK_KEY`). It is selected only when there are no matches. Enter on it, a
click, or Ctrl+Enter anywhere in the search field runs `Request(ASK_KEY, text, typed=<search
text>)` using `ask_action(typed)`; it never looks the key up in the action list. The result
title is the typed text. Ctrl+D does nothing on that row. A typed instruction may use
`{clipboard}` (filled from the captured clipboard); `{ask}` in typed text is sent literally.
- Acceptance:
  - search "fix" + Enter runs `ai_fix` (the fake `run` receives key `ai_fix`)
  - search "zzqx": the list has exactly one row, Ask AI, selected; Enter sends
    `Request(ASK_KEY, text, typed="zzqx")`
  - search "fix" + Ctrl+Enter sends `Request(ASK_KEY, …, typed="fix")`
  - an empty or blank search has no Ask AI row and Ctrl+Enter does nothing
  - test_bug_ask_row_does_not_show_gone: running Ask AI never shows the "GONE" error and the
    result view title is the typed text
  - Ctrl+D on the Ask AI row does not call `toggle_favorite`
  - with no selected text, Ask AI does not call `run`
  - with clipboard "Monday" and search "reply covering {clipboard}", Ctrl+Enter makes the
    provider receive "reply covering Monday" followed by the selected text
  - a typed instruction using `{clipboard}` with no clipboard text shows `CLIPBOARD_EMPTY`
    and the provider is not called
- Done: the row reads "Ask AI: “<typed>”" (cut to 50 characters) with "Send what you
  typed to the AI as the instruction · Ctrl+Enter". `_action(ASK_KEY)` returns
  `ask_action(search text)`, so the result title is the typed text. A non-blank search
  always has the row, so "No actions found" now shows only when there are no actions.

## T7 — {ask} input page in the palette (`ui/palette/window.py`)  ·  [x]
Depends on: T6

Before starting a custom action picked in the palette whose instruction uses `{ask}`, the
palette shows an input page: the action name and one `QLineEdit` with the instruction as
placeholder text. Enter (non-blank) starts the run with `Request(..., ask=<answer>)`; Esc
goes back to the list with the search kept. Shortcut runs are T11.
- Acceptance:
  - picking "Rewrite this {ask}" shows the input page and does not call `run`
  - typing "shorter" + Enter calls `run` once with `ask == "shorter"`; the provider receives
    "Rewrite this shorter"
  - Enter with a blank answer does nothing
  - Esc returns to the list with the search kept; `run` is never called
  - an action without `{ask}` runs exactly as before (no input page)
- Done: `Action` gained `ask_hint` (the instruction, set by `catalog.all_actions` when
  it uses `{ask}`), so the palette knows without the custom action list. The page shows
  the action name, the field and "Enter to run · Esc to go back"; after Enter it says
  "Thinking…" and ignores Esc and a second Enter until the result shows.

## T8 — In-memory last result (`services/last_result.py, ui/palette/window.py, app.py`)  ·  [x]
Depends on: T4

Add `services/last_result.py` with `LastResult` (`remember(title, result)`, `get()`,
`clear()`), holding only `TextResult` / `MultiResult`, in memory. `GrifoApp` owns one and
passes `last_result` and `remember` to every palette. `_finished` remembers every text
result, quiet runs included. While the search is empty and there is a last result, a "Last
result" row is the first row (the selection still starts on it only if there are no other
rows; otherwise on the first action). Picking it, or Ctrl+Z in the search field when
`isUndoAvailable()` is false, shows the stored result with Copy / Replace / Back.
- Acceptance:
  - `LastResult().get()` is `None`; after `remember("Fix text", TextResult("ok"))` it
    returns that pair; `remember` with an `ActionError` or `OpenUrlResult` is ignored
  - after a palette run returns `TextResult("ok")`, a new palette with an empty search lists
    "Last result" first; picking it shows "ok" with Copy, Replace and Back without calling
    `run`
  - a quiet (Replace selection) run's result is remembered too
  - Ctrl+Z with an empty search and no undo history opens the last result; after typing
    "ab", Ctrl+Z undoes the text and does not open it
  - with a non-empty search the Last result row is not listed
  - a new `GrifoApp` (restart) has no last result; nothing about it is written under the
    config directory
  - a `MultiResult` is shown again with one Copy per item
- Done: the row (key `LAST_KEY`, new Tabler icon `history`) says which action the result
  came from, and works without selected text. A result that arrives after its palette was
  closed is remembered too. Since the first action stays selected, step 7 of `brief.md`
  "How to test at the end" needs Up then Enter (or Ctrl+Z), not just Enter.
- Bug fixed on the way: a run that finished after its palette had been replaced and deleted
  raised `RuntimeError` (test_bug_late_result_of_a_deleted_palette_does_not_raise).

## T9 — Speed and compatible effort in Settings → AI  ·  dropped
Dropped on 2026-12-10 after measuring it. `scripts/bench_effort.py` timed 40 real calls on
`gpt-6.2-sol` (5 per effort level and task, shuffled, after a warm-up): Fix text took a median
of 1.39–1.73 s and Summarize 2.80–3.46 s at every level, with no level consistently faster.
A Settings control that changes nothing would only add noise. `speed` and
`compatible_effort` stay in `config.json` (T2) and keep working when edited by hand.

## T10 — Per-action Options dialog (model, shortcut, Then) and placeholder help (`ui/settings/options_dialog.py, ui/settings/actions_tab.py, services/settings_service.py`)  ·  [x]
Depends on: T2, T4

Replace `ShortcutDialog` with `ActionOptionsDialog` in `ui/settings/options_dialog.py`:
Model ("Default" + the current provider's models, loaded once in the background through
`list_models`; a free-text field for the compatible provider, which has no model list),
Shortcut and Then, with the existing conflict / unsupported-shortcut checks. Each Actions
row gets an **Options…** link; the shortcut chip opens the same dialog; the row shows the
model name when one is set. Choosing a model stores it in `action_models[key][provider]`;
"Default" removes it. On save, entries for keys no longer in `known_keys` are dropped. The
New/Edit action dialog shows: "Placeholders: {clipboard} — what you had copied; {ask} —
Grifo asks you when the action runs."
- Acceptance:
  - clicking Options… on Fix text opens the dialog with Model, Shortcut and Then; the
    shortcut chip opens the same dialog
  - with a fake `list_models` returning two models, Model lists Default and those two after
    the background load; before it finishes it shows Default (or the saved model)
  - a `list_models` failure leaves Model usable with Default and the saved model, and no
    error dialog
  - choosing "gpt-fast" and Save stores `action_models == {"ai_fix": {"chatgpt": "gpt-
    fast"}}` and the row shows "gpt-fast"; choosing Default and Save removes it
  - with the compatible provider, typing a model name and Save stores it under `compatible`
  - every existing shortcut test (conflict, "Already used by", unsupported key, Remove
    shortcut, Then) passes against the new dialog
  - deleting a custom action, or removing a language, drops its `action_models` entry on
    save
  - the action dialog shows the placeholder help text
- Done: `shortcut_dialog.py` was renamed to `options_dialog.py`; `ask_for_options` returns
  `ActionOptions(hotkey, model)` or None. The loaded ChatGPT model list is cached by the
  Actions tab for the next dialog, and a list arriving after the dialog closed is ignored
  (only the exception type is logged). Model overrides are kept per provider and the row
  tag shows the current provider's one; switching provider in the AI tab rewrites the tags.
- Changed after review: no Options… link, shortcut chip or "AI" tag on the rows. Clicking
  a row (or Enter/Space on it) opens the dialog; a press that drags a favorite is not a
  click. The dialog's first line says "AI" or "Local", and the row only shows the model
  tag (when set) and a shortcut problem.

## T11 — Tiny {ask} box at the text cursor for shortcut runs (`ui/palette/ask_box.py, adapters/windows/win32.py, core/ports.py, app.py`)  ·  [x]
Depends on: T7

Add `AskBox` in `ui/palette/ask_box.py`: a small frameless, always-on-top window with one
`QLineEdit` (~320 px, the action name as placeholder), placed above `anchor_for(caret)` and
kept on screen with `place_within`. Add `foreground_window()` and `activate_window(handle)`
to the `Desktop` Protocol, `FakeDesktop` and `adapters/windows/win32.py`. When an action
whose instruction uses `{ask}` runs from its own shortcut (either Then), `on_hotkey`
captures the selection, remembers the foreground window, shows the box and gives it the
focus. Enter (non-blank) closes the box, calls `activate_window(previous)` and continues the
normal flow with the answer (`run_quietly` with the busy bar, or `run_now` in the palette).
Esc or losing the focus closes it without running. If `activate_window` fails, the palette
shows "Click your text and try again" instead of pasting.
- Acceptance:
  - an `{ask}` action shortcut with Then = Replace selection shows `AskBox` and no palette;
    `run` is not called yet
  - typing "shorter" + Enter closes the box, calls `activate_window` with the handle
    `foreground_window` returned before, then shows the busy bar and calls `replace` with
    the result
  - with Then = Show result, Enter opens the palette on the running action with `ask ==
    "shorter"`
  - Esc, or the box losing the focus, closes it; `run`, `replace` and `activate_window` are
    not called
  - Enter with a blank answer does nothing
  - anchors at the four screen edges keep the whole box on screen
  - test_bug_paste_does_not_go_to_grifo: when `activate_window` reports failure, `replace`
    is not called and the palette shows "Click your text and try again"
  - actions without `{ask}` run from their shortcut exactly as before (no box)
  - `scripts/test-windows.ps1` covers `foreground_window` / `activate_window` on Windows
- Done: the box is placed with the busy bar's `place_above`, not `place_within`: that one
  puts a window below the anchor, over the text. The box closes right after
  `activate_window`, not before, because Windows only lets a program choose the next
  focused window while it has the focus. If the focus cannot be given back, nothing runs,
  with either Then.
- Also: no text selected shows the usual message instead of the box; a Grifo shortcut
  pressed while the box is open only brings it to the front; opening the box drops a quiet
  run still going, which would paste into it.

## T12 — Docs and end-to-end check on Windows (`README.md, CLAUDE.md`)  ·  [x]
Depends on: T8, T10, T11

Update `README.md` (per-action Options, Ask AI, placeholders incl. the ask box, last
result) and `CLAUDE.md` (current epic = `docs/epics/ask-faster/`). Build and install on
Windows, run `scripts/test-windows.ps1`, and follow "How to test at the end" in `brief.md`,
writing the outcome of each step in this task's notes.
- Acceptance:
  - README has sections for Options, Ask AI, Placeholders and Last result
  - `CLAUDE.md` points to `docs/epics/ask-faster/` as the current epic
  - `uv run pytest`, `uv run ruff check .` and `uv run ruff format --check .` pass
  - `scripts/test-windows.ps1` passes on Windows
  - every step of brief.md "How to test at the end" is recorded as passed
- Docs done. Two steps of the brief were corrected to match the app: step 3 (Options opens by
  clicking the row) and step 7 (Up then Enter, or Ctrl+Z).
- Bug fixed on the way: step 3 looks for the model in `grifo.log`, but a normal run never
  logged it. Both providers now log the model name, never the text
  (test_bug_the_log_names_the_model_but_never_the_text and the compatible one).
- End-to-end check on Windows (2026-12-10):
  - Step 1, install the new build: passed (`test-windows.ps1` passes, Grifo started).
  - Step 2, Fix text by shortcut: passed (user).
  - Step 3, another model for Improve text: passed (user; the log shows `gpt-6-luna`).
  - Step 4, Ask AI: passed (user).
  - Step 5, `{clipboard}`: passed (user).
  - Step 6, the `{ask}` box: passed (the user's check, on the T11 build).
  - Step 7, Last result: passed (user; the log shows the restart).
  - Seen once during the check: the palette said no text was selected when some was. Not
    part of this epic's features; fixed separately in `adapters/selection.py`.
