# Grifo — ask, faster

## Problem
After two epics, Grifo covers the fixed workflows well, but daily use shows four gaps:

1. **Waiting.** Grifo never tells the AI how hard to think. With a reasoning model, even
   "Fix text" on one sentence can take several seconds before anything comes back, and the
   Replace-selection shortcut feels slow. Every action uses the same model.
2. **One-off requests need an action.** "Make this less passive-aggressive" or "shorter, for
   a client" means creating a custom action first. Typing in the palette only filters the
   list.
3. **One input only.** An action sees just the selection. "Reply to this message covering
   my notes" needs two pieces of text, and some actions need a detail chosen at run time
   ("Translate to …", "Rewrite this …").
4. **A closed result is lost.** Pressing Esc on a long AI result means running it again and
   spending plan usage.

## Expected outcome
- **Models per action.** In Settings → Actions, each action's **Options…** dialog holds its model
  (e.g. a fast one for Fix text, a stronger one for Improve text), its shortcut and what
  happens next; actions without a model use the AI tab's model.
- **Ask AI.** With text in the search box, the list ends with **Ask AI: "<typed text>"**.
  Picking it (or pressing **Ctrl+Enter** anywhere in the list) sends the typed text as the
  instruction for the selected text. Typing "fix" + Enter still runs Fix text. A typed
  instruction may use `{clipboard}` too.
- **Placeholders in custom actions.** `{clipboard}` is replaced by what was on the clipboard
  before Grifo copied the selection. `{ask}` makes Grifo ask for a short text before running
  (e.g. "Rewrite this {ask}" → "Rewrite this as bullet points"): inside the palette when the
  action is picked there, or in a tiny input box at the text cursor when it runs from its own
  shortcut.
- **Last result.** The last successful result stays in memory until Grifo quits. When the
  palette opens with an empty search, a **Last result** row is at the top; picking it (or
  **Ctrl+Z** when the search box has nothing to undo) shows it again with Copy / Replace /
  Back.

## Scope
- Included:
  - Reasoning effort sent to the AI from the `speed` setting in `config.json` (no Settings
    control; see T9); opt-in for the compatible provider.
  - Model override per action, saved per provider, in a per-action Options dialog that also
    holds the shortcut and Then.
  - "Ask AI" row and Ctrl+Enter in the palette (one-off; not saved), with `{clipboard}`.
  - `{clipboard}` and `{ask}` in custom action instructions, from the palette and from action
    shortcuts (both Then options); a tiny input box at the text cursor for `{ask}` from a
    shortcut.
  - In-memory last result.
  - Settings UI for all of the above and placeholder help in the action dialog.
- Out of scope:
  - Result history on disk.
  - Streaming the response.
  - Saving a typed instruction as a custom action.
  - Placeholders in built-in actions; `{ask}` in typed instructions; other placeholders
    (`{date}`, `{app}`, `{languages}`, `{text}`).
  - Remembering across restarts which models reject reasoning effort.
  - A Speed control in Settings: measured with no effect on response time (T9).
  - Retry / "try again" on a result.
  - Per-action provider (only the model changes).

## Epic acceptance criteria
- Given `speed` = `fast` (the default) and the ChatGPT provider, when an AI action runs, then the request has
  `"reasoning": {"effort": "low"}`; with `"speed": "default"`, the request has no `reasoning` key.
- Given a model that rejects reasoning effort with HTTP 400, when an AI action runs, then
  Grifo retries once without it, shows the result, and does not send effort to that model
  again until it restarts.
- Given "Fix text" with model override "gpt-fast" for the current provider, when it runs,
  then the request uses "gpt-fast"; other actions use the AI tab's model.
- Given the palette with text "Hello" and search "make it shout", when the user presses
  Ctrl+Enter, then the AI receives "make it shout" followed by "Hello" and the result shows
  with the title "make it shout".
- Given search "fix", when the user presses Enter, then Fix text runs (not Ask AI).
- Given search "zzqx" (no match), then the only row is Ask AI and Enter runs it.
- Given the clipboard holds "Monday works" and search "reply covering {clipboard}", when the
  user presses Ctrl+Enter, then the AI receives "reply covering Monday works" followed by the
  selected text.
- Given a custom action "Reply" with instruction "Reply covering: {clipboard}" and the
  clipboard holding "Monday works", when the user selects a message and runs Reply, then the
  AI receives "Reply covering: Monday works" followed by the message, and the clipboard
  still holds "Monday works" afterwards.
- Given an action that uses `{clipboard}` and a clipboard with no text, when it runs, then
  the palette shows "Copy something first: this action uses the clipboard" and the AI is not
  called.
- Given a custom action "Rewrite this {ask}" picked in the palette, then a one-line input
  appears in the palette; typing "shorter" + Enter sends "Rewrite this shorter"; Esc goes back
  without calling the AI.
- Given the same action run from its shortcut with Then = Replace selection, then a tiny input
  box appears at the text cursor (the palette stays hidden); typing "shorter" + Enter puts the
  focus back in the source program, shows the progress bar and replaces the selection; Esc
  closes the box without calling the AI.
- Given a successful result was shown or pasted, when the palette opens again with an empty
  search, then "Last result" is the first row and picking it shows that result with Copy,
  Replace and Back; after Grifo restarts, there is no Last result row.
- Given an old `config.json`, when Grifo starts, then every setting loads unchanged and
  `speed` is `fast`.

## How to test at the end
1. Install the new build on Windows.
2. In Notepad, select "i didnt knw it wuold rain" and press the Fix text shortcut (Replace
   selection): it is fixed as before.
3. Settings → Actions → click Improve text: choose another model; run it and check
   `grifo.log` shows that model (the log never shows text).
4. Select a paragraph, Ctrl+Alt+Space, type "turn this into a haiku", Ctrl+Enter: a haiku
   appears. Type "fix" + Enter: Fix text runs.
5. Create "Reply" with "Write a short reply to the message below covering: {clipboard}".
   Copy "can't Friday, Monday works", select an email text, run Reply: the reply mentions
   Monday. Paste: the clipboard still holds the notes.
6. Create "Rewrite this {ask}" and give it a shortcut with Replace selection. Select text in
   Notepad, press it: a tiny box appears at the cursor. Type "as bullet points", Enter: the
   selection becomes a bulleted list. Repeat in a browser text field (box at the mouse
   pointer).
7. Run Summarize, press Esc, Ctrl+Alt+Space: "Last result" is on top; Up then Enter (or
   Ctrl+Z) shows the summary. Quit Grifo, start it, open the palette: no Last result.

## Constraints
- Same as the previous epics: Python 3.12 + PySide6, Windows 10/11, tests on Linux with Qt
  offscreen, no network / real keyboard / real clipboard in tests, English UI, no new
  dependency.
- `config.json` from earlier versions loads unchanged (new fields have defaults).
- The last result, the clipboard and any typed text are never written to disk or to the
  log.
- "Sign in with ChatGPT" request rules (https://developers.openai.com/siwc) still apply; the
  only change to the ChatGPT request is the optional `reasoning` field and the model.
