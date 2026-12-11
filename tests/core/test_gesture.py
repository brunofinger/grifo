import pytest

from grifo.core.gesture import (
    DOUBLE,
    DOWN,
    DRAG,
    KEYS,
    MODS_UP,
    OTHER,
    OTHER_KEY,
    SELECT_KEY,
    SHIFT,
    TRIPLE,
    UP,
    VK_A,
    VK_CONTROL,
    VK_LEFT,
    VK_LSHIFT,
    VK_RCONTROL,
    VK_SHIFT,
    Gesture,
    GestureTracker,
    MouseEvent,
    key_kind,
)

DBL = 500


def press(x=100, y=100, t=0, ibeam=True, shift=False):
    return MouseEvent(DOWN, x, y, t, ibeam, shift)


def release(x=100, y=100, t=50):
    return MouseEvent(UP, x, y, t)


def run(*events):
    tracker = GestureTracker(DBL)
    return [tracker.feed(e) for e in events]


def test_a_drag_on_text_gives_a_gesture_at_the_release_point():
    assert run(press(), release(x=120, y=104)) == [None, Gesture(120, 104, DRAG)]


def test_a_short_drag_is_a_plain_click():
    assert run(press(), release(x=103)) == [None, None]


def test_a_drag_that_starts_on_an_arrow_cursor_is_not_a_selection():
    assert run(press(ibeam=False), release(x=300)) == [None, None]


def test_a_single_click_is_not_a_selection():
    assert run(press(), release()) == [None, None]


def test_double_and_triple_clicks_on_text():
    events = run(
        press(t=0),
        release(t=50),
        press(t=150),
        release(t=200),
        press(x=102, t=300),
        release(x=102, t=350),
    )
    assert events[3] == Gesture(100, 100, DOUBLE)
    assert events[5] == Gesture(102, 100, TRIPLE)


def test_two_clicks_too_far_apart_in_time_or_place_are_two_single_clicks():
    assert run(press(t=0), release(), press(t=DBL + 1), release(t=DBL + 50))[3] is None
    assert run(press(t=0), release(), press(x=110, t=100), release(x=110, t=150))[3] is None


def test_a_double_click_on_an_arrow_cursor_is_not_a_selection():
    events = run(press(ibeam=False), release(), press(t=100, ibeam=False), release(t=150))
    assert events == [None] * 4


def test_shift_click_on_text_extends_a_selection():
    assert run(press(shift=True), release()) == [None, Gesture(100, 100, SHIFT)]


def test_another_button_or_the_wheel_cancels_the_press():
    assert run(press(), MouseEvent(OTHER, 0, 0, 10), release(x=200)) == [None, None, None]


def test_the_wheel_between_two_clicks_breaks_the_double_click():
    events = run(press(), release(), MouseEvent(OTHER, 0, 0, 60), press(t=100), release(t=150))
    assert events[4] is None


def test_a_release_without_a_press_is_ignored():
    assert run(release()) == [None]


# --- keyboard selections --------------------------------------------------------------

VK_HOME, VK_NEXT, VK_X, VK_LWIN = 0x24, 0x22, 0x58, 0x5B


@pytest.mark.parametrize(
    ("vk", "shift", "ctrl", "alt", "kind"),
    [
        (VK_LEFT, True, False, False, SELECT_KEY),  # Shift+Left
        (VK_LEFT, True, True, False, SELECT_KEY),  # Ctrl+Shift+Left: by word
        (VK_HOME, True, False, False, SELECT_KEY),
        (VK_NEXT, True, False, False, SELECT_KEY),  # Shift+Page Down
        (VK_A, False, True, False, SELECT_KEY),  # Ctrl+A
        (VK_LEFT, False, False, False, OTHER_KEY),  # moving, not selecting
        (VK_A, False, False, False, OTHER_KEY),  # typing
        (VK_A, True, True, False, OTHER_KEY),  # Ctrl+Shift+A is something else
        (VK_A, False, True, True, OTHER_KEY),  # AltGr+A types a character
        (VK_X, False, True, False, OTHER_KEY),
        (VK_SHIFT, True, False, False, None),  # modifiers alone say nothing
        (VK_LWIN, False, False, False, None),
    ],
)
def test_key_down_kinds(vk, shift, ctrl, alt, kind):
    assert key_kind(vk, True, shift, ctrl, alt) == kind


@pytest.mark.parametrize(
    ("vk", "shift", "ctrl", "kind"),
    [
        (VK_LSHIFT, True, False, MODS_UP),  # Shift released, nothing else held
        (VK_CONTROL, False, True, MODS_UP),  # after Ctrl+A
        (VK_LSHIFT, True, True, None),  # Ctrl still held
        (VK_RCONTROL, True, True, None),  # Shift still held
        (VK_LEFT, True, False, None),  # other keys going up say nothing
    ],
)
def test_key_up_kinds(vk, shift, ctrl, kind):
    assert key_kind(vk, False, shift, ctrl, False) == kind


def keys(*kinds):
    tracker = GestureTracker(DBL)
    return [tracker.feed_key(k) for k in kinds]


def test_selecting_with_keys_ends_when_the_modifiers_go_up():
    assert keys(SELECT_KEY, SELECT_KEY, MODS_UP) == [None, None, Gesture(None, None, KEYS)]


def test_releasing_shift_without_selecting_is_nothing():
    assert keys(MODS_UP) == [None]


def test_another_key_after_selecting_cancels_it():
    assert keys(SELECT_KEY, OTHER_KEY, MODS_UP) == [None, None, None]


def test_one_selection_gives_one_gesture():
    assert keys(SELECT_KEY, MODS_UP, MODS_UP)[2] is None


def test_later_clicks_of_a_multi_click_on_text_count_as_on_text():
    events = run(
        press(t=0),
        release(t=50),
        press(t=150, ibeam=False),
        release(t=200),
        press(t=300, ibeam=False),
        release(t=350),
    )
    assert events[3] == Gesture(100, 100, DOUBLE) and events[5] == Gesture(100, 100, TRIPLE)


def test_a_multi_click_that_starts_off_text_stays_off_text():
    events = run(press(ibeam=False), release(), press(t=100), release(t=150))
    assert events[3] == Gesture(100, 100, DOUBLE)  # only the second press was on text
