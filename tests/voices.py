"""A silent speech engine for the tests that read aloud."""

from PySide6.QtCore import QLocale, QObject, Signal
from PySide6.QtTextToSpeech import QTextToSpeech

State = QTextToSpeech.State


class FakeVoice:
    def __init__(self, name, locale):
        self._name, self._locale = name, QLocale(locale)

    def name(self):
        return self._name

    def locale(self):
        return self._locale


DAVID = FakeVoice("Microsoft David", "en_US")
MARIA = FakeVoice("Microsoft Maria", "pt_BR")


class FakeEngine(QObject):
    """Behaves like the `winrt` engine, without a sound; the test moves it along."""

    stateChanged = Signal(QTextToSpeech.State)  # noqa: N815 (Qt name)
    errorOccurred = Signal(QTextToSpeech.ErrorReason, str)  # noqa: N815 (Qt name)

    def __init__(self, voices=(DAVID, MARIA), state=State.Ready):
        super().__init__()
        self.voices, self.current, self._state = list(voices), DAVID, state
        self.said, self.stops = [], 0

    def state(self):
        return self._state

    def allVoices(self, locale):  # noqa: N802 (Qt name)
        assert locale is None
        return self.voices

    def voice(self):
        return self.current

    def setVoice(self, voice):  # noqa: N802 (Qt name)
        self.current = voice

    def say(self, text):
        self.said.append((text, self.current.name()))

    def stop(self):
        self.stops += 1
        if self._state == State.Speaking:
            self.become(State.Ready)

    def become(self, state):
        self._state = state
        self.stateChanged.emit(state)
