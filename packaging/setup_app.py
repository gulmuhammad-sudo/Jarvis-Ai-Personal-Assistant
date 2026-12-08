"""'Personal Assistant Setup.exe': installs the app for the signed-in user (no admin rights needed).

A small wizard (setup.html in a WebView2 window) asks where to install and how you want the assistant set up:
its name, what it calls you, language, voices, look, AI keys and startup options. Then it copies the app,
brings over the settings, memories and keys of an older copy (the run.py / .bat version or an earlier install),
makes the shortcuts and adds "Personal Assistant" to Windows Settings > Apps (with Uninstall).

The new program files are unpacked next to the old ones and swapped in at the end: if anything goes wrong on the way
(no space, the PC switched off), the installed version still works.

    "Personal Assistant Setup.exe" --silent [--dir FOLDER] [--open]   no window, no questions; keeps your settings
                                                                      (--open: the app opens again when it's done)
    "Personal Assistant Setup.exe" --check FILE                checks itself and this PC, writes the result to FILE, installs nothing
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
PAYLOAD = HERE / "payload" / "app.zip" if getattr(sys, "frozen", False) else \
    Path(os.environ.get("TEMP") or "C:/Windows/Temp") / "PersonalAssistant-build" / "payload" / "app.zip"
APP_NAME = "Personal Assistant"
# Settings live where the installed app looks for them (JARVIS_DATA_DIR only for testing the installer).
DATA = Path(os.environ.get("JARVIS_DATA_DIR") or
            Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_NAME)
os.environ["JARVIS_DATA_DIR"] = str(DATA)          # jarvis.schedule / memory below write there
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import __version__, install, keystore, languages, memory, schedule, tts  # noqa: E402

KEYS = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY"}
NO_WINDOW = 0x08000000
ROOM = 900 * 1024 * 1024                           # free space an install needs (the app is about 250 MB; an update holds both for a moment)
NEW, OLD = "_new", "_old"                          # folders used while swapping
DEFAULT_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Programs" / APP_NAME
TEST = os.environ.get("PA_SETUP_TEST") == "1"      # tests: no shortcuts, Startup, registry or closing apps


def _read_env(path: Path) -> dict[str, str]:
    out = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, _, v = line.partition("=")
                if v.strip():
                    out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _shortcut_info(lnk: Path) -> dict:
    q = str(lnk).replace("'", "''")
    ps = (f"$l = (New-Object -ComObject WScript.Shell).CreateShortcut('{q}'); "
          "[Console]::Out.Write($l.TargetPath + '|' + $l.Arguments + '|' + $l.WorkingDirectory)")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=20, creationflags=NO_WINDOW).stdout.split("|")
        return {"target": out[0], "args": out[1], "dir": out[2]} if len(out) == 3 else {}
    except Exception:
        return {}


def find_old_copy() -> Path | None:
    """The folder of a copy started with run.py / 'python -m jarvis' (before there was an installer)."""
    for kind in ("desktop", "programs", "startup"):
        try:
            lnk = install.folder(kind) / f"{APP_NAME}.lnk"
        except Exception:
            continue
        if lnk.exists():
            info = _shortcut_info(lnk)
            where = Path(info.get("dir") or ".")
            if ("run.py" in info.get("args", "") or "jarvis" in info.get("args", "")) and (where / "jarvis").is_dir():
                return where
    return None


def problems(target: Path | None = None) -> list[str]:
    """What would stop the app from working on this PC, in plain words."""
    out = []
    v = sys.getwindowsversion()
    if v.build < install.MIN_WINDOWS:
        out.append("This app needs Windows 10 (version 1809) or newer. Please update Windows first.")
    if sys.maxsize <= 2 ** 32:
        out.append("This app needs a 64-bit Windows.")
    d = Path(target or DEFAULT_DIR)
    while not d.exists() and d != d.parent:
        d = d.parent
    try:
        free = shutil.disk_usage(d).free
        if free < ROOM:
            out.append(f"There isn't enough free space on drive {d.anchor or d} ({free / 1e9:.1f} GB free, {ROOM / 1e9:.1f} GB needed). "
                       "Delete some files or choose another drive.")
    except OSError:
        out.append(f"Drive {d.anchor or d} can't be used. Choose another folder.")
    return out


def _newer(a: str, b: str) -> bool:
    num = lambda s: [int(x) for x in re.findall(r"\d+", s)[:3]]           # noqa: E731
    return num(a) > num(b)


def _force(fn, *args) -> None:
    """Renaming and deleting, with patience: antivirus and search indexing hold files for a moment."""
    for left in range(24, -1, -1):
        try:
            return fn(*args)
        except FileNotFoundError:
            return
        except OSError:
            if not left:
                raise
            time.sleep(0.25)


def _tidy(target: Path) -> None:
    """Finish or undo an install that was cut short."""
    old, new = target / OLD, target / NEW
    if old.exists():
        if not (target / "_internal").exists() and (old / "_internal").exists():            # cut short while swapping: the old one comes back
            for p in list(old.iterdir()):
                if (target / p.name).exists() and p.name != "_internal":
                    (target / p.name).unlink()
                _force(os.rename, p, target / p.name)
        _force(shutil.rmtree, old)
    if new.exists():
        _force(shutil.rmtree, new)


def unpack(target: Path, progress=lambda pct, text: None) -> None:
    """Unpack the app next to the old files, then swap. Whatever fails, an older version stays usable."""
    target.mkdir(parents=True, exist_ok=True)
    _tidy(target)
    new, old = target / NEW, target / OLD
    new.mkdir()
    try:
        with zipfile.ZipFile(PAYLOAD) as z:
            names = z.infolist()
            for i, m in enumerate(names):
                z.extract(m, new)                  # (checks each file's checksum)
                if i % 25 == 0:
                    progress(5 + 70 * i / len(names), "Copying the app")
        if not (new / install.EXE_NAME).is_file() or not (new / "_internal").is_dir():
            raise RuntimeError("This Setup file is damaged. Please download it again.")
        progress(77, "Putting it in place")
        old.mkdir()
        try:
            for name in ("_internal", install.EXE_NAME):
                if (target / name).exists():
                    _force(os.rename, target / name, old / name)
            for name in ("_internal", install.EXE_NAME):
                _force(os.rename, new / name, target / name)
        except OSError:
            for name in ("_internal", install.EXE_NAME):                          # back to how it was
                if (old / name).exists():
                    if (target / name).exists():
                        _force(shutil.rmtree if (target / name).is_dir() else os.unlink, target / name)
                    _force(os.rename, old / name, target / name)
            raise
    except zipfile.BadZipFile:
        raise RuntimeError("This Setup file is damaged. Please download it again.") from None
    finally:
        for d in (new, old):
            shutil.rmtree(d, ignore_errors=True)


def check_target(target: Path) -> None:
    if not target.is_absolute() or target == Path(target.anchor) or re.search('[<>"|?*]', str(target)):
        raise RuntimeError("Choose a folder, e.g. " + str(DEFAULT_DIR))
    if target.is_file():
        raise RuntimeError(f"{target} is a file. Choose a folder.")
    if target.exists() and not (target / install.EXE_NAME).exists() and any(p.name not in ("desktop.ini", NEW, OLD) for p in target.iterdir()):
        raise RuntimeError(f"{target} already has other files in it. Choose an empty folder.")
    bad = problems(target)
    if bad:
        raise RuntimeError(bad[0])


class Api:
    """Called from setup.html (window.pywebview.api.*)."""

    def __init__(self) -> None:
        self._window = None
        self._old = find_old_copy()
        self._existing = None if TEST else install.installed()
        self._done_dir: Path | None = None
        self._busy = False

    # ---------- what the wizard shows ----------
    def info(self) -> dict:
        src = self._old / "data" if self._old and not (DATA / "settings.json").exists() else DATA
        settings = json.loads((src / "settings.json").read_text(encoding="utf-8")) if (src / "settings.json").exists() else {}
        prof = json.loads((src / "profile.json").read_text(encoding="utf-8")) if (src / "profile.json").exists() else {}
        env = {**_read_env(self._old / ".env" if self._old else Path("-")), **_read_env(DATA / ".env"),
               **(keystore.load(self._old / "data" / "keys.dat") if self._old else {}), **keystore.load(DATA / "keys.dat")}
        return {
            "version": __version__, "problems": problems(self._existing["dir"] if self._existing else None),
            "older": bool(self._existing) and _newer(self._existing["version"], __version__), "default_dir": str(self._existing["dir"] if self._existing else DEFAULT_DIR),
            "existing": {"dir": str(self._existing["dir"]), "version": self._existing["version"]} if self._existing else None,
            "old": str(self._old) if self._old else None, "data": str(DATA),
            "languages": languages.choices(), "live_voices": languages.LIVE_VOICES,
            "reading_voices": [{"id": v, "name": n} for v, n in tts.VOICES],
            "keys": {k: bool(env.get(name) or os.environ.get(name)) for k, name in KEYS.items()},
            "local": _local_plan(settings),
            "s": {"name": settings.get("assistant_name") or "Jarvis", "call": prof.get("call", ""), "user_name": prof.get("name", ""),
                  "language": settings.get("language") or "en", "live_voice": settings.get("live_voice") or "Charon",
                  "reading_voice": settings.get("reading_voice") or "en-GB-RyanNeural",
                  "engine": settings.get("voice_engine") or "live", "theme": settings.get("theme") or "dark",
                  "face": settings.get("face") if settings.get("face") in ("globe", "mask", "rings") else "globe", "hands_free": settings.get("hands_free", True) is not False,
                  "wake_word": settings.get("wake_word", True) is not False,
                  "start_with_windows": settings.get("start_with_windows", True) is not False,
                  "live_on_open": settings.get("live_on_open", True) is not False,
                  "chat_script": settings.get("chat_script") or "roman"},
        }

    def browse(self, current: str) -> str | None:
        import webview
        got = self._window.create_file_dialog(webview.FOLDER_DIALOG, directory=current or str(DEFAULT_DIR.parent))
        if not got:
            return None
        pick = Path(got[0] if isinstance(got, (list, tuple)) else got)
        return str(pick if pick.name == APP_NAME else pick / APP_NAME)

    @staticmethod
    def open_url(url: str) -> None:
        """'get one' links open in your browser (only these three key pages)."""
        if url in ("https://aistudio.google.com/apikey", "https://console.groq.com/keys", "https://openrouter.ai/keys"):
            os.startfile(url)

    def check_name(self, name: str) -> str:
        try:
            schedule.clean_name(name)
            return ""
        except ValueError as e:
            return str(e)

    # ---------- installing ----------
    def check_dir(self, path: str) -> str:
        """'' if the app can go there, or why not."""
        try:
            check_target(Path(path).expanduser())
            return ""
        except (RuntimeError, OSError, ValueError) as e:
            return str(e) if isinstance(e, RuntimeError) else "That folder can't be used. Choose another one."

    def may_close(self) -> bool:
        """Closing the window while files are being copied would leave half an app: not then."""
        return not self._busy

    def install(self, c: dict) -> None:
        self._busy = True
        threading.Thread(target=self._install, args=(c,), daemon=True).start()

    def _progress(self, pct: float, text: str) -> None:
        if self._window:
            self._window.evaluate_js(f"progress({pct:.0f}, {json.dumps(text)})")

    def _install(self, c: dict) -> None:
        try:
            target = Path(c.get("dir") or DEFAULT_DIR).expanduser()
            check_target(target)
            self._progress(2, "Closing Personal Assistant if it is running")
            if not TEST:
                install.stop_running(target)
                if self._old:
                    self._stop_old(self._old)
            time.sleep(0.8)

            unpack(target, self._progress)

            self._progress(82, "Bringing over your settings")
            DATA.mkdir(parents=True, exist_ok=True)
            if self._old and c.get("migrate", True):
                self._migrate(self._old)

            self._progress(88, "Saving your choices")
            if not c.get("keep_settings"):
                self._apply(c)
            if not self._existing and not c.get("keep_settings"):
                schedule.set_setting("tour", "due")     # a new install: the app shows its quick tour once
                schedule.set_setting("where_ask", "due")  # and asks where you are

            self._progress(93, "Making shortcuts")
            if not TEST:
                install.create_shortcuts(target, desktop=bool(c.get("desktop", True)), start_menu=True)
                if not c.get("keep_settings") or not self._existing:
                    install.set_startup(bool(c.get("start_with_windows", True)), app_dir=target)
                install.register(target, __version__)
            self._done_dir = target
            self._progress(100, "Done")
            if self._window:
                self._window.evaluate_js("installed()")
        except Exception as e:
            msg = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}"
            if isinstance(e, PermissionError):
                msg = "Windows didn't allow writing there (or an antivirus is holding a file). Try again, or choose a folder in your user folder (the suggested one works)."
            elif isinstance(e, OSError) and getattr(e, "winerror", 0) in (39, 112):
                msg = "The drive is full. Delete some files or choose another drive."
            if self._window:
                self._window.evaluate_js(f"failed({json.dumps(msg)})")
            else:
                raise RuntimeError(msg) from e
        finally:
            self._busy = False

    @staticmethod
    def _stop_old(old: Path) -> None:
        """The old run.py / python -m jarvis copy holds the microphone and port: close it."""
        import psutil
        for p in psutil.process_iter(["pid", "name", "cmdline", "cwd"]):
            try:
                cmd = " ".join(p.info["cmdline"] or [])
                if "python" in (p.info["name"] or "").lower() and ("run.py" in cmd or "-m jarvis" in cmd) \
                        and Path(p.info["cwd"] or ".").resolve() == old.resolve():
                    p.kill()
            except (psutil.Error, OSError):
                pass

    @staticmethod
    def _migrate(old: Path) -> None:
        """Copy the older copy's data folder and keys, without overwriting anything already here."""
        src = old / "data"
        if src.is_dir():
            for f in src.rglob("*"):
                dest = DATA / f.relative_to(src)
                if f.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                elif not dest.exists() and f.suffix not in (".tmp", ".lock"):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        shutil.copy2(f, dest)
                    except OSError:
                        pass
        have = {**_read_env(DATA / ".env"), **keystore.load(DATA / "keys.dat")}
        old_keys = {**_read_env(old / ".env"), **keystore.load(old / "data" / "keys.dat")}
        add = {k: v for k, v in old_keys.items() if k not in have}
        if add:
            _save_env(add)

    @staticmethod
    def _apply(c: dict) -> None:
        try:
            schedule.set_agent_name(c.get("name") or "Jarvis")
        except ValueError:
            pass
        prof = memory.profile()
        prof["call"] = str(c.get("call") or "").strip()[:100]
        prof["name"] = str(c.get("user_name") or "").strip()[:100]
        memory.save_profile(prof)
        put = schedule.set_setting
        put("language", languages.clean(c.get("language") or "en"))
        if c.get("live_voice") in languages.LIVE_VOICES:
            put("live_voice", c["live_voice"])
        if c.get("reading_voice"):
            put("reading_voice", str(c["reading_voice"])[:60])
        put("voice_engine", "classic" if c.get("engine") == "classic" else "live")
        put("theme", c.get("theme") if c.get("theme") in schedule.THEMES else "dark")
        put("face", c.get("face") if c.get("face") in ("globe", "mask", "rings") else "globe")
        put("chat_script", "urdu" if c.get("chat_script") == "urdu" else "roman")
        for k in ("hands_free", "wake_word", "start_with_windows", "live_on_open"):
            put(k, bool(c.get(k, True)))
        put("setup_done", True)                         # the app won't ask all this again
        if c.get("local_ai") is True:                   # your yes: the app sets up free AI on this PC when it opens
            put("local_ai_auto", True)
            if schedule.get_setting("local_offer") != "done":
                put("local_offer", None)
        elif c.get("local_ai") is False:
            put("local_ai_auto", False)
        keys = {KEYS[k]: str(v).strip() for k, v in (c.get("keys") or {}).items()
                if k in KEYS and re.fullmatch(r"[A-Za-z0-9_\-.:]{16,200}", str(v or "").strip())}
        if keys:
            _save_env(keys)

    # ---------- the end ----------
    def launch(self) -> None:
        if self._done_dir and not TEST:
            env = {k: v for k, v in os.environ.items() if k != "JARVIS_DATA_DIR"}
            subprocess.Popen([str(self._done_dir / install.EXE_NAME)], cwd=str(self._done_dir), env=env, close_fds=True)
        self.close()

    def close(self) -> None:
        if self._window:
            self._window.destroy()


