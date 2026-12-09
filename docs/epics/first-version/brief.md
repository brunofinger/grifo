# Grifo — first version

## Problem
For years the user has relied on a selected-text translator (Crow Translate): select text in
any program, press a shortcut, and see the translation. The user wants the same workflow, but
with several actions on the selected text, not just translation. The ones used most every
day: fixing typos, translating into a few fixed languages, and rewriting or summarizing a
passage, ideally replacing the text right where it is.

Crow Translate (C++/Qt) and Pot (Tauri/Rust) are both archived. Grifo is a new app, written
from scratch in **Python + PySide6 (Qt)**, using both only as inspiration.

## Inspirations
- **Crow Translate** — https://crow-translate.github.io ·
  https://github.com/Shatur95/crow-translate (GPL-3.0, C++/Qt).
  "Select → shortcut → result" flow, lightweight pop-up window, tray icon, configurable
  shortcuts.
- **Pot** — https://github.com/pot-app/pot-desktop (GPL-3.0, Tauri + React). Window that
  appears near the mouse, several services, OpenAI-compatible LLMs for translation.
- **Command palettes** (VS Code, Raycast, PowerToys Run): type-to-search, keyboard-only
  navigation, Enter runs.

No code from these projects is copied; only usage ideas.

## Expected outcome
The user installs Grifo on Windows and it sits in the tray. After selecting text in any
program and pressing **Ctrl+Alt+Space**, a palette opens near the mouse with a search box,
the start of the selected text and the list of actions:

- **Fix text** (AI): fixes spelling, typos and grammar without changing language or tone.
- **Translate to <language>** (AI): one action per language in the configured list
  (default: English, Spanish, Portuguese (Brazil)).
- **Translate to all languages** (AI): shows the translations one below the other, each with
  Copy.
- **Improve text**, **More formal**, **More casual** (AI): rewrite the passage.
- **Summarize** and **Explain** (AI).
- **Uppercase** / **Lowercase** / **Remove line breaks**: local conversions, no AI.
- **Search Google**: opens the default browser with the search.

When the result is text, the palette shows **Copy**, **Replace** (pastes the result over the
selection, in the source program) and **Back**.

By default, AI actions use the **user's ChatGPT plan**: the user clicks
**Continue with ChatGPT** in Settings, signs in in the browser, and Grifo starts using the
usage included in the plan (the official "Sign in with ChatGPT" feature for open-source apps,
launched at DevDay 2026), with no API key and no separate billing. The palette shows "Using
ChatGPT plan · Manage usage".

Alternatively, the AI can be any OpenAI-compatible API (OpenAI with a key, OpenRouter,
Ollama, LM Studio), with address, model and key in Settings, or the key in the
`GRIFO_AI_API_KEY` environment variable.

## Scope
- Included:
  - New Python project (uv, pytest, ruff) with the `grifo` package.
  - Settings in JSON at `%APPDATA%\Grifo\config.json`; secrets (ChatGPT tokens and API key)
    in a file encrypted with Windows DPAPI; API key also from the `GRIFO_AI_API_KEY`
    variable.
  - Sign in with ChatGPT (OAuth in the browser), plan usage through the Responses API, model
    choice, sign out, plan-usage notice and "Manage usage" link.
  - Global shortcut, selected-text capture and tray icon (Windows).
  - Palette with search, keyboard navigation and result display.
  - Alternative provider: OpenAI-compatible API (chat completions, no streaming).
  - AI actions, the same for both providers.
  - Local actions (uppercase, lowercase, remove line breaks, search).
  - Replace (pastes the result over the selection).
  - Settings window.
  - Windows executable (PyInstaller) and start with Windows (optional, in Settings).
- Out of scope:
  - macOS and Linux (the code isolates the Windows-specific parts, but only Windows is
    supported).
  - Floating icon bar over the selection (only the shortcut palette).
  - Non-AI translators (Google, DeepL, LibreTranslate), OCR and text-to-speech.
  - Creating or editing actions and prompts in the UI.
  - Showing the AI response as it streams in (the text appears all at once, even though
    ChatGPT responds with streaming).
  - Other AI API formats (Anthropic Messages, native Gemini).
  - Result history, auto-update, code signing.

