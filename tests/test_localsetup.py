"""Free AI on this PC, set up for you (1.31.14): the PC check, the model that fits, Ollama's installer checked
twice and signed, run without windows, the whole flow and the one question. Fakes only: nothing is downloaded or
installed for real and no real Ollama is asked."""
import hashlib
import http.client
import json
import threading
import time
from pathlib import Path

import pytest

from jarvis import hud, local_ai, localsetup, netlog, schedule, updates

ROOT = Path(__file__).resolve().parent.parent
HTML = hud.HTML_FILE.read_text(encoding="utf-8").replace("\r\n", "\n")
SETUP_HTML = (ROOT / "packaging" / "setup.html").read_text(encoding="utf-8").replace("\r\n", "\n")


def a_pc(**k):
    return {"ram_gb": 11.8, "cores": 8, "cpu": "Some CPU", "gpu": "AMD Radeon(TM) Graphics", "vram_gb": 0.0, "own_gpu": False,
            "free_gb": 120.0, "install_free_gb": 120.0, "same_drive": True, **k}


# ---------------- the model that fits ----------------
@pytest.mark.parametrize("pc, model", [
    (a_pc(ram_gb=31.7, vram_gb=16.0, own_gpu=True, gpu="NVIDIA GeForce RTX 4080"), "qwen2.5:14b"),
    (a_pc(ram_gb=15.8), "qwen2.5:7b"),
    (a_pc(ram_gb=7.8, vram_gb=8.0, own_gpu=True, gpu="NVIDIA GeForce RTX 3060"), "qwen2.5:7b"),
    (a_pc(), "qwen2.5:3b"),                                  # 16 GB with 4 GB taken by the graphics: the owner's kind of laptop
    (a_pc(ram_gb=7.4), "qwen2.5:3b"),
    (a_pc(ram_gb=3.8), "qwen2.5:1.5b"),
    (a_pc(ram_gb=7.6, cores=2), "qwen2.5:1.5b"),             # two cores, no graphics card: one size smaller
])
def test_each_pc_gets_the_model_it_runs_well(pc, model):
    c = localsetup.choose(pc)
    assert c["model"] == model and c["size_gb"] == dict(localsetup.TIERS)[model] and c["why"]


def test_every_model_offered_can_use_tools():
    assert all(name.startswith("qwen2.5:") for name, _ in localsetup.TIERS)    # every Qwen 2.5 size talks and uses tools


def test_short_space_means_a_smaller_model_or_none():
    c = localsetup.choose(a_pc(ram_gb=31.0, free_gb=14.0, install_free_gb=14.0))       # 8 for Ollama, then 6 left
    assert c["model"] == "qwen2.5:3b" and "free space" in c["why"]
    assert localsetup.choose(a_pc(ram_gb=31.0, free_gb=14.0, install_free_gb=14.0), ollama_there=True)["model"] == "qwen2.5:7b"
    assert localsetup.choose(a_pc(free_gb=2.5, install_free_gb=50, same_drive=False))["model"] is None
    none = localsetup.choose(a_pc(free_gb=9.0, install_free_gb=9.0))
    assert none["model"] is None and "Ollama needs" in none["why"]


def test_only_a_separate_card_counts_as_graphics_memory():
    for name in ("NVIDIA GeForce RTX 3060", "AMD Radeon RX 7600", "NVIDIA RTX A2000", "AMD Radeon Pro W6600"):
        assert localsetup._DISCRETE.search(name), name
    for name in ("AMD Radeon(TM) Graphics", "Intel(R) Iris(R) Xe Graphics", "Intel(R) UHD Graphics 620", "Microsoft Basic Display Adapter"):
        assert not localsetup._DISCRETE.search(name), name


