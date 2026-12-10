import pytest
from PySide6.QtGui import QColor

from grifo.core.actions import Action, Kind, default_actions
from grifo.ui.icon import (
    ACTION_ICONS,
    DEFAULT_ICON,
    ICON_DIR,
    STAR,
    STAR_FILLED,
    UI_ICONS,
    icon_name,
    icon_pixmap,
)


def test_every_action_has_an_icon_file():
    names = {icon_name(a) for a in default_actions(["English", "Spanish"])}
    for name in names | set(ACTION_ICONS.values()) | {DEFAULT_ICON}:
        assert (ICON_DIR / f"{name}.svg").is_file(), name


def test_translations_share_the_language_icon_and_unknown_keys_get_the_default():
    assert icon_name(Action("ai_translate:French", "", "", Kind.AI)) == "language"
    assert icon_name(Action("something_new", "", "", Kind.AI)) == DEFAULT_ICON


def test_an_action_with_a_known_icon_uses_it():
    assert icon_name(Action("custom:12345678", "", "", Kind.AI, "bulb")) == "bulb"
    assert icon_name(Action("ai_fix", "", "", Kind.AI, "not-an-icon")) == "sparkles"


def test_available_icons_are_the_action_icons_without_the_interface_ones():
    from grifo.core.actions import DEFAULT_CUSTOM_ICON, ICON_NAMES
    from grifo.ui.icon import available_icons

    icons = available_icons()
    assert icons == sorted(ICON_NAMES) and DEFAULT_CUSTOM_ICON in icons
    assert not set(icons) & UI_ICONS


def test_icons_are_licensed():
    assert "MIT License" in (ICON_DIR / "LICENSE").read_text(encoding="utf-8")


@pytest.mark.parametrize("ratio", [1.0, 2.0])
def test_icon_pixmap_draws_in_the_given_color(qapp, ratio):
    pixmap = icon_pixmap("search", "#FF0000", 18, ratio)
    assert pixmap.width() == round(18 * ratio) and pixmap.devicePixelRatio() == ratio
    image = pixmap.toImage()
    colors = {
        QColor(image.pixel(x, y)).name()
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).alpha() == 255
    }
    assert colors == {"#ff0000"}


def test_core_icon_names_match_the_icon_files():
    from grifo.core.actions import DEFAULT_CUSTOM_ICON, ICON_NAMES

    assert set(ICON_NAMES) == {p.stem for p in ICON_DIR.glob("*.svg")} - UI_ICONS
    assert DEFAULT_CUSTOM_ICON in ICON_NAMES


def test_star_icons_exist_and_only_the_filled_one_is_solid(qapp):
    def center_alpha(name):
        return icon_pixmap(name, "#FF0000", 24).toImage().pixelColor(12, 12).alpha()

    for name in (STAR, STAR_FILLED):
        assert (ICON_DIR / f"{name}.svg").is_file()
    assert center_alpha(STAR) == 0 and center_alpha(STAR_FILLED) == 255
