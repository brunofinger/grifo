# Tasks — custom actions, favorites and action shortcuts

Same rules as [`../first-version/tasks.md`](../first-version/tasks.md): Google docstrings
everywhere, unit tests for all new code, a `test_bug_<short_description>` regression test
for every bug (in the same commit as the fix), no network / real keyboard / real clipboard
in tests. Always run `uv run pytest`, `uv run ruff check .` and
`uv run ruff format --check .`; tasks that touch `adapters/windows/` also run
`scripts/test-windows.ps1` on Windows. All first-version tests keep passing.

## T0 — Crash at test exit  ·  [x]
`uv run pytest` passed but often ended with a segfault (exit 139) or `malloc(): unaligned
tcache chunk detected` while the interpreter shut down.
- Acceptance:
  - Find the cause and write it down in the commit message.
  - Regression tests `test_bug_*` that fail before the fix.
  - `uv run pytest` ends with no crash and exit code 0, 5 runs in a row.
- Done: lambdas that capture `self`, connected to a window's own widgets, are held
  strongly by PySide, so every closed palette and Settings window leaked (one Grifo session
  that opened both 10 times segfaulted on Quit, every time). The leftovers were destroyed
  after `QApplication` at exit. Fixed with bound methods, `GrifoApp.close_windows()` (on
  Quit and after the event loop) and deleting replaced windows. That exposed a second bug:
  a result view's pending `deleteLater` (Back via Backspace) crashed Qt if the palette was
  destroyed first. The palette now unparents and keeps the dropped view instead. Regression
  tests: `test_bug_closed_*_is_not_kept_alive_by_its_own_signals`,
  `test_bug_replaced_windows_are_deleted`, `test_bug_quit_deletes_windows_and_tray`,
  `test_bug_quit_after_reopening_windows_does_not_crash` (subprocess) and
  `test_bug_back_by_shortcut_then_closing_the_palette_does_not_crash`. 10 full runs in a row
  with exit 0.

## T1 — Custom actions in the core (`core/actions.py`, `core/catalog.py`, `core/prompts.py`, `core/executor.py`)  ·  [x]
- Acceptance:
  - `Action` has `icon` defaulting to `""`; every existing call still works unchanged.
  - `CustomAction("custom:ab12cd34", "Bullets", "As a list", "Turn the text below into a
    bulleted list").to_action()` → `Action(key="custom:ab12cd34", kind=Kind.AI,
    icon="sparkles", …)`.
  - `all_actions(["English", "Spanish"], [c1, c2])`: starts like `default_actions`, has `c1`
    then `c2` right after the last built-in AI action and before `uppercase`.
  - `all_actions([...], [])` equals `default_actions([...])`.
  - `prompt_for("custom:ab12cd34", "hi", {c.id: c})` → `Prompt` with the shared
    `INSTRUCTIONS` and `user == 'Turn the text below into a bulleted list\n"""\nhi\n"""'`.
  - `prompt_for("custom:missing", "hi", {})` and `prompt_for("custom:x", "hi")` → `None`.
  - `execute("custom:ab12cd34", "hi", [], fake, custom={...})` → `TextResult` with the fake's
    answer, one `complete` call; an unknown custom key → `ActionError("Unknown action:
    custom:missing")`.
  - `known_keys(all_actions(...))` contains every key in the list.

## T2 — Settings fields (`adapters/storage/config.py`)  ·  [x]
- Acceptance:
  - A first-version `config.json` (no new keys) loads with `custom_actions == []`,
    `favorites == []`, `action_hotkeys == {}` and every old value unchanged.
  - `save()` + `load()` round-trips custom actions (accents in UTF-8), favorites in order and
    action hotkeys with `then`.
  - Bad items are dropped without an exception: a custom action without `name` or
    `instructions`, with an `id` not starting with `custom:`, or a repeated `id` (first
    wins); a non-string favorite; a hotkey entry that is not an object or has an empty
    `hotkey`.
  - An unknown `icon` becomes `"sparkles"`; `then: "xyz"` becomes `"show"`; favorites lose
    duplicates and keep order; long fields are cut to 60 / 120 / 4,000 characters.
  - Favorites and hotkeys pointing to unknown keys are kept on load.
