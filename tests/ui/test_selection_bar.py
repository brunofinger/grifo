from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QGuiApplication
from PySide6.QtWidgets import QApplication

from grifo.core.actions import ASK_KEY, COPY_KEY, Action, Kind
from grifo.core.bar import BarItem
from grifo.ui.bar.selection_bar import HIDE_MS, MORE_NAME, SelectionBar, _icon_for
from grifo.ui.icon import ASK, COPY, RECOGNIZED_ICONS

FIX = Action("ai_fix", "Fix text", "", Kind.AI)
ITEMS = [BarItem("ai_fix", "Fix text", FIX), BarItem(ASK_KEY, "Ask AI"), BarItem(COPY_KEY, "Copy")]


def _bar(qtbot, items=ITEMS, at=None):
    bar = SelectionBar()
    qtbot.addWidget(bar)
    bar.show_items(items, at or QPoint(300, 300))
    return bar


def test_icons_for_each_kind_of_item():
    assert _icon_for(ITEMS[0]) == "sparkles"
    assert _icon_for(ITEMS[1]) == ASK
    assert _icon_for(ITEMS[2]) == COPY


def test_it_shows_the_items_and_more_without_taking_the_focus(qtbot):
    bar = _bar(qtbot)
    assert [b.toolTip() for b in bar.buttons] == ["Fix text", "Ask AI", "Copy", MORE_NAME]
    assert bar.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert bar.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert all(b.focusPolicy() == Qt.FocusPolicy.NoFocus for b in bar.buttons)
    assert bar.geometry().bottom() < 300 and bar.hide_timer.interval() == HIDE_MS


def test_showing_again_replaces_the_buttons(qtbot):
    bar = _bar(qtbot)
    bar.show_items(ITEMS[:1], QPoint(300, 300))
    assert [b.toolTip() for b in bar.buttons] == ["Fix text", MORE_NAME]


def test_at_the_top_of_the_screen_it_goes_below(qtbot):
    top = QGuiApplication.primaryScreen().availableGeometry().top()
    bar = _bar(qtbot, at=QPoint(300, top + 2))
    assert bar.geometry().top() > top + 2


def test_a_click_hides_it_and_says_which(qtbot):
    bar = _bar(qtbot)
    with qtbot.waitSignal(bar.picked) as picked:
        bar.buttons[1].click()
    assert picked.args == [ASK_KEY] and not bar.isVisible()
    bar.show_items(ITEMS, QPoint(300, 300))
    with qtbot.waitSignal(bar.more):
        bar.buttons[-1].click()
    assert not bar.isVisible()


def test_contains_only_while_shown(qtbot):
    bar = _bar(qtbot)
    center = bar.geometry().center()
    assert bar.contains(center) and not bar.contains(QPoint(0, 0))
    bar.dismiss()
    assert not bar.contains(center)


def test_the_mouse_over_it_keeps_it(qtbot):
    bar = _bar(qtbot)
    point = QPointF(5, 5)
    QApplication.sendEvent(bar, QEnterEvent(point, point, point))
    assert not bar.hide_timer.isActive()
    QApplication.sendEvent(bar, QEvent(QEvent.Type.Leave))
    assert bar.hide_timer.isActive()
    bar.dismiss()
    QApplication.sendEvent(bar, QEvent(QEvent.Type.Leave))  # hidden: no countdown
    assert not bar.hide_timer.isActive()


def test_bug_bar_names_show_on_hover_though_the_bar_is_never_active(qtbot):
    # Qt shows tooltips only in the active window; the bar never becomes active.
    bar = _bar(qtbot)
    assert not bar.isActiveWindow()
    assert bar.testAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
    assert [b.toolTip() for b in bar.buttons][:3] == ["Fix text", "Ask AI", "Copy"]


def test_a_recognized_item_shows_its_icon_and_text(qtbot):
    from PySide6.QtCore import Qt as _Qt

    found = BarItem("copy_value", "Copy 24", kind="math", text="= 24")
    bar = _bar(qtbot, [found, *ITEMS])
    first = bar.buttons[0]
    assert first.toolTip() == "Copy 24" and first.text() == "= 24"
    assert first.toolButtonStyle() == _Qt.ToolButtonStyle.ToolButtonTextBesideIcon
    assert _icon_for(found) == RECOGNIZED_ICONS["math"]
    assert bar.buttons[1].toolButtonStyle() == _Qt.ToolButtonStyle.ToolButtonIconOnly


def test_every_kind_of_recognized_text_has_an_icon():
    from grifo.core.recognize import COLOR, DURATION, EMAIL, JSON, LINK, MATH, PATH, UNIT

    assert set(RECOGNIZED_ICONS) == {LINK, EMAIL, MATH, DURATION, UNIT, JSON, COLOR, PATH}
