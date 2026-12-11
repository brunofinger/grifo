# Technical plan — ask the AI about the screen

Builds on `docs/epics/screen-text/plan.md`. Layers, docstrings, test and regression-test rules
are unchanged (see `CLAUDE.md`).

## What the docs allow (read 2026-12-11)
Sign in with ChatGPT (https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations):
"Text, images, and files are supported when the selected model accepts them." No size or
format limits are given. Requests still need `store: false` and `stream: true`; history goes
in `input` (no `previous_response_id`); `system` items are rejected. Check again before T2.

## Design

### Core (`core/`)
- `core/request.py`: `Request.image: bytes | None = None` (PNG); `repr` leaves the bytes out.
- `core/prompts.py`:
  - `Prompt.image: bytes | None = None` and `Prompt.earlier: tuple[Turn, ...] = ()`, where
    `Turn(role, text)` is an earlier question or answer, for "Change it…" on a picture.
  - `build_screen_prompt(question, image, earlier)`.
- `core/screen.py`: `MAX_SIDE = 2048`; `shrunk_size(width, height) -> (w, h)` keeps the ratio.
  `NO_IMAGE_SUPPORT = "This model can't read pictures. Choose another in Settings → AI."`
- `core/shortcuts.py`: `ASK_SCREEN = "ask_screen"` binding, when `settings.ask_screen_hotkey`
  is not blank.
- `core/actions.py`: `ASK_PICTURE_KEY` palette row (like `COPY_KEY`);
  `CustomAction.uses_screen: bool = False`.

### Adapters
- `adapters/ai/chatgpt.py`: with an image, the user message content is
  `[{"type": "input_text", …}, {"type": "input_image", "image_url": "data:image/png;base64,…"}]`;
  `earlier` turns go before it in `input`. An error about images maps to `NO_IMAGE_SUPPORT`.
- `adapters/ai/compatible.py`: `[{"type": "text", …}, {"type": "image_url", "image_url": {"url": …}}]`;
  same error mapping (400 bodies mentioning image input).
- `adapters/storage/config.py`: `ask_screen_hotkey: str = ""`; custom actions round-trip
  `uses_screen`.

### Services
- `services/screen_ask.py` (new): `to_png(image: ScreenImage) -> bytes` with `QImage`
  (shrunk to `MAX_SIDE`), and `ScreenAskService.ask(png, question, earlier) -> Result` through
  `PaletteService.run`.

### UI
- `app.py`: `on_hotkey(ASK_SCREEN)` and the tray item: picker → ask box at the box corner →
  busy bar → palette on the answer. A custom action with `uses_screen` opens the picker first
  and uses its own instruction (with `{ask}` if it has one).
- `ui/palette/window.py`: keeps the picture of a screen run in memory; "Change it…" sends it
  again with the earlier turns. Text from screen's palette gets the **Ask about the picture**
  row after Copy text; it opens the ask page.
- `ui/settings/window.py`: General → Text from screen group gets **Ask about screen** shortcut.
- `ui/settings/action_dialog.py`: **Uses the screen** check box.
- `ui/tray.py`: **Ask about screen**.

## Privacy
The picture lives only in memory (`Request`, `Prompt`, the open palette) and is dropped when
the palette closes. It is sent only to the AI the user chose, never logged or saved.
