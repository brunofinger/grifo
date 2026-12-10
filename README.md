# Grifo

Quick actions on the selected text, on Windows. Select text in any program, press
**Ctrl+Alt+Space** and choose what to do: fix, translate into your languages, rewrite,
summarize, explain, change to uppercase/lowercase or search. The result can be copied or
pasted straight over the selection.

> First version: complete (T1–T15), packaged, with a theme that follows the Windows
> accent color and light/dark mode (see [`.design/system.md`](.design/system.md)). Planning in
> [`docs/epics/first-version/`](docs/epics/first-version/).
>
> Actions and shortcuts: custom actions, favorites and a global shortcut per action
> (T0–T11). Planning in [`docs/epics/actions-and-shortcuts/`](docs/epics/actions-and-shortcuts/).
>
> Ask, faster: a model per action, Ask AI, placeholders and the last result. Planning in
> [`docs/epics/ask-faster/`](docs/epics/ask-faster/).

## Ask AI
Type any instruction in the palette's search, such as "turn this into a haiku", and press
**Ctrl+Enter**: the AI gets it together with the selected text. The same thing is the last
row of the list, **Ask AI**. Plain **Enter** still runs the selected action, and runs Ask AI
only when no action matches. The instruction is used once; to keep it, create a custom
action.

## Custom actions
Settings → Actions → **New action**: give it a name, an icon and the instruction for the AI
(for example "Turn the text below into a bulleted list"). It shows in the palette like the
built-in ones and runs through the AI you chose in Settings → AI. Edit or delete it from its
row.

## Placeholders
The instruction of a custom action can use:
- `{clipboard}` — what you had copied before selecting the text. With "Write a short reply
  covering: {clipboard}", copy your notes, select the message and run it. Your clipboard is
  kept. It also works in an instruction typed for Ask AI.
- `{ask}` — Grifo asks you for a short text each time. "Rewrite this {ask}" can become
  "Rewrite this as bullet points". Picked in the palette, the action asks there; run from its
  own shortcut, it asks in a tiny box at the text cursor. **Enter** runs it, **Esc** cancels.

## Last result
Closed the palette too soon? Open it again and pick **Last result**, the first row while the
search is empty, or press **Ctrl+Z** when there is no typing to undo. It shows the result
again, with Copy and Replace, without calling the AI. Only the latest result is kept, in
memory, until Grifo quits; it is never written to disk.

## Favorites
Star the actions you use most (in Settings → Actions, or with **Ctrl+D** on a palette row).
The palette then opens with only your favorites, in your order; type to search every
action. Reorder them by dragging the grip, or with **Alt+Up/Down** on a star.

## Options
In Settings → Actions, click an action to open its options:
- **Model** — the AI model this action uses. **Default** follows the AI tab. The choice is
  kept separately for ChatGPT and for the compatible API. Local actions have no model.
- **Shortcut** and **Then** — see below.

## Action shortcuts
Give any action its own global shortcut in its options and choose what happens next:
- **Replace selection** — the text is changed in place. Only a tiny progress bar shows above
  the text cursor while it runs; nothing takes the focus. With nothing selected, the action
  runs on the word just typed, so a "Fix text" shortcut fixes a misspelled word as you type.
- **Show result** — the palette opens on the result, to copy or replace.

A shortcut another program already uses is reported under its row (and in the tray when
Grifo starts); Grifo keeps the previous one working.

