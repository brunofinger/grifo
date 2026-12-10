import pytest

from grifo.adapters.ai.chatgpt import ChatGPTProvider
from grifo.adapters.ai.compatible import CompatibleProvider
from grifo.adapters.storage.config import Settings
from grifo.adapters.storage.vault import ChatGPTTokens, PlainCipher, SecretStore
from grifo.core.actions import ActionError, TextResult
from grifo.core.request import CallOptions, Request
from grifo.services.palette_service import CHATGPT_FOOTER, USAGE_URL, PaletteService
from tests.fakes import FakeDesktop


class FakeProvider:
    name = "Fake"

    def __init__(self):
        self.prompts = []
        self.options = []

    def check_ready(self):
        pass

    def complete(self, prompt, options=None):
        self.prompts.append(prompt)
        self.options.append(options)
        return "fixed text"

    def test_connection(self):
        return "Connection OK"


@pytest.fixture
def store(tmp_path):
    return SecretStore(tmp_path / "vault.bin", PlainCipher())


def service(store, settings=None, **kwargs):
    current = settings or Settings(languages=["English", "Spanish"])
    return PaletteService(lambda: current, store, **kwargs)


def test_usage_url():
    assert USAGE_URL == "https://chatgpt.com/settings/usage"


def test_actions_follow_the_current_settings(store):
    current = Settings(languages=["English"])
    svc = PaletteService(lambda: current, store)
    assert "Translate to English" in [a.name for a in svc.actions()]
    current = Settings(languages=["French", "German"])
    names = [a.name for a in svc.actions()]
    assert "Translate to French" in names and "Translate to all languages" in names


def test_run_uses_the_provider_from_the_factory(store):
    fake = FakeProvider()
    seen = []

    def factory(settings, st):
        seen.append((settings.languages, st))
        return fake

    svc = service(store, provider_factory=factory)
    assert svc.run(Request("ai_fix", "teh text")) == TextResult("fixed text")
    assert seen == [(["English", "Spanish"], store)]
    assert "teh text" in fake.prompts[0].user


def test_run_local_action(store):
    svc = service(store, provider_factory=lambda s, st: FakeProvider())
    assert svc.run(Request("uppercase", "hi")) == TextResult("HI")


def test_default_factory_builds_the_configured_provider(store):
    svc = service(store, Settings(ai_provider="compatible", ai_base_url="x", ai_model="m"))
    assert isinstance(
        svc._default_factory(Settings(ai_provider="compatible"), store), CompatibleProvider
    )
    assert isinstance(svc._default_factory(Settings(), store), ChatGPTProvider)
    with pytest.raises(ActionError, match="No text selected"):
        svc.run(Request("ai_fix", "  "))


def test_replace_uses_the_desktop(store):
    desktop = FakeDesktop(clipboard="old")
    svc = service(store, desktop=desktop)
    svc.replace("new", hide=lambda: None)
    assert any(c[0] == "send_paste" for c in desktop.calls) and desktop.clipboard == "old"


def test_replace_without_desktop(store):
    with pytest.raises(ActionError, match="only available on Windows"):
        service(store).replace("new", hide=lambda: None)


def test_footer_chatgpt_signed_in(store):
    store.set_chatgpt(ChatGPTTokens("oaiapp_1", "a", "r", "i", 1.0, "s"))
    assert service(store, Settings(ai_provider="chatgpt")).footer_text() == CHATGPT_FOOTER


def test_footer_chatgpt_signed_out(store):
    assert service(store, Settings(ai_provider="chatgpt")).footer_text() == ""


def test_footer_compatible(store):
    svc = service(store, Settings(ai_provider="compatible", ai_model="llama3"))
    assert svc.footer_text() == "AI: llama3"
    assert service(store, Settings(ai_provider="compatible", ai_model=" ")).footer_text() == ""


# --- favorites and custom actions -------------------------------------------------------


def test_favorites_come_from_the_settings(store):
    svc = service(store, Settings(favorites=["ai_fix", "uppercase"]))
    assert svc.favorites() == ["ai_fix", "uppercase"]


def test_toggle_favorite_adds_at_the_end_then_removes(store):
    import dataclasses

    holder = {"settings": Settings(favorites=["ai_fix"])}
    saved = []

    def save(favorites):
        saved.append(list(favorites))
        holder["settings"] = dataclasses.replace(holder["settings"], favorites=list(favorites))

    svc = PaletteService(lambda: holder["settings"], store, save_favorites=save)
    assert svc.toggle_favorite("ai_summarize") == ["ai_fix", "ai_summarize"]
    assert svc.toggle_favorite("ai_summarize") == ["ai_fix"]
    assert saved == [["ai_fix", "ai_summarize"], ["ai_fix"]]