def test_the_pc_check_reads_only_this_pc(monkeypatch):
    monkeypatch.setattr(localsetup, "_gpus", lambda: [{"name": "Intel(R) UHD Graphics", "vram_gb": 1.0, "own": False},
                                                      {"name": "NVIDIA GeForce RTX 3050", "vram_gb": 4.0, "own": True}])
    monkeypatch.setattr(netlog, "local_only", lambda: True)          # nothing goes out, so it works even then
    p = localsetup.pc()
    assert p["gpu"] == "NVIDIA GeForce RTX 3050" and p["vram_gb"] == 4.0 and p["own_gpu"]
    assert p["ram_gb"] > 0 and p["cores"] >= 1 and p["free_gb"] > 0
    monkeypatch.setattr(localsetup, "_gpus", lambda: [])
    assert localsetup.pc()["gpu"] == "" and not localsetup.pc()["own_gpu"]


# ---------------- Ollama's installer, checked ----------------
BODY = b"MZ" + b"fake ollama installer" * 1000
SHA = hashlib.sha256(BODY).hexdigest()


@pytest.fixture
def github(monkeypatch, tmp_path):
    """A fake GitHub: the release, its list of checksums, the installer."""
    g = {"body": BODY, "digest": "sha256:" + SHA, "sums": f"{'0' * 64}  ./ollama-windows-amd64.zip\n{SHA}  ./OllamaSetup.exe\n",
         "signer": ("Valid", "CN=Ollama Inc., O=Ollama Inc., L=Palo Alto, S=California, C=US"), "asked": []}

    def get(url, most, accept="", hops=4, sink=None):
        g["asked"].append(url)
        if url == localsetup.REPO_API:
            return json.dumps({"tag_name": "v9.9.9", "assets": [
                {"name": "OllamaSetup.exe", "size": len(g["body"]), "digest": g["digest"], "browser_download_url": "https://github.com/x/OllamaSetup.exe"},
                {"name": "sha256sum.txt", "size": 9, "browser_download_url": "https://github.com/x/sha256sum.txt"}]}).encode()
        if url.endswith("sha256sum.txt"):
            return g["sums"].encode()
        for i in range(0, len(g["body"]), 5000):
            sink(g["body"][i:i + 5000], min(i + 5000, len(g["body"])), len(g["body"]))
        return b""
    monkeypatch.setattr(updates, "_get", get)
    monkeypatch.setattr(localsetup, "_signer", lambda p: g["signer"])
    monkeypatch.setattr(localsetup, "installer_folder", lambda: tmp_path / "ollama-setup")
    return g


def test_the_installer_is_checked_before_it_counts(github):
    seen = []
    path, tag = localsetup.download_installer(seen.append)
    assert path.read_bytes() == BODY and tag == "v9.9.9" and seen[-1] == 1.0
    assert not list(path.parent.glob("*.part"))


@pytest.mark.parametrize("spoil, says", [
    (lambda g: g.update(body=b"MZ something else"), "isn't the file"),
    (lambda g: g.update(sums=f"{SHA}  ./ollama-windows-amd64.zip\n"), "doesn't name"),
    (lambda g: g.update(digest="sha256:" + "1" * 64), "disagree"),
    (lambda g: g.update(signer=("NotSigned", "")), "signed"),
    (lambda g: g.update(signer=("Valid", "CN=Someone Else Ltd")), "signed"),
    (lambda g: g.update(body=b"PK" + BODY[2:], digest="", sums=f"{hashlib.sha256(b'PK' + BODY[2:]).hexdigest()}  ./OllamaSetup.exe\n"), "Windows program"),
])
def test_a_wrong_installer_is_thrown_away(github, spoil, says):
    spoil(github)
    with pytest.raises(localsetup.SetupError, match=says):
        localsetup.download_installer()
    assert not [p for p in localsetup.installer_folder().glob("*") if p.is_file()]


def test_only_githubs_addresses_and_never_when_local_only(monkeypatch):
    monkeypatch.setattr(netlog, "local_only", lambda: True)
    with pytest.raises(localsetup.SetupError, match="Local only"):
        localsetup._latest()
    assert localsetup.REPO_API.startswith("https://api.github.com/repos/ollama/ollama/")


