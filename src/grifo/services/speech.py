"""Reads text aloud with the voices installed in Windows, on this computer."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QLocale, QObject, Signal
from PySide6.QtTextToSpeech import QTextToSpeech, QVoice

from grifo.core.actions import ActionError

log = logging.getLogger(__name__)

ENGINES = ("winrt", "sapi")  # the first sees every installed voice
NO_VOICE = (
    "Windows has no voice to read text aloud. Add one in Windows Settings → Time & language → "
    "Speech."
)
NOTHING_TO_READ = "There is nothing to read aloud in this text"
FAILED = "Windows could not read the text aloud"


def windows_engine() -> QTextToSpeech | None:
    """Start the best speech engine of Windows.

    Returns:
        The engine, or `None` when Windows has none that works (or outside Windows).
    """
    available = QTextToSpeech.availableEngines()
    for name in ENGINES:
        if name in available:
            engine = QTextToSpeech(name)
            if engine.state() != QTextToSpeech.State.Error and engine.allVoices(None):
                return engine
            log.warning("The speech engine %s has no voice or does not work", name)
    return None


class Speaker(QObject):
    """Speaks one text at a time. The text is never logged.

    Use it on the main thread; nothing here blocks.

    Attributes:
        speaking_changed: Emitted with whether it is speaking, when that changes.
        failed: Emitted with a message for the user when the speech fails after `speak`.
    """

    speaking_changed = Signal(bool)
    failed = Signal(str)

    def __init__(
        self,
        make_engine: Callable[[], QTextToSpeech | None] = windows_engine,
        voice: Callable[[], str] = str,
    ):
        """Create the speaker; the engine starts on first use.

        Args:
            make_engine: Starts the speech engine, or returns `None` when there is none
                (tests inject a fake).
            voice: Returns the id of the voice chosen in Settings (read on every text); `""`,
                or one no longer installed, uses the default voice of Windows.
        """
        super().__init__()
        self._make_engine = make_engine
        self._voice = voice
        self._text = ""
        self._engine: QTextToSpeech | None = None
        self._default: QVoice | None = None
        self._speaking = False
        self._preparing = False

    @property
    def speaking(self) -> bool:
        """Whether a text is being spoken, or prepared (a long one takes a second).

        Returns:
            `True` from `speak` until the end of the text, `stop` or a failure.
        """
        return self._speaking

    def _ready_engine(self) -> QTextToSpeech | None:
        """Start the engine the first time; without one, try again the next time.

        Returns:
            The engine, or `None` when there is none.
        """
        if self._engine is None:
            self._engine = self._make_engine()
            if self._engine is not None:
                self._engine.setParent(self)
                self._default = self._engine.voice()
                self._engine.stateChanged.connect(self._state_changed)
                self._engine.errorOccurred.connect(self._error_occurred)
        return self._engine

    def voices(self) -> list[tuple[str, str]]:
        """List the installed voices, for Settings.

        The engine starts again (unless it is speaking), so it sees a voice just added.

        Returns:
            `(id, name shown)` pairs, e.g. `("Microsoft Zira", "Microsoft Zira — English
            (United States)")`; empty when there are none.
        """
        if self._engine is not None and not self._speaking:
            self._engine.deleteLater()
            self._engine = None
        engine = self._ready_engine()
        if engine is None:
            return []
        return [(v.name(), f"{v.name()} — {_language(v.locale())}") for v in engine.allVoices(None)]

    def toggle(self, text: str) -> None:
        """Speak a text, or stop when it is the one being spoken.

        Args:
            text: The text.

        Raises:
            ActionError: If the text has nothing to read, or Windows has no voice.
        """
        if self._speaking and text == self._text:
            self.stop()
        else:
            self.speak(text)

    def speak(self, text: str) -> None:
        """Speak a text, replacing the one being spoken.

        Args:
            text: The text.

        Raises:
            ActionError: If the text has nothing to read, or Windows has no voice.
        """
        if not any(char.isalnum() for char in text):  # the engine would never report an end
            raise ActionError(NOTHING_TO_READ)
        engine = self._ready_engine()
        if engine is None:
            raise ActionError(NO_VOICE)
        voice = self._voice()
        chosen = next((v for v in engine.allVoices(None) if v.name() == voice), self._default)
        engine.stop()
        if chosen is not None and chosen != engine.voice():
            engine.setVoice(chosen)
        self._text = text
        self._preparing = True
        self._set_speaking(True)
        engine.say(text)

    def stop(self) -> None:
        """Stop speaking, if it is."""
        self._preparing = False
        if self._engine is not None and self._speaking:
            self._engine.stop()
        self._set_speaking(False)

    def _set_speaking(self, speaking: bool) -> None:
        """Keep whether it is speaking and tell about a change.

        Args:
            speaking: Whether it is.
        """
        if speaking != self._speaking:
            self._speaking = speaking
            self._text = self._text if speaking else ""
            self.speaking_changed.emit(speaking)

    def _state_changed(self, state: QTextToSpeech.State) -> None:
        """Follow the engine.

        It reports nothing while it prepares a text, and may report the end of the text
        before that one meanwhile: that end is ignored.

        Args:
            state: The engine's new state.
        """
        if state == QTextToSpeech.State.Speaking:
            self._preparing = False
        elif state == QTextToSpeech.State.Ready and not self._preparing:
            self._set_speaking(False)

    def _error_occurred(self, reason: QTextToSpeech.ErrorReason, _message: str) -> None:
        """Report a failure of the engine, once per text.

        Args:
            reason: What kind of failure.
            _message: Unused: Windows may quote the text in it.
        """
        log.warning("Speech failed: %s", reason.name)
        if self._speaking:
            self._preparing = False
            self._set_speaking(False)
            self.failed.emit(FAILED)


def _language(locale: QLocale) -> str:
    """Name the language of a voice.

    Args:
        locale: The voice's locale.

    Returns:
        E.g. `Portuguese (Brazil)`.
    """
    language = QLocale.languageToString(locale.language())
    return f"{language} ({QLocale.territoryToString(locale.territory())})"
