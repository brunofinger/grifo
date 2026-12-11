import pytest

from grifo.adapters.storage.config import Settings
from grifo.core.actions import ActionError
from grifo.core.screen import NO_OCR_LANGUAGE, NO_TEXT_FOUND, READ_FAILED, ScreenImage
from grifo.services.screen_text import ONLY_ON_WINDOWS, ScreenTextService

IMAGE = ScreenImage(1, 1, b"abcd")


class FakeRecognizer:
    def __init__(self, tags=("en-US", "pt-BR"), text=" one\ntwo \n", error=None):
        self.tags, self.text, self.error = tags, text, error
        self.calls = []

    def languages(self):
        if self.error is not None:
            raise self.error
        return [(tag, tag.upper()) for tag in self.tags]

    def recognize(self, image, language):
        self.calls.append((image, language))
        return self.text


def service(recognizer, **settings):
    return ScreenTextService(lambda: Settings(**settings), recognizer)


@pytest.mark.parametrize(
    ("chosen", "used"), [("", "en-US"), ("pt-BR", "pt-BR"), ("fr-FR", "en-US")]
)
def test_reads_in_the_chosen_language_or_the_first_installed(chosen, used):
    recognizer = FakeRecognizer()
    assert service(recognizer, ocr_language=chosen).read(IMAGE) == "one\ntwo"
    assert recognizer.calls == [(IMAGE, used)]


@pytest.mark.parametrize(
    ("recognizer", "message"),
    [
        (None, ONLY_ON_WINDOWS),
        (FakeRecognizer(tags=()), NO_OCR_LANGUAGE),
        (FakeRecognizer(text=" \n"), NO_TEXT_FOUND),
        (FakeRecognizer(error=OSError("WinRT")), READ_FAILED),
    ],
)
def test_says_why_there_is_no_text(recognizer, message):
    with pytest.raises(ActionError) as caught:
        service(recognizer).read(IMAGE)
    assert str(caught.value) == message


def test_languages():
    assert service(FakeRecognizer(tags=("en-US",))).languages() == [("en-US", "EN-US")]
    assert service(None).languages() is None
    assert service(FakeRecognizer(error=OSError("WinRT"))).languages() is None
