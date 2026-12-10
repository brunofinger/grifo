# Grifo — guide for Claude

Windows app in Python 3.12 + PySide6: global shortcut → capture of the selected text →
action palette (AI through the ChatGPT plan or an OpenAI-compatible API + local actions) →
Copy/Replace. Packaged as an `.exe` with PyInstaller.

## Planning
Current epic: `docs/epics/ask-faster/{brief,plan,tasks}.md` (speed and per-action model,
Ask AI, `{clipboard}`/`{ask}` placeholders, last result). It builds on
`docs/epics/first-version/` and `docs/epics/actions-and-shortcuts/` (both done).
Follow the epic's `plan.md` (layers, module names, functions and messages) and mark the task
`[x]` in its `tasks.md` when done.

## Architecture (checked by `tests/test_architecture.py`)
- `core/` pure rules · `adapters/` disk, AI and Windows · `services/` what the UI calls ·
  `ui/` Qt windows (`palette/` = pop-up, `settings/` = control panel) · `app.py` wires
  everything.
- Dependencies point inward: `ui → services → core ← adapters`. The UI never imports
  adapters, httpx or ctypes; the core does not import Qt, httpx, ctypes or other layers.
- Windows only in `adapters/windows/` (imported only on Windows), behind the `Desktop`
  Protocol.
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
  touch the real keyboard or clipboard.
- Interface, error messages, docstrings, comments, docs and commit messages in English.

## Verification before finishing any task
```bash
uv run pytest        # tests + coverage + architecture/docstrings
uv run ruff check .  # lint + docstrings
uv run ruff format --check .
```
If you touch `adapters/windows/`, also run `scripts/test-windows.ps1` on Windows.
