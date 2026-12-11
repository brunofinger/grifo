import logging

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid

from grifo.ui.capture import screen_picker
from grifo.ui.capture.screen_picker import MIN_SIDE, ScreenPicker
from tests.screens import FakeScreen, drag, mouse

RIGHT = Qt.MouseButton.RightButton


class Outcome:
    def __init__(self):
        self.images, self.corners, self.cancels = [], [], 0

    def picked(self, image, corner):
        self.images.append(image)
        self.corners.append((corner.x(), corner.y()))

    def cancelled(self):
        self.cancels += 1


@pytest.fixture
def outcome():
    return Outcome()


@pytest.fixture
def start(qtbot, outcome):
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    pickers = []

    def _start(*screens):
        picker = ScreenPicker(outcome.picked, outcome.cancelled, screens or (FakeScreen(),))
        pickers.append(picker)
        picker.start()
        return picker

    yield _start
    for picker in pickers:
        picker.cancel()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def pixel(image, x, y):
    at = (y * image.width + x) * 4
    return tuple(image.rgba[at : at + 4])


def test_every_screen_is_grabbed_before_any_window_shows(start):
    screens = [FakeScreen(), FakeScreen(x=200)]
    picker = start(*screens)
    assert [s.windows_when_grabbed for s in screens] == [[], []]
    assert [w.geometry() for w in picker.windows] == [s.area for s in screens]
    for window in picker.windows:
        flags = window.windowFlags()
        assert window.isVisible() and flags & Qt.WindowType.WindowStaysOnTopHint
        assert flags & Qt.WindowType.FramelessWindowHint


@pytest.mark.parametrize(
    ("begin", "end"),
    [
        ((20, 30), (60, 50)),
        ((60, 50), (20, 30)),
        ((60, 30), (20, 50)),
        ((20, 50), (60, 30)),
    ],
)
@pytest.mark.parametrize("ratio", [1.0, 1.5])
def test_dragging_in_any_direction_gives_the_pixels_in_the_box(start, outcome, begin, end, ratio):
    drag(start(FakeScreen(ratio=ratio)).windows[0], begin, end)
    (image,) = outcome.images
    assert (image.width, image.height) == (40 * ratio, 20 * ratio)
    assert pixel(image, 0, 0) == (20 * ratio, 30 * ratio, 7, 255)
    last = pixel(image, image.width - 1, image.height - 1)
    assert last == (60 * ratio - 1, 50 * ratio - 1, 7, 255)
    assert outcome.corners == [(20, 30)] and outcome.cancels == 0


def test_a_box_on_a_second_screen_at_negative_coordinates(start, outcome):
    picker = start(FakeScreen(), FakeScreen(x=200, y=-60, width=120, height=250, ratio=1.5))
    drag(picker.windows[1], (10, 20), (50, 40))
    (image,) = outcome.images
    assert (image.width, image.height) == (60, 30) and pixel(image, 0, 0) == (15, 30, 7, 255)
    assert outcome.corners == [(210, -40)]


def test_a_box_dragged_past_the_edge_stops_there(start, outcome):
    drag(start().windows[0], (150, 100), (900, -50))
    (image,) = outcome.images
    assert (image.width, image.height) == (50, 100) and pixel(image, 0, 0) == (150, 0, 7, 255)


def test_a_box_between_pixels_takes_every_pixel_it_touches(start, outcome):
    drag(start(FakeScreen(ratio=1.5)).windows[0], (11, 11), (21, 21))
    (image,) = outcome.images  # 16.5 to 31.5
    assert (image.width, image.height) == (16, 16) and pixel(image, 0, 0) == (16, 16, 7, 255)


@pytest.mark.parametrize("end", [(20, 20), (20 + MIN_SIDE - 1, 80), (80, 20 + MIN_SIDE - 1)])
def test_a_click_or_a_tiny_box_cancels(start, outcome, end):
    picker = start()
    drag(picker.windows[0], (20, 20), end)
    assert outcome.cancels == 1 and outcome.images == [] and picker.windows == []


def test_the_smallest_box_is_picked(start, outcome):
    drag(start().windows[0], (20, 20), (20 + MIN_SIDE, 20 + MIN_SIDE))
    assert len(outcome.images) == 1 and outcome.cancels == 0


def test_esc_cancels_once_even_in_the_middle_of_a_drag(start, outcome, qtbot):
    window = start().windows[0]
    mouse(window, QEvent.Type.MouseButtonPress, (20, 20))
    mouse(window, QEvent.Type.MouseMove, (90, 90))
    qtbot.keyClick(window, Qt.Key.Key_A)
    assert outcome.cancels == 0
    qtbot.keyClick(window, Qt.Key.Key_Escape)
    mouse(window, QEvent.Type.MouseButtonRelease, (90, 90))
    assert outcome.cancels == 1 and outcome.images == []


