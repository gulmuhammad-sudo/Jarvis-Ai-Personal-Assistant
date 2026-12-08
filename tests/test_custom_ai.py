"""1.40.2: your own AIs on the AI Models page (name, address, key, model). The one answering is green; the one you switched to
last comes first in the lists. The keys go to a throw-away keys.dat here, never yours."""
import io
import json
import os
from types import SimpleNamespace

import pytest

from jarvis import audit, custom_ai, hud, keystore, providers, schedule, storage

KEY = "test-key-1234567890abcdef"


@pytest.fixture
def mine(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(audit, "file", lambda: tmp_path / "audit.log")
    monkeypatch.setattr(keystore, "default_file", lambda: tmp_path / "keys.dat")
    yield tmp_path
    for a in custom_ai.items():
        os.environ.pop(custom_ai.key_env(a["id"]), None)


def keys(tmp_path):
    return keystore.load(tmp_path / "keys.dat")


# ---------------- what it accepts ----------------
@pytest.mark.parametrize("url", ["https://api.openai.com/v1", "http://127.0.0.1:8799/v1", "http://localhost:11434/v1"])
def test_good_addresses(url):
    assert custom_ai.clean_url(url) == url


@pytest.mark.parametrize("url", ["", "http://api.example.com/v1", "ftp://x.com", "https://user:pw@x.com/v1", "https://x.com/v1?a=1",
                                 "https://x.com/v1#f", "https://x .com", "javascript:alert(1)", "https://" + "a" * 200])
def test_bad_addresses(url):
    with pytest.raises(custom_ai.CustomAIError):
        custom_ai.clean_url(url)


def test_names_keys_and_models(mine):
    assert custom_ai.clean_label("  Chat   GPT ") == "Chat GPT"
    for bad in ["", "x" * 31, "Gemini", "groq", "Automatic", "<b>", 'a"b']:
        with pytest.raises(custom_ai.CustomAIError):
            custom_ai.clean_label(bad)
    for bad in ["short", "has space in it 12345", "k" * 301, "key;rm -rf 123456"]:
        with pytest.raises(custom_ai.CustomAIError):
            custom_ai.clean_key(bad)
    assert custom_ai.clean_model("openai/gpt-4o-mini") == "openai/gpt-4o-mini"
    for bad in ["", "two words", "m" * 121, "a<b"]:
        with pytest.raises(custom_ai.CustomAIError):
            custom_ai.clean_model(bad)


# ---------------- add and remove ----------------
def test_add_keeps_the_key_encrypted_and_out_of_the_settings(mine):
    a = custom_ai.add("ChatGPT", "https://api.openai.com/v1", KEY, "gpt-4o-mini")
    assert a == {"id": "CHATGPT", "label": "ChatGPT", "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini", "vision": False}
    assert keys(mine)["CUSTOM_CHATGPT_API_KEY"] == KEY and os.environ["CUSTOM_CHATGPT_API_KEY"] == KEY
    assert KEY.encode() not in (mine / "keys.dat").read_bytes()                     # encrypted
    assert KEY not in (mine / "settings.json").read_text(encoding="utf-8")
    assert KEY not in (mine / "audit.log").read_text(encoding="utf-8") and "custom_ai_added" in (mine / "audit.log").read_text(encoding="utf-8")
    assert not (mine / ".env").exists()
    with pytest.raises(custom_ai.CustomAIError, match="already"):
        custom_ai.add("chatgpt", "https://api.openai.com/v1", KEY, "gpt-4o")      # same name twice


def test_remove_takes_the_key_too(mine):
    custom_ai.add("Mistral", "https://api.mistral.ai/v1", KEY, "mistral-small-latest")
    schedule.set_setting("ai_recent", ["Mistral", "Gemini"])
    assert custom_ai.remove("MISTRAL") is True
    assert custom_ai.items() == [] and "CUSTOM_MISTRAL_API_KEY" not in os.environ
    assert not keys(mine).get("CUSTOM_MISTRAL_API_KEY")
    assert schedule.get_setting("ai_recent") == ["Gemini"]
    assert custom_ai.remove("MISTRAL") is False


def test_at_most_eight(mine):
    for i in range(custom_ai.MAX):
        custom_ai.add(f"AI {i}", "https://api.example.com/v1", KEY, "m")
    with pytest.raises(custom_ai.CustomAIError, match="Up to 8"):
        custom_ai.add("One more", "https://api.example.com/v1", KEY, "m")


# ---------------- they take part like the built-in ones ----------------
def test_they_join_the_chain(mine, monkeypatch):
    monkeypatch.setenv("JARVIS_PROVIDERS", "gemini,groq")
    custom_ai.add("Grok", "https://api.x.ai/v1", KEY, "grok-3-mini", vision=True)
    t = providers.compatible()
    assert t["custom_GROK"] == ("Grok", "https://api.x.ai/v1", "CUSTOM_GROK_API_KEY", "", "grok-3-mini", True)
    assert "gemini" in t                                                             # the built-in ones stay
    names = providers.chain()
    assert names.index("custom_GROK") > names.index("groq")


def test_the_status_row_names_the_address_and_never_the_key(mine, monkeypatch):
    custom_ai.add("Grok", "https://api.x.ai/v1", KEY, "grok-3-mini")
    monkeypatch.setattr(providers, "chain", lambda: ["custom_GROK"])
    brain = SimpleNamespace(names=["Grok"], down={}, limited={}, current="Grok", backends=[])
    row, = providers.provider_status(brain)
    assert row == {"label": "Grok", "status": "active", "detail": "grok-3-mini · api.x.ai", "custom": "GROK"}
    assert KEY not in json.dumps(row)


def test_the_answering_one_first_then_the_last_chosen(mine):
    rows = [{"label": n, "status": "connected"} for n in ("Gemini", "Groq", "OpenRouter", "ChatGPT")]
    schedule.set_setting("ai_recent", ["Groq", "ChatGPT"])
    assert [r["label"] for r in providers.in_order(rows)] == ["Groq", "ChatGPT", "Gemini", "OpenRouter"]
    rows[2]["status"] = "active"
    assert [r["label"] for r in providers.in_order(rows)] == ["OpenRouter", "Groq", "ChatGPT", "Gemini"]


def test_use_remembers_the_last_chosen(mine):
    b = providers.MultiBrain.__new__(providers.MultiBrain)
    b.backends = [("Gemini", object()), ("Groq", object())]
    b.order, b.on_provider = ["Gemini", "Groq"], lambda label: None
    b.use("Groq")
    b.use("Gemini")
    b.use("Groq")
    assert schedule.get_setting("ai_recent") == ["Groq", "Gemini"]


# ---------------- asking the service which models the key can use ----------------
class _Fake:
    seen = {}

    def __init__(self, api_key, base_url, **kw):
        _Fake.seen = {"key": api_key, "url": base_url, **kw}
        self.models = self

    def list(self):
        return SimpleNamespace(data=[SimpleNamespace(id="fake-mini"), SimpleNamespace(id="fake-large"), SimpleNamespace(id="bad id<")])


def test_models_asks_the_service(monkeypatch):
    import openai
    monkeypatch.setattr(openai, "OpenAI", _Fake)
    assert custom_ai.models("http://127.0.0.1:8799/v1", KEY) == ["fake-large", "fake-mini"]
    assert _Fake.seen["key"] == KEY and _Fake.seen["max_retries"] == 0


def test_models_says_plainly_what_went_wrong(monkeypatch):
    import openai

    class AuthenticationError(Exception):
        pass

    class Refuses(_Fake):
        def list(self):
            raise AuthenticationError("401 ... " + KEY)
    monkeypatch.setattr(openai, "OpenAI", Refuses)
    with pytest.raises(custom_ai.CustomAIError) as e:
        custom_ai.models("https://api.openai.com/v1", KEY)
    assert str(e.value) == "The service didn't accept that key." and KEY not in str(e.value)


# ---------------- the page's route ----------------
@pytest.fixture
def hub(mine, monkeypatch):
    storage.close()
    monkeypatch.setattr(storage, "path", lambda: mine / "assistant.db")
    h = hud.Hub()
    monkeypatch.setattr(hud, "HUB", h)
    monkeypatch.setattr(h, "standby_wanted", lambda: False)
    rebuilt = []
    monkeypatch.setattr(h, "rebuild_brain", lambda: rebuilt.append(1))
    h.rebuilt = rebuilt
    yield h
    h.ringer.stop()
    storage.close()


def post(path, body):
    got = []
    h = hud.Handler.__new__(hud.Handler)
    h._json = lambda d, status=200: got.append((status, d))
    h._host_ok, h._token_ok = lambda: True, lambda v: True
    raw = json.dumps(body).encode()
    h.headers, h.rfile, h.path = {"X-Jarvis-Token": "t", "Content-Length": str(len(raw))}, io.BytesIO(raw), path
    h.do_POST()
    return got[0]


def test_the_route(hub):
    code, got = post("/api/custom_ai", {"action": "list"})
    assert code == 200 and [p["label"] for p in got["presets"]] == ["ChatGPT", "Claude", "Mistral", "Grok"] and got["items"] == []
    code, got = post("/api/custom_ai", {"action": "add", "label": "ChatGPT", "base_url": "https://api.openai.com/v1", "key": KEY, "model": "gpt-4o"})
    assert code == 200 and got["ai"]["id"] == "CHATGPT" and hub.rebuilt == [1]
    assert KEY not in json.dumps(got)
    code, got = post("/api/custom_ai", {"action": "add", "label": "X", "base_url": "http://evil.example/v1", "key": KEY, "model": "m"})
    assert code == 400 and "https://" in got["error"]
    assert post("/api/custom_ai", {"action": "remove", "id": "NOPE"})[0] == 404
    assert post("/api/custom_ai", {"action": "remove", "id": "CHATGPT"}) == (200, {"ok": True, "items": []})
    assert post("/api/custom_ai", {"action": "what"})[0] == 400
    assert "/api/custom_ai" not in hud.WHILE_LOCKED


def test_the_page_has_the_form_and_the_green():
    html = hud.HTML_FILE.read_text(encoding="utf-8")
    for bit in ['id="aiAdd"', "function aiAddLoad(", "data-rm-ai", "answering now", ".llm.on", 'type="password"']:
        assert bit in html, bit
