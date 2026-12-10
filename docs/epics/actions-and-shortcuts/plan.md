# Technical plan — custom actions, favorites and action shortcuts

Builds on [`../first-version/plan.md`](../first-version/plan.md): same stack, layers
(`ui → services → core ← adapters`), quality rules and test approach. Nothing here adds a
dependency.

## Overview
```
config.json ──► Settings.custom_actions / favorites / action_hotkeys
                        │
core/catalog.py   all_actions(languages, custom)      ← one list for palette + Settings
core/textfilter   palette_actions(all, favorites, q)  ← favorites when q is empty
core/prompts      prompt_for(key, text, custom)       ← custom instruction + text
core/executor     execute(..., custom)                ← unchanged flow
core/shortcuts    bindings(settings) + conflicts()    ← pure validation
adapters/windows  HotkeyListener: many ids on one thread → on_triggered(binding_id)
app.py            binding "palette" → open palette; "action:<key>" → run directly
```

## Data model

### core/actions.py
`Action` gets an `icon` field so custom actions can choose one (built-ins keep using the
key → icon map in `ui/icon.py` when `icon` is empty):

```python
@dataclass(frozen=True)
class Action:
    key: str
    name: str
    description: str
    kind: Kind
    icon: str = ""  # icon file name without .svg; "" = choose by key


CUSTOM_PREFIX = "custom:"


@dataclass(frozen=True)
class CustomAction:
    id: str  # "custom:<8 hex>", generated once, never reused
    name: str
    description: str
    instructions: str  # the task sent to the AI, before the selected text
    icon: str = "sparkles"

    def to_action(self) -> Action: ...  # Kind.AI, key = id
```

### adapters/storage/config.py
New `Settings` fields (all with defaults, so an old `config.json` loads unchanged):

```python
custom_actions: list[CustomAction] = []  # JSON: list of objects
favorites: list[str] = []  # action keys, in palette order
action_hotkeys: dict[str, ActionHotkey] = {}  # key -> shortcut and "then"


@dataclass(frozen=True)
class ActionHotkey:  # lives in core/shortcuts.py (pure)
    hotkey: str  # e.g. "ctrl+shift+k"
    then: str = "show"  # "show" | "replace"
```

Load rules (never raise, like the rest of `config.py`):
- `custom_actions`: keep items that are objects with a non-empty `name` and `instructions`
  and an `id` starting with `custom:`; strip strings; drop duplicate ids (first wins); an
  unknown `icon` becomes `sparkles`. Name ≤ 60 chars, description ≤ 120, instructions ≤
  4,000 (cut, not rejected).
- `favorites`: strings only, trimmed, duplicates removed, order kept.
- `action_hotkeys`: object of `key -> {"hotkey": str, "then": "show"|"replace"}`; an invalid
  `then` becomes `show`; an empty hotkey drops the entry. Parsing validity is checked by
  `SettingsService`, not here (the file may have been written on another Windows build).
- Keys that point to actions that no longer exist (deleted custom action, removed language)
  are **kept on load** and **pruned on save** by `SettingsService.save` (see below), so a
  temporarily missing language does not wipe the user's choices by surprise.

## Core modules

### core/catalog.py (new)
```python
def all_actions(languages: list[str], custom: list[CustomAction]) -> list[Action]
```
Built-in AI actions, then the translations, then custom actions (in creation order), then the
local ones — the same order the Settings "Actions" tab shows. `default_actions` stays as is
and is called from here. `known_keys(actions) -> set[str]` helps the pruning.

### core/textfilter.py
```python
def palette_actions(actions: list[Action], favorites: list[str], query: str) -> list[Action]
```
- `query` non-empty → `filter_actions(actions, query)` (all actions, as today).
- `query` empty and at least one favorite exists in `actions` → those actions, in
  `favorites` order.
- Otherwise → all actions.

### core/prompts.py
`prompt_for(key, text, custom: Mapping[str, CustomAction] | None = None)`: for a
`custom:` key, the task is `custom[key].instructions`; the user message is built exactly
like the built-ins (`f'{task}\n"""\n{text}\n"""'`) and the shared `INSTRUCTIONS` system
text is kept. Unknown custom key → `None` (the executor then raises "Unknown action").

### core/executor.py
`execute(key, text, languages, provider, custom=None)` passes `custom` to `prompt_for`.
No other change.

