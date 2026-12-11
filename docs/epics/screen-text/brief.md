# Grifo — text from the screen, read aloud

## Problem
1. **Grifo only sees text that can be selected.** Text in an image, a scanned PDF, a video or
   an error window cannot be translated, summarized or explained.
2. **Grifo only answers in writing.** Checking an email by ear, or hearing a text while doing
   something else, needs another program.

## Expected outcome
- **Text from the screen.** A global shortcut (or the tray menu) dims the screen; the user
  drags a box, Grifo reads the text in it and opens the palette with that text. **Copy text**
  is the first row; every other action works as usual.
- **Read aloud.** A local action that speaks the selected text with a voice installed in
  Windows. It is also a button on a text result. Running it again stops it.

## Scope
- Included:
  - A box on one screen, on any monitor and scaling; Esc or right click cancels.
  - Reading with the OCR built into Windows: on this PC, free, the image is never sent, saved
    or logged.
  - Settings → General: **Text from screen** shortcut (empty at first) and **Text language**
    (the OCR languages installed in Windows).
  - Settings → General: **Voice** (the voices installed in Windows).
  - Read aloud from the palette, from its own shortcut and from a result; stop by running it
    again or from the tray.
- Out of scope:
  - Reading the image with the AI, and asking the AI about an image. The ChatGPT sign-in docs
    say images are accepted "when the selected model accepts them", so this can come later.
  - Handwriting, tables, a box across two screens, reading a window without drawing a box.
  - Installing Windows languages from Grifo; detecting the language of a text.
  - Natural or online voices, speed, pause, saving the audio; dictation.

## What was measured (2026-12-10, on the user's PC)
Windows OCR (`en-US`, the only one installed) on generated images of one sentence, at 13, 16
and 24 px, light and dark:

| Text | Similar to the original | Typical time |
|---|---|---|
| English | 99.6–100% | 6–52 ms |
| Portuguese | 90–92% | 6–17 ms |
| Spanish | 87–88% | 7–19 ms |

With the English engine the accents are wrong: "amanhã não será" was read as "amanhä näo
serå". Portuguese and Spanish need their language installed in Windows (Settings → Time &
language → Language); their quality has **not** been measured yet. The same goes for voices:
only English ones are installed (David, Zira, Mark).

## Epic acceptance criteria
- Given a shortcut for Text from screen, when the user presses it and drags a box over text in
  an image, then the palette opens with that text and **Copy text** selected; Enter copies it
  and closes the palette.
- Given the box, when the user presses Esc, right-clicks or only clicks, then nothing is read
  and the focus goes back to the program they were in.
- Given a box with no text in it, then the palette says "No text found in that area".
- Given a second monitor with another scaling or position, then the text read is the text
  inside the box.
- Given text read from the screen, when Fix text runs, then its result can be copied, and
  Replace is called **Paste**: it pastes at the cursor of the previous program.
- Given the OCR language chosen in Settings was removed from Windows, then Grifo uses an
  installed one; with none installed, the palette says how to add one.
- Given selected text, when Read aloud runs, then the palette closes and the text is spoken;
  running Read aloud again, or **Stop reading** in the tray, stops it.
- Given an old `config.json`, then every setting loads unchanged, Text from screen has no
  shortcut, and both lists are on Automatic.
- The text read, the image and the spoken text never reach the disk, the log or the network
  (until the user runs an AI action on the text).

## How to test at the end
1. Install the new build. Settings → General: set the Text from screen shortcut.
2. Open an image with English text, press the shortcut, drag a box: the palette shows the
   text. Enter, then paste in Notepad: the text is there.
3. Repeat on the second (portrait) monitor.
4. Repeat and run Translate to Portuguese: the translation shows; Copy works.
5. Install Portuguese in Windows, choose it in Text language, and read a Portuguese image: the
   accents are right.
6. Press the shortcut and Esc: nothing opens and typing goes to the previous program.
7. Select a paragraph and run Read aloud; run it again in the middle: it stops.
8. Run Summarize and press Read aloud on the result.

## Constraints
- Same as the earlier epics, except "no new dependency": reading the screen needs the `winrt`
  packages (MIT, about 1 MB in all, Windows only). Read aloud uses Qt, already included.
