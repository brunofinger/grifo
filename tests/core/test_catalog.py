from grifo.core.actions import CustomAction, Kind, default_actions
from grifo.core.catalog import all_actions, known_keys

LANGS = ["English", "Spanish"]
C1 = CustomAction("custom:ab12cd34", "Bullets", "As a list", "Turn the text below into a list")
C2 = CustomAction("custom:00ff00ff", "Reply", "Polite reply", "Reply politely", icon="mood-smile")


def test_without_custom_actions_equals_the_defaults():
    assert all_actions(LANGS, []) == default_actions(LANGS)


def test_custom_actions_go_after_the_builtin_ai_ones_and_before_the_local_ones():
    keys = [a.key for a in all_actions(LANGS, [C1, C2])]
    defaults = [a.key for a in default_actions(LANGS)]
    at = defaults.index("uppercase")
    assert keys == defaults[:at] + [C1.id, C2.id] + defaults[at:]
    assert keys[at - 1] == "ai_explain"


def test_custom_actions_are_ai_actions_with_their_icon():
    actions = {a.key: a for a in all_actions(LANGS, [C1, C2])}
    assert actions[C1.id].kind == Kind.AI and actions[C1.id].icon == "sparkles"
    assert actions[C2.id].icon == "mood-smile"
    assert actions[C2.id].name == "Reply" and actions[C2.id].description == "Polite reply"


def test_known_keys():
    actions = all_actions(LANGS, [C1])
    assert known_keys(actions) == {a.key for a in actions}
    assert C1.id in known_keys(actions) and "ai_translate:English" in known_keys(actions)


def test_custom_actions_using_ask_carry_their_instruction():
    asks = CustomAction("custom:0000a5c0", "Rewrite", "", "Rewrite this {ask}")
    plain = CustomAction("custom:0000b0b0", "Plain", "", "Make it {clipboard}")
    actions = {a.key: a for a in all_actions([], [asks, plain])}
    assert actions[asks.id].ask_hint == "Rewrite this {ask}"
    assert actions[plain.id].ask_hint == ""