def test_right_click_cancels_when_the_button_is_released(start, outcome):
    window = start().windows[0]
    mouse(window, QEvent.Type.MouseButtonPress, (20, 20), RIGHT)
    assert outcome.cancels == 0 and window.isVisible()  # or the program below gets the release
    mouse(window, QEvent.Type.MouseButtonRelease, (20, 20), RIGHT)
    assert outcome.cancels == 1 and outcome.images == []


def test_moving_or_releasing_without_a_drag_does_nothing(start, outcome):
    window = start().windows[0]
    mouse(window, QEvent.Type.MouseMove, (90, 90))
    mouse(window, QEvent.Type.MouseButtonRelease, (90, 90))
    assert window.box.isEmpty() and window.isVisible()
    assert outcome.cancels == 0 and outcome.images == []


def test_closing_a_window_cancels_the_whole_picker(start, outcome):
    picker = start(FakeScreen(), FakeScreen(x=200))
    windows = list(picker.windows)
    windows[0].close()
    assert outcome.cancels == 1 and not any(w.isVisible() for w in windows)


@pytest.mark.parametrize("pick", [True, False])
def test_the_windows_are_deleted_afterwards(start, outcome, pick):
    picker = start(FakeScreen(), FakeScreen(x=200))
    windows = list(picker.windows)
    drag(windows[1], (10, 10), (60, 60) if pick else (10, 10))
    if pick:
        assert all(w.isVisible() for w in windows)  # frozen while the text is read
        picker.close()
    assert (len(outcome.images), outcome.cancels) == ((1, 0) if pick else (0, 1))
    assert picker.windows == [] and not any(w.isVisible() for w in windows)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not any(isValid(w) for w in windows)


def test_only_one_box_is_taken(start, outcome):
    picker = start(FakeScreen(), FakeScreen(x=200))
    drag(picker.windows[0], (10, 10), (60, 60))
    for window in picker.windows:
        assert window.cursor().shape() == Qt.CursorShape.BusyCursor
        drag(window, (20, 20), (90, 90))
        drag(window, (20, 20), (20, 20))  # a click does not cancel the reading
    picker._finish(picker.windows[0])
    assert len(outcome.images) == 1 and outcome.cancels == 0


def test_esc_still_cancels_after_a_box(start, outcome, qtbot):
    picker = start()
    drag(picker.windows[0], (10, 10), (60, 60))
    qtbot.keyClick(picker.windows[0], Qt.Key.Key_Escape)
    assert len(outcome.images) == 1 and outcome.cancels == 1 and picker.windows == []


def test_the_focus_can_be_given_away_when_cancelling(qtbot):
    seen = []
    picker = ScreenPicker(
        lambda image, corner: None,
        lambda: seen.append(picker.windows[0].isVisible()),
        [FakeScreen()],
    )
    picker.start()
    picker.cancel()
    assert seen == [True]


def test_the_windows_close_even_if_the_callback_fails(qtbot):
    def broken():
        raise RuntimeError("boom")

    picker = ScreenPicker(lambda image, corner: None, broken, [FakeScreen()])
    picker.start()
    (window,) = picker.windows
    with pytest.raises(RuntimeError):
        picker.cancel()
    assert picker.windows == [] and not window.isVisible()


def test_a_screen_that_cannot_be_read_is_left_out(start, outcome):
    picker = start(FakeScreen(still=QPixmap(0, 0)), FakeScreen(x=200))
    assert [w.x() for w in picker.windows] == [200] and outcome.cancels == 0


def test_no_readable_screen_cancels(start, outcome, caplog):
    with caplog.at_level(logging.WARNING):
        picker = start(FakeScreen(still=QPixmap(0, 0)))
    assert outcome.cancels == 1 and picker.windows == []
    assert "No screen could be read" in caplog.text


def test_the_real_screens_are_the_default(qtbot, outcome, monkeypatch):
    class FakeGui:
        @staticmethod
        def screens():
            return [FakeScreen()]

    monkeypatch.setattr(screen_picker, "QGuiApplication", FakeGui)
    picker = ScreenPicker(outcome.picked, outcome.cancelled)
    picker.start()
    assert len(picker.windows) == 1
    picker.cancel()


def test_the_screen_is_dimmed_except_inside_the_box(start):
    window = start(FakeScreen(ratio=1.5)).windows[0]
    plain = window.grab().toImage()
    assert plain.pixelColor(100, 100).green() < 120  # the picture has 150 there
    mouse(window, QEvent.Type.MouseButtonPress, (60, 60))
    mouse(window, QEvent.Type.MouseMove, (140, 130))
    shown = window.grab().toImage()
    inside, outside = shown.pixelColor(100, 100), shown.pixelColor(20, 100)
    assert abs(inside.red() - 150) <= 2 and abs(inside.green() - 150) <= 2
    assert outside == plain.pixelColor(20, 100)


def test_a_picker_cancelled_before_it_starts_shows_nothing(qtbot, outcome):
    screen = FakeScreen()
    picker = ScreenPicker(outcome.picked, outcome.cancelled, [screen])
    picker.cancel()
    picker.start()
    assert outcome.cancels == 1 and picker.windows == [] and screen.windows_when_grabbed is None
