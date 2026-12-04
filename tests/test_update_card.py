"""1.40.1: a new version shows a card in the corner; Update now downloads it, checks it, and installs it without Setup's
questions, then the app opens again. Install by itself does that at a quiet moment. A fake GitHub and a fake Setup only:
nothing is downloaded or installed for real."""
import threading
import types
from datetime import datetime
from pathlib import Path

import pytest

from jarvis import config, hud, schedule, updates
from test_updates_parts import NEW, gh  # noqa: F401  (the fake GitHub)

ROOT = Path(__file__).resolve().parent.parent
HTML = hud.HTML_FILE.read_text(encoding="utf-8").replace("\r\n", "\n")
SETUP_HTML = (ROOT / "packaging" / "setup.html").read_text(encoding="utf-8").replace("\r\n", "\n")


def join():
    for _ in range(3):                         # (looking can start a download in a thread of its own)
        for t in [t for t in threading.enumerate() if t.name in ("updates", "update", "update-now")]:
            t.join(10)


def test_the_choices(gh):  # noqa: F811
    assert updates.mode() == "ask" and updates.auto()
    schedule.set_setting("updates", {"auto": False})                                    # an older copy's "off" switch
    assert updates.mode() == "ask"                                                      # everyone is now told of a new version
    for m in ("auto", "off", "ask"):
        updates.set_mode(m)
        assert updates.mode() == m
    with pytest.raises(updates.UpdateError):
        updates.set_mode("sometimes")
    updates.set_auto(False)
    assert updates.mode() == "off" and not updates.auto()


def test_the_card_comes_once_a_new_version_is_found(gh, monkeypatch):  # noqa: F811
    seen = []
    updates.listen(seen.append)
    try:
        assert updates.card() is None
        monkeypatch.setattr(config, "FROZEN", True)
        updates.tick(datetime.now(), lambda *a: None)
        join()
        assert [c["version"] for c in seen] == [NEW] and set(seen[0]) == {"version", "date", "size", "notes"}
        assert updates.card()["version"] == NEW
        updates.later(NEW)
        assert updates.card() is None                                                   # Later: not again today
        s = schedule.get_setting("updates")
        s["later"]["until"] = "2000-01-01T00:00:00"
        schedule.set_setting("updates", s)
        assert updates.card()["version"] == NEW                                         # the next day it comes back
        updates.set_mode("off")
        assert updates.card() is None
    finally:
        updates.listen(lambda c: None)


def test_update_now_downloads_checks_and_installs_quietly(gh, monkeypatch):  # noqa: F811
    updates.check()
    with pytest.raises(updates.UpdateError, match="source code"):
        updates.update_now(NEW)
    monkeypatch.setattr(config, "FROZEN", True)
    ran, asked = [], []
    updates.update_now(NEW, run=ran.append, ready=lambda: asked.append(1))
    join()
    s = updates.status()
    assert ran == [updates._file(NEW)] and asked == [1] and s["step"] == "restarting" and not s["error"] and not s["busy"]
    assert updates.verified(NEW) == ran[0]                                              # the checked file, nothing else
    from jarvis import backup
    assert any(b["why"] == f"before installing {NEW}" for b in backup.listing() if b["point"])


def test_update_now_stops_if_a_call_starts_meanwhile(gh, monkeypatch):  # noqa: F811
    updates.check()
    monkeypatch.setattr(config, "FROZEN", True)

    def busy():
        raise ValueError("End the Live call first.")
    updates.update_now(NEW, run=lambda p: pytest.fail("ran"), ready=busy)
    join()
    assert updates.status()["error"] == "End the Live call first."


def test_a_bad_download_is_never_installed(gh, monkeypatch):  # noqa: F811
    updates.check()
    monkeypatch.setattr(config, "FROZEN", True)
    gh.files[NEW] = b"MZ something else"                                                # not the file GitHub lists
    updates.update_now(NEW, run=lambda p: pytest.fail("ran"))
    join()
    assert any(w in updates.status()["error"] for w in ("thrown away", "isn't used"))