def test_toggle_favorite_that_cannot_be_saved_changes_nothing(store, caplog):
    def broken(favorites):
        raise OSError("disk full")

    svc = service(store, Settings(favorites=["ai_fix"]), save_favorites=broken)
    assert svc.toggle_favorite("uppercase") == ["ai_fix"]
    assert "favorites" in caplog.text


def test_toggle_favorite_without_a_store_does_not_save(store):
    svc = service(store, Settings(favorites=[]))
    assert svc.toggle_favorite("uppercase") == []


def test_actions_include_custom_actions_and_run_them(store):
    from grifo.core.actions import CustomAction

    custom = CustomAction("custom:ab12cd34", "Bullets", "As a list", "Turn into a list")
    fake = FakeProvider()
    svc = service(
        store,
        Settings(languages=["English"], custom_actions=[custom]),
        provider_factory=lambda s, st: fake,
    )
    assert "custom:ab12cd34" in [a.key for a in svc.actions()]
    assert svc.run(Request("custom:ab12cd34", "hi")) == TextResult("fixed text")
    assert fake.prompts[0].user.startswith("Turn into a list")


# --- call options and clipboard (ask-faster T4) -----------------------------------------


def run_with(store, settings, key):
    fake = FakeProvider()
    svc = PaletteService(lambda: settings, store, provider_factory=lambda s, st: fake)
    svc.run(Request(key, "hi"))
    return fake.options


MODELS = {"ai_fix": {"chatgpt": "gpt-fast", "compatible": "llama3"}}


def test_run_passes_the_action_model_and_the_speed_effort(store):
    settings = Settings(speed="balanced", ai_provider="chatgpt", action_models=MODELS)
    assert run_with(store, settings, "ai_fix") == [CallOptions("gpt-fast", "medium")]


def test_action_without_override_uses_the_provider_model(store):
    settings = Settings(speed="balanced", ai_provider="chatgpt", action_models=MODELS)
    assert run_with(store, settings, "ai_improve") == [CallOptions(None, "medium")]


def test_override_for_the_other_provider_is_ignored(store):
    settings = Settings(ai_provider="chatgpt", action_models={"ai_fix": {"compatible": "llama3"}})
    assert run_with(store, settings, "ai_fix") == [CallOptions(None, "low")]


def test_compatible_provider_uses_its_own_override(store):
    settings = Settings(ai_provider="compatible", speed="thorough", action_models=MODELS)
    assert run_with(store, settings, "ai_fix") == [CallOptions("llama3", "high")]


def test_model_default_speed_sends_no_effort(store):
    assert run_with(store, Settings(speed="default"), "ai_fix") == [CallOptions(None, None)]


def test_new_settings_use_fast(store):
    assert run_with(store, Settings(), "ai_fix") == [CallOptions(None, "low")]


def test_translate_all_uses_its_own_override(store):
    settings = Settings(
        languages=["English", "Spanish"],
        action_models={"ai_translate_all": {"chatgpt": "gpt-mini"}, "ai_fix": {"chatgpt": "x"}},
    )
    assert run_with(store, settings, "ai_translate_all") == [CallOptions("gpt-mini", "low")] * 2


def test_run_passes_the_whole_request(store):
    from grifo.core.actions import ASK_KEY

    fake = FakeProvider()
    svc = PaletteService(lambda: Settings(), store, provider_factory=lambda s, st: fake)
    svc.run(Request(ASK_KEY, "msg", clipboard="Monday", typed="reply covering {clipboard}"))
    assert fake.prompts[0].user.startswith('reply covering Monday\n"""')


def test_clipboard_now_reads_the_desktop(store):
    svc = service(store, desktop=FakeDesktop(clipboard="notes"))
    assert svc.clipboard_now() == "notes"


def test_clipboard_now_without_text(store):
    assert service(store, desktop=FakeDesktop(clipboard=None)).clipboard_now() is None


def test_clipboard_now_without_desktop(store):
    assert service(store).clipboard_now() is None


def test_clipboard_now_when_reading_fails(store, caplog):
    desktop = FakeDesktop(clipboard="SECRET")
    desktop.get_clipboard = lambda: (_ for _ in ()).throw(OSError("busy"))
    assert service(store, desktop=desktop).clipboard_now() is None
    assert "OSError" in caplog.text and "SECRET" not in caplog.text