def test_the_installer_runs_without_windows_for_this_account(monkeypatch, tmp_path):
    ran = {}
    exe = tmp_path / "Programs" / "Ollama" / "ollama.exe"

    class Done:
        returncode = 0

    def run(args, **k):
        ran.update(args=args, **k)
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"MZ")
        return Done()
    monkeypatch.setattr(localsetup.subprocess, "run", run)
    monkeypatch.setattr(local_ai, "exe", lambda: exe if exe.exists() else None)
    localsetup.run_installer(tmp_path / "OllamaSetup.exe")
    assert ran["args"][1:] == ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"] and ran["creationflags"] == 0x08000000
    assert "runas" not in json.dumps(ran["args"]).lower()                    # never asks for administrator

    Done.returncode = 5
    with pytest.raises(localsetup.SetupError, match="code 5"):
        localsetup.run_installer(tmp_path / "OllamaSetup.exe")


def test_the_signature_is_windows_own_check(monkeypatch, tmp_path):
    seen = {}

    class R:
        stdout = '{"status":"Valid","subject":"CN=Ollama Inc."}'

    def run(args, **k):
        seen.update(args=args, env=k["env"])
        return R()
    monkeypatch.setattr(localsetup.subprocess, "run", run)
    odd = tmp_path / "a'; Remove-Item x; '.exe"
    assert localsetup._signer(odd) == ("Valid", "CN=Ollama Inc.")
    assert "Get-AuthenticodeSignature -LiteralPath $env:PA_SIGNED_FILE" in seen["args"][-1]
    assert str(odd) not in " ".join(seen["args"]) and seen["env"]["PA_SIGNED_FILE"] == str(odd)   # the path is never code


# ---------------- all of it ----------------
@pytest.fixture
def flow(monkeypatch):
    f = {"installed": False, "models": [], "pulled": [], "events": [], "installer_ran": 0}
    monkeypatch.setattr(localsetup, "pc", lambda: a_pc())
    monkeypatch.setattr(local_ai, "exe", lambda: Path("ollama.exe") if f["installed"] else None)

    def dl(progress):
        progress(0.5)
        progress(1.0)
        return Path(localsetup.__file__).with_name("no-such-installer.exe"), "v9.9.9"

    def inst(path):
        f["installer_ran"] += 1
        f["installed"] = True
    monkeypatch.setattr(localsetup, "download_installer", dl)
    monkeypatch.setattr(localsetup, "run_installer", inst)
    monkeypatch.setattr(local_ai, "start", lambda: f["installed"])
    monkeypatch.setattr(local_ai, "models", lambda refresh=False: [{"name": n, "tools": True} for n in f["models"]])

    def pull(name, on_progress=None):
        on_progress("downloading", 0.5)
        f["pulled"].append(name)
        f["models"].append(name)
    monkeypatch.setattr(local_ai, "pull", pull)
    for k in ("local_model", "prefer_local", "local_offer", "local_ai_auto"):
        schedule.set_setting(k, None)
    yield f
    for k in ("local_model", "prefer_local", "local_offer", "local_ai_auto"):
        schedule.set_setting(k, None)


def test_yes_installs_ollama_and_the_model_that_fits(flow):
    done = []
    localsetup.begin(on_change=flow["events"].append, on_done=done.append, wait=True)
    s = done[0]
    assert s["done"] and not s["error"] and not s["busy"] and s["model"] == "qwen2.5:3b"
    assert flow["installer_ran"] == 1 and flow["pulled"] == ["qwen2.5:3b"]
    assert schedule.get_setting("local_model") == "qwen2.5:3b" and schedule.get_setting("prefer_local") is True
    steps = [e["step"] for e in flow["events"]]
    assert steps.index("download") < steps.index("install") < steps.index("start") < steps.index("model") < steps.index("ready")
    assert not localsetup.should_offer()                                     # asked and done


def test_with_ollama_there_only_the_model_comes(flow):
    flow["installed"] = True
    localsetup.begin(wait=True)
    assert flow["installer_ran"] == 0 and flow["pulled"] == ["qwen2.5:3b"] and localsetup.state()["done"]
    flow["pulled"].clear()
    localsetup.begin(wait=True)                                              # there already: nothing downloads again
    assert flow["pulled"] == [] and localsetup.state()["done"]


