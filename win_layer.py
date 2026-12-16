"""Windows games on a Mac, without Rosetta: started through a translation layer kept in ~/Ultra-Front-End/Windows.

The app neither builds nor downloads the layer: it uses the folder when it is there, and nothing here runs without it.
What the folder holds:
  wine/       a Wine for Apple Silicon that runs 64-bit Windows programs (wine/bin/wine)
  prefix/     its Windows folder (drive_c and so on); Steam for Windows inside it, when games need Steam
  libs/       libraries Wine loads (optional)
  vulkan/     the graphics driver's *.json (optional)
  tools/      small Windows helpers (optional: closewin.exe closes a window by its title)
  layer.json  optional: {"user": the name Windows knows the user by, "env": {...}, "steamEnv": {...}, "steamArgs": [...]}
A graphics DLL in the prefix that has its original kept beside it (name.dll.wine) is a replacement: it is the one loaded.
Only 64-bit games run; a 32-bit one is refused with a message before anything starts.
"""
import glob
import json
import os
import re
import subprocess
import threading
import time

ROOT = os.path.join(os.path.expanduser("~"), "Ultra-Front-End", "Windows")
T = lambda s, **kw: s.format(**kw) if kw else s  # (server.py puts its own in: the page's language)

# no browser sandbox (its helper can't start here), pages drawn without the graphics card, no main window
STEAM_ARGS = ["-no-cef-sandbox", "-cef-disable-gpu", "-silent"]
# Steam's pages rewrite their own code as they run: the translator checks for that, or the pages stop with an error
# (and Steam loads Wine's own graphics DLLs, not the games' replacements: it draws its pages without the graphics card)
STEAM_ENV = {"FEX_SMCCHECKS": "full", "WINEDLLOVERRIDES": "mscoree,mshtml,winedbg.exe="}
GAME_ENV = {"VKD3D_FEATURE_LEVEL": "12_0",
            "VKD3D_DISABLE_EXTENSIONS": "VK_EXT_swapchain_maintenance1,VK_KHR_swapchain_maintenance1,VK_KHR_present_wait,"
                                        "VK_KHR_present_id,VK_KHR_present_wait2,VK_KHR_present_id2,VK_KHR_maintenance7"}
STEAM_WAIT = 600  # seconds for Steam to start and sign in (two minutes on a quiet Mac, over seven measured on a busy one)
STEAM_IDLE = 1800  # Steam started here is closed this long after the last game ended: starting it again is the slow part
PLAYING = set()
STARTED = [False]  # Steam was started by the app (one it didn't start is left alone)
IDLE = [0]
LOCK = threading.Lock()


class LayerError(ValueError):
    pass


def wine():
    return os.path.join(ROOT, "wine", "bin", "wine")


def prefix():
    return os.path.join(ROOT, "prefix")


def steam_root():
    return os.path.join(prefix(), "drive_c", "Program Files (x86)", "Steam")


def here():
    return os.access(wine(), os.X_OK) and os.path.isdir(os.path.join(prefix(), "drive_c"))