- Done: `ActionHotkey` and the `show`/`replace` options live in `core/shortcuts.py` (T4 adds
  the rest); the icon names a custom action may use are `core.actions.ICON_NAMES`, kept in
  sync with `ui/assets/icons` by a test, so the config adapter can check icons without
  importing the UI. `SettingsService.settings` also copies the new lists, so the window's
  draft cannot change the saved settings behind Save.

## T3 — Palette list with favorites (`core/textfilter.py`)  ·  [x]
- Acceptance:
  - `palette_actions(actions, [], "")` → all actions in order.
  - `palette_actions(actions, ["ai_translate:English", "ai_fix"], "")` → exactly those two,
    English first.
  - Favorites that are not in `actions` are ignored; if none is left → all actions.
  - `palette_actions(actions, ["ai_fix"], "upper")` → `[Uppercase]` (search ignores
    favorites); `"úpper"` gives the same.

## T4 — Shortcut bindings (`core/shortcuts.py`, `adapters/windows/hotkey.py`)  ·  [x]
- Acceptance:
  - `bindings(settings)` → `{"palette": "ctrl+alt+space", "action:ai_fix": "ctrl+shift+k"}`
    for a settings object with that action hotkey; actions without a hotkey are absent.
  - `conflicts({"palette": "ctrl+alt+space", "action:ai_fix": "Alt+Ctrl+Space"},
    parse_hotkey)` reports both ids, each pointing to the other.
  - Different shortcuts → `{}`; invalid text is skipped by `conflicts` (not raised).
  - `format_hotkey("ctrl+shift+k") == "Ctrl+Shift+K"`, `format_hotkey("alt+f12") ==
    "Alt+F12"`, `format_hotkey("ctrl+alt+space") == "Ctrl+Alt+Space"` (modifiers always in
    the order Win, Ctrl, Alt, Shift); invalid →
    `ValueError`.
  - `core/shortcuts.py` imports nothing from `adapters` (architecture test).

## T5 — Settings in tabs (`ui/settings/window.py`)  ·  [x]
Pure reorganization: no new behavior.
- Acceptance:
  - The window has a `QTabWidget` with tabs "General", "AI" and "Actions" (the last one empty
    for now) and Save/Cancel outside the tabs.
  - Every T12 test passes without changes to what it asserts (widget attributes keep their
    names; only tests that need a tab to be visible may switch to it first).
  - `show_hotkey_problem(message)` switches to the tab that shows the shortcut.
  - Manual: screenshots of the three tabs, light and dark, approved by the user.

## T6 — Actions tab: list and favorites (`ui/settings/actions_tab.py`, `services/settings_service.py`)  ·  [x]
Decided with the user: stars save at once (like Ctrl+D in the palette, through
`SettingsService.set_favorites`), so Save, Cancel and "Save your changes?" are only about
the other settings, and the palette and Settings never overwrite each other's favorites.
One list, not two: a "Favorites" section on top (palette order) and "All other actions"
below. Favorites are reordered by press-and-drag (the first try with ↑/↓ buttons did not
work for the user, who preferred dragging); Alt+Up/Down on a focused star is the keyboard
way.
- Acceptance (pytest-qt):
  - The tab lists every action of `all_actions(draft.languages, draft.custom_actions)` with
    its icon, name, description and the "AI" tag on AI actions.
  - Each row starts with a star button: a filled star in the `favorite` theme color (gold,
    readable in light and dark) for favorites, an empty muted star otherwise. Clicking it,
    or Space when it has focus, toggles the favorite and saves at once.
  - Favorites are shown first, in palette order, with a grip icon and an open-hand cursor.
    Pressing on a favorite (not its star) and dragging moves it live under the mouse; the
    new order is saved once, on release. A click, a move shorter than the drag distance or
    a drop in the same place saves nothing; other actions and the right button do not drag.
  - Alt+Up/Alt+Down on a favorite's focused star move it one place and save; past either
    end nothing happens.
  - Adding the language "French" in General shows "Translate to French" in the tab without
    saving.
  - With no favorites, the section shows "No favorites: the palette shows every action".
  - The tab reloads the favorites when the window is activated (Ctrl+D in the palette may
    have changed them); a failed write is logged and the tab shows what is saved.
  - Star changes do not count as unsaved changes.
  - `SettingsService.save` prunes favorites whose key is not in the actions of the saved
    settings (e.g. a removed language), keeps the rest in order and still keeps favorites
    set in the palette after the window opened.
  - The palette's ★ uses the same `favorite` color.