def test_a_failure_says_why_and_changes_nothing(flow, monkeypatch):
    def bad(progress):
        raise localsetup.SetupError("The download isn't the file Ollama lists. It was thrown away.")
    monkeypatch.setattr(localsetup, "download_installer", bad)
    localsetup.begin(wait=True)
    s = localsetup.state()
    assert "thrown away" in s["error"] and not s["done"] and not s["busy"]
    assert schedule.get_setting("local_model") is None and flow["installer_ran"] == 0


def test_no_room_means_no_download(flow, monkeypatch):
    monkeypatch.setattr(localsetup, "pc", lambda: a_pc(free_gb=3.0, install_free_gb=3.0))
    localsetup.begin(wait=True)
    assert "Ollama needs" in localsetup.state()["error"] and flow["installer_ran"] == 0 and not flow["pulled"]


def test_local_only_and_twice_are_refused(flow, monkeypatch):
    monkeypatch.setattr(netlog, "local_only", lambda: True)
    with pytest.raises(localsetup.SetupError, match="Local only"):
        localsetup.begin()
    monkeypatch.setattr(netlog, "local_only", lambda: False)
    localsetup._STATE["busy"] = True
    try:
        with pytest.raises(localsetup.SetupError, match="already"):
            localsetup.begin()
    finally:
        localsetup._STATE["busy"] = False


# ---------------- asking ----------------
def test_the_question_comes_only_when_it_helps(flow, monkeypatch):
    monkeypatch.setattr(local_ai, "running", lambda: flow["installed"])
    assert localsetup.should_offer()                                         # no Ollama yet
    localsetup.answer("later")
    assert not localsetup.should_offer() and schedule.get_setting("local_offer") > time.time() + 6 * 86400
    schedule.set_setting("local_offer", time.time() - 1)                     # a week later
    assert localsetup.should_offer()
    localsetup.answer("never")
    assert not localsetup.should_offer()
    schedule.set_setting("local_offer", None)
    monkeypatch.setattr(netlog, "local_only", lambda: True)
    assert not localsetup.should_offer()
    monkeypatch.setattr(netlog, "local_only", lambda: False)
    flow["installed"], flow["models"] = True, ["qwen2.5:7b"]
    monkeypatch.setattr(local_ai, "pick_model", lambda: "qwen2.5:7b")
    assert not localsetup.should_offer()                                     # it has AI on this PC already


class FakeHub:
    def __init__(self):
        self.events, self.started, self.local_offer = [], 0, {"model": "qwen2.5:3b"}

    def emit(self, kind, **d):
        self.events.append((kind, d))

    def local_info(self):
        return {"offer": self.local_offer, "setup": localsetup.state()}

    def local_setup(self):
        self.started += 1


@pytest.fixture
def server(monkeypatch):
    srv = hud.QuietServer(("127.0.0.1", 0), hud.Handler)
    monkeypatch.setattr(hud, "PORT", srv.server_address[1])
    monkeypatch.setattr(hud, "HUB", FakeHub())
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(body):
        c = http.client.HTTPConnection("127.0.0.1", hud.PORT, timeout=10)
        c.request("POST", "/api/local", body=json.dumps(body), headers={"X-Jarvis-Token": hud.TOKEN, "Content-Type": "application/json",
                                                                         "Host": f"127.0.0.1:{hud.PORT}"})
        r = c.getresponse()
        return r.status, json.loads(r.read() or b"{}")
    yield post
    srv.shutdown()
    srv.server_close()


def test_the_page_can_ask_say_yes_or_say_no(server, monkeypatch, flow):
    monkeypatch.setattr(localsetup, "plan", lambda: {"pc": a_pc(), "model": "qwen2.5:3b", "size_gb": 1.9, "why": "x", "ollama_installed": False})
    code, j = server({"action": "plan"})
    assert code == 200 and j["plan"]["model"] == "qwen2.5:3b"
    code, j = server({"action": "setup"})
    assert code == 200 and hud.HUB.started == 1
    code, j = server({"action": "later"})
    assert hud.HUB.local_offer is None and schedule.get_setting("local_offer") > time.time()
    server({"action": "never"})
    assert schedule.get_setting("local_offer") == "never"


