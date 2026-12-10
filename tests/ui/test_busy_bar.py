import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QCursor, QGuiApplication

from grifo.ui.palette import busy_bar
from grifo.ui.palette.busy_bar import (
    GAP,
    MARGIN,
    BusyBar,
    anchor_for,
    logical_point,
    place_above,
)

AREA = QRect(0, 0, 1920, 1040)


def test_place_above_sits_just_over_the_anchor():
    assert place_above(QPoint(500, 400), 48, 10, AREA) == QPoint(500 - MARGIN, 400 - GAP - 10)


def test_place_above_goes_below_at_the_top_and_stays_on_screen():
    top = place_above(QPoint(10, 5), 48, 10, AREA)
    assert top.y() > 5
    corner = place_above(QPoint(1915, 500), 48, 10, AREA)
    assert corner.x() == 1920 - 48


def test_logical_point_keeps_points_of_an_unscaled_screen(qapp):
    screen = QGuiApplication.primaryScreen().geometry()
    inside = screen.center()
    assert logical_point(inside.x(), inside.y()) == inside
    assert logical_point(-99999, -99999) == QPoint(-99999, -99999)  # on no screen


class _Screen:
    def __init__(self, area, ratio):
        self._area, self._ratio = area, ratio

    def geometry(self):
        return self._area

    def devicePixelRatio(self):  # noqa: N802 (Qt name)
        return self._ratio


def test_logical_point_scales_inside_a_high_dpi_screen(monkeypatch):
    # A 150% screen to the right of a 100% one: Qt keeps its corner at x=1920 and
    # shrinks what is inside, so physical (1920 + 300, 600) is logical (1920 + 200, 400).
    screens = [_Screen(QRect(0, 0, 1920, 1080), 1.0), _Screen(QRect(1920, 0, 1707, 960), 1.5)]
    monkeypatch.setattr(busy_bar, "QGuiApplication", type("G", (), {"screens": lambda: screens}))
    assert logical_point(2220, 600) == QPoint(2120, 400)


def test_anchor_for_uses_the_caret_else_the_mouse_pointer(qapp):
    assert anchor_for((40, 50)) == QPoint(40, 50)
    assert anchor_for(None) == QCursor.pos()


def test_bar_never_takes_the_focus_and_animates_while_shown(qtbot):
    bar = BusyBar()  # not given to qtbot: `stop` deletes it
    bar.show_at(QPoint(400, 400))
    assert bar.isVisible() and not bar.isActiveWindow()
    assert bar.animation.state() == bar.animation.State.Running
    bar._step(0.0)
    assert bar.segment() == (0.0, 0.0)  # still outside the left end
    bar._step(0.5)
    start, end = bar.segment()
    assert 0 < start < end < 1
    bar.repaint()
    bar._step(1.0)
    assert bar.segment() == pytest.approx((1.0, 1.0))  # gone past the right end
    bar.repaint()
    bar.stop()
    assert not bar.isVisible()