def test_only_newer_and_one_at_a_time(gh, monkeypatch):  # noqa: F811
    updates.check()
    monkeypatch.setattr(config, "FROZEN", True)
    with pytest.raises(updates.UpdateError):
        updates.update_now("0.0.1")
    updates._STATE["busy"] = "Downloading"
    try:
        with pytest.raises(updates.UpdateError, match="busy"):
            updates.update_now(NEW)
    finally:
        updates._STATE["busy"] = ""


def test_quiet_setup_opens_the_app_again(monkeypatch):
    seen = []
    monkeypatch.setattr(updates.os, "environ", {"PATH": "x"})
    import subprocess
    monkeypatch.setattr(subprocess, "Popen", lambda args, **k: seen.append((args, k["env"])))
    updates._run(Path("Setup.exe"), True)
    updates._run(Path("Setup.exe"))
    assert seen[0][0] == ["Setup.exe", "--silent", "--open"] and seen[1][0] == ["Setup.exe"]
    assert seen[0][1]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_setup_silent_open(monkeypatch, tmp_path):
    import setup_app
    done, opened = [], []

    class FakeApi:
        _existing = {"dir": str(tmp_path / "app")}

        def _install(self, c):
            done.append(c)
    monkeypatch.setattr(setup_app, "Api", FakeApi)
    monkeypatch.setattr(setup_app, "TEST", False)
    monkeypatch.setattr(setup_app.subprocess, "Popen", lambda args, **k: opened.append((args, k)))
    monkeypatch.setenv("JARVIS_DATA_DIR", "somewhere")
    assert setup_app.silent(setup_app.DEFAULT_DIR, then_open=True) == 0
    assert done[0]["keep_settings"] is True and opened[0][0] == [str(tmp_path / "app" / setup_app.install.EXE_NAME)]
    assert "JARVIS_DATA_DIR" not in opened[0][1]["env"]
    opened.clear()
    assert setup_app.silent(setup_app.DEFAULT_DIR) == 0 and opened == []              # plain --silent doesn't open it


def test_install_by_itself_waits_for_a_quiet_moment(gh, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "FROZEN", True)
    updates.set_mode("auto")
    updates.tick(datetime.now(), lambda *a: None)
    join()
    assert updates.verified(NEW) and updates.install_due() == NEW                      # downloaded and checked by itself
    started, told = [], []
    monkeypatch.setattr(updates, "update_now", lambda v, **k: started.append(v))
    h = hud.Hub.__new__(hud.Hub)
    h.state, h.live, h.recording, h.pending = "idle", None, None, {}
    h.meeting_on, h.screen, h.notify = (lambda: False), types.SimpleNamespace(state=lambda: None), (lambda m, k: told.append(m))
    h._last_busy = datetime.now().timestamp()
    hud.Hub._update_when_quiet(h)
    assert started == []                                                               # used a moment ago: it waits
    h._last_busy = 0
    h.state = "thinking"
    hud.Hub._update_when_quiet(h)
    assert started == []
    h.state = "idle"
    hud.Hub._update_when_quiet(h)
    assert started == [NEW] and "opens again" in told[0]
    updates.set_mode("ask")
    assert updates.install_due() is None                                               # Ask me never installs by itself


def test_the_page_has_the_card_and_the_choice():
    for part in ('id="upCard"', 'case "update_ready": upCardShow(ev)', "setTimeout(upCardCheck, 3000)", "Update now", "Later",
                 'data-upm="ask"', 'data-upm="auto"', 'data-upm="off"', "function upWhatsNew(notes)"):
        assert part in HTML, part
    css = HTML[HTML.index(".upcard {"):HTML.index("\n", HTML.index(".upcard {"))]
    assert "left: 18px" in css and "bottom: 84px" in css                                # a corner, not the middle
    card = HTML[HTML.index("function upCardShow("):HTML.index("function upWhatsNew(")]
    assert '"now"' in card and '"later"' in card


def test_setup_ticks_local_ai_only_for_a_new_install():
    load = SETUP_HTML[SETUP_HTML.index("const P = info.local;"):SETUP_HTML.index("show();", SETUP_HTML.index("const P = info.local;"))]
    assert 'else if (info.existing) {' in load and '$("localAi").checked = false;' in load
