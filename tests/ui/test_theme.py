import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette

from grifo.ui import theme
from grifo.ui.theme import (
    FALLBACK_ACCENT,
    INK,
    MIN_CONTRAST,
    WHITE,
    Theme,
    contrast,
    make_tokens,
    mix,
    on_color,
    readable_on,
    rgba,
    stylesheet,
    system_accent,
    system_is_dark,
)

BLUE = "#0067C0"  # the default Windows 11 blue accent
YELLOW = "#FFD700"


def test_contrast_of_black_and_white_is_21():
    assert contrast("#000000", "#FFFFFF") == pytest.approx(21)
    assert contrast("#777777", "#777777") == pytest.approx(1)


def test_mix_endpoints_and_middle():
    assert mix("#000000", "#FFFFFF", 0) == "#000000"
    assert mix("#000000", "#FFFFFF", 1) == "#FFFFFF"
    assert mix("#000000", "#FFFFFF", 0.5) == "#808080"


def test_text_on_accent_is_white_on_dark_and_ink_on_light_accents():
    assert on_color(BLUE) == WHITE
    assert on_color(FALLBACK_ACCENT) == WHITE
    assert on_color(YELLOW) == INK


def test_readable_on_keeps_a_readable_color_and_fixes_a_weak_one():
    light_bg = make_tokens(False).bg
    dark_bg = make_tokens(True).bg
    assert readable_on(BLUE, light_bg, dark=False) == BLUE
    lighter = readable_on(BLUE, dark_bg, dark=True)
    assert lighter != BLUE and contrast(lighter, dark_bg) >= MIN_CONTRAST
    darker = readable_on(YELLOW, light_bg, dark=False)
    assert contrast(darker, light_bg) >= MIN_CONTRAST


def test_tokens_use_the_fallback_accent_without_windows_accent():
    tokens = make_tokens(False)
    assert tokens.accent == FALLBACK_ACCENT and not tokens.dark
    assert make_tokens(True, "#0067c0").accent == BLUE


@pytest.mark.parametrize("dark", [False, True])
def test_stylesheet_contains_the_token_colors(dark):
    tokens = make_tokens(dark)
    css = stylesheet(dark=dark)
    for color in (tokens.bg, tokens.surface, tokens.border, tokens.text, tokens.muted):
        assert color in css
    assert tokens.accent in css and tokens.danger in css


def test_light_and_dark_stylesheets_differ():
    assert make_tokens(False).bg not in stylesheet(dark=True)
    assert make_tokens(True).bg not in stylesheet(dark=False)


def test_blue_windows_accent_makes_grifo_blue():
    css = stylesheet(accent=BLUE)
    assert f"background: {BLUE}" in css
    assert FALLBACK_ACCENT not in css


def test_rgba():
    assert rgba("#102030", 0.5) == "rgba(16, 32, 48, 128)"


def test_system_accent_only_on_windows():
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Accent, QColor(BLUE))
    assert system_accent(palette, "linux") is None
    assert system_accent(palette, "win32") == BLUE


def test_system_is_dark_reads_the_style_hints(qapp):
    expected = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    assert system_is_dark() is expected


@pytest.fixture
def live(qapp):
    """A Theme on the test app with a fake system mode and accent; undone afterwards."""
    state = {"dark": False, "accent": None}
    made = []

    def _make(**kwargs):
        t = Theme(qapp, is_dark=lambda: state["dark"], accent=lambda: state["accent"], **kwargs)
        made.append(t)
        return t

    yield state, _make
    for t in made:
        t.setParent(None)
    qapp.setStyleSheet("")
    theme._current = make_tokens(False)


def test_apply_sets_the_app_stylesheet_and_current_tokens(live, qapp):
    state, make = live
    t = make()
    tokens = t.apply()
    assert qapp.styleSheet() == stylesheet(tokens=tokens)
    assert theme.current() == tokens


def test_switching_the_system_mode_reapplies_the_theme(live, qapp, qtbot):
    state, make = live
    t = make()
    t.apply()
    state["dark"] = True
    with qtbot.waitSignal(t.changed):
        QGuiApplication.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    assert make_tokens(True).bg in qapp.styleSheet() and theme.current().dark


def test_new_windows_accent_is_picked_up_live(live, qapp, qtbot):
    state, make = live
    t = make()
    t.apply()
    state["accent"] = BLUE
    with qtbot.waitSignal(t.changed):
        t.eventFilter(qapp, QEvent(QEvent.Type.ApplicationPaletteChange))
    assert theme.current().accent == BLUE and BLUE in qapp.styleSheet()


def test_unchanged_system_does_not_restyle(live, qapp, qtbot):
    state, make = live
    t = make()
    t.apply()
    with qtbot.assertNotEmitted(t.changed):
        t.apply()
        t.eventFilter(qapp, QEvent(QEvent.Type.ShowToParent))
        assert t.eventFilter(t, QEvent(QEvent.Type.ApplicationPaletteChange)) is False


def test_default_accent_reads_the_app_palette(qapp):
    t = Theme(qapp, is_dark=lambda: False)
    try:
        assert t._accent() == system_accent(qapp.palette())
    finally:
        t.setParent(None)


@pytest.mark.parametrize("dark", [False, True])
def test_favorite_star_is_gold_and_visible_on_both_backgrounds(dark):
    tokens = make_tokens(dark)
    for bg in (tokens.bg, tokens.surface):
        assert contrast(tokens.favorite, bg) >= 3
    assert f"#favoriteStar {{ color: {tokens.favorite};" in stylesheet(dark=dark)
