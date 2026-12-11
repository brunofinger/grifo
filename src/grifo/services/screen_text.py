"""Reads the text of a piece of the screen, in the language chosen in Settings."""

from __future__ import annotations

import logging
from collections.abc import Callable

from grifo.adapters.storage.config import Settings
from grifo.core.actions import ActionError
from grifo.core.ports import TextRecognizer
from grifo.core.screen import (
    NO_OCR_LANGUAGE,
    NO_TEXT_FOUND,
    READ_FAILED,
    ScreenImage,
    choose_language,
)

log = logging.getLogger(__name__)

ONLY_ON_WINDOWS = "Text from screen is only available on Windows"


class ScreenTextService:
    """Connects the text reader to the settings. The image and the text are never logged."""

    def __init__(self, settings: Callable[[], Settings], recognizer: TextRecognizer | None):
        """Create the service.

        Args:
            settings: Returns the current settings (read on every call).
            recognizer: Reads the text of images; `None` outside Windows.
        """
        self._settings = settings
        self._recognizer = recognizer

    def languages(self) -> list[tuple[str, str]] | None:
        """List the languages that can be read, for Settings.

        Returns:
            `(tag, name)` pairs, the user's first; `None` when they cannot be known.
        """
        if self._recognizer is None:
            return None
        try:
            return self._recognizer.languages()
        except OSError as exc:
            log.warning("Could not list the text languages: %s", type(exc).__name__)
            return None

    def read(self, image: ScreenImage) -> str:
        """Read the text of an image (blocking; call it off the UI thread).

        Args:
            image: The image.

        Returns:
            The text, one line per line read; never blank.

        Raises:
            ActionError: With the message for the user: no text, no language to read in, a
                failure, or not on Windows.
        """
        if self._recognizer is None:
            raise ActionError(ONLY_ON_WINDOWS)
        installed = self.languages()
        if installed is None:
            raise ActionError(READ_FAILED)
        language = choose_language(self._settings().ocr_language, [tag for tag, _ in installed])
        if language is None:
            raise ActionError(NO_OCR_LANGUAGE)
        text = self._recognizer.recognize(image, language).strip()
        log.info("Text from screen: %d characters read in %s", len(text), language)
        if not text:
            raise ActionError(NO_TEXT_FOUND)
        return text
