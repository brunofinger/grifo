import pytest

from grifo.core.screen import ScreenImage, choose_language, fit

RED, BLUE = b"\xff\x00\x00\xff", b"\x00\x00\xff\xff"


@pytest.mark.parametrize(
    ("wanted", "installed", "expected"),
    [
        ("pt-BR", ["en-US", "pt-BR"], "pt-BR"),
        ("PT-br ", ["en-US", "pt-BR"], "pt-BR"),
        ("", ["en-US", "pt-BR"], "en-US"),
        ("fr-FR", ["en-US", "pt-BR"], "en-US"),  # removed from Windows since it was chosen
        ("pt-BR", [], None),
    ],
)
def test_choose_language(wanted, installed, expected):
    assert choose_language(wanted, installed) == expected


def test_the_pixels_are_not_in_the_repr():
    assert repr(ScreenImage(1, 1, b"ABCD")) == "ScreenImage(width=1, height=1)"


@pytest.mark.parametrize(
    ("width", "height", "rgba"), [(0, 1, b""), (1, 0, b""), (2, 1, RED), (1, 1, RED + BLUE)]
)
def test_an_image_whose_pixels_do_not_match_is_refused(width, height, rgba):
    with pytest.raises(ValueError):
        ScreenImage(width, height, rgba)


def test_an_image_that_fits_is_left_alone():
    image = ScreenImage(2, 2, (RED + BLUE) * 2)
    assert fit(image, 2, 2) is image


def test_a_small_image_gets_a_border_in_its_first_color():
    image = fit(ScreenImage(2, 1, RED + BLUE), 4, 100)
    assert (image.width, image.height) == (4, 4)
    rows = [image.rgba[i : i + 16] for i in range(0, 64, 16)]
    assert rows == [RED * 4, RED * 2 + BLUE + RED, RED * 4, RED * 4]


def test_only_the_short_side_gets_a_border():
    image = fit(ScreenImage(5, 1, RED * 5), 3, 100)
    assert (image.width, image.height) == (5, 3)


def test_a_large_image_loses_rows_and_columns_evenly():
    image = fit(ScreenImage(5, 3, (RED + BLUE + RED + BLUE + RED) * 3), 1, 3)
    assert (image.width, image.height) == (3, 2)
    assert image.rgba == RED * 6


def test_a_long_thin_image_is_reduced_then_padded():
    image = fit(ScreenImage(10, 1, RED * 10), 4, 5)
    assert (image.width, image.height) == (5, 4)
