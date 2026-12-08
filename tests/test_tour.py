"""1.40.2: after the welcome setup of a new install, the app shows a short tour of the Command Center once: one thing lit at a
time, with a small card saying what it is and what it shows. Settings › Quick tour shows it again."""
import io
import json
import re
from pathlib import Path

import pytest

from jarvis import audit, hud, schedule, storage

ROOT = Path(__file__).resolve().parent.parent
HTML = hud.HTML_FILE.read_text(encoding="utf-8").replace("\r\n", "\n")
TOUR = HTML[HTML.index("const TOUR = ["):HTML.index("];", HTML.index("const TOUR = ["))]


@pytest.fixture
def hub(tmp_path, monkeypatch):
    storage.close()
    monkeypatch.setattr(storage, "path", lambda: tmp_path / "assistant.db")
    monkeypatch.setattr(schedule, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(audit, "file", lambda: tmp_path / "audit.log")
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


# ---------------- when it comes ----------------
def test_the_first_setup_brings_the_tour_once(hub):
    assert hub.setup_info()["tour"] is False                       # nothing set: no tour (an updated app keeps quiet)
    hub.apply_setup({})                                             # the welcome setup, finished or skipped
    assert schedule.get_setting("tour") == "due" and hub.setup_info()["tour"] is True
    assert post("/api/tour", {}) == (200, {"ok": True})            # seen or skipped
    assert schedule.get_setting("tour") == "done" and hub.setup_info()["tour"] is False
    hub.apply_setup({})                                             # setup again later (Settings › Run setup): no tour by itself
    assert schedule.get_setting("tour") == "done"


def test_a_new_install_brings_the_tour_an_update_does_not():
    src = (ROOT / "packaging" / "setup_app.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert 'if not self._existing and not c.get("keep_settings"):\n                schedule.set_setting("tour", "due")' in src   # a quiet update: no tour
    assert "/api/tour" not in hud.WHILE_LOCKED                     # a locked app shows nothing


def test_the_page_starts_it_after_the_setup():
    assert "if (!lkS.locked) openSetup().then(tourMaybe);" in HTML
    skip = HTML[HTML.index('$("sSkip").onclick'):HTML.index("};", HTML.index('$("sSkip").onclick'))]
    assert "tourMaybe();" in skip                                   # skipping the setup still shows where things are
    maybe = HTML[HTML.index("async function tourMaybe("):HTML.index("$(\"tNext\").onclick")]
    assert "s.done && s.tour" in maybe and "tourStart(true)" in maybe
    start = HTML[HTML.index("function tourStart("):HTML.index("function tourEnd(")]
    assert '$("setup").classList.contains("open") || lkS.locked' in start and 'go("dash")' in start
    end = HTML[HTML.index("function tourEnd("):HTML.index("async function tourMaybe(")]
    assert 'post("/api/tour", {})' in end and "applyDetails(false)" in end    # back to just the face if it started that way


# ---------------- what it shows ----------------
def test_every_step_points_at_something_on_the_page():
    steps = re.findall(r"\{ (?:sel: \[(.*?)\], )?(?:any: true, |face: true, )?t: ", TOUR)
    assert len(steps) >= 15
    for sel in [s for s in steps if s]:
        for q in re.findall(r'"([^"]+)"|\'([^\']+)\'|dashCard\("(\w+)"\)', sel):
            q = next(x for x in q if x)
            if re.fullmatch(r"\w+", q):                             # dashCard("feed"): a card around that id
                assert f'id="{q}"' in HTML, q
                continue
            for part in re.findall(r"[#.][\w-]+", q):
                assert (f'id="{part[1:]}"' if part[0] == "#" else part[1:]) in HTML, (q, part)


def test_it_names_the_parts_of_the_command_center():
    for title in ("This is me", "Your controls", "Talk", "Type to me", "Core status", "Activity", "Agents", "Timeline", "Shortcuts",
                  "System", "Memory", "Models", "Every section", "Status", "Stop and lock", "Settings and more", "That's it!"):
        assert f't: "{title}"' in TOUR or f"t: `{title}`" in TOUR or f't: "{title}"'.replace('"', "`") in TOUR, title
    assert "Settings › Quick tour" in TOUR


def test_the_card_and_its_buttons():
    for part in ('id="tour" role="dialog" aria-modal="true"', 'id="tHole"', 'id="tPop"', 'id="tCount"', 'id="tSkip">Skip the tour',
                 'id="tBack">Back', 'id="tNext">Next', 'id="tourAgain"', "Take the tour", "<b>Quick tour</b>"):
        assert part in HTML, part
    keys = HTML[HTML.index('document.addEventListener("keydown", e => {\n  if (!tour.on) return;'):]
    keys = keys[:keys.index("}, true);")]
    assert "Escape" in keys and "ArrowRight" in keys and "ArrowLeft" in keys and "stopImmediatePropagation" in keys   # Esc ends the tour, not your task
    css = HTML[HTML.index("#tour {"):HTML.index("/* a new version: a card in the bottom-left corner */")]
    assert "z-index: 95" in css and "prefers-reduced-motion" in css and "var(--solid" in css
    assert "body.touring .plancard { visibility: hidden; }" in css


def test_the_steps_are_worked_out_before_it_starts():
    plan = HTML[HTML.index("function tourPlan("):HTML.index("function tourPlace(")]
    assert 'classList.remove("focus")' in plan and 'classList.toggle("focus", f)' in plan    # the panels around the face are counted
    show = HTML[HTML.index("function tourShow("):HTML.index("function tourStart(")]
    assert "tour.plan.length" in show and "tourEnd()" in show and "applyDetails(true)" in show


# ---------------- 1.40.2: the memory graph on the Command Center moves ----------------
def test_the_memory_graph_is_alive_but_light():
    loop = HTML[HTML.index("function constelLoop("):HTML.index('$("constel").onclick')]
    assert "document.hidden" in loop and 'classList.contains("focus")' in loop and "> 32" in loop   # rests when unseen; ~30 fps
    assert "!mgCalm()" in HTML[HTML.index("function drawConstel("):HTML.index("function constelLoop(")]   # still when you ask for less motion
    assert '$("constel").onclick = () => go("memory");' in HTML
    frame = HTML[HTML.index("function constelFrame("):HTML.index("function drawConstel(")]
    assert "under" in frame                                                       # keeps clear of the "View memory" link
