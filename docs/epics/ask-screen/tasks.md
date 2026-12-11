# Tasks — ask the AI about the screen

Brief: [`brief.md`](brief.md) · Plan: [`plan.md`](plan.md)

## Status (2026-12-11)
**Not started.** The brief, plan and tasks are written and waiting for the user's review.
Next: T1.

How the user works: one task at a time, staged for review; commit, push, open a PR or merge
only when asked; install every testable version on Windows (`CLAUDE.md`). Tasks are tracked
only in this file — no autodev, no Plane.

## T1 — Pictures in the request (`core/request.py, core/prompts.py, core/screen.py`)  ·  [ ]
Depends on: —
- Acceptance:
  - `repr(Request(..., image=b"..."))` and `repr(Prompt(...))` have no image bytes
  - `shrunk_size(4000, 1000) == (2048, 512)`; `shrunk_size(800, 600) == (800, 600)`
  - `build_screen_prompt` puts the question in `user`, the picture in `image` and the earlier
    turns in order

## T2 — Providers send pictures (`adapters/ai/chatgpt.py, adapters/ai/compatible.py`)  ·  [ ]
Depends on: T1
- Acceptance:
  - check the Sign in with ChatGPT docs again and note the date here
  - ChatGPT body: `input_text` + `input_image` data URL, earlier turns before them, no
    `system` item, `store` false, `stream` true (`httpx.MockTransport`)
  - compatible body: `text` + `image_url`
  - an error about images becomes `NO_IMAGE_SUPPORT` for both
  - on Windows, with the user's ChatGPT model: a picture of a chart gets an answer about it
    (temporary check; the model and time noted here)

## T3 — Shortcut, Settings and tray (`core/shortcuts.py, adapters/storage/config.py, services/settings_service.py, ui/settings/window.py, ui/tray.py`)  ·  [ ]
Depends on: —
- Acceptance:
  - an old `config.json` loads with `ask_screen_hotkey == ""`; it round-trips
  - the shortcut goes through the same checks as Text from screen (invalid, conflict, taken)
  - the tray has **Ask about screen**

## T4 — From the box to the answer (`services/screen_ask.py, app.py, ui/palette/window.py`)  ·  [ ]
Depends on: T2, T3
- Acceptance:
  - `to_png` gives a PNG no larger than 2048 px on its long side
  - shortcut → picker → ask box → the palette opens on the answer; Esc in the ask box or the
    picker brings the focus back to the previous program
  - "Change it…" sends the picture, the question, the answer and the change
  - after the palette closes, no reference to the picture is kept (checked with a weakref
    on a fake)

## T5 — Ask about the picture from Text from screen (`ui/palette/window.py, core/actions.py`)  ·  [ ]
Depends on: T4
- Acceptance:
  - the Text from screen palette has **Ask about the picture** after Copy text; it asks for a
    question and sends the picture, not the text read

## T6 — Custom actions that use the screen (`core/actions.py, adapters/storage/config.py, ui/settings/action_dialog.py, app.py`)  ·  [ ]
Depends on: T4
- Acceptance:
  - `uses_screen` round-trips; old custom actions load with `False`
  - running such an action (palette, shortcut, bar) opens the picker and sends its instruction
    with the picture; `{ask}` still asks

## T7 — Docs and the end-to-end check (`README.md, CLAUDE.md`)  ·  [ ]
Depends on: T5, T6
- Acceptance:
  - README: "Ask about screen" section
  - the "How to test at the end" steps of the brief pass on the user's Windows
