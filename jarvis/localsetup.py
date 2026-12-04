"""Free AI on this PC, set up for you: look at the PC, install Ollama, download a model that fits.

Only after your yes (in Setup, or the app's question, or the AI Models page):
1. this PC: memory, graphics card and its own memory, processor, free space;
2. a model that can talk and use the assistant's tools, as big as the PC runs quickly (smaller if space is short);
3. Ollama's official Windows installer from its GitHub releases, checked twice before it runs (the checksum GitHub
   lists for the file and the one in the release's own list, then Windows' check that Ollama signed it), installed
   for your Windows account only (no administrator), without its windows;
4. the model, through Ollama; then it's the AI the assistant asks first.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import local_ai

REPO_API = "https://api.github.com/repos/ollama/ollama/releases/latest"
ASSET = "OllamaSetup.exe"
MAX_INSTALLER = 4 * 2**30
INSTALL_ROOM_GB = 8.0               # the installer (about 2 GB) and Ollama itself
# Models that talk and use tools (all of Qwen 2.5 does both), biggest first: (name, GB on disk)
TIERS = [("qwen2.5:14b", 9.0), ("qwen2.5:7b", 4.7), ("qwen2.5:3b", 1.9), ("qwen2.5:1.5b", 1.0)]
SPARE_GB = 2.0                      # room left over after the model
_DISPLAY = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
_DISCRETE = re.compile(r"nvidia|geforce|rtx|quadro|tesla|radeon\s*(rx|pro|vii)", re.I)
_LOCK = threading.Lock()
_STATE: dict[str, Any] = {"busy": False, "step": "", "text": "", "frac": None, "error": "", "done": False, "model": ""}


class SetupError(Exception):
    pass


# ---------------- 1. this PC ----------------
def _gpus() -> list[dict]:
    """Graphics cards from the registry: [{name, vram_gb, own}] (own: a separate card Ollama can use)."""
    out: list[dict] = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _DISPLAY) as root:
            for i in range(64):
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sub) as k:
                        name = str(winreg.QueryValueEx(k, "DriverDesc")[0])
                        size = 0
                        for v in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw = winreg.QueryValueEx(k, v)[0]
                                size = int.from_bytes(raw[:8], "little") if isinstance(raw, bytes) else int(raw)
                                break
                            except (OSError, ValueError, TypeError):
                                continue
                except OSError:
                    continue
                if name and not any(g["name"] == name for g in out):
                    out.append({"name": name, "vram_gb": round(size / 2**30, 1), "own": bool(_DISCRETE.search(name))})
    except (ImportError, OSError):
        pass
    return out


def _cpu() -> str:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return " ".join(str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).split())
    except (ImportError, OSError):
        return ""


def models_folder() -> Path:
    return Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")


def _free_gb(p: Path) -> float:
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return round(shutil.disk_usage(p).free / 2**30, 1)
    except OSError:
        return 0.0


def _programs() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Programs"


def pc() -> dict:
    """What this PC has (read only, nothing goes out)."""
    import psutil
    gpus = _gpus()
    own = [g for g in gpus if g["own"]]
    best = max(own, key=lambda g: g["vram_gb"]) if own else None
    return {"ram_gb": round(psutil.virtual_memory().total / 2**30, 1), "cores": psutil.cpu_count(logical=False) or psutil.cpu_count() or 1,
            "cpu": _cpu(), "gpu": (best or (gpus[0] if gpus else {"name": ""}))["name"], "vram_gb": best["vram_gb"] if best else 0.0,
            "own_gpu": bool(best), "free_gb": _free_gb(models_folder()), "install_free_gb": _free_gb(_programs()),
            "same_drive": models_folder().anchor.lower() == _programs().anchor.lower()}


# ---------------- 2. the model that fits ----------------
def choose(p: dict, ollama_there: bool = False) -> dict:
    """{model, size_gb, why} or {model: None, why} when there isn't room."""
    ram, vram = p["ram_gb"], p["vram_gb"]
    if vram >= 12 and ram >= 15:
        i, why = 0, f"a graphics card with {vram:g} GB of its own memory runs a big model quickly"
    elif vram >= 6 or ram >= 15:
        i, why = 1, (f"its graphics card ({vram:g} GB) runs a 7B model quickly" if vram >= 6 else f"{ram:g} GB of memory is enough for a 7B model")
    elif ram >= 7:
        i, why = 2, f"{ram:g} GB of memory{'' if p['own_gpu'] else ' and no separate graphics card'}: a 3B model answers quickly"
    else:
        i, why = 3, f"only {ram:g} GB of memory: the smallest model keeps the PC responsive"
    if not p["own_gpu"] and p["cores"] < 4 and i < 3:
        i, why = i + 1, why + f"; {p['cores']} processor cores, so one size smaller"
    need_install = 0.0 if ollama_there else INSTALL_ROOM_GB
    if not ollama_there and p["install_free_gb"] < INSTALL_ROOM_GB + (0 if not p["same_drive"] else TIERS[-1][1] + SPARE_GB):
        return {"model": None, "why": f"Ollama needs about {INSTALL_ROOM_GB:g} GB free on drive {_programs().anchor[:2]} and there's {p['install_free_gb']:g} GB."}
    start = i
    while i < len(TIERS):
        room = p["free_gb"] - (need_install if p["same_drive"] else 0.0)
        if room >= TIERS[i][1] + SPARE_GB:
            break
        i += 1
    if i == len(TIERS):
        return {"model": None, "why": f"There isn't room for a model: {p['free_gb']:g} GB free where Ollama keeps them."}
    if i != start:
        why += f"; one size smaller for the free space ({p['free_gb']:g} GB)"
    return {"model": TIERS[i][0], "size_gb": TIERS[i][1], "why": why}


