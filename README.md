# Grifo

Quick actions on the selected text, on Windows. Select text in any program, press
**Ctrl+Alt+Space** and choose what to do: fix, translate into your languages, rewrite,
summarize, explain, change to uppercase/lowercase or search. The result can be copied or
pasted straight over the selection.

> In development. Planning in [`docs/epics/first-version/`](docs/epics/first-version/).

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
with `scripts/test-windows.ps1`. For real use (global shortcut and selection capture), run on
Windows: `uv run grifo`. The final version is a `Grifo.exe` built with PyInstaller.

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
[`docs/epics/first-version/plan.md`](docs/epics/first-version/plan.md).

## Known limitations
- Programs running as administrator don't receive Grifo's simulated Ctrl+C/Ctrl+V (the
  palette opens with no text).

## License
GPL-3.0 — see [LICENSE](LICENSE).
