# Tasks — text from the screen, read aloud

Same rules as [`../first-version/tasks.md`](../first-version/tasks.md): Google docstrings
everywhere, unit tests for all new code, a `test_bug_<short_description>` regression test for
every bug (in the same commit as the fix), no network / real keyboard / real clipboard / real
screen / real sound in tests. Always run `uv run pytest`, `uv run ruff check .` and
`uv run ruff format --check .`; tasks that touch `adapters/windows/` or packaging also run
`scripts/test-windows.ps1` on Windows.

Delivery (see `plan.md`): **PR 1 Text from the screen** T1–T5 · **PR 2 Read aloud and docs**
T6–T8.

## Status (handoff, 2026-12-10)
**Every task is done.** The user tested both features in the installed app on their Windows
and they work. One step was not tested: reading Portuguese from the screen (step 5), because
their Windows has only English.

Both pull requests are merged into `master`:
- PR 1, Text from the screen (T1–T5): [brunofinger/grifo#6](https://github.com/brunofinger/grifo/pull/6).
- PR 2, Read aloud and docs (T6–T8): [brunofinger/grifo#7](https://github.com/brunofinger/grifo/pull/7).

After the epic, one small feature on its own branch, `change-result`: a field under an AI
result that changes it ("Change a result" in the README). It is an Ask AI request whose text
is the version on screen (`PaletteWindow._change_result`).

How the user works, and what was learned about the tests, is in the Status section of
[`../ask-faster/tasks.md`](../ask-faster/tasks.md): one task at a time, stage it for review,
commit / push / PR / merge only when asked, install every testable version on Windows.

## T1 — Windows OCR behind a port (`core/screen.py, core/ports.py, adapters/windows/ocr.py, pyproject.toml, packaging/`)  ·  [x]
Depends on: —
- Acceptance:
  - `choose_language("pt-BR", ["en-US", "pt-BR"]) == "pt-BR"`; a missing tag gives the first
    installed one; no languages gives `None`
  - `repr(ScreenImage(...))` has no pixels
  - the portable modules do not import `winrt` (`tests/test_architecture.py` enforces it)
  - on Windows: `languages()` is not empty, and an image with "The invoice was sent on Monday"
    is read exactly
  - on Windows: a very small image and one over 10,000 px do not raise
  - the built `.exe` can read an image (temporary check, not shipped); its size before and
    after is noted here
- Done: a temporary `.exe` built from `grifo.spec` read the test image exactly, in 18 ms. The
  app goes from 78.0 to 78.7 MB. `fit` (padding and reducing the image) lives in
  `core/screen.py`, so it is tested on Linux. The Windows tests read
  `tests/adapters/windows/invoice.pgm.gz`, never the real screen.

## T2 — Shortcut and settings (`core/shortcuts.py, adapters/storage/config.py, services/settings_service.py, ui/settings/window.py`)  ·  [x]
Depends on: T1
- Acceptance:
  - an old `config.json` loads with `screen_hotkey == ""`, `ocr_language == ""`; both
    round-trip; wrong types load as `""`
  - `bindings` has `screen_text` only when the shortcut is not blank
  - the shortcut reports "Invalid shortcut", a conflict with the palette or an action, and
    one taken by another program, and the old one keeps working
  - Text language lists Automatic and the installed languages; with only one it says how to
    add another
- Done: the fields are in their own "Text from screen" group in General. `GrifoApp` reads the
  language list from the recognizer (8 ms on the user's PC, which has only `en-US`) and gives
  it to the window. A saved language that is no longer installed stays in the list, marked
  "(not installed)". `on_hotkey` ignores `screen_text`: T5 replaces that early return and its
  test (`test_text_from_screen_shortcut_does_not_open_the_palette`).

## T3 — Screen picker (`ui/capture/screen_picker.py`)  ·  [x]
Depends on: T1
- Acceptance:
  - every screen is grabbed before any window shows
  - dragging in any direction gives the pixels inside the box, at 100% and 150%, and on a
    screen at negative coordinates
  - Esc, right click and a box under 8 px call `cancelled` once, and `picked` never
  - the windows are closed and deleted after either
- Done: `ScreenPicker(picked, cancelled).start()`; `picked` also gets the box's corner, for the
  busy bar in T5. The callback runs while the picker still has the focus, so T5 can call
  `activate_window(previous)` in it. The right button cancels when released, so the program
  below does not open its menu. `recognize` needs a real tag: T5 calls `choose_language`.
- Checked on the user's PC with a temporary script (simulated drags, not the real mouse): on
  both screens, at 100% and with Qt forced to 150%, the text in the box was read exactly and
  the focus went back. It takes 65–114 ms to freeze both screens.

## T4 — Palette for text from the screen (`ui/palette/window.py, ui/palette/result_view.py`)  ·  [x]
Depends on: T1
- Acceptance:
  - with `from_screen=True`, Copy text is first and selected; Enter copies the text and closes
    without calling `run`; a search hides it; Ctrl+D does nothing on it
  - with a last result too: Copy text, then Last result, then the actions
  - the result's button says "Paste"; a normal palette still says "Replace"
- Done: `PaletteWindow(from_screen=True)`. The strip ends with "from the screen", or says "No
  text found in that area" when the text is blank (then there is no Copy text row).

## T5 — Wiring: from the shortcut to the palette (`services/screen_text.py, app.py, ui/tray.py`)  ·  [x]
Depends on: T2, T3, T4
- Acceptance:
  - the shortcut and the tray item show the picker and no palette; pressing it again while
    the picker is open does nothing
  - a picked box shows the busy bar and opens the palette with the text; the focus goes back
    when the palette closes
  - cancelling gives the focus back; nothing is read
  - no text, no language and no recognizer each show their message in the palette
  - `{clipboard}` is what the user had copied
  - opening the picker drops a quiet run still going, like the `{ask}` box
  - the text never reaches the log or the config directory
  - installed on Windows: steps 1–6 of `brief.md`
- Done, with one change from the plan: the screen stays frozen while the text is read (about
  0.1 s) and the palette opens before it is unfrozen, so Grifo never has to ask Windows for the
  focus back. Esc still cancels meanwhile; other shortcuts are ignored while the picker is open.
- From the tray, or with a palette open, Grifo waits 200 ms so its own menu or palette is not
  in the picture. The log has only the number of characters read and the language.
- Checked on the user's PC with a temporary script (a real global shortcut, simulated drags), on
  both screens: text exact, palette open and focused 60–140 ms after the drag, focus back in the
  program afterwards. Such a script must press a real shortcut: without one, Windows gives Grifo
  no focus and the check is misleading.
- The user tested the installed app on 2026-12-10: everything works (the log shows five readings,
  one of an area without text). Accents were not tested: their Windows still reads only English.

## T6 — Speaker and the Read aloud action (`services/speech.py, core/actions.py, adapters/storage/config.py, packaging/`)  ·  [x]
Depends on: —
- Acceptance:
  - `run_local("read_aloud", "hi") == SpeakResult("hi")`; `LastResult` ignores it
  - with a fake engine: `speak` uses the chosen voice, or the engine's default when it is
    missing; a second `speak` replaces the first; `stop` stops
  - no engine or no voices raises `ActionError` saying how to add a voice
  - the installed `.exe` speaks; the size it adds is noted here
- Done: a temporary `.exe` built from `grifo.spec` spoke with the three voices of the user's PC
  (David, Zira, Mark; at volume 0, so nobody has heard it yet). `winrt` is used; it needs
  `Qt6Multimedia.dll` but no multimedia plugin. The app goes from 78.8 to 80.5 MB.
- `Speaker` keeps `speaking` itself: the engine reports nothing while it prepares a text (about
  1 s for 12,800 characters) or when stopped then. T7 connects `speaking_changed` (tray and
  button) and `failed` (a message for the user), and saves `voice` in `SettingsService.save`.
- A text with no letters or digits says "There is nothing to read aloud in this text".
- Until T7 the palette lists Read aloud but answers "Something went wrong": do not install T6
  alone.

## T7 — Read aloud in the app (`ui/palette/`, `ui/tray.py`, `ui/settings/window.py`, `app.py`)  ·  [x]
Depends on: T6
- Acceptance:
  - running it from the palette or its shortcut (either Then) speaks, pastes nothing and
    leaves no palette open
  - its shortcut while speaking stops, without copying the selection
  - a text result has a Read aloud button; pressed again, it stops
  - the tray shows "Stop reading" only while speaking; quitting Grifo stops the speech
  - Voice in Settings lists Automatic and the installed voices, and is saved
- Done. From the palette, Read aloud on the text being spoken stops it, and on another text
  replaces it. Its shortcut always runs quietly (with "Show result" the palette would flash and
  take the focus) and reads only a selection, not the word just typed, which would stay
  selected. A result's button stops whatever is being read. Settings asks Windows for the voices
  each time it opens, so a new one needs no restart. The Settings window is 80 px taller.
- Checked on the user's PC with the real engine at volume 0: speak, stop from the tray, quit
  while speaking. The user then tested the installed app with sound on 2026-12-10: it works.

## T8 — Docs and end-to-end check on Windows (`README.md, CLAUDE.md`)  ·  [x]
Depends on: T5, T7
- Acceptance:
  - README has sections for Text from the screen and Read aloud, with how to add a Windows
    language and voice
  - every check passes, on Linux and Windows
  - every step of "How to test at the end" in `brief.md` is recorded with its outcome
- Done. Linux: 1230 tests pass, coverage 99.9%, ruff clean. Windows: 70 tests pass. The installed
  app is the T7 build; T8 changes only documents.

Outcome of "How to test at the end" in `brief.md` (installed app, user's PC, 2026-12-10). "User"
means the user did the steps and said they work:

| Step | Outcome |
|---|---|
| 1. Set the shortcut | Passed: user; the log shows `ctrl+shift+o` registered |
| 2. Read English text, Enter, paste | Passed: user; the log shows the readings |
| 3. The same on the portrait monitor | Passed: user; also a script on both screens |
| 4. Translate, Copy | Passed: user; the log shows one AI action |
| 5. Portuguese text with Portuguese chosen | **Not tested**: Windows has only `en-US` |
| 6. Esc, then type in the previous program | Passed: user; also automated |
| 7. Read aloud, then again to stop | Passed: user |
| 8. Summarize, Read aloud on the result | Passed: user |

Also not tested: a voice added while Grifo runs, and the PowerShell command in the README (it
needs an administrator; it follows Microsoft's page).
