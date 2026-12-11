# Technical plan — selection bar

Builds on `docs/epics/screen-text/plan.md`. Layers, docstrings, test and regression-test rules
are unchanged (see `CLAUDE.md`).

## Design

### Core (`core/`)
- `core/gesture.py` (new): pure rules that turn mouse events into "the user may have
  selected text".
  - `MouseEvent(kind, x, y, time_ms, ibeam, shift)`; `kind` is `down`, `up`, `wheel`.
  - `GestureTracker.feed(event) -> Gesture | None`. A `Gesture(x, y)` comes on `up` after a
    drag of at least `MIN_DRAG = 6` px that started on an I-beam cursor, after a double or
    triple click (`DOUBLE_CLICK_MS` from the system, passed in), or after a Shift+click on an
    I-beam. Anything else gives `None`.
- `core/recognize.py` (new): `recognize(text, units) -> Recognized | None`.
  - `Recognized(kind, key, label, value)`: `kind` in `link`, `email`, `math`, `unit`,
    `json`, `color`, `path`; `key` is the action it offers (`open_link`, `write_email`,
    `copy_value`, `format_json`, `open_folder`); `label` is what the bar shows (`13.8`,
    `8.05 km`); `value` is what the action uses.
  - Math is parsed with `ast` (numbers, `+ - * / % **`, parentheses, `x` as times, decimal
    comma); never `eval`. Durations (`3h20 + 45min`) in a small rule of their own.
  - Units: a fixed table (length, mass, temperature, volume, speed); `units` is `metric` or
    `imperial` and picks the target.
  - Only the whole selection is recognized (trimmed, at most 2,000 characters), never a part.
- `core/bar.py` (new): `MAX_BAR = 5`, `BAR_FULL = "The bar holds up to 5 actions"`,
  `default_bar(languages) -> list[str]`, `bar_actions(keys, actions, favorites) -> list[Action]`
  (known keys only, in the favorites order, then the rest), `toggle_bar(keys, key) -> list[str]`
  (raises `ValueError(BAR_FULL)`).
- `core/actions.py`:
  - `CustomAction.url: str = ""`. With a URL the action is `Kind.OPEN_URL`; its instruction is
    not used. `fill_url(template, text) -> str` puts the URL-encoded text in `{text}`.
  - `DEFAULT_URL_ACTIONS`: Google, YouTube, Wikipedia, Google Maps (`url:google`, …).
  - `web_search` leaves `_LOCAL`; `search_url` goes away.
  - Recognized actions are `Kind.LOCAL` keys run by `run_local(key, value)`.
- `core/ports.py`:
  - `InputWatcher` Protocol: `start(on_mouse, on_key)`, `stop()`. `on_key` only says "a key
    went down", never which.
  - `Desktop` gets `read_selection() -> str | None` (UI Automation; `None` when it cannot),
    `window_facts(hwnd) -> WindowFacts` (`process`, `fullscreen`, `password_focused`) and
    `double_click_ms() -> int`.

### Adapters
- `adapters/windows/input_watch.py` (new): `WH_MOUSE_LL` and `WH_KEYBOARD_LL` hooks on their own
  thread with a message loop (like `hotkey.py`). The hook procedure only records the event,
  reads `GetCursorInfo` for the I-beam and the Shift state, and returns at once
  (`CallNextHookEx`); events go to Qt through a queued signal.
- `adapters/windows/uia.py` (new): UI Automation through `comtypes` (MIT): focused element →
  `TextPattern` → `GetSelection` → text, on a pool thread with a 150 ms timeout. `IsPassword`
  for `password_focused`. This is the epic's one new dependency; T2 measures its size.
- `adapters/windows/win32.py`: `window_facts` (process name from the window's PID,
  full screen when the window covers its monitor) and `double_click_ms`.
- `adapters/storage/config.py`: `bar_enabled: bool = True`, `bar_actions: list[str]`
  (default from `default_bar`), `bar_never: list[str]` (process names, lowercase),
  `units: str = "metric"`. Loading moves `web_search` in favorites, hotkeys and models to
  `url:google` and adds the default URL actions once (`url_actions_added: bool`).

### Services
- `services/selection_bar.py` (new): `SelectionBarService(desktop, settings, palette_service)`.
  `on_gesture(gesture) -> BarModel | None`: `None` when the bar is off, the program is in
  `bar_never`, the window is full screen or a password field has the focus. Otherwise
  `BarModel(anchor, actions, recognized, text)`; `text` comes from `read_selection()` and may
  be `None` (then the text is captured on click).
- `services/settings_service.py`: `toggle_bar` with the limit; the new General settings.

### UI
- `ui/bar/selection_bar.py` (new): `SelectionBar(QWidget)`: frameless, always on top, never
  activated (`Qt.WindowDoesNotAcceptFocus`, `WA_ShowWithoutActivating` and `WS_EX_NOACTIVATE`
  through `effects`). Up to 5 icon buttons with tooltips, the recognized label first when there
  is one, then **…**. Placed 8 px above the gesture point, inside the screen; below it when
  there is no room. Hides after 3 s without the mouse over it, on any key, wheel or click
  outside, or when another gesture starts. Signals `picked(key)` and `more()`.
- `ui/settings/options_dialog.py`: **Show in bar** check box; refusal under it when full.
- `ui/settings/actions_tab.py`: **New link** button and a **Link** field for URL actions.
- `ui/settings/window.py`: General → **Selection bar** group: on/off, **Never show in**
  (process names, one per line) and **Units**.
- `ui/tray.py`: **Selection bar** check item.
- `app.py`: owns the watcher and the bar. Gesture → `on_gesture` on a pool thread → show the bar.
  `picked(key)` runs the action like a shortcut with **Show result** (`_run_action`), using the
  text read by UI Automation when there is one, else capturing it; a recognized action runs
  locally; `{ask}` opens the ask box at the bar. `more()` opens the palette with the text.

## Privacy
The text read before a click stays in memory in `BarModel` and is dropped when the bar hides.
It never reaches the log, the disk or the network unless the user clicks an AI action.
No Ctrl+C is ever sent before a click.

## Risks
- UI Automation coverage differs between programs; T2 measures it on Notepad, Edge, Chrome,
  Word, VS Code, Windows Terminal and Explorer before the rest is built on it.
- A slow hook procedure makes the whole mouse lag; the hook only queues events.
- Some programs use an I-beam cursor for non-text drags; `bar_never` is the way out.
