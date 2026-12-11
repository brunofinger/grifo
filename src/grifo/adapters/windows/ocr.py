"""Read the text of an image with the OCR built into Windows (WinRT `Windows.Media.Ocr`).

Import this module only when `sys.platform == "win32"`. Everything happens on this computer:
the image is not saved, logged or sent anywhere.
"""

from __future__ import annotations

import asyncio
import logging

from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import DataWriter

from grifo.core.actions import ActionError
from grifo.core.screen import NO_OCR_LANGUAGE, ScreenImage, fit

log = logging.getLogger(__name__)

SMALLEST_SIDE = 64  # Windows reads nothing in a very thin image
FAILED = "Windows could not read the text in that area"


async def _recognize(engine: OcrEngine, bitmap: SoftwareBitmap) -> list[str]:
    """Run the reader.

    Args:
        engine: The reader of one language.
        bitmap: The image, in a format it accepts.

    Returns:
        The lines read, from top to bottom.
    """
    result = await engine.recognize_async(bitmap)
    return [line.text for line in result.lines]


class WindowsTextRecognizer:
    """Windows OCR (implements `TextRecognizer`)."""

    def languages(self) -> list[tuple[str, str]]:
        """List the languages Windows can read.

        Returns:
            `(tag, name)` pairs, the one Windows picks for this user first.
        """
        found = [(i.language_tag, i.display_name) for i in OcrEngine.available_recognizer_languages]
        preferred = OcrEngine.try_create_from_user_profile_languages()
        if preferred is not None:
            first = preferred.recognizer_language.language_tag
            found.sort(key=lambda item: item[0] != first)
        return found

    def recognize(self, image: ScreenImage, language: str) -> str:
        """Read the text of an image (blocking; call it off the UI thread).

        Args:
            image: The image.
            language: A tag from `languages`.

        Returns:
            The text, one line per line read; `""` when there is none.

        Raises:
            ActionError: If the language cannot be read or Windows fails.
        """
        try:
            known = Language.is_well_formed(language)
            engine = OcrEngine.try_create_from_language(Language(language)) if known else None
            if engine is None:
                raise ActionError(NO_OCR_LANGUAGE)
            fitted = fit(image, SMALLEST_SIDE, OcrEngine.max_image_dimension)
            writer = DataWriter()
            writer.write_bytes(fitted.rgba)
            rgba = SoftwareBitmap.create_copy_from_buffer(
                writer.detach_buffer(), BitmapPixelFormat.RGBA8, fitted.width, fitted.height
            )
            bitmap = SoftwareBitmap.convert(rgba, BitmapPixelFormat.BGRA8)
            return "\n".join(asyncio.run(_recognize(engine, bitmap)))
        except OSError as exc:
            log.warning("Windows OCR failed: %s", type(exc).__name__)
            raise ActionError(FAILED) from None
