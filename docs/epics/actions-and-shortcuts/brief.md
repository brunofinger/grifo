# Grifo — custom actions, favorites and action shortcuts

## Problem
The first version has a fixed list of actions. Using it every day shows three gaps:

1. **Every new idea needs code.** "Reply politely", "Turn into bullet points", "Write a
   commit message"… each one means editing Python and rebuilding the `.exe`.
2. **The palette shows everything.** With 3 languages the list already has 15 actions, and
   most days only 3–4 of them are used. Scrolling or typing every time is friction.
3. **The most common action still takes three steps.** Fixing grammar is shortcut → type
   "fix" → Enter → Replace. For an action used dozens of times a day, it should be one
   shortcut.

## Expected outcome
- **Custom actions.** In Settings → Actions, the user clicks **New action**, gives it a name,
  an optional description, an icon and the instruction for the AI (e.g. "Rewrite the text
  below as a short, polite email reply"). It appears in the palette like any built-in AI
  action, works with both providers and can be edited or deleted later.
- **Favorites.** Settings → Actions lists **every** action (built-in, translations and
  custom) with a star. When at least one action is starred, the palette opens showing **only
  the favorites**, in the order the user chose. Typing in the search box still searches
  **all** actions, so nothing becomes unreachable. With no favorites, the palette shows
  everything, as today. In the palette, **Ctrl+D** stars or unstars the selected action.
- **Action shortcuts.** Any action can have its own global shortcut (e.g. **Ctrl+Shift+K** →
  Fix text). Pressing it captures the selection and runs the action right away, without
  choosing from the list. Each shortcut has a **Then** option:
  - **Show result** (default): the palette opens straight on the result, with Copy / Replace
    / Back.
  - **Replace selection**: the result is pasted over the selection automatically; the palette
    shows only "Thinking…" while it waits and closes on success. Errors stay on screen.

## Scope
- Included:
  - Custom AI actions: create, edit, delete; name, description, icon (from Grifo's icon set)
    and instruction. Saved in `config.json`.
  - Favorites: star/unstar in Settings and in the palette (Ctrl+D), reorder favorites, palette
    shows favorites when the search is empty.
  - One optional global shortcut per action, with "Then: Show result / Replace selection".
  - Several global shortcuts registered at once (palette + actions), with clear errors for a
    duplicated shortcut and for one taken by another program.
  - Settings reorganized in tabs: **General**, **AI**, **Actions**.
- Out of scope:
  - Editing or deleting the built-in actions or their prompts (they can be un-favorited).
  - Custom local actions (regex, scripts) or custom "open URL" actions.
  - Per-action model or provider.
  - Import/export of actions, sharing actions.
  - Placeholders in the instruction (`{language}`…): the selected text is always appended
    after the instruction, the same way the built-in prompts do it.
  - Streaming the response.

## Acceptance criteria
- Given Settings → Actions, when the user creates "Bullet points" with the instruction "Turn
  the text below into a bulleted list", then the palette lists "Bullet points" with the "AI"
  tag, and picking it sends that instruction followed by the selected text to the AI.
- Given a custom action, when the user edits its name or deletes it, then the palette shows
  the change the next time it opens; a deleted action also loses its star and its shortcut.
- Given no favorites, when the palette opens, then every action is listed (same as today).
- Given "Fix text" and "Translate to English" starred, when the palette opens, then only
  those two are listed, in the chosen order, and the footer hint says "Favorites · type to
  search all actions".
- Given favorites, when the user types "upper", then "Uppercase" appears even though it is
  not a favorite.
- Given the palette with "Summarize" selected, when the user presses Ctrl+D, then
  "Summarize" becomes a favorite (and pressing it again removes it).
- Given "Fix text" with shortcut Ctrl+Shift+K and Then = Replace selection, when the user
  selects "i didnt knw" in Notepad and presses Ctrl+Shift+K, then a small "Thinking…" palette
  appears and the selection is replaced by the corrected text, without choosing anything.
- Given the same shortcut with Then = Show result, when it is pressed, then the palette opens
  on the result of "Fix text" with Copy, Replace and Back.
- Given an action shortcut, when the action returns several texts (Translate to all
  languages) or opens a URL (Search Google), then it behaves as if picked in the palette
  (the results are shown / the browser opens), whatever Then says.
- Given two actions (or an action and the palette) with the same shortcut, when the user
  edits Settings, then Save is disabled and the row shows "Already used by <action>".
- Given a shortcut another program already uses, when Grifo starts or Settings are saved,
  then the tray shows which shortcut failed and the other shortcuts still work.
- Given a removed language, when Settings are saved, then the favorite and shortcut of
  "Translate to <that language>" are dropped silently.

## How to test at the end
1. Install the new build on Windows.
2. Settings → Actions → New action: "Bullet points", instruction "Turn the text below into a
   bulleted list". Save.
3. Star Fix text, Translate to English and Bullet points; move Bullet points to the top.
4. Select a paragraph in Notepad, Ctrl+Alt+Space: only the 3 favorites, Bullet points first.
   Pick it: a bulleted list appears.
5. Type "upper": Uppercase appears. Select it and press Ctrl+D: it becomes a favorite.
6. Settings → Actions: give Fix text the shortcut Ctrl+Shift+K, Then = Replace selection.
7. In Notepad, select "i didnt knw it wuold rain" and press Ctrl+Shift+K: the text is fixed
   in place.
8. Change Then to Show result and repeat: the palette opens on the result.
9. Try to give Uppercase the shortcut Ctrl+Shift+K: Save is disabled with "Already used by
   Fix text".
10. Delete Bullet points: it disappears from the palette and from the favorites.

## Constraints
- The same as the first version: Python 3.12 + PySide6, Windows 10/11, tests on Linux with
  Qt offscreen, no network or real keyboard/clipboard in tests, English UI.
- Settings saved by the first version must load unchanged (new fields have defaults; an old
  `config.json` keeps showing every action).
- No new dependency.