def plan() -> dict:
    """For the question before anything happens: the PC, the model, what downloads."""
    installed = local_ai.exe() is not None
    p = pc()
    return {"pc": p, "ollama_installed": installed, "ollama_gb": 0.0 if installed else 2.0, **choose(p, installed)}


# ---------------- 3. Ollama ----------------
def _signer(path: Path) -> tuple[str, str]:
    """Windows' own check of the file's digital signature: (status, who signed it)."""
    ps = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    cmd = ("$s = Get-AuthenticodeSignature -LiteralPath $env:PA_SIGNED_FILE; "
           "@{status = [string]$s.Status; subject = [string]$s.SignerCertificate.Subject} | ConvertTo-Json -Compress")
    r = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "PA_SIGNED_FILE": str(path)}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    try:
        j = json.loads(r.stdout.strip() or "{}")
    except ValueError:
        j = {}
    return str(j.get("status") or ""), str(j.get("subject") or "")


def _latest() -> dict:
    from .updates import UpdateError, _get
    try:
        rel = json.loads(_get(REPO_API, 2_000_000))
    except UpdateError as e:
        raise SetupError(str(e)) from None
    except ValueError:
        raise SetupError("GitHub's answer about Ollama couldn't be read.") from None
    assets = {a.get("name"): a for a in rel.get("assets") or []}
    a, sums = assets.get(ASSET), assets.get("sha256sum.txt")
    if not a or not sums:
        raise SetupError("Ollama's newest release has no Windows installer.")
    digest = str(a.get("digest") or "")
    return {"tag": str(rel.get("tag_name") or "")[:40], "url": a.get("browser_download_url", ""), "size": int(a.get("size") or 0),
            "sha": digest.removeprefix("sha256:").lower() if digest.startswith("sha256:") else "", "sums": sums.get("browser_download_url", "")}


def installer_folder() -> Path:
    from .local_stt import models_dir
    return models_dir().parent / "ollama-setup"


def download_installer(progress: Callable[[float], None] = lambda f: None) -> tuple[Path, str]:
    """Ollama's installer, checked: GitHub's checksum for it, the release's own list, then its signature."""
    from .updates import UpdateError, _get
    r = _latest()
    if not 0 < r["size"] <= MAX_INSTALLER:
        raise SetupError("Ollama's installer has an odd size. It isn't used.")
    try:
        sums = _get(r["sums"], 50_000, accept="application/octet-stream").decode("utf-8", "replace")
    except UpdateError as e:
        raise SetupError(str(e)) from None
    m = re.search(rf"(?m)^([0-9a-f]{{64}})\s+\*?(?:\./)?{re.escape(ASSET)}\s*$", sums)
    if not m:
        raise SetupError("Ollama's list of checksums doesn't name its installer. It isn't used.")
    sha = m.group(1)
    if r["sha"] and r["sha"] != sha:
        raise SetupError("GitHub and Ollama's own list disagree about the installer. It isn't used.")
    folder = installer_folder()
    folder.mkdir(parents=True, exist_ok=True)
    final, part = folder / ASSET, folder / f"{ASSET}.{os.getpid()}.part"
    h = hashlib.sha256()
    try:
        with open(part, "wb") as f:
            def sink(block: bytes, got: int, size: int) -> None:
                f.write(block)
                h.update(block)
                progress(got / (size or r["size"]))
            _get(r["url"], MAX_INSTALLER, accept="application/octet-stream", sink=sink)
        if h.hexdigest() != sha:
            raise SetupError("The download isn't the file Ollama lists. It was thrown away.")
        with open(part, "rb") as f:
            if f.read(2) != b"MZ":
                raise SetupError("The download isn't a Windows program. It was thrown away.")
        os.replace(part, final)
    except UpdateError as e:
        raise SetupError(str(e)) from None
    finally:
        part.unlink(missing_ok=True)
    status, subject = _signer(final)
    if status != "Valid" or "ollama" not in subject.lower():
        final.unlink(missing_ok=True)
        raise SetupError("Windows couldn't confirm that Ollama signed the installer. It was thrown away.")
    return final, r["tag"]


