# Grifo — guide for Claude

Windows app in Python 3.12 + PySide6: global shortcut → capture of the selected text →
action palette (AI through the ChatGPT plan or an OpenAI-compatible API + local actions) →
Copy/Replace. It also reads text from the screen (Windows OCR) and reads text aloud.
Packaged as an `.exe` with PyInstaller.

## Planning
Next epics, in this order, each in `docs/epics/<name>/{brief,plan,tasks}.md`:
`ask-screen/` (ask the AI about a picture of the screen) and `composio/` (Composio tools in
custom actions). `ask-screen` is next (not started).
Done: `docs/epics/first-version/`, `actions-and-shortcuts/`, `ask-faster/`, `screen-text/` and
`selection-bar/` (icons over the selected text, recognized text, link actions; branch
`selection-bar`, not merged yet).
Tasks are tracked only in the epic's `tasks.md`: do not use autodev or Plane.
Cut every epic into tasks that each end in something the user can try in the installed app
(a task with nothing to try is merged into the next one).
Follow the epic's `plan.md` (layers, module names, functions and messages) and mark the task
`[x]` in its `tasks.md` when done.
**Start a new session by reading the "Status" section of that `tasks.md`.** It says
where the work stopped, what is next and how the user wants to work. Keep it up to date.

## Architecture (checked by `tests/test_architecture.py`)
- `core/` pure rules · `adapters/` disk, AI and Windows · `services/` what the UI calls ·
  `ui/` Qt windows (`palette/` = pop-up and `{ask}` box, `capture/` = screen picker, `bar/` = selection bar,
  `settings/` = control panel) · `app.py` wires everything.
- Dependencies point inward: `ui → services → core ← adapters`. The UI never imports
  adapters, httpx, ctypes or winrt; the core does not import Qt, httpx, ctypes, winrt or other
  layers.
- Windows only in `adapters/windows/` (imported only on Windows), behind the `Desktop`
  Protocol; its OCR (`ocr.py`, `winrt` packages) is behind `TextRecognizer`.
- Speech is Qt's text to speech, in `services/speech.py`.
- Selected text, the picture of the screen, the text read from it and the spoken text never
  reach the log or the disk.
- AI behind the `Provider` Protocol. "Sign in with ChatGPT" follows the official docs at
  https://developers.openai.com/siwc (preview — check there before changing anything).
- Tokens and keys only in the `SecretStore`; never in logs, errors, URLs or the JSON.

## Quality rules (mandatory)
- **Google-style docstrings** on every module, class and function, private ones included:
  a one-line summary, then `Args:`, `Returns:`, `Raises:` (and `Attributes:` on classes)
  where they apply.
- **All new code has unit tests.** Minimum coverage 90% with branches (`uv run pytest`
  fails below that).
- **Every bug found gets a regression test** before the fix: write the test, watch it fail,
  fix, watch it pass, and commit the test together with the fix. Name:
  `test_bug_<short_description>`.
- Tests never reach the network (use `httpx.MockTransport`), never use a real key and never
  touch the real keyboard, clipboard, screen or sound (fakes: `tests/fakes.py`, `screens.py`,
  `voices.py`).
- Interface, error messages, docstrings, comments, docs and commit messages in English.

## Verification before finishing any task
```bash
uv run pytest        # tests + coverage + architecture/docstrings
uv run ruff check .  # lint + docstrings
uv run ruff format --check .
```
If you touch `adapters/windows/`, also run `scripts/test-windows.ps1` on Windows.

## Delivering a testable version
Whenever a task leaves something the user can try, install it on Windows before handing
over (from WSL, via `powershell.exe` with the repo's `\\wsl.localhost\…` path):
1. `scripts/test-windows.ps1` passes.
2. `scripts/install-windows.ps1 -Build` builds, installs and starts Grifo through Explorer.
3. Check the installed `Grifo.exe` is running and that the **real** `%APPDATA%\Grifo\grifo.log`
   shows the new start. A shell inside the Claude desktop app sees a private copy of
   `%APPDATA%` (`%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Grifo`), so read the
   real log through a script started by `explorer.exe` from a folder outside AppData.
4. Tell the user what to try and how.
