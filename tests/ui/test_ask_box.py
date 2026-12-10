import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from grifo.ui.palette.ask_box import WIDTH, AskBox

ANCHOR = QPoint(300, 300)


@pytest.fixture
def answers():
    return []


@pytest.fixture
def box(qtbot, answers):
    b = AskBox("Rewrite", answers.append)
    qtbot.addWidget(b)
    b.show_at(ANCHOR)
    return b


def test_the_box_is_small_on_top_and_above_the_anchor(box):
    flags = box.windowFlags()
    assert flags & Qt.WindowType.FramelessWindowHint
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert box.width() == WIDTH and box.height() < 80
    assert box.geometry().bottom() < ANCHOR.y()
    assert box.field.placeholderText() == "Rewrite"
    assert box.focusWidget() is box.field


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_sends_the_trimmed_answer_and_closes(box, qtbot, answers, key):
    qtbot.keyClicks(box.field, " shorter ")
    qtbot.keyClick(box.field, key)
    assert answers == ["shorter"] and not box.isVisible()


def test_a_blank_answer_does_nothing(box, qtbot, answers):
    qtbot.keyClicks(box.field, "  ")
    qtbot.keyClick(box.field, Qt.Key.Key_Return)
    assert answers == [] and box.isVisible()


def test_the_answer_is_sent_once(box, answers):
    box.field.setText("shorter")
    box._send()
    box._send()
    assert answers == ["shorter"]


def test_esc_closes_without_an_answer(box, qtbot, answers):
    qtbot.keyClicks(box.field, "shorter")
    qtbot.keyClick(box.field, Qt.Key.Key_Escape)
    assert answers == [] and not box.isVisible()


def test_other_keys_do_not_close(box, qtbot):
    qtbot.keyClick(box, Qt.Key.Key_F5)
    assert box.isVisible()


def test_losing_the_focus_closes_without_an_answer(box, answers):
    box.field.setText("shorter")
    QApplication.sendEvent(box, QEvent(QEvent.Type.WindowDeactivate))
    assert answers == [] and not box.isVisible()


def test_the_box_is_still_open_while_the_answer_is_handed_over(qtbot):
    # Windows only lets Grifo choose the next focused window while Grifo has the focus.
    seen = []

    def answered(answer):
        QApplication.sendEvent(box, QEvent(QEvent.Type.WindowDeactivate))
        seen.append(box.isVisible())

    box = AskBox("Rewrite", answered)
    qtbot.addWidget(box)
    box.show_at(ANCHOR)
    box.field.setText("shorter")
    box._send()
    assert seen == [True] and not box.isVisible()


def test_the_box_stays_on_screen_at_every_edge(box):
    area = QGuiApplication.primaryScreen().availableGeometry()
    middle = area.center()
    for anchor in (
        QPoint(area.left(), middle.y()),
        QPoint(area.right(), middle.y()),
        QPoint(middle.x(), area.top()),
        QPoint(middle.x(), area.bottom()),
        area.topLeft(),
        area.bottomRight(),
    ):
        box.show_at(anchor)
        assert area.contains(box.geometry()), anchor