def _local_plan(settings: dict) -> dict | None:
    """This PC and the model that fits it, for the AI step (read only; nothing goes out)."""
    try:
        from jarvis import local_ai, localsetup
        if local_ai.running() and local_ai.pick_model():
            return {"ready": local_ai.pick_model()}
        return localsetup.plan()
    except Exception as e:                              # (Setup still works without it)
        print(f"[setup] local AI plan: {type(e).__name__}: {e}")
        return None


def _save_env(new: dict[str, str]) -> None:
    """API keys go into keys.dat, encrypted for this Windows account; other settings into .env."""
    secret = {k: v for k, v in new.items() if keystore.is_secret(k)}
    if secret:
        keystore.save(secret, DATA / "keys.dat")
        new = {k: v for k, v in new.items() if k not in secret}
    if not new:
        return
    path = DATA / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for key, value in new.items():
        hit = next((i for i, line in enumerate(lines) if line.split("=", 1)[0].strip() == key), None)
        if hit is None:
            lines.append(f"{key}={value}")
        else:
            lines[hit] = f"{key}={value}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def saved_theme() -> str:
    """The look the owner chose before ("dark" for a new user): Setup opens in it."""
    try:
        t = json.loads((DATA / "settings.json").read_text(encoding="utf-8")).get("theme")
    except (OSError, ValueError, AttributeError):
        t = None
    return t if t in ("dark", "light", "system") else "dark"


