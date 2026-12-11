import logging

import pytest
from PySide6.QtCore import QLocale, QObject, Signal
from PySide6.QtTextToSpeech import QTextToSpeech

from grifo.core.actions import ActionError
from grifo.services import speech
from grifo.services.speech import (
    FAILED,
    NO_VOICE,
    NOTHING_TO_READ,
    Speaker,
    windows_engine,
)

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


@pytest.fixture
def engine(qapp):
    return FakeEngine()


@pytest.fixture
def speaker(engine):
    s = Speaker(lambda: engine)
    s.changes, s.failures = [], []
    s.speaking_changed.connect(s.changes.append)
    s.failed.connect(s.failures.append)
    return s


def test_the_engine_starts_once_on_first_use(engine):
    made = []

    def make():
        made.append(True)
        return engine

    speaker = Speaker(make)
    speaker.stop()
    assert made == [] and not speaker.speaking
    speaker.voices()
    speaker.speak("hi")
    assert made == [True]


def test_voices_are_listed_with_their_language(speaker):
    assert speaker.voices() == [
        ("Microsoft David", "Microsoft David — English (United States)"),
        ("Microsoft Maria", "Microsoft Maria — Portuguese (Brazil)"),
    ]


def test_speaks_with_the_chosen_voice_or_the_default(speaker, engine):
    speaker.speak("um", "Microsoft Maria")
    speaker.speak("two", "Microsoft Gone")
    speaker.speak("três", "Microsoft Maria")
    speaker.speak("four")
    assert engine.said == [
        ("um", "Microsoft Maria"),
        ("two", "Microsoft David"),
        ("três", "Microsoft Maria"),
        ("four", "Microsoft David"),
    ]


def test_it_is_speaking_from_the_start_to_the_end_of_the_text(speaker, engine):
    speaker.speak("hi")
    assert speaker.speaking  # already while Windows prepares the text
    engine.become(State.Speaking)
    assert speaker.speaking
    engine.become(State.Ready)
    assert not speaker.speaking and speaker.changes == [True, False]


def test_a_second_text_replaces_the_first(speaker, engine):
    speaker.speak("one")
    engine.become(State.Speaking)
    stops = engine.stops
    speaker.speak("two")
    assert engine.stops == stops + 1 and [text for text, _ in engine.said] == ["one", "two"]
    engine.become(State.Ready)  # the end of the first one, reported late
    assert speaker.speaking
    engine.become(State.Speaking)
    engine.become(State.Ready)
    assert not speaker.speaking


@pytest.mark.parametrize("started", [True, False])
def test_stop(speaker, engine, started):
    speaker.speak("hi")
    if started:
        engine.become(State.Speaking)
    stops = engine.stops
    speaker.stop()  # a text still being prepared reports nothing
    assert not speaker.speaking and engine.stops == stops + 1
    assert speaker.changes[-1] is False
    speaker.stop()
    assert engine.stops == stops + 1


@pytest.mark.parametrize("text", ["", " \n", "...", "— !"])
def test_a_text_without_words_says_so(speaker, engine, text):
    with pytest.raises(ActionError, match=NOTHING_TO_READ):
        speaker.speak(text)
    assert engine.said == [] and not speaker.speaking


def test_without_a_voice_it_says_how_to_add_one_and_tries_again_later(qapp, engine):
    engines = [None, None, engine]
    speaker = Speaker(lambda: engines.pop(0))
    assert speaker.voices() == []
    with pytest.raises(ActionError) as caught:
        speaker.speak("hi")
    assert str(caught.value) == NO_VOICE and "Speech" in NO_VOICE and not speaker.speaking
    speaker.speak("hi")  # a voice was added meanwhile
    assert engine.said == [("hi", "Microsoft David")]


def test_a_failure_is_reported_once_without_the_text(speaker, engine, caplog):
    speaker.speak("private words")
    with caplog.at_level(logging.DEBUG):
        for _ in range(2):
            engine.errorOccurred.emit(QTextToSpeech.ErrorReason.Playback, "private words")
    assert speaker.failures == [FAILED] and not speaker.speaking
    assert "Playback" in caplog.text and "private" not in caplog.text


# --- choosing the engine -----------------------------------------------------------------


@pytest.fixture
def installed(monkeypatch, qapp):
    """The engines Windows has, by name; creating one that is missing is an error."""
    engines = {}

    class FakeQt:
        State = QTextToSpeech.State

        def __new__(cls, name):
            return engines[name]

        @staticmethod
        def availableEngines():  # noqa: N802 (Qt name)
            return ["mock", *engines]

    monkeypatch.setattr(speech, "QTextToSpeech", FakeQt)
    return engines


def test_the_newer_engine_is_preferred(installed):
    installed.update(sapi=FakeEngine(), winrt=FakeEngine())
    assert windows_engine() is installed["winrt"]


@pytest.mark.parametrize("broken", [{"voices": ()}, {"state": State.Error}])
def test_the_older_engine_is_used_when_the_newer_does_not_work(installed, broken):
    installed.update(sapi=FakeEngine(), winrt=FakeEngine(**broken))
    assert windows_engine() is installed["sapi"]


def test_no_engine_works(installed):
    assert windows_engine() is None


def test_it_works_with_a_real_qt_engine(qtbot):
    """Qt's own "mock" engine makes no sound; it proves the calls exist as used here."""
    speaker = Speaker(lambda: QTextToSpeech("mock"))
    (name, shown), *others = speaker.voices()
    assert others and shown.startswith(f"{name} — ")
    speaker.speak("one two", others[-1][0])
    assert speaker.speaking and speaker._engine.voice().name() == others[-1][0]
    qtbot.waitUntil(lambda: not speaker.speaking)
    speaker.speak("one two three four five six seven")
    speaker.stop()
    assert not speaker.speaking