def settings():
    try:
        with open(os.path.join(ROOT, "layer.json"), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def overrides():
    """Which DLLs are loaded from where: Wine's own, except the replacements put in the prefix (see the top)."""
    names = sorted(os.path.basename(p)[:-len(".dll.wine")] for p in glob.glob(os.path.join(prefix(), "drive_c", "windows", "system32", "*.dll.wine")))
    names = [n for n in names if re.fullmatch(r"[\w.-]+", n)]
    return ";".join(["mscoree,mshtml,winedbg.exe=", *([",".join(names) + "=n"] if names else []), "gameoverlayrenderer64,gameoverlayrenderer=d"])


def env(extra=None, key="env"):
    """The variables a program in the layer starts with: only these, nothing of the app's own."""
    s = settings()
    e = {"HOME": os.path.expanduser("~"), "USER": str(s.get("user") or os.environ.get("USER") or "user"), "LANG": "en_US.UTF-8",
         "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": os.environ.get("TMPDIR") or "/tmp", "WINEPREFIX": prefix(),
         "WINEDEBUG": "-all", "WINEDLLOVERRIDES": overrides(), "HADRON_DISABLE_LSTEAMCLIENT": "1"}
    if os.path.isdir(os.path.join(ROOT, "libs")):
        e["DYLD_FALLBACK_LIBRARY_PATH"] = os.path.join(ROOT, "libs")
    drivers = sorted(glob.glob(os.path.join(ROOT, "vulkan", "*.json")))
    if drivers:
        e["VK_DRIVER_FILES"] = ":".join(drivers)
    e.update(extra or {})
    for k, v in (s.get(key) if isinstance(s.get(key), dict) else {}).items():
        if isinstance(k, str) and isinstance(v, (str, int, float)) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            e[k] = str(v)
    return e


def run(args, cwd=None, extra=None, key="env"):
    return subprocess.Popen([wine(), *args], cwd=cwd or prefix(), env=env(extra, key), stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def bits(exe):
    """32 or 64 for a Windows program, 0 when it isn't one."""
    try:
        with open(exe, "rb") as f:
            head = f.read(4096)
        pe = int.from_bytes(head[0x3C:0x40], "little")
        if head[:2] != b"MZ" or head[pe:pe + 4] != b"PE\0\0":
            return 0
        return {0x14C: 32, 0x8664: 64, 0xAA64: 64}.get(int.from_bytes(head[pe + 4:pe + 6], "little"), 0)
    except (OSError, ValueError):
        return 0


def program(rec):
    """A game's program and the folder it starts in, from its record {dir, exe, cwd}: checked before anything starts."""
    exe = os.path.join(rec["dir"], *str(rec["exe"]).split("/"))
    cwd = os.path.join(rec["dir"], *str(rec.get("cwd") or "").split("/")) if rec.get("cwd") else os.path.dirname(exe)
    inside = os.path.realpath(rec["dir"]) + os.sep
    if not os.path.isfile(exe) or not os.path.realpath(exe).startswith(inside) or not (os.path.realpath(cwd) + os.sep).startswith(inside):
        raise LayerError(T("The game's program is missing. Install it again"))
    kind = bits(exe)
    if kind == 32:
        raise LayerError(T("This is a 32-bit Windows game. Those can't run on a Mac yet"))
    if not kind:
        raise LayerError(T("The game's program isn't a Windows program"))
    return exe, cwd


# ---------------------------------------------------------------- Steam for Windows, which most Steam games need running
def steam_alive():
    try:
        out = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return any(re.match(r"(?i)(?:[a-z]:\\.*\\)?steam\.exe(?:\s|$)", line.strip()) for line in out.splitlines())


def steam_log():
    return os.path.join(steam_root(), "logs", "connection_log.txt")


def log_size():
    try:
        return os.path.getsize(steam_log())
    except OSError:
        return 0


def signed_in(since=0):
    """Steam's own log says it is signed in (its newest state, in what was written after `since` bytes)."""
    try:
        with open(steam_log(), "rb") as f:
            size = f.seek(0, 2)
            f.seek(since if since <= size else 0)  # (a new log: from its start)
            if size - f.tell() > 200_000:
                f.seek(size - 200_000)
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return False
    states = re.findall(r"\] \[(Logged On|Logged Off|Connecting|Connected|Logging On|Offline)[,\]]", text)
    return bool(states) and states[-1] == "Logged On"


def tidy():
    """Steam's service is a 32-bit program, which can't run here: Steam says so in a box, which is closed for the user."""
    tool = os.path.join(ROOT, "tools", "closewin.exe")
    if not os.path.isfile(tool):
        return

    def close():
        for gap in (3, 7, 15):
            time.sleep(gap)
            try:
                run([tool, "Steam Service Error"]).wait(30)
            except (OSError, subprocess.SubprocessError):
                return
    threading.Thread(target=close, daemon=True).start()


def ensure_steam(step=lambda text: None):
    """Steam for Windows running and signed in, started if need be. Raises LayerError when it doesn't get there."""
    if not os.path.isfile(os.path.join(steam_root(), "steam.exe")):
        return  # (a layer without Steam: the game starts by itself)
    with LOCK:
        IDLE[0] += 1  # (a game is on its way: Steam isn't closed for being idle)
        if steam_alive() and signed_in():
            return
        s = settings()
        args = [str(a) for a in s["steamArgs"]] if isinstance(s.get("steamArgs"), list) else STEAM_ARGS
        for _ in range(2):  # (its first start after a change can end by itself: once more)
            mark, began = 0, time.time()
            if not steam_alive():
                mark = log_size()
                step(T("Starting Steam for Windows games. This takes a couple of minutes."))
                run(["steam.exe", *args], steam_root(), STEAM_ENV, "steamEnv")
                STARTED[0] = True
                time.sleep(5)
            else:
                step(T("Waiting for Steam to sign in."))
            while time.time() - began < STEAM_WAIT:
                if signed_in(mark):
                    tidy()
                    return
                if not steam_alive() and time.time() - began > 20:
                    break
                time.sleep(2)
            else:
                break
        raise LayerError(T("Steam for Windows games didn't sign in. Press Play to try again"))


def stop_steam():
    if os.path.isfile(os.path.join(steam_root(), "steam.exe")) and steam_alive():
        run(["steam.exe", "-shutdown"], steam_root(), STEAM_ENV, "steamEnv")
    STARTED[0] = False


def game_ended(appid):
    """A Windows game ended. Steam for Windows stays open while the app is: starting it again takes minutes."""
    PLAYING.discard(int(appid))


def warm():
    """Starts Steam for Windows in the background when there are Windows games here, so Play doesn't wait for it
    (it takes minutes to start and sign in). Quiet: a start that fails is tried again by Play."""
    def go():
        try:
            if glob.glob(os.path.join(steam_root(), "steamapps", "appmanifest_*.acf")):
                ensure_steam()
        except Exception:
            pass
    threading.Thread(target=go, daemon=True).start()


def start(appid, rec, extra=()):
    """Starts a game's Windows program in the layer and returns its process."""
    exe, cwd = program(rec)
    for d in dict.fromkeys([rec["dir"], cwd]):  # (the game's Steam part reads this where it starts: it runs itself, not through Steam)
        try:
            if not os.path.exists(os.path.join(d, "steam_appid.txt")):
                with open(os.path.join(d, "steam_appid.txt"), "w") as f:
                    f.write(f"{int(appid)}\n")
        except (OSError, ValueError):
            pass
    name = os.path.relpath(exe, cwd).replace("/", "\\")
    proc = run([name, *str(rec.get("args") or "").split(), *extra], cwd, {**GAME_ENV, "SteamAppId": str(int(appid)), "SteamGameId": str(int(appid))})
    PLAYING.add(int(appid))
    return proc
