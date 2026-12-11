# Grifo — ask the AI about the screen

## Problem
Text from screen only reads **text**. A chart, a photo, a form layout, an error with an icon
or a screenshot of a table lose everything but the words, and handwriting is not read at
all. The user wants to ask "what does this error mean?" or "summarize this chart" about what
they see.

## Expected outcome
- **Ask about screen.** A global shortcut (empty at first) and a tray item. The screen
  freezes, the user drags a box (the same picker as Text from screen), and the `{ask}` box
  opens next to it. The user types a question and presses Enter; the picture and the
  question go to the AI; the palette opens on the answer, with Copy, Change it… and Read
  aloud.
- **From Text from screen.** The palette opened by Text from screen gets an **Ask about the
  picture** row, so a box already drawn can be sent as a picture.
- **Custom actions with a picture.** A custom action can be marked **Uses the screen**: it
  opens the picker instead of capturing a selection, and its instruction gets the picture.
  ("Describe this UI and list its problems.")

## Scope
- Included:
  - The picture sent as a PNG to the AI of the user's choice (ChatGPT plan or compatible
    API) as an `input_image`. No limit on how often, no confirmation each time.
  - Shrinking pictures larger than 2048 px on the long side before sending.
  - A clear message when the model does not accept pictures: "This model can't read
    pictures. Choose another in Settings → AI."
  - "Change it…" keeps the picture in memory, so follow-ups are about the same picture.
- Out of scope:
  - Saving the picture or a history of pictures.
  - A box across two screens, a whole window without drawing a box.
  - Pictures from files or the clipboard (could come later).

## Epic acceptance criteria
- Given the Ask about screen shortcut, when the user draws a box over an error dialog and
  asks "what does this mean?", then the answer is about that dialog.
- Given the ChatGPT plan, then the request goes to `/v1/responses` with `store: false`,
  `stream: true` and the picture as an `input_image` data URL.
- Given a compatible API, then the picture goes in its chat format with `image_url`.
- Given a model without picture support, then the palette shows the message above.
- Given a picture 4000 px wide, then the AI gets one 2048 px wide.
- Given a result, when the user types "shorter" in Change it…, then the AI gets the picture,
  the question, the earlier answer and "shorter".
- The picture never reaches the log or the disk; it is sent only to the AI the user chose.

## How to test at the end
1. Set the Ask about screen shortcut. Open a chart, press it, draw a box, ask "what is the
   trend?": the answer is about the chart.
2. Change it…: "in one sentence".
3. Text from screen on an image, then Ask about the picture: "translate the sign".
4. Choose a text-only model in Settings → AI: the message about pictures shows.

## Constraints
- Same as the earlier epics. The picture lives in memory only, as bytes in the `Request`.
- "Sign in with ChatGPT" says images are accepted "when the selected model accepts them";
  check https://developers.openai.com/siwc before building.
