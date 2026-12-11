# Technical plan — Composio tools

Builds on `docs/epics/ask-faster/plan.md`. Layers, docstrings, test and regression-test rules
are unchanged (see `CLAUDE.md`).

## What the docs allow (read 2026-12-11)
- **Sign in with ChatGPT**: function and custom tools are supported "in namespaces or
  supply them through `additional_tools` input items". Hosted MCP/connectors and
  `tool_search` are **not** supported. So Grifo cannot hand Composio's MCP URL to the AI; it
  gives the AI function tools and runs them itself. T1 settles the exact request shape.
- **Composio REST v3.1** (`https://backend.composio.dev/api/v3.1`, header `x-api-key`):
  - `GET /connected_accounts?user_ids=…&statuses=ACTIVE` — connected apps.
  - `GET /tools?toolkit_slug=…&query=…` and `GET /tools/{slug}` — tools and their
    `input_parameters` (JSON Schema).
  - `POST /tools/execute/{slug}` with `user_id`, `arguments` → `{data, error, successful}`.
  - `POST /tool_router/session` then `POST /tool_router/session/{id}/link` with a toolkit →
    `redirect_url` (Connect Link); poll `GET /connected_accounts/{id}` until `ACTIVE`.
  - Errors: `{"error": {"message", "code", "status", …}}`; 401, 402 (credits), 403, 404, 429.
  - The user brings their own project key, so no key ships inside the `.exe`.

## Design

### Core (`core/`)
- `core/tools.py` (new):
  - `Tool(slug, name, description, parameters)`, `ToolCall(id, slug, arguments)`,
    `ToolOutput(call_id, output)`, `Connection(toolkit, status, id)`.
  - `MAX_ACTION_TOOLS = 10`, `MAX_TOOL_CALLS = 5`; messages: `TOOL_DECLINED`,
    `TOO_MANY_TOOL_CALLS`, `NOT_CONNECTED` ("{app} is not connected. Connect it in
    Settings → Integrations.").
  - `run_with_tools(provider, tools_port, prompt, tools, options, confirm) -> str`: the loop.
    Asks the provider; for each tool call, `confirm(call) -> ToolCall | None` (edited fields,
    or `None` to cancel the whole run); executes; sends the outputs back; stops on a text
    answer or after `MAX_TOOL_CALLS`.
- `core/ports.py`:
  - `Provider.complete_tools(prompt, history, tools, options) -> Reply`, where `Reply` is
    `text: str | None` and `calls: list[ToolCall]`. `history` is the earlier calls and outputs.
  - `ToolProvider` Protocol: `check_ready()`, `connections()`, `tools(slugs)`,
    `search(query, toolkit)`, `execute(call)`, `connect_link(toolkit) -> (url, account_id)`,
    `connection(account_id)`.
- `core/actions.py`: `CustomAction.tools: tuple[str, ...] = ()` and
  `confirm_tools: bool = True`.

### Adapters
- `adapters/tools/composio.py` (new): `ComposioProvider(store, user_id, client)` over `httpx`;
  maps HTTP errors to `ActionError` with clear messages (401 → "Composio didn't accept this
  key", 402 → "Your Composio credits ran out", 429 → "Composio is busy; try again in a
  minute"). The key is read from the `SecretStore` at each call and never logged.
- `adapters/ai/chatgpt.py`: tools in the shape T1 finds; reads `function_call` output items
  from the stream (`response.output_item.done`); history as `function_call` and
  `function_call_output` input items.
- `adapters/ai/compatible.py`: `tools` (`type: function`), `tool_calls` in the reply,
  `role: tool` messages in the history.
- `adapters/storage/config.py`: `composio_user_id: str = "default"`; custom actions
  round-trip `tools` and `confirm_tools`. The key lives in the vault as `composio_api_key`.

### Services
- `services/integrations.py` (new): `IntegrationsService`: save/clear the key and user ID,
  `test()`, `connections()`, `connect(toolkit)` (opens the browser, then polls in the
  background for up to 5 minutes), `search_tools(query)`.
- `services/palette_service.py`: `run` uses `run_with_tools` when the action has tools. The
  `confirm` callback blocks the worker thread on a `threading.Event` until the UI answers.

### UI
- `ui/settings/integrations_tab.py` (new): Composio key (masked), user ID, **Test**, the
  connected apps with status, **Connect an app** (toolkit search box).
- `ui/settings/options_dialog.py`: **Tools** for custom actions: search Composio tools of the
  connected apps, pick up to 10, and **Ask before running tools**.
- `ui/palette/tool_card.py` (new): the confirmation page: tool name, one field per top-level
  string/number/boolean argument, the rest as JSON text; **Run** (Enter) and **Cancel** (Esc).
- `ui/palette/window.py`: shows the card when the run asks; a shortcut run with tools always
  opens the palette (Then = Show result) so the card can show.
- `app.py`: builds the Composio adapter and passes it down.

## Privacy and safety
- The key is only in the `SecretStore`; never in `config.json`, logs, errors or URLs.
- The selected text reaches Composio only inside the arguments of a tool the user confirmed
  (or allowed with Ask before running tools off). Tool outputs stay in memory.
- No tool runs without a custom action that names it.
