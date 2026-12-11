# Grifo — Composio tools

## Problem
Grifo's results end in the clipboard. Turning a selected text into a Todoist task, a Notion
page, a Slack message, an email draft or a GitHub issue means copying, opening the other app
and pasting into the right fields. The user already connects these apps in
[Composio](https://composio.dev), which runs their tools with the user's own accounts.

## Expected outcome
- **Settings → Integrations → Composio.** The user pastes their Composio API key and the
  **user ID** their accounts are connected under (the same one they use elsewhere; default
  `default`). Grifo shows the connected apps (Gmail, Slack, Notion…) with their status, and
  a **Connect an app** button that opens Composio's sign-in page in the browser.
- **Actions with tools.** A custom action gets a **Tools** list in its Options: the user
  picks Composio tools (for example `TODOIST_CREATE_TASK`). When the action runs, the AI gets
  the selected text, the instruction and those tools, and fills in the tool's fields.
  Example: "Create a task from this; due date if there is one".
- **Confirm before running.** Before any tool runs, the palette shows a card with the tool's
  name and the fields the AI filled ("Create Todoist task · content: Call the bank · due:
  tomorrow"). **Enter** runs it, **Esc** cancels, and the fields can be edited. The action's
  Options has **Ask before running tools** (on at first) for actions the user trusts.
- **Result.** After the tool runs, the AI's short answer shows ("Task created"), with the
  link the tool returned, if any. Errors from Composio show as they come
  ("Gmail is not connected. Connect it in Settings → Integrations.").

## Scope
- Included:
  - Composio's REST API v3.1 with `httpx`: list connected accounts, list toolkits and tools,
    get a tool's schema, execute a tool, create a Connect Link.
  - Tools given to the AI as function tools (with ChatGPT: in a namespace or
    `additional_tools`, as the Sign in with ChatGPT docs require; hosted MCP is not allowed
    there). The tool loop runs in Grifo: the AI asks for a tool, Grifo runs it in Composio,
    sends back the output, the AI answers. At most 5 tool calls per run.
  - At most 10 tools per action, so the request stays small and fast.
  - The Composio key in the `SecretStore`, never in `config.json`, logs or errors.
  - Tool actions in the palette, the selection bar and on a shortcut (with "Show result").
- Out of scope:
  - Other MCP servers or tool platforms (Composio first; the port leaves room for more).
  - Tools without the AI ("run this tool with the text as its field"); could come later.
  - Triggers (Composio events starting Grifo actions).

## Epic acceptance criteria
- Given a valid key and user ID, then Settings lists the connected apps with their status.
- Given a wrong key, then Settings says "Composio didn't accept this key".
- Given Connect an app → Todoist, then the browser opens Composio's page, and after the user
  signs in, Todoist shows as connected when Settings is opened again.
- Given an action with `TODOIST_CREATE_TASK` and "call the bank tomorrow at 10" selected,
  then the card shows the task fields; Enter creates the task and the palette shows "Task
  created".
- Given the card, when the user presses Esc, then nothing is sent to Composio.
- Given Ask before running tools is off, then the tool runs without the card.
- Given the app of a tool is not connected, then the palette shows the message above.
- Given an old `config.json`, then everything loads unchanged and no action has tools.
- The key never reaches the log, `config.json`, an error message or a URL. The selected text
  goes to Composio only inside the fields of a tool the user confirmed (or allowed).

## How to test at the end
1. Settings → Integrations: paste the key and user ID; the connected apps show.
2. New action "Todo" with `TODOIST_CREATE_TASK`; select "pay rent on Friday", run Todo:
   the card shows; Enter: the task is in Todoist.
3. Same with Esc: no task.
4. An action with a Gmail draft tool on a selected reply.

## Constraints
- Same as the earlier epics. Composio is an adapter (`adapters/tools/composio.py`) behind a
  new `ToolProvider` Protocol in `core/ports.py`; the tool loop lives in `core/`/`services/`.
- Composio's free plan: 10,000 tool calls a month. Grifo calls tools only when an action
  asks for them.
