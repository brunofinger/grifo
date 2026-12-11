from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel

from grifo.core.actions import CustomAction
from grifo.ui.icon import available_icons
from grifo.ui.settings.action_dialog import (
    INSTRUCTION_PLACEHOLDER,
    LINK_HELP,
    LINK_PLACEHOLDER,
    ActionDialog,
    ActionFields,
    ask_for_action,
)


def make(qtbot, action=None):
    dialog = ActionDialog(action)
    qtbot.addWidget(dialog)
    return dialog


def test_new_action_starts_empty_with_sparkles_and_save_disabled(qtbot):
    d = make(qtbot)
    assert d.windowTitle() == "Grifo — New action"
    assert d.name.text() == d.description.text() == d.instructions.toPlainText() == ""
    assert d.instructions.placeholderText() == INSTRUCTION_PLACEHOLDER
    assert d.icon.currentData() == "sparkles"
    assert [d.icon.itemData(i) for i in range(d.icon.count())] == available_icons()
    assert not d.save_button.isEnabled()


def test_save_needs_a_name_and_an_instruction(qtbot):
    d = make(qtbot)
    d.name.setText("Bullets")
    assert not d.save_button.isEnabled()
    d.instructions.setPlainText("   ")
    assert not d.save_button.isEnabled()
    d.instructions.setPlainText("Turn the text into bullets")
    assert d.save_button.isEnabled()
    d.name.setText("  ")
    assert not d.save_button.isEnabled()


def test_editing_fills_the_fields_and_returns_them(qtbot):
    action = CustomAction("custom:12345678", "Bullets", "As a list", "Make bullets", "bulb")
    d = make(qtbot, action)
    assert d.windowTitle() == "Grifo — Edit action"
    assert d.icon.currentData() == "bulb" and d.save_button.isEnabled()
    d.name.setText("Bullet list")
    d.icon.setCurrentIndex(d.icon.findData("wand"))
    assert d.fields() == ActionFields("Bullet list", "As a list", "Make bullets", "wand")


def test_name_and_description_have_the_saved_limits(qtbot):
    d = make(qtbot)
    assert (d.name.maxLength(), d.description.maxLength()) == (60, 120)


def _answer(button_name):
    def press():
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, ActionDialog) and widget.isVisible():
                widget.name.setText("Bullets")
                widget.instructions.setPlainText("Make bullets")
                getattr(widget, button_name).click()

    QTimer.singleShot(0, press)


def test_ask_for_action_returns_the_fields_on_save(qtbot):
    _answer("save_button")
    assert ask_for_action(None, None) == ActionFields("Bullets", "", "Make bullets", "sparkles")


def test_ask_for_action_returns_none_on_cancel(qtbot):
    _answer("cancel_button")
    assert ask_for_action(None, None) is None


def test_the_dialog_explains_the_placeholders(qtbot):
    from PySide6.QtWidgets import QLabel

    dialog = make(qtbot)
    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert any("{clipboard}" in t and "{ask}" in t for t in texts)


def test_a_new_link_asks_for_a_link_instead_of_an_instruction(qtbot):
    d = ActionDialog(link=True)
    qtbot.addWidget(d)
    d.show()
    assert d.windowTitle() == "Grifo — New link" and d.icon.currentData() == "search"
    assert d.url.isVisible() and not d.instructions.isVisible()
    assert d.url.placeholderText() == LINK_PLACEHOLDER
    assert any(label.text() == LINK_HELP for label in d.findChildren(QLabel))
    d.name.setText("YouTube")
    assert not d.save_button.isEnabled()
    d.url.setText("https://y.com/?q={text}")
    assert d.save_button.isEnabled()
    assert d.fields() == ActionFields("YouTube", "", "", "search", "https://y.com/?q={text}")


def test_editing_a_link_opens_it_as_a_link(qtbot):
    link = CustomAction("custom:a", "Maps", "Map", "", "map-pin", "https://m.com/{text}")
    d = make(qtbot, link)
    assert d.windowTitle() == "Grifo — Edit link" and d.link
    assert d.url.text() == "https://m.com/{text}" and d.icon.currentData() == "map-pin"


def test_an_ai_action_gives_no_link(qtbot):
    d = make(qtbot, CustomAction("custom:a", "A", "", "Do it"))
    d.url.setText("https://ignored/{text}")
    assert not d.link and d.fields().url == "" and d.fields().instructions == "Do it"
