# Tasks — Composio tools

Brief: [`brief.md`](brief.md) · Plan: [`plan.md`](plan.md)

## Status (2026-12-11)
**Not started.** The brief, plan and tasks are written and waiting for the user's review.
Next: T1.

How the user works: one task at a time, staged for review; commit, push, open a PR or merge
only when asked; install every testable version on Windows (`CLAUDE.md`). Tasks are tracked
only in this file — no autodev, no Plane.

## T1 — Check tool calls on both AIs (notes only, in this file)  ·  [ ]
Depends on: —
- Acceptance:
  - with the user's ChatGPT sign-in, a temporary script sends one function tool (in a
    namespace or `additional_tools`, as the docs say) and gets a `function_call` back; the
    exact request and stream events are noted here
  - the same with the compatible API (OpenAI or OpenRouter)
  - with the user's Composio key: `GET /connected_accounts` and `GET /tools/{slug}` for one of
    their apps work; the response shapes are noted here (no key, user data or text in the notes)

## T2 — The tool loop (`core/tools.py, core/ports.py, core/actions.py`)  ·  [ ]
Depends on: T1
- Acceptance:
  - with fakes: a call is confirmed, executed and its output sent back; the text answer ends
    the run
  - `confirm` returning edited fields executes those fields; returning `None` ends with
    `TOOL_DECLINED` and executes nothing
  - a sixth call ends with `TOO_MANY_TOOL_CALLS`
  - an action with 11 tools is refused when saved

## T3 — Providers call tools (`adapters/ai/chatgpt.py, adapters/ai/compatible.py`)  ·  [ ]
Depends on: T1, T2
- Acceptance:
  - ChatGPT: the body has the tools in the shape from T1, `store` false, `stream` true; a
    stream with a `function_call` item gives a `Reply` with that call; history items are sent
    back (`httpx.MockTransport`)
  - compatible: `tools`, `tool_calls` and `role: tool` messages
  - a run without tools sends exactly the same body as today

## T4 — Composio adapter (`adapters/tools/composio.py`)  ·  [ ]
Depends on: T1
- Acceptance (`httpx.MockTransport`):
  - every request has `x-api-key`; the key is in no URL, log line or error
  - `connections`, `tools`, `search`, `execute`, `connect_link`, `connection` parse the shapes
    noted in T1
  - 401, 402, 404, 429, a timeout and bad JSON give the messages of the plan
  - a tool whose app is not connected gives `NOT_CONNECTED` with the app name

## T5 — Integrations in Settings (`services/integrations.py, adapters/storage/config.py, ui/settings/integrations_tab.py, ui/settings/window.py, app.py`)  ·  [ ]
Depends on: T4
- Acceptance:
  - the key is saved in the vault, shown masked, and can be cleared; `composio_user_id`
    round-trips, default `default`
  - **Test** shows "Connected: N apps" or the adapter's message
  - the connected apps list shows their status; **Connect an app** opens the browser and the
    list updates when the account becomes `ACTIVE`

## T6 — Tools in the action options (`ui/settings/options_dialog.py, services/settings_service.py`)  ·  [ ]
Depends on: T5
- Acceptance:
  - a custom action's Options lists the picked tools and searches the tools of connected apps
  - an eleventh tool is refused with a message; **Ask before running tools** is on by default
  - `tools` and `confirm_tools` round-trip; old actions load with none

## T7 — Confirm and run (`ui/palette/tool_card.py, ui/palette/window.py, services/palette_service.py, app.py`)  ·  [ ]
Depends on: T3, T6
- Acceptance:
  - running an action with tools shows the card with the tool name and the fields; Enter runs
    it, Esc cancels and nothing reaches Composio (checked on the fake)
  - edited fields are the ones executed
  - with Ask before running tools off, no card shows
  - the result shows the AI's answer; a shortcut run with tools opens the palette
  - works from the palette, the selection bar (if built) and a shortcut

## T8 — Docs and the end-to-end check (`README.md, CLAUDE.md`)  ·  [ ]
Depends on: T7
- Acceptance:
  - README: "Composio tools" section (key, user ID, connect, an example action)
  - the "How to test at the end" steps of the brief pass on the user's Windows
