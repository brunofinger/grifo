# Tasks — selection bar

Brief: [`brief.md`](brief.md) · Plan: [`plan.md`](plan.md)

## Status (2026-12-11)
**T1 is done** (committed on branch `selection-bar`; the user tried it on Windows). **T2 is
done** (the user tried every part on Windows). **T3 is
done** (the user tried it on Windows, with the two fixes). **T4 is done** (the user tried
it on Windows). **T5 is done**: the README has
the new sections and the user passed the brief's end-to-end check on Windows. **The epic is
done.** Next epic: `ask-screen/`.
The tasks were re-cut on 2026-12-11 so that **each one ends in a build installed on Windows
that the user can try**; the old T1 (gestures and hooks alone) had nothing to try and became
part of the new T1. Still to check: whether the bar shows for text selected in Brave.

How the user works: one task at a time, staged for review; commit, push, open a PR or merge
only when asked; install every testable version on Windows (`CLAUDE.md`). Tasks are tracked
only in this file — no autodev, no Plane.

Open points for the user:
- "Show in bar" is a flag on each action; the **…** button is extra, so the bar holds 5
  actions plus **…**.

## T1 — A bar over the selection (`core/gesture.py, core/bar.py, core/ports.py, adapters/windows/input_watch.py, adapters/storage/config.py, ui/bar/selection_bar.py, ui/tray.py, app.py`)  ·  [x]
Depends on: —
Try it: select text with the mouse in any program; click an icon.
- Acceptance:
  - `GestureTracker`: a 20 px drag on an I-beam gives a gesture at the release point; a 3 px
    drag, a drag on an arrow cursor and a single click give none; a double click, a triple
    click and a Shift+click on an I-beam give one
  - keyboard selections (added 2026-12-11 at the user's request): Shift+navigation keys and
    Ctrl+A, ended by letting Shift and Ctrl go, show the bar above the text cursor (the mouse
    pointer when there is no caret); another key cancels; the hook reports only the kind of
    key event (`key_kind`), never which key
  - the bar shows Fix text, Translate to <first language>, Ask AI, Search Google, Copy and
    **…**; it never takes the focus, so the selection stays highlighted
  - a click on Fix text or Translate captures the selection and opens the palette on the
    result; Search opens the browser; Copy copies the selection; Ask AI asks for an
    instruction and shows the answer; **…** opens the palette with the text
  - it hides after 3 s without the mouse over it, on a key, the wheel, another button or a
    click outside it; no bar for selections inside Grifo's own windows
  - tray: **Selection bar** check item, saved in `config.json` (`bar_enabled`, on at first);
    off removes the hooks
  - on Windows: the hooks add no felt mouse lag; the slowest hook call is noted here
  - `stop()` removes both hooks; quitting Grifo leaves none behind
- Notes so far:
  - Hook probe (temporary script, 10 min of the user's normal use, before the bar existed):
    668 timed hook calls, median 0.026 ms, 99th percentile 0.083 ms, slowest 0.134 ms.
  - I-beam seen at the press, per program: WhatsApp 9 of 15, Claude (Electron/Chromium) 3 of
    5, Brave 0 of 12 (probably clicks on links and tabs; to check), Explorer, Windows
    Terminal and the Windows search box 0 of 1.
  - Built and installed on Windows on 2026-12-11 (08:52). The user found that Shift+arrows
    showed no bar: only the mouse could start a gesture (keyboard selections were out of
    scope). Added them; installed again at 09:18; the user confirmed they work.
  - Bug: the icon names did not show on hover. Qt shows tooltips only in the active window
    and the bar is never active; fixed with `WA_AlwaysShowToolTips`
    (`test_bug_bar_names_show_on_hover_though_the_bar_is_never_active`). Installed at 09:23;
    the user confirmed it.

## T2 — Choose the bar's actions and where it shows (`core/bar.py, core/ports.py, adapters/storage/config.py, adapters/windows/win32.py, services/settings_service.py, ui/settings/options_dialog.py, ui/settings/actions_tab.py, ui/settings/window.py, ui/tray.py, app.py`)  ·  [x]
Depends on: T1
Try it: tick Show in the selection bar in an action's Options; take Ask AI out in General;
add a program to Never show in.
- Acceptance:
  - **Show in the selection bar** in each action's Options; with 5 icons it is disabled for
    actions not in the bar and says `BAR_FULL`
  - Settings → General → **Selection bar**: on/off (same value as the tray), the icons in
    order, **Ask AI** and **Copy** check boxes (they are not actions of the Actions tab),
    **Never show in** (program file names, one per line, with or without `.exe`)
  - icons go in the order they were added; `bar_items` drops deleted actions
  - no bar in a program on the list or in a full-screen window (whole monitor, no title
    bar: maximized windows still get it)
  - an old `config.json` loads with the bar on, `bar_actions` `None` (the default bar) and
    an empty list; the default bar is saved as `None` until the user changes it
  - the General tab scrolls, so the window fits short screens
- Moved to T3: no bar on a password field (needs UI Automation).
- Notes:
  - Built and installed on Windows on 2026-12-11 (09:39); the user tried it all and it works.

## T3 — Recognized text (`core/recognize.py, core/ports.py, adapters/windows/uia.py, services/selection_bar.py, ui/bar/selection_bar.py, app.py, pyproject.toml, packaging/`)  ·  [x]
Depends on: T1
Try it: select a link, a sum, a JSON text, a color, a path.
- Acceptance:
  - `read_selection()` (UI Automation, no clipboard) returns the selection in Notepad and
    Edge within 150 ms or gives `None`; the table of programs is noted here; `.exe` size
    before and after `comtypes` noted here
  - recognizers: `https://x.com/a?b=1` → link; `ana@x.com` → email; `12*1.15` → `13.8`;
    `1,5 + 2` → `3.5`; `3h20 + 45min` → `4h05`; `5 mi` → `8.05 km` (metric); `30 °F` →
    `-1.1 °C`; `{"a":1}` → JSON; `#ff8800` → `rgb(255, 136, 0)`; `C:\Users\x\a.txt` → path;
    a sentence, `2024`, a text over 2,000 characters and `__import__('os')` → none
  - the recognized action is the bar's first icon (and the palette's first row); Open link,
    Write an email, Copy value, Format JSON and Open folder work without the AI
  - with the text read by UI Automation, a click sends no Ctrl+C
  - Settings → General: **Units** (metric / imperial)
  - no bar when a password field has the focus (UI Automation `IsPassword`)
  - the text read before a click never reaches the log (checked with `caplog`)
- Notes:
  - The selection is read right after the gesture, on the main thread, by
    `UiaSelectionReader` (its own COM thread, multithreaded mode, 150 ms timeout): reading
    in the background would have needed a guard against stale results for no visible gain.
    The text stays in memory only while the bar shows (forgotten on hide, a click elsewhere,
    a key or after the click). The wiring lives in `app.py`; no `services/selection_bar.py`
    was needed.
  - Each read logs the program, `read` / `not read` / `password field` and the time, never
    the text: the table of programs comes from the log after the user's test.
  - Not done: the recognized action as the palette's first row (open point for the user).
  - `comtypes` 1.5.0 (MIT) is bundled whole (its code generator builds the
    `UIAutomationCore.dll` wrapper at run time). `dist\Grifo`: 84.5 MB before, 84.8 MB after.
  - Built and installed on Windows on 2026-12-11 (10:03). The user found two bugs, fixed
    in the 10:23 build:
    - a triple click hid the bar shown at the second click: Windows reported no I-beam at
      the third press, so later presses of a multi-click on text now count as on text;
    - the bar showed over a password field in Edge: Chromium builds its UI Automation tree
      only once a client asks, so the first answer named an element without text. An
      answer that says nothing is now asked again after 50 ms (still within 150 ms).
  - First log (10:03 build): Notepad read in 2–9 ms every time; Edge reported password
    fields in 2–3 ms; Chrome's and Edge's first reads failed (above).
  - Table of programs (10:23 build, the user's test):

    | Program | Result | Time |
    |---|---|---|
    | Notepad | text read | 2–6 ms (97 ms on the first read after start) |
    | Edge, password field | `password field`, no bar | 57 ms on the first read (with the retry), then 2 ms |
    | Chrome (10:03 build) | first read timed out while comtypes built its wrapper | 166 ms |

  - The user tried it on 2026-12-11: the recognized icons, the triple click and the password
    field all work.

## T4 — Link actions (`core/actions.py, adapters/storage/config.py, ui/settings/actions_tab.py`)  ·  [x]
Depends on: —
Try it: Settings → Actions → New link; put YouTube in the bar.
- Acceptance:
  - `fill_url("https://www.youtube.com/results?search_query={text}", "cat videos")` ends with
    `cat%20videos`
  - a custom action with a link is `Kind.OPEN_URL` and opens the filled link
  - an old `config.json` gets Google, YouTube, Wikipedia and Maps once; deleting one does not
    bring it back; a `web_search` favorite, shortcut, bar slot or model moves to
    `custom:google`
  - a link without `{text}` is refused with "The link needs {text} where the text goes"
- Notes:
  - The built-in links are custom actions with fixed ids (`custom:google`, `custom:youtube`,
    `custom:wikipedia`, `custom:maps`) instead of the plan's `url:google`: they are then
    edited and deleted like any custom action, with no new prefix to handle.
  - A link must also start with `https://` or `http://` ("The link must start with
    https:// or http://"), so a link action can only open web pages.
  - The text goes in URL-encoded (`quote`, spaces as `%20`); Google used `+` before.
  - New icons (Tabler, MIT): `player-play`, `book`, `map-pin`.
  - Built and installed on Windows on 2026-12-11 (10:57); the user tried it and it works.

## T5 — Docs and the end-to-end check (`README.md, CLAUDE.md`)  ·  [x]
Depends on: T2, T3, T4
- Acceptance:
  - README: "Selection bar" and "Link actions" sections
  - the "How to test at the end" steps of the brief pass on the user's Windows
- Notes:
  - The user ran the six end-to-end steps on the 10:57 build on 2026-12-11: all pass.