## Inspirations
- [Crow Translate](https://crow-translate.github.io) — translates the selected text with a shortcut.
- [Pot](https://github.com/pot-app/pot-desktop) — selection translator with LLM support.
  This repository started as a fork of Pot; the current code was written from scratch in Python.
- Command palettes (VS Code, Raycast, PowerToys Run).

## Stack
Python 3.12 · PySide6 (Qt 6) · httpx · uv · pytest + pytest-qt · ruff · PyInstaller.

### AI
- **ChatGPT (default):** in Settings, click **Continue with ChatGPT** and sign in with your
  account. Grifo uses the usage included in your plan (the official
  [Sign in with ChatGPT](https://developers.openai.com/siwc) feature for open-source apps),
  with no API key. Track or limit usage at
  [chatgpt.com/settings/usage](https://chatgpt.com/settings/usage).
- **OpenAI-compatible API:** OpenAI with a key, OpenRouter, Ollama, LM Studio… The key comes
  from the `GRIFO_AI_API_KEY` variable or from the one you type in Settings.

```powershell
setx GRIFO_AI_API_KEY "your-key"
```

Tokens and keys live in a file encrypted with Windows DPAPI (only your Windows user can read
it), never in `config.json`.

## Development
```bash
uv sync
uv run pytest          # tests, coverage (90% minimum) and architecture/docstring rules
uv run ruff check .
uv run grifo --version
```
Tests run on Linux/WSL (Qt `offscreen`). Those that depend on the Windows API run on Windows
with `scripts/test-windows.ps1`. On Linux/WSLg, `uv run grifo --demo "some text"` opens just
the palette. For real use (tray, global shortcut and selection capture), run on Windows:
`uv run grifo`.

### Build the Windows executable
In PowerShell, in the repository folder (needs [uv](https://docs.astral.sh/uv/) for Windows):
```powershell
.\scripts\build-windows.ps1
```
It produces `dist\Grifo\Grifo.exe` (one folder, no console, about 80 MB) with the
dependencies pinned in `uv.lock`. The icon is `packaging/grifo.ico`, generated by
`scripts/make_icon.py`.

### Install on Windows
For the current user, no administrator rights needed:
```powershell
.\scripts\install-windows.ps1          # install the build in dist\Grifo
.\scripts\install-windows.ps1 -Build   # build first, then install
```
It closes a running Grifo, installs to `%LOCALAPPDATA%\Programs\Grifo` (replacing an older
version), adds **Grifo** to the Start menu and starts it. Turn on Settings → **Start with
Windows** to start it at sign-in; reinstalling keeps that pointing at the installed `.exe`.
Settings, the sign-in and the log (`%APPDATA%\Grifo\grifo.log`) are kept across installs.

Start Grifo from the Start menu (or Explorer), not from a terminal inside a packaged app
such as the Claude desktop app. Programs started from such a terminal get a private copy of
`%APPDATA%`, under `%LOCALAPPDATA%\Packages\<app>\LocalCache\Roaming\Grifo`, so their settings
and sign-in would not be the ones the normal Grifo uses. The install script starts Grifo
through Explorer to avoid this.

To remove it (add `-RemoveData` to also delete settings and the sign-in; sign out in
Settings first to revoke the session):
```powershell
.\scripts\uninstall-windows.ps1
```

### Code layout
```
src/grifo/
  core/       pure rules (actions, prompts, search, executor, interfaces)
  adapters/   disk (config, vault), AI (ChatGPT, compatible) and Windows
  services/   what the interface calls
  ui/         palette (pop-up), settings (control panel) and tray
  app.py      wires everything
```
Rules: Google-style docstrings on every function, unit tests for all new code and a
regression test for every fixed bug. Details in
[`docs/epics/first-version/plan.md`](docs/epics/first-version/plan.md),
[`docs/epics/actions-and-shortcuts/plan.md`](docs/epics/actions-and-shortcuts/plan.md) and
[`docs/epics/ask-faster/plan.md`](docs/epics/ask-faster/plan.md).

## Known limitations
- Programs running as administrator don't receive Grifo's simulated Ctrl+C/Ctrl+V (the
  palette opens with no text).
- With nothing selected, some editors (VS Code) copy the whole line, so an action shortcut
  works on the line instead of the word just typed.
- Browsers and Electron programs don't report their text cursor: the progress bar and
  the `{ask}` box show above the mouse pointer instead.

## License
GPL-3.0 — see [LICENSE](LICENSE).