def windows_light() -> bool:
    """Is Windows in light mode for apps?"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except OSError:
        return True


def window_size(want: tuple[int, int] = (900, 640), area: tuple[int, int] | None = None) -> tuple[int, int]:
    """The Setup window, never bigger than the screen without its taskbar (a small or strongly scaled screen)."""
    if area is None:
        try:
            import ctypes
            from ctypes import wintypes
            r = wintypes.RECT()
            ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)          # work area, in real pixels
            scale = ctypes.windll.user32.GetDpiForSystem() / 96 or 1
            area = (int((r.right - r.left) / scale), int((r.bottom - r.top) / scale))
        except Exception:
            return want
    return max(480, min(want[0], area[0] - 8)), max(380, min(want[1], area[1] - 8))


def clean_leftovers(keep: Path = HERE) -> int:
    """A Setup that was killed leaves its unpacked files (about 170 MB) in the temp folder: remove old ones of ours."""
    n = 0
    for d in Path(os.environ.get("TEMP") or "C:/Windows/Temp").glob("_MEI*"):
        try:
            if d.resolve() != keep.resolve() and (d / "setup.html").is_file() and (d / "payload" / "app.zip").is_file() \
                    and time.time() - d.stat().st_mtime > 86400:
                shutil.rmtree(d)
                n += 1
        except OSError:
            pass
    return n


def selfcheck(out: Path) -> None:
    """Is this Setup whole, and would the app run here? (Used before a release; changes nothing.)"""
    r = {"version": __version__, "webview2": install.webview2(), "problems": problems(), "frozen": bool(getattr(sys, "frozen", False))}
    try:
        with zipfile.ZipFile(PAYLOAD) as z:
            r["files"], r["damaged"] = len(z.namelist()), z.testzip()
            r["exe"] = install.EXE_NAME in z.namelist()
    except (OSError, zipfile.BadZipFile) as e:
        r["damaged"] = f"{type(e).__name__}: {e}"
    out.write_text(json.dumps(r), encoding="utf-8")


def silent(target: Path, then_open: bool = False) -> int:
    """No window, no questions, settings kept. then_open: the app's own Update now, so the app opens again afterwards."""
    api = Api()
    if api._existing and target == DEFAULT_DIR:
        target = Path(api._existing["dir"])
    try:
        api._install({"dir": str(target), "desktop": True, "keep_settings": True, "start_with_windows": False})
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    if then_open and not TEST:
        env = {k: v for k, v in os.environ.items() if k not in ("JARVIS_DATA_DIR", "PYINSTALLER_RESET_ENVIRONMENT")}
        subprocess.Popen([str(target / install.EXE_NAME)], cwd=str(target), env=env, close_fds=True)
    return 0