def test_the_hub_runs_setups_yes_once(monkeypatch, flow):
    h = hud.Hub.__new__(hud.Hub)
    h.events = []
    h.emit = lambda kind, **d: h.events.append((kind, d))
    h.local_setup = lambda: h.events.append(("started", {}))
    monkeypatch.setattr(localsetup, "should_offer", lambda: True)
    monkeypatch.setattr(localsetup, "plan", lambda: {"pc": a_pc(), "model": "qwen2.5:3b"})
    schedule.set_setting("local_ai_auto", True)
    hud.Hub.local_start_check(h)
    assert h.events == [("started", {})] and schedule.get_setting("local_ai_auto") is False
    hud.Hub.local_start_check(h)                                             # next start: the question instead
    assert h.events[-1][0] == "local_offer" and h.local_offer["model"] == "qwen2.5:3b"


# ---------------- what you see ----------------
def test_the_app_asks_with_what_this_pc_has():
    for part in ('id="laCard"', "function laAsk(p, start = true)", "Free AI on this PC?", "Yes, set it up", "Not now", "Don't ask again",
                 'case "local_offer": laAsk(ev)', 'case "local_setup":', "laCheck();", "Install and set up for me", "Pick for this PC"):
        assert part in HTML, part
    ask = HTML[HTML.index("function laAsk("):HTML.index("function laProgress(")]
    assert all(k in ask for k in ("c.ram_gb", "c.gpu", "c.cores", "c.free_gb", "p.model", "p.size_gb", "p.why", "about 2 GB"))
    assert ask.index('id="laYes"') and '{ action: "setup" }' in ask          # nothing starts before the yes


def test_setup_puts_free_local_ai_first():
    ai = SETUP_HTML[SETUP_HTML.index('data-step="ai"'):SETUP_HTML.index('data-step="start"')]
    assert ai.index('id="localAi" checked') < ai.index('id="keysBox"') < ai.index('id="kGemini"')
    assert "optional" in ai[ai.index('id="keysBox"'):ai.index('id="kGemini"')]
    assert '["ai", "Your AI"]' in SETUP_HTML and 'local_ai: $("localAi").checked' in SETUP_HTML


def test_setup_keeps_your_yes_for_the_app(monkeypatch):
    import setup_app
    saved = {}
    monkeypatch.setattr(setup_app.schedule, "set_setting", lambda k, v: saved.__setitem__(k, v))
    monkeypatch.setattr(setup_app.schedule, "get_setting", lambda k, d=None: None)
    monkeypatch.setattr(setup_app.schedule, "set_agent_name", lambda n: None)
    monkeypatch.setattr(setup_app.memory, "save_profile", lambda p: None)
    monkeypatch.setattr(setup_app, "_save_env", lambda k: saved.__setitem__("keys", k))
    setup_app.Api._apply({"local_ai": True, "keys": {}})
    assert saved["local_ai_auto"] is True and "keys" not in saved                  # no key needed
    saved.clear()
    setup_app.Api._apply({"local_ai": False, "keys": {}})
    assert saved["local_ai_auto"] is False


@pytest.mark.parametrize("page", ["jarvis/hud.html", "packaging/setup.html", "jarvis/remote.html"])
def test_every_script_on_the_pages_parses(page, tmp_path):
    """A slip in the page's script stops the whole app window, so each script block is parsed the way a browser would."""
    import re
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js isn't on this PC")
    text = (ROOT / page).read_text(encoding="utf-8")
    blocks = [b for b in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", text, re.S) if b.strip()]
    assert blocks
    for i, block in enumerate(blocks):
        f = tmp_path / f"block{i}.js"
        f.write_text(block, encoding="utf-8")
        r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, f"{page} script {i}: {r.stderr[-600:]}"
