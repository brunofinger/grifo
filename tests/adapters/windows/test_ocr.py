"""Tests of the OCR built into Windows. They only run there (see `scripts/test-windows.ps1`).

They read an image from a file, never the real screen.
"""

import gzip
import sys
import threading
from pathlib import Path

import pytest

from grifo.core.actions import ActionError
from grifo.core.screen import NO_OCR_LANGUAGE, ScreenImage

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

LINES = ["The invoice was sent on Monday", "Please reply by Friday"]


@pytest.fixture
def recognizer():
    from grifo.adapters.windows.ocr import WindowsTextRecognizer

    return WindowsTextRecognizer()


@pytest.fixture
def english(recognizer):
    tag = next((t for t, _ in recognizer.languages() if t.startswith("en")), None)
    if tag is None:
        pytest.skip("Windows cannot read English here")
    return tag


@pytest.fixture
def invoice():
    data = gzip.decompress((Path(__file__).parent / "invoice.pgm.gz").read_bytes())
    _, size, _, gray = data.split(b"\n", 3)
    width, height = map(int, size.split())
    return ScreenImage(width, height, b"".join(bytes((g, g, g, 255)) for g in gray))


def test_languages_have_a_tag_and_a_name(recognizer):
    found = recognizer.languages()
    assert found and all(tag and name for tag, name in found)


def test_reads_each_line_of_an_image(recognizer, english, invoice):
    assert recognizer.recognize(invoice, english).splitlines() == LINES


def test_reads_from_a_pool_thread(recognizer, english, invoice):
    read = []
    thread = threading.Thread(target=lambda: read.append(recognizer.recognize(invoice, english)))
    thread.start()
    thread.join(20)
    assert read and read[0].splitlines() == LINES


@pytest.mark.parametrize(("width", "height"), [(1, 1), (300, 2), (10_400, 70)])
def test_an_image_without_text_or_of_an_odd_size_gives_nothing(recognizer, english, width, height):
    blank = ScreenImage(width, height, b"\xff" * (width * height * 4))
    assert recognizer.recognize(blank, english) == ""


@pytest.mark.parametrize("tag", ["zu-ZA", "not a language"])
def test_a_language_windows_cannot_read_says_so(recognizer, invoice, tag):
    with pytest.raises(ActionError) as exc:
        recognizer.recognize(invoice, tag)
    assert str(exc.value) == NO_OCR_LANGUAGE