def run_installer(path: Path, timeout: float = 1800) -> None:
    """Ollama's installer without its windows, for your Windows account only (no administrator)."""
    try:
        r = subprocess.run([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"], timeout=timeout,
                           capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    except subprocess.TimeoutExpired:
        raise SetupError("Ollama's installer didn't finish in 30 minutes.") from None
    except OSError as e:
        raise SetupError(f"Windows didn't run Ollama's installer: {e.strerror or e}") from None
    if r.returncode != 0:
        raise SetupError(f"Ollama's installer stopped (code {r.returncode}).")
    for _ in range(60):
        if local_ai.exe():
            return
        time.sleep(1)
    raise SetupError("Ollama's installer finished but Ollama isn't there.")


# ---------------- 4. all of it ----------------
def state() -> dict:
    return dict(_STATE)


def _put(step: str, text: str, frac: float | None = None, on_change: Callable[[dict], None] | None = None) -> None:
    _STATE.update(step=step, text=text, frac=None if frac is None else round(min(max(frac, 0.0), 1.0), 3))
    if on_change:
        on_change(state())


def begin(on_change: Callable[[dict], None] | None = None, on_done: Callable[[dict], None] | None = None,
          wait: bool = False) -> None:
    """Your yes: in the background, with progress. Raises SetupError if it can't start."""
    from . import netlog
    if netlog.local_only():
        raise SetupError("Local only is on (Privacy): nothing can be downloaded.")
    with _LOCK:
        if _STATE["busy"]:
            raise SetupError("It's setting up already.")
        _STATE.update(busy=True, step="check", text="Looking at this PC", frac=None, error="", done=False, model="")

    def go() -> None:
        from . import audit, schedule
        try:
            p = plan()
            if not p.get("model"):
                raise SetupError(p["why"])
            _STATE["model"] = p["model"]
            if not p["ollama_installed"]:
                _put("download", "Downloading Ollama (about 2 GB)", 0.0, on_change)
                last = [0.0]

                def prog(f: float) -> None:
                    if time.time() - last[0] > 0.5:
                        last[0] = time.time()
                        _put("download", "Downloading Ollama (about 2 GB)", f, on_change)
                path, tag = download_installer(prog)
                _put("install", "Installing Ollama (checked: the checksum and Ollama's signature)", None, on_change)
                try:
                    run_installer(path)
                finally:
                    path.unlink(missing_ok=True)
                audit.record("ollama_installed", version=tag)
            _put("start", "Starting Ollama", None, on_change)
            local_ai._KNOWN["at"] = 0.0
            if not local_ai.start():
                raise SetupError("Ollama didn't start. Open it from the Start menu, then press Check again.")
            have = [m["name"] for m in local_ai.models(refresh=True)]
            if p["model"] not in have:
                label = f"Downloading {p['model']} ({p['size_gb']:g} GB)"
                _put("model", label, 0.0, on_change)
                audit.record("local_model_download", model=p["model"])
                local_ai.pull(p["model"], lambda status, frac: _put("model", label, frac, on_change))
            schedule.set_setting("local_model", p["model"])
            schedule.set_setting("prefer_local", True)
            schedule.set_setting("local_offer", "done")
            local_ai._cache["models"] = None
            _STATE.update(done=True)
            _put("ready", f"Local AI ready: {p['model']}. It works offline and nothing leaves this PC.", 1.0, on_change)
        except SetupError as e:
            _STATE["error"] = str(e)
        except Exception as e:                     # (a model download Ollama refused, a network error…)
            _STATE["error"] = f"{type(e).__name__}: {str(e)[:160]}"
        finally:
            _STATE["busy"] = False
            if on_done:
                on_done(state())
    t = threading.Thread(target=go, name="jarvis-local-setup", daemon=True)
    t.start()
    if wait:
        t.join()


# ---------------- asking ----------------
def should_offer() -> bool:
    """Ask at start? Only when there's no AI on this PC yet, you haven't said no, and downloads are allowed."""
    from . import netlog, schedule
    if netlog.local_only() or _STATE["busy"]:
        return False
    said = schedule.get_setting("local_offer")
    if said in ("never", "done") or (isinstance(said, (int, float)) and time.time() < said):
        return False
    installed, running = local_ai.exe() is not None, local_ai.running()
    if installed and not running:
        return False                                # yours: Ollama installed and stopped (AI Models › Start)
    return not (running and local_ai.pick_model())


def answer(choice: str) -> None:
    """Not now (asks again in a week) / never."""
    from . import schedule
    if choice == "never":
        schedule.set_setting("local_offer", "never")
    elif choice == "later":
        schedule.set_setting("local_offer", time.time() + 7 * 86400)