### core/shortcuts.py (new, pure)
```python
PALETTE = "palette"                       # binding id of the palette shortcut

def binding_id(action_key: str) -> str     # "action:<key>"
def bindings(settings_like) -> dict[str, str]   # binding id -> hotkey text
def conflicts(bindings: dict[str, str], parse) -> dict[str, str]
    # binding id -> id of the binding it collides with
```
`conflicts` compares parsed `(modifiers, vk)` tuples, so `Ctrl+Shift+K` and
`shift+ctrl+k` collide. `parse` is injected (`parse_hotkey`) to keep `core` free of
adapters. Invalid text is reported separately by the caller.

## Adapters

### adapters/windows/hotkey.py
Add `format_hotkey(text) -> str` (normalized display text: `Ctrl+Shift+K`) — pure, used by
Settings and the tray tooltip.

### adapters/windows/win32.py — `HotkeyListener`
Today (since the "check before saving" fix) it holds one shortcut, `start(hotkey)` returns
`None` or the failure message, a new shortcut is registered **before** the old one is
released (a taken one keeps the old), and asking for the active one does nothing. It
becomes:

```python
class HotkeyListener:
    def __init__(self, on_triggered: Callable[[str], None]): ...
    def start(self, bindings: dict[str, str]) -> dict[str, str]:
        """Switch to these bindings; return binding id -> message for those that failed."""

    def stop(self) -> None: ...
```
- One thread, one message loop; each binding gets a numeric id (1, 2, …) mapped back to its
  binding id; `WM_HOTKEY` → `on_triggered(binding_id)`.
- Same rule as today, per binding: new or changed bindings are registered first; a binding
  that `RegisterHotKey` rejects keeps its old shortcut (if it had one) and is reported in
  the result; the others still switch. Unchanged bindings are left alone.
- `SettingsService.save` calls it (through `register_hotkey`) **before** writing: any failure
  → `ActionError`, nothing saved, Settings stays open with the problem on the right row.
- Tests on Windows (`scripts/test-windows.ps1`): two bindings register; a posted `WM_HOTKEY`
  with the second id calls back with its binding id; one taken binding fails alone and
  keeps its old shortcut.

## Services

### services/palette_service.py
- `actions()` → `all_actions(languages, custom_actions)`.
- `favorites()` → the saved list; `toggle_favorite(key)` → saves through
  `SettingsService` (adds at the end / removes) and returns the new list.
- `run(key, text)` passes the custom map to `execute`.

### services/settings_service.py
- `save(new, api_key)` also writes `custom_actions`, `favorites`, `action_hotkeys`, after:
  1. validating every hotkey with `parse_hotkey` and `conflicts` (raises `ActionError` with
     the first problem; the window already blocks Save, this is the safety net);
  2. pruning favorites and hotkeys whose key is not in `known_keys(all_actions(...))`.
- `new_custom_action(name, description, instructions, icon) -> CustomAction` (generates the
  `custom:` id with `secrets.token_hex(4)`, retrying on the rare clash).
- `hotkey_problems(draft) -> dict[str, str]`: binding id → message ("Invalid shortcut" /
  "Already used by <action name>"), used live by the window.

## UI

### ui/settings/ — tabs
`SettingsWindow` keeps its public attributes (the T12 tests use them) but its body becomes a
`QTabWidget`:
- **General**: languages, palette shortcut, Start with Windows.
- **AI**: provider choice, ChatGPT section, compatible section, Test connection.
- **Actions** (`ui/settings/actions_tab.py`, new): a table with one row per action from
  `all_actions` of the **draft** (so adding a language shows its translation at once):

  | ★ | Icon + name | Shortcut | Then | |
  |---|---|---|---|---|
  | star toggle | "AI" tag like the palette | `QKeySequenceEdit` + clear | Show result / Replace selection | Edit · Delete (custom only) |

  - Above the table: **New action** button and a "Favorites order" list (drag, or Up/Down
    buttons) that appears when there is at least one favorite.
  - Shortcut problems from `hotkey_problems` appear in red under the row and disable Save.
  - The `QKeySequenceEdit` value is converted to Grifo's text (`ctrl+shift+k`); keys
    `parse_hotkey` does not support show "Invalid shortcut".
- **Custom action dialog** (`ui/settings/action_dialog.py`, new): Name, Description,
  Icon (combo with the icons in `ui/assets/icons`), Instruction (multi-line, placeholder
  "e.g. Rewrite the text below as a short, polite email reply."), Save disabled while Name
  or Instruction is empty. Delete asks "Delete “<name>”?".
