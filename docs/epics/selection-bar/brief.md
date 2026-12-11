# Grifo — selection bar

## Problem
1. **Every action needs a shortcut.** To fix, translate or search a text the user selects it
   and presses Ctrl+Alt+Space (or the action's own shortcut). With the mouse in hand, a click
   would be faster, and shortcuts are hard to remember beyond two or three.
2. **Grifo does not know what was selected.** A link, an email address, a sum or a JSON text
   get the same list as a paragraph; opening the link or doing the sum needs another program.
3. **Searching is fixed to Google.** There is no way to search YouTube, Wikipedia, Maps or a
   company wiki without a new action in the code.

## Expected outcome
- **A bar over every selection.** When the user selects text with the mouse (drag, double
  click, triple click, Shift+click) or the keyboard (Shift+arrows, Shift+Home/End/Page keys,
  Ctrl+Shift+arrows, Ctrl+A, shown when Shift and Ctrl go up), a small bar with up to
  **5 icons** appears just above the selection (above the text cursor for the keyboard, or
  the mouse pointer when the program reports no caret). A click on an icon runs that action on the selection. A **…** button opens
  the palette with that text. The bar never takes the focus, so the selection stays alive.
- **Which icons.** Each action gets a **Show in bar** flag in its Options. At most 5 actions
  can have it; the bar shows them in the favorites order. At first: Fix text, Translate (first
  language), Ask AI, Search Google, Copy.
- **What happens on click.** Like an action shortcut: AI actions show a progress bar and then
  the palette on the result (Copy / Replace / Change it…); local actions run at once;
  `{ask}` actions open the ask box at the bar.
- **Recognized text.** Grifo looks at the selection and, when it is one of the kinds below,
  the bar's first icon (and the palette's first row) is the action for that kind:

  | Kind | Action |
  |---|---|
  | Link | Open link |
  | Email address | Write an email |
  | Math (`12*1.15`, `3h20 + 45min`) | The result, shown in the bar; click to copy |
  | Number with a unit (`5 mi`, `30 °F`) | The conversion to the user's units |
  | JSON | Format JSON |
  | Hex or RGB color | A swatch; click to copy the other format |
  | File or folder path | Open its folder |

- **URL actions.** A custom action can be a link with `{text}` in it, such as
  `https://www.youtube.com/results?search_query={text}`. It opens in the browser. Grifo comes
  with Google, YouTube, Wikipedia and Google Maps; "Search Google" becomes one of them and can
  be edited or deleted like any custom action.

## Scope
- Included:
  - Showing the bar after a mouse selection in any program, on any monitor and scaling.
  - Reading the selection **before** the click, to recognize its kind, through Windows UI
    Automation (no copy, no clipboard). Where UI Automation cannot read it, the bar shows
    the plain icons and the text is captured on click, as a shortcut does today.
  - Hiding the bar: after ~3 s without the mouse near it, on any key, scroll or click
    elsewhere, or when the selection is gone.
  - Settings → General: **Selection bar** on/off and a list of programs where it never shows;
    the tray menu has the same on/off.
  - Show in bar flag in the action Options, with the limit of 5.
  - Recognizers as pure rules in `core/` and URL actions in Settings → Actions.
- Out of scope:
  - Recognizing addresses, dates with time zones or money (money needs rates from the
    internet).
  - A bar on text inside images (that stays Text from screen).

## Epic acceptance criteria
- Given the bar is on, when the user drags over a sentence in Notepad, Edge or Word, then
  the bar appears above it within 300 ms and the selection is still highlighted.
- Given the bar, when the user clicks Fix text, then the progress bar shows and the palette
  opens on the result; Replace puts it over the selection.
- Given the bar, when the user types, scrolls, clicks elsewhere or waits 3 s away from it,
  then it disappears and no key or click is lost.
- Given the user drags a file, moves a window or draws in Paint, then no bar appears.
- Given a program in the "never show" list, or a full-screen program, or a password field,
  then no bar appears.
- Given a selected link, then the first icon is Open link and it opens in the browser.
- Given `12*1.15` selected, then the bar shows `13.8`; a click copies it.
- Given 5 actions with Show in bar, when the user ticks a sixth, then the flag is refused
  with "The bar holds up to 5 actions".
- Given a URL action `https://www.youtube.com/results?search_query={text}` and "cat videos"
  selected, then the browser opens on `…search_query=cat%20videos`.
- Given an old `config.json`, then everything loads unchanged, the bar is on, and the
  default bar actions are the five above.
- The selection read before a click never reaches the log, the disk or the network.

## How to test at the end
1. Install the new build. Select a sentence in Notepad with the mouse: the bar shows.
2. Click Fix text: the result opens; Replace changes the text.
3. Double-click a word in Edge; click Search Google: the browser opens on the search.
4. Select a link, a sum and a JSON text: each shows its own first icon.
5. Drag a file in Explorer, move a window: no bar.
6. Turn the bar off in the tray: selecting no longer shows it.

## Constraints
- Same as the earlier epics. The mouse hook and UI Automation live in `adapters/windows/`,
  behind new methods of the `Desktop` Protocol; the recognizers in `core/` do not import Qt.
- The mouse hook must never slow the mouse: it only records events and hands them to Qt.
- Never send Ctrl+C before a click: in a terminal it stops the running program.
