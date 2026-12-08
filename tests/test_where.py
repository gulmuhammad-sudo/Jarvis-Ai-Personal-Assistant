"""1.40.2: after the first setup, the Command Center asks where you are (a small card): this PC's own location, yes to the guess,
or a city you type. Nothing here goes online: the lookups are made up."""
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis import audit, hud, schedule, storage

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def place(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(schedule, "LOCATION_FILE", tmp_path / "location.json")
    monkeypatch.setattr(audit, "file", lambda: tmp_path / "audit.log")
    monkeypatch.setattr(schedule, "_loc_cache", None)
    monkeypatch.delenv("JARVIS_CITY", raising=False)
    asked = []

    def lookup(url, timeout=20, ua=None):
        asked.append(url)
        if "/reverse?" in url:
            return {"address": {"city": "Lahore", "country": "Pakistan"}}
        if "/search?" in url:
            return [{"lat": "24.86", "lon": "67.0", "display_name": "Karachi, Sindh, Pakistan"}]
        raise OSError("offline in tests")
    monkeypatch.setattr(schedule, "_get_json", lookup)
    monkeypatch.setattr(schedule, "_later", lambda key, fetch: None)
    return SimpleNamespace(dir=tmp_path, asked=asked)


def windows_says(monkeypatch, out):
    import subprocess
    seen = {}

    def run(cmd, **kw):
        seen.update(cmd=cmd, **kw)
        return SimpleNamespace(stdout=out, returncode=0)
    monkeypatch.setattr(subprocess, "run", run)
    return seen


# ---------------- this PC's own location ----------------
def test_this_pcs_location(place, monkeypatch):
    seen = windows_says(monkeypatch, "31.52040;74.35870\r\n")
    loc = schedule.place_from_pc()
    assert loc == {"city": "Lahore", "country": "Pakistan", "lat": 31.5204, "lon": 74.3587, "source": "pc"}
    assert json.loads((place.dir / "location.json").read_text(encoding="utf-8")) == loc
    assert seen["cmd"][0] == "powershell.exe" and seen["timeout"] == 25 and seen["creationflags"]   # no window comes up


def test_windows_says_no(place, monkeypatch):
    windows_says(monkeypatch, "DENIED\n")
    with pytest.raises(schedule.LocationError, match="Privacy & security"):
        schedule.place_from_pc()
    windows_says(monkeypatch, "UNKNOWN\n")
    with pytest.raises(schedule.LocationError, match="couldn't find"):
        schedule.place_from_pc()
    windows_says(monkeypatch, "123;456\n")
    with pytest.raises(schedule.LocationError, match="can't be right"):
        schedule.place_from_pc()
    assert not (place.dir / "location.json").exists() and place.asked == []


def test_no_city_name_still_keeps_the_place(place, monkeypatch):
    windows_says(monkeypatch, "33.6844;73.0479")
    monkeypatch.setattr(schedule, "_get_json", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    assert schedule.place_from_pc()["city"] == "33.68, 73.05"


def test_keep_location(place):
    assert schedule.keep_location({"city": " Punjab ", "country": "Pakistan", "lat": "31.123456", "lon": 74.1}, "saved") == \
        {"city": "Punjab", "country": "Pakistan", "lat": 31.1235, "lon": 74.1, "source": "saved"}
    with pytest.raises(ValueError):
        schedule.keep_location({}, "saved")


# ---------------- when it asks, and the page's route ----------------
@pytest.fixture
def hub(place, monkeypatch):
    storage.close()
    monkeypatch.setattr(storage, "path", lambda: place.dir / "assistant.db")
    h = hud.Hub()
    monkeypatch.setattr(hud, "HUB", h)
    monkeypatch.setattr(h, "standby_wanted", lambda: False)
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


def test_the_first_setup_asks_once(hub):
    assert hub.setup_info()["where"] is False
    hub.apply_setup({})
    assert hub.setup_info()["where"] is True
    assert post("/api/where", {"action": "later"}) == (200, {"ok": True})
    assert hub.setup_info()["where"] is False
    hub.apply_setup({})                                             # setup again later: it doesn't ask again by itself
    assert hub.setup_info()["where"] is False


def test_a_new_install_asks_an_update_does_not():
    src = (ROOT / "packaging" / "setup_app.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    block = src[src.index('if not self._existing and not c.get("keep_settings"):'):][:300]
    assert 'schedule.set_setting("where_ask", "due")' in block
    assert "/api/where" not in hud.WHILE_LOCKED


def test_yes_to_the_guess(hub, place, monkeypatch):
    schedule.set_setting("where_ask", "due")
    monkeypatch.setattr(schedule, "_loc_cache", {"city": "Punjab", "country": "Pakistan", "lat": 31.0, "lon": 74.0, "source": "auto"})
    code, got = post("/api/where", {"action": "ok"})
    assert code == 200 and got["loc"]["source"] == "saved" and got["loc"]["city"] == "Punjab"
    assert schedule.get_setting("where_ask") == "done" and "location_saved" in (place.dir / "audit.log").read_text(encoding="utf-8")


def test_a_typed_city(hub, place):
    code, got = post("/api/where", {"action": "city", "city": "karachi"})
    assert code == 200 and got["loc"]["city"] == "Karachi" and got["loc"]["lat"] == 24.86
    for bad in ["", "x", "y" * 81, "<script>", 'a"b']:
        assert post("/api/where", {"action": "city", "city": bad})[0] == 400, bad
    assert post("/api/where", {"action": "nope"})[0] == 400


def test_the_pc_button_says_plainly_when_windows_refuses(hub, monkeypatch):
    windows_says(monkeypatch, "DENIED")
    schedule.set_setting("where_ask", "due")
    code, got = post("/api/where", {"action": "pc"})
    assert code == 200 and "Location" in got["error"] and schedule.get_setting("where_ask") == "due"   # still asks


def test_the_page_has_the_card():
    html = hud.HTML_FILE.read_text(encoding="utf-8")
    for bit in ['id="whCard"', "function whMaybe(", "function whAsk(", "function whSend(", "Use this PC's location", "Not now",
                "setTimeout(whMaybe, 700)"]:
        assert bit in html, bit