## T7 — Custom action editor (`ui/settings/action_dialog.py`, `ui/icon.py`, `services/settings_service.py`)  ·  [x]
Decided: custom actions are saved when the dialog's Save (or the delete question) is
confirmed, like the stars, not with the window's Save. A favorite or shortcut of a custom
action then never points to an action that Cancel threw away.
- Acceptance (pytest-qt):
  - **New action** (top right of the Actions tab) opens the dialog with empty fields; Save
    is disabled until Name and Instruction are non-blank.
  - The Icon combo lists `available_icons()` (every `.svg` in `ui/assets/icons` but the
    interface's own star and grip), with "sparkles" selected by default.
  - Saving adds a row to the Actions tab and to the saved settings at once; the new
    action's id matches `^custom:[0-9a-f]{8}$`. A blank name or instruction is refused by
    the service ("A custom action needs a name and an instruction."), a failed write shows
    "Could not save: …".
  - `new_custom_action` with a generator that clashes once retries and returns a different
    id.
  - Edit on a custom row opens the dialog filled in; saving changes name/instruction/icon
    and keeps the id and the place in the list.
  - Delete asks "Delete “Bullets”?"; confirming removes the row, its star and its shortcut
    from the saved settings; cancelling changes nothing.
  - Built-in rows have no Edit/Delete.
  - Custom action changes do not count as unsaved changes of the window.
  - `icon_name(action)` returns `action.icon` when it is set and exists, otherwise the
    first-version key map (translations → "language").
  - T10 note: deleting a custom action with a shortcut must also release that shortcut.

## T8 — Action shortcuts in Settings (`ui/settings/actions_tab.py`, `ui/settings/shortcut_dialog.py`, `services/settings_service.py`)  ·  [x]
Decided: rows were too full for a key field and a combo each, so every row has a shortcut
chip ("Set shortcut" or "Ctrl+Shift+K · Replace") that opens a small dialog. Unlike stars,
shortcuts are part of the window's draft and saved with Save, since Windows must accept them
first (T10). Until T10 they are saved but do not fire yet.
- Acceptance (pytest-qt):
  - Each row has a shortcut chip; its dialog records one key combination (a
    `QKeySequenceEdit`, Win shown as Meta by Qt), and has a "Then" combo (Show result /
    Replace selection, default Show result) enabled only when there is a usable shortcut,
    and Remove shortcut when there is one.
  - Recording Ctrl+Shift+K on Fix text puts `{"ai_fix": ActionHotkey("ctrl+shift+k",
    "show")}` in `draft().action_hotkeys`; Remove takes it out; Cancel changes nothing.
    Shortcut edits count as unsaved changes.
  - Keys `parse_hotkey` rejects (e.g. Ctrl+,) → the dialog says what Grifo can use and its
    Save is disabled.
  - The same shortcut on two actions, or equal to the palette shortcut (even written in
    another order) → both sides show "Already used by <other name>" ("Already used by the
    palette" on the action, next to the palette field for the palette) and Save is
    disabled; fixing one re-enables Save. Problems saved before show when the window opens.
  - `SettingsService.hotkey_problems(draft)` returns the same messages (unit test without
    Qt); shortcuts of actions that no longer exist are ignored.
  - `SettingsService.save` raises `ActionError` for a conflict that slipped past the window
    and prunes hotkeys of unknown keys.
  - The tab shows the help text "Global shortcuts work in every program and override that
    program's own shortcut."

## T9a — Palette: favorites and Ctrl+D (`ui/palette/window.py`, `services/palette_service.py`)  ·  [x]
Built before T4–T8 so favorites could be tested on Windows early (stars set with Ctrl+D,
no Settings UI needed).
- Acceptance (pytest-qt):
  - With favorites `["ai_translate:English", "ai_fix"]`, the list shows those two in that
    order and the hint "Favorites · type to search all actions"; with none, no hint and all
    actions (all T10/T11 first-version tests unchanged).
  - Typing "upper" shows Uppercase; clearing the search returns to the favorites.
  - Favorite rows show a star.
  - Ctrl+D on the selected row calls `toggle_favorite(key)` and refreshes the list from its
    return value; the selection stays on the same action if it is still visible.
  - `PaletteService.toggle_favorite("ai_summarize")` adds it at the end and saves; calling it
    again removes it.
  - `PaletteService.actions()` includes the custom actions; `run("custom:…", text)` reaches
    the provider with the custom instruction.
- Done: Ctrl+D saves at once through `SettingsService.set_favorites` (only the favorites;
  `on_saved` is not called). A favorite that cannot be saved is logged and left unchanged.
  Custom actions use their own icon in the row.

## T9b — Palette: run an action directly (`ui/palette/window.py`)  ·  [x]
- Acceptance (pytest-qt):
  - `run_now("ai_fix")` without auto-replace: the list is hidden, the row shows
    "Thinking…", then the result view with Copy/Replace/Back.
  - `run_now("ai_fix", auto_replace=True)` with a `TextResult` calls `replace` once and
    closes; with an error, the error view stays open with its button; with a `MultiResult`
    the results are shown; with `OpenUrlResult` the URL opens and the palette closes.
  - `run_now` with no selected text shows "No text selected — …" and does not call `run`.

## T10 — Several global shortcuts and wiring (`adapters/windows/win32.py`, `adapters/replace.py`, `app.py`)  ·  [x]
- Acceptance:
  - `GrifoApp.start()` calls `listener.start({"palette": …, "action:ai_fix": …})` with every
    binding from the settings (fake listener).
  - The fake listener triggering `"palette"` opens the palette as today; triggering
    `"action:ai_fix"` captures the selection and opens the palette in `run_now("ai_fix")`
    with `auto_replace` matching the saved `then`.
  - Saving settings switches the whole set once, before writing; a taken action shortcut →
    nothing saved, every old shortcut still works, and Settings stays open on the Actions tab
    with "… is used by another program" on that row.
  - At start, a failed `"action:ai_fix"` → tray message containing "Ctrl+Shift+K" and "Fix
    text", and Settings opens on the Actions tab with the row's problem shown; the palette
    shortcut failing still opens the General tab (first-version test unchanged).
  - `replace_with` waits for `modifiers_down()` to be false (up to 500 ms) before
    `send_paste`; the first-version call-order test is updated for the extra checks only.
  - On Windows (`scripts/test-windows.ps1`): two bindings register at once; a posted
    `WM_HOTKEY` with the second id calls `on_triggered` with its binding id; one taken
    binding is reported alone, keeps its old shortcut, and the other still triggers; `stop`
    unregisters everything.
  - Manual on Windows: Ctrl+Shift+K with Replace selection fixes the text in Notepad; the
    palette shortcut keeps working at the same time.
- Decisions (T9b + T10, built and tested together):
  - Fixing as you type: with nothing selected, an action shortcut selects the word just
    typed (Ctrl+Shift+Left) and runs on it (`capture_selection_or_word`). Programs that copy
    the whole line when nothing is selected (VS Code) give the line instead.
  - "Replace selection" runs quietly (`PaletteWindow.run_quietly`): the palette stays
    hidden and only a tiny progress bar (`ui/palette/busy_bar.py`, no focus, no mouse) shows
    above the text cursor (`Desktop.caret_position`, from `GetGUIThreadInfo`), or above the
    mouse pointer in programs that do not report it (browsers, Electron). The palette
    appears only for an error, several results or no text. `keep_spacing` keeps the
    original's spaces around the result.
  - All shortcuts live on one listener thread (`RegisterHotKey` delivers to the thread that
    registered); switching registers each new shortcut before releasing its old one.
  - Known limit: swapping two of Grifo's own shortcuts in one save reports a false "another
    program" failure; set one to something else first.

## T11 — Docs, build and end-to-end check  ·  [x]
- Acceptance:
  - README: short sections "Custom actions", "Favorites" and "Action shortcuts", and the
    status line mentions this epic.
  - `CLAUDE.md` "Planning" points to this epic as the current one.
  - `scripts/build-windows.ps1` builds; the brief's "How to test at the end" script passes on
    Windows (user's manual check).