- Save/Cancel stay at the bottom, outside the tabs, and save everything at once.

### ui/palette/window.py
- Constructor gets `favorites: list[str]` and `toggle_favorite: Callable[[str], list[str]]`.
- The list comes from `palette_actions(actions, favorites, query)`.
- With favorites shown, a small hint under the list: "Favorites · type to search all
  actions".
- Favorite rows show a small filled star after the name.
- **Ctrl+D** toggles the selected action's favorite and refreshes the list (the selection
  stays on the same action when it is still visible).
- New entry point `run_now(key)`: hides the search and list, shows the action as running
  ("Thinking…"/"Running…") and then shows the result like `_activate` does. Option
  `auto_replace=True`: a `TextResult` is passed to `replace` at once and the palette closes;
  `MultiResult`, `OpenUrlResult` and errors behave as usual.

### ui/icon.py
`icon_name(action)` takes the `Action`: its `icon` if set and known, else today's key map.
`available_icons() -> list[str]` for the dialog's combo.

## app.py
- `Listener` Protocol and `ListenerFactory` change to the new signatures; the fake in
  `tests/test_app.py` follows.
- `hotkey_pressed = Signal(str)` carries the binding id (failures are return values now, so
  there is no failure signal).
- `register_hotkey` becomes `register_hotkeys(bindings) -> dict[str, str]`, used by `start()`
  with `bindings(settings)` and by `SettingsService.save` before writing.
- `on_hotkey(binding_id)`:
  - `"palette"` → today's behavior.
  - `"action:<key>"` → `capture_selection`, then `open_palette(text, run_now=key,
    auto_replace=(then == "replace"))`. Empty selection → the palette shows "No text
    selected — …" (same message as today).
- At start, `_hotkey_failed(binding_id, message)`: tray message naming the action ("Could not register
  Ctrl+Shift+K for Fix text: another program is using it."), and Settings opens on the tab
  with the problem.
- Tray tooltip keeps showing only the palette shortcut.

## Decisions
| Decision | Alternatives | Reason |
|---|---|---|
| Favorites filter the empty-search view; search covers all | Favorites only, everywhere; pin favorites on top of the full list | Short list by default without ever hiding an action |
| No favorites = show all | Start with built-in favorites | Old configs and new users see what they see today |
| Custom actions are AI only, instruction + appended text | Template with `{text}`; local/regex actions | Same prompt shape as the built-ins, nothing to learn, no escaping rules |
| Built-in actions are not editable | Editable prompts | Keeps the scope small; un-favoriting hides them from the default view |
| Action shortcut runs through the palette window (`run_now`) | Separate toast window; silent run | Reuses the worker, result and error views; the user always sees progress and errors |
| Then = Show result by default | Replace by default | AI output is not guaranteed; the user opts in to auto-replace per action |
| One listener thread for all shortcuts | One thread per shortcut | `RegisterHotKey` ids are per thread; one loop is simpler to stop and test |
| A taken shortcut fails alone | All-or-nothing | One conflict must not disable the palette shortcut |
| Prune stale keys on save, not on load | Prune on load | A load with an odd language list must not silently delete choices |
| Settings in tabs | One long page | The Actions table needs room; tabs keep each part readable |

## Risks
- **Focus after an action shortcut**: the palette steals focus while running; `replace_with`
  already hides it before pasting (same as Replace today), so the paste goes back to the
  source program. Manual check on Windows is part of the last task.
- **Modifiers still held** when an action shortcut fires (Ctrl+Shift+K): `capture_selection`
  already waits for them to be released before Ctrl+C. Shift held during the paste could
  turn Ctrl+V into Ctrl+Shift+V in some programs → `replace_with` also waits for modifiers
  (`modifiers_down`) before `send_paste` (small change, with a test).
- **Shortcuts that apps use** (Ctrl+Shift+K is "delete line" in VS Code): `RegisterHotKey`
  wins globally, so the Settings help text says "Global: works in every program and
  overrides their own shortcut".
- **`QKeySequenceEdit` produces keys `parse_hotkey` does not know** (punctuation, arrows) →
  "Invalid shortcut"; extending the key table is a later, separate change.
- **Large custom instructions** cost plan usage → limit to 4,000 characters.

## Task order
See `tasks.md`. Pure core and config first (T1–T4), then Settings (T5–T8), palette (T9),
the Windows listener and wiring (T10), and docs/build (T11). T0 fixes the crash at test exit
before the UI grows.