## Acceptance criteria
- Given Grifo is running, when it starts, then a "Grifo" tray icon appears with the
  Settings and Quit items.
- Given text selected in another program, when the user presses Ctrl+Alt+Space, then the
  palette opens showing the start of the selected text and the list of actions, and the
  clipboard stays as it was before.
- Given the palette is open, when the user types "upper", then only "Uppercase" appears (the
  search ignores accents and case).
- Given the palette with the text "ação rápida", when the user picks "Uppercase", then the
  palette shows "AÇÃO RÁPIDA" and the Copy, Replace and Back buttons.
- Given the AI is configured and the text "i didnt knw it wuold rain", when the user picks
  "Fix text", then the palette shows the corrected version returned by the AI, without
  freezing the window while it waits.
- Given a result on screen, when the user clicks Replace (or Ctrl+Enter), then the palette
  closes and the selected text in the source program is replaced by the result.
- Given a list with 3 languages, when the user picks "Translate to all languages", then the
  palette shows 3 translations with the language name and a Copy button on each.
- Given Grifo without a ChatGPT sign-in, when the user clicks "Continue with ChatGPT" and
  signs in in the browser, then Settings shows "Signed in as <email>", the model list and,
  the first time only, the notice "You're using your ChatGPT plan".
- Given the ChatGPT provider is signed in, when the palette opens, then the footer shows
  "Using ChatGPT plan · Manage usage".
- Given the plan's usage limit was reached, when the user picks an AI action, then the
  palette shows "Your ChatGPT plan usage limit was reached" with the "Manage usage" button.
- Given the ChatGPT provider without a sign-in, when the user picks an AI action, then the
  palette shows "Sign in with ChatGPT in Settings" with a button to sign in.
- Given the compatible provider without a configured model, when the user picks an AI
  action, then the palette shows "Set up the AI in Settings" with a button that opens
  Settings.
- Given the palette is open, when the user picks "Search Google", then the browser opens at
  `https://www.google.com/search?q=<text>` and the palette closes.
- Given the palette is open, when the user presses Esc or clicks outside it, then the palette
  closes.

## How to test at the end
1. Run the `Grifo.exe` built by PyInstaller (or `uv run grifo` on Windows).
2. See the tray icon; open Settings, click "Continue with ChatGPT", sign in in the browser
   and come back: "Signed in as <email>" and the plan notice appear. Choose a model and click
   Test connection: "Connection OK" appears.
3. In Notepad, type "i didnt knw it wuold rain today" and select it.
4. Ctrl+Alt+Space, type "fix", Enter: the corrected sentence appears. Click Replace: the
   sentence in Notepad is replaced.
5. Select again, Ctrl+Alt+Space, "Translate to all languages": the three translations
   appear. Copy one and paste it.
6. Select again, Ctrl+Alt+Space, "upper", Enter: the text in uppercase.
7. Select again, Ctrl+Alt+Space, "Search Google": the browser opens.
8. Open the palette and press Esc: it closes.
9. In Settings, switch to "OpenAI-compatible API" (e.g. Ollama at
   `http://localhost:11434/v1`), Test connection, and repeat step 4.
10. Switch back to ChatGPT, click Sign out: it goes back to "Continue with ChatGPT".

## Constraints
- Python 3.12, PySide6, Windows 10/11.
- Automated tests run on WSL/Linux (Qt in `offscreen` mode) and never call a real AI service
  or touch the real keyboard/clipboard.
- No API key or token in the repository, in logs or in error messages.
- Follow OpenAI's UI guidelines for "Sign in with ChatGPT" (button, plan notice, "Manage
  usage").
- Interface text in English.
- GPL-3.0 license (kept from the fork).
