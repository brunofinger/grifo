# Technical plan — text from the screen, read aloud

Builds on `docs/epics/ask-faster/plan.md`. Layers, docstrings, test and regression-test rules
are unchanged (see `CLAUDE.md`).

## Design

### Core (`core/`)
- `core/screen.py` (new)
  - `ScreenImage(width: int, height: int, rgba: bytes)`, frozen; `repr` leaves the pixels out.
  - `NO_TEXT_FOUND = "No text found in that area"`, `NO_OCR_LANGUAGE` (how to add a language).
  - `choose_language(wanted: str, installed: list[str]) -> str | None`: the wanted tag, else
    the first installed one, else `None`.
- `core/ports.py`: `TextRecognizer` Protocol: `languages() -> list[tuple[str, str]]` (tag,
  name), in the user's order; `recognize(image: ScreenImage, language: str) -> str` (one line
  per line read; raises `ActionError`).
- `core/shortcuts.py`: `SCREEN_TEXT = "screen_text"` binding id; `bindings` adds it after the
  palette when `settings.screen_hotkey` is not blank.
- `core/actions.py`: `COPY_KEY = "copy_text"` (a palette row, like `LAST_KEY`);
  `SPEAK_KEY = "read_aloud"`, a local action in `default_actions`; `SpeakResult(text)` in
  `Result`, returned by `run_local`.

### Adapters
- `adapters/windows/ocr.py` (new, Windows only): `WindowsTextRecognizer` over
  `winrt.windows.media.ocr`. `SoftwareBitmap` from the RGBA bytes converted to BGRA8, then
  `OcrEngine.try_create_from_language`. Runs on a pool thread (`asyncio.run`). Images are padded to a minimum
  size and scaled down above `OcrEngine.max_image_dimension` (10,000). `winrt` is imported
  inside the module only; the module is left out of coverage like `win32.py` and tested by
  `scripts/test-windows.ps1`.
- `adapters/storage/config.py`: `screen_hotkey: str = ""`, `ocr_language: str = ""`,
  `voice: str = ""` (`""` = Automatic), cleaned on load.

### Services
- `services/screen_text.py` (new): `ScreenTextService(settings, recognizer | None)`:
  `languages()` and `read(image) -> str`; raises `ActionError` with `NO_TEXT_FOUND`,
  `NO_OCR_LANGUAGE` or "only available on Windows".
- `services/speech.py` (new): `Speaker`, owned by `GrifoApp`, over `QTextToSpeech`: `voices()`,
  `speak(text, voice)`, `stop()`, `speaking`. The engine is created on first use: `winrt`
  first (it sees every installed voice), else `sapi`.
- `services/settings_service.py`: the new shortcut goes through the same checks as the others
  (invalid, conflict, taken by another program, keep the old one).

### UI
- `ui/capture/screen_picker.py` (new): `ScreenPicker(picked, cancelled)`. It grabs each
  `QScreen` **before** showing anything, then covers each with a frameless, always-on-top
  window painting that still image dimmed, with the box clear. The crop uses the image's own
  pixels (`devicePixelRatio`). A box under 8 px is a click: cancelled.
- `ui/palette/window.py`: `from_screen: bool`. Adds the Copy text row first, selected; names
  Replace "Paste"; the strip says the text came from the screen. `_finished` sends a
  `SpeakResult` to `speak` and closes. `ResultView` gets a Read aloud button on a text result.
- `ui/tray.py`: "Text from screen" and, only while speaking, "Stop reading".
- `ui/settings/window.py`: the three General settings. With one OCR language, the list says
  how to add another.
- `app.py`: `on_hotkey(SCREEN_TEXT)`: closes the palette, keeps `foreground_window()` and
  `clipboard_now()`, shows the picker. Picked → the busy bar at the box, `read` in the
  background with the screen still frozen → `open_palette(text, from_screen=True)`, then
  unfreeze. Cancelled → `activate_window(previous)`. Read aloud's
  shortcut stops without capturing when it is already speaking.

### Packaging
- `pyproject.toml`: `winrt-runtime` and `winrt-Windows.{Media.Ocr, Graphics.Imaging,
  Storage.Streams, Globalization, Foundation, Foundation.Collections}`, all with
  `sys_platform == 'win32'`.
- `packaging/grifo.spec`: `winrt` hidden imports; the Qt text-to-speech plugins. The Qt
  `winrt` speech plugin may need `Qt6Multimedia.dll`, which the build does not ship now:
  measure the size, and keep only `sapi` if it adds more than 10 MB.
- `scripts/test-windows.ps1`: add the `winrt` packages to `--with`.

## Decisions
| Decision | Alternatives | Reason |
|---|---|---|
| Windows OCR | AI; Tesseract | Measured 6–52 ms and ~100% on English; private and free. AI is slower and uses the plan; Tesseract ships large language files |
| `winrt` packages | ctypes over COM; a PowerShell process | ctypes needs hundreds of lines of interfaces; PowerShell takes about a second to start |
| Choose one OCR language | Try all and pick the best | Windows OCR gives no confidence score to compare |
| No default shortcut | A default like Ctrl+Shift+S | A new global shortcut on upgrade could take one the user already uses; the tray has it too |
| Freeze the screen, then draw the box | Draw over the live screen | Videos and menus keep still, and the overlay is never in the picture |
| Copy text is first and selected | Open like a normal selection | Copying is the most common use |
| Closing the palette keeps the speech going | Keep the palette open | The user can work while listening |

## Risks
- **Scaling and negative coordinates** (the second monitor is portrait, at y = −255) → crop
  from each screen's own image; tests with fake screens at 100% and 150%.
- **The picker takes the focus** → the palette opens before the screen is unfrozen, so it gets
  the focus from Grifo itself; when it closes, Windows returns it to the user's program.
- **PyInstaller misses a `winrt` module** → T1 builds the `.exe` and reads an image with it
  before anything else is written.
- **Protected windows** (some video players) come out black → "No text found in that area".
- **Voice and text in different languages** sound wrong → Voice in Settings; README says how to
  add one.
- **Text or pixels in logs** → tests check the log; `ScreenImage` hides its pixels.

## Delivery
Two pull requests, each with every check green and its own Windows check:
1. **Text from the screen:** T1–T5.
2. **Read aloud and docs:** T6–T8.

## Task order
T1 → T2 → T3 → T4 → T5 ‖ T6 → T7 → T8