def _only_one() -> bool:
    """Setup opened twice (a second double-click while the first is still starting): the second one goes away."""
    if TEST:
        return True
    import ctypes
    _only_one.handle = ctypes.windll.kernel32.CreateMutexW(None, False, "PersonalAssistantSetup")        # type: ignore[attr-defined]
    return ctypes.windll.kernel32.GetLastError() != 183


def _splash_off() -> None:
    try:
        import pyi_splash                         # the picture shown while Setup unpacks itself (build.py)
        pyi_splash.close()
    except Exception:
        pass


def main() -> None:
    args = sys.argv[1:]
    if "--check" in args:
        _splash_off()
        return selfcheck(Path(args[args.index("--check") + 1]))
    if "--silent" in args or "/S" in args:
        _splash_off()
        sys.exit(silent(Path(args[args.index("--dir") + 1]) if "--dir" in args else DEFAULT_DIR, "--open" in args))
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PersonalAssistant.Setup")
    except Exception:
        pass
    if not _only_one():
        _splash_off()
        return
    if not install.webview2():
        _splash_off()
        install.need_webview2(f"{APP_NAME} Setup")
        return
    threading.Thread(target=clean_leftovers, daemon=True).start()
    import webview
    api = Api()
    width, height = window_size()
    theme = saved_theme()
    html = (HERE / "setup.html").read_text(encoding="utf-8").replace('<html lang="en">', f'<html lang="en" data-saved="{theme}">', 1)
    api._window = webview.create_window(f"{APP_NAME} Setup", html=html, js_api=api, width=width, height=height,
                                       min_size=(480, 380), resizable=True, background_color="#EEF2F6" if theme == "light" or theme == "system" and windows_light() else "#05080C")
    api._window.events.closing += api.may_close
    api._window.events.shown += _splash_off
    webview.start(gui="edgechromium", private_mode=True)


if __name__ == "__main__":
    main()
