import logging

import pytest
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
from tests.voices import FakeEngine, State


@pytest.fixture
def engine(qapp):
    return FakeEngine()


@pytest.fixture
def speaker(engine):
    chosen = [""]
    s = Speaker(lambda: engine, lambda: chosen[0])
    s.chosen = chosen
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
    speaker.speak("hi")
    speaker.speak("again")
    assert made == [True]


def test_a_voice_just_added_is_listed_unless_it_is_speaking(qapp):
    made = []

    def make():
        made.append(FakeEngine())
        return made[-1]

    speaker = Speaker(make)
    speaker.voices()
    speaker.voices()
    assert len(made) == 2
    speaker.speak("hi")
    speaker.voices()
    assert len(made) == 2 and speaker.speaking
    made[-1].become(State.Speaking)
    made[-1].become(State.Ready)
    assert not speaker.speaking


def test_voices_are_listed_with_their_language(speaker):
    assert speaker.voices() == [
        ("Microsoft David", "Microsoft David — English (United States)"),
        ("Microsoft Maria", "Microsoft Maria — Portuguese (Brazil)"),
    ]


def test_speaks_with_the_chosen_voice_or_the_default(speaker, engine):
    for text, speaker.chosen[0] in (
        ("um", "Microsoft Maria"),
        ("two", "Microsoft Gone"),
        ("três", "Microsoft Maria"),
        ("four", ""),
    ):
        speaker.speak(text)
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


def test_toggling_the_same_text_stops_and_another_replaces_it(speaker, engine):
    speaker.toggle("one")
    speaker.toggle("two")
    assert speaker.speaking and [text for text, _ in engine.said] == ["one", "two"]
    speaker.toggle("two")
    assert not speaker.speaking
    speaker.toggle("two")  # once stopped, it can be read again
    assert speaker.speaking and len(engine.said) == 3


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
    chosen = [""]
    speaker = Speaker(lambda: QTextToSpeech("mock"), lambda: chosen[0])
    (name, shown), *others = speaker.voices()
    chosen[0] = others[-1][0]
    assert others and shown.startswith(f"{name} — ")
    speaker.speak("one two")
    assert speaker.speaking and speaker._engine.voice().name() == others[-1][0]
    qtbot.waitUntil(lambda: not speaker.speaking)
    speaker.speak("one two three four five six seven")
    speaker.stop()
    assert not speaker.speaking
