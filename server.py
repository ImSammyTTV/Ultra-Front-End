"""Local helper for the game frontend.

Scans game libraries (Steam install, linked Steam/Epic accounts, folders the user adds),
serves the UI in app/, serves cover art, and launches games. Listens on 127.0.0.1 only.

Run: python server.py [--auto-exit]   then open http://127.0.0.1:8137
User data (libraries, accounts, play log) lives in data/ and is never committed.
"""
import concurrent.futures
import functools
import base64
import http.client
import glob
import hashlib
import html
import json
import math
import os
import re
import calendar
import datetime
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

# Run as Game Frontend.exe, data/ sits beside the exe; app/ and metadata/ beside it win over the exe's own copies (so edits show without a rebuild)
ROOT = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
BUNDLE = getattr(sys, "_MEIPASS", ROOT)


def shipped(name):
    here = os.path.join(ROOT, name)
    return here if os.path.isdir(here) else os.path.join(BUNDLE, name)


# Games made with SDL (Hades II, many ports and emulators) minimize when they lose the focus, which the in-game menu takes:
# every program started from here is told not to (Steam too, when started from here, and so its games). A value you set
# yourself stays.
os.environ.setdefault("SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS", "0")
# Everything in one place on Windows: C:\Ultra-Front-End\App (Setup), \ROMs (a new ROMs folder) and \Emulators (installs)
UFE_HOME = os.path.join((os.environ.get("SystemDrive") or "C:") + os.sep, "Ultra-Front-End")
EMU_HOME = os.path.join(UFE_HOME, "Emulators")
OLD_EMU_HOME = os.path.join(os.path.expanduser("~"), "Emulators")  # where installs went before 1.2.5
if not getattr(subprocess.Popen.__init__, "no_window", False):
    # No console window flashing over the frontend or a game: a child started with no flags of its own (subprocess.run and
    # check_output too) gets CREATE_NO_WINDOW. One that sets any (DETACHED_PROCESS, CREATE_NEW_CONSOLE...) keeps them.
    # frontend.py and hud.py are covered too: frontend.py imports this before it starts anything, and hud is imported from here.
    _popen_init = subprocess.Popen.__init__

    def _popen_no_window(self, *args, **kwargs):
        if len(args) < 14 and not kwargs.get("creationflags"):  # (args[13] is creationflags given by position: left alone)
            kwargs["creationflags"] = 0x08000000
        _popen_init(self, *args, **kwargs)

    _popen_no_window.no_window = True
    subprocess.Popen.__init__ = _popen_no_window
APP = shipped("app")


# ---------- language ----------
# The page says which language it shows (the X-Lang header on its requests, and its first ask for /api/lang.js). What the
# helper words for it (errors, notes, statuses) comes from the page's own dictionaries, app/lang/<code>.json, written in
# English as T("...") and staying English where a dictionary has no entry. Text that is kept or compared (a cache on disk,
# a name the page checks) stays English, marked N("..."), and is translated where it's shown. Log text stays English.
LANGS = ("en", "es", "pt-BR", "fr", "de")
UI_LANG = ["en"]  # the language the page last reported ("xx": every text accented and in brackets, to test with)
_DICTS = {}
_PSEUDO = str.maketrans("acdegilnorstuyzACEINOSU", "åçďéğïľñöŕšţüýžÅÇÉÏÑÖŠÜ")


def windows_language():
    """Windows' display language, as one of LANGS (English for any other)."""
    try:
        import ctypes
        primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
    except (AttributeError, OSError):
        return "en"
    return {0x0A: "es", 0x16: "pt-BR", 0x0C: "fr", 0x07: "de"}.get(primary, "en")


def lang_dict(code):
    """A language's translations (the filled-in entries of app/lang/<code>.json), read once."""
    if code not in _DICTS:
        try:
            with open(os.path.join(APP, "lang", code + ".json"), encoding="utf-8") as f:
                _DICTS[code] = {k: v for k, v in json.load(f).items() if isinstance(k, str) and isinstance(v, str) and v}
        except (OSError, ValueError):
            _DICTS[code] = {}
    return _DICTS[code]


def Tv(text, **values):
    """Text in the page's language, its {placeholders} filled in. T() is the same, for a literal (tools/lang_check.py reads those)."""
    lang = UI_LANG[0]
    if lang == "xx":  # (placeholders and tags left as they are)
        text = "[" + "".join(p if i % 2 else p.translate(_PSEUDO) for i, p in enumerate(re.split(r"(\{\w+\}|<[^>]*>)", text))) + "]"
    elif lang != "en":
        text = lang_dict(lang).get(text, text)
    return re.sub(r"\{(\w+)\}", lambda m: str(values[m[1]]) if m[1] in values else m[0], text) if values else text


T = Tv


def Tn(n, one, other, **values):
    """One or many: Tn(n, "{n} game", "{n} games"). French and Brazilian Portuguese count 0 as one."""
    return Tv(one if n == 1 or (n == 0 and UI_LANG[0] in ("fr", "pt-BR")) else other, n=n, **values)


def N(text):
    """Marks English kept as it is (stored, or compared): it's translated where it's shown, with Tv()."""
    return text


class NoEmulator(ValueError):
    """A game whose console has no emulator: the page offers to set one up (it can't tell from the text, which is translated)."""


# Where the settings in use live, noted in the user's app data, so a new copy of the exe saved somewhere else (a fresh
# download in Downloads) finds them instead of starting over
DATA_NOTE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Ultra Front End", "settings-folder.txt")


def set_up_in(folder):
    """Whether a data folder holds a finished setup."""
    try:
        with open(os.path.join(folder, "config.json"), encoding="utf-8") as f:
            return bool((json.load(f).get("profile") or {}).get("setupDone"))
    except (OSError, ValueError, AttributeError):
        return False


def note_data_folder(folder):
    if getattr(sys, "frozen", False) and "--port" not in sys.argv and set_up_in(folder):  # (not a test copy's)
        try:
            os.makedirs(os.path.dirname(DATA_NOTE), exist_ok=True)
            with open(DATA_NOTE, "w", encoding="utf-8") as f:
                f.write(os.path.abspath(folder))
        except OSError:
            pass


def older_copy_data(here):
    """The settings of a copy from before 1.1.4 (which noted nowhere where they were): a set-up data folder beside an
    UltraFrontEnd exe in Downloads, the Desktop or Documents, or one folder down. The most recently used one wins, so a person
    moving from an old download to the installed app keeps everything."""
    home, found = os.path.expanduser("~"), []
    for base in (os.path.join(home, d) for d in ("Downloads", "Desktop", "Documents")):
        try:
            subs = [base] + [os.path.join(base, n) for n in os.listdir(base) if os.path.isdir(os.path.join(base, n))][:200]
        except OSError:
            continue
        for folder in subs:
            data = os.path.join(folder, "data")
            if os.path.normcase(os.path.abspath(data)) == os.path.normcase(os.path.abspath(here)) or not set_up_in(data):
                continue
            try:
                if any(n.lower().startswith(("ultrafrontend", "ultra front end", "game frontend")) and n.lower().endswith(".exe") for n in os.listdir(folder)):
                    found.append((os.path.getmtime(os.path.join(data, "config.json")), data))
            except OSError:
                pass
    return max(found)[1] if found else None


def data_folder():
    """Beside the exe, so a copy and its settings stay together, unless Windows won't let it write there (Program Files):
    then the user's own app data. A copy with no finished setup beside it uses the settings the last copy used, when they
    still exist (the same person with a new download)."""
    here = os.path.join(ROOT, "data")
    if getattr(sys, "frozen", False) and "--port" not in sys.argv and not set_up_in(here):
        try:
            with open(DATA_NOTE, encoding="utf-8") as f:
                before = f.read().strip()
        except OSError:
            before = ""
        if before and os.path.normcase(os.path.abspath(before)) != os.path.normcase(os.path.abspath(here)) and set_up_in(before):
            return before
        if not before:  # no note: copies before 1.1.4 never wrote one. Their settings are beside the old download
            found = older_copy_data(here)
            if found:
                return found
    try:
        import tempfile
        os.makedirs(here, exist_ok=True)
        tempfile.TemporaryFile(dir=here).close()
        return here
    except OSError:
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Ultra Front End", "data")


DATA = data_folder()
note_data_folder(DATA)
PORT = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8137  # --port: a second copy for testing
# This copy's build, noted at start: an update swaps the exe while the old build can still be running in the tray
SELF_FILE = sys.executable
BUILD = "%d-%d" % (int(os.path.getmtime(SELF_FILE)), os.path.getsize(SELF_FILE)) if getattr(sys, "frozen", False) else "source"
QUIT = [lambda: os._exit(0)]  # how this helper leaves when a newer build takes over; Game Frontend.exe takes its tray icon down too
VERSION = "1.2.17"  # the release this is; tools/release.py publishes it as tag v<VERSION>
UPDATE_REPO = "ImSammyTTV/Ultra-Front-End"  # whose GitHub releases a copy of the exe keeps itself current from
os.makedirs(DATA, exist_ok=True)


# ---------------------------------------------------------------- storage
OVERRIDES_LOCK = threading.RLock()  # around each read-change-write of overrides.json (your renames, art, hidden games)
KEEP = {"config.json", "accounts.json", "overrides.json", "playlog.json", "sessions.json"}  # files with a .bak copy
# Profiles: the first one is the data folder itself, as it always was (its files, config.json's "profile", avatar.*). Each
# other one has its own copy of these files in profiles/<id>, with its name, icon and time zone in profile.json there and
# its picture beside it; profiles.json lists them and says which is in use. Everything else is shared by all of them.
PROFILE_FILES = {"accounts.json", "overrides.json", "playlog.json", "sessions.json", "filters.json", "first-seen.json",  # accounts, favourites and the rest, play time, saved filters, when each game first showed up
                 "steam-owned-cache.json", "wishlist-seen.json", "discover-cache.json", "prices-cache.json"}  # what came from those accounts
PROFILE = {"id": "", "gen": 0}  # the profile in use ("" the first) and how many times that has changed since the start
PINNED = threading.local()  # files: {profile file: (folder, when)} this thread last read, so its write goes back there (store)


def profile_folder(pid):
    """DATA for the first profile (""), profiles/<id> for another. An id is eight hex digits, checked here, so no id that
    comes with a request can name a folder anywhere else."""
    if not pid:
        return DATA
    if not isinstance(pid, str) or not re.fullmatch(r"[0-9a-f]{8}", pid):
        raise ValueError(T("There's no such profile"))
    return os.path.join(DATA, "profiles", pid)


def data_dir(name):
    return profile_folder(PROFILE["id"]) if name in PROFILE_FILES else DATA


def load(name, default, folder=None):
    """The saved file, or default when there is none yet. A file another program briefly holds (antivirus, OneDrive) is
    read again; one that is damaged (a power cut mid-write) falls back to its .bak copy. For the settings files a file
    that still can't be read raises instead of reading as empty, so nothing stores the defaults over the real settings.
    A profile's own files come from the profile in use, or from `folder` (see profile_folder)."""
    if folder is None:
        folder = data_dir(name)
        if name in PROFILE_FILES:
            PINNED.__dict__.setdefault("files", {})[name] = (folder, time.monotonic())
    path = os.path.join(folder, name)
    for attempt in range(10):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return default
        except PermissionError:
            time.sleep(0.1)
        except (OSError, ValueError):
            break
    try:
        with open(path + ".bak", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    if name in KEEP and os.path.exists(path):
        raise OSError(T("Couldn't read {name}", name=name))
    return default


STORE_LOCK = threading.Lock()
CONFIG_LOCK = threading.RLock()  # around a read-change-write of config.json from a background job


def secrets_equal(a, b):
    import hmac
    return hmac.compare_digest(str(a), str(b))


def store(name, obj, folder=None):
    # Each write gets its own temp file (lookups for several games finish at once), and Windows briefly refuses the
    # swap while another thread is reading the file, so it retries instead of failing the whole request.
    # A profile's file this thread read in the last ten minutes goes back to the folder it came from: a read-change-write
    # that a profile switch lands in the middle of finishes in the profile it began in, never in the next one's file.
    if folder is None:
        pin = PINNED.__dict__.setdefault("files", {}).pop(name, None)
        folder = pin[0] if pin and time.monotonic() - pin[1] < 600 else data_dir(name)
    path = os.path.join(folder, name)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with STORE_LOCK:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=1)
            f.flush()
            os.fsync(f.fileno())  # on disk before it replaces the old file, so a power cut can't leave it empty
        if name in KEEP and os.path.exists(path):
            try:
                shutil.copyfile(path, path + ".bak")
            except OSError:
                pass
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 19:
                    os.remove(tmp)
                    raise
                time.sleep(0.05)


def profile_ids():
    """The other profiles' ids, oldest first (the first profile, "", isn't listed): only those whose folder is there."""
    listed = load("profiles.json", {})
    listed = listed.get("profiles") if isinstance(listed, dict) else None
    return [p for p in listed or [] if isinstance(p, str) and re.fullmatch(r"[0-9a-f]{8}", p) and os.path.isdir(profile_folder(p))]


# The app opens on the profile used last
PROFILE["id"] = next((p for p in profile_ids() if p == load("profiles.json", {}).get("active")), "")


DEFAULT_CONFIG = {"guideOpens": True, "startup": "background", "steamLocal": True, "onlineCovers": True, "showUninstalled": True, "artBackground": False, "showScore": True, "scoreSteam": True, "scoreUsers": True, "scoreOpenCritic": True, "libraries": [],
                  "eaLocal": True, "ubisoftLocal": True, "battlenetLocal": True}


def config():
    return {**DEFAULT_CONFIG, **load("config.json", {})}


def setup_pending():
    """True until the first-run setup guide is finished (its privacy step comes before any of this): the optional online
    lookups wait for it, so nothing is sent before the person has seen what is."""
    return not (config().get("profile") or {}).get("setupDone")


def wait_for_setup():
    """For the background threads that start with the helper: sleep until setup is done, then carry on (no restart needed)."""
    while setup_pending():
        time.sleep(3)


# ---------------------------------------------------------------- helpers
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) GameFrontend/0.1"


NET_DOWN = [0.0]  # the last time a site couldn't be reached at all (no internet, DNS, a timeout)


def http_json(url, data=None, headers=None, timeout=15):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.URLError as e:
        if not isinstance(e, urllib.error.HTTPError):
            NET_DOWN[0] = time.time()
        raise
    except (http.client.HTTPException, ConnectionError, TimeoutError) as e:
        NET_DOWN[0] = time.time()
        # the connection dropped part way (reset, cut off, timed out reading): the same "couldn't reach it" every caller handles
        raise urllib.error.URLError(e) from e


def offline(e):
    """True for "couldn't reach the site" (no internet, DNS, timeout), not for the site answering with an error."""
    return isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError)


NET_ERRORS = (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError)


def fail_text(name, e):
    """(kind, one plain sentence) for a request to `name` that failed, never the exception's own text: that can carry a
    URL with a key in it. kind: "expired" (the sign-in isn't accepted any more), "offline" or "error". Epic and GOG
    answer 400 when a saved sign-in has run out, so for them that means expired too."""
    code = e.code if isinstance(e, urllib.error.HTTPError) else 0
    if code in (401, 403) or (code == 400 and name in ("Epic", "GOG")):
        return "expired", T("Sign-in expired. Reconnect it in Settings \u203a Accounts.")
    if code == 429:
        return "error", T("{name} asked for a short break. Try again in a few minutes.", name=name)
    if code >= 500:
        return "error", T("{name} is having problems right now. Try again later.", name=name)
    if code:
        return "error", T("{name} turned the request down. Try again later.", name=name)
    if isinstance(getattr(e, "reason", e), TimeoutError):
        return "offline", T("{name} took too long to answer. Check your connection.", name=name)
    if isinstance(e, NET_ERRORS):
        return "offline", T("Couldn't reach {name}. Check your connection.", name=name)
    return "error", T("{name} sent something unexpected. Try again later.", name=name)


# How each account's last use went, for its row in Settings > Accounts and one toast when it fails. Kept in memory only
# (the next use says again); kind: "ok", "expired" (the sign-in or key isn't accepted), "offline" or "error".
ACCOUNT_NAMES = {"steam": "Steam", "epic": "Epic", "gog": "GOG", "sgdb": "SteamGridDB", "itad": "IsThereAnyDeal", "ra": "RetroAchievements"}
ACCOUNT_STATUS = {}  # account -> {"kind", "text" (plain, no time), "at" (when), "stale" (an older list is shown)}


def note_account(acc, e=None, key=None, stale=False):
    """Records how an account's latest request went: fine (e is None) or why not, never in the exception's own words. `key`:
    the key it was made with, and a key that isn't the saved one (one being tried before it is saved) says nothing about the account."""
    if key is not None:
        try:
            if (load("accounts.json", {}, profile_folder(PROFILE["id"])).get(acc) or {}).get("key") != key:
                return
        except OSError:
            return
    kind, text = ("ok", "") if e is None else fail_text(ACCOUNT_NAMES[acc], e)
    if acc in ("sgdb", "itad", "ra") and kind == "error" and isinstance(e, urllib.error.HTTPError) and 400 <= e.code < 500 and e.code != 429:
        return  # the service turned down one request (no such game, say), not the account
    if kind == "expired":
        text = T("Sign-in expired") if acc in ("epic", "gog") else T("Key refused")
    elif kind == "offline":
        text = T("Couldn't reach {name}", name=ACCOUNT_NAMES[acc])
    ACCOUNT_STATUS[acc] = {"kind": kind, "text": text, "at": int(time.time()), "stale": stale}


def account_failed(acc):
    s = ACCOUNT_STATUS.get(acc)
    return s if s and s["kind"] != "ok" else None


def account_toasts():
    """{account: the sentence for its toast} for each account whose last use failed."""
    out = {}
    for acc in list(ACCOUNT_STATUS):
        s = account_failed(acc)
        if s:
            name = ACCOUNT_NAMES[acc]  # (worded whole, not from the row's text: that is in the language of the moment it failed)
            out[acc] = ((T("{name} sign-in expired: reconnect in Settings \u203a Accounts", name=name) if acc in ("epic", "gog")
                         else T("{name} key refused: reconnect in Settings \u203a Accounts", name=name)) if s["kind"] == "expired"
                        else T("Couldn't reach {name}. Check your connection.", name=name) if s["kind"] == "offline" else s["text"])
    return out


def read(path, limit=None):
    """A text file; with `limit`, only its first `limit` characters (for files that aren't ours to trust the size of)."""
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read(limit)


def vdf(text):
    """Parse Valve's text KeyValues format into nested dicts."""
    root, stack, key = {}, [], None
    cur = root
    for m in re.finditer(r'"((?:\\.|[^"\\])*)"|([{}])', text):
        if m.group(2) == "{":
            new = {}
            cur[key] = new
            stack.append(cur)
            cur, key = new, None
        elif m.group(2) == "}":
            cur = stack.pop() if stack else root
        elif key is None:
            key = m.group(1)
        else:
            cur[key] = m.group(1).replace("\\\\", "\\")
            key = None
    return root


def ci(d, *path):
    """Case-insensitive nested dict lookup."""
    for p in path:
        if not isinstance(d, dict):
            return None
        d = next((v for k, v in d.items() if isinstance(k, str) and k.lower() == p.lower()), None)  # (vdf() can make a key None from a broken file)
    return d


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def open_target(target):
    """Open a link, folder or file with the system (steam:// links start games)."""
    os.startfile(target)


def open_link(target):
    """A page the user works in (sign-in, key page, shop): a web address goes through open_browser so the controller can drive
    the browser as a mouse and it comes to the front; anything else (steam://, folders) uses open_target."""
    if target.lower().startswith(("http://", "https://")):
        return open_browser(target)
    open_target(target)


def gid(prefix, value):
    return prefix + "-" + hashlib.sha1(value.lower().encode()).hexdigest()[:12]


IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")


def find_image(folders, stems):
    stems = {s.lower() for s in stems}
    for folder in folders:
        try:
            for name in os.listdir(folder):
                stem, ext = os.path.splitext(name.lower())
                if ext in IMG_EXT and stem in stems:
                    return os.path.join(folder, name)
        except OSError:
            pass
    return None


# Local art files the UI may fetch, by game id. Rebuilt on every scan so /api/art only serves known files: the old
# entries stay until the scan is done (emptied at the start, a cover asked for mid-scan was "not found" and stayed a
# name card), then the ones the scan didn't see again go.
ART, ART_SEEN = {}, set()


def local_art(game_id, path):
    ART[game_id] = path
    ART_SEEN.add(game_id)
    return f"/api/art/{game_id}?v={int(os.path.getmtime(path))}"


# Animated covers from SteamGridDB can be huge (animated PNG or WebP of 15-50 MB, up to 170 full-size frames): one takes
# seconds to load and decode, so a cover that only animates while it's selected never got going. Each gets a light copy
# made once, sized for the tiles: animated WebP, 400 px wide, at most 20 frames a second and 150 frames. A cover is only
# offered as animated once its light copy exists (scan), so the originals are never played; the files are kept as they are.
LIGHT_W, LIGHT_FRAMES, LIGHT_MS = 400, 150, 50
LIGHT_VERSION = 2  # raised when the copies are made differently, so they're made again
LIGHT_LOCK = threading.Lock()
LIGHT_TODO = []
LIGHT_FAILED = set()


def light_anim_path(src):
    st = os.stat(src)
    tag = hashlib.sha1(f"{os.path.abspath(src)}|{st.st_size}|{int(st.st_mtime)}|{LIGHT_VERSION}".encode()).hexdigest()[:16]
    return os.path.join(DATA, "art", "playing", f"{tag}.webp")


def light_anim(src):
    """The light copy of an animated cover if it's ready, else None, after asking for it to be made."""
    try:
        out = light_anim_path(src)
    except OSError:
        return None
    if os.path.isfile(out):
        return out
    with LIGHT_LOCK:
        if src not in LIGHT_TODO and src not in LIGHT_FAILED:
            LIGHT_TODO.append(src)
            if len(LIGHT_TODO) == 1:
                threading.Thread(target=light_anim_worker, daemon=True).start()
    return None


def light_anim_worker():
    made, last_scan = 0, time.time()
    while True:
        with LIGHT_LOCK:
            if not LIGHT_TODO:
                if made:
                    threading.Thread(target=scan, daemon=True).start()  # the new ones show as animated
                    prune_light()
                return
            src = LIGHT_TODO[0]
        if made and time.time() - last_scan > 60:  # a long batch: what's ready so far shows now and then
            made, last_scan = 0, time.time()
            threading.Thread(target=scan, daemon=True).start()
        try:
            make_light_anim(src, light_anim_path(src))
            made += 1
        except Exception:
            LIGHT_FAILED.add(src)  # (the original is served instead)
            log_error()
        with LIGHT_LOCK:
            LIGHT_TODO.remove(src)


def prune_light():
    """Light copies no animated cover uses any more (a changed cover, older settings) are deleted. Any profile's cover counts."""
    keep = set()
    for o in (o for p in ["", *profile_ids()] for o in load("overrides.json", {}, profile_folder(p)).values()):
        f = o.get("coverStill") and o.get("cover") and os.path.join(ART_DIR, o["cover"])
        if f and os.path.isfile(f):
            keep.add(os.path.normcase(light_anim_path(f)))
    for f in glob.glob(os.path.join(DATA, "art", "playing", "*.webp")):
        if os.path.normcase(f) not in keep:
            try:
                os.remove(f)
            except OSError:
                pass


def make_light_anim(src, out):
    from PIL import Image, ImageSequence
    with Image.open(src) as im:
        size = (LIGHT_W, max(1, round(im.height * LIGHT_W / im.width)))
        frames, times = [], []
        try:
            for frame in ImageSequence.Iterator(im):
                frame.load()  # (a WebP frame's duration is only known once it's loaded)
                ms = float(frame.info.get("duration") or im.info.get("duration") or 40)
                if frames and times[-1] < LIGHT_MS:  # too soon after the last one kept: this frame's time joins it
                    times[-1] += ms
                    continue
                frames.append(frame.convert("RGBA").resize(size, Image.LANCZOS))
                times.append(ms)
        except (OSError, EOFError):  # a file cut short (a download that didn't finish): the frames it has
            if len(frames) < 2:
                raise
        if len(frames) > LIGHT_FRAMES:  # a long loop: frames spread evenly over it, the timing kept
            target, kept, kept_ms = sum(times) / LIGHT_FRAMES, [], []
            for frame, ms in zip(frames, times):
                if kept_ms and kept_ms[-1] < target:
                    kept_ms[-1] += ms
                    continue
                kept.append(frame)
                kept_ms.append(ms)
            frames, times = kept, kept_ms
        times = [max(20, round(t)) for t in times]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    part = out + ".part"
    frames[0].save(part, "WEBP", save_all=True, append_images=frames[1:], duration=times, loop=0, quality=75, method=4)
    os.replace(part, out)


# ---------------------------------------------------------------- Steam
def steam_path():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            p = os.path.normpath(winreg.QueryValueEx(k, "SteamPath")[0])
            return p if os.path.isdir(p) else None
    except OSError:
        return None


STEAM_SKIP = re.compile(r"redistributable|proton|steam linux runtime|steamvr|dedicated server|\bsdk\b|soundtrack|steamworks|wallpaper engine", re.I)
STEAM_CDN = "https://cdn.cloudflare.steamstatic.com/steam/apps/{}/library_600x900_2x.jpg"


def steam_cover(appid):
    sp = steam_path()
    if sp:
        cache = os.path.join(sp, "appcache", "librarycache")
        for pat in (f"{appid}/*/library_capsule.jpg", f"{appid}/library_600x900.jpg", f"{appid}/*/library_600x900.jpg", f"{appid}_library_600x900.jpg"):
            hits = glob.glob(os.path.join(cache, pat))
            if hits:
                return local_art(f"steam-{appid}", hits[0])
    return STEAM_CDN.format(appid)


def steam_game(appid, name, installed, minutes=0, last=0):
    return {"id": f"steam-{appid}", "appid": str(appid), "title": name, "group": "Steam", "source": "Steam", "installed": installed,
            "minutes": int(minutes or 0), "lastPlayed": int(last or 0), "cover": steam_cover(appid),
            "launch": {"type": "uri", "uri": f"steam://rungameid/{appid}" if installed else f"steam://install/{appid}"}}


STEAM_ASSETS = "https://shared.steamstatic.com/store_item_assets/"


def steam_store_art(appids):
    """Tall library art URLs from Steam's store service (newer games keep it under hashed paths). Cached."""
    cache = load("steam-art.json", {})
    missing = [a for a in appids if a not in cache]
    for i in range(0, len(missing), 50):
        chunk = missing[i:i + 50]
        q = json.dumps({"ids": [{"appid": int(a)} for a in chunk], "context": {"language": "english", "country_code": "US"},
                        "data_request": {"include_assets": True}})
        try:
            items = http_json("https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?" + urllib.parse.urlencode({"input_json": q}))["response"].get("store_items", [])
        except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
            break
        for it in items:
            a = it.get("assets") or {}
            fmt, cap = a.get("asset_url_format"), a.get("library_capsule_2x") or a.get("library_capsule")
            cache[str(it.get("appid") or it.get("id"))] = STEAM_ASSETS + fmt.replace("${FILENAME}", cap) if fmt and cap else ""
        for a in chunk:
            cache.setdefault(a, "")
    if missing:
        store("steam-art.json", cache)
    return cache


STEAM_FILE_LIMIT = 8_000_000  # characters read of a file from Steam's own folders (they are a few hundred KB): another program could have put anything there


def whole(v):
    """A whole number from a value in a file that anyone could have edited; 0 for anything else."""
    return int(v) if isinstance(v, str) and v.isdigit() and len(v) < 12 else 0


def steam_users():
    """{SteamID: profile name} of the accounts signed in to Steam on this PC, the latest first. Read from
    config/loginusers.vdf only: the sign-in tokens Steam keeps in its other files are never opened."""
    sp = steam_path()
    if not sp:
        return {}
    try:
        users = ci(vdf(read(os.path.join(sp, "config", "loginusers.vdf"), STEAM_FILE_LIMIT)), "users") or {}
    except OSError:
        return {}
    users = {sid: u for sid, u in users.items() if isinstance(sid, str) and re.fullmatch(r"7656\d{13}", sid) and isinstance(u, dict)}
    latest = sorted(users, key=lambda s: (ci(users[s], "MostRecent") != "1", -whole(ci(users[s], "Timestamp"))))
    return {sid: re.sub(r"[\x00-\x1f]", "", str(ci(users[sid], "PersonaName") or ""))[:40] for sid in latest}


def steam_suggested_id():
    return next(iter(steam_users()), None)


def scan_steam_local():
    sp = steam_path()
    STEAM_PENDING.clear()
    if not sp:
        return []
    libs = [sp]
    try:
        for v in (ci(vdf(read(os.path.join(sp, "steamapps", "libraryfolders.vdf"))), "libraryfolders") or {}).values():
            if isinstance(v, dict) and v.get("path"):
                libs.append(v["path"])
    except OSError:
        pass
    stats = {}
    # A profile other than the first counts only the play time of its own linked Steam account on this PC (the first counts
    # every Steam user's, as before): someone else's isn't theirs. With no Steam account linked, that matches no one.
    # (The first profile linked to this PC's Steam with no key counts its user's alone, too.)
    linked = load("accounts.json", {}).get("steam") or {}
    mine = (PROFILE["id"] or (linked and not linked.get("key"))) and str(int(linked.get("steamid") or 0) - 76561197960265728)
    for cfg in glob.glob(os.path.join(sp, "userdata", "*", "config", "localconfig.vdf")):
        if mine and os.path.basename(os.path.dirname(os.path.dirname(cfg))) != mine:
            continue
        apps = ci(vdf(read(cfg, STEAM_FILE_LIMIT)), "UserLocalConfigStore", "Software", "Valve", "Steam", "apps") or {}
        for appid, a in apps.items():
            if isinstance(a, dict):
                s = stats.setdefault(appid, {"last": 0, "min": 0})
                s["last"] = max(s["last"], whole(ci(a, "LastPlayed")))
                s["min"] = max(s["min"], whole(ci(a, "Playtime")))
    games, seen = [], set()
    for lib in dict.fromkeys(os.path.normcase(os.path.normpath(p)) for p in libs):
        for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            st = ci(vdf(read(acf)), "AppState") or {}
            appid, name = ci(st, "appid"), ci(st, "name")
            if not appid or not name or appid in seen or STEAM_SKIP.search(name):
                continue
            # Steam also keeps a record for a game it hasn't finished installing (queued, a demo or playtest it never
            # downloaded): only the ones flagged fully installed, with their folder there, can start. A game being updated
            # is still installed, though Steam can take that flag off while the update is queued or downloading: it has
            # an update flag (2 needed, 256 running, 512 paused, 1024 started) and depots already installed, which a
            # first download doesn't have yet
            try:
                flags = int(ci(st, "StateFlags") or 0)
            except ValueError:
                flags = 0
            folder = ci(st, "installdir") and os.path.join(lib, "steamapps", "common", ci(st, "installdir"))
            updating = flags & (2 | 256 | 512 | 1024) and bool(ci(st, "InstalledDepots"))
            if not (flags & 4 or updating) or not (folder and os.path.isdir(folder)):
                STEAM_PENDING.add(appid)  # (a game Steam may be downloading: see adopt_steam_installs)
                continue
            seen.add(appid)
            s = stats.get(appid, {})
            games.append(steam_game(appid, name, True, s.get("min"), s.get("last")))
    return games


def resolve_steam_id(text, key):
    text = text.strip()
    m = re.search(r"(7656\d{13})", text)
    if m:
        return m.group(1)
    m = re.search(r"steamcommunity\.com/id/([^/?#]+)", text)
    vanity = m.group(1) if m else text
    r = http_json("https://api.steampowered.com/ISteamUser/ResolveVanityURL/v1/?" + urllib.parse.urlencode({"key": key, "vanityurl": vanity}))["response"]
    if r.get("success") != 1:
        raise ValueError(T("Couldn't find that Steam profile"))
    return r["steamid"]


class StaleScan(Exception):
    """A scan that couldn't ask its service but still has the last good answer: carries those games and why it failed."""
    def __init__(self, games, cause):
        super().__init__(games, cause)
        self.games, self.cause = games, cause


def scan_steam_account(acc):
    """The games on the Steam account. The last good list is kept on disk (the games only, never the key), so a scan with
    no internet doesn't drop the owned-but-not-installed games from the library."""
    q = urllib.parse.urlencode({"key": acc["key"], "steamid": acc["steamid"], "include_appinfo": 1, "include_played_free_games": 1, "format": "json"})
    try:
        games = http_json("https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/?" + q)["response"].get("games", [])
    except (urllib.error.URLError, ValueError, KeyError) as e:
        kept = load("steam-owned-cache.json", {})
        if kept.get("steamid") == acc["steamid"] and kept.get("games"):
            for g in kept["games"]:  # a cover kept from Steam's own folder has to be found again, or its address leads nowhere
                g["cover"] = steam_cover(g["appid"])
            raise StaleScan(kept["games"], e) from e
        raise
    found = [steam_game(str(g["appid"]), g.get("name", f"App {g['appid']}"), False, g.get("playtime_forever"), g.get("rtime_last_played"))
             for g in games if not STEAM_SKIP.search(g.get("name", ""))]
    store("steam-owned-cache.json", {"steamid": acc["steamid"], "games": found})
    return found


# ---------- Steam wishlist: upcoming dates and discounts, for News › Wishlist ----------
WISHLIST = {"at": 0.0, "who": "", "view": None}


def store_country():
    """Windows' two-letter country, so prices are in the local money; US if it can't be asked."""
    import ctypes
    name = ctypes.create_unicode_buffer(8)
    if ctypes.windll.kernel32.GetUserDefaultGeoName(name, 8) and re.fullmatch(r"[A-Z]{2}", name.value):
        return name.value
    return "US"


def wishlist_item(x):
    release, offer, assets = x.get("release") or {}, x.get("best_purchase_option") or {}, x.get("assets") or {}
    fmt = assets.get("asset_url_format") or ""
    soon = bool(release.get("is_coming_soon"))
    hero = assets.get("library_hero_2x") or assets.get("library_hero")  # the wide art; newer games keep it at a path only Steam knows
    # Steam's own marks: 3 is adults-only sexual content, 4 frequent nudity or sexual content
    return {"adult": bool({3, 4} & set(x.get("content_descriptorids") or [])), "hero": STEAM_ASSETS + fmt.replace("${FILENAME}", hero) if fmt and hero else "",
            "appid": str(x.get("appid")), "name": x.get("name") or f"App {x.get('appid')}",
            "image": STEAM_ASSETS + fmt.replace("${FILENAME}", assets.get("header_2x") or assets["header"]) if fmt and assets.get("header") else "",
            "soon": soon, "date": int(release.get("steam_release_date") or 0), "dated": str(release.get("coming_soon_display") or ""),
            "when": str(release.get("custom_release_date_message") or ""),
            "price": str(offer.get("formatted_final_price") or (N("Free") if x.get("is_free") else "")), "was": str(offer.get("formatted_original_price") or ""),
            "off": int(offer.get("discount_pct") or 0)}


def wishlist_order(items):
    """Upcoming games first, soonest first (no date yet: last of them); then the rest, biggest discount first."""
    return sorted(items, key=lambda i: (0, i["date"] or 1 << 62, i["name"].lower()) if i["soon"] else (1, -i["off"], i["name"].lower()))


def store_items(ids):
    """Name, picture, release date and price of Steam games, 50 to a request."""
    items = []
    for n in range(0, len(ids), 50):
        q = json.dumps({"ids": [{"appid": int(a)} for a in ids[n:n + 50]], "context": {"language": "english", "country_code": store_country()},
                        "data_request": {"include_assets": True, "include_release": True, "include_all_purchase_options": True}})
        got = http_json("https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?" + urllib.parse.urlencode({"input_json": q}))
        items += [wishlist_item(x) for x in got.get("response", {}).get("store_items", []) if x.get("name")]
    return items


UPCOMING = {"at": 0.0, "items": []}


def upcoming():
    """The most wishlisted games Steam lists as coming soon. Kept an hour; the last answer if Steam can't be reached."""
    if time.time() - UPCOMING["at"] < 3600:
        return UPCOMING["items"]
    try:
        ids = store_search(50, filter="popularcomingsoon")
        UPCOMING.update(at=time.time(), items=[i for i in store_items(ids) if i["soon"] and not i["adult"]])
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
        pass
    return UPCOMING["items"]


def store_search(count=20, **filters):
    """App ids from Steam's own store search."""
    found = http_json("https://store.steampowered.com/search/results/?" + urllib.parse.urlencode(
        {"json": 1, "count": count, "category1": 998, "cc": store_country(), "l": "english", **filters}))
    hits = (re.search(r"/apps/(\d+)/", str(i.get("logo") or "")) for i in found.get("items", []))
    return list(dict.fromkeys(m.group(1) for m in hits if m))


def new_releases():
    front = http_json("https://store.steampowered.com/api/featuredcategories?" + urllib.parse.urlencode({"cc": store_country(), "l": "english"}))
    return [str(i["id"]) for i in front.get("new_releases", {}).get("items", []) if i.get("id")]


def top_tag(appid):
    """The Steam tag that best describes a game, or 0."""
    q = json.dumps({"ids": [{"appid": int(appid)}], "context": {"language": "english", "country_code": store_country()},
                    "data_request": {"include_tag_count": 5}})
    got = http_json("https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?" + urllib.parse.urlencode({"input_json": q}))
    tags = ((got.get("response", {}).get("store_items") or [{}])[0].get("tags")) or []
    return max(tags, key=lambda t: t.get("weight", 0)).get("tagid", 0) if tags else 0


def played_picks():
    """Up to two of your most recently played Steam games, to suggest others like them."""
    played = [g for g in STATE["games"] if g.get("appid") and g.get("lastPlayed") and not g.get("hidden")]
    return sorted(played, key=lambda g: -g["lastPlayed"])[:2]


DISCOVER = {"at": 0.0, "view": None}


# ---------------------------------------------------------------- Epic's free games (Store > Discover)
EPIC_FREE = "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
FREE_ROW = N("Free on Epic this week")  # (the rows' names are kept in English, on disk too: the page translates them)


def epic_free_items(data, now):
    """The games Epic is giving away at `now` (UTC), from its public promotions list."""
    items = []
    for e in (((data.get("data") or {}).get("Catalog") or {}).get("searchStore") or {}).get("elements") or []:
        offers = [o for group in (e.get("promotions") or {}).get("promotionalOffers") or [] for o in group.get("promotionalOffers") or []]
        live = next((o for o in offers if (o.get("discountSetting") or {}).get("discountPercentage") == 0  # the share of the price left
                     and str(o.get("startDate") or "") <= now < str(o.get("endDate") or "")), None)
        maps = [m.get("pageSlug") for m in ((e.get("catalogNs") or {}).get("mappings") or []) + (e.get("offerMappings") or [])]
        slug = next((x for x in maps + [e.get("productSlug"), e.get("urlSlug")] if x and re.fullmatch(r"[a-z0-9][a-z0-9-]*", x)), "")
        if not live or not slug or not e.get("title"):
            continue
        imgs = {i.get("type"): i.get("url") for i in e.get("keyImages") or []}
        price = ((e.get("price") or {}).get("totalPrice") or {}).get("fmtPrice") or {}
        items.append({"appid": "", "epic": slug, "name": e["title"], "shop": "Epic",
                      "image": imgs.get("OfferImageWide") or imgs.get("DieselStoreFrontWide") or imgs.get("Thumbnail") or "",
                      "soon": False, "price": N("Free"), "was": str(price.get("originalPrice") if price.get("originalPrice") not in (None, "0") else ""), "off": 100,
                      "until": str(live["endDate"])[:10], "row": FREE_ROW})
    return items


def epic_free():
    try:
        data = http_json(EPIC_FREE + "?" + urllib.parse.urlencode({"locale": "en-US", "country": store_country(), "allowCountries": store_country()}))
        return epic_free_items(data, time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()))
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError, AttributeError, TypeError):
        return []


def epic_store_open(slug):
    """A free game's page, in the Epic launcher if it's here. Only pages the list itself named."""
    items = (DISCOVER["view"] or {}).get("items") or []
    if not any(i.get("epic") == slug for i in items):
        raise ValueError(T("That offer has ended"))
    open_link(f"com.epicgames.launcher://store/p/{slug}" if os.path.isdir(EPIC_DIR) else f"https://store.epicgames.com/p/{slug}")


DISCOVER_LOCK = threading.Lock()


def store_art(key, appid):
    """SteamGridDB's large pictures for a Steam game: {"image": 920x430, "hero": 3840x1240}, whichever it has."""
    art = {}
    for name, kind, size in (("image", "grids", "920x430"), ("hero", "heroes", "3840x1240")):
        try:
            found = sgdb(f"/{kind}/steam/{appid}", key, types="static", nsfw="false", humor="false", dimensions=size)
        except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
            continue  # nothing for it there, or unreachable: Steam's own picture stays
        if found:
            art[name] = found[0]["url"]
    return art


def with_store_art(items):
    """SteamGridDB's art, where a key is saved, for games Steam has no wide picture of. Steam's own comes first: community
    art varies (some has blurred bars painted into it). Kept on disk, so each game is asked about once."""
    key = (load("accounts.json", {}).get("sgdb") or {}).get("key")
    if not key:
        return items
    cache = load("store-art.json", {})
    new = list(dict.fromkeys(i["appid"] for i in items if i["appid"] and not i.get("hero") and i["appid"] not in cache))
    if new:
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            cache.update(zip(new, pool.map(lambda a: store_art(key, a), new)))
        store("store-art.json", {a: v for a, v in list(cache.items())[-600:] if v})
    return [i if i.get("hero") else {**i, **cache.get(i["appid"], {})} for i in items]


def discover():
    """{items: games for the Discover tab, each with the "row" it belongs under, error}. Games you own are left out.
    The last list is kept on disk and given at once; one over an hour old is fetched again behind it."""
    if not DISCOVER["view"]:
        kept = load("discover-cache.json", {})
        if (kept.get("view") or {}).get("items"):
            DISCOVER.update(at=kept.get("at") or 0, view=kept["view"])
    view = DISCOVER["view"]
    if not view:
        return fetch_discover()
    if time.time() - DISCOVER["at"] >= 3600 and not DISCOVER_LOCK.locked():
        threading.Thread(target=fetch_discover, daemon=True).start()
    return view


def fetch_discover():
    """Asks Steam (and Epic) for the rows, all at once. A row that can't be answered is skipped."""
    with DISCOVER_LOCK:
        if DISCOVER["view"] and time.time() - DISCOVER["at"] < 3600:
            return DISCOVER["view"]  # fetched while this one waited
        gen = PROFILE["gen"]  # (a list made for the last profile isn't kept for the next)
        owned = {str(g.get("appid")) for g in STATE["games"] if g.get("appid")}
        rows = []
        for g in played_picks():
            def like(g=g):
                tag = top_tag(g["appid"])
                return store_search(filter="topsellers", tags=tag) if tag else []
            rows.append((f"Because you played {g['title']}", like))  # (the page words this one again: rowName in app.js)
        rows += [(N("Top sellers"), lambda: store_search(filter="topsellers")),
                 (N("New releases"), new_releases),
                 (N("On sale"), lambda: store_search(filter="topsellers", specials=1))]

        def row(entry):
            try:
                ids = [a for a in entry[1]() if a not in owned][:20]  # spares, for the ones left out below
                return entry[0], ids, {i["appid"]: i for i in store_items(ids) if not i["adult"]}
            except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
                return entry[0], [], {}

        items, shown = [], set()
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            free = pool.submit(epic_free)
            for name, ids, got in pool.map(row, rows):
                picked = [a for a in ids if a in got and a not in shown][:8]
                shown.update(picked)
                items += [{**got[a], "row": name} for a in picked]
        items = free.result() + with_store_art(items)
        view = {"items": items, "error": "" if items else T("Couldn't reach Steam. Check your internet connection.")}
        if items and gen == PROFILE["gen"]:
            DISCOVER.update(at=time.time(), view=view)
            store("discover-cache.json", {"at": DISCOVER["at"], "view": view})
        return view


def warm_discover():
    """At start: the Store's pages ready before they're opened."""
    time.sleep(6)  # (the library is read first: it says what you own and played)
    wait_for_setup()  # (it sends tags from your recent games to Steam)
    try:
        if time.time() - (load("discover-cache.json", {}).get("at") or 0) >= 3600:
            fetch_discover()
        warm_prices((prices() or {}).get("items") or [])
    except Exception:
        log_error()


def release_calendar():
    """{items: upcoming games, yours and Steam's popular ones, soonest first, "mine" marking the wishlist's, error}."""
    mine = [i for i in wishlist()["items"] if i["soon"]]
    have = {i["appid"] for i in mine}
    items = [{**i, "mine": True} for i in mine] + [{**i, "mine": False} for i in upcoming() if i["appid"] not in have]
    exact = lambda i: i["date"] and i["dated"] in ("", "date_full", "date_month")  # a year or a quarter isn't a date to sort by
    items.sort(key=lambda i: (0, i["date"], i["name"].lower()) if exact(i) else (1, 0, i["name"].lower()))
    return {"items": items, "error": "" if items else T("Nothing to show. Check your internet connection.")}


# ---------------------------------------------------------------- GOG wishlist (Store > Wishlist)
# GOG has no public wishlist API. This uses GOG Galaxy's own sign-in: the user signs in on GOG's site and
# pastes the address they land on.
GOG_CLIENT = ("46899977096215655", "9d85c43b1482497dbbce61f6e4aa173a433796eeae2ca8c5f6129f2dc4de46d9")
GOG_REDIRECT = "https://embed.gog.com/on_login_success?origin=client"
GOG_LOGIN_URL = "https://auth.gog.com/auth?" + urllib.parse.urlencode(
    {"client_id": GOG_CLIENT[0], "redirect_uri": GOG_REDIRECT, "response_type": "code", "layout": "client2"})
GOG_LOCK = threading.Lock()


def gog_token(**form):
    return http_json("https://auth.gog.com/token?" + urllib.parse.urlencode({"client_id": GOG_CLIENT[0], "client_secret": GOG_CLIENT[1], **form}))


def gog_login(text):
    m = re.search(r"code=([\w.~-]{20,})", text) or re.fullmatch(r"\s*([\w.~-]{20,})\s*", text)
    if not m:
        raise ValueError(T("Paste the whole address of the page you land on after signing in"))
    tok = gog_token(grant_type="authorization_code", code=m.group(1), redirect_uri=GOG_REDIRECT)
    return {"refresh_token": tok["refresh_token"]}


def gog_access():
    """A current GOG access token. The refresh token changes each time, so one refresh at a time."""
    with GOG_LOCK:
        acc = load("accounts.json", {}).get("gog")
        if not acc:
            raise ValueError(T("GOG isn't connected"))
        tok = gog_token(grant_type="refresh_token", refresh_token=acc["refresh_token"])
        accounts = load("accounts.json", {})
        if accounts.get("gog"):
            accounts["gog"]["refresh_token"] = tok["refresh_token"]
            store("accounts.json", accounts)
        return tok["access_token"]


def gog_price(data):
    """(price, price before, percent off) from GOG's price answer, whose amounts read "1999 USD"."""
    prices = ((data.get("_embedded") or {}).get("prices")) or []
    if not prices:
        return "", "", 0
    base, final = (int(str(prices[0].get(k) or "0").split()[0]) for k in ("basePrice", "finalPrice"))
    code = (prices[0].get("currency") or {}).get("code") or "USD"
    text = lambda cents: N("Free") if not cents else f"${cents / 100:.2f}" if code == "USD" else f"{cents / 100:.2f} {code}"
    return text(final), text(base) if final < base else "", round(100 * (base - final) / base) if base else 0


def gog_item(product):
    pid = str(int(product["id"]))
    try:
        price, was, off = gog_price(http_json(f"https://api.gog.com/products/{pid}/prices?countryCode={store_country()}"))
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
        price, was, off = "", "", 0
    image = str((product.get("images") or {}).get("logo2x") or "")
    release = str(product.get("release_date") or "")
    soon = release[:10] > time.strftime("%Y-%m-%d")
    try:
        date = int(calendar.timegm(time.strptime(release[:10], "%Y-%m-%d")))
    except ValueError:
        date = 0
    return {"appid": "gog:" + pid, "name": product.get("title") or f"GOG game {pid}", "shop": "GOG",
            "image": "https:" + image if image.startswith("//") else image, "url": str((product.get("links") or {}).get("product_card") or ""),
            "soon": soon, "date": date, "dated": "", "when": "", "price": price, "was": was, "off": off}


def gog_wishlist():
    listed = http_json("https://embed.gog.com/user/wishlist.json", headers={"Authorization": f"Bearer {gog_access()}"})
    wanted = listed.get("wishlist") or {}
    ids = [str(int(k)) for k, v in wanted.items() if v][:100] if isinstance(wanted, dict) else []
    products = []
    for n in range(0, len(ids), 50):
        products += http_json("https://api.gog.com/products?" + urllib.parse.urlencode({"ids": ",".join(ids[n:n + 50])}))
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        return list(pool.map(gog_item, products))


def wishlist_deals(seen_now=False):
    """The wishlist games whose discount is new or bigger than when the wishlist was last looked at. `seen_now` notes today's."""
    items = wishlist()["items"]
    seen = load("wishlist-seen.json", {})
    fresh = [i["appid"] for i in items if i["off"] > seen.get(i["appid"], 0)]
    if seen_now and items:
        store("wishlist-seen.json", {i["appid"]: i["off"] for i in items})
    return fresh


def steam_wishlist(steamid):
    listed = http_json("https://api.steampowered.com/IWishlistService/GetWishlist/v1/?" + urllib.parse.urlencode({"steamid": steamid}))
    ids = [i["appid"] for i in listed.get("response", {}).get("items", [])][:500]
    return store_items(ids)


def wishlist():
    """{items, error, connected}: your Steam and GOG wishlists. Steam shows one only if the profile's game details are
    public. Kept half an hour."""
    accounts, gen = load("accounts.json", {}), PROFILE["gen"]
    steam, gog = accounts.get("steam"), accounts.get("gog")
    if not steam and not gog:
        return {"items": [], "error": "", "connected": False}
    who = (steam and steam["steamid"], bool(gog))
    if WISHLIST["view"] and WISHLIST["who"] == who and time.time() - WISHLIST["at"] < 1800:
        return WISHLIST["view"]
    items, failed = [], []
    for name, on, get in (("Steam", steam, lambda: steam_wishlist(steam["steamid"])), ("GOG", gog, gog_wishlist)):
        if on:
            try:
                items += get()
                if name == "GOG":
                    note_account("gog")
            except (urllib.error.URLError, ValueError, KeyError, TimeoutError, TypeError) as e:
                failed.append((name, *fail_text(name, e)))
                if name == "GOG":
                    note_account("gog", e)
    # say what to do: a sign-in that has run out needs redoing, no connection needs the connection, anything else a retry
    both = lambda names, word: functools.reduce(lambda a, b: T("{a} and {b}", a=a, b=b) if word == "and" else T("{a} or {b}", a=a, b=b), names) if names else ""
    of = lambda kind: both([n for n, k, _ in failed if k == kind], "and")
    tips = [T("Reconnect {names} in Settings \u203a Accounts.", names=of("expired")) if of("expired") else "", T("Check your connection.") if of("offline") else "",
            T("Try again in a moment.") if of("error") else ""]
    error = T("Couldn't get your wishlist from {names}. {tips}", names=both([n for n, _, _ in failed], "or"), tips=" ".join(t for t in tips if t)) if failed else ""
    if not items and not error:
        error = T("Nothing on your wishlist, or Steam keeps it private (Steam \u203a Profile \u203a Edit \u203a Privacy \u203a Game details).")
    view = {"items": wishlist_order(items), "connected": True, "error": error}
    if not failed and gen == PROFILE["gen"]:  # (not kept when the profile changed meanwhile)
        WISHLIST.update(at=time.time(), who=who, view=view)
    return view


def wishlist_open(appid):
    if appid.startswith("gog:"):
        item = next((i for i in (WISHLIST["view"] or {}).get("items", []) if i["appid"] == appid), None)
        if not item or not item["url"].startswith("https://www.gog.com/"):
            raise ValueError(T("Open the Store again, then retry"))
        return open_link(item["url"])
    if not re.fullmatch(r"\d{1,10}", appid):
        raise ValueError(T("Not a Steam game"))
    open_link(f"steam://store/{appid}" if steam_path() else f"https://store.steampowered.com/app/{appid}/")


# ---------------------------------------------------------------- IsThereAnyDeal (Store > Prices)
# Needs the user's own API key. Their terms: credit them, and show prices and links exactly as given.
ITAD = "https://api.isthereanydeal.com"
ITAD_SITE = "https://isthereanydeal.com/"
ITAD_KEY_PAGE = "https://isthereanydeal.com/apps/my/"
ITAD_STEAM = 61  # their number for the Steam shop
PRICES = {"at": 0.0, "view": None, "deals": {}}


def itad(path, key, body=None, **params):
    url = ITAD + path + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"ITAD-API-Key": key, **({"Content-Type": "application/json"} if body is not None else {})}
    try:
        got = http_json(url, data=None if body is None else json.dumps(body).encode(), headers=headers)
    except NET_ERRORS as e:
        note_account("itad", e, key)
        raise
    note_account("itad", None, key)
    return got


def itad_key():
    return (load("accounts.json", {}).get("itad") or {}).get("key")


def itad_problem(e):
    code = getattr(e, "code", 0)
    if code in (401, 403):
        return T("IsThereAnyDeal didn't accept your key. Disconnect it in Settings, Accounts, and paste it again.")
    if code == 429:
        return T("IsThereAnyDeal asked for a short break. Try again in a few minutes.")
    if offline(e) or isinstance(e, TimeoutError):
        return T("Couldn't reach IsThereAnyDeal. Check your connection.")
    return T("Couldn't get prices from IsThereAnyDeal. Try again in a moment.")


def itad_priced(key, games):
    """Each of `games` ({id, name, image}) with its cheapest price now and lowest ever; ones no shop sells are left out."""
    got = {}
    for n in range(0, len(games), 200):
        for p in itad("/games/prices/v3", key, [g["id"] for g in games[n:n + 200]], country=store_country()):
            got[p["id"]] = p
    items = []
    for g in games:
        p = got.get(g["id"]) or {}
        deals = sorted((d for d in p.get("deals") or [] if d.get("price")), key=lambda d: d["price"]["amount"])
        if not deals:
            continue
        PRICES["deals"][g["id"]] = deals
        best = deals[0]
        items.append({**g, "price": best["price"], "regular": best.get("regular"), "cut": best.get("cut") or 0,
                      "shop": best["shop"]["name"], "shops": len(deals), "low": (p.get("historyLow") or {}).get("all")})
    return items


def lowest_over_time(history):
    """[[when, price], ...], oldest first: the cheapest any shop asked, each time that changed. Some entries are in
    another country's money (US, euros, pounds): only the local one is compared, taken from what Steam asks."""
    money = [(h.get("shop") or {}, h["deal"]["price"].get("currency")) for h in history if (h.get("deal") or {}).get("price")]
    local = next((c for shop, c in money if shop.get("name") == "Steam"), None) or max((c for _, c in money), key=[c for _, c in money].count, default=None)
    asking, points = {}, []
    for h in sorted(history, key=lambda h: h.get("timestamp") or ""):
        shop, deal = (h.get("shop") or {}).get("id"), h.get("deal")
        if deal and deal.get("price") and deal["price"].get("currency") == local:
            asking[shop] = deal["price"]["amount"]
        else:
            asking.pop(shop, None)  # the shop stopped selling it
        if asking and (not points or points[-1][1] != min(asking.values())):
            points.append([h["timestamp"], min(asking.values())])
    return points


# The side panel's history and details are kept on disk and given at once; an old one is fetched again behind it
PRICE_DETAILS_LOCK = threading.Lock()
PRICE_DETAILS = {}  # "history" / "info" -> {ITAD id: [when, value]}
PRICE_DETAILS_BUSY = set()


def kept_detail(kind, gid, fetch):
    """The saved value, refreshed in the background once it's six hours old; else fetched now. A failure isn't saved."""
    with PRICE_DETAILS_LOCK:
        if not PRICE_DETAILS:
            saved = load("price-details.json", {})
            PRICE_DETAILS.update({"history-local": saved.get("history-local") or {}, "info-3": saved.get("info-3") or {}})
        hit = PRICE_DETAILS[kind].get(gid)

    def again():
        try:
            value = fetch()
            if not value.get("error"):
                with PRICE_DETAILS_LOCK:
                    PRICE_DETAILS[kind][gid] = [time.time(), value]
                    for k, v in PRICE_DETAILS.items():  # the newest 200 of each
                        PRICE_DETAILS[k] = dict(sorted(v.items(), key=lambda x: x[1][0])[-200:])
                    store("price-details.json", PRICE_DETAILS)
            return value
        finally:
            PRICE_DETAILS_BUSY.discard((kind, gid))

    if not hit:
        return again()
    if time.time() - hit[0] >= 6 * 3600 and (kind, gid) not in PRICE_DETAILS_BUSY:
        PRICE_DETAILS_BUSY.add((kind, gid))
        threading.Thread(target=again, daemon=True).start()
    return hit[1]


def price_history(gid):
    """A year of a game's lowest price, for the graph beside the price list."""
    key = itad_key()
    if not key or not re.fullmatch(r"[0-9a-fA-F-]{8,64}", gid):
        return {"points": []}
    def fetch():
        since = time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime(time.time() - 365 * 86400))
        try:
            return {"points": lowest_over_time(itad("/games/history/v2", key, id=gid, country=store_country(), since=since) or [])}
        except (urllib.error.URLError, ValueError, KeyError, TypeError, TimeoutError):
            return {"points": [], "error": T("Couldn't get the price history.")}

    return kept_detail("history-local", gid, fetch)


def price_info(gid):
    """What the price page's side panel says about a game: IsThereAnyDeal's facts and review scores, and Steam's
    description for games it sells."""
    key = itad_key()
    if not key or not re.fullmatch(r"[0-9a-fA-F-]{8,64}", gid):
        return {}
    return kept_detail("info-3", gid, lambda: fetch_info(key, gid))


# an edition's name after the game's: "Skull and Bones Deluxe Edition" is about Skull and Bones
EDITION = re.compile(r"(?i)[\s:\u2013\u2014-]+(digital |standard |deluxe |premium |gold |ultimate |complete |definitive |special |collector.?s |"
                     r"goty |game of the year |anniversary |launch |legendary )+(edition|bundle|pack|upgrade)?\s*$")


def itad_facts(d):
    appid = str(d.get("appid") or "")
    return {"developer": ", ".join(dict.fromkeys(x["name"] for x in d.get("developers") or [])),
            "publisher": ", ".join(dict.fromkeys(x["name"] for x in d.get("publishers") or [])),
            "released": str(d.get("releaseDate") or ""), "tags": (d.get("tags") or [])[:5], "earlyAccess": bool(d.get("earlyAccess")),
            "reviews": [{"source": r["source"], "score": r["score"]} for r in d.get("reviews") or [] if r.get("score")],
            "players": (d.get("players") or {}).get("recent") or 0,
            **{k: v for k, v in (store_game(appid) if appid else {}).items()
               if k in ("description", "about", "features", "controller", "languages", "requirements", "achievements", "dlc", "screenshots", "trailers")}}


def fetch_info(key, gid):
    try:
        d = itad("/games/info/v2", key, id=gid)
        info = itad_facts(d)
        base = EDITION.sub("", d.get("title") or "")
        if base and base != d.get("title") and not (info.get("screenshots") and info["reviews"]):
            # an edition often has no store page or scores of its own: the game's fill what's missing
            hit = next((h for h in itad("/games/search/v1", key, title=base[:80], results=10)
                        if h["id"] != gid and title_words(h["title"]) == title_words(base)), None)
            if hit:
                for k, v in itad_facts(itad("/games/info/v2", key, id=hit["id"])).items():
                    if v and not info.get(k):
                        info[k] = v
    except (urllib.error.URLError, ValueError, KeyError, TypeError, TimeoutError):
        return {"error": T("Couldn't get this game's details.")}
    return info


def warm_prices(items):
    """Get the listed games' history and details ahead of being looked at, one at a time."""
    for item in items:
        price_history(item["id"])
        price_info(item["id"])
        time.sleep(.2)  # (easy on both services)


def prices():
    """{items, error, connected}: the best price for your wishlist's games and the Discover tab's. The last list is kept
    on disk and given at once; one over half an hour old is fetched again behind it."""
    key = itad_key()
    if not key:
        return {"items": [], "error": "", "connected": False}
    if not PRICES["view"]:
        kept = load("prices-cache.json", {})
        if (kept.get("view") or {}).get("items"):
            PRICES.update(at=kept.get("at") or 0, view=kept["view"], deals=kept.get("deals") or {})
    if PRICES["view"]:
        if time.time() - PRICES["at"] >= 1800 and not PRICES_LOCK.locked():
            threading.Thread(target=fetch_prices, args=[key], daemon=True).start()
        return PRICES["view"]
    return fetch_prices(key)


PRICES_LOCK = threading.Lock()


def fetch_prices(key):
    with PRICES_LOCK:
        if PRICES["view"] and time.time() - PRICES["at"] < 1800:
            return PRICES["view"]
        return ask_prices(key)


def ask_prices(key):
    listed, gen = {}, PROFILE["gen"]
    for row, games in ((N("Your wishlist"), wishlist()["items"][:100]), (N("Popular and on sale"), discover()["items"])):
        for g in games:
            if not g["soon"] and g["appid"].isdigit():
                listed.setdefault(g["appid"], {"appid": g["appid"], "name": g["name"], "image": g["image"], "row": row})
    if not listed:
        return {"items": [], "error": T("No games to price yet. Search for one above."), "connected": True}
    try:
        ids = itad(f"/lookup/id/shop/{ITAD_STEAM}/v1", key, [f"app/{a}" for a in listed])
        items = itad_priced(key, [{**g, "id": ids[f"app/{a}"]} for a, g in listed.items() if ids.get(f"app/{a}")])
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError) as e:
        return {"items": [], "error": itad_problem(e), "connected": True}
    view = {"items": items, "error": "" if items else T("No prices found."), "connected": True}
    if items and gen == PROFILE["gen"]:  # (not kept when the profile changed meanwhile)
        PRICES.update(at=time.time(), view=view)
        store("prices-cache.json", {"at": PRICES["at"], "view": view, "deals": {i["id"]: PRICES["deals"].get(i["id"]) for i in items}})
    return view


def more_deals(offset):
    """The next of IsThereAnyDeal's hottest current deals, for the list to carry on with: {items, next} (next 0: no more)."""
    key = itad_key()
    if not key:
        return {"items": [], "next": 0}
    try:
        page = itad("/deals/v2", key, country=store_country(), sort="-hot", limit=40, offset=max(0, offset))
        games = [{"id": h["id"], "appid": "", "name": h["title"], "row": N("Hot deals right now"),
                  "image": (h.get("assets") or {}).get("banner400") or (h.get("assets") or {}).get("boxart") or ""}
                 for h in page.get("list") or [] if h.get("type") == "game" and not h.get("mature")]
        items = itad_priced(key, games) if games else []
    except (urllib.error.URLError, ValueError, KeyError, TypeError, TimeoutError) as e:
        return {"items": [], "next": offset, "error": itad_problem(e)}
    return {"items": items, "next": page.get("nextOffset") if page.get("hasMore") else 0}


def price_search(title):
    key = itad_key()
    if not key:
        return {"items": [], "error": "", "connected": False}
    try:
        hits = itad("/games/search/v1", key, title=title[:80], results=20)
        games = [{"id": h["id"], "appid": "", "name": h["title"], "row": N("Search results"),
                  "image": (h.get("assets") or {}).get("banner400") or (h.get("assets") or {}).get("boxart") or ""} for h in hits]
        items = itad_priced(key, games) if games else []
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError) as e:
        return {"items": [], "error": itad_problem(e), "connected": True}
    return {"items": items, "error": "" if items else T("No shop prices found for \u201c{title}\u201d.", title=title), "connected": True}


PRICE_ART_LOCK = threading.Lock()


def price_art(name):
    """{image}: SteamGridDB's wide picture for a game on the Prices tab, "" without a key or when it has none under this
    very title (another game's art would be worse than the shop's own). Kept on disk, so each title is asked about once."""
    key = (load("accounts.json", {}).get("sgdb") or {}).get("key")
    words = title_words(name[:120])
    if not key or not words:
        return {"image": ""}
    title = " ".join(sorted(words))
    cache = load("price-art.json", {})
    if title in cache:
        return {"image": cache[title]}
    try:
        # (an exact title, then one that only adds to it: "... The Complete Edition" has the game's own art)
        hits = sgdb_search(key, name[:120], 10)
        hit = next((h for h in hits if title_words(h["name"]) == words), None) or \
            next((h for h in hits if len(title_words(h["name"])) > 1 and title_words(h["name"]) <= words
                  and words - title_words(h["name"]) <= {"complete", "definitive", "edition", "enhanced", "remastered", "goty", "game", "year", "deluxe", "ultimate"}), None)
        found = hit and sgdb(f"/grids/game/{hit['id']}", key, types="static", nsfw="false", humor="false", epilepsy="false",
                             dimensions="920x430,460x215")
        image = found[0]["url"] if found else ""
    except (urllib.error.URLError, ValueError, KeyError, TypeError, TimeoutError):
        return {"image": ""}  # unreachable: asked again another time
    with PRICE_ART_LOCK:
        cache = load("price-art.json", {})
        cache[title] = image
        store("price-art.json", dict(list(cache.items())[-1500:]))
    return {"image": image}


def price_deals(gid):
    """Every shop's price for a game already listed, cheapest first."""
    return {"deals": [{"shop": d["shop"]["name"], "price": d["price"], "regular": d.get("regular"), "cut": d.get("cut") or 0,
                       "voucher": d.get("voucher") or "", "drm": ", ".join(x.get("name", "") for x in d.get("drm") or [])}
                      for d in PRICES["deals"].get(gid, [])]}


def price_open(gid, n):
    """Opens a shop's link exactly as IsThereAnyDeal gave it (never one the page sends); no game: their site."""
    if not gid:
        return open_link(ITAD_SITE)
    deals = PRICES["deals"].get(gid) or []
    url = deals[n].get("url", "") if 0 <= n < len(deals) else ""
    if not url.startswith("https://"):
        raise ValueError(T("That price has gone. Open the game again."))
    open_link(url)


# ---------------------------------------------------------------- Epic
# Epic has no public library API. This uses the Epic Games launcher's own OAuth client.
EPIC_CLIENT = ("34a02cf8f4414e29b15921876da36f9a", "daafbccc737745039dffe53d94fc76cf")
EPIC_LOGIN_URL = "https://www.epicgames.com/id/login?redirectUrl=" + urllib.parse.quote(
    f"https://www.epicgames.com/id/api/redirect?clientId={EPIC_CLIENT[0]}&responseType=code", safe="")
EPIC_OAUTH = "https://account-public-service-prod03.ol.epicgames.com/account/api/oauth/token"
EPIC_LIBRARY = "https://library-service.live.use1a.on.epicgames.com/library/api/public/items"
EPIC_CATALOG = "https://catalog-public-service-prod06.ol.epicgames.com/catalog/api/shared/namespace/{}/bulk/items"
EPIC_UA = "UELauncher/11.0.1-14907503+++Portal+Release-Live Windows/10.0.19041.1.256.64bit"


def epic_token(form):
    auth = base64.b64encode(":".join(EPIC_CLIENT).encode()).decode()
    return http_json(EPIC_OAUTH, data=urllib.parse.urlencode({**form, "token_type": "eg1"}).encode(),
                     headers={"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded", "User-Agent": EPIC_UA})


EPIC_LOCK, EPIC_ACCESS = threading.Lock(), {}


def epic_access():
    """A current Epic access token, refreshing it at most once at a time. Epic's refresh tokens rotate: two refreshes
    at once (a scan and the Friends panel) would leave one holding a token Epic has already replaced. The settings file
    is read again just before, and only the Epic sign-in written back, so nothing added meanwhile is stored over."""
    with EPIC_LOCK:
        accounts = load("accounts.json", {})
        acc = accounts.get("epic")
        if not acc:
            raise ValueError(T("Epic isn't connected"))
        if EPIC_ACCESS.get("refresh") == acc["refresh_token"] and time.time() < EPIC_ACCESS.get("until", 0):
            return EPIC_ACCESS["tok"]
        tok = epic_token({"grant_type": "refresh_token", "refresh_token": acc["refresh_token"]})
        accounts = load("accounts.json", {})
        if accounts.get("epic"):
            accounts["epic"]["refresh_token"] = tok["refresh_token"]
            store("accounts.json", accounts)
        EPIC_ACCESS.update(tok=tok, refresh=tok["refresh_token"], until=time.time() + min(int(tok.get("expires_in") or 0), 7200) - 300)
        return tok


def epic_login(code_text):
    m = re.search(r"[0-9a-f]{32}", code_text)
    if not m:
        raise ValueError(T("That doesn't look like an Epic authorization code"))
    tok = epic_token({"grant_type": "authorization_code", "code": m.group(0)})
    return {"refresh_token": tok["refresh_token"], "account_id": tok.get("account_id"), "name": tok.get("displayName")}


EPIC_DIR = r"C:\ProgramData\Epic\EpicGamesLauncher"


def epic_installed():
    apps = set()
    for item in glob.glob(os.path.join(EPIC_DIR, "Data", "Manifests", "*.item")):
        try:
            apps.add(json.loads(read(item)).get("AppName"))
        except ValueError:
            pass
    return apps


def scan_epic(accounts):
    tok = epic_access()
    auth = {"Authorization": f"Bearer {tok['access_token']}", "User-Agent": EPIC_UA}
    records, cursor = [], None
    while True:
        q = {"includeMetadata": "true", **({"cursor": cursor} if cursor else {})}
        page = http_json(EPIC_LIBRARY + "?" + urllib.parse.urlencode(q), headers=auth)
        records += page.get("records", [])
        cursor = (page.get("responseMetadata") or {}).get("nextCursor")
        if not cursor:
            break
    catalog = load("epic-catalog.json", {})
    launcher = os.path.isdir(EPIC_DIR)
    installed = epic_installed()
    games = []
    for r in records:
        ns, cid, app = r.get("namespace"), r.get("catalogItemId"), r.get("appName")
        if not ns or not cid or ns == "ue":
            continue
        key = f"{ns}:{cid}"
        if key not in catalog or "description" not in catalog[key]:  # older cache entries lack the details-screen fields
            try:
                q = urllib.parse.urlencode({"id": cid, "includeDLCDetails": "true", "includeMainGameDetails": "true", "country": "US", "locale": "en"})
                item = http_json(EPIC_CATALOG.format(ns) + "?" + q, headers=auth).get(cid, {})
                imgs = {i.get("type"): i.get("url") for i in item.get("keyImages", [])}
                catalog[key] = {"title": item.get("title"), "dlc": bool(item.get("mainGameItem")),
                                "game": any(c.get("path") in ("games", "applications") for c in item.get("categories", [])),
                                "cover": imgs.get("DieselGameBoxTall") or imgs.get("OfferImageTall") or imgs.get("DieselGameBox"),
                                "description": item.get("description") or "", "logo": imgs.get("DieselGameBoxLogo") or "",
                                "wide": imgs.get("DieselGameBox") or imgs.get("OfferImageWide") or ""}
            except (urllib.error.URLError, ValueError):
                continue
        c = catalog[key]
        if c.get("dlc") or not c.get("game") or not c.get("title"):
            continue
        uri = f"com.epicgames.launcher://apps/{ns}%3A{cid}%3A{app}?action={'launch' if app in installed else 'install'}&silent=true"
        games.append({"id": f"epic-{app}", "title": c["title"], "group": "Epic", "source": "Epic", "installed": app in installed,
                      "minutes": 0, "lastPlayed": 0, "cover": c.get("cover") or "",
                      "epic": {"description": c.get("description", ""), "logo": c.get("logo", ""), "hero": c.get("wide", "")},
                      "launch": {"type": "uri", "uri": uri} if launcher else
                      {"type": "none", "message": N("Install the Epic Games launcher to play Epic games")}})
    store("epic-catalog.json", catalog)
    return games


# ---------------------------------------------------------------- user libraries
SYSTEMS = [  # (folder-name pattern, name, libretro thumbnail set, extensions, RetroArch cores in order of preference)
    # first match wins: add-ons and later models come before the console whose name they contain
    (r"wii ?u", "Wii U", "Nintendo - Wii U", ".wud .wux .wua .rpx", []),
    (r"\bwii\b", "Wii", "Nintendo - Wii", ".iso .wbfs .rvz .gcz .ciso", ["dolphin"]),
    (r"gamecube|\bgc\b|\bngc\b", "GameCube", "Nintendo - GameCube", ".iso .rvz .gcm .gcz .ciso", ["dolphin"]),
    (r"switch ?2", "Switch 2", "Nintendo - Switch", ".nsp .xci .nup", []),  # .nup: Eglantine's own NUP container
    (r"switch", "Switch", "Nintendo - Switch", ".nsp .xci", []),
    (r"3ds", "3DS", "Nintendo - Nintendo 3DS", ".3ds .cci .cia .cxi", ["citra"]),
    (r"\bn?ds\b|nintendo ds", "DS", "Nintendo - Nintendo DS", ".nds", ["melonds", "desmume"]),
    (r"64 ?dd", "64DD", "Nintendo - Nintendo 64DD", ".ndd .d64 .n64dd .zip .7z", []),
    (r"n64|nintendo 64", "N64", "Nintendo - Nintendo 64", ".n64 .z64 .v64 .zip .7z", ["mupen64plus_next", "parallel_n64"]),
    (r"snes|super nintendo|super famicom|\bsfc\b", "SNES", "Nintendo - Super Nintendo Entertainment System", ".sfc .smc .zip .7z", ["snes9x", "bsnes"]),
    (r"\bfds\b|famicom disk|disk system", "FDS", "Nintendo - Family Computer Disk System", ".fds .nes .unf .unif .zip .7z", []),
    (r"\bnes\b|famicom|nintendo entertainment", "NES", "Nintendo - Nintendo Entertainment System", ".nes .fds .unf .unif .zip .7z", ["mesen", "nestopia", "fceumm"]),
    (r"gba|game ?boy advance", "GBA", "Nintendo - Game Boy Advance", ".gba .zip .7z", ["mgba", "vba_next"]),
    (r"gbc|game ?boy colou?r", "GBC", "Nintendo - Game Boy Color", ".gbc .zip .7z", ["gambatte", "sameboy"]),
    (r"\bgb\b|game ?boy", "Game Boy", "Nintendo - Game Boy", ".gb .zip .7z", ["gambatte", "sameboy"]),
    (r"virtual ?boy|\bvboy\b|\bvb\b", "Virtual Boy", "Nintendo - Virtual Boy", ".vb .vboy .zip", []),
    (r"pok[eé]mon ?mini|pokemini", "Pokemon Mini", "Nintendo - Pokemon Mini", ".min .zip", ["pokemini"]),
    (r"game ?(&|and|n) ?watch|\bg ?& ?w\b|\bgnw\b|\bgw\b", "Game & Watch", "Handheld Electronic Game", ".zip .7z", []),
    # PlayStation 3/4/5 games are often folders; "eboot.bin" matches that file by name and the folder names the game
    # Kyty plays decrypted dumps only: a folder with eboot.bin, or a .zar archive (never the encrypted .pkg installers)
    (r"ps5|playstation 5", "PS5", None, ".zar eboot.bin", []),
    (r"ps4|playstation 4", "PS4", None, ".pkg eboot.bin", []),
    (r"vita|psv\b", "PS Vita", None, ".vpk", []),
    (r"ps3|playstation 3", "PS3", "Sony - PlayStation 3", ".iso .pkg eboot.bin", []),
    (r"ps2|playstation 2", "PS2", "Sony - PlayStation 2", ".iso .chd .cso .gz", ["pcsx2"]),
    (r"psp|playstation portable", "PSP", "Sony - PlayStation Portable", ".iso .cso .pbp .chd", ["ppsspp"]),
    (r"ps1|psx|playstation", "PS1", "Sony - PlayStation", ".cue .chd .pbp .m3u", ["swanstation", "mednafen_psx_hw", "pcsx_rearmed"]),
    (r"naomi ?2", "NAOMI 2", "Sega - Naomi 2", ".zip .7z .bin .dat .lst .elf .chd", []),
    (r"naomi", "NAOMI", "Sega - Naomi", ".zip .7z .bin .dat .lst .elf .chd", []),
    (r"atomis ?wave|\bawave\b", "Atomiswave", "Atomiswave", ".zip .7z .bin .dat .lst", []),
    (r"model ?3", "Model 3", None, ".zip .7z", []),
    (r"dreamcast|\bdc\b", "Dreamcast", "Sega - Dreamcast", ".chd .gdi .cdi .cue", ["flycast"]),
    (r"saturn", "Saturn", "Sega - Saturn", ".cue .chd .ccd .mds .iso", ["mednafen_saturn", "yabasanshiro"]),
    (r"sega ?-?cd|mega ?-?cd", "Sega CD", "Sega - Mega-CD - Sega CD", ".chd .cue .iso .m3u", []),
    (r"32x", "32X", "Sega - 32X", ".32x .bin .zip .7z", []),
    (r"genesis|mega ?drive|\bmd\b", "Genesis", "Sega - Mega Drive - Genesis", ".md .gen .smd .bin .zip .7z", ["genesis_plus_gx", "picodrive"]),
    (r"master ?system|\bsms\b|mark ?(iii|3)", "Master System", "Sega - Master System - Mark III", ".sms .zip .7z", []),
    (r"game ?gear|\bgg\b", "Game Gear", "Sega - Game Gear", ".gg .zip .7z", []),
    (r"sg[- ]?1000", "SG-1000", "Sega - SG-1000", ".sg .zip .7z", []),
    (r"xbox ?360|x360", "Xbox 360", None, ".iso .xex .zar", []),
    (r"xbox", "Xbox", "Microsoft - Xbox", ".iso .xiso", []),
    (r"pc-?fx", "PC-FX", "NEC - PC-FX", ".cue .ccd .toc .m3u", []),
    (r"(pc ?-?engine|supergrafx|\bsgx\b|turbo ?grafx(-?16)?|\bpce\b|\btg-?16\b) ?-?(super )?cd|turbo ?duo|\btg-?cd\b|\bpce-?cd\b|cd-?rom2", "PC Engine CD", "NEC - PC Engine CD - TurboGrafx-CD", ".cue", []),
    (r"^(?!.*\b(cd|duo)\b).*(pc ?-?engine|supergrafx|\bsgx\b|turbo ?grafx|\bpce\b|\btg-?16\b)", "PC Engine", "NEC - PC Engine - TurboGrafx 16", ".pce .zip .7z", []),
    (r"neo ?-?geo ?pocket|\bngpc?\b", "Neo Geo Pocket", "SNK - Neo Geo Pocket Color", ".ngc .ngp .npc .ngpc .zip", []),
    (r"neo ?-?geo ?cd|\bngcd\b", "Neo Geo CD", "SNK - Neo Geo CD", ".chd .cue .toc .iso", []),
    (r"neo ?-?geo|\bmvs\b|\baes\b", "Neo Geo", "SNK - Neo Geo", ".zip .7z", []),
    (r"jaguar|\bjag\b", "Atari Jaguar", "Atari - Jaguar", ".j64 .jag .rom .abs .cof .zip", []),
    (r"lynx", "Atari Lynx", "Atari - Lynx", ".lnx .zip", []),
    (r"atari[ -]*7800|\b7800\b|prosystem", "Atari 7800", "Atari - 7800", ".a78", []),
    (r"atari[ -]*5200|\b5200\b|\ba52\b", "Atari 5200", "Atari - 5200", ".a52 .car .bin .rom", []),
    (r"atari[ -]*2600|\b2600\b|\bvcs\b", "Atari 2600", "Atari - 2600", ".a26 .bin .rom .zip", []),
    (r"atari[ -]*ste?\b|\bst\b(?=.*atari)", "Atari ST", "Atari - ST", ".st .msa .stx .dim .ipf .zip", []),
    (r"atari[ -]*(8-?bit|800|400|xl|xe)(xl|xe)?\b", "Atari 8-bit", "Atari - 8-bit Family", ".atr .atx .xex .xfd .car .cas .com .bin .rom .cdm .zip .7z", []),
    (r"wonder ?swan|\bwsc?\b|swan ?crystal", "WonderSwan", "Bandai - WonderSwan Color", ".ws .wsc .pc2 .zip .7z", []),
    (r"arcade|\bmame\b|\bfbneo\b|\bfba\b|final ?burn", "Arcade", "MAME", ".zip .7z", []),
    (r"\b3do\b", "3DO", "The 3DO Company - 3DO", ".chd .cue .iso", ["opera"]),
    (r"\bcd-?i\b|cdimono|philips ?cd", "CD-i", "Philips - CD-i", ".chd .cue .toc .iso", []),
    (r"coleco", "ColecoVision", "Coleco - ColecoVision", ".col .rom .bin .zip", []),
    (r"intellivision|\bintv\b", "Intellivision", "Mattel - Intellivision", ".int .bin .rom .zip", []),
    (r"vectrex", "Vectrex", "GCE - Vectrex", ".vec .bin .gam .vc .zip", []),
    (r"odyssey ?(2|²)|o2em|videopac|\bg7000\b", "Odyssey 2", "Magnavox - Odyssey2", ".bin .zip", []),
    (r"n-?gage", "N-Gage", None, ".zip", []),
    # DOS and ScummVM games are folders: one per game (see FOLDER_GAMES)
    (r"\bdos\b|ms-?dos|dosbox", "DOS", "DOS", ".exe .com .bat", []),
    (r"scumm", "ScummVM", "ScummVM", ".scummvm .svm", []),
    (r"c64|commodore[ -]*64", "C64", "Commodore - 64", ".d64 .g64 .d71 .d81 .t64 .tap .prg .p00 .crt .x64 .zip .7z", []),
    (r"(commodore[ -]*)?vic-? ?20|\bvic\b|vc-? ?20", "VIC-20", "Commodore - VIC-20", ".prg .crt .d64 .t64 .tap .a0 .b0 .20 .40 .60 .zip .7z", []),
    (r"\bamiga\b(?!.*cd ?32)|\ba(500|600|1200)\b", "Amiga", "Commodore - Amiga", ".adf .adz .dms .ipf .lha .hdf .uae .rp9 .zip .7z", []),
    (r"zx ?spectrum|\bspectrum\b|\bzx\b(?! ?81)", "ZX Spectrum", "Sinclair - ZX Spectrum", ".tap .tzx .pzx .z80 .sna .snx .sp .zx .zsf .rzx .dsk .trd .scl .mdr", []),
    (r"amstrad|\bcpc\b", "Amstrad CPC", "Amstrad - CPC", ".dsk .sna .cdt .voc .cpr .kcr .m3u .zip .7z", ["cap32", "crocods"]),
    (r"\bmsx", "MSX", "Microsoft - MSX2", ".rom .mx1 .mx2 .ri .dsk .di1 .di2 .dmk .xsa .cas .zip", []),
    (r"apple ?(ii|2)(?! ?gs)(e|\+|c)?\b|apple ?\]\[", "Apple II", None, ".dsk .do .po .nib .woz .zip .7z", []),
    (r"\bflash\b|\bswf\b|ruffle", "Flash", None, ".swf", []),
]
# Launch arguments for common emulators ({rom} = the game file). Editable per library in data/config.json.
# Placeholders: {bios} the console's BIOS folder, {romdir} its ROMs folder, {romfolder} the folder the game file is in
# (a subfolder of {romdir}, or {romdir} itself), {gamedir} the game's folder, {basename} the
# game's name without its extension, {bioscfg} a RetroArch config naming the BIOS folder, {gameid} a ScummVM game id
# (or --auto-detect), and {auto}: arguments worked out at launch from the files found (AUTO_ARGS), or none.
EMU_ARGS = [
    (r"duckstation", ["-batch", "-fullscreen", "{rom}"]),
    (r"pcsx2", ["-batch", "-fullscreen", "{rom}"]),
    (r"dolphin", ["-b", "-C", "Dolphin.Display.Fullscreen=True", "-e", "{rom}"]),
    (r"azahar|lime3ds|citra", ["-f", "{rom}"]),
    (r"melonds", ["-f", "{rom}"]),
    (r"mesen", ["--fullscreen", "{rom}"]),
    (r"vita3k", ["-F", "{rom}"]),
    (r"xenia", ["--fullscreen=true", "{rom}"]),
    (r"rpcs3", ["--no-gui", "--fullscreen", "{rom}"]),
    (r"ppsspp", ["--fullscreen", "{rom}"]),
    (r"cemu", ["-f", "-g", "{rom}"]),
    (r"eden|eglantine|yuzu|suyu|sudachi|citron", ["-f", "-g", "{rom}"]),
    (r"shadps4", ["-g", "{rom}", "-f", "true"]),
    # {screenw}/{screenh} = this PC's screen. Only options the official KytyPS5 knows: it won't start with any other
    # (the Gran Turismo 7 fork's --bindless and --shader-optimization-type can be added per library in data/config.json)
    (r"kyty", ["--game", "{rom}", "--fullscreen", "--hide-cursor", "--screen-width", "{screenw}", "--screen-height", "{screenh}", "--tessellation"]),
    (r"mgba", ["-f", "{rom}"]),
    (r"mednafen", ["-video.fs", "1", "{rom}"]),
    (r"xemu", ["-full-screen", "-dvd_path", "{rom}"]),
    (r"ymir", ["-f", "{rom}"]),  # never -P: that starts it paused
    (r"flycast", ["-config", "window:fullscreen=yes", "-config", "config:Dreamcast.BiosPath={bios}", "{rom}"]),  # -config before the game: the rest is ignored
    (r"stella", ["-fullscreen", "1", "{rom}"]),
    (r"bigpemu", ["{rom}"]),
    (r"eka2l1", ["--fullscreen", "--device", "RH-29", "--mount", "{rom}", "--runng"]),
    (r"x64sc", ["+confirmonexit", "-VICIIfull", "-autostart", "{rom}"]),
    (r"xvic", ["-VICfull", "{rom}"]),
    (r"amiberry", ["-o", "rom_path={bios}", "-s", "gfx_fullscreen_amiga=true", "-G", "{auto}", "{rom}"]),
    (r"zesarux", ["--fullscreen", "--nowelcomemessage", "--quickexit", "{rom}"]),
    (r"hatari", ["--fullscreen", "--confirm-quit", "false", "{auto}", "{rom}"]),
    (r"^dosbox\.exe$", ["--working-dir", "{gamedir}", "--fullscreen", "{auto}", "{rom}"]),
    (r"scummvm", ["-f", "--extrapath={bios}", "-p", "{gamedir}", "{gameid}"]),
    (r"applewin", ["-f", "-no-printscreen-dlg", "-d1", "{rom}"]),
    (r"supermodel", ["-fullscreen", "{rom}"]),
    (r"ruffle", ["--fullscreen", "{rom}"]),
]
# One program for several consoles, each started its own way: (program pattern, arguments) by console, used when that
# console's program matches (EMU_ARGS otherwise)
ARES = ["--fullscreen", "--no-file-prompt"]
CONSOLE_ARGS = {
    "Genesis": (r"^ares", ["--system", "Mega Drive", *ARES, "{rom}"]),
    "Sega CD": (r"^ares", ["--system", "Mega CD", *ARES, "{auto}", "{rom}"]),
    "32X": (r"^ares", ["--system", "Mega 32X", *ARES, "{rom}"]),
    "Master System": (r"^ares", ["--system", "Master System", *ARES, "{auto}", "{rom}"]),
    "Game Gear": (r"^ares", ["--system", "Game Gear", *ARES, "{auto}", "{rom}"]),
    "64DD": (r"^ares", ["--system", "Nintendo 64DD", *ARES, "{auto}", "{rom}"]),
    "Atari Lynx": (r"mednafen", ["-video.fs", "1", "-filesys.path_firmware", "{bios}", "{rom}"]),
    "PC-FX": (r"mednafen", ["-video.fs", "1", "-force_module", "pcfx", "-pcfx.bios", "{bios}\\pcfx.rom", "{rom}"]),
    # MAME: the machine, then the game; -rompath is where it finds the system's own ROMs (it starts in its own folder)
    "Atari 7800": (r"^mame", ["{auto}", "-cart", "{rom}", "-rompath", "{bios}", "-skip_gameinfo"]),  # {auto}: a7800, or a7800p for PAL
    "Arcade": (r"^mame", ["{basename}", "-rompath", "{romfolder};{romdir};{bios}", "-skip_gameinfo"]),
    "Neo Geo": (r"^mame", ["{basename}", "-rompath", "{romfolder};{romdir};{bios}", "-skip_gameinfo"]),
    "Neo Geo CD": (r"^mame", ["neocdz", "-rompath", "{bios}", "-cdrm", "{rom}", "-skip_gameinfo"]),
    "CD-i": (r"^mame", ["cdimono1", "-rompath", "{bios}", "-cdrom", "{rom}", "-skip_gameinfo"]),
    "Intellivision": (r"^mame", ["intv", "-rompath", "{bios}", "-cart", "{rom}", "-skip_gameinfo"]),
    "Vectrex": (r"^mame", ["vectrex", "-rompath", "{bios}", "-cart", "{rom}", "-skip_gameinfo"]),
    "Odyssey 2": (r"^mame", ["{auto}", "-rompath", "{bios}", "-cart", "{rom}", "-skip_gameinfo"]),  # odyssey2, or videopac for PAL
    "Game & Watch": (r"^mame", ["{basename}", "-rompath", "{romfolder};{romdir}", "-skip_gameinfo"]),
    "ColecoVision": (r"openmsx", ["-machine", "ColecoVision_SGM", "-command", "set fullscreen on", "-cart", "{rom}"]),
    "MSX": (r"openmsx", ["-command", "set fullscreen on", "{rom}"]),
    "Atari 5200": (r"atari800", ["-5200", "-fullscreen", "{auto}", "-cart", "{rom}"]),
    "Atari 8-bit": (r"atari800", ["-fullscreen", "{auto}", "{rom}"]),
}
NOT_ROM = set(IMG_EXT) | {".txt", ".nfo", ".xml", ".dat", ".sav", ".srm", ".state", ".cfg", ".ini", ".db", ".json", ".pdf"}
EXE_SKIP = re.compile(r"unins|setup|install|crash|redist|vc_?redist|dxsetup|directx|helper|updat|report|benchmark|server|config|cefprocess|uploader|dotnet|ue4prereq|vcrun", re.I)


# The systems the frontend knows, by maker, in the order they're listed (Settings > Systems and the setup guide).
SYSTEM_GROUPS = [
    ("PlayStation", ["PS5", "PS4", "PS3", "PS2", "PS1", "PSP", "PS Vita"]),
    ("Nintendo", ["Switch 2", "Switch", "Wii U", "Wii", "GameCube", "N64", "64DD", "SNES", "NES", "FDS", "3DS", "DS", "GBA", "GBC", "Game Boy",
                  "Virtual Boy", "Pokemon Mini", "Game & Watch"]),
    ("Xbox", ["Xbox 360", "Xbox"]),
    ("Sega", ["Dreamcast", "Saturn", "Sega CD", "32X", "Genesis", "Master System", "Game Gear", "SG-1000", "NAOMI", "NAOMI 2", "Atomiswave", "Model 3"]),
    ("NEC", ["PC Engine", "PC Engine CD", "PC-FX"]),
    ("SNK", ["Neo Geo", "Neo Geo CD", "Neo Geo Pocket"]),
    ("Atari", ["Atari Jaguar", "Atari Lynx", "Atari 7800", "Atari 5200", "Atari 2600", "Atari ST", "Atari 8-bit"]),
    ("Bandai", ["WonderSwan"]),
    ("Arcade", ["Arcade"]),
    (N("Other consoles"), ["3DO", "CD-i", "ColecoVision", "Intellivision", "Vectrex", "Odyssey 2", "N-Gage"]),
    (N("Computers"), ["DOS", "ScummVM", "C64", "VIC-20", "Amiga", "ZX Spectrum", "Amstrad CPC", "MSX", "Apple II", "Flash"]),
]
# One ROMs folder holds a subfolder per system the user plays; each system's emulator is chosen once (Settings > Systems).
ROM_FOLDERS = [s for _, group in SYSTEM_GROUPS for s in group]
SYSTEM_GROUP = {s: g for g, group in SYSTEM_GROUPS for s in group}
FOLDER_GAMES = {"DOS", "ScummVM"}  # a game is a folder (DOS: its program inside is started; ScummVM: the folder is)
ZIP_GAMES = {"Arcade", "Neo Geo", "Game & Watch", "NAOMI", "NAOMI 2", "Atomiswave", "Model 3", "N-Gage"}  # the archive is the game: never unpacked
# Emulator programs to look for per platform (first found wins); RetroArch covers the retro systems as a fallback.
MESEN, MEDNAFEN, ARES_EXE, MAME = ["mesen*.exe"], ["mednafen*.exe"], ["ares.exe"], ["mame.exe"]
EMU_FIND = {
    "Switch 2": ["eglantine*.exe"],
    "Switch": ["eden*.exe", "citron*.exe", "sudachi*.exe", "suyu*.exe", "yuzu*.exe", "ryujinx*.exe"],
    "PS1": ["duckstation*.exe"], "PS2": ["pcsx2*.exe"], "PS3": ["rpcs3*.exe"], "PS4": ["shadps4*.exe"],
    "PS5": ["kyty_emulator.exe"],  # not kyty*.exe: the launcher and updater sit beside it
    "PSP": ["ppsspp*.exe"], "PS Vita": ["vita3k*.exe"], "GameCube": ["dolphin*.exe"], "Wii": ["dolphin*.exe"], "Wii U": ["cemu*.exe"],
    "3DS": ["azahar*.exe", "lime3ds*.exe", "citra*.exe"], "DS": ["melonds*.exe", "desmume*.exe"], "GBA": ["mgba*.exe"], "GBC": ["mgba*.exe"],
    "Game Boy": ["mgba*.exe"], "SNES": ["snes9x*.exe", "bsnes*.exe", "mesen*.exe"], "N64": ["project64*.exe", "simple64*.exe"],
    "Xbox": ["xemu*.exe"], "Xbox 360": ["xenia*.exe"],
    "NES": MESEN, "FDS": MESEN, "PC Engine": MESEN, "PC Engine CD": MESEN, "WonderSwan": MESEN, "SG-1000": MESEN,
    "Virtual Boy": MEDNAFEN, "Neo Geo Pocket": MEDNAFEN, "Atari Lynx": MEDNAFEN, "PC-FX": MEDNAFEN,
    "Genesis": ARES_EXE, "Sega CD": ARES_EXE, "32X": ARES_EXE, "Master System": ARES_EXE, "Game Gear": ARES_EXE, "64DD": ARES_EXE,
    "Saturn": ["ymir-sdl3.exe"], "Dreamcast": ["flycast*.exe", "redream*.exe"], "NAOMI": ["flycast*.exe"], "NAOMI 2": ["flycast*.exe"],
    "Atomiswave": ["flycast*.exe"], "Model 3": ["supermodel.exe"], "Atari 2600": ["stella*.exe"], "Atari Jaguar": ["bigpemu*.exe"],
    "Atari 7800": MAME, "Arcade": MAME, "Neo Geo": MAME, "Neo Geo CD": MAME, "CD-i": MAME, "Intellivision": MAME, "Vectrex": MAME,
    "Odyssey 2": MAME, "Game & Watch": MAME, "ColecoVision": ["openmsx.exe"], "MSX": ["openmsx.exe"], "Atari 5200": ["atari800.exe"],
    "Atari 8-bit": ["atari800.exe"], "Atari ST": ["hatari.exe"], "N-Gage": ["eka2l1_qt.exe"], "C64": ["x64sc.exe"], "VIC-20": ["xvic.exe"],
    "Amiga": ["amiberry*.exe"], "ZX Spectrum": ["zesarux.exe"], "DOS": ["dosbox.exe"], "ScummVM": ["scummvm.exe"], "Apple II": ["applewin.exe"],
    "Flash": ["ruffle.exe"],
}
# What Settings > Systems installs for each console: (emulator, winget package) for those published there and up to
# date, (emulator, "github") for those downloaded from their own GitHub releases (GITHUB_EMUS), Dolphin's and Hatari's
# own downloads, RetroArch plus one core ("retroarch:<core>"), or "manual": only its project page.
EMU_INSTALL = {
    "PS1": ("DuckStation", "Stenzek.DuckStation"),
    "PS2": ("PCSX2", "PCSX2Team.PCSX2"),
    "PS3": ("RPCS3", "github"),
    "PS4": ("shadPS4", "shadps4-emu.shadPS4"),
    "PS5": ("KytyPS5", "github"),
    "PSP": ("PPSSPP", "PPSSPPTeam.PPSSPP"),
    "PS Vita": ("Vita3K", "Vita3K.Vita3K"),
    "Switch 2": ("Eglantine", "github"),
    "Switch": ("Eden", "Utopia.Eden.MSVC"),
    "Wii U": ("Cemu", "Cemu.Cemu"),
    "Wii": ("Dolphin", "dolphin"),
    "GameCube": ("Dolphin", "dolphin"),
    "N64": ("Project64", "Project64.Project64"),
    "SNES": ("Mesen", "github"),
    "3DS": ("Azahar", "AzaharEmu.Azahar"),
    "DS": ("melonDS", "melonDS.melonDS"),
    "GBA": ("mGBA", "JeffreyPfau.mGBA"),
    "GBC": ("mGBA", "JeffreyPfau.mGBA"),
    "Game Boy": ("mGBA", "JeffreyPfau.mGBA"),
    "Xbox 360": ("Xenia Canary", "github"),
    "Xbox": ("xemu", "xemu-project.xemu"),
    **{s: ("Mesen", "github") for s in ("NES", "FDS", "PC Engine", "PC Engine CD", "WonderSwan", "SG-1000")},
    **{s: ("Mednafen", "MednafenTeam.Mednafen") for s in ("Virtual Boy", "Neo Geo Pocket", "Atari Lynx", "PC-FX")},
    **{s: ("ares", "ares-emulator.ares") for s in ("Genesis", "Sega CD", "32X", "Master System", "Game Gear", "64DD")},
    **{s: ("Flycast", "github") for s in ("Dreamcast", "NAOMI", "NAOMI 2", "Atomiswave")},
    **{s: ("MAME", "MAMEdev.MAME") for s in ("Atari 7800", "Arcade", "Neo Geo", "Neo Geo CD", "CD-i", "Intellivision", "Vectrex", "Odyssey 2", "Game & Watch")},
    **{s: ("openMSX", "github") for s in ("ColecoVision", "MSX")},
    **{s: ("Atari800", "github") for s in ("Atari 5200", "Atari 8-bit")},
    **{s: ("VICE", "VICE-Team.VICE.GTK3") for s in ("C64", "VIC-20")},
    "Saturn": ("Ymir", "github"),
    "Model 3": ("Supermodel", "github"),
    "Atari 2600": ("Stella", "github"),
    "Atari Jaguar": ("BigPEmu", "manual"),
    "Atari ST": ("Hatari", "hatari"),
    "3DO": ("RetroArch", "retroarch:opera"),
    "Pokemon Mini": ("RetroArch", "retroarch:pokemini"),
    "Amstrad CPC": ("RetroArch", "retroarch:cap32"),
    "N-Gage": ("EKA2L1", "github"),
    "Amiga": ("Amiberry", "github"),
    "ZX Spectrum": ("ZEsarUX", "github"),
    "DOS": ("DOSBox Staging", "DOSBoxStaging.DOSBoxStaging"),
    "ScummVM": ("ScummVM", "ScummVM.ScummVM"),
    "Apple II": ("AppleWin", "AppleWin.AppleWin"),
    "Flash": ("Ruffle", "github"),
}
WINGET_ARGS = {"MAMEdev.MAME": ["--location", os.path.join(EMU_HOME, "MAME")]}  # its package needs a folder
# Packages that need to be told their folder, a fixed one in Program Files: given both ways of installing, the elevated
# helper's included (so it isn't a folder the page or the user's own files could change)
FIXED_ARGS = {"Blizzard.BattleNet": ["--location", os.path.join(os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)", "Battle.net")]}
# Downloaded from the project's own GitHub releases: repo, the Windows download's name, the program inside it. Newest
# release first, pre-releases included (Eglantine only makes those, and some KytyPS5 builds have no Windows download).
GITHUB_EMUS = {
    "RPCS3": ("RPCS3/rpcs3-binaries-win", r"_win64.*\.7z$", "rpcs3.exe"),
    "KytyPS5": ("KytyPS5/KytyPS5", r"-Windows-x64\.zip$", "kyty_emulator.exe"),
    "Eglantine": ("Eglantine-Community/Eglantine", r"^eglantine-windows-x86_64\.zip$", "eglantine.exe"),  # (moved from Djihads80/Eglantine, 2026-11)
    "Mesen": ("nesdev-org/MesenCE", r"^Mesen_[0-9.]+_Windows\.zip$", "Mesen.exe"),  # MesenCE: Mesen2 is archived
    "Xenia Canary": ("xenia-canary/xenia-canary", r"^xenia_canary_windows\.7z$", "xenia_canary.exe"),
    "Ymir": ("StrikerX3/Ymir", r"^ymir-windows-x86_64-(AVX2|SSE2)-v[0-9.]+\.zip$", "ymir-sdl3.exe"),  # AVX2 build when the CPU has it
    "Flycast": ("flyinghead/flycast", r"^flycast-win64-[0-9.]+\.zip$", "flycast.exe"),
    "Stella": ("stella-emu/stella", r"^Stella-[0-9.]+[a-z]?-windows\.zip$", "Stella.exe"),
    "openMSX": ("openMSX/openMSX", r"^openmsx-[0-9.]+-windows-vc-x64-bin\.zip$", "openmsx.exe"),
    "Atari800": ("atari800/atari800", r"^atari800-[0-9.]+-win64\.zip$", "atari800.exe"),
    "EKA2L1": ("EKA2L1/EKA2L1", r"^EKA2L1-Windows-x86_64\.zip$", "eka2l1_qt.exe"),  # the rolling build: the old numbered ones don't match
    "Amiberry": ("BlitterStudio/amiberry", r"^amiberry-v[0-9.]+-windows-x64-portable\.zip$", "Amiberry.exe"),
    "ZEsarUX": ("chernandezba/zesarux", r"^ZEsarUX_windows-[0-9.]+\.zip$", "zesarux.exe"),
    "Supermodel": ("trzy/Supermodel", r"^supermodel-.*-windows\.zip$", "Supermodel.exe"),
    "Ruffle": ("ruffle-rs/ruffle", r"^ruffle-[0-9.]+-windows-x86_64\.zip$", "ruffle.exe"),
}
# Each emulator's own project page (Settings > Systems), where it can also be downloaded by hand
EMU_SITES = {
    "DuckStation": "https://www.duckstation.org/", "PCSX2": "https://pcsx2.net/", "RPCS3": "https://rpcs3.net/",
    "shadPS4": "https://shadps4.net/", "KytyPS5": "https://github.com/KytyPS5/KytyPS5", "PPSSPP": "https://www.ppsspp.org/",
    "Vita3K": "https://vita3k.org/", "Eglantine": "https://github.com/Eglantine-Community/Eglantine", "Eden": "https://eden-emu.dev/",
    "Cemu": "https://cemu.info/", "Dolphin": "https://dolphin-emu.org/", "Project64": "https://www.pj64-emu.com/",
    "Mesen": "https://github.com/nesdev-org/MesenCE", "Azahar": "https://azahar-emu.org/", "melonDS": "https://melonds.kuribo64.net/",
    "mGBA": "https://mgba.io/", "Xenia Canary": "https://xenia.jp/", "xemu": "https://xemu.app/",
    "Mednafen": "https://mednafen.github.io/", "ares": "https://ares-emu.net/", "Ymir": "https://github.com/StrikerX3/Ymir",
    "Flycast": "https://github.com/flyinghead/flycast", "Stella": "https://stella-emu.github.io/", "MAME": "https://www.mamedev.org/",
    "BigPEmu": "https://www.richwhitehouse.com/jaguar/", "openMSX": "https://openmsx.org/", "Atari800": "https://atari800.github.io/",
    "EKA2L1": "https://eka2l1.github.io", "VICE": "https://vice-emu.sourceforge.io/", "Amiberry": "https://amiberry.com/",
    "ZEsarUX": "https://github.com/chernandezba/zesarux", "Hatari": "https://www.hatari-emu.org/", "DOSBox Staging": "https://www.dosbox-staging.org/",
    "ScummVM": "https://www.scummvm.org/", "AppleWin": "https://github.com/AppleWin/AppleWin", "Supermodel": "https://supermodel3.com/",
    "Ruffle": "https://ruffle.rs/",
}
SYSTEM_SITES = {"3DO": "https://github.com/libretro/opera-libretro", "Pokemon Mini": "https://docs.libretro.com/library/pokemini/",
                "Amstrad CPC": "https://github.com/libretro/libretro-cap32"}  # RetroArch systems: their core's page


def emulator_for(system):
    return emu_table().get(system, [None])[0]


def system_site(system):
    return SYSTEM_SITES.get(system) or EMU_SITES.get(emulator_for(system))


INSTALL_LOCK = threading.Lock()
JOB_LOCAL = threading.local()  # .job: the queue job this thread is installing, which hears how far it has got


def job_progress(stage, done=None, total=None, percent=None, force=False):
    """Tell the queue job being installed its stage and how far it has got (percent from done/total bytes, or given; None
    when unknown). A no-op outside the queue. A new stage shows at once; the same stage at most about 4 times a second."""
    job = getattr(JOB_LOCAL, "job", None)
    if not job:
        return
    now = time.monotonic()
    if not force and stage == job.get("stage") and now - job.get("at", 0) < 0.25:
        return
    if percent is None and total:
        percent = done * 100 / total
    with QUEUE_COND:
        job.update(stage=stage, progress=None if percent is None else round(min(100, max(0, percent)), 1),
                   done=done, total=total or None, at=now)


class JobCancelled(ValueError):
    """The person cancelled the download a queue job was making (a ValueError, so the job fails quietly and is dropped)."""


def copy_progress(response, output, size=0, limit=0):
    """response -> output in 256 KB pieces as they arrive, telling the queue job how far it's got (from Content-Length, or
    the size the caller knows). limit: stop after that many bytes. A job can be cancelled only while it is in here (see
    cancel_job): the next piece is not read, and the caller's own cleanup removes what was written."""
    total = int(response.headers.get("Content-Length") or 0) or size
    done, job = 0, getattr(JOB_LOCAL, "job", None)
    if job:
        job["cancellable"] = True
    job_progress(N("Downloading"), 0, total, force=True)
    try:
        while not limit or done < limit:
            if job and job.get("cancel"):
                break
            chunk = response.read(min(256 << 10, limit - done) if limit else 256 << 10)
            if not chunk:
                break
            output.write(chunk)
            done += len(chunk)
            job_progress(N("Downloading"), done, total)
    finally:
        if job:
            with QUEUE_COND:  # (cancel_job asks under the same lock: a cancel is either seen here or refused, never lost)
                job["cancellable"] = False
    if job and job.get("cancel"):
        job["stopped"] = True
        raise JobCancelled("Cancelled")
    job_progress(N("Downloading"), done, total or done, force=True)
    return done


def unpack(archive, folder, name):
    """A zip with Python's own reader, anything else (7z) with 7-Zip, or Windows' tar when 7-Zip isn't installed."""
    import zipfile
    os.makedirs(folder, exist_ok=True)
    if archive.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(folder)  # extractall keeps every entry inside folder
        return
    sz = seven_zip()
    tool = sz or shutil.which("tar")
    if not tool:
        raise ValueError(T("Install 7-Zip first to unpack {name}", name=name))
    command = [tool, "x", archive, "-o" + folder, "-y"] if sz else [tool, "-xf", archive, "-C", folder]
    if subprocess.run(command, capture_output=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode:
        raise ValueError(T("Could not unpack {name}. Install 7-Zip and try again.", name=name))


def cpu_avx2():
    try:
        import ctypes
        return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))  # PF_AVX2_INSTRUCTIONS_AVAILABLE
    except (OSError, AttributeError):
        return False


def install_download(name, url, filename, program_name, digest="", size=0, target=None):
    """Download an emulator's archive, unpack it and keep the folder its program is in as C:\\Ultra-Front-End\\Emulators\\<name>
    (target: an installed copy to update). Unpacked over what's there, so its saves and settings stay; a settings file the
    emulator already has is never replaced by the download's default one."""
    import tempfile
    target = target or os.path.join(EMU_HOME, name)
    with tempfile.TemporaryDirectory(prefix="frontend-emu-") as staging:
        archive = os.path.join(staging, filename)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=120) as response, open(archive, "wb") as output:
            copy_progress(response, output, size)
        if digest.startswith("sha256:") and file_sha256(archive) != digest[7:].lower():
            raise ValueError(T("The {name} download was damaged. Try again.", name=name))
        unpacked = os.path.join(staging, "unpacked")
        job_progress(N("Unpacking"))
        unpack(archive, unpacked, name)
        programs = glob.glob(os.path.join(unpacked, "**", program_name), recursive=True)
        if not programs:
            raise ValueError(T("The {name} download has no {program_name}", name=name, program_name=program_name))
        job_progress(N("Setting up"))
        os.makedirs(target, exist_ok=True)
        keep = lambda src, dst: dst if os.path.exists(dst) and dst.lower().endswith(EMU_SETTINGS) else shutil.copy2(src, dst)
        shutil.copytree(os.path.dirname(min(programs, key=len)), target, dirs_exist_ok=True, copy_function=keep)  # the program's folder, whatever wraps it
    return os.path.join(target, program_name)


# A project whose releases include test builds is held to one line of them here ({name: tag pattern}). Eglantine
# publishes daily builds of its main code and a build of every branch (branch-fix-..., branch-exp-...): branches are
# code nobody has reviewed and merged yet, so only the daily builds are used (Sam, 2026-11-08: safety over newest).
GITHUB_TAGS = {"Eglantine": r"^daily-\d{8}$"}


# Ports come from people's own projects, and fake "fixed" builds that steal passwords are common: a port's download is
# only taken from the project itself (not a fork), from a release its owner (or the project's own build robot) made,
# never one whose name or file talks of being fixed, cracked or unlocked, and only as a .zip or .7z.
PORT_BAD = re.compile(r"(?i)\bfixed\b|\bfix(ed)?[-_ ]?(version|build|exe|download)|crack|keygen|loader|bypass|password|unlock(er|ed)?\b|free[-_ ]?download|\.(exe|scr|msi|bat|cmd|vbs|js|lnk)$")
PORT_REPOS = {}


def port_repo_ok(repo):
    """The project itself: not a fork of someone else's, with its own source code, and at least two weeks old."""
    if repo not in PORT_REPOS:
        try:
            info = http_json(f"https://api.github.com/repos/{repo}", timeout=20)
            made = calendar.timegm(time.strptime(info.get("created_at", "2100-01-01T00:00:00Z")[:19], "%Y-%m-%dT%H:%M:%S"))
            PORT_REPOS[repo] = (not info.get("fork") and not info.get("archived") and (info.get("size") or 0) > 500
                                and time.time() - made > 14 * 86400, info.get("owner", {}).get("login", "").lower(), info.get("fork") and (info.get("parent") or {}).get("full_name"))
        except (urllib.error.URLError, ValueError):
            return False
    return PORT_REPOS[repo][0]


def port_release_ok(repo, release):
    if not port_repo_ok(repo):
        return False
    author = (release.get("author") or {}).get("login", "").lower()
    if author not in (PORT_REPOS[repo][1], "github-actions[bot]"):
        return False  # uploaded by someone else, even on the project's own page
    words = " ".join([release.get("name") or "", release.get("tag_name") or "", *[a["name"] for a in release.get("assets", [])]])
    return not PORT_BAD.search(words) and all(a["name"].lower().endswith((".zip", ".7z", ".txt", ".tar.gz", ".tar.zst", ".appimage", ".json", ".patch", ".xz", ".dmg"))
                                             or "sha256" in a["name"].lower() for a in release.get("assets", []))


def github_api(url):
    """GitHub's API, with its hourly limit for computers that aren't signed in (60 requests) said in words, not as
    "HTTP Error 403"."""
    try:
        return http_json(url, timeout=30)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise ValueError(T("GitHub is limiting how often this PC can ask for downloads. Try again in an hour")) from e
        raise


def github_latest(name):
    """The newest Windows download of a GitHub emulator: (asset, published) or (None, "")."""
    repo, pattern, program_name = GITHUB_EMUS[name]
    releases = github_api(f"https://api.github.com/repos/{repo}/releases?per_page=30")
    try:  # the list isn't always newest first (RPCS3's is by tag name), so the newest full release goes in too
        releases = [github_api(f"https://api.github.com/repos/{repo}/releases/latest")] + releases
    except (urllib.error.URLError, ValueError):  # none yet: Eglantine only makes pre-releases
        pass
    if name in PORT_NAMES:
        releases = [r for r in releases if port_release_ok(repo, r)]
    else:  # the emulators' own projects (fixed in the app): never a release that talks of being fixed, cracked or unlocked
        releases = [r for r in releases if not PORT_BAD.search(" ".join([r.get("name") or "", r.get("tag_name") or "", *[a["name"] for a in r.get("assets", [])]]))]
    avx2 = cpu_avx2()
    line = GITHUB_TAGS.get(name)  # a project whose releases include test builds of single fixes: only its regular line
    found = sorted(((r.get("published_at") or "", a) for r in releases if not r.get("draft") and (not line or re.search(line, r.get("tag_name") or ""))
                    for a in r.get("assets", []) if re.search(pattern, a["name"]) and (avx2 or "AVX2" not in a["name"])),
                   key=lambda x: (x[0], "AVX2" in x[1]["name"]), reverse=True)
    return (found[0][1], found[0][0]) if found else (None, "")


def on_project(url, repo):
    """A download from the project's own releases. GitHub's names ignore letter case and no two projects differ only
    by it, so neither does this. (A project that moves to a new owner, as Eglantine did, is updated here by hand.)"""
    return url.lower().startswith(f"https://github.com/{repo}/releases/download/".lower())


def install_from_github(name, target=None):
    repo, pattern, program_name = GITHUB_EMUS[name]
    asset, published = github_latest(name)
    if not asset:
        raise ValueError(T("{name} has no Windows download right now. Its project page may have one.", name=name))
    url = asset["browser_download_url"]
    if not on_project(url, repo):  # (it says where it is, so a project that moved can be told from a bad download)
        raise ValueError(T("{name}'s download isn't on its own project ({site}{path}, not github.com/{repo})", name=name, site=urllib.parse.urlparse(url).netloc, path='/'.join(urllib.parse.urlparse(url).path.split('/')[:3]), repo=repo))
    # GitHub's SHA-256 of the file, on everything uploaded since mid-2025
    exe = install_download(name, url, asset["name"], program_name, asset.get("digest") or "", asset.get("size") or 0, target)
    versions = load("emu-versions.json", {})
    tag = (re.search(r"/releases/download/([^/]+)/", url) or [None, ""])[1]
    versions[name] = {"asset": asset["name"], "published": published, "tag": urllib.parse.unquote(tag), "folder": os.path.dirname(exe), "at": time.time()}
    EMU_VERSIONS.clear()
    store("emu-versions.json", versions)
    return exe


def install_hatari():
    """Hatari publishes on its own GitLab (framagit), not GitHub: the newest release's 64-bit Windows zip."""
    releases = http_json("https://framagit.org/api/v4/projects/hatari%2Fhatari/releases", timeout=30)
    for r in sorted(releases, key=lambda r: r.get("released_at") or "", reverse=True):
        for link in (r.get("assets") or {}).get("links", []):
            url = link.get("url") or ""
            if url.startswith("https://framagit.org/hatari/") and re.search(r"/hatari-[0-9.]+_windows64\.zip$", url):
                return install_download("Hatari", url, url.rsplit("/", 1)[1], "hatari.exe")
    raise ValueError(T("Hatari has no Windows download right now. Its project page may have one."))


CORE_URL = "https://buildbot.libretro.com/nightly/windows/x86_64/latest/{}_libretro.dll.zip"


def install_core(retroarch, core):
    """One RetroArch core from libretro's own build server into RetroArch's cores folder (never replacing one)."""
    import io
    import zipfile
    dll = os.path.join(os.path.dirname(retroarch), "cores", f"{core}_libretro.dll")
    if os.path.isfile(dll):
        return dll
    with urllib.request.urlopen(urllib.request.Request(CORE_URL.format(core), headers={"User-Agent": UA}), timeout=120) as response:
        if not response.geturl().startswith("https://buildbot.libretro.com/"):
            raise ValueError(T("The core download went somewhere other than libretro's build server"))
        buffer = io.BytesIO()
        copy_progress(response, buffer, limit=200 << 20)
        data = buffer.getvalue()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            body = z.read(f"{core}_libretro.dll")  # that one file, at the top: nothing else in the zip is used
    except (zipfile.BadZipFile, KeyError):
        raise ValueError(T("The {core} core download was damaged. Try again.", core=core))
    if body[:2] != b"MZ":
        raise ValueError(T("The {core} core download isn't a program for this computer", core=core))
    job_progress(N("Setting up"))
    os.makedirs(os.path.dirname(dll), exist_ok=True)
    with open(dll + ".part", "wb") as f:
        f.write(body)
    os.replace(dll + ".part", dll)
    return dll


def install_dolphin():
    # Official release, verified against https://dolphin-emu.org/download/.
    import tempfile
    target = os.path.join(EMU_HOME, "Dolphin-2609a")
    exe = os.path.join(target, "Dolphin-x64", "Dolphin.exe")
    if not os.path.isfile(exe):
        with tempfile.TemporaryDirectory(prefix="frontend-dolphin-") as staging:
            archive = os.path.join(staging, "dolphin.7z")
            req = urllib.request.Request("https://dl.dolphin-emu.org/releases/2609a/dolphin-2609a-x64.7z", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as response, open(archive, "wb") as output:
                copy_progress(response, output)
            job_progress(N("Unpacking"))
            unpacked = os.path.join(staging, "unpacked")
            os.makedirs(unpacked)
            sz = seven_zip()
            tool = sz or shutil.which("tar")
            if not tool:
                raise ValueError(T("Install 7-Zip first to unpack Dolphin"))
            command = [tool, "x", archive, "-o" + unpacked, "-y"] if sz else [tool, "-xf", archive, "-C", unpacked]
            result = subprocess.run(command, capture_output=True, timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode or not os.path.isfile(os.path.join(unpacked, "Dolphin-x64", "Dolphin.exe")):
                raise ValueError(T("Could not unpack the Dolphin release. Install 7-Zip and try again."))
            job_progress(N("Setting up"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copytree(unpacked, target, dirs_exist_ok=True)
    return exe


# winget redraws its download bar in place (\r, and \b for its spinner): "##########....  12.5 MB / 34.2 MB", or a percentage
WINGET_BYTES = re.compile(r"(\d+(?:\.\d+)?)\s*(B|KB|MB|GB)\s*/\s*(\d+(?:\.\d+)?)\s*(B|KB|MB|GB)")
WINGET_PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
SIZE_UNITS = {"B": 1, "KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30}


def winget_progress(text, seen):
    """Follow winget's download in the newest of its output; once it's downloaded, the install itself (no percent)."""
    if seen["installing"]:
        return
    if "Starting package install" in text or "Successfully verified installer hash" in text:
        seen["installing"] = True
        return job_progress(N("Installing"), force=True)
    newest = [piece for piece in re.split(r"[\r\n\b]+", text) if piece.strip()][-1:]
    sizes = WINGET_BYTES.findall(newest[0]) if newest else []
    if sizes:
        done, total = (round(float(n) * SIZE_UNITS[u]) for n, u in (sizes[-1][:2], sizes[-1][2:]))
        job_progress(N("Downloading"), min(done, total), total)
    elif newest and WINGET_PERCENT.search(newest[0]):
        job_progress(N("Downloading"), percent=float(WINGET_PERCENT.findall(newest[0])[-1]))
    else:
        return
    job = getattr(JOB_LOCAL, "job", None)
    if job and job.get("progress") is not None and job["progress"] >= 100:
        seen["installing"] = True
        job_progress(N("Installing"), force=True)


INSTALL_HINT = 60  # seconds of quiet before the page suggests answering a window the installer opened
INSTALL_STALLED = 300  # seconds of quiet before the install is stopped
INSTALL_LONGEST = 2700  # however busy it looks, never longer than this
WINGET_STALLED = 0x8A15FFF1  # the elevated helper's answer when it stopped a stalled install
STALLED_TEXT = N("{name}'s installer stopped responding, so it was stopped after 5 minutes. It may have been waiting for a "
                  "window hidden behind Ultra Front End. Try again, or install it from its own website.")


def tree_cpu(pid):
    """CPU seconds used so far by a process and everything it started (those this program may look at)."""
    import ctypes
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(ctypes.c_ulonglong)] * 4
    total = 0
    for p in process_tree(pid):
        h = k32.OpenProcess(0x1000, False, p)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        times = [ctypes.c_ulonglong() for _ in range(4)]
        if k32.GetProcessTimes(h, *[ctypes.byref(x) for x in times]):
            total += times[2].value + times[3].value  # kernel + user, in 100 ns
        k32.CloseHandle(h)
    return total / 1e7


def msi_busy():
    """Windows Installer is installing something (its execute mutex exists): MSI packages run in its own service, outside winget's
    process tree, so their work doesn't show up in tree_cpu."""
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenMutexW.restype = ctypes.c_void_p
    k32.OpenMutexW.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_wchar_p]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k32.OpenMutexW(0x00100000, False, "Global\\_MSIExecute")  # SYNCHRONIZE
    if h:
        k32.CloseHandle(h)
        return True
    return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED: there, but not ours to open


def watch_install(proc, last_output, hint=True):
    """Waits for winget to finish. Returns its exit code, or None if it was stopped: nothing from it for INSTALL_STALLED seconds
    (no output, no CPU used by it or anything it started, Windows Installer idle), which is usually an installer waiting on
    a window nobody can see. hint: say so on the page after a minute of quiet."""
    start = active = time.time()
    cpu, hinted = tree_cpu(proc.pid), False
    while True:
        try:
            return proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        now, used = time.time(), tree_cpu(proc.pid)
        if used - cpu > 0.2 or msi_busy():
            active = now
        cpu, active = used, max(active, last_output[0])
        if hint and not hinted and now - active > INSTALL_HINT:
            hinted = True
            job_progress(N("Still installing. If a window popped up, answer it"), force=True)
        elif hinted and now - active < 5:
            hinted = False
            job_progress(N("Installing"), force=True)
        if now - active > INSTALL_STALLED or now - start > INSTALL_LONGEST:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
            return None


def winget_install(package_id, name, plain=False):
    """plain: without asking for C:\\Ultra-Front-End\\Emulators (the second go, if an installer won't take a folder)."""
    try:
        return winget_install_once(package_id, name, plain)
    except ValueError as e:
        if plain or not emu_location(package_id) or not getattr(e, "winget_code", None):
            raise
        return winget_install(package_id, name, plain=True)


def winget_install_once(package_id, name, plain=False):
    import codecs
    winget = shutil.which("winget")
    if not winget:
        raise ValueError(T("Install Microsoft App Installer from the Microsoft Store first, then restart the frontend"))
    if package_id in broker_packages() and start_broker():  # one administrator prompt for all of setup's installs
        code, text = winget_via_broker(package_id, name, plain)
        if code != BROKER_NO_WINGET:  # (it couldn't find winget where only administrators can change it: the usual way)
            return winget_result(package_id, name, code, [text])
    where = "" if plain else emu_location(package_id)
    if where:
        os.makedirs(where, exist_ok=True)
    proc = subprocess.Popen(
        [winget, "install", "--id", package_id, "--exact", "--source", "winget", *WINGET_ARGS.get(package_id, []), *FIXED_ARGS.get(package_id, []),
         *(["--location", where] if where else []),
         "--accept-source-agreements", "--accept-package-agreements", "--disable-interactivity", "--silent"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out, job, last_output = [], getattr(JOB_LOCAL, "job", None), [time.time()]

    def pump():  # read the output as it streams (read1: whatever has arrived), for the progress and the log
        JOB_LOCAL.job = job
        decoder, recent, seen = codecs.getincrementaldecoder("utf-8")("replace"), "", {"installing": False}
        while True:
            chunk = proc.stdout.read1(65536)
            if not chunk:
                break
            text = decoder.decode(chunk)
            out.append(text)
            last_output[0] = time.time()
            recent = (recent + text)[-400:]  # a redraw split across two reads still parses
            winget_progress(recent, seen)
        out.append(decoder.decode(b"", True))

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    try:
        code = watch_install(proc, last_output)
    finally:
        reader.join(30)
    return winget_result(package_id, name, WINGET_STALLED if code is None else code, out)


def winget_result(package_id, name, code, out):
    if code & 0xffffffff not in (0, 0x8A15002B):  # already installed with no upgrade is also success
        with open(os.path.join(DATA, "emulator-install.log"), "a", encoding="utf-8") as log:
            log.write(f"--- {time.strftime('%Y-%m-%d %H:%M')} winget install {package_id}: code {code & 0xffffffff:#x}"
                      f"{' (stopped: no activity)' if code & 0xffffffff == WINGET_STALLED else ''}\n{''.join(out)}\n")
        if code & 0xffffffff == WINGET_STALLED:
            raise ValueError(Tv(STALLED_TEXT, name=name))
        e = ValueError(T("{name} didn't install (winget code {code}). Try again, or use its project page. Details are in emulator-install.log in the data folder.",
                         name=name, code=f"{code & 0xffffffff:#x}"))
        e.winget_code = code  # (winget_install tries once more without the folder on this one: the text is in the page's language)
        raise e


# ---------- one administrator prompt for setup's installs ----------
# Some winget installers (the game launchers, several emulators) each ask Windows for administrator rights, sometimes behind
# the full-screen frontend. Instead, Windows asks once: an elevated copy of this program (--install-broker) runs the
# installs, then closes. It only ever runs "winget install" for a package in the app's own tables, so nothing else on the
# PC can use it to run something as administrator. Not for standard accounts: if another person's administrator account
# approved it, the installs would land in that person's user folder.
BROKER = {"token": "", "seen": 0.0, "jobs": [], "next": 0, "out": {}, "done": {}, "declined": 0.0}
BROKER_COND = threading.Condition()
ADMINISTRATORS = "S-1-5-32-544"
BROKER_NO_WINGET = 0x8A15FFF0  # the elevated helper's answer when there's no winget it can trust


def protected_winget():
    """winget.exe in its own package folder in Program Files › WindowsApps, which only administrators can change; never
    the copy found through PATH (the user's own PATH and WindowsApps alias folder are theirs to change, so a planted
    winget there would run as administrator). The newest version, or ""."""
    root = os.path.join(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files", "WindowsApps")
    found = []
    for folder in glob.glob(os.path.join(glob.escape(root), "Microsoft.DesktopAppInstaller_*__8wekyb3d8bbwe")):
        exe = os.path.join(folder, "winget.exe")
        real = os.path.realpath(exe)
        if os.path.isfile(real) and os.path.normcase(real).startswith(os.path.normcase(os.path.realpath(root)) + os.sep):
            found.append((version_key(os.path.basename(folder).split("_")[1]), real))
    return max(found)[1] if found else ""


def emu_location(package_id):
    """C:\\Ultra-Front-End\\Emulators\\<emulator> for an emulator's winget package (RetroArch's included), else "". Made
    from the app's own tables and fixed folder, never from a request. Installers that ignore it go to their usual place."""
    if package_id in WINGET_ARGS or package_id in FIXED_ARGS:
        return ""
    names = {p[1]: p[0] for p in EMU_INSTALL.values() if p and p[1]}
    names["Libretro.RetroArch"] = "RetroArch"
    name = names.get(package_id)
    return os.path.join(EMU_HOME, re.sub(r'[<>:"/\\|?*]', "", name)) if name else ""


def plain_folder(path):
    """True if no part of the path that exists is a link or junction to somewhere else: the elevated helper only installs
    into C:\\Ultra-Front-End\\Emulators when it is really there (the folder is the user's, so it could be pointed elsewhere)."""
    part = path
    while True:
        if os.path.lexists(part) and (os.path.islink(part) or os.path.normcase(os.path.realpath(part)) != os.path.normcase(os.path.abspath(part))):
            return False
        parent = os.path.dirname(part)
        if parent == part:
            return True
        part = parent


def broker_packages():
    """The winget packages the elevated helper may install: the launchers' and the emulators' (MAME's needs a folder in the
    user's own home, so it installs the usual way)."""
    ids = {wid for _, _, wid in LAUNCHERS} | {"Libretro.RetroArch"}
    ids |= {p[1] for p in EMU_INSTALL.values() if p and re.fullmatch(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", p[1] or "")}
    return ids - set(WINGET_ARGS)


def broker_alive():
    return bool(BROKER["token"]) and time.time() - BROKER["seen"] < 40


def start_broker():
    """Windows' prompt, once, for the elevated install helper. False if it can't be used (then installers ask as usual)."""
    if broker_alive():
        return broker_alive()
    if time.time() - BROKER["declined"] < 600 or ADMINISTRATORS not in token_groups():
        return False
    import secrets
    token = secrets.token_hex(16)
    with BROKER_COND:
        BROKER.update(token=token, seen=0.0)
    exe = frontend_exe()
    args = f"--install-broker {PORT} {token}"
    if not getattr(sys, "frozen", False):  # from source: Python runs frontend.py
        exe, args = sys.executable, subprocess.list2cmdline([os.path.join(ROOT, "frontend.py")]) + " " + args
    try:
        shell_runas(exe, args)
    except ValueError:
        BROKER["declined"] = time.time()  # no for now: the installers ask as usual, and setup can offer again later
        return False
    deadline = time.time() + 30
    while time.time() < deadline and not broker_alive():
        time.sleep(0.3)
    return broker_alive()


def shell_runas(program, params):
    """Start a program through Windows' administrator prompt without waiting for it."""
    import ctypes
    import ctypes.wintypes as W

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", W.DWORD), ("fMask", W.ULONG), ("hwnd", W.HWND), ("lpVerb", W.LPCWSTR), ("lpFile", W.LPCWSTR), ("lpParameters", W.LPCWSTR),
                    ("lpDirectory", W.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", W.HINSTANCE), ("lpIDList", ctypes.c_void_p), ("lpClass", W.LPCWSTR),
                    ("hkeyClass", W.HKEY), ("dwHotKey", W.DWORD), ("hIcon", W.HANDLE), ("hProcess", W.HANDLE)]
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(Info)]
    info = Info(cbSize=ctypes.sizeof(Info), fMask=0x100, lpVerb="runas", lpFile=program, lpParameters=params, nShow=0)  # NOASYNC, hidden
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        raise ValueError(T("Windows' permission prompt was cancelled") if ctypes.get_last_error() == 1223 else T("Windows' permission prompt couldn't open"))


def winget_via_broker(package_id, name, plain=False):
    """winget install through the elevated helper: its output comes back as it runs, for the progress bar. Returns winget's exit code."""
    where = "" if plain else emu_location(package_id)
    if where:
        os.makedirs(where, exist_ok=True)  # made by the user's own copy, so it's theirs; the helper checks it's really there
    with BROKER_COND:
        BROKER["next"] += 1
        job = BROKER["next"]
        BROKER["jobs"].append({"id": job, "package": package_id, "plain": bool(plain)})
        BROKER["out"][job] = []
        BROKER_COND.notify_all()
    seen, recent, deadline, everything = {"installing": False}, "", time.time() + INSTALL_LONGEST + 300, []
    heard, hinted = time.time(), False
    while True:
        with BROKER_COND:
            BROKER_COND.wait_for(lambda: BROKER["out"][job] or job in BROKER["done"] or not broker_alive(), timeout=5)
            chunks, BROKER["out"][job] = BROKER["out"][job], []
            code = BROKER["done"].pop(job, None)
        for text in chunks:
            everything.append(text)
            heard = time.time()
            recent = (recent + text)[-400:]
            winget_progress(recent, seen)
        if not hinted and time.time() - heard > INSTALL_HINT:  # (the elevated helper does the stopping: it can see the installer)
            hinted = True
            job_progress(N("Still installing. If a window popped up, answer it"), force=True)
        elif hinted and chunks:
            hinted = False
            job_progress(N("Installing"), force=True)
        if code is not None:
            BROKER["out"].pop(job, None)
            return code, "".join(everything)
        if not broker_alive() or time.time() > deadline:
            with BROKER_COND:
                BROKER["jobs"] = [j for j in BROKER["jobs"] if j["id"] != job]
            raise ValueError(T("{name}: the installer helper stopped. Try again.", name=name))


def install_broker(port, token):
    """The elevated side (--install-broker): asks the helper for installs, runs winget for each, sends the output back.
    Leaves after ten idle minutes, or once the helper is gone."""
    try:
        broker_loop(port, token)
    except Exception:  # whatever happens, it just goes (an error box from a hidden administrator process would only confuse)
        pass


def broker_loop(port, token):
    import codecs
    base, last_job, last_answer = f"http://127.0.0.1:{int(port)}/api/broker", time.time(), time.time()
    allowed, system32 = broker_packages(), os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32")

    def post(path, body):
        try:
            req = urllib.request.Request(base + path, data=json.dumps({**body, "token": token}).encode(), headers={"Content-Type": "application/json", "X-Frontend": "1"})
            urllib.request.urlopen(req, timeout=15).read()
        except (OSError, ValueError):
            pass
    while time.time() - last_job < 600 and time.time() - last_answer < 60:
        try:
            with urllib.request.urlopen(f"{base}/next?token={token}", timeout=40) as r:
                job = json.loads(r.read() or b"{}")
            last_answer = time.time()
        except (OSError, ValueError):
            time.sleep(2)
            continue
        if not isinstance(job, dict) or not job:
            continue
        last_job = time.time()
        if not isinstance(job.get("package"), str) or job["package"] not in allowed:  # only the app's own packages, whatever is asked
            post("/done", {"job": job.get("id"), "exit": 1})
            continue
        winget = protected_winget()
        if not winget:
            post("/done", {"job": job.get("id"), "exit": BROKER_NO_WINGET})
            continue
        where = "" if job.get("plain") else emu_location(job["package"])  # the app's own folder for it, never one from the request
        if where and not (os.path.isdir(where) and plain_folder(where)):
            where = ""  # not there, or pointed somewhere else: installed to its usual place
        proc = subprocess.Popen([winget, "install", "--id", job["package"], "--exact", "--source", "winget", *FIXED_ARGS.get(job["package"], []),
                                 *(["--location", where] if where else []), "--accept-source-agreements",
                                 "--accept-package-agreements", "--disable-interactivity", "--silent"], cwd=system32,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        decoder, last_output = codecs.getincrementaldecoder("utf-8")("replace"), [time.time()]

        def pump(job_id=job["id"]):
            while True:
                chunk = proc.stdout.read1(65536)
                if not chunk:
                    break
                last_output[0] = time.time()
                post("/out", {"job": job_id, "text": decoder.decode(chunk)})
        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        running = threading.Event()

        def heartbeat():  # an installer quiet for a while (no output) isn't this helper gone: it says so every 15 s
            while not running.wait(15):
                post("/out", {"job": None})
        threading.Thread(target=heartbeat, daemon=True).start()
        try:
            code = watch_install(proc, last_output, hint=False)
        finally:
            running.set()
        reader.join(30)
        post("/done", {"job": job["id"], "exit": WINGET_STALLED if code is None else code & 0xffffffff})
        last_answer = last_job = time.time()  # a long install isn't the helper going quiet


def connect_emulator(package, exe=None):
    """Give every console this package plays its program (found, or the one just installed), keeping the user's own choices."""
    found = {} if exe else find_emulators()  # (the slow search first: settings changed meanwhile aren't stored over)
    with CONFIG_LOCK:
        cfg = config()
        for console, candidate in emu_table().items():
            path = exe or found.get(console)
            current = cfg.get("emulators", {}).get(console, {}).get("path")
            if candidate == package and path and not (current and os.path.exists(current)):  # (or the chosen one has gone)
                cfg.setdefault("emulators", {})[console] = {"path": path, "args": emulator_args(path, (system_info(console) or {"cores": []})["cores"], console)}
        store("config.json", cfg)
    return cfg


def install_emulator(system):
    package = emu_table().get(system)
    if not package:
        raise ValueError(T("Installation is not available for this console yet"))
    if package[1] == "manual":
        raise ValueError(T("{name} can't be installed from here. Download it from its project page, then choose its program.", name=package[0]))
    if not INSTALL_LOCK.acquire(blocking=False):
        raise ValueError(T("An emulator installation is already running"))
    try:
        source = package[1]
        if source.startswith("retroarch:"):  # RetroArch once, then this console's core into its cores folder
            ra = find_emulators(keep_retroarch=True).get("_retroarch")
            if not ra:
                winget_install("Libretro.RetroArch", "RetroArch")
                ra = find_emulators(keep_retroarch=True).get("_retroarch")
            if not ra:
                raise ValueError(T("RetroArch installed, but its program wasn't found. Choose it with Choose program."))
            install_core(ra, source.split(":", 1)[1])
            cfg = connect_emulator(package, ra)
        elif source in ("dolphin", "github", "hatari"):
            cfg = connect_emulator(package, install_dolphin() if source == "dolphin" else install_hatari() if source == "hatari" else install_from_github(package[0]))
        else:
            winget_install(source, package[0])
            job_progress(N("Setting up"))
            cfg = connect_emulator(package)
        job_progress(N("Setting up"))
        scan()
        return {**settings_view(), "installedEmulator": package[0], "detected": bool(cfg.get("emulators", {}).get(system, {}).get("path"))}
    except subprocess.TimeoutExpired:
        raise ValueError(T("Installation timed out. Check Windows for an installer prompt before trying again."))
    finally:
        INSTALL_LOCK.release()


FIND_SKIP = {"windows", "$recycle.bin", "system volume information", "steamapps", "steamlibrary", "node_modules", "windowsapps", "programdata", "appdata"}


def system_info(name):
    return next(({"system": s, "thumbs": t, "exts": e.split(), "cores": c} for _, s, t, e, c in SYSTEMS if s == name), None)


def find_emulators(keep_retroarch=False):
    """Look in the usual install places for known emulators. Returns {platform: exe path} (and RetroArch as "_retroarch")."""
    import fnmatch
    home = os.path.expanduser("~")
    roots = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"), os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages"),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links"),
             EMU_HOME, os.path.join(home, "Emulators"), os.path.join(home, "Desktop"), os.path.join(home, "Downloads"), os.path.join(home, "Documents"),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "DOSBox"), "C:\\RetroArch-Win64",  # DOSBox Staging's and RetroArch's own installers
             "C:\\Emulators", "C:\\Games"] + [f"{d}:\\" for d in "DEFGH" if os.path.isdir(f"{d}:\\")]
    found = {}
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        base = root.rstrip("\\/").count(os.sep)
        for dirpath, dirs, files in os.walk(root):
            if dirpath.count(os.sep) - base >= 3:
                dirs[:] = []
            dirs[:] = [d for d in dirs if d.lower() not in FIND_SKIP]
            for f in sorted(files, key=lambda name: ("-sdl" in name.lower(), name.lower())):
                fl = f.lower()
                if not fl.endswith(".exe") or EXE_SKIP.search(fl) or re.search(r"[-_](cli|cmd|nogui|room)\b", fl):  # want the normal app (azahar-room is its netplay server)
                    continue
                for platform, pats in EMU_FIND.items():
                    if platform not in found and any(fnmatch.fnmatch(fl, p) for p in pats):
                        found[platform] = os.path.join(dirpath, f)
                if fl == "retroarch.exe":
                    found.setdefault("_retroarch", os.path.join(dirpath, f))
    ra = found.pop("_retroarch", None)
    if ra:  # RetroArch fills any retro platform that has a matching core installed
        for name in ROM_FOLDERS:
            info = system_info(name)
            if name not in found and info and info["cores"] and emulator_args(ra, info["cores"])[1:2] == ["-L"]:
                found[name] = ra
    if ra and keep_retroarch:
        found["_retroarch"] = ra
    return found


def auto_emulators(cfg, found=None):
    """Fill in emulators for platforms that don't have one yet (or whose program has gone). Returns how many were added."""
    emus, added = cfg.setdefault("emulators", {}), 0
    for platform, exe in (find_emulators() if found is None else found).items():
        if platform not in emus or not os.path.exists(emus[platform].get("path") or ""):
            info = system_info(platform) or {"cores": []}
            emus[platform] = {"path": exe, "args": emulator_args(exe, info["cores"], platform)}
            added += 1
    return added


ARCHIVES = [".zip", ".7z"]  # any console folder may hold zipped games
# Emulators that open zipped games themselves; for the rest the game is unpacked on first play.
ZIP_OK = re.compile(r"retroarch|snes9x|bsnes|mesen|mgba|project64|simple64|fceux|nestopia|blastem|kega|visualboy|vba|gens|higan|ares", re.I)
def seven_zip():
    """7-Zip's program, looked for each time it's needed (it may have been installed since the helper started)."""
    return next((p for p in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe") if os.path.isfile(p)), None) or shutil.which("7z") or shutil.which("7zz")


def detect_system(folder):
    name = os.path.basename(folder.rstrip("\\/")).lower()
    for pat, sysname, thumbs, exts, cores in SYSTEMS:
        if re.search(pat, name):
            return {"system": sysname, "thumbs": thumbs, "exts": list(dict.fromkeys(exts.split() + ARCHIVES)), "cores": cores}
    return {"system": os.path.basename(folder.rstrip("\\/")), "thumbs": None, "exts": None, "cores": []}


RA_BIOS = {"3DO", "Pokemon Mini"}  # RetroArch systems whose core reads its BIOS from the system folder


def emulator_args(emu, cores, system=None):
    name = os.path.basename(emu).lower()
    if "retroarch" in name:
        for core in cores:
            dll = os.path.join(os.path.dirname(emu), "cores", f"{core}_libretro.dll")
            if os.path.isfile(dll):
                return ["-f", "-L", dll, *(["--appendconfig", "{bioscfg}"] if system in RA_BIOS else []), "{rom}"]
        return ["-f", "{rom}"]
    pat, args = CONSOLE_ARGS.get(system, (None, None))
    if pat and re.search(pat, name):
        return list(args)
    for pat, args in EMU_ARGS:
        if re.search(pat, name):
            return list(args)
    return ["{rom}"]


def best_exe(folder, exts=(".exe",)):
    exes = []
    base = folder.rstrip("\\/").count(os.sep)
    for dirpath, dirs, files in os.walk(folder):
        if dirpath.count(os.sep) - base >= 3:
            dirs[:] = []
        for f in files:
            if f.lower().endswith(exts) and not EXE_SKIP.search(f):
                p = os.path.join(dirpath, f)
                exes.append(p)
    if not exes:
        return None
    want = norm(os.path.basename(folder))
    # Prefer an exe named like the folder, then the shallowest, then the biggest.
    return max(exes, key=lambda p: (bool(want) and (norm(os.path.splitext(os.path.basename(p))[0]) in want or want in norm(os.path.basename(p))),
                                    -p.count(os.sep), file_size(p)))


def file_size(p):
    """A file's size, or 0 when it has gone (a game updating) or can't be read: one file never stops a whole scan."""
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


# ---------------------------------------------------------------- Steam artwork for games from other shops
# A game from Epic, GOG, EA, Ubisoft, Battle.net, Rockstar, Amazon, Xbox or an own app that is still without a cover (the shop's
# own data gave none, and a SteamGridDB key had none) gets the cover of the Steam game with the same name. The name goes to
# Steam's store search once; the answer (the app id, or none) is kept in steam-match.json and a none is asked again only after
# 14 days. Scans never ask: they use what the file holds, and steam_cover_pass fills it in the background.
STEAM_MATCH_RETRY = 14 * 86400
STEAM_GAP = 1.5  # seconds between two searches, as warm_details spaces its Steam lookups
STEAM_MATCH_LOCK = threading.Lock()
# an edition's name after the game's ("Remastered" and "Remake" are not here: they are another game's art)
STEAM_EDITION_TAIL = re.compile(r"(?i)[\s:\u2013\u2014-]+\(?(?:the )?(?:game of the year|goty|definitive|deluxe|digital deluxe|complete|standard|ultimate|gold|premium|special) edition\)?\s*$")


def steam_match_terms(title):
    """(search term, keys a Steam name must equal): the title and, when it ends in one of the edition names above, the game's."""
    t = re.sub(r"\s+", " ", re.sub(r"[\u2122\u00ae\u00a9]", "", title)).strip()
    base = STEAM_EDITION_TAIL.sub("", t).strip()
    if not copy_key(base):
        base = t
    return base[:120], [k for k in dict.fromkeys((copy_key(t), copy_key(base))) if k]


def steam_match_search(title):
    """The Steam app id of the game named exactly like this title (or like it without its edition name), else "". Steam's
    search marks DLC and soundtracks "app" too, so the exact name is what tells the game apart. Raises what the request does."""
    term, keys = steam_match_terms(title)
    if not keys:
        return ""
    found = http_json("https://store.steampowered.com/api/storesearch/?" + urllib.parse.urlencode({"term": term, "l": "english", "cc": "US"}), timeout=6)
    items = found.get("items") if isinstance(found, dict) else None
    if not isinstance(items, list):
        raise ValueError("no items")
    for key in keys:  # the full title first, then without the edition
        for i in items:
            if isinstance(i, dict) and i.get("type", "app") in ("app", "game") and isinstance(i.get("name"), str) \
                    and isinstance(i.get("id"), int) and copy_key(i["name"]) == key:
                return str(i["id"])
    return ""


def steam_match_cover(appid):
    """The tall cover address of a Steam app: from Steam's store service, else its library_600x900 when that exists; "" when it
    has none. None when Steam couldn't be asked (nothing is kept then, the next pass asks again)."""
    art = steam_store_art([appid])
    if appid not in art:
        return None
    return art[appid] or (STEAM_CDN.format(appid) if remote_ok(STEAM_CDN.format(appid)) else "")


def steam_match_fresh(rec):
    """A kept answer that still holds: a cover found stays, a none (or a game without a tall cover) is asked again after 14 days."""
    return isinstance(rec, dict) and (bool(rec.get("cover")) or time.time() - rec.get("t", 0) < STEAM_MATCH_RETRY)


def steam_art_wanted(g):
    """A game that Steam's art may be looked up for: a PC game from a shop or an own app, with no cover of its own."""
    return not g["cover"] and not g.get("custom") and not g.get("isFolder") and not g.get("appid") and g.get("source") not in ("Emulators", "Cloud") \
        and bool(copy_key(g["title"]))


def apply_steam_covers(games):
    """Puts the cover kept for each such game's title on it (nothing is asked online). Returns how many it gave one."""
    cache, overrides, n = load("steam-match.json", {}), load("overrides.json", {}), 0
    for g in games:
        rec = cache.get(copy_key(g["title"])) if steam_art_wanted(g) else None
        if isinstance(rec, dict) and rec.get("cover") and not (overrides.get(g["id"]) or {}).get("cover"):  # (a cover picked by hand stays)
            g["cover"], n = rec["cover"], n + 1
    return n


def steam_cover_pass():
    """The background pass after a scan: looks up the games still without a cover that Steam hasn't been asked about (or a
    none from over 14 days ago), one search every STEAM_GAP seconds, and puts what it finds on them (the page reloads its
    library when it sees a new scan time, at most every 15 seconds and when this ends). Never while online lookups are off or
    the setup guide is open; stops at the first answer that isn't Steam's (no connection, a break it asked for), keeping
    nothing for that game."""
    if not STEAM_MATCH_LOCK.acquire(blocking=False):  # one at a time: it re-reads the library until nothing is left to ask
        return
    gen, asked, shown, new = PROFILE["gen"], set(), time.time(), False
    try:
        while True:
            if not config()["onlineCovers"] or setup_pending() or gen != PROFILE["gen"]:
                return
            games = STATE["games"]
            new = apply_steam_covers(games) > 0 or new
            if new and time.time() - shown > 15:
                STATE["scanned"], shown, new = time.time(), time.time(), False
            cache = load("steam-match.json", {})
            g = next((g for g in games if steam_art_wanted(g) and copy_key(g["title"]) not in asked
                      and not steam_match_fresh(cache.get(copy_key(g["title"])))), None)
            if not g:
                return
            key = copy_key(g["title"])
            asked.add(key)
            try:
                appid = steam_match_search(g["title"])
                if appid:
                    time.sleep(STEAM_GAP)  # (the cover is asked of another Steam service: spaced too)
                cover = steam_match_cover(appid) if appid else ""
            except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError, ValueError, OSError):
                return
            if cover is None:
                return
            cache = load("steam-match.json", {})
            cache.pop(key, None)  # (a fresh answer goes last: the oldest are dropped first)
            cache[key] = {"id": appid, "cover": cover, "t": time.time()}
            store("steam-match.json", dict(list(cache.items())[-3000:]))
            time.sleep(STEAM_GAP)
    finally:
        try:
            if config()["onlineCovers"] and not setup_pending() and gen == PROFILE["gen"] and (apply_steam_covers(STATE["games"]) > 0 or new):
                STATE["scanned"] = time.time()
        finally:
            STEAM_MATCH_LOCK.release()


def clean_title(stem):
    return re.sub(r"\s+", " ", re.sub(r"[\(\[].*?[\)\]]", "", stem.replace("_", " "))).strip() or stem


# a console name tacked onto a ROM's file name ("Gran Turismo 7 PS5"); DS/3DS/Wii are left alone since real titles end in them
SYSTEM_TAGS = r"ps[1-5]|psx|psp|ps ?vita|playstation ?[1-5]?|switch|nsw|gba|gbc|n64|snes|game ?cube|ngc|wii ?u"


def zip_names(path):
    """Lower-case file names inside a .zip (read from its index, so instant even for huge archives); None if unreadable."""
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            return [os.path.basename(n).lower() for n in z.namelist()]
    except (OSError, ValueError, zipfile.BadZipFile):
        return None


def read_sfo(b):
    """PlayStation param.sfo (key/value table) -> dict."""
    import struct
    if b[:4] != b"\0PSF":
        return {}
    keys, data, n = struct.unpack_from("<III", b, 8)
    out = {}
    for i in range(n):
        ko, fmt, ln, _, do = struct.unpack_from("<HHIII", b, 0x14 + i * 16)
        key = b[keys + ko:b.index(b"\0", keys + ko)].decode("ascii", "replace")
        raw = b[data + do:data + do + ln]
        out[key] = struct.unpack("<I", raw[:4])[0] if fmt == 0x404 else raw.rstrip(b"\0").decode("utf-8", "replace")
    return out


PKG_CACHE = {}


def ps4_pkg(path):
    """A PS4 .pkg's own param.sfo: {"title", "id", "kind" (game/update/add-on), "ver"}; None for other files. Read from the
    package's entry table, so instant even for 50 GB packages."""
    import struct
    try:
        st = os.stat(path)
        key = (path, st.st_size, st.st_mtime)
        if key not in PKG_CACHE:
            with open(path, "rb") as f:
                h, info = f.read(0x20), None
                if h[:4] == b"\x7fCNT":
                    count, table = struct.unpack_from(">I", h, 0x10)[0], struct.unpack_from(">I", h, 0x18)[0]
                    f.seek(table)
                    t = f.read(min(count, 4096) * 32)
                    for i in range(len(t) // 32):
                        eid, _, _, _, off, size = struct.unpack_from(">IIIIII", t, i * 32)
                        if eid == 0x1000 and size < 1 << 20:  # param.sfo
                            f.seek(off)
                            sfo = read_sfo(f.read(size))
                            info = {"title": re.sub(r"[™®©\ufffd]", "", sfo.get("TITLE", "")).strip(), "id": sfo.get("TITLE_ID", ""),
                                    "content": sfo.get("CONTENT_ID", ""),
                                    "kind": {"gd": "game", "gp": "update", "ac": "add-on"}.get(sfo.get("CATEGORY", ""), "game"),
                                    "ver": sfo.get("APP_VER") or sfo.get("VERSION") or ""}
                            break
            PKG_CACHE[key] = info
        return PKG_CACHE[key]
    except (OSError, ValueError, IndexError):
        return None


def scene_title(stem):
    """'[SPSX]-Gran.Turismo.Sport-CUSA02168-EUR-...' -> 'Gran Turismo Sport'."""
    t = re.sub(r"^(\[[^\]]*\][-_ ]*)+", "", stem)
    t = re.split(r"[-_ ](?:CUSA|PPSA|PCJS|PLJS|PCAS|BLUS|BLES|NPUB|NPEB)\d{5}", t)[0]
    return re.sub(r"\s+", " ", t.replace(".", " ").replace("_", " ")).strip() or stem


def ps4_group(games, pkgs, lib):
    """One tile per PS4 game. Updates and add-ons fold into their game; a game installed as a folder hides its .pkg; and
    shadPS4, which only plays installed games, gets a clear message instead of a .pkg it can't open."""
    installed = {g["titleId"] for g in games if g.get("titleId")}
    by_id, out = {}, []
    for g in games:
        info = pkgs.get(g["id"])
        if info and info["id"]:
            by_id.setdefault(info["id"], []).append((g, info))
        else:
            out.append(g)
    for tid, items in by_id.items():
        if tid in installed:
            continue
        game = next(((g, i) for g, i in items if i["kind"] == "game"), None)
        g, info = game or next(((g, i) for g, i in items if i["kind"] == "update"), items[0])
        name = info["title"] if info["kind"] != "add-on" else scene_title(os.path.splitext(os.path.basename(g["launch"].get("rom") or g.get("_file", "")))[0])
        g["title"], g["titleId"] = name or g["title"], tid
        extras = [i for _, i in items if i is not info]
        if not game:
            ver = f" (v{info['ver'].lstrip('0')})" if info['ver'] and info['kind'] == 'update' else ""  # (worded when the library is read)
            g["launch"] = {"type": "none", "message": T("Only an update{version} for {title} is here. Add the game's own .pkg to play it.", version=ver, title=g['title'])
                           if info['kind'] == 'update' else T("Only an add-on for {title} is here. Add the game's own .pkg to play it.", title=g['title'])}
        elif g["launch"]["type"] == "emu" and re.search(r"shadps4", os.path.basename(g["launch"]["emu"]), re.I):
            g["launch"] = {"type": "none", "message": T("{title} is still a .pkg installer. shadPS4 plays installed games: install the .pkg and its update with shadPS4's launcher into a folder inside {folder}, and it shows up here ready to play.", title=g['title'], folder=lib['path'])
                           if any(i["kind"] == "update" for i in extras) else
                           T("{title} is still a .pkg installer. shadPS4 plays installed games: install the .pkg with shadPS4's launcher into a folder inside {folder}, and it shows up here ready to play.", title=g['title'], folder=lib['path'])}
        out.append(g)
    return out


def ps5_content_id(folder):
    try:
        with open(os.path.join(folder, "sce_sys", "param.json"), encoding="utf-8-sig") as f:
            return json.load(f).get("contentId", "")
    except (OSError, ValueError, AttributeError):
        return ""


def ps5_title(folder):
    """A PS5 dump's own name from sce_sys/param.json, for dumps whose folder is only an id like PPSA01317."""
    try:
        with open(os.path.join(folder, "sce_sys", "param.json"), encoding="utf-8-sig") as f:
            loc = json.load(f).get("localizedParameters") or {}
        names = loc.get(loc.get("defaultLanguage", "en-US")) or loc.get("en-US") or next((v for v in loc.values() if isinstance(v, dict)), {})
        return (names.get("titleName") or "").replace("™", "").replace("®", "").strip()
    except (OSError, ValueError, AttributeError):
        return ""


def rom_title(stem, system):
    """A ROM's display name: no region tags, no console name, and PlayStation package ids turned into the game's label."""
    m = re.fullmatch(r"[A-Z]{2}\d{4}-[A-Z]{4}\d{5}_\d\d-([A-Z0-9]+?)0*(?:-[A-Z0-9]+)?(?:_\d+)?", stem.strip(), re.I)
    if m:  # JP9001-PPSA01315_00-GRANTURISMO70000 -> Granturismo 7
        stem = re.sub(r"(?<=[A-Za-z])(?=\d)", " ", m.group(1).title())
    t = clean_title(stem)
    t = re.sub(r"^(.+?),? The(?= - |$)", r"The \1", t)  # No-Intro's "Legend of Zelda, The - ..." -> "The Legend of Zelda - ..."
    pat = next((p for p, name, *_ in SYSTEMS if name == system), None)
    for rx in (rf"^(?P<t>.+?)[\s\-–:]+(?P<tag>{SYSTEM_TAGS})$", rf"^(?P<tag>{SYSTEM_TAGS})[\s\-–:]+(?P<t>.+)$"):
        m = re.match(rx, t, re.I)
        if pat and m and re.search(pat, m["tag"], re.I):  # only the game's own console: "Pokemon Ruby GBA" in GBA/
            t = m["t"].strip(" -–:")
    return t or stem


# Folders a game's program sits in that say nothing about the game (007 First Light keeps its exe in Retail\, Hades II in Ship\)
GENERIC_DIRS = re.compile(r"bin(32|64)?|binaries|win(32|64|dows)?|(x(64|86)|amd64)([ _-]?(dx\d+|vk|vulkan))?|release|retail|final|gold|live|"
                          r"ship(ping)?|game|client|build(s)?|exe|app|program|data|pc|dx(9|11|12)|vulkan|windowsnoeditor|windowsclient|"
                          r"steam|gog|epic|current|latest|default|main|launcher|public|ptr|beta", re.I)
# Folders that hold many games: a game named after one of them is named after nothing
SHELF_DIRS = re.compile(r"games?|pc ?games|my games|pc ports|ports|common|steamapps|steamlibrary|program files( \(x86\))?|"
                        r"epic games|gog games|apps|software|downloads|desktop", re.I)


def exe_name_title(exe):
    """A game's name from its program's: "007FirstLight-Win64-Shipping.exe" -> "007 First Light"."""
    stem = os.path.splitext(os.path.basename(exe))[0]
    stem = re.sub(r"[-_ ](win(32|64)|x(64|86)|shipping|dx\d+|vk|steam|gog|epic|release|retail)\b.*$", "", stem, flags=re.I)
    stem = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z]{2})", " ", stem)  # FirstLight -> First Light
    return clean_title(stem.replace("-", " ").replace("_", " "))


def title_for_exe(exe):
    """Name a game after its folder, skipping generic ones (bin, Win64, Retail...). Unreal Engine games keep their
    program in <game>/<project>/Binaries/Win64, where the project folder is often a code name: the game's folder above
    it names it. A folder that's still no name (a drive, a folder of many games) gives way to the program's own name."""
    d, skipped = os.path.dirname(exe), []
    while GENERIC_DIRS.fullmatch(os.path.basename(d)) and os.path.dirname(d) != d:
        skipped.append(os.path.basename(d).lower())
        d = os.path.dirname(d)
    if "binaries" in skipped:  # Unreal Engine: d is the project folder; its parent is the game's own
        parent = os.path.dirname(d)
        if parent != d and os.path.dirname(parent) != parent and not SHELF_DIRS.fullmatch(os.path.basename(parent)):
            d = parent
    name = os.path.basename(d)
    if not name or os.path.dirname(d) == d or SHELF_DIRS.fullmatch(name) or GENERIC_DIRS.fullmatch(name):
        return exe_name_title(exe) or clean_title(name)
    return clean_title(name)


def exe_game(title, exe, group, cfg, folder=None):
    folder = folder or os.path.dirname(exe)
    gid_ = gid("pc", exe)
    img = find_image([folder, os.path.dirname(exe)], {"cover", "boxart", "folder", "poster", "library_600x900", title, os.path.basename(folder)})
    cover = local_art(gid_, img) if img else ""
    return {"id": gid_, "title": title, "group": group, "source": group, "installed": True, "minutes": 0, "lastPlayed": 0,
            "cover": cover, "launch": {"type": "exe", "exe": exe, "args": []}}


def folder_game(title, folder, group):
    """A folder that isn't a game (Apps, Movies...): Play opens it in File Explorer. Its own picture if it has one, never
    one looked up online by a name like "Apps"."""
    gid_ = gid("folder", folder)
    img = find_image([folder], {"cover", "folder", "poster", title})
    return {"id": gid_, "title": title, "group": group, "source": group, "installed": True, "minutes": 0, "lastPlayed": 0,
            "cover": local_art(gid_, img) if img else "", "isFolder": True, "launch": {"type": "uri", "uri": folder}}


# Switch games kept as folders, in the layouts Eglantine finds: <game>/exefs/main, or <game>/base/exefs/main with each update
# in <game>/updates/<version>/exefs/main. An update folder holds the whole updated game, so the newest one is what plays.
def switch_dump(folder):
    def exefs(d):
        main = os.path.join(d, "exefs", "main")
        return main if os.path.isfile(main) and os.path.isfile(main + ".npdm") else None
    for content in (folder, os.path.join(folder, "base")):
        try:
            versions = os.listdir(os.path.join(content, "updates"))
        except OSError:
            continue
        for v in sorted(versions, key=lambda v: int(v) if v.isdigit() else -1, reverse=True):
            main = exefs(os.path.join(content, "updates", v))
            if main:
                return main
    return exefs(folder) or exefs(os.path.join(folder, "base"))


def file_added(path):
    """When a game's file or folder arrived on this PC (its creation time on Windows), so new games can show first."""
    try:
        return int(os.path.getctime(path))
    except OSError:
        return 0


def npdm_title_id(path):
    """The program id in a main.npdm (its ACI0 section), written the way Eglantine shows it: 0400C3F00006E000."""
    try:
        with open(path, "rb") as f:
            b = f.read(1 << 16)
        off = struct.unpack_from("<I", b, 0x70)[0]
        return "%016X" % struct.unpack_from("<Q", b, off + 0x10)[0] if b[off:off + 4] == b"ACI0" else ""
    except (OSError, struct.error):
        return ""


# A game folder has no name inside it, so it's named after the folder. data/switch-titles.json can name one by its title id
# instead ({"0100...": "Full Title"}), for folders with shorthand names.
def switch_titles():
    try:
        return load("switch-titles.json", {})
    except ValueError:
        return {}


# ---------- shortcuts in a games folder (.lnk and .url): each one is a game ----------
LNK_CACHE = {}  # (path, modified) -> {"target", "args", "dir"}
LNK_SCRIPT = r"""
$paths = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{paths}')) | ConvertFrom-Json
$sh = New-Object -ComObject WScript.Shell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$out = @{}
foreach ($p in $paths) { try { $l = $sh.CreateShortcut($p); $out[$p] = @{ target = $l.TargetPath; args = $l.Arguments; dir = $l.WorkingDirectory } } catch {} }
$out | ConvertTo-Json -Compress
"""


def shortcut_targets(paths):
    """What Windows shortcuts (.lnk) point at: {path: {"target", "args", "dir"}}. Read through Windows' own shortcut
    object, all of a folder's at once, and kept until a shortcut changes."""
    def stamp(p):
        try:
            return os.path.getmtime(p)
        except OSError:  # gone since the folder was listed
            return None
    todo = [p for p in paths if stamp(p) is not None and (p, stamp(p)) not in LNK_CACHE]
    batches = []
    for p in todo:  # the paths travel on PowerShell's command line (32,767 characters at most): batched by length
        if not batches or len(json.dumps(batches[-1] + [p])) > 6000:
            batches.append([])
        batches[-1].append(p)
    for batch in batches:
        code = LNK_SCRIPT.replace("{paths}", base64.b64encode(json.dumps(batch).encode("utf-8")).decode())
        try:
            r = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(code.encode("utf-16-le")).decode()],
                               capture_output=True, timeout=60)
            found = json.loads(r.stdout.decode("utf-8", "replace").strip()) if r.returncode == 0 and r.stdout.strip() else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            found = None
        if isinstance(found, dict):  # a failed read is tried again at the next scan, not remembered as "nothing"
            for p in batch:
                LNK_CACHE[(p, stamp(p))] = found.get(p) or {}
    return {p: LNK_CACHE.get((p, stamp(p)), {}) for p in paths}


def command_args(text):
    """A shortcut's arguments split the way Windows splits a command line."""
    if not text.strip():
        return []
    import ctypes
    shell, k32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("kernel32")
    shell.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
    shell.CommandLineToArgvW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    n = ctypes.c_int()
    argv = shell.CommandLineToArgvW("x " + text, ctypes.byref(n))  # a program name first, so the arguments are parsed as arguments
    try:
        return [argv[i] for i in range(1, n.value)]
    finally:
        k32.LocalFree(argv)


def url_of(path):
    """The address in an internet shortcut (.url)."""
    try:
        m = re.search(r"^\s*URL\s*=\s*(\S.*?)\s*$", read(path, 16384), re.M | re.I)
    except OSError:
        return ""
    return m.group(1) if m else ""


def shortcut_games(folder, group, cfg):
    """The shortcuts directly in a games folder, as games. One to a game's program starts that program (so it's followed
    while it runs); a Steam shortcut is that Steam game; anything else opens the way double-clicking it would."""
    files = sorted(f for f in os.listdir(folder) if f.lower().endswith((".lnk", ".url")) and os.path.isfile(os.path.join(folder, f)))
    links = shortcut_targets([os.path.join(folder, f) for f in files if f.lower().endswith(".lnk")])
    games, windows = [], os.path.normcase(os.environ.get("SystemRoot") or r"C:\Windows") + os.sep
    for f in files:
        path, title = os.path.join(folder, f), clean_title(os.path.splitext(f)[0])
        link = links.get(path) or {}
        target = url_of(path) if f.lower().endswith(".url") else link.get("target") or ""
        steam = (re.match(r"steam://(?:rungameid|run)/(\d+)", target, re.I)
                 or os.path.basename(target).lower() == "steam.exe" and re.search(r"(?:^|\s)-applaunch\s+(\d+)", link.get("args") or ""))
        if steam and int(steam.group(1)) < 2 ** 32:  # (a bigger number is a non-Steam game Steam made a shortcut for)
            g = steam_game(steam.group(1), title, True)
        elif target.lower().endswith(".exe") and os.path.isfile(target) and not os.path.normcase(target).startswith(windows):
            # (not Windows' own programs: their folder would make every program there count as this game)
            g = exe_game(title, target, group, cfg, os.path.dirname(target))
            g["id"] = gid("lnk", path)
            g["launch"]["args"] = command_args(link.get("args") or "")
            if link.get("dir") and os.path.isdir(link["dir"]):  # the shortcut's "Start in": some games need it
                g["launch"]["cwd"] = link["dir"]
            if g["launch"]["args"]:  # an emulator or launcher given a game: its folder says nothing about which game is running
                g["launch"]["noFolder"] = True
        elif target or f.lower().endswith(".lnk"):  # (one with no file target, like a Microsoft Store or Game Pass game's: opened as it is)
            folder_of = os.path.dirname(target) if os.path.isfile(target) and not os.path.normcase(target).startswith(windows) else None
            img = find_image([folder_of], {"cover", "boxart", "poster", title}) if folder_of else None
            g_id = gid("lnk", path)
            g = {"id": g_id, "title": title, "group": group, "source": group, "installed": True, "minutes": 0, "lastPlayed": 0,
                 "cover": local_art(g_id, img) if img else "",
                 "launch": {"type": "uri", "uri": path}}
            if folder_of and len(folder_of) > 12:  # never a whole drive or Windows itself
                g["folder"] = folder_of
        else:
            continue
        g["shortcut"] = path
        games.append(g)
    return games


def scan_library(lib, cfg):
    path, kind = lib["path"], lib["type"]
    if kind == "game":
        if not os.path.isfile(path):
            return []
        title = lib.get("title") or ""
        if not title or GENERIC_DIRS.fullmatch(title) or SHELF_DIRS.fullmatch(title):  # a name kept from before folders like Retail were skipped
            title = title_for_exe(path)
        g = exe_game(title, path, lib["name"], cfg)
        g["port"] = True  # added from its program: it can update from its GitHub project (its quick menu)
        if lib.get("args"):
            g["launch"]["args"] = list(lib["args"])
        if lib.get("system"):  # an emulator set up for one game (PlayStation Home in its own RPCS3): listed with that console
            g.update({"id": gid("rom", " ".join([path, *(lib.get("args") or [])])), "source": "Emulators", "system": lib["system"], "group": lib["system"]})
        return [g]
    if kind == "link":  # a launcher link from a shortcut (Steam, Epic...): one game, started the way the launcher's own shortcut starts it
        if not launcher_uri_ok(path):  # (checked again here: a restored backup can't plant anything else to open)
            return []
        steam = re.fullmatch(r"steam://(?:rungameid|run)/(\d+)", path, re.I)
        if steam:
            return [steam_game(steam.group(1), lib.get("title") or path, True)]
        gid_ = gid("link", path)
        return [{"id": gid_, "title": lib.get("title") or path, "group": lib["name"], "source": lib["name"], "installed": True, "minutes": 0, "lastPlayed": 0,
                 "cover": "", "launch": {"type": "uri", "uri": path}}]
    if kind == "folder":  # a folder of anything, added as one tile: Play opens it
        if not os.path.isdir(path):
            return []
        return [folder_game(lib.get("title") or os.path.basename(path.rstrip("\\/")) or path, path, lib["name"])]
    if not os.path.isdir(path):
        raise FileNotFoundError(f"{path} isn't available")
    if kind == "pc":
        games = []
        for sub in sorted(os.listdir(path)):
            full = os.path.join(path, sub)
            if os.path.isdir(full) and SHELF_DIRS.fullmatch(sub):  # "Apps", "Software": a folder of things, not a game
                games.append(folder_game(sub, full, lib["name"]))
                continue
            exe = os.path.isdir(full) and best_exe(full)
            if exe:
                games.append(exe_game(clean_title(sub), exe, lib["name"], cfg, full))
        # and the shortcuts in it: a folder of shortcuts is a common way to keep games together
        games += shortcut_games(path, lib["name"], cfg)
        return games
    # ROM folder
    known = (system_info(lib.get("system") or lib["name"]) or {}).get("exts") or []  # types added since the library was saved
    order = [e for e in dict.fromkeys((lib.get("exts") or []) + known) if e not in ARCHIVES]  # the console's own types, best first
    exts = set(order) | set(ARCHIVES) if lib.get("exts") else set()     # (arcade games are only archives)
    by_name = {e for e in exts if not e.startswith(".")}   # whole file names, e.g. eboot.bin for folder games
    max_depth = 4 if by_name else 2                          # PS3 keeps EBOOT.BIN in Game/PS3_GAME/USRDIR/
    files, dumps = [], {}
    if lib["name"] in FOLDER_GAMES:  # DOS / ScummVM: each folder is a game
        for sub in sorted(os.listdir(path)):
            full = os.path.join(path, sub)
            if not os.path.isdir(full) or sub.lower() in ("bios", "media", "covers", "boxart", "images", "saves"):
                continue
            main = full if lib["name"] == "ScummVM" else best_exe(full, (".exe", ".com", ".bat"))
            if main:
                files.append(main)
                dumps[main] = full
    for dirpath, dirs, names in [] if lib["name"] in FOLDER_GAMES else os.walk(path):
        dirs[:] = [d for d in dirs if d.lower() not in ("media", "covers", "boxart", "images", "screenshots", "saves", "states")
                   and not (dirpath == path and d.lower() == "bios")]  # the console's BIOS folder (Settings > Systems) holds no games
        main = lib["name"] in ("Switch", "Switch 2") and switch_dump(dirpath)
        if main:  # a game kept as a folder: one game, and nothing further inside to look through
            files.append(main)
            dumps[main] = dirpath
            dirs[:] = []
            continue
        if dirpath.count(os.sep) - path.rstrip("\\/").count(os.sep) >= max_depth:
            dirs[:] = []
        covered = set()  # discs a playlist (.m3u) in this folder lists: the playlist stands for them
        for n in names:
            if n.lower().endswith(".m3u"):
                try:
                    with open(os.path.join(dirpath, n), encoding="utf-8", errors="replace") as fh:
                        covered |= {os.path.basename(x.strip().replace("\\", "/")).lower() for x in fh.read(65536).splitlines()
                                    if x.strip() and not x.startswith("#")}
                except OSError:
                    pass
        for n in names:
            ext = os.path.splitext(n)[1].lower()
            if re.match(r"\[?bios\b", n, re.I):  # console BIOS/firmware dumps kept beside the games aren't games
                continue
            if n.lower() in by_name or ((ext in exts) if exts else (ext not in NOT_ROM and not n.startswith("."))):
                # skip discs that a playlist (.m3u) or .cue already covers
                if n.lower() in covered and ".m3u" in exts:
                    continue
                files.append(os.path.join(dirpath, n))
    games, pkgs, tids, cids = [], {}, {}, {}
    names = {os.path.basename(f).lower() for f in files}
    SCAN_PROG["total"] += len(files)
    for f in sorted(files):
        scan_step()
        stem = os.path.splitext(os.path.basename(f))[0]
        disc = re.search(r"\(disc ?(\d+)\)", os.path.basename(f), re.I)
        if disc and int(disc.group(1)) > 1 and re.sub(r"\(disc ?\d+\)", "(Disc 1)", os.path.basename(f), flags=re.I).lower() in names:
            continue  # later discs are changed from the emulator's own menu
        if f in dumps and lib["name"] in FOLDER_GAMES:
            stem = os.path.basename(dumps[f])
        elif f in dumps:  # Switch game folder
            stem = switch_titles().get(npdm_title_id(f + ".npdm")) or re.sub(r"\s+(rom|dump)$", "", os.path.basename(dumps[f]), flags=re.I)
        elif lib["name"] in ("Switch", "Switch 2") and re.search(r"\[[0-9a-f]{16}\]", stem, re.I):  # "Game [0100...].nup"
            tid = re.search(r"\[([0-9a-f]{16})\]", stem, re.I).group(1).upper()
            if int(tid, 16) & 0xFFF:
                continue  # an update (…800) or add-on content for a game, not a game: the game's own id ends in 000
            stem = switch_titles().get(tid) or stem
        elif os.path.basename(f).lower() in by_name:  # folder game: name it after its folder, not "EBOOT"
            d = os.path.dirname(f)
            while os.path.basename(d).lower() in ("usrdir", "ps3_game", "sce_sys", "app", "eboot", "uroot") and os.path.dirname(d) != d:  # uroot: PkgTool's PFS root
                d = os.path.dirname(d)
            if re.search(r"-(update|patch)$", os.path.basename(d), re.I):
                continue  # shadPS4 keeps a game's patch beside it as "<game>-UPDATE"
            sfo = {}
            try:
                with open(os.path.join(d, "sce_sys", "param.sfo"), "rb") as fh:
                    sfo = read_sfo(fh.read(1 << 20))
            except OSError:
                pass
            stem = ps5_title(d) or re.sub(r"\s+", " ", re.sub(r"[™®©]", " ", sfo.get("TITLE", ""))).strip() or os.path.basename(d)  # "Gran Turismo®SPORT"
            if sfo.get("TITLE_ID"):
                tids[f] = sfo["TITLE_ID"]
            content = sfo.get("CONTENT_ID") or ps5_content_id(d)
            if content:
                cids[f] = content
        gid_ = gid("rom", dumps.get(f, f))  # a game folder keeps its id, and so its playtime and art, when a newer update arrives
        d = dumps.get(f) or os.path.dirname(f)
        img = find_image([d, os.path.join(d, "covers"), os.path.join(d, "boxart"), os.path.join(d, "media", "covers"), os.path.join(d, "images")], {stem})
        cover, fallback = (local_art(gid_, img) if img else ""), ""
        if not cover and cfg["onlineCovers"] and lib.get("thumbs"):
            # libretro box art only matches No-Intro file names, so it's used after SteamGridDB (see scan)
            safe = re.sub(r'[&*/:`<>?\\|"]', "_", stem)
            fallback = f"https://thumbnails.libretro.com/{urllib.parse.quote(lib['thumbs'])}/Named_Boxarts/{urllib.parse.quote(safe)}.png"
        launch = ({"type": "emu", "emu": lib["emulator"], "args": lib.get("args") or ["{rom}"], "rom": f, "exts": order, "romdir": path} if lib.get("emulator")
                  else {"type": "none", "system": lib["name"], "message": f"Choose an emulator for {lib['name']} in Settings › Systems"})
        if by_name and f.lower().endswith(".zip"):  # PS3/4/5 archive: is there a game the emulator can load inside?
            inner = zip_names(f)  # (not "names": the disc check above still needs the folder's)
            if inner is not None and not any(n == e or n.endswith(e) for n in inner for e in order):
                launch = {"type": "none", "message": (T("There's no playable game in this archive. {system} needs a game dump: a folder with eboot.bin or a .zar file", system=lib['name'])
                                                      if '.zar' in order else T("There's no playable game in this archive. {system} needs a game dump: a folder with eboot.bin", system=lib['name']))
                          + (". " + T("Encrypted .pkg install files can’t be played") if any(n.endswith('.pkg') for n in inner) else "") + "."}
        info = ps4_pkg(f) if f.lower().endswith(".pkg") else None
        if info:
            pkgs[gid_] = info
            if info["kind"] != "add-on" and info.get("content"):
                cids[f] = info["content"]
        if info and info["kind"] != "add-on":
            stem = info["title"] or scene_title(stem)
        games.append({"id": gid_, "title": rom_title(stem, lib["name"]), "group": lib["name"], "source": "Emulators", "system": lib["name"],
                      "installed": True, "minutes": 0, "lastPlayed": 0, "added": file_added(dumps.get(f) or f), "cover": cover,
                      "fallbackCover": fallback, "launch": launch,
                      **({"titleId": tids[f]} if f in tids else {}), **({"contentId": cids[f]} if f in cids else {}),
                      **({"_file": f} if info else {})})
    games = ps4_group(games, pkgs, lib) if pkgs else games
    for g in games:
        g.pop("_file", None)
    return games


# ---------------------------------------------------------------- SteamGridDB (artwork)
SGDB = "https://www.steamgriddb.com/api/v2"
SGDB_KEY_PAGE = "https://www.steamgriddb.com/profile/preferences/api"
GRID_DIMS = "600x900,342x482,660x930"  # tall covers only
SGDB_RETRY = 3 * 86400  # a game SteamGridDB had no cover for is looked up again after this long
SGDB_UNREACHABLE = N("Couldn't reach SteamGridDB. Check your internet connection and try again.")
ART_DIR = os.path.join(DATA, "art")


def sgdb(path, key, **params):
    url = SGDB + path + ("?" + urllib.parse.urlencode(params) if params else "")
    try:
        r = http_json(url, headers={"Authorization": f"Bearer {key}"})
    except NET_ERRORS as e:
        note_account("sgdb", e, key)
        raise
    note_account("sgdb", None, key)
    if r.get("success") is False:
        raise ValueError(T("SteamGridDB: {errors}", errors="; ".join(r.get("errors") or [T("request failed")])))
    return r.get("data")


def sgdb_search(key, term, limit=6):
    hits = sgdb("/search/autocomplete/" + urllib.parse.quote(term, safe=""), key) or []
    return [{"id": h["id"], "name": h["name"], "year": time.gmtime(h["release_date"]).tm_year if h.get("release_date") else None}
            for h in hits[:limit]]


def art_search(key, g, query):
    """SteamGridDB's games for the art picker, the likeliest first, and the words a hit needs to count as this game.
    The search is also tried without a console name typed after it ("... Switch 2": SteamGridDB's names don't have
    one) and as the game's own title, and hits with every word come first, so a longer title isn't pushed out by a
    shorter one it starts with ("Nintendo Switch Sports" for "Nintendo Switch Sports Resort")."""
    wanted = query or g["title"]
    bare = wanted
    for name in sorted({g.get("system") or "", g.get("group") or "", *platform_words(g.get("system"))} - {""}, key=len, reverse=True):
        bare = re.sub(rf"[\s:,-]+{re.escape(name)}\s*$", "", bare, flags=re.I).strip() or bare
    words = title_words(bare)
    found, seen = [], set()
    for term in dict.fromkeys([wanted, bare, g["title"]]):
        for h in sgdb_search(key, term, 10):
            if h["id"] not in seen:
                seen.add(h["id"])
                found.append(h)
        if any(words <= title_words(h["name"]) for h in found):
            break  # the game is among them: no need to ask again
    found.sort(key=lambda h: not words <= title_words(h["name"]))  # (a stable sort: SteamGridDB's order within each)
    return found, words


def sgdb_game_for(key, game):
    if game.get("appid"):
        try:
            d = sgdb(f"/games/steam/{game['appid']}", key)
            return {"id": d["id"], "name": d["name"], "year": None}
        except (urllib.error.HTTPError, KeyError, TypeError, ValueError):
            pass
    known = known_game_info(game) if game.get("source") == "Emulators" else {}
    if known.get("sgdbId"):
        return {"id": known["sgdbId"], "name": known["title"], "year": int(known["released"])}
    # The top search hit can be another game ("Nintendo Switch Sports" for "Nintendo Switch Sports Resort"), whose art would
    # then show this game as that one: only a hit with every word of the title counts.
    name = metadata_title(game["title"])  # "... Switch 2 Edition" is the game's own art
    words = title_words(name)
    return next((h for h in sgdb_search(key, name) if words <= title_words(h["name"])), None)


ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}


def title_words(title):
    """A title's words for telling games apart: accents, apostrophes and little words dropped, numerals as digits, and a
    plural's s (a file named "Super Mario Bros Wonders" is Super Mario Bros. Wonder), so "The Legend of Zelda - Majora's
    Mask" and "Legend of Zelda: Majoras Mask" have the same words."""
    import unicodedata
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower().replace("'", "")
    return {singular(ROMAN.get(w, w)) for w in re.findall(r"[a-z0-9]+", plain)} - {"the", "a", "an", "of", "and"}


def singular(word):
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")) else word


def sgdb_grids(key, sgdb_id, kind="cover"):
    """Tall covers, or wide hero images for the details screen background. Covers and backgrounds come animated too
    (animated WebP or PNG): those first, marked, and never ones flagged as flashing (epilepsy)."""
    if kind == "logo":
        data = [(d, False) for d in (sgdb(f"/logos/game/{sgdb_id}", key, types="static", nsfw="false") or [])]
    else:
        path, extra = (f"/heroes/game/{sgdb_id}", {}) if kind == "hero" else (f"/grids/game/{sgdb_id}", {"dimensions": GRID_DIMS})
        data = []
        for animated in (True, False):
            try:
                found = sgdb(path, key, types="animated" if animated else "static", nsfw="false",
                             **({"epilepsy": "false"} if animated else {}), **extra) or []
            except (urllib.error.HTTPError, ValueError):  # no animated art for this game: the still ones still show
                if not animated:
                    raise
                found = []
            data += [(d, animated) for d in found if not (animated and d.get("epilepsy"))][:30 if animated else 60]
    return [{"thumb": d.get("thumb") or d["url"], "url": d["url"], "author": (d.get("author") or {}).get("name"), "animated": animated}
            for d, animated in data[:80]]


def safe_name(game_id):
    return re.sub(r"[^A-Za-z0-9_-]", "_", game_id)


def set_art(game_id, url, kind="cover"):
    host = urllib.parse.urlparse(url).hostname or ""
    if urllib.parse.urlparse(url).scheme != "https" or not (host == "steamgriddb.com" or host.endswith(".steamgriddb.com")
                                                             or host == "thumbnails.libretro.com"):
        raise ValueError(T("Artwork must come from SteamGridDB or libretro"))
    limit = 60 * 1024 * 1024  # animated covers and backgrounds run to tens of megabytes
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
            data = r.read(limit + 1)
            ctype = (r.headers.get("Content-Type") or "").split(";")[0]
    except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as e:
        raise ValueError(T("That artwork couldn't be downloaded. Check your internet connection and try again.")) from e
    if len(data) > limit or not ctype.startswith("image/"):
        raise ValueError(T("That artwork couldn't be downloaded"))
    os.makedirs(ART_DIR, exist_ok=True)
    stem = (PROFILE["id"] and PROFILE["id"] + "-") + safe_name(game_id) + ("-" + kind if kind in ("hero", "logo") else "")  # (each profile's apart)
    for old in glob.glob(os.path.join(ART_DIR, stem + ".*")) + glob.glob(os.path.join(ART_DIR, stem + "-still.*")):
        os.remove(old)
    name = stem + {"image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}.get(ctype, ".jpg")
    with open(os.path.join(ART_DIR, name), "wb") as f:
        f.write(data)
    with OVERRIDES_LOCK:  # (one change at a time: two at once would lose one)
        overrides = load("overrides.json", {})
        o = overrides.setdefault(game_id, {})
        o[kind if kind in ("hero", "logo") else "cover"] = name
        if kind not in ("hero", "logo"):
            still = still_frame(os.path.join(ART_DIR, name))
            if still:
                o["coverStill"] = os.path.basename(still)
            else:
                o.pop("coverStill", None)
        store("overrides.json", overrides)
    DETAILS.pop(game_id, None)
    HEROES.pop(game_id, None)


def still_frame(path):
    """An animated cover's first frame, saved beside it: the row shows that and plays the animation only on the selected
    cover, so a row of animated covers doesn't keep a handheld busy. None for a still image."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            if not getattr(im, "is_animated", False):
                return None
            im.seek(0)
            out = os.path.splitext(path)[0] + "-still.png"
            im.convert("RGBA").save(out)
            return out
    except Exception:
        return None


def reset_art(game_id, kind="cover"):
    with OVERRIDES_LOCK:  # (one change at a time: two at once would lose one)
        overrides = load("overrides.json", {})
        o = overrides.get(game_id, {})
        name = o.pop(kind if kind in ("hero", "logo") else "cover", None)
        for old in [name, o.pop("coverStill", None) if kind not in ("hero", "logo") else None]:
            if not old:
                continue
            try:
                os.remove(os.path.join(ART_DIR, old))
            except OSError:
                pass
        if not o:
            overrides.pop(game_id, None)
        store("overrides.json", overrides)
    DETAILS.pop(game_id, None)
    HEROES.pop(game_id, None)


def sgdb_fill_missing(key, games):
    """Give games without any cover the top SteamGridDB grid (cached by title; a few new lookups per scan). A title it had
    nothing for is asked about again after a few days: a new game often has no art for its first weeks."""
    cache, changed, lookups = load("sgdb-cache.json", {}), False, 0
    misses = load("sgdb-misses.json", {})  # title -> when SteamGridDB last had nothing for it (a miss from before this was kept: 0)
    reachable = True
    for g in games:
        if g["cover"] or g.get("isFolder"):  # (a folder tile named "Movies" isn't a game called Movies)
            continue
        k = norm(g["title"])
        if reachable and lookups < 40 and (k not in cache or not cache[k] and time.time() - misses.get(k, 0) > SGDB_RETRY):
            scan_step()
            lookups += 1
            try:
                hit = sgdb_game_for(key, g)
                grids = sgdb_grids(key, hit["id"]) if hit else []
                cache[k] = grids[0]["url"] if grids else ""
                if grids:
                    misses.pop(k, None)
                else:
                    misses[k] = time.time()
                changed = True
            except (urllib.error.URLError, ValueError, KeyError, TimeoutError) as e:
                # no internet or SteamGridDB is down: no more lookups (they'd only wait out their timeouts too; the next
                # scan tries again), but the covers already found still go on their games
                reachable = not offline(e)
        g["cover"] = cache.get(k, "")
    if changed:
        store("sgdb-cache.json", cache)
        store("sgdb-misses.json", misses)


# ---------------------------------------------------------------- local copies of online artwork
# Covers, backgrounds and logos found online (SteamGridDB, Epic, libretro, Steam) are saved once in data/art/remote, so a
# game keeps its art with no connection and the page doesn't fetch the same picture again at every start. Saving happens
# on a couple of background threads, never inside a scan or a request: until a copy exists the page is handed the online
# address as before. A copy's name comes from a hash of its address, so it never changes once written.
REMOTE_ART_DIR = os.path.join(ART_DIR, "remote")
REMOTE_ART_MAX = 15 * 1024 * 1024
REMOTE_ART_TILE = 720      # a cover's tile-sized copy: its longest side
REMOTE_ART_WORKERS = 2
REMOTE_ART_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")
REMOTE_ART_EXT = ("jpg", "jpeg", "png", "webp", "gif")
REMOTE_ART = {}            # file name without extension -> (path, mtime) of the copies that exist
REMOTE_TODO, REMOTE_QUEUED, REMOTE_TRIES = [], set(), {}
REMOTE_LOCK, REMOTE_WORKERS, REMOTE_LOADED = threading.Lock(), [0], [False]
REMOTE_FAILS = [0]         # downloads in a row that couldn't reach their site: one is a slow picture, two is no internet
REMOTE_STAT = {"done": 0, "total": 0}  # pictures queued and fetched since the queue was last empty (the status line's "120 / 340")
REMOTE_USED = {"days": None, "saved": 0.0, "dirty": False}  # copy -> the day it was last handed to the page (art-used.json)
REMOTE_ART_KEEP_DAYS = 90


def remote_art_host_ok(url):
    """https, and only the sites this helper already takes artwork from (SteamGridDB, libretro's thumbnails, Steam's image
    servers, Epic's image servers): a copy is never made of an address from anywhere else."""
    try:
        u = urllib.parse.urlparse(url)
        host = (u.hostname or "").lower()
        plain = u.scheme == "https" and u.port in (None, 443) and not u.username and not u.password
    except ValueError:
        return False
    return plain and (host in ("steamgriddb.com", "thumbnails.libretro.com", "cdn.cloudflare.steamstatic.com", "shared.steamstatic.com")
                      or host.endswith(".steamgriddb.com") or bool(re.fullmatch(r"cdn\d*\.(?:epicgames|unrealengine)\.com", host)))


class ArtRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is only followed to another allowed artwork address (a ValueError, not a URLError: that isn't "offline")."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not remote_art_host_ok(newurl):
            raise ValueError("redirected away from the artwork sites")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def remote_art_key(url):
    return "web-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]


def remote_art_index():
    """The copies on disk, read once; copies saved later are added as they're written."""
    with REMOTE_LOCK:
        if not REMOTE_LOADED[0]:
            REMOTE_LOADED[0] = True
            try:
                names = os.listdir(REMOTE_ART_DIR)
            except OSError:
                names = []
            for n in names:  # (a ".part" file is a download that was cut off: it has no allowed extension)
                stem, ext = os.path.splitext(n)
                if ext[1:] in REMOTE_ART_EXT and re.fullmatch(r"web-[0-9a-f]{32}(-t)?", stem):
                    try:
                        REMOTE_ART[stem] = (os.path.join(REMOTE_ART_DIR, n), int(os.path.getmtime(os.path.join(REMOTE_ART_DIR, n))))
                    except OSError:
                        pass
    return REMOTE_ART


def remote_art_used(key):
    """Notes that a copy was handed to the page today (written at most once a minute), so prune_remote_art can tell
    which copies nothing asks for any more."""
    today = int(time.time() // 86400)
    with REMOTE_LOCK:
        if REMOTE_USED["days"] is None:
            kept = load("art-used.json", {})
            REMOTE_USED["days"] = kept if isinstance(kept, dict) else {}
        days = REMOTE_USED["days"]
        if days.get(key) != today:
            days[key] = today
            REMOTE_USED["dirty"] = True
        save = REMOTE_USED["dirty"] and time.time() - REMOTE_USED["saved"] > 60
        if save:
            REMOTE_USED["saved"], REMOTE_USED["dirty"] = time.time(), False
            days = dict(days)
    if save:
        store("art-used.json", days)


def prune_remote_art():
    """The copies nothing has asked for in 90 days go: artwork that was changed, games that left the library. One that is
    asked for again is simply fetched again. Returns how many files went."""
    index = remote_art_index()
    with REMOTE_LOCK:
        files = list(index.items())
        if REMOTE_USED["days"] is None:
            kept = load("art-used.json", {})
            REMOTE_USED["days"] = kept if isinstance(kept, dict) else {}
        days = dict(REMOTE_USED["days"])
    today, gone = int(time.time() // 86400), 0
    for stem, (path, mtime) in files:
        base = stem[:-2] if stem.endswith("-t") else stem
        last = days.get(base)
        last = max(last if isinstance(last, int) else 0, mtime // 86400)  # never noted: counted from the day it was saved
        if today - last <= REMOTE_ART_KEEP_DAYS:
            continue
        try:
            os.remove(path)
        except OSError:
            continue
        gone += 1
        with REMOTE_LOCK:
            REMOTE_ART.pop(stem, None)
    with REMOTE_LOCK:
        have = {s[:-2] if s.endswith("-t") else s for s in REMOTE_ART}
        REMOTE_USED["days"] = {k: v for k, v in REMOTE_USED["days"].items() if k in have}
        days = dict(REMOTE_USED["days"])
    store("art-used.json", days)
    return gone


def remote_art_file(key):
    """The file behind /api/art/web-..., or None."""
    hit = remote_art_index().get(key)
    return hit[0] if hit else None


def image_ext(data):
    """The extension for what the bytes really are (from the allowed list), or None: the file's name never comes from the server."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:4] == b"GIF8":
        return "gif"
    return None


def make_art_tile(src, dest):
    """A tile-sized JPEG of a still cover (longest side REMOTE_ART_TILE), written only if it's clearly smaller. Needs Pillow;
    without it, or for an animated or see-through picture, there's simply no tile and the full picture is used."""
    try:
        from PIL import Image
        with Image.open(src) as im:
            if getattr(im, "is_animated", False) or "A" in im.getbands() or "transparency" in im.info:
                return False
            im = im.convert("RGB")
            if max(im.size) <= REMOTE_ART_TILE and src.lower().endswith(".jpg"):
                return False
            im.thumbnail((REMOTE_ART_TILE, REMOTE_ART_TILE), Image.LANCZOS)
            im.save(dest + ".part", "JPEG", quality=88, optimize=True)
        if os.path.getsize(dest + ".part") >= os.path.getsize(src) * 0.9:
            os.remove(dest + ".part")
            return False
        os.replace(dest + ".part", dest)
        return True
    except Exception:
        try:
            os.remove(dest + ".part")
        except OSError:
            pass
        return False


def save_remote_art(url, kind):
    """Download one allowed address into data/art/remote: at most 15 MB, an image type, written under a temporary name and
    renamed so a half-written file is never served. Raises if anything is wrong."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.build_opener(ArtRedirect).open(req, timeout=20) as r:
        if (r.headers.get("Content-Type") or "").split(";")[0].strip().lower() not in REMOTE_ART_TYPES:
            raise ValueError("not an image")
        data = r.read(REMOTE_ART_MAX + 1)
    ext = image_ext(data)
    if len(data) > REMOTE_ART_MAX or not ext:
        raise ValueError("too big or not an image")
    key = remote_art_key(url)
    os.makedirs(REMOTE_ART_DIR, exist_ok=True)
    path = os.path.join(REMOTE_ART_DIR, f"{key}.{ext}")
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)
    found = {key: (path, int(os.path.getmtime(path)))}
    tile = os.path.join(REMOTE_ART_DIR, key + "-t.jpg")
    if kind == "cover" and make_art_tile(path, tile):
        found[key + "-t"] = (tile, int(os.path.getmtime(tile)))
    remote_art_index()
    REMOTE_ART.update(found)  # (the copies count once both files are in place)


def remote_art_worker():
    while True:
        with REMOTE_LOCK:
            if not REMOTE_TODO:
                REMOTE_WORKERS[0] -= 1
                return
            url, kind = REMOTE_TODO.pop(0)
            REMOTE_TRIES[url] = REMOTE_TRIES.get(url, 0) + 1
        try:
            save_remote_art(url, kind)
            REMOTE_FAILS[0] = 0
        except Exception as e:
            if offline(e) or isinstance(e, (ConnectionError, TimeoutError, http.client.HTTPException)):
                REMOTE_FAILS[0] += 1
                if REMOTE_FAILS[0] >= 2:  # (one alone is a slow picture or a site having a moment: the others carry on)
                    NET_DOWN[0] = time.time()  # no internet: the rest wait for the next time the page asks, not a timeout each
                    with REMOTE_LOCK:
                        REMOTE_QUEUED.difference_update(u for u, _ in REMOTE_TODO)
                        REMOTE_STAT["total"] -= len(REMOTE_TODO)
                        REMOTE_TODO.clear()
        finally:
            with REMOTE_LOCK:
                REMOTE_QUEUED.discard(url)
                REMOTE_STAT["done"] += 1
                if not REMOTE_QUEUED:
                    REMOTE_STAT.update(done=0, total=0)


def queue_remote_art(url, kind):
    """Ask for a copy, unless it's already queued, failed twice this run (one try and one retry), or the net is down."""
    if time.time() - NET_DOWN[0] < 60:
        return
    with REMOTE_LOCK:
        if url in REMOTE_QUEUED or REMOTE_TRIES.get(url, 0) >= 2:
            return
        REMOTE_QUEUED.add(url)
        REMOTE_TODO.append((url, kind))
        REMOTE_STAT["total"] += 1
        if REMOTE_WORKERS[0] < REMOTE_ART_WORKERS:
            REMOTE_WORKERS[0] += 1
            threading.Thread(target=remote_art_worker, daemon=True).start()


def web_art(url, cfg, kind="cover"):
    """What to hand the page for an online picture: our own copy's address once it's saved (a cover's tile-sized one), else
    the online address, and a copy is started if online lookups are on and the address is one we may fetch from."""
    if not isinstance(url, str) or not url.startswith("https://"):
        return url
    have, key = remote_art_index(), remote_art_key(url)
    hit = (have.get(key + "-t") if kind == "cover" else None) or have.get(key)
    if hit:
        remote_art_used(key)
        return f"/api/art/{os.path.splitext(os.path.basename(hit[0]))[0]}?v={hit[1]}"
    # (no copies are fetched before the setup guide is finished: its privacy step says so)
    if cfg.get("onlineCovers") and (cfg.get("profile") or {}).get("setupDone") and remote_art_host_ok(url):
        queue_remote_art(url, kind)
    return url


# ---------------------------------------------------------------- game details (news, store info, hero art)
DETAILS = {}      # game id -> (time, details); news refreshes after 30 minutes
DETAIL_ART = {}   # local hero/logo files, kept across rescans


def steam_appid_for(game):
    """The game's Steam app id, or for non-Steam games a Steam store match by exact name (cached)."""
    if game.get("appid"):
        return game["appid"]
    kept = load("steam-match.json", {}).get(copy_key(game["title"]))  # the match the artwork pass found: one game, one app id
    if isinstance(kept, dict) and kept.get("id"):
        return kept["id"]
    cache, key = load("appid-cache.json", {}), norm(game["title"])
    if key not in cache:
        try:
            items = http_json("https://store.steampowered.com/api/storesearch/?" + urllib.parse.urlencode({"term": game["title"], "l": "english", "cc": "US"}), timeout=6).get("items", [])
        except (urllib.error.URLError, ValueError, TimeoutError):
            return None
        hit = next((i for i in items if norm(i["name"]) == key), None)
        cache[key] = str(hit["id"]) if hit else ""
        store("appid-cache.json", cache)
    return cache[key] or None


def tidy(t):
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([:;,.!?])", r"\1", t)          # tags removed next to punctuation leave stray spaces
    return re.sub(r"([.!?])(?=[A-Z])", r"\1 ", t).strip()  # paragraphs that lost their breaks


CLAN_IMG = "https://clan.akamai.steamstatic.com/images"
# Any BBCode tag, with or without attributes: [b], [/url], [url=...], [dynamiclink href="..."], [expand type="details"]
BBCODE_TAG = r"\[/?(?:[a-z][a-z0-9_*]*|\*)(?:[ =][^\]]*)?\]"  # any tag, with or without attributes; also list items [*] [/*]


def news_blocks(raw):
    """Turn a Steam post (BBCode and/or HTML) into plain blocks the UI renders itself: no markup from Steam reaches the page."""
    t = raw.replace("{STEAM_CLAN_IMAGE}", CLAN_IMG)
    t = re.sub(r"\[img(?:\s+src=[\"']?([^\"'\]\s]+)[\"']?)?[^\]]*\](.*?)\[/img\]", lambda m: f"\n\x00IMG\x00{(m.group(1) or m.group(2)).strip()}\n", t, flags=re.I | re.S)
    t = re.sub(r"<img[^>]+src=[\"']([^\"']+)[\"'][^>]*>", lambda m: f"\n\x00IMG\x00{m.group(1)}\n", t, flags=re.I)
    t = re.sub(r"\[previewyoutube=([\w-]{6,})[^\]]*\].*?\[/previewyoutube\]", lambda m: f"\n\x00IMG\x00https://i.ytimg.com/vi/{m.group(1)}/hqdefault.jpg\n", t, flags=re.I | re.S)
    t = re.sub(r"\[h[1-6]\](.*?)\[/h[1-6]\]|<h[1-6][^>]*>(.*?)</h[1-6]>", lambda m: f"\n\x00H\x00{m.group(1) or m.group(2)}\n", t, flags=re.I | re.S)
    # A list item runs from [*] to its [/*] (or the next item, or the list's end). Newer posts wrap each item's text in
    # [p]...[/p], which used to split it off as a plain paragraph and leave "[/*]" showing.
    t = re.sub(r"\[\*\](.*?)(?=\[/\*\]|\[\*\]|\[/o?list\]|$)",
               lambda m: "\n\x00LI\x00" + " ".join(re.sub(r"\[/?p\]", " ", m.group(1), flags=re.I).split()) + "\n", t, flags=re.I | re.S)
    t = re.sub(r"\[/\*\]", "", t)
    t = re.sub(r"<li[^>]*>", "\n\x00LI\x00", t, flags=re.I)
    t = re.sub(r"\[/?(p|list|olist|hr|br|quote|table|tr|td|th)[^\]]*\]|</?(p|ul|ol|li|br|hr|div|blockquote|tr|td|table)[^>]*>", "\n", t, flags=re.I)
    t = re.sub(BBCODE_TAG + r"|<[^>]+>", "", t, flags=re.I)
    blocks = []
    for line in html.unescape(t).split("\n"):
        kind, _, rest = line.strip().partition("\x00") if line.strip().startswith("\x00") else ("", "", line)
        if line.strip().startswith("\x00"):
            kind, _, rest = line.strip()[1:].partition("\x00")
        if kind == "IMG":
            if rest.startswith("https://"):
                blocks.append({"t": "img", "src": rest})
        elif tidy(rest):
            blocks.append({"t": {"H": "h", "LI": "li"}.get(kind, "p"), "text": tidy(rest)})
    return blocks[:150]


def news_text(raw):
    t = re.sub(r"\[img[^\]]*\].*?\[/img\]|\{STEAM_CLAN_IMAGE\}\S*|" + BBCODE_TAG + r"|<[^>]+>", " ", raw, flags=re.I | re.S)
    t = re.sub(r"https?://\S+", "", html.unescape(t))
    t = tidy(t)
    return t[:280] + ("…" if len(t) > 280 else "")


def news_image(raw):
    """First picture in a Steam news post (or its YouTube thumbnail)."""
    raw = raw.replace("{STEAM_CLAN_IMAGE}", "https://clan.akamai.steamstatic.com/images")
    m = (re.search(r"\[img[^\]]*\]\s*(https://[^\s\[]+?)\s*\[/img\]", raw, re.I) or re.search(r"<img[^>]+src=[\"'](https://[^\"']+)", raw, re.I)
         or re.search(r"(https://clan\.akamai\.steamstatic\.com/images/\S+?\.(?:jpe?g|png|gif|webp))", raw, re.I))
    if m:
        return html.unescape(m.group(1))
    yt = re.search(r"\[previewyoutube=([\w-]{6,});", raw)
    return f"https://i.ytimg.com/vi/{yt.group(1)}/hqdefault.jpg" if yt else ""


def steam_news(appid):
    def fetch(**extra):
        q = urllib.parse.urlencode({"appid": appid, "count": 12, "maxlength": 0, "format": "json", **extra})
        return http_json("https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?" + q, timeout=8)["appnews"].get("newsitems", [])
    items = fetch(feeds="steam_community_announcements") or [n for n in fetch() if re.fullmatch(r"[\x20-\x7e‘-”–—…]+", n.get("title", ""))]
    return [{"title": html.unescape(n["title"]), "url": n["url"], "date": n["date"], "source": n.get("feedlabel") or "",
             "summary": news_text(n.get("contents", "")), "image": news_image(n.get("contents", "")), "body": news_blocks(n.get("contents", ""))}
            for n in items[:10] if n.get("url", "").startswith("https://")]


REMOTE_OK = {}


def remote_ok(url):
    """Does this image URL exist? Older Steam games have no library logo/hero at the usual address."""
    if not url.startswith("https://"):
        return bool(url)
    if url not in REMOTE_OK:
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=6) as r:
                REMOTE_OK[url] = r.status == 200 and (r.headers.get("Content-Type") or "").startswith("image/")
        except (urllib.error.URLError, TimeoutError, ValueError):
            REMOTE_OK[url] = False
    return REMOTE_OK[url]


WIKI_UA = {"User-Agent": "GameFrontend/0.1 (personal game launcher)"}


def wiki_match_rank(page, game):
    """How well a Wikipedia article title matches a game name (lower is better, None = not this game).
    Compares names, not keywords, so "GRID" doesn't match "Off the Grid"."""
    def simple(s):
        s = re.sub(r"\s*\([^)]*\)", "", re.sub(r"[™®©]", "", s)).lower()
        return re.sub(r"[^a-z0-9:]+", " ", s).strip()
    p, g = simple(page), simple(game)  # "Rust - Staging Branch" -> "Rust"
    flat = lambda s: " ".join(s.replace(":", " ").split())
    dated = bool(re.search(r"\(\d{4}[^)]*\)", page))           # "Grid (2019 video game)": maybe another game of that name
    if flat(p) == flat(g):
        return 2 if dated else 0
    if p.endswith(": " + g):                                     # "Race Driver: Grid" ~ "GRID"
        return 1
    if flat(p).startswith(flat(g) + " and "):                    # "Pokémon Black" ~ "Pokémon Black and White"
        return 2
    base = simple(re.split(r"\s+-\s+", game)[0])
    if base != g and len(base) >= 4 and flat(p) == flat(base) and not re.search(r"series|franchise", page, re.I):
        return 3                                                 # "Donkey Kong Country 2 - Diddy's Kong Quest" ~ "Donkey Kong Country 2"
    if not dated and len(flat(g)) >= 4 and title_words(p) == title_words(g):
        return 3                                                 # "Super Mario Bros. Wonder" ~ "Super Mario Bros Wonders"
    return None


def wiki_title_matches(page, game):
    return wiki_match_rank(page, game) is not None


def wiki_summary(title):
    """Last-resort game description from Wikipedia, for delisted or non-Steam games (cached)."""
    cache, key = load("wiki-cache.json", {}), norm(title)
    if key not in cache:
        clean = re.split(r"\s+-\s+", re.sub(r"\s*\([^)]*\)", "", re.sub(r"[™®©]", "", title)))[0].strip()
        text = ""
        try:
            q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": f"{clean} video game", "srlimit": 6, "format": "json"})
            hits = wiki_json("https://en.wikipedia.org/w/api.php?" + q, timeout=6)["query"]["search"]
            ranked = sorted(((wiki_match_rank(h["title"], title), i, h) for i, h in enumerate(hits)), key=lambda x: (x[0] is None, x[0] or 0, x[1]))
            for rank, _, h in ranked:
                if rank is None:
                    break
                s = wiki_json("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(h["title"].replace(" ", "_"), safe=""), timeout=6)
                extract = s.get("extract", "")
                if s.get("type") == "standard" and "game" in extract.lower():
                    sentences = re.split(r"(?<=[.!?])\s+", extract)
                    text = ""
                    for sent in sentences:
                        if len(text) + len(sent) > 420 and text:
                            break
                        text = (text + " " + sent).strip()
                    break
        except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
            return ""
        cache[key] = text
        store("wiki-cache.json", cache)
    return cache[key]


HEROES = {}  # game id -> wide background URL ("" when none), for the "game art" home background


def wiki_page_info(page):
    """A game's details from one Wikipedia article we already know is it (no search to match): the opening, and the
    genre, developer and year Wikidata keeps for it. Kept for a month; {} while Wikipedia can't be reached."""
    cache, key = load("wiki-info-cache.json", {}), "page:" + page
    hit = cache.get(key)
    if hit and time.time() - hit["t"] < 30 * 86400:
        return hit["d"]
    try:
        summary = wiki_json("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(page.replace(" ", "_"), safe=""), timeout=8)
        bio = ""
        for sentence in re.split(r"(?<=[.!?])\s+", summary.get("extract", "")):
            if bio and len(bio) + len(sentence) > 650:
                break
            bio = (bio + " " + sentence).strip()
        info = {"description": bio, "descSource": "Wikipedia", "sourceTitle": summary.get("title") or page}
        entity_id = summary.get("wikibase_item", "")
        if re.fullmatch(r"Q\d+", entity_id):
            claims = wiki_json(f"https://www.wikidata.org/wiki/Special:EntityData/{entity_id}.json", timeout=8)["entities"][entity_id].get("claims", {})
            def values(prop):
                return [c["mainsnak"]["datavalue"]["value"] for c in claims.get(prop, [])
                        if c.get("rank") != "deprecated" and "datavalue" in c.get("mainsnak", {})]
            genres = [v["id"] for v in values("P136") if isinstance(v, dict) and "id" in v][:3]
            developers = [v["id"] for v in values("P178") if isinstance(v, dict) and "id" in v][:2]
            years = [v["time"][1:5] for v in values("P577") if isinstance(v, dict) and str(v.get("time", "")).startswith("+")]
            if years:
                info["released"] = min(years)
            if genres or developers:
                q = urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(genres + developers), "props": "labels", "languages": "en", "format": "json"})
                entities = wiki_json("https://www.wikidata.org/w/api.php?" + q, timeout=8).get("entities", {})
                label = lambda i: entities.get(i, {}).get("labels", {}).get("en", {}).get("value", "")
                info["genres"] = [label(i) for i in genres if label(i)]
                info["developer"] = ", ".join(label(i) for i in developers if label(i))
    except (urllib.error.URLError, ValueError, KeyError, TypeError, TimeoutError, OSError):
        return (hit or {}).get("d") or {}  # the last copy will do
    if info["description"]:
        cache = load("wiki-info-cache.json", {})
        cache[key] = {"t": time.time(), "d": info}
        store("wiki-info-cache.json", cache)
    return info


def wiki_game_choices(query):
    """Wikipedia's games for a name, for picking which one a game is when it's renamed: [{page, title, about}], the
    closest names first. Only articles whose short description says it's a game ("2023 video game"), not a studio,
    an awards show or a series. Searched as typed and without plurals ("Wonders" finds Wonder), then with "video game"
    added if neither finds any."""
    want = title_words(query)
    plain = " ".join(singular(w) for w in re.findall(r"[\w']+", query))
    found = {}
    for term in dict.fromkeys([query, plain, f"{query} video game"]):
        q = urllib.parse.urlencode({"action": "query", "generator": "search", "gsrsearch": term, "gsrlimit": 15,
                                    "prop": "description", "format": "json", "formatversion": 2})
        for p in wiki_json("https://en.wikipedia.org/w/api.php?" + q, timeout=8).get("query", {}).get("pages", []):
            about = (p.get("description") or "").strip()
            if re.search(r"\bgame$", about, re.I) and p["title"] not in found:
                found[p["title"]] = (len(found), about)
        if found and term != f"{query} video game":
            break
    def close(page):  # how much of the name typed it shares, then Wikipedia's order
        words = title_words(re.sub(r"\s*\([^)]*\)$", "", page))
        return (-len(want & words) / max(1, len(want | words)), found[page][0])
    return [{"page": page, "title": re.sub(r"\s*\([^)]*\)$", "", page), "about": found[page][1]} for page in sorted(found, key=close)[:8]]


def hero_for(g):
    """A wide background for a game, without the slower details lookup (news, store text)."""
    if g["id"] in HEROES:
        return HEROES[g["id"]]
    hit = DETAILS.get(g["id"])
    url = hit[1]["hero"] if hit else ""
    custom = load("overrides.json", {}).get(g["id"], {}).get("hero")
    if not url and custom and os.path.isfile(os.path.join(ART_DIR, custom)):
        url = detail_art(f"{safe_name(g['id'])}-customhero", os.path.join(ART_DIR, custom))
    if not url and g.get("appid"):
        sp = steam_path()
        hits = glob.glob(os.path.join(sp, "appcache", "librarycache", g["appid"], "*", "library_hero.jpg")) if sp else []
        if hits:
            url = detail_art(f"{safe_name(g['id'])}-hero", hits[0])
        else:
            try:  # Steam's store service knows the hashed hero path for newer games
                q = json.dumps({"ids": [{"appid": int(g["appid"])}], "context": {"language": "english", "country_code": "US"}, "data_request": {"include_assets": True}})
                item = http_json("https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?" + urllib.parse.urlencode({"input_json": q}), timeout=6)["response"]["store_items"][0]
                a = item.get("assets") or {}
                if a.get("asset_url_format") and a.get("library_hero"):
                    url = STEAM_ASSETS + a["asset_url_format"].replace("${FILENAME}", a.get("library_hero_2x") or a["library_hero"])
            except (urllib.error.URLError, ValueError, KeyError, IndexError, TimeoutError):
                pass
    if not url:
        url = (g.get("epic") or {}).get("hero", "")
    accounts = load("accounts.json", {})
    if not url and "sgdb" in accounts and not g.get("isFolder"):  # a folder tile has only the background you give it
        try:
            m = sgdb_game_for(accounts["sgdb"]["key"], g)
            heroes = sgdb(f"/heroes/game/{m['id']}", accounts["sgdb"]["key"], types="static", nsfw="false") if m else []
            url = heroes[0]["url"] if heroes else ""
        except (urllib.error.URLError, ValueError, KeyError, TimeoutError) as e:
            if offline(e):
                return url  # not remembered, so it's looked up again once the connection is back
    HEROES[g["id"]] = url
    return url


# Wide art for the home background is kept on disk as a 2560px JPEG after its first use: a SteamGridDB background is
# often a several-MB PNG, which made the full-screen art slow to change.
HERO_IMG = os.path.join(DATA, "hero-img")
HERO_FETCHING, HERO_FETCH_LOCK = set(), threading.Lock()


HERO_STILLS = {}  # game id -> (the background's mtime, its still or None): whether a picked background is animated


def animated_hero(g):
    """A picked background that's animated: (its still first frame, the animation) as addresses, else ("", "").
    Scrolling the home row preloads the backgrounds either side; decoding tens of megabytes of animation for each of
    them made scrolling stall, so the row preloads and shows the still, and the page starts the animation once the
    selection rests on the game."""
    name = load("overrides.json", {}).get(g["id"], {}).get("hero")
    path = name and os.path.join(ART_DIR, name)
    if not path or not os.path.isfile(path):
        return "", ""
    mtime = os.path.getmtime(path)
    hit = HERO_STILLS.get(g["id"])
    if not hit or hit[0] != mtime:
        still = os.path.splitext(path)[0] + "-still.jpg"
        try:
            if not (os.path.isfile(still) and os.path.getmtime(still) >= mtime):
                from PIL import Image
                with Image.open(path) as im:
                    if not getattr(im, "is_animated", False):
                        still = None
                    else:
                        im.seek(0)
                        im.convert("RGB").save(still, "JPEG", quality=88)
        except Exception:
            still = None
        hit = HERO_STILLS[g["id"]] = (mtime, still)
    if not hit[1]:
        return "", ""
    key = safe_name(g["id"])
    return detail_art(f"{key}-customhero-still", hit[1]), detail_art(f"{key}-customhero", path)


def hero_local(g, url):
    """The local copy's address if it's ready; otherwise the original (and start saving a copy in the background)."""
    if not url.startswith("https://"):
        return url
    index = load(os.path.join("hero-img", "index.json"), {})
    path = os.path.join(HERO_IMG, safe_name(g["id"]) + ".jpg")
    if index.get(g["id"]) == url and os.path.isfile(path):
        return f"/api/heroimg?id={urllib.parse.quote(g['id'])}&v={int(os.path.getmtime(path))}"
    with HERO_FETCH_LOCK:
        if g["id"] in HERO_FETCHING:
            return url
        HERO_FETCHING.add(g["id"])

    def save():
        try:
            from io import BytesIO
            from PIL import Image
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
                data = r.read(40 * 1024 * 1024)
            with Image.open(BytesIO(data)) as im:
                im.thumbnail((2560, 2560))
                os.makedirs(HERO_IMG, exist_ok=True)
                im.convert("RGB").save(path, "JPEG", quality=86)
            with HERO_FETCH_LOCK:
                index = load(os.path.join("hero-img", "index.json"), {})
                index[g["id"]] = url
                store(os.path.join("hero-img", "index.json"), index)
        except Exception:
            pass
        finally:
            with HERO_FETCH_LOCK:
                HERO_FETCHING.discard(g["id"])
    threading.Thread(target=save, daemon=True).start()
    return url


def metadata_title(title):
    title = re.sub(r"\s*\([^)]*\)|\s*\[[^]]*\]", "", title).strip()
    title = re.sub(r"[\s\-–:]+(nintendo\s+)?switch\s*2\s+edition\b.*$", "", title, flags=re.I) or title  # the game's own page
    title = re.sub(r"^(.+?) The - ", r"The \1: ", title)
    title = title.replace("Pokemon", "Pokémon")
    title = re.sub(r"^Pokémon\s*-\s*(.+?)(?: Version)?$", r"Pokémon \1", title)
    return title


def metadata_key(title):
    import unicodedata
    return norm(unicodedata.normalize("NFKD", metadata_title(title)).encode("ascii", "ignore").decode())


def known_game_info(g):
    """Hand-written details for a game the online sources get wrong: the list that ships, plus this copy's own data/games.json."""
    rows = []
    for path in (os.path.join(shipped("metadata"), "games.json"), os.path.join(DATA, "games.json")):
        try:
            with open(path, encoding="utf-8") as source:
                rows += json.load(source)
        except (OSError, ValueError):
            pass
    return next((dict(row) for row in rows if row["system"] == (g.get("system") or g.get("group")) and metadata_key(row["title"]) == metadata_key(g["title"])), {})


def trailer_for_game(g, known):
    video_id = known.get("youtube")
    name = metadata_title(g["title"])
    if not video_id:
        cache = load("trailer-cache.json", {})
        key = str(g.get("system", "")) + ":" + metadata_key(name)
        hit = cache.get(key)
        if hit and time.time() - hit["t"] < (7 * 86400 if hit["d"] else 600):
            return hit["d"]
        try:
            query = urllib.parse.urlencode({"search_query": name + " " + g.get("system", "") + " official trailer"})
            req = urllib.request.Request("https://www.youtube.com/results?" + query, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=12) as response:
                page = response.read(5_000_000).decode("utf-8")
            match = re.search(r"(?:var )?ytInitialData\s*=\s*", page)
            if not match:
                return []
            data, _ = json.JSONDecoder().raw_decode(page[match.end():])
            videos = []
            def walk(node):
                if isinstance(node, dict):
                    if "videoRenderer" in node:
                        videos.append(node["videoRenderer"])
                    else:
                        for value in node.values(): walk(value)
                elif isinstance(node, list):
                    for value in node: walk(value)
            walk(data)
            wanted = metadata_key(name)
            candidates = []
            for video in videos:
                title = "".join(x.get("text", "") for x in video.get("title", {}).get("runs", []))
                owner = "".join(x.get("text", "") for x in video.get("ownerText", {}).get("runs", []))
                if wanted not in metadata_key(title) or not re.search(r"trailer|commercial", title, re.I):
                    continue
                if re.search(r"fan.?made|concept|reaction|review", title, re.I):
                    continue
                candidate = video.get("videoId", "")
                if re.fullmatch(r"[A-Za-z0-9_-]{11}", candidate):
                    candidates.append((bool(re.search(r"Nintendo|Pok.mon|PlayStation|Xbox|Ubisoft|Rockstar", owner, re.I)), candidate, title))
            if candidates:
                _, video_id, name = max(candidates, key=lambda item: item[0])
            result = [{"youtube": video_id, "name": name + " — Trailer", "thumb": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"}] if video_id else []
            cache = load("trailer-cache.json", {})
            cache[key] = {"t": time.time(), "d": result}
            store("trailer-cache.json", cache)
            return result
        except (urllib.error.URLError, ValueError, TimeoutError):
            return []
    return [{"youtube": video_id, "name": T("{title} — Official trailer", title=name), "thumb": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"}]


def youtube_search(query, limit=8):
    """YouTube's own search page, read like the trailers are: [{id, title, channel, seconds}], for add-ons (theme music).
    Results are kept a week, so a game's page doesn't ask YouTube again."""
    query = re.sub(r"\s+", " ", str(query or "")).strip()[:120]
    if not query:
        return []
    cache = load("youtube-search.json", {})
    hit = cache.get(query.lower())
    if hit and time.time() - hit["t"] < 7 * 86400:
        return hit["d"]
    req = urllib.request.Request("https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query}), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=12) as response:
        page = response.read(5_000_000).decode("utf-8")
    match = re.search(r"(?:var )?ytInitialData\s*=\s*", page)
    if not match:
        return []
    data, _ = json.JSONDecoder().raw_decode(page[match.end():])
    videos = []

    def walk(node):
        if isinstance(node, dict):
            if "videoRenderer" in node:
                videos.append(node["videoRenderer"])
            else:
                for value in node.values():
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(data)
    out = []
    for v in videos:
        vid = v.get("videoId", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
            continue
        length = (v.get("lengthText") or {}).get("simpleText", "")
        parts = [int(x) for x in length.split(":") if x.isdigit()]
        seconds = sum(n * 60 ** i for i, n in enumerate(reversed(parts))) if parts else 0
        out.append({"id": vid, "title": "".join(x.get("text", "") for x in v.get("title", {}).get("runs", [])),
                    "channel": "".join(x.get("text", "") for x in v.get("ownerText", {}).get("runs", [])), "seconds": seconds})
        if len(out) >= limit:
            break
    cache[query.lower()] = {"t": time.time(), "d": out}
    store("youtube-search.json", dict(list(cache.items())[-500:]))
    return out


# ---------- saved theme songs (the Theme music add-on's "Save songs on this PC") ----------
# Off unless the person turns it on. The audio of a theme the add-on picked is saved once with yt-dlp (fetched from its
# own GitHub releases into data/tools the first time, checked against GitHub's checksum), then played from the PC.
THEME_CACHE = os.path.join(DATA, "theme-cache")
THEME_JOBS, THEME_LOCK, YT_DLP_LOCK = {}, threading.Lock(), threading.Lock()


def yt_dlp_path():
    with YT_DLP_LOCK:  # (two songs saved at once: one download of the downloader, not two writing the same file)
        return yt_dlp_fetch()


def yt_dlp_fetch():
    folder = os.path.join(DATA, "tools")
    exe = os.path.join(folder, "yt-dlp.exe")
    if os.path.isfile(exe) and time.time() - os.path.getmtime(exe) < 14 * 86400:
        return exe
    try:
        rel = http_json("https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest", timeout=30)
        asset = next(a for a in rel.get("assets", []) if a.get("name") == "yt-dlp.exe")
        url, digest = asset["browser_download_url"], str(asset.get("digest") or "").lower()
        if not url.startswith("https://github.com/yt-dlp/yt-dlp/releases/download/") or not digest.startswith("sha256:"):
            raise ValueError("no checksum")
        os.makedirs(folder, exist_ok=True)
        part = exe + ".part"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=180) as r, open(part, "wb") as out:
            shutil.copyfileobj(r, out)
        if file_sha256(part) != digest[7:]:
            os.remove(part)
            raise ValueError("damaged")
        os.replace(part, exe)
    except Exception:
        if not os.path.isfile(exe):
            raise ValueError(T("Couldn't get the downloader for saving songs. Try again later."))
        os.utime(exe)  # the copy we have still works: not asked again for a while
    return exe


def theme_file(video_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", str(video_id or "")):
        return None
    return next((os.path.join(THEME_CACHE, f) for f in (os.listdir(THEME_CACHE) if os.path.isdir(THEME_CACHE) else [])
                 if f.startswith(video_id + ".") and not f.endswith((".part", ".ytdl"))), None)


def theme_save(video_id):
    """Saves one theme's audio in the background (once): its state is in THEME_JOBS until the file is there."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", str(video_id or "")) or theme_file(video_id):
        return
    with THEME_LOCK:  # marked before its thread starts: asked twice at once, it's still saved once
        if THEME_JOBS.get(video_id) == "saving":
            return
        THEME_JOBS[video_id] = "saving"

    def run():
        try:
            os.makedirs(THEME_CACHE, exist_ok=True)
            subprocess.run([yt_dlp_path(), "-f", "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio", "--no-playlist", "--no-progress",
                            "-o", os.path.join(THEME_CACHE, "%(id)s.%(ext)s"), f"https://www.youtube.com/watch?v={video_id}"],
                           capture_output=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            THEME_JOBS[video_id] = "saved" if theme_file(video_id) else "failed"
        except Exception:
            THEME_JOBS[video_id] = "failed"
    threading.Thread(target=run, daemon=True).start()


LR_INDEX, LR_LOCK = {}, threading.Lock()
LR_DOWN = {}  # index -> when it last couldn't be fetched: not asked again for a few minutes (a scan asks once per ROM)


def libretro_index(thumbs, kind):
    """Every image libretro has for one console ("Named_Snaps" gameplay, "Named_Titles" title screens), keyed by
    cleaned-up title, so "Mario Kart DS" finds "Mario Kart DS (Europe) (En,Fr,De,Es,It).png". Cached for a month."""
    key = f"{thumbs}/{kind}"
    with LR_LOCK:
        if key in LR_INDEX:
            return LR_INDEX[key]
        hit = load("libretro-index.json", {}).get(key)
        if hit and time.time() - hit["t"] < (30 * 86400 if hit["names"] else 3600):  # (an empty list: a bad answer, asked again soon)
            names = hit["names"]
        elif time.time() - LR_DOWN.get(key, 0) < 300:  # unreachable a moment ago: not waited on again for every ROM
            if not hit:
                raise urllib.error.URLError("libretro was unreachable a moment ago")
            names = hit["names"]  # an older list will do until it can be reached
        else:
            req = urllib.request.Request("https://thumbnails.libretro.com/" + urllib.parse.quote(f"{thumbs}/{kind}/"), headers={"User-Agent": UA})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    page = r.read().decode("utf-8", "replace")
            except (OSError, http.client.HTTPException) as e:
                LR_DOWN[key] = time.time()
                if not hit:
                    raise urllib.error.URLError(e) from e
                page = None
            if page is None:
                names = hit["names"]
            else:
                names = [urllib.parse.unquote(n)[:-4] for n in re.findall(r'href="([^"?/][^"]*\.png)"', page)]
                if not names and hit and hit["names"]:
                    names = hit["names"]  # an error page answered: the list from before still holds
                cache = load("libretro-index.json", {})
                cache[key] = {"t": time.time(), "names": names}
                store("libretro-index.json", cache)
        index = {}
        for n in names:
            index.setdefault(metadata_key(n), []).append(n)
        LR_INDEX[key] = index
        return index


def libretro_rank(n):
    """Finished USA or World copies before other regions; demos and kiosk builds last."""
    unfinished = bool(re.search(r"\((?:[^)]*\b)?(?:Demo|Kiosk|Beta|Proto|Sample|Preview)\b", n, re.I))
    region = next((i for i, r in enumerate(("USA", "World", "Europe", "Australia", "Japan")) if re.search(rf"[(,] ?{r}\b", n)), 9)
    return (unfinished, region, len(n))


def libretro_pick(names):
    return min(names, key=libretro_rank)


def libretro_art(g, kind, query=""):
    """Art choices for an emulated game when SteamGridDB has little or nothing: box art for the cover, gameplay and
    title screens for the background. A typed search name finds every release whose title starts with it."""
    info = system_info(g.get("system") or g.get("group"))
    if g.get("source") != "Emulators" or not info or not info["thumbs"]:
        return []
    stem = os.path.splitext(os.path.basename((g.get("launch") or {}).get("rom", "")))[0]
    keys = [k for k in ([metadata_key(query)] if query else [metadata_key(stem), metadata_key(g["title"])]) if k]
    out = []
    for lr_kind in ("Named_Snaps", "Named_Titles") if kind == "hero" else ("Named_Boxarts",):
        try:
            index = libretro_index(info["thumbs"], lr_kind)
        except (urllib.error.URLError, ValueError, TimeoutError, OSError):
            continue
        names = [n for k in keys for n in index.get(k, [])]
        if query and not names:
            names = [n for key, ns in index.items() if any(key.startswith(k) for k in keys) for n in ns]
        for n in sorted(dict.fromkeys(names), key=libretro_rank)[:16]:
            url = "https://thumbnails.libretro.com/" + urllib.parse.quote(f"{info['thumbs']}/{lr_kind}/{n}.png")
            out.append({"thumb": url, "url": url, "author": "libretro"})
    return out


def libretro_cover(g):
    """libretro's box art for an emulated game, found in its list of files by cleaned-up name (so "Mario Kart DS.nds" finds
    "Mario Kart DS (USA, Australia) (En,Fr,De,Es,It)"): no account needed. Empty if it has none, or can't be reached."""
    hits = libretro_art(g, "cover")
    return hits[0]["url"] if hits else ""


def emulator_screenshots(g):
    info = system_info(g.get("system") or g.get("group"))
    if not info or not info["thumbs"]:
        return []
    stem = os.path.splitext(os.path.basename((g.get("launch") or {}).get("rom", "")))[0]
    shots = []
    for kind in ("Named_Snaps", "Named_Titles"):
        try:
            index = libretro_index(info["thumbs"], kind)
        except (urllib.error.URLError, ValueError, TimeoutError, OSError):
            continue
        names = next((index[k] for k in (metadata_key(stem), metadata_key(g["title"])) if k and k in index), None)
        if names:
            url = "https://thumbnails.libretro.com/" + urllib.parse.quote(f"{info['thumbs']}/{kind}/{libretro_pick(names)}.png")
            shots.append({"thumb": url, "full": url})
    return shots


PS_STORE_REGION = {"UP": "en-us", "EP": "en-gb", "JP": "ja-jp", "HP": "en-hk", "KP": "ko-kr"}


def ps_store_shots(content_id):
    """Screenshots from the game's PlayStation Store page (PS4/PS5), found by the content id inside its .pkg or dump. Cached."""
    cache = load("psstore-cache.json", {})
    if content_id in cache and time.time() - cache[content_id]["t"] < (30 * 86400 if cache[content_id]["shots"] else 86400):
        return cache[content_id]["shots"]
    shots = []
    for region in dict.fromkeys([PS_STORE_REGION.get(content_id[:2], "en-us"), "en-us", "en-gb"]):
        try:
            req = urllib.request.Request(f"https://store.playstation.com/{region}/product/{urllib.parse.quote(content_id)}", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=10) as r:
                page = r.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, ValueError):
            continue
        urls = re.findall(r'"role":"SCREENSHOT","type":"IMAGE","url":"(https://image\.api\.playstation\.com/[^"]+)"', page)
        shots = [{"thumb": u + "?w=640", "full": u} for u in list(dict.fromkeys(urls))[:10]]
        if shots:
            break
    cache = load("psstore-cache.json", {})
    cache[content_id] = {"t": time.time(), "shots": shots}
    store("psstore-cache.json", cache)
    return shots


def trailer_stills(trailers):
    """Three frames YouTube keeps from the trailer (at a quarter, half and three quarters), for games no store has pictures of."""
    vid = next((t["youtube"] for t in trailers or [] if t.get("youtube")), None)
    if not vid:
        return []
    local = still_frames(vid)
    if local:
        return local
    still_make(vid)  # real frames cut from the trailer in the background; YouTube's own small ones until they're there
    base = f"https://i.ytimg.com/vi/{vid}/"
    big = remote_ok(base + "maxres1.jpg")
    return [{"thumb": f"{base}mq{n}.jpg", "full": f"{base}{'maxres' if big else 'hq'}{n}.jpg"} for n in (1, 2, 3)]


# ---------- full-size stills cut from a trailer ----------
# YouTube's own stills are 480x360 and show soft on a full screen. With yt-dlp and ffmpeg (both already used here) the
# trailer is fetched once at up to 1080p and six sharp frames are kept as JPEGs in data/stills.
STILL_DIR = os.path.join(DATA, "stills")
STILL_JOBS, STILL_LOCK = {}, threading.Lock()


def still_frames(vid):
    names = [f"{vid}-{n}.jpg" for n in range(1, 7)]
    if not all(os.path.isfile(os.path.join(STILL_DIR, n)) for n in names):
        return []
    return [{"thumb": f"/api/still/{n}", "full": f"/api/still/{n}"} for n in names]


def still_make(vid):
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", str(vid or "")) or still_frames(vid):
        return
    with STILL_LOCK:
        if vid in STILL_JOBS and time.time() - STILL_JOBS[vid] < 3600:  # tried (or trying) in the last hour
            return
        STILL_JOBS[vid] = time.time()

    def run():
        tmp = os.path.join(STILL_DIR, "tmp-" + vid)
        try:
            ffmpeg = ffmpeg_path()
            if not ffmpeg:
                return
            os.makedirs(tmp, exist_ok=True)
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run([yt_dlp_path(), "-f", "bv*[height<=1080][ext=mp4]/bv*[height<=1080]/bv*", "--no-playlist", "--no-progress",
                            "-o", os.path.join(tmp, "v.%(ext)s"), f"https://www.youtube.com/watch?v={vid}"],
                           capture_output=True, timeout=300, creationflags=flags)
            video = next((os.path.join(tmp, f) for f in os.listdir(tmp) if f.startswith("v.") and not f.endswith((".part", ".ytdl"))), None)
            if not video:
                return
            probe = subprocess.run([ffmpeg, "-i", video], capture_output=True, text=True, timeout=60, creationflags=flags).stderr
            m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", probe)
            length = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 60
            made = []
            for n, at in enumerate((0.12, 0.25, 0.38, 0.52, 0.66, 0.80), 1):
                out = os.path.join(tmp, f"{vid}-{n}.jpg")
                subprocess.run([ffmpeg, "-y", "-ss", f"{length * at:.2f}", "-i", video, "-frames:v", "1", "-q:v", "2", out],
                               capture_output=True, timeout=60, creationflags=flags)
                if os.path.isfile(out) and os.path.getsize(out) > 20000:
                    made.append(out)
            if len(made) == 6:
                for out in made:
                    os.replace(out, os.path.join(STILL_DIR, os.path.basename(out)))
                cache = load("info-cache.json", {})  # games showing this trailer's small stills look again
                stale = [k for k, v in cache.items() if vid in json.dumps((v.get("d") or {}).get("screenshots", []))]
                for k in stale:
                    cache.pop(k, None)
                if stale:
                    store("info-cache.json", cache)
        except Exception:
            pass
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    threading.Thread(target=run, daemon=True).start()


WIKI_PAUSE = [0.0]  # Wikipedia said "too many requests": leave it alone until then instead of making it worse
WIKI_LOCK, WIKI_LAST = threading.Lock(), [0.0]
WIKI_BG = threading.local()  # .on in the startup lookups (warm_details): they never make someone waiting wait longer
WIKI_WAITING = [0]  # requests someone is waiting on (a game's page, the rename picker)
WIKI_GAP = 0.35  # at least this long between requests to Wikipedia and Wikidata, from every lookup together


def wiki_json(url, timeout=8):
    """A Wikipedia or Wikidata request, spaced out from the others. Wikipedia often says "too many requests" for a few
    seconds (a burst of lookups after a scan, or a busy network): then it waits as long as asked (up to half a
    minute) and asks again, rather than leaving the game with no description for minutes."""
    background = getattr(WIKI_BG, "on", False)
    for attempt in range(3):
        if background and (WIKI_WAITING[0] or WIKI_PAUSE[0] > time.time()):
            raise urllib.error.URLError("left for later")  # someone's waiting, or Wikipedia wants a break: not now
        if not background:
            WIKI_WAITING[0] += 1
        try:
            with WIKI_LOCK:
                wait = max(WIKI_PAUSE[0] - time.time(), WIKI_LAST[0] + WIKI_GAP - time.time())
                if wait > 30:
                    raise urllib.error.URLError("Wikipedia asked for a longer break")
                if wait > 0:
                    time.sleep(wait)
                WIKI_LAST[0] = time.time()
        finally:
            if not background:
                WIKI_WAITING[0] -= 1
        try:
            return http_json(url, headers=WIKI_UA, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 2 or background:
                if e.code == 429:
                    asked = (e.headers.get("Retry-After") or "").strip()
                    WIKI_PAUSE[0] = max(WIKI_PAUSE[0], time.time() + min(int(asked) if asked.isdigit() else 5, 300))
                raise
            asked = (e.headers.get("Retry-After") or "").strip()
            WIKI_PAUSE[0] = max(WIKI_PAUSE[0], time.time() + min(int(asked) if asked.isdigit() else 5, 300))


def platform_words(system):
    """How a console's articles name it ("Switch 2", "Super Nintendo Entertainment System"), to tell same-named games apart."""
    info = system_info(system) or {}
    words = [system] + ([info["thumbs"].split(" - ", 1)[-1]] if info.get("thumbs") else [])
    return [w for w in dict.fromkeys(words) if w and len(w) > 2]


def wiki_game_info(title, system=None):
    """Matched game biography plus structured genre, studio and release data. Two games of one name ("Star Fox" on the
    SNES and on Switch 2) each have a dated page: the one naming the game's console is used, and kept under the console."""
    title = metadata_title(title)
    key = norm(title)
    cache = load("wiki-info-cache.json", {})
    hit = cache.get(f"{key}|{system}") if system else cache.get(key)
    if hit and time.time() - hit["t"] < 30 * 86400 and hit.get("v") == 4:
        return hit["d"]
    if WIKI_PAUSE[0] - time.time() > 30:  # a long break asked for: not now (a short one is waited out by wiki_json)
        return {}
    out = {}
    try:
        hits = []
        # ROM names put the subtitle after " - "; search as written, then for the part before it ("Rust - Staging Branch")
        # with the console too, so a remake with its own page ("Ocarina of Time (2026 video game)" on Switch 2) is among them
        plain = " ".join(singular(w) for w in re.findall(r"[\w']+", title))  # "...Wonders" is searched as "...Wonder" too
        for q in dict.fromkeys([title.replace(" - ", ": "), re.split(r"\s+-\s+", title)[0], plain] + ([f"{title.replace(' - ', ': ')} {system}"] if system else [])):
            query = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": q if system and q.endswith(system) else f"{q} video game", "srlimit": 6, "format": "json"})
            hits += [h for h in wiki_json("https://en.wikipedia.org/w/api.php?" + query, timeout=8)["query"]["search"]
                     if h["title"] not in {x["title"] for x in hits}]
            if any(wiki_match_rank(h["title"], title) is not None for h in hits) and not system:
                break
        ranked = sorted(((wiki_match_rank(h["title"], title), i, h) for i, h in enumerate(hits)), key=lambda x: (x[0] is None, x[0] or 0, x[1]))
        plat, other_console, chosen = platform_words(system) if system else [], None, None
        for rank, _, hit in ranked:
            if rank is None:
                break
            summary = wiki_json("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(hit["title"].replace(" ", "_"), safe=""), timeout=8)
            text = summary.get("extract", "")
            if summary.get("type") != "standard" or "game" not in text.lower():
                continue
            first = re.split(r"(?<=[.!?])\s", text)[0]
            if (rank == 3 and re.search(r"\b(series|franchise)\b", first, re.I)) or re.search(r"\bis an? (\w+ )*(series|franchise)\b", first, re.I):
                continue  # a page about the whole series ("Star Fox is a series of..."), not this game
            if rank <= 2 and plat and not any(w.lower() in text.lower() for w in plat):  # the original, when a version for this console has its own page
                other_console = other_console or (rank, summary, hit)  # a same-named game on another console: only if nothing better
                continue
            chosen = (rank, summary, hit)
            break
        for rank, summary, hit in [chosen or other_console] if (chosen or other_console) else []:
            text = summary.get("extract", "")
            dated = rank == 2
            sentences = re.split(r"(?<=[.!?])\s+", text)
            bio = ""
            for sentence in sentences:
                if bio and len(bio) + len(sentence) > 650:
                    break
                bio = (bio + " " + sentence).strip()
            out = {"description": bio, "descSource": "Wikipedia", "sourceTitle": summary.get("title") or hit["title"], "_dated": dated}
            entity_id = summary.get("wikibase_item", "")
            if re.fullmatch(r"Q\d+", entity_id):
                entity = wiki_json(f"https://www.wikidata.org/wiki/Special:EntityData/{entity_id}.json", timeout=8)["entities"][entity_id]
                claims = entity.get("claims", {})
                def values(prop):
                    return [c["mainsnak"]["datavalue"]["value"] for c in claims.get(prop, []) if c.get("rank") != "deprecated" and "datavalue" in c.get("mainsnak", {})]
                genres = [v["id"] for v in values("P136") if isinstance(v, dict) and "id" in v][:3]
                developers = [v["id"] for v in values("P178") if isinstance(v, dict) and "id" in v][:2]
                # each publication date may name its platform (qualifier P400): "1998 on N64, 2011 on 3DS"
                dated_claims = []
                for c in claims.get("P577", []):
                    v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
                    if c.get("rank") != "deprecated" and isinstance(v, dict) and v.get("precision", 0) >= 9 and v.get("time", "").startswith("+"):
                        on = [q["datavalue"]["value"]["id"] for q in c.get("qualifiers", {}).get("P400", []) if "datavalue" in q]
                        dated_claims.append((v["time"][1:5], on))
                platforms = list(dict.fromkeys(p for _, on in dated_claims for p in on))[:20]
                ids = list(dict.fromkeys(genres + developers + platforms))
                labels = {}
                if ids:
                    q = urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(ids), "props": "labels", "languages": "en", "languagefallback": 1, "format": "json"})
                    entities = wiki_json("https://www.wikidata.org/w/api.php?" + q, timeout=8).get("entities", {})
                    labels = {k: v.get("labels", {}).get("en", {}).get("value", "") for k, v in entities.items()}
                    out["genres"] = [labels[i] for i in genres if labels.get(i)]
                    out["developer"] = ", ".join(labels[i] for i in developers if labels.get(i))
                def on_this_console(name):
                    name = norm(name)
                    return any(norm(w) == name or norm("Nintendo " + w) == name for w in plat)
                mine = [y for y, on in dated_claims if any(on_this_console(labels.get(p, "")) for p in on)]
                if mine:
                    out["released"] = min(mine)  # the year it came out on this game's console
                elif dated_claims and (not plat or any(w.lower() in text.lower() for w in plat)):
                    out["released"] = min(y for y, _ in dated_claims)  # year avoids implying one platform/region's date applies to all
                # otherwise the page is another console's version (the N64 original for a Switch 2 release): no year beats a wrong one
            break
    except urllib.error.HTTPError as e:
        if e.code == 429:
            wait = e.headers.get("Retry-After", "")
            WIKI_PAUSE[0] = max(WIKI_PAUSE[0], time.time() + min(int(wait) if wait.isdigit() else 60, 900))
        out.pop("_dated", None)
        return out
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
        out.pop("_dated", None)
        return out  # retain a biography if structured metadata is temporarily unavailable; retry later
    dated = out.pop("_dated", False)
    if out:
        cache = load("wiki-info-cache.json", {})
        cache[f"{key}|{system}" if system else key] = {"t": time.time(), "d": out, "v": 4}  # the year depends on the console
        store("wiki-info-cache.json", cache)
    return out


def detail_art(key, path):
    DETAIL_ART[key] = path
    return f"/api/art/{key}?v={int(os.path.getmtime(path))}"


from concurrent.futures import ThreadPoolExecutor

POOL = ThreadPoolExecutor(8)   # slow lookups for one game run side by side
INNER_POOL = ThreadPoolExecutor(4)  # lookups a POOL task waits on: never queued behind the tasks waiting for them
INFO_TTL = 7 * 86400           # store text, screenshots and art URLs are kept on disk for a week
NEWS = {}                      # game id -> (time, news); news refreshes after 30 minutes


def plain_text(markup):
    """A Steam description or requirements list as plain lines; a heading starts with "## " and a bullet with "• "."""
    text = markup if isinstance(markup, str) else ""
    text = re.sub(r"(?i)<\s*h\d[^>]*>", "\n## ", text)
    text = re.sub(r"(?i)<\s*li[^>]*>", "\n• ", text)
    text = re.sub(r"(?i)<\s*(br|/?p\b|/li|/h\d|/?ul)[^>]*>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return "\n".join(line for line in (" ".join(x.split()) for x in text.split("\n")) if line not in ("", "##", "•"))


def steam_store_info(appid):
    info = http_json(f"https://store.steampowered.com/api/appdetails?appids={appid}&l=english", timeout=8).get(str(appid)) or {}
    data = (info.get("data") or {}) if info.get("success") else {}
    return {"about": plain_text(data.get("about_the_game"))[:4000], "features": [x["description"] for x in data.get("categories", [])][:14],
            "controller": data.get("controller_support", ""), "languages": plain_text(data.get("supported_languages")).split("\n")[0].replace(" *", "").replace("*", "").replace(" ,", ",").strip(),
            "requirements": plain_text((data.get("pc_requirements") or {}).get("minimum") if isinstance(data.get("pc_requirements"), dict) else ""),
            "achievements": (data.get("achievements") or {}).get("total", 0), "dlc": len(data.get("dlc") or []),
            "description": html.unescape(data.get("short_description", "")), "genres": [x["description"] for x in data.get("genres", [])][:3],
            "developer": ", ".join(data.get("developers", [])[:2]), "released": (data.get("release_date") or {}).get("date", ""),
            "screenshots": [{"thumb": x["path_thumbnail"], "full": x["path_full"]} for x in data.get("screenshots", [])[:12]],
            "metacritic": int((data.get("metacritic") or {}).get("score") or 0) or None,  # Steam shows the game's Metacritic score
            # Steam streams trailers (HLS); older ones also exist as a plain MP4, used if the stream fails
            "trailers": [{"name": m.get("name", "").strip(), "thumb": m.get("thumbnail", ""), "hls": m.get("hls_h264", ""),
                          "mp4": f"https://video.akamai.steamstatic.com/store_trailers/{m['id']}/movie_max.mp4"}
                         for m in data.get("movies", [])[:4] if m.get("hls_h264") or m.get("id")]}


STORE_GAMES = {}  # appid -> (when, details), for the Store's game page


def store_game(appid):
    """A Steam game's description, genres, screenshots and trailers for the Store's own game page. Kept an hour."""
    if not re.fullmatch(r"\d{1,10}", appid):
        raise ValueError(T("Not a Steam game"))
    hit = STORE_GAMES.get(appid)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    try:
        info = steam_store_info(appid)
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError, OSError):
        return {"error": T("Couldn't get the details from Steam.")}
    STORE_GAMES[appid] = (time.time(), info)
    return info


def store_game_named(name):
    """The same for a game from another shop (Epic, GOG), found on Steam by its name, an edition's by the game's. {}
    when Steam has no game of exactly that name."""
    base = EDITION.sub("", name[:120])
    try:
        found = http_json("https://store.steampowered.com/api/storesearch/?" + urllib.parse.urlencode({"term": base, "l": "english", "cc": "US"}), timeout=8).get("items", [])
    except (urllib.error.URLError, ValueError, TimeoutError, OSError):
        return {"error": T("Couldn't get the details from Steam.")}
    hit = next((x for x in found if title_words(x["name"]) == title_words(base)), None)
    info = store_game(str(hit["id"])) if hit else {}
    if info.get("error") or info.get("metacritic"):
        return info
    return {**info, "metacritic": metacritic_score(base) or None}  # Steam often leaves it out: Metacritic's own page


def metacritic_score(title):
    """A game's Metacritic score for games Steam has none for (not on Steam, or a store that doesn't show it): the number on its
    Metacritic page, found by the game's name. 0 when there's no page or no score; None when it couldn't be asked (not saved).
    Each answer is kept a week, so the site is asked about a game once."""
    name = metadata_title(title)
    slug = re.sub(r"[^a-z0-9]+", "-", unicodedata_ascii(name).lower()).strip("-")
    if not slug:
        return 0
    cache = load("metacritic-cache.json", {})
    hit = cache.get(slug)
    if hit and time.time() - hit["t"] < 7 * 86400:
        return hit["score"]
    try:
        req = urllib.request.Request(f"https://www.metacritic.com/game/{slug}/", headers={"User-Agent": UA, "Accept-Language": "en"})
        with urllib.request.urlopen(req, timeout=10) as r:
            page = r.read(1_500_000).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        score = 0 if e.code == 404 else None
    except (urllib.error.URLError, TimeoutError, OSError):
        return None
    else:
        heading = re.search(r"<title>\s*(.*?)\s*(?:Reviews|for\s)", page, re.S)
        rating = re.search(r'"ratingValue"\s*:\s*"?(\d{1,3})"?', page)
        # the page must be this game's (its name matches), not a search result or a neighbour with a similar address
        score = int(rating.group(1)) if heading and rating and metadata_key(html.unescape(heading.group(1))) == metadata_key(name) else 0
    if score is None:
        return None
    cache[slug] = {"t": time.time(), "score": score}
    store("metacritic-cache.json", dict(list(cache.items())[-1000:]))
    return score


def unicodedata_ascii(text):
    import unicodedata
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def local_steam_art(g, appid):
    """Hero/logo files Steam already downloaded (instant, no network)."""
    out, sp = {}, steam_path()
    if not sp or not appid:
        return out
    cache = os.path.join(sp, "appcache", "librarycache")
    for field, name in (("hero", "library_hero.jpg"), ("logo", "logo.png")):
        hits = glob.glob(os.path.join(cache, appid, "*", name)) + glob.glob(os.path.join(cache, appid, name)) + glob.glob(os.path.join(cache, f"{appid}_{name}"))
        if hits:
            out[field] = detail_art(f"{safe_name(g['id'])}-{field}", hits[0])
    return out


def sgdb_art(key, g, need_hero, need_logo):
    m = sgdb_game_for(key, g)
    if not m:
        return {}
    hero = INNER_POOL.submit(sgdb, f"/heroes/game/{m['id']}", key, types="static", nsfw="false") if need_hero else None
    logo = INNER_POOL.submit(sgdb, f"/logos/game/{m['id']}", key, types="static", nsfw="false") if need_logo else None
    out = {}
    if quiet(hero, None):
        out["hero"] = hero.result()[0]["url"]
    if quiet(logo, None):
        out["logo"] = logo.result()[0]["url"]
    return out


def quiet(fut, default, timeout=90):
    try:
        return fut.result(timeout) if fut else default
    except Exception:  # (a lookup that hangs past the time limit too: the page gets what's there)
        return default


def info_fresh(hit, g):
    """A cached details entry still holds: same name (a renamed ROM looks again), saved with a studio or by this version,
    and not expired (entries without a description retry after a minute)."""
    return (bool(hit) and hit.get("title", g["title"]) == g["title"] and hit.get("wiki", "") == g.get("wikiPage", "")
            and (hit.get("version") == 10 or (hit.get("version") in (7, 8, 9) and g.get("source") != "Emulators")
                 or (hit.get("version") in (5, 6) and g.get("source") != "Emulators" and hit["d"].get("developer") and hit["d"].get("screenshots")))
            and time.time() - hit["t"] < (
                (600 if not hit["d"].get("trailers") and not hit["d"].get("screenshots") else INFO_TTL)  # no media: the lookup may have failed, retry soon
                if hit.get("d", {}).get("description") else min(3 * 86400, 60 * 6 ** max(0, hit.get("tries", 1) - 1))))


def remote_info(g, appid, local):
    """Store text, screenshots, trailers and online art for a game. Network lookups run in parallel; cached on disk."""
    if g.get("isFolder"):  # nothing to look up for a folder
        return {"description": "", "genres": [], "developer": "", "released": "", "screenshots": [], "trailers": [], "descSource": "", "hero": "", "logo": ""}
    cache = load("info-cache.json", {})
    hit = cache.get(g["id"])
    # (a Steam game's details saved before the Metacritic score was added have no "metacritic" field: looked up once more)
    if info_fresh(hit, g) and not (g.get("source") != "Emulators" and "metacritic" not in hit["d"]):
        d = hit["d"]
        small = re.match(r"https://i\.ytimg\.com/vi/([A-Za-z0-9_-]{11})/", ((d.get("screenshots") or [{}])[0]).get("thumb", ""))
        if small:  # YouTube's small stills: the full-size frames once they're cut (started now if they aren't yet)
            sharp = still_frames(small.group(1))
            if sharp:
                return {**d, "screenshots": sharp}
            still_make(small.group(1))
        return d
    started = time.time()
    cfg, accounts = config(), load("accounts.json", {})
    cdn = f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/" if appid else ""
    store_f = POOL.submit(steam_store_info, appid) if appid and g.get("source") != "Emulators" else None  # not a PC port's page
    hero_ok = POOL.submit(remote_ok, cdn + "library_hero.jpg") if appid and "hero" not in local else None
    logo_ok = POOL.submit(remote_ok, cdn + "logo.png") if appid and "logo" not in local else None
    epic = g.get("epic") or {}
    sgdb_f = None
    if "sgdb" in accounts and ("hero" not in local or "logo" not in local):
        sgdb_f = POOL.submit(sgdb_art, accounts["sgdb"]["key"], g, "hero" not in local, "logo" not in local)
    d = {"description": "", "genres": [], "developer": "", "released": "", "screenshots": [], "trailers": [], "descSource": ""}
    store_info = quiet(store_f, {})
    d.update(store_info)
    if store_info:
        d.setdefault("metacritic", None)  # Steam answered: no score is an answer too, so it isn't asked again for a week
    if not d.get("metacritic") and g.get("source") != "Emulators" and cfg["onlineCovers"]:
        score = metacritic_score(g["title"])  # not on Steam (or Steam shows none): Metacritic's own page
        if score is not None:
            d["metacritic"] = score or None
    sg = quiet(sgdb_f, {})
    d["hero"] = (cdn + "library_hero.jpg" if quiet(hero_ok, False) else "") or epic.get("hero", "") or sg.get("hero", "")
    d["logo"] = (cdn + "logo.png" if quiet(logo_ok, False) else "") or epic.get("logo", "") or sg.get("logo", "")
    d["description"] = d["description"] or html.unescape(epic.get("description", ""))
    known = known_game_info(g)  # a hand-written row: for ROMs, and any game the online sources get wrong or lack
    if known:
        d.update({k: known[k] for k in ("description", "genres", "developer", "released", "descSource", "sourceUrl", "screenshots") if k in known})
        if known.get("logo"):
            d["logo"] = known["logo"]
    if not d["description"] and cfg["onlineCovers"]:
        bio = wiki_page_info(g["wikiPage"]) if g.get("wikiPage") else wiki_game_info(g["title"], g.get("system"))
        for field in ("description", "descSource", "sourceTitle", "genres", "developer", "released"):
            if not d.get(field) and bio.get(field):
                d[field] = bio[field]
    if cfg["onlineCovers"]:
        if not d["screenshots"] and g.get("source") == "Emulators":
            d["screenshots"] = emulator_screenshots(g)
        if not d["screenshots"] and g.get("contentId"):
            d["screenshots"] = ps_store_shots(g["contentId"])
        if not d["trailers"]:  # delisted Steam games, Epic games and ROMs: look for an official trailer on YouTube
            # by the name Wikipedia knows it by, when it found it ("Super Mario Bros. Wonder" for "...Wonders Switch 2 Edition")
            d["trailers"] = trailer_for_game({**g, "title": d.get("sourceTitle") or g["title"]} if d.get("descSource") == "Wikipedia" else g, known)
        if not d["screenshots"]:  # still nothing (delisted games, add-on-only packages): stills from the trailer
            d["screenshots"] = trailer_stills(d["trailers"])
    if not d["hero"] and "hero" not in local and d["screenshots"]:  # no background art anywhere: a screenshot, shown softened
        d["hero"], d["heroSoft"] = d["screenshots"][0]["full"], True
    cache = load("info-cache.json", {})
    # Nothing found: asked again in a minute, then less and less often (6 minutes, half an hour… three days at most), so
    # a game nobody has written about isn't looked up at every start. A lookup made while offline doesn't count.
    prev = cache.get(g["id"]) or {}
    tries = 0 if d["description"] else prev.get("tries", 0) + (0 if NET_DOWN[0] >= started else 1)
    cache[g["id"]] = {"t": time.time(), "d": d, "version": 10, "title": g["title"], **({"wiki": g["wikiPage"]} if g.get("wikiPage") else {}),
                      **({"tries": tries} if tries else {})}
    store("info-cache.json", cache)
    return d


ACH = {}  # game id -> (time, achievements); refreshed after 10 minutes


def achievements(g):
    if g.get("source") == "Emulators":  # ROMs: RetroAchievements
        if not ra_account():
            return None
        hit = ACH.get(g["id"])
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        # no placeholder while it loads: a second request meanwhile (the details screen asks twice) would read it as
        # "no achievements". A failed lookup isn't remembered either, so the next request simply tries again.
        result = ra_progress(g)
        ACH[g["id"]] = (time.time(), result)
        return result
    acc = load("accounts.json", {}).get("steam")
    if not acc or not acc.get("key") or not g.get("appid"):
        return None
    hit = ACH.get(g["id"])
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    q = urllib.parse.urlencode({"appid": g["appid"], "key": acc["key"], "steamid": acc["steamid"]})
    try:
        ach = http_json("https://api.steampowered.com/ISteamUserStats/GetPlayerAchievements/v1/?" + q, timeout=8)["playerstats"].get("achievements") or []
    except Exception:
        ACH[g["id"]] = (time.time(), None)  # failed (often: the game has no stats): don't ask again straight away
        raise
    result = {"done": sum(a.get("achieved", 0) for a in ach), "total": len(ach), "source": "Steam",
              "items": steam_ach_items(g["appid"], acc["key"], ach)} if ach else None
    ACH[g["id"]] = (time.time(), result)
    return result


def steam_icon(url):
    """Steam moved achievement icons; the schema still gives the old address, which is gone for many games."""
    return re.sub(r"^https://[^/]+/steamcommunity/public/images/apps/", "https://shared.cloudflare.steamstatic.com/community_assets/images/apps/", url or "")


def steam_ach_items(appid, key, player):
    """Each Steam achievement with its name, description, icon (grey while locked), unlock time and how many players
    have it. Names and icons come from the game's schema, cached for a month; failing that, just the IDs."""
    def schema():
        q = urllib.parse.urlencode({"appid": appid, "key": key, "l": "english"})
        rows = http_json("https://api.steampowered.com/ISteamUserStats/GetSchemaForGame/v2/?" + q, timeout=8)
        rows = ((rows.get("game") or {}).get("availableGameStats") or {}).get("achievements") or []
        q = urllib.parse.urlencode({"gameid": appid})
        try:
            pct = {a["name"]: float(a["percent"]) for a in http_json(
                "https://api.steampowered.com/ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2/?" + q, timeout=8)
                ["achievementpercentages"]["achievements"]}
        except Exception:
            pct = {}
        return {r["name"]: {"title": r.get("displayName") or r["name"], "desc": r.get("description") or "", "hidden": bool(r.get("hidden")),
                            "icon": r.get("icon", ""), "gray": r.get("icongray", ""), "pct": pct.get(r["name"])} for r in rows}
    try:
        info = ra_cached("steam-ach-cache.json", str(appid), 30, schema)
    except Exception:
        info = {}
    items = []
    for a in player:
        s, got = info.get(a.get("apiname"), {}), bool(a.get("achieved"))
        items.append({"title": s.get("title") or a.get("apiname", ""), "points": 0, "hardcore": False, "rarity": s.get("pct"),
                      "desc": s.get("desc") or ("Hidden achievement" if s.get("hidden") and not got else ""),
                      "earned": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(a["unlocktime"])) if got and a.get("unlocktime") else ("unlocked" if got else ""),
                      "badge": steam_icon((s.get("icon") if got else s.get("gray")) or s.get("icon", ""))})
    return items


# ---------------------------------------------------------------- RetroAchievements (emulated games)
# With a RetroAchievements username and web API key, each ROM is matched to its RetroAchievements game (by the ROM's
# fingerprint like emulators do, else by title) and its details screen shows your progress and the achievement list.
RA_API = "https://retroachievements.org/API/"
RA_MEDIA = "https://media.retroachievements.org"
RA_KEY_PAGE = "https://retroachievements.org/settings"
# our console names -> RetroAchievements system names (theirs vary, e.g. "SNES/Super Famicom", "Mega Drive")
RA_SYSTEM = {"NES": ["NES/Famicom", "NES"], "SNES": ["SNES/Super Famicom", "SNES"], "N64": ["Nintendo 64"], "Game Boy": ["Game Boy"],
             "GBC": ["Game Boy Color"], "GBA": ["Game Boy Advance"], "DS": ["Nintendo DS"], "3DS": ["Nintendo 3DS"], "GameCube": ["GameCube"],
             "Wii": ["Wii"], "Wii U": ["Wii U"], "PS1": ["PlayStation"], "PS2": ["PlayStation 2"], "PSP": ["PlayStation Portable"],
             "Genesis": ["Genesis/Mega Drive", "Mega Drive"], "Saturn": ["Saturn"], "Dreamcast": ["Dreamcast"]}
RA_CART = {"NES", "SNES", "N64", "Game Boy", "GBC", "GBA", "Genesis"}  # whole-file fingerprints (discs and DS need more)


def ra_account():
    return load("accounts.json", {}).get("ra")


RA_CALL = threading.Lock()
RA_LAST = [0.0]


def ra(endpoint, acc=None, **q):
    """One request at a time, a moment apart, retrying when told to slow down: RetroAchievements answers parallel
    requests with "too many requests" (several games' details load together)."""
    acc = acc or ra_account()
    url = RA_API + endpoint + "?" + urllib.parse.urlencode({**q, "y": acc["key"], "z": acc["user"]})
    try:
        got = ra_get(url)
    except NET_ERRORS as e:
        note_account("ra", e, acc["key"])
        raise
    note_account("ra", None, acc["key"])
    return got


def ra_get(url):
    for attempt in range(4):
        with RA_CALL:
            time.sleep(max(0.0, RA_LAST[0] + 0.25 - time.time()))
            try:
                return http_json(url, timeout=15)
            except urllib.error.HTTPError as e:
                if e.code != 429 or attempt == 3:
                    raise
                wait = e.headers.get("Retry-After", "")
                time.sleep(min(10, int(wait)) if wait.isdigit() else 1.5 * (attempt + 1))
            finally:
                RA_LAST[0] = time.time()


RA_LOCK = threading.Lock()  # one download of each list at a time (several games ask together when the helper starts)


def ra_cached(name, key, days, fetch):
    with RA_LOCK:
        cache = load(name, {})
        hit = cache.get(key)
        if hit and time.time() - hit["t"] < days * 86400:
            return hit["d"]
        data = fetch()
        cache = load(name, {})
        cache[key] = {"t": time.time(), "d": data}
        store(name, cache)
        return data


def ra_console_id(system):
    consoles = ra_cached("ra-cache.json", "consoles", 30, lambda: [{"ID": c["ID"], "Name": c["Name"]} for c in ra("API_GetConsoleIDs.php", g=1)])
    by_name = {norm(c["Name"]): c["ID"] for c in consoles}
    return next((by_name[norm(n)] for n in RA_SYSTEM.get(system, [system]) if norm(n) in by_name), None)


def ra_games(console_id):
    return ra_cached("ra-cache.json", f"games-{console_id}", 7, lambda: [
        {"ID": x["ID"], "Title": x["Title"], "Hashes": [h.lower() for h in x.get("Hashes") or []], "Icon": x.get("ImageIcon", "")}
        for x in ra("API_GetGameList.php", i=console_id, f=1, h=1)])


def ra_title_key(title):
    """"Legend of Zelda, The: Ocarina of Time 3D" and "Legend of Zelda The - Ocarina of Time 3D" give the same key."""
    t = re.sub(r"~[^~]*~|\[[^]]*\]|\([^)]*\)", "", metadata_title(title)).lower()
    t = re.sub(r"\b(the|version)\b", " ", t.replace("é", "e"))
    return re.sub(r"[^a-z0-9]", "", t)


def ra_fingerprint(path, system, exts):
    """MD5 of a cartridge ROM the way RetroAchievements hashes it (copier/iNES headers skipped, N64 in big-endian order)."""
    import hashlib
    import zipfile
    if system not in RA_CART or not os.path.isfile(path) or os.path.getsize(path) > 96 * 1024 * 1024:
        return None
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            member = next((m for m in z.infolist() if os.path.splitext(m.filename)[1].lower() in exts and m.file_size <= 96 * 1024 * 1024), None)
            if not member:
                return None
            data = z.read(member)
    elif path.lower().endswith(".7z"):
        return None
    else:
        with open(path, "rb") as f:
            data = f.read()
    if system == "NES" and data[:4] == b"NES\x1a":
        data = data[16:]
    elif system == "SNES" and len(data) % 1024 == 512:
        data = data[512:]
    elif system == "N64" and data[:1] == b"\x37":      # .v64: byte-swapped
        import array
        words = array.array("H", data[:len(data) // 2 * 2])  # (swapped in place: a 64 MB game stays 64 MB in memory)
        words.byteswap()
        data = words.tobytes()
    elif system == "N64" and data[:1] == b"\x40":      # .n64: little-endian words
        import array
        words = array.array("I", data[:len(data) // 4 * 4])
        words.byteswap()
        data = words.tobytes()
    return hashlib.md5(data).hexdigest()


def ra_game_for(g):
    """The RetroAchievements game for a ROM (0 = none); remembered per game."""
    matches = load("ra-match.json", {})
    if g["id"] in matches:
        return matches[g["id"]]
    system = g.get("system") or g.get("group")
    cid = ra_console_id(system)
    found = 0
    if cid:
        games = ra_games(cid)
        L = g.get("launch") or {}
        try:
            fp = ra_fingerprint(L.get("rom", ""), system, set((system_info(system) or {}).get("exts") or []))
        except (OSError, ValueError, RuntimeError):
            fp = None
        hit = next((x for x in games if fp and fp in x["Hashes"]), None)
        if not hit:  # by name: main sets only (not hacks or bonus subsets); "Pokémon HeartGold | Pokémon SoulSilver" matches either
            want = ra_title_key(g["title"])
            hit = next((x for x in games if not x["Title"].startswith("~") and "[Subset" not in x["Title"]
                        and want in {ra_title_key(part) for part in x["Title"].split("|")}), None)
        found = hit["ID"] if hit else 0
    with RA_LOCK:
        matches = load("ra-match.json", {})
        matches[g["id"]] = found
        store("ra-match.json", matches)
    return found


def ra_progress(g):
    acc = ra_account()
    game_id = ra_game_for(g) if acc else 0
    if not game_id:
        return None
    d = ra("API_GetGameInfoAndUserProgress.php", acc, g=game_id, u=acc.get("ulid") or acc["user"])
    items = sorted((d.get("Achievements") or {}).values(), key=lambda a: (not a.get("DateEarned"), a.get("DisplayOrder") or 0))
    return {"done": d.get("NumAwardedToUser") or 0, "total": d.get("NumAchievements") or len(items), "source": "RetroAchievements",
            "items": [{"title": a.get("Title", ""), "desc": a.get("Description", ""), "points": a.get("Points") or 0,
                       "earned": a.get("DateEarnedHardcore") or a.get("DateEarned") or "", "hardcore": bool(a.get("DateEarnedHardcore")),
                       "badge": f"{RA_MEDIA}/Badge/{a.get('BadgeName')}{'' if a.get('DateEarned') else '_lock'}.png"} for a in items]}


def fill_metacritic(g):
    """Adds the Metacritic score to a game's saved details when they don't have one yet (saved before it was shown): only the
    score is asked for (Steam's page, then Metacritic's own), not the whole details lookup again."""
    hit = load("info-cache.json", {}).get(g["id"])
    if not hit or "metacritic" in hit.get("d", {}) or g.get("isFolder") or g.get("source") == "Emulators":
        return
    score = None
    appid = steam_appid_for(g) if g.get("appid") else None
    if appid:
        try:
            score = steam_store_info(appid).get("metacritic")
        except Exception:
            return  # Steam couldn't be asked: the next start tries again
    if not score:
        score = metacritic_score(g["title"])
        if score is None:
            return
    cache = load("info-cache.json", {})
    if g["id"] in cache and "metacritic" not in cache[g["id"]].get("d", {}):
        cache[g["id"]]["d"]["metacritic"] = score or None
        store("info-cache.json", cache)


def warm_details():
    """After startup, quietly fetch details for games not cached yet (most recently played first), so details open instantly."""
    WIKI_BG.on = True  # (its Wikipedia requests step aside for anything someone's waiting on)
    time.sleep(5)
    wait_for_setup()
    try:
        all_news()  # so the News page opens instantly
    except Exception:
        pass
    for g in sorted(STATE["games"], key=lambda x: -(x.get("lastPlayed") or 0)):
        if info_fresh(load("info-cache.json", {}).get(g["id"]), g):
            continue
        try:
            appid = steam_appid_for(g) if g.get("appid") or config()["onlineCovers"] else None
            remote_info(g, appid, local_steam_art(g, appid))
        except Exception:
            pass
        time.sleep(1.5)  # gentle on Steam / Wikipedia rate limits
    if config()["onlineCovers"]:  # then the Metacritic score for games whose details were saved without one
        for g in sorted(STATE["games"], key=lambda x: -(x.get("lastPlayed") or 0)):
            try:
                had = "metacritic" in load("info-cache.json", {}).get(g["id"], {}).get("d", {})
                fill_metacritic(g)
                if not had:
                    time.sleep(1.5)
            except Exception:
                pass


def game_details(g):
    """Everything the details screen shows except news (fetched separately so the screen fills in at once)."""
    cfg = config()
    look = g
    appid = steam_appid_for(look) if g.get("appid") or (cfg["onlineCovers"] and not g.get("isFolder")) else None
    local = local_steam_art(g, appid)
    ach_f = POOL.submit(achievements, g)
    d = dict(remote_info(look, appid, local))
    raw = d.get("genres") or []  # Wikipedia gives "racing video game"; show "Racing"
    d["genres"] = list(dict.fromkeys((tidy_genres([x]) or [(lambda y: y[:1].upper() + y[1:])(re.sub(r"\s+video games?$", "", x, flags=re.I))])[0] for x in raw))
    d["hero"] = local.get("hero") or d.get("hero", "")
    d["heroSoft"] = bool(d.get("heroSoft")) and not local.get("hero")
    d["logo"] = local.get("logo") or d.get("logo", "")
    custom = load("overrides.json", {}).get(g["id"], {}).get("hero")
    if custom and os.path.isfile(os.path.join(ART_DIR, custom)):  # background the user picked
        d["hero"] = detail_art(f"{safe_name(g['id'])}-customhero", os.path.join(ART_DIR, custom))
        d["heroSoft"] = False
    custom_logo = load("overrides.json", {}).get(g["id"], {}).get("logo")
    if custom_logo and os.path.isfile(os.path.join(ART_DIR, custom_logo)):
        d["logo"] = detail_art(f"{safe_name(g['id'])}-customlogo", os.path.join(ART_DIR, custom_logo))
    try:  # don't hold the screen up for Steam's achievements service; the UI asks again if it isn't ready
        d["achievements"], d["achPending"] = ach_f.result(timeout=0.25), False
    except Exception:
        d["achievements"], d["achPending"] = None, not ach_f.done()
    news = NEWS.get(g["id"])
    d["news"] = news[1] if news and time.time() - news[0] < 1800 else None
    if g.get("source") == "Emulators":
        d["raConnected"] = bool(ra_account())
    DETAILS[g["id"]] = (time.time(), d)  # (the online addresses: the home background keeps its own copy of the hero)
    return {**d, "hero": web_art(d.get("hero"), cfg, "hero"), "logo": web_art(d.get("logo"), cfg, "logo")}


def all_news():
    """News from your Steam games (most recently played first), merged newest first, for the News page."""
    games = [g for g in STATE["games"] if g.get("appid") and not g.get("hidden")]
    games.sort(key=lambda g: (-(g.get("lastPlayed") or 0), not g["installed"], g["title"]))
    failed = []
    results = list(POOL.map(lambda g: (g, game_news(g, failed)), games[:30]))
    items = [{**n, "game": g["title"], "gameId": g["id"], "cover": g["cover"]} for g, news in results for n in news[:4]]
    items.sort(key=lambda n: -n["date"])
    return items[:80], bool(failed) and not items  # (nothing at all and asks that failed: offline, not "no news")


# ---------- What's new: this app's own releases, for the News page ----------
WHATS_NEW = {"at": 0.0, "items": None, "error": ""}


def markdown_inline(text):
    """Markdown's inline marks taken out: the page shows plain text."""
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)  # pictures are blocks of their own
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)  # [text](link) -> text
    t = re.sub(r"(\*\*|__)(.+?)\1", r"\2", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"\1", t)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    return tidy(html.unescape(t))


def markdown_blocks(md):
    """A release's notes (Markdown) as the plain blocks the reader shows, like a Steam post's."""
    blocks, para = [], []

    def flush():
        if para:
            text = markdown_inline(" ".join(para))
            if text:
                blocks.append({"t": "p", "text": text})
            para.clear()
    for line in (md or "").replace("\r\n", "\n").split("\n"):
        s = line.strip()
        img = re.fullmatch(r"!\[[^\]]*\]\((https://[^\s)]+)[^)]*\)", s)
        head = re.match(r"#{1,6}\s+(.*)", s)
        item = re.match(r"(?:[-*+]|\d+[.)])\s+(.*)", s)
        if not s or re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            flush()
        elif img:
            flush()
            blocks.append({"t": "img", "src": img.group(1)})
        elif head:
            flush()
            if markdown_inline(head.group(1)):
                blocks.append({"t": "h", "text": markdown_inline(head.group(1))})
        elif item:
            flush()
            if markdown_inline(item.group(1)):
                blocks.append({"t": "li", "text": markdown_inline(item.group(1))})
        elif blocks and blocks[-1]["t"] == "li" and not para and line[:1] in (" ", "\t"):  # an item carried on to the next line
            blocks[-1]["text"] = tidy(blocks[-1]["text"] + " " + markdown_inline(s))
        else:
            para.append(s)
    flush()
    return blocks[:150]


def release_date(text):
    try:
        import calendar
        return calendar.timegm(time.strptime(text or "", "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return 0


def in_app_notes(md):
    """A release's notes as the app shows them: without the section on downloading it, which someone reading this has done."""
    out, skip = [], False
    for b in markdown_blocks(md):
        if b["t"] == "h":
            skip = bool(re.match(r"(download|install(ing|ation)?)\b", b["text"], re.I))
        if not skip:
            out.append(b)
    return out


def release_summary(blocks):
    """The first lines of a release's notes, for its card."""
    text = " ".join(b["text"] for b in blocks if b["t"] in ("p", "li"))
    return text[:280] + ("…" if len(text) > 280 else "")


def whats_new():
    """This app's releases, newest first, from its GitHub page: asked for at most once an hour, and the last answer kept
    (with GitHub's ETag) for when it can't be reached."""
    if WHATS_NEW["items"] is not None and time.time() - WHATS_NEW["at"] < 3600:
        return WHATS_NEW["items"], WHATS_NEW["error"]
    saved = load("whatsnew.json", {})
    headers = {"Accept": "application/vnd.github+json", "User-Agent": UA}
    if saved.get("etag") and saved.get("releases") is not None:
        headers["If-None-Match"] = saved["etag"]
    releases, error = saved.get("releases"), ""
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{UPDATE_REPO}/releases?per_page=100", headers=headers)
        with urllib.request.urlopen(req, timeout=15) as r:
            releases = [{"version": str(x.get("tag_name") or "").lstrip("vV"), "name": str(x.get("name") or ""), "notes": str(x.get("body") or ""),
                         "date": release_date(x.get("published_at")), "page": str(x.get("html_url") or "")}
                        for x in json.loads(r.read().decode("utf-8")) if not x.get("draft") and not x.get("prerelease")]
            store("whatsnew.json", {**load("whatsnew.json", {}), "etag": r.headers.get("ETag", ""), "releases": releases})
    except urllib.error.HTTPError as e:
        if e.code != 304:
            error = T("GitHub didn't answer just now") if releases else T("Couldn't reach GitHub ({code})", code=e.code)
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        error = "" if releases else T("Couldn't reach GitHub. Check the internet connection")
    items = []
    for x in releases or []:
        if not x.get("version"):
            continue
        key, mine, body = version_key(x["version"]), version_key(VERSION), in_app_notes(x["notes"])
        items.append({"version": x["version"], "title": x["name"] or f"Ultra Front End {x['version']}", "date": x["date"], "page": x["page"],
                      "summary": release_summary(body), "body": body,
                      "image": next((b["src"] for b in body if b["t"] == "img"), ""),  # its own picture: the first in its notes
                      "state": "installed" if key == mine else "update" if key > mine else ""})
    items.sort(key=lambda n: version_key(n["version"]), reverse=True)
    # an answer is kept an hour; nothing at all (offline at start-up, say) only a minute, so it's asked again soon
    WHATS_NEW.update(at=time.time() - (0 if releases else 3540), items=items, error=error)
    return items, error


def whats_new_unseen():
    """Whether this version's notes are still to be read: once it has updated itself. A first start just notes the version."""
    saved = load("whatsnew.json", {})
    if not saved.get("seen"):
        store("whatsnew.json", {**saved, "seen": VERSION})
        return False
    return version_key(saved["seen"]) < version_key(VERSION)


def game_news(g, failed=None):
    """A game's news, kept half an hour. A failed ask isn't kept; `failed` (a list) is told, so "couldn't reach Steam" can be told from "no news"."""
    hit = NEWS.get(g["id"])
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    appid = steam_appid_for(g) if g.get("source") != "Emulators" and (g.get("appid") or config()["onlineCovers"]) else None
    try:
        news = steam_news(appid) if appid else []
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
        if failed is not None:
            failed.append(g["id"])
        return []
    NEWS[g["id"]] = (time.time(), news)
    return news


# ---------- cloud and streaming services (Windows, each off until switched on in Settings) ----------
# Moonlight (the open game-streaming client, streams from another PC) isn't bundled or downloaded: it is found where its installer
# puts it, else by its entry in Windows' installed-programs list. It starts with no arguments: it has no documented switch for
# opening its own screen fullscreen, and it is never given a host (it keeps its own hosts and pairing).
MOONLIGHT_DIRS = [os.path.join(os.environ.get(v, ""), p) for v, p in (("ProgramFiles", "Moonlight Game Streaming"), ("ProgramFiles(x86)", "Moonlight Game Streaming"),
                                                                       ("LOCALAPPDATA", r"Programs\Moonlight Game Streaming"))]


def moonlight_exe():
    """Moonlight's program if it is installed on this PC, else None."""
    dirs = list(MOONLIGHT_DIRS)
    try:
        dirs += [p["location"] for p in installed_programs() if p["location"] and re.match(r"moonlight\b", p["name"], re.I)]
    except Exception:
        pass
    return next((exe for exe in (os.path.join(d, "Moonlight.exe") for d in dirs) if os.path.isabs(exe) and os.path.isfile(exe)), None)


# (setting, id, title, the official app's usual place (or a function that finds it) or None, the website used without it or None)
CLOUD = (
    ("cloudMoonlight", "cloud-moonlight", "Moonlight", moonlight_exe, None),
    ("cloudGeforce", "cloud-geforcenow", "GeForce NOW", ("LOCALAPPDATA", r"NVIDIA Corporation\GeForceNOW\CEF\GeForceNOW.exe"), "https://play.geforcenow.com/"),
    ("cloudXbox", "cloud-xbox", "Xbox Cloud Gaming", None, "https://www.xbox.com/play"),
    ("cloudPs", "cloud-psremoteplay", "PS Remote Play", ("ProgramFiles(x86)", r"Sony\PS Remote Play\RemotePlay.exe"), "https://remoteplay.dl.playstation.net/remoteplay/"),
)


def scan_cloud(cfg):
    """An entry for each service switched on: its app if it's installed, else its website in the usual browser (for PS
    Remote Play, which has no web version, the page to get the app from)."""
    found = []
    for option, game_id, title, app, site in CLOUD:
        if not cfg.get(option):
            continue
        exe = (app() or "") if callable(app) else os.path.join(os.environ.get(app[0], ""), app[1]) if app else ""
        if not site and not (os.path.isabs(exe) and os.path.isfile(exe)):  # (an app with no website: an entry only while it is installed)
            continue
        launch = {"type": "exe", "exe": exe, "args": []} if os.path.isabs(exe) and os.path.isfile(exe) else {"type": "uri", "uri": site}
        found.append({"id": game_id, "title": title, "group": "Cloud", "source": "Cloud", "installed": True,
                      "minutes": 0, "lastPlayed": 0, "cover": "", "launch": launch})
    return found


# ---------------------------------------------------------------- library scan
STATE = {"games": [], "byId": {}, "errors": [], "problems": {}, "counts": {}, "scanned": 0}
SCAN_LOCK = threading.Lock()
# How far a scan has got, for the app's progress window (a big batch of ROMs can take a while to read and find covers for):
# phase "games" counts files read, phase "covers" counts covers looked up online
SCAN_PROG = {"active": False, "phase": "", "done": 0, "total": 0, "started": 0.0}


def scan_progress():
    p = SCAN_PROG
    return {"active": p["active"], "phase": p["phase"], "done": min(p["done"], p["total"]), "total": p["total"],
            "seconds": round(time.time() - p["started"], 1) if p["active"] else 0}


def scan_step(n=1):
    SCAN_PROG["done"] += n


def scan(only_if_never=False):
    with SCAN_LOCK:
        if only_if_never and STATE["scanned"]:  # pages that asked during the first scan get its result, not a scan each
            return
        SCAN_PROG.update(active=True, phase="games", done=0, total=0, started=time.time())
        try:
            scan_all()
        finally:
            SCAN_PROG.update(active=False, phase="")


def copy_key(title):
    """A title as the same game owned on two stores is matched by: no case, punctuation, trademark signs or spaces (letters
    of any script stay: "Метро" isn't "Сталкер")."""
    return re.sub(r"[\W_]", "", re.sub(r"[™®©]", "", title.lower()))


COPY_FIELDS = ("favorite", "hidden", "collections", "status", "cover", "hero", "logo")  # what a game's overrides keep for all its copies
STATUSES = ("want", "playing", "finished", "dropped")  # a game's completion status: Want to play, Playing, Finished, Dropped. Only ever set by the person
FILTERS_LOCK = threading.Lock()
FILTER_NAME_MAX, FILTERS_MAX = 40, 30
FILTER_ONE = {"installed": ("yes", "no"), "played": ("yes", "never")}  # a choice of two (Installed only / Not installed, Played / Never played)
FILTER_MANY = {"status": 4, "source": 24, "collection": 24}  # a list of values (any of them matches), and the most each may hold


def clean_filters(raw):
    """The Library's saved filters, checked: a list of at most 30, each {name (1 to 40 characters, no two alike), then at
    least one of installed, played, favourites, status[], source[], collection[]}. Anything else is refused with a plain
    sentence, so a filters.json (or a request, or a backup) can never hold a key or value the page doesn't know."""
    if not isinstance(raw, list):
        raise ValueError(T("That saved filter isn't valid"))
    if len(raw) > FILTERS_MAX:
        raise ValueError(T("Saved filters: at most {n}", n=FILTERS_MAX))
    out, names = [], set()
    for f in raw:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str):
            raise ValueError(T("That saved filter isn't valid"))
        name = " ".join(f["name"].split())
        if not name or len(name) > FILTER_NAME_MAX:
            raise ValueError(T("A filter's name takes 1 to {n} characters", n=FILTER_NAME_MAX))
        if name.lower() in names:
            raise ValueError(T("There is already a filter called {name}", name=name))
        names.add(name.lower())
        one = {"name": name}
        for k, v in f.items():
            if k == "name":
                continue
            if k in FILTER_ONE and v in FILTER_ONE[k]:
                one[k] = v
            elif k == "favourites" and v is True:
                one[k] = True
            elif k in FILTER_MANY and isinstance(v, list) and 1 <= len(v) <= FILTER_MANY[k] \
                    and all(isinstance(x, str) and 1 <= len(x) <= (40 if k == "collection" else 60) for x in v) and len(set(v)) == len(v) \
                    and (k != "status" or all(x in STATUSES for x in v)):
                one[k] = list(v)
            else:
                raise ValueError(T("That saved filter isn't valid"))
        if len(one) < 2:
            raise ValueError(T("That saved filter isn't valid"))
        out.append(one)
    return out


def saved_filters():
    try:
        return clean_filters(load("filters.json", []))
    except ValueError:
        return []  # (a damaged file reads as none; the next save writes a good one)


FIRST_SEEN_LOCK = threading.Lock()


def note_first_seen(games):
    """When each game first showed up in this profile's library, kept in first-seen.json as {game id: time}, for the
    Library's "Recently added" order. The first scan (no file yet) can't know: a game already there gets the time its file
    arrived when that is known (ROMs), else 0, which sorts after every game seen from then on. A game that is new on a
    later scan is stamped with that moment. A game's grouped copies count as one: the earliest known. Sets g["firstSeen"]."""
    try:
        with FIRST_SEEN_LOCK:
            seen = load("first-seen.json", None)
            first = not isinstance(seen, dict)
            seen = {} if first else seen
            now, changed = int(time.time()), first
            for g in games.values():
                ids = [c["id"] for c in g.get("copies") or ()] or [g["id"]]
                for i in ids:
                    if i not in seen:
                        seen[i] = int(g.get("added") or 0) if first else int(g.get("added") or now)
                        changed = True
                g["firstSeen"] = min([seen[i] for i in ids if seen.get(i)] or [0])
            if changed:
                store("first-seen.json", seen)
    except (OSError, ValueError, TypeError):
        pass


def group_copies(games, cfg):
    """A PC game owned on several stores shows once: one entry with copies [{id, source, installed}]. Copies have the same
    copy_key title and each a different source; emulated and cloud games are never grouped, nor one the user renamed, nor
    a title two entries of one source share (Prey 2006 and 2017): a game merged by mistake is hidden, a duplicate only shown
    twice. The entry shown is the copy chosen in "Play from", else the installed one (of several, the last played), else the
    one with the most play time (a tie: the first found). It carries the sum of the play time and the latest last-played.
    Favourite, hidden, collections and custom art are kept against the shown copy: when another copy becomes the shown one
    they move across here, so writing to the shown copy's id is always the whole game's."""
    if not cfg.get("groupCopies", True):
        return
    with OVERRIDES_LOCK:
        overrides, changed, same = load("overrides.json", {}), False, {}
        for g in games.values():
            if g.get("source") not in ("Emulators", "Cloud") and not g.get("isFolder") and not (overrides.get(g["id"]) or {}).get("title"):
                same.setdefault(copy_key(g["title"]), []).append(g)
        for key, found in same.items():
            # two listings of one game on the same store (Steam's two entries for an older game) show once, as before:
            # the installed one, else the one played most. Two installed from one store are two games sharing a name.
            for c in sorted(found, key=lambda c: (c["installed"], c["minutes"], c["lastPlayed"]), reverse=True) if key else []:
                keep = next((k for k in found if k is not c and k.get("source") == c.get("source")
                             and (k["installed"], k["minutes"], k["lastPlayed"]) >= (c["installed"], c["minutes"], c["lastPlayed"])), None)
                if keep and not (c["installed"] and keep["installed"]):
                    keep["minutes"], keep["lastPlayed"] = max(keep["minutes"], c["minutes"]), max(keep["lastPlayed"], c["lastPlayed"])
                    found.remove(c)
                    del games[c["id"]]
            if not key or len(found) < 2 or len({c.get("source") for c in found}) < len(found):
                continue
            pick, installed = (overrides.get("group:" + key) or {}).get("playFrom"), [c for c in found if c["installed"]]
            shown = next((c for c in found if c["id"] == pick), None) or (
                max(installed, key=lambda c: c["lastPlayed"]) if installed else max(found, key=lambda c: c["minutes"]))
            mine = overrides.get(shown["id"]) or {}
            for c in found:
                theirs = overrides.get(c["id"]) or {}
                for f in [f for f in COPY_FIELDS if c is not shown and f in theirs]:
                    if f == "collections":
                        mine[f] = mine.get(f, []) + [n for n in theirs[f] if n not in mine.get(f, [])]
                    elif f in mine and f in ("cover", "hero", "logo"):
                        continue  # the shown copy has art of its own: the other's stays with it
                    else:
                        mine[f] = theirs[f]
                        if f == "cover" and "coverStill" in theirs:
                            mine["coverStill"] = theirs.pop("coverStill")
                    theirs.pop(f)
                    changed = True
                if c is not shown and not theirs:
                    overrides.pop(c["id"], None)
            if mine:
                overrides[shown["id"]] = mine
            shown["copies"] = [{"id": c["id"], "source": c.get("source"), "installed": c["installed"]} for c in found]
            shown["minutes"], shown["lastPlayed"] = sum(c["minutes"] for c in found), max(c["lastPlayed"] for c in found)
            for c in found:
                if c is not shown:
                    del games[c["id"]]
        if changed:
            store("overrides.json", overrides)


def scan_all():
    cfg, accounts, gen = config(), load("accounts.json", {}), PROFILE["gen"]
    if setup_pending():  # no online cover lookups before setup is done: finishing it scans again (see /api/profile)
        cfg = {**cfg, "onlineCovers": False}
    ART_SEEN.clear()
    games, errors, counts, problems = {}, [], {}, {}

    of_account = {"Steam account": "steam", "Epic account": "epic"}  # the sources that are an account's: each tells its row in Settings

    def problem(label, key, e, stale=False):
        """Notes why a source failed, as a plain sentence for the lists (and the account's row in Settings)."""
        kind, text = fail_text(label.split()[0], e) if isinstance(e, NET_ERRORS) or label in of_account else ("error", str(e))
        errors.append(f"{Tv(label)}: {text}")  # (the label stays English: it is the source's key)
        problems[key or label] = {"kind": kind, "text": text}
        if label in of_account:
            note_account(of_account[label], e, stale=stale)

    def add(label, fn, key=None):
        try:
            found = fn()
        except StaleScan as s:  # couldn't ask, but the last good list stands in so the library doesn't shrink
            found = s.games
            problem(label, key, s.cause, True)
        except Exception as e:  # one broken source shouldn't hide the rest
            problem(label, key, e)
            return
        else:
            if label in of_account:
                note_account(of_account[label])
        counts[key or label] = len(found)
        for g in found:
            old = games.get(g["id"])
            if old and g.get("shortcut"):  # a Steam shortcut to a game Steam has listed: Steam's entry stays as it is
                continue
            if old:  # e.g. Steam account + local install: keep install state and best stats
                g["launch"] = (g if g["installed"] else old)["launch"]
                g["installed"] = g["installed"] or old["installed"]
                g["minutes"] = max(g["minutes"], old["minutes"])
                g["lastPlayed"] = max(g["lastPlayed"], old["lastPlayed"])
                if g["cover"].startswith("http") and not old["cover"].startswith("http"):
                    g["cover"] = old["cover"]
            games[g["id"]] = g

    if (accounts.get("steam") or {}).get("key"):  # (one linked to this PC's Steam has none: the installed games below carry its play time)
        add(N("Steam account"), lambda: scan_steam_account(accounts["steam"]))
    if cfg["steamLocal"]:
        add(N("Steam (installed)"), scan_steam_local)
    add(N("Cloud"), lambda: scan_cloud(cfg))
    if any(cfg.get(p + "Local", True) for p in SERVICE_SCANS):
        try:
            programs = installed_programs()
        except Exception as e:
            programs = []
            errors.append(T("Installed programs: {error}", error=e))
        for prov, fn in (("ea", scan_ea), ("ubisoft", scan_ubisoft), ("gog", scan_gog), ("battlenet", scan_battlenet), ("rockstar", scan_rockstar),
                         ("amazon", scan_amazon), ("xbox", scan_xbox)):
            if cfg.get(prov + "Local", True):
                add(f"{LOCAL_PROVIDERS[prov]} (installed)", lambda fn=fn: fn(programs, cfg))
    if "epic" in accounts:
        add(N("Epic account"), lambda: scan_epic(accounts))
    for lib in cfg["libraries"]:
        add(lib["name"], lambda lib=lib: scan_library(lib, cfg), "lib:" + lib["id"])
    root = cfg.get("romRoot")
    if root and os.path.isdir(root):  # ROMs folder: every platform subfolder is a library
        for sub in sorted(os.listdir(root)):
            path = os.path.join(root, sub)
            if not os.path.isdir(path):
                continue
            s = detect_system(path)
            emu = cfg.get("emulators", {}).get(s["system"], {})
            lib = {"type": "roms", "path": path, "name": s["system"], "emulator": emu.get("path", ""), "args": emu.get("args"),
                   "exts": s["exts"], "thumbs": s["thumbs"]}
            add(f"ROMs/{s['system']}", lambda lib=lib: scan_library(lib, cfg))
    elif root:
        errors.append(T("ROMs folder {folder} isn't available", folder=root))

    remote = [g for g in games.values() if g.get("appid") and g["cover"].startswith(STEAM_CDN.split("{")[0])]
    if remote and not setup_pending():  # asks Steam's store about each of them: held until the setup guide is finished
        art = steam_store_art([g["appid"] for g in remote])
        for g in remote:
            g["cover"] = art.get(g["appid"]) or g["cover"]

    log, sessions, fixed = load("playlog.json", {}), load("sessions.json", []), False
    for g in games.values():
        p = log.get(g["id"])
        if p:
            if "seconds" not in p:  # a log from before 1.2.7: counted again from its sessions, once
                p["minutes"], fixed = played_seconds(p, g["id"], sessions) // 60, True
            g["lastPlayed"] = max(g["lastPlayed"], p.get("lastPlayed", 0))
            g["minutes"] = max(g["minutes"], p.get("minutes", 0))
    if fixed:
        store("playlog.json", log)
    group_copies(games, cfg)
    for game_id, o in load("overrides.json", {}).items():  # artwork the user picked
        g, f = games.get(game_id), o.get("cover") and os.path.join(ART_DIR, o["cover"])
        if g and f and os.path.isfile(f):
            still = o.get("coverStill") and os.path.join(ART_DIR, o["coverStill"])
            if still and os.path.isfile(still):
                g["cover"] = local_art(game_id, still)
                if light_anim(f):  # animated once its light copy is made (asked for here if it isn't)
                    g["coverAnim"] = local_art(game_id + "--anim", f)
            else:
                g["cover"] = local_art(game_id, f)
            g["custom"] = True
        if g and o.get("hero") and os.path.isfile(os.path.join(ART_DIR, o["hero"])):
            g["customHero"] = True
        if g and o.get("appPath"):
            g["launch"] = {"type": "exe", "exe": o["appPath"], "args": []}
            g["appPath"] = o["appPath"]
            g["installed"] = True
        if g and o.get("logo") and os.path.isfile(os.path.join(ART_DIR, o["logo"])):
            g["customLogo"] = True
        if g and o.get("hidden"):
            g["hidden"] = True
        if g and o.get("title"):
            g["renameTo"] = o["title"]  # applied after the duplicate merge below, which goes by the game's own name
        if g and o.get("wiki"):
            g["wikiPage"] = o["wiki"]  # the Wikipedia article picked for it when it was renamed
        if g and o.get("favorite"):
            g["favorite"] = True
        if g and o.get("collections"):
            g["collections"] = o["collections"]
        if g and o.get("status") in STATUSES:
            g["status"] = o["status"]
    need = [g for g in games.values() if not g["cover"] and not g.get("isFolder")]
    SCAN_PROG.update(phase="covers", done=0, total=len(need) if cfg["onlineCovers"] and ("sgdb" in accounts or any(g.get("fallbackCover") for g in need)) else 0)
    if cfg["onlineCovers"] and "sgdb" in accounts:
        try:
            sgdb_fill_missing(accounts["sgdb"]["key"], list(games.values()))
        except Exception as e:  # SteamGridDB only fills in missing covers: unreachable is not worth a warning
            if not offline(e):
                errors.append("SteamGridDB: " + (fail_text("SteamGridDB", e)[1] if isinstance(e, NET_ERRORS) else str(e)))
    for g in games.values():
        if not g["cover"] and g.get("fallbackCover"):
            g["cover"] = libretro_cover(g) or g["fallbackCover"]
            scan_step()

    # A game found by a launcher (EA app, Ubisoft, Battle.net) and again in a games folder added by hand is the same
    # game: keep the launcher's entry (it starts through the launcher) with the better playtime of the two.
    folders = {os.path.normcase(os.path.normpath(g["folder"])): g for g in games.values() if g.get("folder")}
    for game_id, g in list(games.items()):
        exe = os.path.normcase((g.get("launch") or {}).get("exe", ""))
        owner = not g.get("folder") and exe and next((o for f, o in folders.items() if exe.startswith(f + os.sep)), None)
        if owner:
            owner["minutes"], owner["lastPlayed"] = max(owner["minutes"], g["minutes"]), max(owner["lastPlayed"], g["lastPlayed"])
            del games[game_id]
    for g in games.values():
        if g.get("renameTo"):
            g["title"], g["renamed"] = g.pop("renameTo"), True
    if cfg["onlineCovers"]:  # Steam's cover for a game that is on Steam too, from the answers kept (see steam_cover_pass)
        apply_steam_covers(games.values())
    for k in [k for k in ART if k not in ART_SEEN]:
        ART.pop(k, None)
    if gen != PROFILE["gen"]:  # the profile changed while this ran: the scan the switch started tells the new one's library
        return
    note_first_seen(games)
    STATE.update(games=list(games.values()), byId=games, errors=errors, problems=problems, counts=counts, scanned=time.time())
    try:
        adopt_steam_installs()
    except Exception:
        log_error()
    if cfg["onlineCovers"]:  # (never during setup: cfg says off then) asks Steam about what is still without a cover, in the background
        threading.Thread(target=steam_cover_pass, daemon=True).start()
    sync_systems(counts)


# ---------------------------------------------------------------- watching for new games
# Games dropped into the ROMs folder (or any game folder library) show up by themselves: a cheap fingerprint of the
# folders (names, sizes, times) is taken every few seconds, and once it changes and then holds still (so a big ISO has
# finished copying) the library is rescanned. The app sees the new "scanned" time on its next ping and reloads.
WATCH_SKIP = {"media", "covers", "boxart", "images", "screenshots", "saves", "states"}


def fingerprint(path, depth, out, files=True):
    bios = "bios" in os.path.normcase(path).split(os.sep)  # BIOS files can have any extension: all count but the README
    try:
        with os.scandir(path) as it:
            for e in it:  # on Windows the size and time come with the listing, so this costs no extra disk reads
                if e.is_dir(follow_symlinks=False):
                    out.append((e.path,))
                    if depth > 1 and e.name.lower() not in WATCH_SKIP:
                        fingerprint(e.path, depth - 1, out, files)
                elif files and (os.path.splitext(e.name)[1].lower() not in NOT_ROM or bios and e.name.lower() != "readme.txt"):  # saves and art don't count
                    st = e.stat()
                    out.append((e.path, st.st_size, st.st_mtime_ns))
    except OSError:
        pass


def folder_snapshot():
    cfg, out = config(), []
    if cfg.get("romRoot"):
        fingerprint(cfg["romRoot"], 5, out)
    for lib in cfg["libraries"]:
        if lib["type"] == "pc":  # one folder per game: only new or removed game folders matter, not what's inside
            fingerprint(lib["path"], 1, out, files=False)
            try:  # and the shortcuts directly in it
                out += sorted(os.path.join(lib["path"], f) for f in os.listdir(lib["path"]) if f.lower().endswith((".lnk", ".url")))
            except OSError:
                pass
        elif lib["type"] not in ("game", "folder", "link"):  # (a folder tile doesn't change with what's in it: a big movies folder isn't walked)
            fingerprint(lib["path"], 4, out)
    return sorted(out)


def in_use(path):
    """True while another program has the file open, e.g. it's still being copied in. Windows doesn't always show a
    copied file's size growing in the folder listing, so the listing alone can't tell when a copy is done."""
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = ctypes.c_void_p
    # read access, no sharing: fails while anyone else has it open
    h = k32.CreateFileW(path, 0x80000000, 0, None, 3, 0x80, None)
    if h is None or h == ctypes.c_void_p(-1).value:
        return ctypes.get_last_error() == 32  # sharing violation
    k32.CloseHandle(ctypes.c_void_p(h))
    return False


MOVING = [False]  # a move into C:/Ultra-Front-End is under way: the folders aren't looked through meanwhile


def watch_folders():
    last, pending = folder_snapshot(), None
    while True:
        time.sleep(4)
        if MOVING[0]:
            continue
        snap = folder_snapshot()
        if snap == last:
            pending = None
            continue
        new_files = [e[0] for e in set(snap) - set(last) if len(e) == 3]
        if snap == pending and not any(in_use(f) for f in new_files):  # changed, then settled, and nothing's still copying
            try:
                scan()
            except Exception as e:
                print("rescan failed:", e)
            apply_soon()  # a BIOS file dropped in: set its emulator up
            last, pending = snap, None
        else:
            pending = snap


# Genres from Steam ("Racing") and Wikipedia ("racing video game") folded into one set for the library's categories.
GENRES = [("Racing", r"racing|kart"), ("RPG", r"role.playing|\brpg\b"), ("Platformer", r"platform"), ("Shooter", r"shooter|\bfps\b"),
          ("Fighting", r"fighting|beat .em up|brawler"), ("Sports", r"sport"), ("Simulation", r"simulat"), ("Strategy", r"strategy|tactic"),
          ("Puzzle", r"puzzle|maze"), ("Party", r"party"), ("Horror", r"horror"), ("Adventure", r"adventure"), ("Action", r"action"),
          ("Multiplayer", r"massively multiplayer|\bmmo"), ("Indie", r"indie"), ("Casual", r"casual")]


def tidy_genres(raw):
    out = []
    for name, pat in GENRES:
        if any(re.search(pat, x, re.I) for x in raw or []) and name not in out:
            out.append(name)
    return out


def public_games():
    cfg, info, modes, opts = config(), load("info-cache.json", {}), load(GAME_DISPLAY, {}), launch_opts_all()
    return [{**{k: v for k, v in list(g.items()) if k not in ("launch", "fallbackCover", "epic", "folder")},  # (list: a request may add a key meanwhile)
             "cover": web_art(g["cover"], cfg),  # our own saved copy once there is one
             "display": modes.get(g["id"]),  # the game's own display mode, if it has one
             "launchSet": len(opts.get(g["id"], {})),  # how many launch options it has (its menu says)
             "sbs": bool(sbs_kind(g)),  # a PC game its menu offers Play side by side for
             "genres": tidy_genres(((info.get(g["id"]) or {}).get("d") or {}).get("genres"))}
            for g in STATE["games"] if cfg["showUninstalled"] or g["installed"]]


# ---------------------------------------------------------------- launching
# ---------------------------------------------------------------- album: Still captures taken while playing
# Still (a screenshot/recording app) keeps every capture in its library. A play session runs from launch until the
# game's process exits (or, for Steam/Epic links, until the frontend is back in front); any Still capture taken during
# one belongs to that game, whether it came from the controller shortcut below or from Still's own keyboard shortcuts.
STILL_LIB = os.path.join(os.environ.get("APPDATA", ""), "app.still.desktop", "Library")
SESSION_LOCK = threading.Lock()
ALBUM_THUMBS = os.path.join(DATA, "album-thumbs")
VIDEO_EXT = (".mp4", ".webm", ".mov", ".mkv", ".gif")


def still_exe():
    p = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Still", "still.exe")
    return p if os.path.isfile(p) else None


DND_BEFORE = [None]  # Do not disturb as it was before a game turned it on (Settings › General › Do not disturb while playing)


def dnd_for_game(playing):
    """Notification pop-ups off while a game runs, and back as they were after, when that's switched on."""
    if not config().get("dndWhilePlaying", False):
        return
    try:
        if DND_BEFORE[0] is None:  # kept on disk too: a helper restarted mid-game still puts it back
            DND_BEFORE[0] = load("dnd.json", {}).get("before")
        if playing and DND_BEFORE[0] is None:
            DND_BEFORE[0] = do_not_disturb()
            store("dnd.json", {"before": DND_BEFORE[0]})
            do_not_disturb(True)
        elif not playing and DND_BEFORE[0] is not None:
            do_not_disturb(DND_BEFORE[0])
            DND_BEFORE[0] = None
            store("dnd.json", {})
    except Exception:
        log_error()


def booted_at():
    """When Windows last started (a game can't have run across a restart)."""
    import ctypes
    ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_ulonglong
    return time.time() - ctypes.windll.kernel32.GetTickCount64() / 1000


def close_session(s, now):
    """End an open session, at the last moment its game was really seen running: one left open by a shutdown or a crash
    mustn't count the whole time the PC was off (or the frontend sat unused) as play time."""
    end = now
    if s.get("seen") and now - s["seen"] > 180:
        end = s["seen"] + 60
    elif not s.get("seen") and s["start"] < booted_at():
        end = s["start"]  # never seen running, and Windows has restarted since: no time can be told for it
    s["end"] = max(s["start"], min(end, now))


def session_seen(game_id):
    """watch_running: the open session's game still has its window open (once a minute)."""
    with SESSION_LOCK:
        sessions = load("sessions.json", [])
        s = next((s for s in reversed(sessions) if not s.get("end")), None)
        if s and s["game"] == game_id:
            s["seen"] = time.time()
            store("sessions.json", sessions)


def session_start(game_id):
    dnd_for_game(True)
    game_display_start(game_id)
    game_hdr_start(game_id)  # (after the display mode; put back before it)
    with SESSION_LOCK:
        sessions, now, ended = load("sessions.json", []), time.time(), []
        for s in sessions:
            if not s.get("end"):
                close_session(s, now)
                ended.append(s)
        sessions.append({"game": game_id, "start": now, "end": None})
        store("sessions.json", sessions[-3000:])
    for s in ended:  # a game still open from before (started through a link): its time counts too
        record_play(s["game"], s["end"] - s["start"])
    threading.Timer(0.3, warm_overlay).start()  # the in-game menu, ready before the game's window is up
    threading.Timer(8, hud_start).start()  # an add-on's card, once the game is up


def session_end(game_id=None, min_age=0):
    with SESSION_LOCK:
        sessions, now, changed, ended = load("sessions.json", []), time.time(), False, []
        for s in sessions:
            if not s.get("end") and (game_id is None or s["game"] == game_id) and now - s["start"] >= min_age:
                close_session(s, now)
                changed = True
                ended.append(s)
        if changed:
            store("sessions.json", sessions)
    for s in ended:  # play time comes from sessions: they end however the game ends, even after the helper restarted
        record_play(s["game"], s["end"] - s["start"])
    if ended and not open_session():
        dnd_for_game(False)
        game_hdr_end()
        game_display_end()
    save_after_session([s["game"] for s in ended])  # a PC game's saves, backed up in the background when they changed
    run_after([s["game"] for s in ended] + ([game_id] if game_id else []))  # its launch options' "after" program, in a thread


def open_session():
    return next((s for s in reversed(load("sessions.json", [])) if not s.get("end")), None)


def still_library():
    try:
        with open(os.path.join(STILL_LIB, "library.json"), encoding="utf-8") as f:
            entries = json.load(f)
    except (OSError, ValueError):
        return []
    # only well-formed entries: an id that is a plain folder name and a file name with no path in it
    return [e for e in entries if isinstance(e, dict) and re.fullmatch(r"[0-9a-fA-F-]{8,64}", str(e.get("id", "")))
            and re.fullmatch(r"[\w .-]+", str(e.get("fileName", ""))) and ".." not in e["fileName"]]


# ---- when the game was really in front: the album only takes captures of the game, not of whatever else was on screen
GAME_FOCUS = {"data": None, "saved": 0.0}
GAME_FOCUS_LOCK = threading.Lock()


def focus_data():
    """{"since": when this began to be noted, "spans": [[from, to], ...]: the times a game's window was in front}."""
    if GAME_FOCUS["data"] is None:
        data = load("focus.json", {})
        GAME_FOCUS["data"] = {"since": data.get("since") or time.time(), "spans": data.get("spans") or []}
    return GAME_FOCUS["data"]


def focus_note(now, focused):
    """Stretches the current span, or starts one, when the game is in front at `now`. Saved now and then."""
    with GAME_FOCUS_LOCK:
        data = focus_data()
        fresh = False
        if focused:
            if data["spans"] and now - data["spans"][-1][1] <= 3:
                data["spans"][-1][1] = now
            else:
                data["spans"] = data["spans"][-4999:] + [[now, now]]
                fresh = True
        if fresh or now - GAME_FOCUS["saved"] >= 10:
            GAME_FOCUS["saved"] = now
            store("focus.json", data)


def in_focus(t):
    """Whether a capture made at `t` shows a game. Ones from before this was noted can't be told, so they count."""
    with GAME_FOCUS_LOCK:
        data = focus_data()
        return t < data["since"] or any(a - 1.5 <= t <= b + 1.5 for a, b in data["spans"])


def game_focused(game_id):
    """Is the window in front this game's (or the in-game menu over it)?"""
    if overlay_open():
        return True
    import ctypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(ctypes.c_void_p(user32.GetForegroundWindow()), ctypes.byref(pid))
    window = RUN_NOW.get(game_id)
    if window and pid.value == window[1]:
        return True
    pids = game_pids(game_id)
    # a game whose program can't be told (some store apps): a window filling the screen is taken to be it
    return pid.value in pids if pids else bool(fullscreen_process())


def watch_focus():
    """Notes each second whether the playing game is in front, and ends a recording that has moved off the game."""
    away = 0
    while True:
        time.sleep(1)
        try:
            session = open_session()
            focused = bool(session) and game_focused(session["game"])
            focus_note(time.time(), focused)
            away = 0 if focused or not RECORD["proc"] else away + 1
            if away >= 3:
                with RECORD_LOCK:
                    stop_recording()
                away = 0
        except Exception:
            log_error()
            time.sleep(10)


CAPTURES = os.path.join(DATA, "captures")
RECORD = {"proc": None, "entry": None}
RECORD_LOCK = threading.Lock()
ENCODER = [None]


def ffmpeg_path():
    if own_ffmpeg():  # the app's own copy (Settings › General › Video recording)
        return own_ffmpeg()
    found = shutil.which("ffmpeg")
    if found:
        return found
    hits = glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "*", "bin", "ffmpeg.exe"))
    return hits[0] if hits else None


def video_encoder(ffmpeg):
    """The graphics card's encoder if there is one, so recording costs the game as little as possible. Tried once."""
    if ENCODER[0]:
        return ENCODER[0]
    for name, extra in (("h264_nvenc", ["-preset", "p3", "-cq", "23"]), ("h264_amf", ["-quality", "balanced", "-qp_i", "23", "-qp_p", "23"]),
                        ("h264_qsv", ["-preset", "faster", "-global_quality", "23"]), ("libx264", ["-preset", "ultrafast", "-crf", "23"]),
                        ("h264_mf", ["-hw_encoding", "1", "-b:v", "16M"]), ("h264_mf", ["-b:v", "16M"])):
        probe = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:d=0.1", "-c:v", name, "-f", "null", "-"],
                               capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if probe.returncode == 0:
            ENCODER[0] = (name, extra)
            return ENCODER[0]
    return None


EXPORT_ENCODER = {}  # ffmpeg path -> the encoder export uses with it (found once)


def export_encoder(ffmpeg, crf):
    """The encoder for exporting a video, with the preset's quality (crf) in that encoder's terms. The app's own FFmpeg
    is the LGPL build, which has no libx264: then the graphics card's encoder, or Windows' own (Media Foundation)."""
    if ffmpeg not in EXPORT_ENCODER:
        EXPORT_ENCODER[ffmpeg] = None
        for name in ("libx264", "h264_nvenc", "h264_amf", "h264_qsv", "h264_mf"):
            probe = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:d=0.1", "-c:v", name, "-f", "null", "-"],
                                   capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if probe.returncode == 0:
                EXPORT_ENCODER[ffmpeg] = name
                break
    name = EXPORT_ENCODER[ffmpeg]
    if not name:
        raise ValueError(T("The video couldn't be exported: this PC's video recorder has no H.264 encoder"))
    rate = f"{max(3, min(24, round(24 * 0.82 ** (crf - 18))))}M"  # (Media Foundation takes a bit rate: crf 18 about 24 Mb/s, 28 about 3.3)
    return ["-c:v", name] + {"libx264": ["-preset", "medium", "-crf", str(crf)], "h264_nvenc": ["-preset", "p5", "-cq", str(crf)],
                             "h264_amf": ["-quality", "quality", "-qp_i", str(crf), "-qp_p", str(crf)],
                             "h264_qsv": ["-preset", "medium", "-global_quality", str(crf)], "h264_mf": ["-b:v", rate]}[name]


def add_capture(entry):
    store("captures.json", load("captures.json", []) + [entry])


def take_capture(mode):
    """The frontend's own screenshots and video, kept in data/captures. Nothing here touches Still or any other capture tool."""
    session = open_session()
    if not session or profile_locked() and not (mode == "record" and RECORD["proc"]):  # (none for a locked profile; a recording can always be stopped)
        return
    if not (mode == "record" and RECORD["proc"]) and not game_focused(session["game"]):
        return  # something else is in front (stopping a recording is always allowed)
    if mode == "record":
        # one start or stop at a time: a second press while the recorder is still starting (it waits up to 1.5 s for the
        # sound) would otherwise start a second recorder, or stop one that isn't running yet
        if not RECORD_LOCK.acquire(blocking=False):
            return
        try:
            return stop_recording() if RECORD["proc"] else start_recording(session["game"])
        finally:
            RECORD_LOCK.release()
    from PIL import ImageGrab
    import ctypes
    ctypes.windll.user32.SetProcessDPIAware()
    os.makedirs(CAPTURES, exist_ok=True)
    stamp = f"own-{int(time.time() * 1000)}"
    path = os.path.join(CAPTURES, stamp + ".png")
    shot = ImageGrab.grab()
    if shot.convert("L").getextrema()[1] < 8 and ffmpeg_path():  # all black: some games draw past Windows' screen copy
        subprocess.run([ffmpeg_path(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "ddagrab=framerate=10:draw_mouse=0,hwdownload,format=bgra",
                        "-frames:v", "1", path], capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if not os.path.isfile(path):
        shot.save(path)
    add_capture({"id": stamp, "kind": "screenshot", "file": stamp + ".png", "created": time.time(), "game": session["game"], "duration": 0})


def speaker_audio(path, stop, info):
    """Write what the default speakers are playing to a raw file (Windows' WASAPI loopback), filling silences so it stays in time."""
    import ctypes
    from ctypes import wintypes as W

    def guid(text):
        g = ctypes.create_string_buffer(16)
        ctypes.windll.ole32.CLSIDFromString(text, g)
        return g

    def call(obj, slot, *types):
        vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(vtable[slot])

    class Format(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("tag", W.WORD), ("channels", W.WORD), ("rate", W.DWORD), ("bytes", W.DWORD), ("align", W.WORD), ("bits", W.WORD), ("extra", W.WORD)]

    ptr = ctypes.c_void_p
    ctypes.windll.ole32.CoInitialize(None)
    ctypes.windll.ole32.CoCreateInstance.argtypes = [ptr, ptr, W.DWORD, ptr, ptr]
    ctypes.windll.ole32.CoTaskMemFree.argtypes = [ptr]
    enum, dev, client, capture, mix = ptr(), ptr(), ptr(), ptr(), ptr()
    try:
        if ctypes.windll.ole32.CoCreateInstance(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), None, 1, guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}"), ctypes.byref(enum)):
            return
        if call(enum, 4, ctypes.c_int, ctypes.c_int, ptr)(enum, 0, 1, ctypes.byref(dev)):
            return
        if call(dev, 3, ptr, W.DWORD, ptr, ptr)(dev, guid("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}"), 23, None, ctypes.byref(client)):
            return
        if call(client, 8, ptr)(client, ctypes.byref(mix)):
            return
        fmt = ctypes.cast(mix, ctypes.POINTER(Format)).contents
        rate, channels, align, bits, tag = fmt.rate, fmt.channels, fmt.align, fmt.bits, fmt.tag
        # shared mode, loopback, a one second buffer
        if call(client, 3, ctypes.c_int, W.DWORD, ctypes.c_longlong, ctypes.c_longlong, ptr, ptr)(client, 0, 0x00020000, 10000000, 0, mix, None):
            return
        if call(client, 14, ptr, ptr)(client, guid("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}"), ctypes.byref(capture)):
            return
        info.update(rate=rate, channels=channels, format="f32le" if tag == 3 or (tag == 0xFFFE and bits == 32) else f"s{bits}le")
        next_size = call(capture, 5, ptr)
        get = call(capture, 3, ptr, ptr, ptr, ptr, ptr)
        release = call(capture, 4, W.UINT)
        written = 0
        with open(path, "wb") as f:
            call(client, 10)(client)
            info["start"] = time.time()
            while not stop.is_set():
                size = W.UINT()
                if next_size(capture, ctypes.byref(size)) or not size.value:
                    behind = int((time.time() - info["start"]) * rate) - written
                    if behind > rate // 10:  # nothing playing: Windows sends nothing, so write the silence ourselves
                        f.write(bytes(behind * align))
                        written += behind
                    time.sleep(0.01)
                    continue
                data, frames, flags = ptr(), W.UINT(), W.DWORD()
                if get(capture, ctypes.byref(data), ctypes.byref(frames), ctypes.byref(flags), None, None):
                    break
                f.write(bytes(frames.value * align) if flags.value & 2 else ctypes.string_at(data, frames.value * align))
                written += frames.value
                release(capture, frames.value)
            call(client, 11)(client)
    except (OSError, ValueError):
        pass
    finally:
        if mix:
            ctypes.windll.ole32.CoTaskMemFree(mix)
        for obj in (capture, client, dev, enum):
            if obj:
                call(obj, 2)(obj)


def start_recording(game):
    ffmpeg = ffmpeg_path()
    if not ffmpeg:  # the first time: the recorder is fetched (Settings › General shows it), and the next press records
        queue_extra("recorder")
        return
    encoder = video_encoder(ffmpeg) if ffmpeg else None
    if not encoder:
        return
    os.makedirs(CAPTURES, exist_ok=True)
    stamp = f"own-{int(time.time() * 1000)}"
    RECORD["entry"] = {"id": stamp, "kind": "video", "file": stamp + ".mp4", "created": time.time(), "game": game, "duration": 0}
    audio = {"file": os.path.join(CAPTURES, stamp + ".raw"), "stop": threading.Event(), "info": {}, "video_start": 0.0}
    audio["thread"] = threading.Thread(target=speaker_audio, args=[audio["file"], audio["stop"], audio["info"]], daemon=True)
    audio["thread"].start()
    deadline = time.time() + 1.5
    while "start" not in audio["info"] and time.time() < deadline and audio["thread"].is_alive():
        time.sleep(0.01)
    RECORD["audio"] = audio
    RECORD["proc"] = subprocess.Popen([ffmpeg, "-y", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-f", "lavfi", "-i", "ddagrab=framerate=60:draw_mouse=0,hwdownload,format=bgra",
                                       "-c:v", encoder[0], *encoder[1], "-pix_fmt", "yuv420p", "-t", "3600", os.path.join(CAPTURES, stamp + ".mp4")],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def watch(proc):
        """ffmpeg reports how much video it has: the first report dates the first frame, which lines the sound up."""
        for line in proc.stdout:
            if line.startswith(b"out_time_us=") and not audio["video_start"]:
                try:
                    done = int(line.split(b"=")[1]) / 1000000
                except ValueError:
                    continue
                if done > 0:
                    audio["video_start"] = time.time() - done
    threading.Thread(target=watch, args=[RECORD["proc"]], daemon=True).start()


def add_sound(ffmpeg, video, audio):
    """Join the recorded sound to the finished video. If anything goes wrong, the silent video is kept."""
    raw, info = audio["file"], audio["info"]
    try:
        if ffmpeg and "start" in info and os.path.getsize(raw) and audio["video_start"]:
            gap = audio["video_start"] - info["start"]  # above zero: the sound began first
            joined = video + ".joined.mp4"
            timing = ["-ss", f"{gap:.3f}"] if gap > 0 else ["-itsoffset", f"{-gap:.3f}"]
            done = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", video, "-f", info["format"], "-ar", str(info["rate"]), "-ac", str(info["channels"]), *timing, "-i", raw,
                                   "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", joined],
                                  capture_output=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if done.returncode == 0 and os.path.isfile(joined):
                os.replace(joined, video)
            elif os.path.isfile(joined):
                os.remove(joined)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if os.path.isfile(raw):
        os.remove(raw)


def stop_recording():
    proc, entry, audio = RECORD["proc"], RECORD["entry"], RECORD.get("audio")
    RECORD["proc"], RECORD["entry"] = None, None
    if not proc:
        return
    try:
        proc.stdin.write(b"q")  # asks ffmpeg to finish, so the file is playable
        proc.stdin.close()
        proc.wait(timeout=8)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        proc.kill()
    audio["stop"].set()
    audio["thread"].join(3)
    entry["duration"] = time.time() - entry["created"]
    video = os.path.join(CAPTURES, entry["file"])
    if os.path.isfile(video):
        add_sound(ffmpeg_path(), video, audio)
        add_capture(entry)


def recycle(path):
    """To the Recycle Bin, so anything deleted from the album can be brought back."""
    import ctypes
    import ctypes.wintypes as W

    class Op(ctypes.Structure):
        _fields_ = [("hwnd", ctypes.c_void_p), ("func", W.UINT), ("src", ctypes.c_wchar_p), ("dst", ctypes.c_wchar_p), ("flags", W.WORD),
                    ("aborted", W.BOOL), ("mappings", ctypes.c_void_p), ("title", ctypes.c_wchar_p)]
    # FO_DELETE; silent, no prompt, undoable, no error box, but asking first when a file is too big for the Recycle Bin
    # (FOF_WANTNUKEWARNING: without it Windows would delete that one for good, without a word)
    op = Op(None, 3, path + chr(0), None, 0x4454, False, None, None)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not op.aborted and not os.path.exists(path)


def delete_capture(capture_id):
    own = load("captures.json", [])
    entry = next((e for e in own if e["id"] == capture_id), None)
    if entry:
        path = os.path.join(CAPTURES, os.path.basename(entry["file"]))
        if os.path.exists(path) and not recycle(path):
            raise ValueError(T("That couldn't be moved to the Recycle Bin"))
        store("captures.json", [e for e in own if e["id"] != capture_id])
    else:
        if not any(e["id"] == capture_id for e in still_library()):
            raise ValueError(T("That capture wasn't found"))
        folder = os.path.realpath(os.path.join(STILL_LIB, capture_id))
        if not folder.startswith(os.path.realpath(STILL_LIB) + os.sep) or (os.path.exists(folder) and not recycle(folder)):
            raise ValueError(T("That couldn't be moved to the Recycle Bin"))
        index = os.path.join(STILL_LIB, "library.json")
        with open(index, encoding="utf-8") as f:
            entries = json.load(f)
        tmp = index + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump([e for e in entries if not (isinstance(e, dict) and e.get("id") == capture_id)], f)
        os.replace(tmp, index)
    thumb = os.path.join(ALBUM_THUMBS, capture_id + ".jpg")
    if os.path.isfile(thumb):
        os.remove(thumb)


def album():
    sessions, now, out = load("sessions.json", []), time.time(), []
    for e in load("captures.json", []):
        g = STATE["byId"].get(e["game"]) or {}
        if os.path.isfile(os.path.join(CAPTURES, os.path.basename(e["file"]))):
            out.append({"id": e["id"], "kind": e["kind"], "created": e["created"], "game": e["game"], "title": g.get("title") or "Game",
                        "cover": g.get("cover", ""), "duration": e.get("duration") or 0})
    for e in still_library():
        if not os.path.isfile(os.path.join(STILL_LIB, e["id"], e["fileName"])):
            continue  # deleted here while Still was open, so its list came back
        t = (e.get("created") or 0) / 1000
        s = next((s for s in reversed(sessions) if s["start"] - 2 <= t <= (s.get("end") or now) + 2), None)
        if not s:
            continue  # taken outside a game (desktop screenshots stay in Still only)
        if not in_focus(t):
            continue  # a game was open, but something else was in front
        g = STATE["byId"].get(s["game"]) or {}
        video = e.get("kind") != "screenshot" or e["fileName"].lower().endswith(VIDEO_EXT)
        out.append({"id": e["id"], "kind": "video" if video else "screenshot", "created": t, "game": s["game"],
                    "title": g.get("title") or "Unknown game", "cover": g.get("cover", ""), "width": e.get("width"),
                    "height": e.get("height"), "duration": e.get("duration") or 0})
    out.sort(key=lambda c: -c["created"])
    return out


def album_file(capture_id):
    own = next((e for e in load("captures.json", []) if e["id"] == capture_id), None)
    if own:
        path = os.path.join(CAPTURES, os.path.basename(own["file"]))
        return path if os.path.isfile(path) else None
    e = next((e for e in still_library() if e["id"] == capture_id), None)
    if not e:
        return None
    path = os.path.realpath(os.path.join(STILL_LIB, e["id"], e["fileName"]))
    return path if path.startswith(os.path.realpath(STILL_LIB) + os.sep) and os.path.isfile(path) else None


def album_thumb(capture_id):
    """A small JPEG for the album grid: a scaled-down screenshot, or a frame from a recording (ffmpeg)."""
    src = album_file(capture_id)
    if not src:
        return None
    os.makedirs(ALBUM_THUMBS, exist_ok=True)
    out = os.path.join(ALBUM_THUMBS, capture_id + ".jpg")
    if os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(src):
        return out
    if src.lower().endswith(VIDEO_EXT):
        ffmpeg = ffmpeg_path()
        if not ffmpeg:
            return None
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-ss", "1", "-i", src, "-frames:v", "1", "-vf", "scale=640:-2", out],
                       capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return out if os.path.isfile(out) else None
    from PIL import Image
    with Image.open(src) as im:
        im.thumbnail((640, 640))
        im.convert("RGB").save(out, "JPEG", quality=82)
    return out


# ---------------------------------------------------------------- your own add-ons, loaded live
# Besides the ones built in, add-ons can sit in the data folder: data/addons/<id>/addon.json (the same entry as in the
# catalogue, with "script" and "icon" as file names in that folder) and its script. The app looks at the folder every
# few seconds, so a new or changed add-on is there without restarting.
USER_ADDONS = os.path.join(DATA, "addons")


def user_addons():
    os.makedirs(USER_ADDONS, exist_ok=True)
    out = []
    for name in sorted(os.listdir(USER_ADDONS)):
        folder = os.path.join(USER_ADDONS, name)
        try:
            with open(os.path.join(folder, "addon.json"), encoding="utf-8-sig") as f:  # Notepad may add a BOM
                e = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(e, dict) or not re.fullmatch(r"[\w\-]+", str(e.get("id") or name)):
            continue
        script = os.path.basename(str(e.get("script") or "addon.js"))
        if not os.path.isfile(os.path.join(folder, script)):
            continue
        stamp = max(os.path.getmtime(os.path.join(folder, f)) for f in os.listdir(folder))
        icon = os.path.basename(str(e.get("icon") or ""))
        q = urllib.parse.quote
        out.append({"id": str(e.get("id") or name), "title": str(e.get("title") or name), "description": str(e.get("description") or ""),
                    "author": str(e.get("author") or "You"), "version": str(e.get("version") or ""), "own": True, "dir": name,  # (its folder: the name can differ from its id)
                    "script": f"/api/addons/file?dir={q(name)}&f={q(script)}&v={int(stamp)}",
                    "icon": f"/api/addons/file?dir={q(name)}&f={q(icon)}" if icon else "icon.png", "stamp": int(stamp)})
    return out


def user_addon_file(folder, name):
    path = os.path.realpath(os.path.join(USER_ADDONS, os.path.basename(folder or ""), os.path.basename(name or "")))
    return path if path.startswith(os.path.realpath(USER_ADDONS) + os.sep) and os.path.isfile(path) else None


# ---------------------------------------------------------------- Bambu Lab printers, on the local network
# For the Bambu Lab add-on. The printer reports its state over MQTT (TLS, port 8883) on the home network: user
# "bblp", the printer's access code as the password, reports on device/<serial>/report. It's only read here: the
# printer is asked for its full state once ("pushall"), then sends changes as they happen. Its certificate is its own
# (not from a public authority), so it isn't checked; the access code stays on this PC (bambu.json in the data folder).
BAMBU = {"print": {}, "connected": False, "error": "", "seen": 0, "thread": None, "stop": False}


def bambu_config():
    return load("bambu.json", {})


def _mqtt_str(text):
    b = text.encode("utf-8")
    return len(b).to_bytes(2, "big") + b


def _mqtt_packet(kind, body):
    n, size = len(body), b""
    while True:
        byte, n = n % 128, n // 128
        size += bytes([byte | (0x80 if n else 0)])
        if not n:
            return bytes([kind]) + size + body


def _merge(into, new):
    for k, v in new.items():
        if isinstance(v, dict) and isinstance(into.get(k), dict):
            _merge(into[k], v)
        else:
            into[k] = v


def bambu_loop():
    import socket, ssl
    while not BAMBU["stop"]:
        cfg = bambu_config()
        if not (cfg.get("ip") and cfg.get("serial") and cfg.get("code")):
            BAMBU["connected"] = False
            time.sleep(5)
            continue
        sock = None
        try:
            ctx = ssl.create_default_context()
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
            sock = ctx.wrap_socket(socket.create_connection((cfg["ip"], 8883), timeout=10))
            sock.sendall(_mqtt_packet(0x10, _mqtt_str("MQTT") + bytes([4, 0xC2]) + (60).to_bytes(2, "big")
                                      + _mqtt_str(f"ufe-{os.getpid()}") + _mqtt_str("bblp") + _mqtt_str(cfg["code"])))
            def read(n):
                out = b""
                while len(out) < n:
                    chunk = sock.recv(n - len(out))
                    if not chunk:
                        raise ConnectionError(T("The printer closed the connection"))
                    out += chunk
                return out
            def packet():
                head, mult, size = read(1)[0], 1, 0
                while True:
                    b = read(1)[0]
                    size += (b & 127) * mult
                    mult *= 128
                    if not b & 128:
                        return head, read(size)
            head, body = packet()
            if head >> 4 != 2 or len(body) < 2 or body[1]:
                raise ConnectionError(T("The printer turned the access code down") if len(body) > 1 and body[1] in (4, 5) else T("The printer didn't answer"))
            serial = cfg["serial"].strip()
            sock.sendall(_mqtt_packet(0x82, (1).to_bytes(2, "big") + _mqtt_str(f"device/{serial}/report") + b"\x00"))
            ask = json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}).encode()
            sock.sendall(_mqtt_packet(0x30, _mqtt_str(f"device/{serial}/request") + ask))
            BAMBU.update(connected=True, error="")
            sock.settimeout(30)
            last_ping = time.time()
            while not BAMBU["stop"] and bambu_config() == cfg:
                if time.time() - last_ping > 25:
                    sock.sendall(b"\xc0\x00"); last_ping = time.time()
                try:
                    head, body = packet()
                except socket.timeout:
                    continue
                if head >> 4 == 3:
                    n = int.from_bytes(body[:2], "big")
                    try:
                        msg = json.loads(body[2 + n + (2 if head & 6 else 0):])
                    except ValueError:
                        continue
                    if isinstance(msg.get("print"), dict):
                        _merge(BAMBU["print"], msg["print"])
                        BAMBU["seen"] = time.time()
        except Exception as e:
            BAMBU.update(connected=False, error=str(e) or type(e).__name__)
            time.sleep(10)
        finally:
            try:
                sock and sock.close()
            except Exception:
                pass


def bambu_view():
    """What the add-on shows: the print's state, how far along it is and how long is left."""
    if not BAMBU["thread"]:
        BAMBU["thread"] = threading.Thread(target=bambu_loop, daemon=True)
        BAMBU["thread"].start()
    cfg, p = bambu_config(), BAMBU["print"]
    num = lambda k: p.get(k) if isinstance(p.get(k), (int, float)) else None
    return {"setup": bool(cfg.get("ip") and cfg.get("serial") and cfg.get("code")), "ip": cfg.get("ip", ""), "serial": cfg.get("serial", ""),
            "connected": BAMBU["connected"], "error": BAMBU["error"], "fresh": time.time() - BAMBU["seen"] < 120,
            "state": p.get("gcode_state") or "", "percent": num("mc_percent"), "remaining": num("mc_remaining_time"),
            "layer": num("layer_num"), "layers": num("total_layer_num"), "name": p.get("subtask_name") or "",
            "nozzle": num("nozzle_temper"), "nozzleTarget": num("nozzle_target_temper"), "bed": num("bed_temper"), "bedTarget": num("bed_target_temper")}


def _bambu_ftp(cfg):
    """The printer's own storage, over FTPS (TLS from the start, port 990), with the same access code."""
    import ftplib, socket, ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE

    class Implicit(ftplib.FTP_TLS):
        def connect(self, host="", port=0, timeout=-999, source_address=None):
            self.host, self.port = host, port
            self.sock = self.context.wrap_socket(socket.create_connection((host, port), timeout=15), server_hostname=host)
            self.af = self.sock.family
            self.file = self.sock.makefile("r", encoding=self.encoding)
            self.welcome = self.getresp()
            return self.welcome

        def ntransfercmd(self, cmd, rest=None):  # the data connection reuses the control connection's TLS session
            conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
            return self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session), size

    ftp = Implicit(context=ctx)
    ftp.connect(cfg["ip"], 990)
    ftp.login("bblp", cfg["code"])
    ftp.prot_p()
    return ftp


def bambu_preview():
    """The picture of what's printing: Bambu Studio puts one in each .3mf (Metadata/plate_<n>.png). The file is
    fetched from the printer once per print and kept, so this is quick after the first time."""
    import io, zipfile
    cfg, pr = bambu_config(), BAMBU["print"]
    name, gfile = (pr.get("subtask_name") or "").strip(), (pr.get("gcode_file") or "").strip()
    if not (cfg.get("ip") and cfg.get("code") and (name or gfile)):
        return None
    folder = os.path.join(DATA, "bambu-previews")
    os.makedirs(folder, exist_ok=True)
    key = hashlib.sha1(f"{name}|{gfile}".encode()).hexdigest()[:16]
    out = os.path.join(folder, key + ".png")
    if os.path.isfile(out):
        return out
    if BAMBU.get("preview_failed") == key and time.time() - BAMBU.get("preview_at", 0) < 300:
        return None  # tried a moment ago: not again for a few minutes
    BAMBU.update(preview_failed=key, preview_at=time.time())
    ftp = _bambu_ftp(cfg)
    try:
        files = []
        for d in ("/cache", "/", "/sdcard", "/model"):
            try:
                files += [f if f.startswith("/") else f"{d.rstrip('/')}/{f.lstrip('/')}" for f in ftp.nlst(d)]
            except Exception:
                pass
        base = lambda f: os.path.basename(f).lower()
        want = [x.lower() for x in (os.path.basename(gfile), f"{name}.gcode.3mf", f"{name}.3mf") if x]
        hit = next((f for w in want for f in files if base(f) == w), None) \
            or next((f for f in files if name and base(f).startswith(name.lower()) and base(f).endswith(".3mf")), None)
        if not hit:
            return None
        buf = io.BytesIO()
        ftp.retrbinary(f"RETR {hit}", buf.write)
    finally:
        try:
            ftp.quit()
        except Exception:
            pass
    with zipfile.ZipFile(buf) as z:
        plate = re.search(r"plate_(\d+)", gfile)
        pics = [n for n in z.namelist() if re.fullmatch(r"Metadata/plate_\d+\.png", n)]
        pick = next((n for n in pics if plate and n == f"Metadata/plate_{plate.group(1)}.png"), pics[0] if pics else None)
        if not pick:
            return None
        with open(out, "wb") as f:
            f.write(z.read(pick))
    BAMBU.pop("preview_failed", None)
    return out


def bambu_setup(body):
    cfg = bambu_config()
    for k in ("ip", "serial", "code"):
        if k in body:
            v = str(body[k] or "").strip()
            if k == "ip" and v and not re.fullmatch(r"[\w.\-]+", v):
                raise ValueError(T("That doesn't look like the printer's address"))
            cfg[k] = v
    store("bambu.json", cfg)
    BAMBU["print"] = {}
    return bambu_view()


# ---------------------------------------------------------------- exporting captures: trimmed, resized, for sharing
# Exports go to the person's own Pictures and Videos folders (in "Ultra Front End"), so they're easy to find and post.
# Screenshot sizes fill the frame (cropped from the middle), as the sites show them. Videos are made with ffmpeg in
# H.264 and AAC, which every site and phone plays; "for the web" ones are smaller and lighter.
SHOT_PRESETS = {
    "original": (N("Full size PNG"), None, "png"),
    "jpg": (N("Full size JPG (smaller)"), None, "jpg"),
    "square": (N("Square 1080 × 1080"), (1080, 1080), "jpg"),
    "portrait": (N("Portrait 1080 × 1350"), (1080, 1350), "jpg"),
    "story": (N("Story 1080 × 1920"), (1080, 1920), "jpg"),
    "wide": (N("Wide 1600 × 900"), (1600, 900), "jpg"),
    "thumb": (N("Thumbnail 1280 × 720"), (1280, 720), "jpg"),
}
VIDEO_PRESETS = {
    "original": (N("Full quality"), None, 20),
    "web1080": (N("For the web, 1080p (smaller)"), (1920, 1080), 26),
    "web720": (N("For the web, 720p (smallest)"), (1280, 720), 30),
    "vertical": (N("Vertical 1080 × 1920"), (1080, 1920), 24),
    "square": (N("Square 1080 × 1080"), (1080, 1080), 24),
}


EXPORTING = []  # one entry per Album export or trim being written (append/pop are safe across the request threads)


def export_dir(video):
    base = os.path.join(os.path.expanduser("~"), "Videos" if video else "Pictures", "Ultra Front End")
    os.makedirs(base, exist_ok=True)
    return base


def export_name(capture_id, preset, ext):
    entry = next((c for c in album() if c["id"] == capture_id), None)
    title = re.sub(r'[<>:"/\\|?*]+', "", (entry or {}).get("title") or "Capture").strip() or "Capture"
    stamp = time.strftime("%Y-%m-%d %H.%M.%S", time.localtime((entry or {}).get("created") or time.time()))
    name, n = f"{title} {stamp} {preset}", 2
    folder = export_dir(ext == "mp4")
    while os.path.exists(os.path.join(folder, f"{name}.{ext}" if n == 2 else f"{name} ({n - 1}).{ext}")):
        n += 1  # a second clip of the same capture doesn't replace the first
    return f"{name}.{ext}" if n == 2 else f"{name} ({n - 1}).{ext}"


def export_capture(capture_id, preset="original", start=None, end=None):
    """Writes one export and returns its path. start and end (seconds) trim a video."""
    src = album_file(capture_id)
    if not src:
        raise ValueError(T("That capture isn't there any more"))
    if not src.lower().endswith(VIDEO_EXT):
        from PIL import Image
        label, size, ext = SHOT_PRESETS.get(preset) or SHOT_PRESETS["original"]
        out = os.path.join(export_dir(False), export_name(capture_id, preset, ext))
        with Image.open(src) as im:
            im = im.convert("RGB")
            if size:
                w, h = size
                scale = max(w / im.width, h / im.height)
                im = im.resize((max(w, round(im.width * scale)), max(h, round(im.height * scale))), Image.LANCZOS)
                left, top = (im.width - w) // 2, (im.height - h) // 2
                im = im.crop((left, top, left + w, top + h))
            im.save(out, "PNG" if ext == "png" else "JPEG", **({} if ext == "png" else {"quality": 90}))
        return out
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise ValueError(T("Exporting videos needs the video recorder: Settings › General › Video recording"))
    label, size, crf = VIDEO_PRESETS.get(preset) or VIDEO_PRESETS["original"]
    out = os.path.join(export_dir(True), export_name(capture_id, preset, "mp4"))
    cmd = [ffmpeg, "-y", "-loglevel", "error"]
    if start:
        cmd += ["-ss", f"{max(0.0, float(start)):.3f}"]
    cmd += ["-i", src]
    if end is not None and float(end) > float(start or 0):
        cmd += ["-t", f"{float(end) - float(start or 0):.3f}"]
    if size:
        w, h = size
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos" if preset.startswith("web")
              else f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}")
        cmd += ["-vf", vf + ",format=yuv420p"]
    else:
        cmd += ["-vf", "format=yuv420p"]
    cmd += [*export_encoder(ffmpeg, crf), "-c:a", "aac", "-b:a", "160k" if crf < 26 else "128k",
            "-movflags", "+faststart", out]
    r = subprocess.run(cmd, capture_output=True, timeout=1800, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode or not os.path.isfile(out):
        raise ValueError(T("The video couldn't be exported: {error}", error=(r.stderr.decode("utf-8", "replace").strip().splitlines() or ["ffmpeg failed"])[-1][:200]))
    return out


def export_view(path):
    return {"path": path, "name": os.path.basename(path), "folder": os.path.dirname(path), "size": os.path.getsize(path)}


XINPUT_START, XINPUT_BACK, XINPUT_LB, XINPUT_RB, XINPUT_GUIDE = 0x0010, 0x0020, 0x0100, 0x0200, 0x0400


def frontend_exe():
    return sys.executable if getattr(sys, "frozen", False) else os.path.join(ROOT, "Game Frontend.exe")


STARTUP_MODES = ("background", "open", "off")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_command(mode):
    """What Windows runs at sign-in: the helper alone ("background": the Xbox/Steam button and the tray can open the window
    any time), or the helper and then the window ("open")."""
    return {"background": f'"{frontend_exe()}" --background', "open": f'"{frontend_exe()}" --background --open'}.get(mode)


def autostart_copy():
    """Only the copy that's really used writes the sign-in entry: not a source run, a build in the project folder or a
    test copy on another port, which would take the entry from it."""
    return getattr(sys, "frozen", False) and not os.path.isdir(os.path.join(ROOT, ".git")) and PORT == 8137


SETUP_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\UltraFrontEnd"  # Settings > Apps entry (setup_ui.py)


def note_installed_version():
    """Settings > Apps shows the version Setup installed: after this copy updates itself, it shows this one instead."""
    if not getattr(sys, "frozen", False):
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SETUP_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            where = str(winreg.QueryValueEx(k, "InstallLocation")[0]).rstrip("\\/")
            if os.path.normcase(os.path.abspath(where)) == os.path.normcase(os.path.abspath(ROOT)):
                winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, VERSION)
    except OSError:
        pass


def message_box(text, flags):
    import ctypes
    return ctypes.windll.user32.MessageBoxW(None, text, "Ultra Front End", flags | 0x10000 | 0x40000)  # foreground, topmost


def set_autostart(mode):
    if not autostart_copy():
        return
    import winreg
    command = startup_command(mode)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        for name in ("Game Frontend",) + (() if command else ("Ultra Front End",)):  # the old name, and the entry itself when off
            try:
                winreg.DeleteValue(k, name)
            except OSError:
                pass
        if command:
            winreg.SetValueEx(k, "Ultra Front End", 0, winreg.REG_SZ, command)


# ---------- games kept on screen when the in-game menu opens ----------
# SDL games (and so many Steam games) minimize as they lose the focus, which the in-game menu takes. Programs started from
# here are told not to (top of this file); games Steam starts only hear it from the Windows account's own settings, so
# Settings › General › Keep games on screen (on unless turned off) puts it there, and turning it off takes it away again.
SDL_KEEP = "SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS"


def keep_on_screen(on):
    """Set or clear SDL's switch in the Windows account's environment (HKCU\\Environment), and tell Windows, so programs
    started from now on get it. Leaves a value someone set to something else alone. Returns True if it changed."""
    import ctypes
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            try:
                current = str(winreg.QueryValueEx(k, SDL_KEEP)[0])
            except OSError:
                current = None
            if on and current is None:
                winreg.SetValueEx(k, SDL_KEEP, 0, winreg.REG_SZ, "0")
            elif not on and current == "0":
                winreg.DeleteValue(k, SDL_KEEP)
            else:
                return False
    except OSError:
        return False
    result = ctypes.c_size_t()
    ctypes.windll.user32.SendMessageTimeoutW(ctypes.c_void_p(0xFFFF), 0x001A, 0, "Environment", 0x0002, 3000, ctypes.byref(result))  # WM_SETTINGCHANGE, to every window
    return True


def sync_keep_on_screen():
    """At start: the account's setting follows Settings (on unless turned off). Not before the setup guide has shown the
    choice: until then the PC is left as it is (finishing setup applies it, skipped or not)."""
    if getattr(sys, "frozen", False) and "--port" not in sys.argv and profile().get("setupDone"):
        keep_on_screen(config().get("keepOnScreen", True))


# ---------- Windows full-screen mode home app (experimental) ----------
# Settings › General › Windows full-screen mode home app. On PCs where Windows' full-screen gaming mode has "Choose home
# app", a small package can make Ultra Front End one of the choices: fse/ holds its manifest, its capability file and
# UltraFrontEndHome.exe (fse/stub.py), which starts this app and exits. Microsoft doesn't support this: the capability file
# isn't signed by Microsoft, so Windows accepts the package only in Developer Mode. This code never turns Developer Mode
# on, never asks for administrator rights and never touches a certificate. Reading the page changes nothing; the package
# is added or removed for this Windows account only when the person presses Add or Remove, and nothing is retried. Each
# PowerShell command is fixed text: the one path or package name it needs goes in an environment variable, as data.
HOME_APP_NAME = "UltraFrontEnd.HomeApp"  # the package's identity name (fse/AppxManifest.xml)
HOME_APP_KEY = r"Software\Ultra Front End\Home app"  # Path: the UltraFrontEnd.exe the stub starts; Folder: HOME_APP_DIR (fse/stub.py, setup_ui.py)
HOME_APP_DIR = os.path.join(DATA, "windows-home-app")  # the package's files, registered where they are
HOME_APP_SOURCE = os.path.join(BUNDLE, "fse")  # where they come from: inside the built exe (Game Frontend.spec)
HOME_APP_FILES = ("AppxManifest.xml", "CustomCapability.SCCD", "UltraFrontEndHome.exe",
                  os.path.join("Assets", "StoreLogo.png"), os.path.join("Assets", "Square44x44Logo.png"), os.path.join("Assets", "Square150x150Logo.png"))
HOME_APP_BUILD = 26100  # Windows 11 24H2, the first with the full-screen mode
POWERSHELL = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
HOME_APP_PS = {
    "query": "Get-AppxPackage -Name 'UltraFrontEnd.HomeApp' | Select-Object -First 1 PackageFullName, PackageFamilyName, InstallLocation | ConvertTo-Json -Compress",
    "add": "Add-AppxPackage -Register -Path $env:UFE_HOME_APP_ARG",  # the copied AppxManifest.xml
    "remove": "Remove-AppxPackage -Package $env:UFE_HOME_APP_ARG",  # the full name Get-AppxPackage gave for HOME_APP_NAME
}
HOME_APP_LOCK = threading.Lock()  # one Add or Remove at a time


def home_app_command(action):
    """The command line for one of HOME_APP_PS: always the same text for the same action. Windows' message comes back as
    plain text on the error output (the try/catch), with no progress records mixed in."""
    script = ("$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'; [Console]::OutputEncoding = [Text.Encoding]::UTF8; "
              f"try {{ {HOME_APP_PS[action]} }} catch {{ [Console]::Error.WriteLine($_.Exception.Message); exit 1 }}")
    return [POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode()]


def home_app_ps(action, arg=None):
    """One of HOME_APP_PS, hidden, with arg handed over as data. Returns (exit code, output, Windows' message)."""
    env = {k: v for k, v in os.environ.items() if k.upper() != "UFE_HOME_APP_ARG"}
    if arg is not None:
        env["UFE_HOME_APP_ARG"] = arg
    try:
        r = subprocess.run(home_app_command(action), capture_output=True, timeout=300, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return -1, "", T("Windows didn't answer within 5 minutes")
    text = lambda b: re.sub(r"#< CLIXML\s*<Objs.*?</Objs>", "", (b or b"").decode("utf-8", "replace"), flags=re.S).strip()
    return r.returncode, text(r.stdout), text(r.stderr)


def windows_build():
    try:
        return sys.getwindowsversion().build
    except AttributeError:
        return 0


def developer_mode():
    """Windows' Developer Mode switch (Settings › System › For developers), read only."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\AppModelUnlock", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            return winreg.QueryValueEx(k, "AllowDevelopmentWithoutDevLicense")[0] == 1
    except OSError:
        return False


def gaming_home_setting():
    """What Windows keeps for this account's full-screen mode home app (GamingHomeApp, the name of the setting PC makers
    set it with), or None when there's none: a sign the full-screen mode is on this PC, not proof."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\GamingConfiguration") as k:
            value = winreg.QueryValueEx(k, "GamingHomeApp")[0]
        return value if isinstance(value, str) else None
    except OSError:
        return None


def home_app_package():
    """Our package as Windows has it registered for this account ({full, family, location}), or None. Raises ValueError
    with Windows' message when PowerShell can't say."""
    code, out, err = home_app_ps("query")
    if code:
        raise ValueError(T("Windows couldn't list its app packages: {error}", error=err or code))
    try:
        p = json.loads(out) if out else None
    except ValueError:
        p = None
    full = str((p or {}).get("PackageFullName") or "")
    if not re.fullmatch(re.escape(HOME_APP_NAME) + r"_[0-9A-Za-z._~-]+", full):
        return None
    return {"full": full, "family": str(p.get("PackageFamilyName") or ""), "location": str(p.get("InstallLocation") or "")}


def running_in_home_app():
    """Whether this process runs with the home app package's identity (started from the full-screen mode, through the
    stub): removing the package then could close the app mid-way, so Remove waits for a start from the Start menu."""
    import ctypes
    try:
        n = ctypes.c_uint32(0)
        if ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(n), None) != 122:  # (15700: no package at all)
            return False
        buf = ctypes.create_unicode_buffer(n.value + 1)
        return ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(n), buf) == 0 and buf.value.startswith(HOME_APP_NAME + "_")
    except (AttributeError, OSError):
        return False


def home_app_exe():
    """The UltraFrontEnd.exe the stub is to start: this copy, when it's the built app under that name (not a test copy)."""
    exe = os.path.abspath(sys.executable)
    if getattr(sys, "frozen", False) and "--port" not in sys.argv and os.path.basename(exe).lower() == "ultrafrontend.exe":
        return exe
    return None


def home_app_noted():
    """The Path and Folder values the app wrote when the home app was added ({} when there are none)."""
    import winreg
    out = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, HOME_APP_KEY) as k:
            for name in ("Path", "Folder"):
                try:
                    out[name.lower()] = str(winreg.QueryValueEx(k, name)[0])
                except OSError:
                    pass
    except OSError:
        pass
    return out


def home_app_note(exe):
    """Writes where this app is (for the stub) and where the package's copy is (for Remove and the uninstaller)."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, HOME_APP_KEY) as k:
        winreg.SetValueEx(k, "Path", 0, winreg.REG_SZ, exe)
        winreg.SetValueEx(k, "Folder", 0, winreg.REG_SZ, HOME_APP_DIR)


def home_app_forget():
    """Takes away the values the stub reads (HOME_APP_KEY, and its parent when nothing else is in it)."""
    import winreg
    for key in (HOME_APP_KEY, os.path.dirname(HOME_APP_KEY)):
        try:
            if key != HOME_APP_KEY:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                    if winreg.QueryInfoKey(k)[:2] != (0, 0):  # (subkeys, values: anything else in it, and it stays)
                        continue
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except OSError:
            pass


def home_app_view():
    """The page's checklist, read from Windows without changing anything."""
    build, dev, files = windows_build(), developer_mode(), all(os.path.isfile(os.path.join(HOME_APP_SOURCE, f)) for f in HOME_APP_FILES)
    setting = gaming_home_setting()
    error, pkg = "", None
    try:
        pkg = home_app_package()
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        error = str(e)
    noted, exe = home_app_noted(), home_app_exe()
    blockers = [why for bad, why in (
        (build < HOME_APP_BUILD, T("Windows 11 24H2 (build 26100) or newer is needed")),
        (not dev, T("Developer Mode is off")),
        (not files, T("This copy of Ultra Front End doesn't include the home app files (they come with the installed app)")),
        (not exe, T("Only the installed Ultra Front End (UltraFrontEnd.exe) can be added")),
        (bool(error), T("Windows couldn't say whether the home app is added")),
    ) if bad]
    return {"build": build, "buildOk": build >= HOME_APP_BUILD, "devMode": dev, "settingSeen": setting is not None,
            "chosen": bool(pkg and pkg["family"] and (setting or "").startswith(pkg["family"] + "!")),
            "registered": bool(pkg), "leftovers": bool(noted or os.path.isdir(HOME_APP_DIR)), "inside": running_in_home_app(),
            "elsewhere": bool(pkg and exe and noted.get("path") and os.path.normcase(noted["path"]) != os.path.normcase(exe)),
            "ready": not pkg and not blockers, "blockers": [] if pkg else blockers, "error": error}


def home_app_install():
    """Add: notes this exe for the stub, copies the package files into HOME_APP_DIR and registers them for this Windows
    account (no administrator rights; Windows refuses it without Developer Mode). Undone again when Windows says no."""
    with HOME_APP_LOCK:
        view = home_app_view()
        if not view["ready"]:
            raise ValueError(view["blockers"][0] if view["blockers"] else T("The home app is added already"))
        if os.path.isdir(HOME_APP_DIR):  # (an earlier copy, not registered: the checklist says so)
            shutil.rmtree(HOME_APP_DIR)
        for f in HOME_APP_FILES:
            os.makedirs(os.path.dirname(os.path.join(HOME_APP_DIR, f)), exist_ok=True)
            shutil.copyfile(os.path.join(HOME_APP_SOURCE, f), os.path.join(HOME_APP_DIR, f))
        home_app_note(home_app_exe())
        code, _out, err = home_app_ps("add", os.path.join(HOME_APP_DIR, "AppxManifest.xml"))
        if code:
            try:
                still = home_app_package()
            except (ValueError, OSError, subprocess.SubprocessError):
                still = True  # (can't tell: the files stay, so a package that did get registered keeps working)
            if not still:
                shutil.rmtree(HOME_APP_DIR, ignore_errors=True)
                home_app_forget()
            raise ValueError(T("Windows didn't add the home app. It said: {error}", error=err) if err
                             else T("Windows didn't add the home app (PowerShell ended with code {code})", code=code))
    return home_app_view()


def home_app_remove():
    """Remove: unregisters our package (by the full name Windows gives for HOME_APP_NAME, nothing else), then deletes the
    copied files and the values the stub reads."""
    with HOME_APP_LOCK:
        if running_in_home_app():
            raise ValueError(T("Ultra Front End was started by the full-screen mode, so removing the home app now would close it. Open Ultra Front End from the Start menu or desktop and remove it there"))
        pkg = home_app_package()
        if pkg:
            code, _out, err = home_app_ps("remove", pkg["full"])
            if code:
                raise ValueError(T("Windows didn't remove the home app. It said: {error}", error=err) if err
                                 else T("Windows didn't remove the home app (PowerShell ended with code {code})", code=code))
        shutil.rmtree(HOME_APP_DIR, ignore_errors=True)
        home_app_forget()
    return home_app_view()


# ---------- emulators in borderless fullscreen ----------
# A game in exclusive fullscreen minimizes as the in-game menu takes the focus (the game pauses while the menu opens).
# Just before an emulator starts (its settings file closed), a setting that allows exclusive fullscreen is switched to
# borderless: only a line already in the file changes, nothing is added, and the file is copied to <name>.bak-borderless
# the first time. Part of Settings › General › Keep games on screen.
BORDERLESS = [  # (emulator program pattern, settings files near the program or in the user's folders, line pattern, replacement)
    (r"^rpcs3", ["{dir}/config/config.yml", "{dir}/config.yml"], r"^(\s*Exclusive Fullscreen Mode:\s*)(Automatic|Enable)\s*$", r"\g<1>Disable"),
    (r"eden|eglantine|yuzu|suyu|sudachi|citron", ["{appdata}/eglantine/config/qt-config.ini", "{appdata}/eden/config/qt-config.ini",  # (newer Eglantine has its own folder)
                                                 "{appdata}/yuzu/config/qt-config.ini", "{dir}/user/config/qt-config.ini"],
     r"^(fullscreen_mode=)1\s*$", r"\g<1>0"),  # 0 borderless windowed, 1 exclusive
    (r"^dolphin", ["{appdata}/Dolphin Emulator/Config/GFX.ini", "{dir}/User/Config/GFX.ini"], r"^(BorderlessFullscreen\s*=\s*)False\s*$", r"\g<1>True"),
    (r"^duckstation", ["{documents}/DuckStation/settings.ini", "{dir}/settings.ini"], r"^(ExclusiveFullscreenControl\s*=\s*)(Automatic|Allowed)\s*$", r"\g<1>Disallowed"),
    (r"^pcsx2", ["{documents}/PCSX2/inis/PCSX2.ini", "{dir}/inis/PCSX2.ini"], r"^(ExclusiveFullscreenControl\s*=\s*)(-1|1)\s*$", r"\g<1>0"),
    (r"^retroarch", ["{dir}/retroarch.cfg"], r'^(video_windowed_fullscreen\s*=\s*)"false"\s*$', r'\g<1>"true"'),
]


def make_borderless(program):
    """Switch this emulator's own settings to borderless fullscreen where they'd allow exclusive. Returns the files changed."""
    name = os.path.basename(program or "").lower()
    places = {"dir": os.path.dirname(program or ""), "appdata": os.environ.get("APPDATA", ""), "documents": os.path.join(os.path.expanduser("~"), "Documents")}
    changed = []
    for pattern, files, line, repl in BORDERLESS:
        if not re.search(pattern, name):
            continue
        for f in files:
            path = os.path.normpath(f.format(**places))
            try:
                with open(path, encoding="utf-8", newline="") as fh:
                    text = fh.read()
            except (OSError, UnicodeDecodeError):
                continue
            new = re.sub(line, repl, text, flags=re.M)
            if new == text:
                continue
            try:
                if not os.path.exists(path + ".bak-borderless"):
                    shutil.copy2(path, path + ".bak-borderless")
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    fh.write(new)
                changed.append(path)
            except OSError:
                pass
    return changed


def sync_autostart():
    """Keep the sign-in entry pointing at this exe, wherever it has been moved since, once setup has been through it."""
    if not autostart_copy() or not profile().get("setupDone"):
        return
    import winreg
    mode = config().get("startup")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            current = winreg.QueryValueEx(k, "Ultra Front End")[0]
    except OSError:
        current = None
    if current != startup_command(mode):
        set_autostart(mode)


RUNNING = {}  # game id -> the process its launch started (a launcher may hand over to a child, see process_tree)
SEEN_PIDS = {}  # that process' pid -> {every descendant seen: when it started}, since a launcher that exits cuts the game off from it (game_tree)


def process_birth(pid):
    """When this process started, or 0 if it has gone. Windows reuses pids, so a pid alone doesn't say it is still the same program."""
    import ctypes
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(ctypes.c_ulonglong)] * 4
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return 0
    times = [ctypes.c_ulonglong() for _ in range(4)]
    ok = k32.GetProcessTimes(h, *[ctypes.byref(x) for x in times])
    code = ctypes.c_ulong()
    live = k32.GetExitCodeProcess(h, ctypes.byref(code)) and code.value == 259  # STILL_ACTIVE
    k32.CloseHandle(h)
    return times[0].value if ok and live else 0


def process_tree(pid):
    """The launched process and its descendants that are still running (launchers hand over to the game itself)."""
    import ctypes
    import ctypes.wintypes as W

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD), ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", W.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
    k32 = ctypes.windll.kernel32
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    e, parents = Entry(), {}
    e.dwSize = ctypes.sizeof(Entry)
    if k32.Process32FirstW(snap, ctypes.byref(e)):
        while True:
            parents[e.th32ProcessID] = e.th32ParentProcessID
            if not k32.Process32NextW(snap, ctypes.byref(e)):
                break
    k32.CloseHandle(snap)
    tree = {pid}  # even if it has exited: its children still name it as their parent
    while True:
        more = {p for p, pp in parents.items() if pp in tree and p not in tree}
        if not more:
            break
        tree |= more
    return tree & set(parents)


SPAWN_LOCK = threading.Lock()
PORT_DIRS = {}  # launched pid -> the folder of a PC port


# Games should be started by the frontend window when it's open: Steam only gives a Steam Controller to programs it started
# itself and their children, and the helper in the tray isn't one. The window asks for work at /api/spawn/next.
SPAWN = {"cond": threading.Condition(), "jobs": [], "seen": 0.0, "done": {}, "next": 0, "taken": set()}


class WindowProcess:
    """A game the frontend window started, with the part of Popen the helper uses."""
    def __init__(self, pid):
        self.pid, self.birth = pid, process_birth(pid)

    def poll(self):
        return None if self.birth and process_birth(self.pid) == self.birth else 0

    def wait(self):
        while self.poll() is None:
            time.sleep(1)


def spawn_via_window(cmd, cwd, console=False):
    with SPAWN["cond"]:
        if time.time() - SPAWN["seen"] > 25:
            return None
        SPAWN["next"] += 1
        job = SPAWN["next"]
        SPAWN["jobs"].append({"id": job, "cmd": cmd, "cwd": cwd, "console": console})
        SPAWN["cond"].notify_all()
        SPAWN["cond"].wait_for(lambda: job in SPAWN["done"] or job in SPAWN["taken"], timeout=6)
        if job not in SPAWN["done"] and job not in SPAWN["taken"]:  # the window didn't come for it: started here instead,
            SPAWN["jobs"] = [j for j in SPAWN["jobs"] if j["id"] != job]  # and taken back so the window can't start it too
            return None
        # The window has it. A game that needs administrator rights waits on Windows' prompt for as long as it's up:
        # waited for, never started a second time from here (two prompts, two copies)
        SPAWN["cond"].wait_for(lambda: job in SPAWN["done"], timeout=900)
        SPAWN["taken"].discard(job)
        pid, error = SPAWN["done"].pop(job, (0, T("The game didn't start: Windows didn't answer")))
    if error:
        raise ValueError(error)
    return WindowProcess(pid) if pid else None


def spawn_next():
    """Long poll for the frontend window: the next program to start."""
    with SPAWN["cond"]:
        SPAWN["seen"] = time.time()
        SPAWN["cond"].wait_for(lambda: SPAWN["jobs"], timeout=20)
        SPAWN["seen"] = time.time()
        if not SPAWN["jobs"]:
            return {}
        job = SPAWN["jobs"].pop(0)
        SPAWN["taken"].add(job["id"])
        SPAWN["cond"].notify_all()
        return job


def spawn_done(job, pid, error=""):
    with SPAWN["cond"]:
        SPAWN["done"][job] = (pid, error or ("" if pid else T("The game didn't start")))
        SPAWN["cond"].notify_all()


def spawn(cmd, cwd, window=True, console=False):
    window = window and not re.search(r"azahar", os.path.basename(cmd[0]), re.I)  # it freezes at start under Steam's overlay
    proc = spawn_via_window(cmd, cwd, console) if window else None
    return proc or local_spawn(cmd, cwd, console)


def console_program(path):
    """A game that runs in a console window (a .bat or .cmd, or a console program such as a roguelike): it starts with
    its console showing. Every other child of the helper starts without one, so no console flashes over the screen."""
    if path.lower().endswith((".bat", ".cmd")):
        return True
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
        pe = int.from_bytes(head[0x3C:0x40], "little")
        return head[:2] == b"MZ" and head[pe:pe + 4] == b"PE\0\0" and int.from_bytes(head[pe + 0x5C:pe + 0x5E], "little") == 3  # IMAGE_SUBSYSTEM_WINDOWS_CUI
    except (OSError, ValueError):
        return False


def local_spawn(cmd, cwd, console=False, elevate=True, extra_env=None):
    """Start a game. The packaged exe's unpack folder is on its DLL search path and children inherit it, so an emulator would
    load our vcruntime140.dll instead of the system's (RPCS3 refuses to run on it): clear that for the moment of starting.
    extra_env: variables added for this program only (side by side's SDL hint)."""
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle:
        return start_program(cmd, cwd, {**os.environ, **extra_env} if extra_env else None, console=console, elevate=elevate)
    import ctypes
    # nor where it was unpacked: Steam started from here would hand that on to the frontend it launches, which would then run
    # from this copy's unpack folder and lose it when this copy goes
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_")}
    env["PATH"] = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if not p.startswith(bundle))
    env.update(extra_env or {})
    set_dir = ctypes.windll.kernel32.SetDllDirectoryW
    set_dir.argtypes = [ctypes.c_wchar_p]
    with SPAWN_LOCK:
        set_dir(None)
        try:
            return start_program(cmd, cwd, env, console, elevate)
        finally:
            set_dir(bundle)


def start_program(cmd, cwd, env=None, console=False, elevate=True):
    """Popen, or for a program that insists on running as administrator (Windows refuses it with error 740), Windows'
    "Run as administrator", which asks first (not with elevate=False: the error is raised). Either way the game is followed while it runs."""
    try:
        return subprocess.Popen(cmd, cwd=cwd, env=env, **({"creationflags": 0x10} if console else {}))  # CREATE_NEW_CONSOLE
    except OSError as e:
        if getattr(e, "winerror", 0) != 740 or not elevate:
            raise
    return run_as_admin(cmd, cwd)


def run_as_admin(cmd, cwd):
    import ctypes
    import ctypes.wintypes as W

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", W.DWORD), ("fMask", W.ULONG), ("hwnd", W.HWND), ("lpVerb", W.LPCWSTR), ("lpFile", W.LPCWSTR), ("lpParameters", W.LPCWSTR),
                    ("lpDirectory", W.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", W.HINSTANCE), ("lpIDList", ctypes.c_void_p), ("lpClass", W.LPCWSTR),
                    ("hkeyClass", W.HKEY), ("dwHotKey", W.DWORD), ("hIcon", W.HANDLE), ("hProcess", W.HANDLE)]
    shell, k32 = ctypes.WinDLL("shell32", use_last_error=True), ctypes.WinDLL("kernel32")
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(Info)]
    k32.GetProcessId.argtypes = k32.CloseHandle.argtypes = [W.HANDLE]
    info = Info(cbSize=ctypes.sizeof(Info), fMask=0x40 | 0x100, lpVerb="runas", lpFile=cmd[0], lpParameters=subprocess.list2cmdline(cmd[1:]),
                lpDirectory=cwd or None, nShow=1)  # NOCLOSEPROCESS | NOASYNC, shown normally
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        if ctypes.get_last_error() == 1223:
            raise ValueError(T("This game needs administrator rights, and Windows' permission prompt was cancelled"))
        raise ValueError(T("This game needs administrator rights, and Windows couldn't start it that way"))
    try:
        pid = k32.GetProcessId(info.hProcess)
    finally:
        k32.CloseHandle(info.hProcess)
    return WindowProcess(pid)


def exe_processes(path):
    """Running copies of one program file (Windows): their process ids."""
    want = os.path.normcase(os.path.abspath(path))
    return {pid for pid in folder_processes(os.path.dirname(want)) if os.path.normcase(process_image(pid)) == want}


def folder_processes(folder):
    """Running programs whose exe lives in this folder or below it."""
    import ctypes
    import ctypes.wintypes as W
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, W.DWORD, ctypes.c_wchar_p, ctypes.POINTER(W.DWORD)]
    pids, got = (W.DWORD * 4096)(), W.DWORD()
    ctypes.windll.psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(got))
    root, found = os.path.normcase(folder.rstrip("\\/")) + os.sep, set()
    for pid in pids[:got.value // 4]:
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            buf, n = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) and os.path.normcase(buf.value).startswith(root):
                found.add(pid)
            k32.CloseHandle(h)
    return found


def game_tree(pid):
    """Everything still running from a launch, following the game after its launcher has exited."""
    seen = SEEN_PIDS.setdefault(pid, {pid: process_birth(pid)})

    def follow():
        for p, born in list(seen.items()):
            now = process_birth(p)
            if now != born or not now:
                seen.pop(p, None)  # exited, or its pid now belongs to some other program (two threads walk this)
                if now:
                    continue
            found = {q: process_birth(q) for q in process_tree(p)}  # an exited launcher's children still name it as their parent
            seen.update({q: at for q, at in found.items() if not at or at >= born})
    follow()
    if not seen and pid in PORT_DIRS:  # a launcher gone before its child could be followed: look for the port's own programs
        seen.update({q: process_birth(q) for q in folder_processes(PORT_DIRS[pid])})
        follow()
    return set(seen)


def wait_game(game, proc, start):
    """Runs until the game has really ended: a launcher exiting isn't the game exiting."""
    last = time.time()
    while True:  # often at first: a launcher can be gone in moments, and its children are only found from a pid seen in time
        if game_tree(proc.pid) or proc.poll() is None:
            last = time.time()
        elif time.time() - last > 3:
            break
        time.sleep(0.2 if time.time() - start < 30 else 2)
    record_play(game["id"])  # last played; the time itself is counted when its session ends (session_end)
    if RUNNING.get(game["id"]) is proc:  # not if the game has been started again meanwhile
        del RUNNING[game["id"]]
        session_end(game["id"])
    SEEN_PIDS.pop(proc.pid, None)


FOCUS = [0]
LAUNCHING = set()  # games whose launch screen is still up; the page asks /api/launching


EXITED_EARLY, LAUNCH_CANCEL = set(), set()


def hold_until_fullscreen(game_id, pid, timeout=25):
    """Keep the frontend's launch screen on top, hiding emulator and launcher windows, until the game fills the screen."""
    import ctypes
    import ctypes.wintypes as W
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
    frontend = frontend_window()
    if frontend:
        user32.SetWindowPos(frontend, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0013)  # HWND_TOPMOST, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    w, h = screen_size()

    def fullscreen_window(tree):
        found = []

        def cb(hwnd, _):
            p, r = ctypes.c_ulong(), W.RECT()
            user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(p))
            user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
            if p.value in tree and user32.IsWindowVisible(ctypes.c_void_p(hwnd)) and r.right - r.left >= w and r.bottom - r.top >= h:
                found.append(hwnd)
            return True
        user32.EnumWindows(proto(cb), 0)
        return found[0] if found else None

    def run():
        deadline, window = time.time() + timeout, None
        while time.time() < deadline and not window and game_id not in LAUNCH_CANCEL:
            time.sleep(0.25)
            tree = game_tree(pid)
            if not tree and time.time() > deadline - timeout + 5:
                EXITED_EARLY.add(game_id)  # gone in 5 s with no window: the launch screen says so
                break
            window = fullscreen_window(tree)
        time.sleep(0.6 if window else 0)  # let it draw its first frame
        if frontend:
            user32.SetWindowPos(frontend, ctypes.c_void_p(-2), 0, 0, 0, 0, 0x0013)  # HWND_NOTOPMOST
        if window:
            take_foreground(window)
            behind_game(frontend, window)
        LAUNCHING.discard(game_id)
        if game_id in LAUNCH_CANCEL:  # B on the launch screen: leave the game where it is
            return LAUNCH_CANCEL.discard(game_id)
        focus_process(pid, timeout=8)
    threading.Thread(target=run, daemon=True).start()


RUN_NOW = {}  # game id -> (window, process id), kept current by watch_running
RUN_DIRS = [0.0, {}]


def shared_dirs():
    """Folders that hold all sorts besides one game (Downloads, the Desktop, this app's own): a game kept loose in one
    isn't tracked by its folder, or everything else there (this app included) would count as that game running."""
    home = os.path.expanduser("~")
    dirs = [home] + [os.path.join(home, d) for d in ("Downloads", "Desktop", "Documents", "OneDrive", os.path.join("OneDrive", "Desktop"),
                                                    os.path.join("OneDrive", "Documents"))]
    dirs += [os.environ.get(v, "") for v in ("ProgramFiles", "ProgramFiles(x86)", "SystemRoot", "PUBLIC")]
    dirs.append(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)))
    return {os.path.normcase(os.path.normpath(d)) for d in dirs if d}


SHARED_DIRS = shared_dirs()


def game_folders():
    """Install folder -> game id, for spotting games however they were started. Refreshed once a minute."""
    if time.time() - RUN_DIRS[0] < 60:
        return RUN_DIRS[1]
    found, sp = {}, steam_path()
    add = lambda path, game: found.__setitem__(os.path.normcase(os.path.normpath(path)) + os.sep, game)
    libs = [sp] if sp else []
    if sp:
        try:
            for v in (ci(vdf(read(os.path.join(sp, "steamapps", "libraryfolders.vdf"))), "libraryfolders") or {}).values():
                if isinstance(v, dict) and v.get("path"):
                    libs.append(v["path"])
        except OSError:
            pass
    ids = {str(g.get("appid")): g["id"] for g in STATE["games"] if g.get("appid")}
    for lib in dict.fromkeys(os.path.normcase(os.path.normpath(p)) for p in libs):
        for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            try:
                st = ci(vdf(read(acf)), "AppState") or {}
            except OSError:
                continue
            if ids.get(str(ci(st, "appid"))) and ci(st, "installdir"):
                add(os.path.join(lib, "steamapps", "common", ci(st, "installdir")), ids[str(ci(st, "appid"))])
    for item in glob.glob(os.path.join(EPIC_DIR, "**", "*.item"), recursive=True):
        try:
            m = json.loads(read(item))
            if m.get("InstallLocation") and f"epic-{m.get('AppName')}" in STATE["byId"]:
                add(m["InstallLocation"], f"epic-{m['AppName']}")
        except (OSError, ValueError):
            pass
    for g in STATE["games"]:
        L = g.get("launch") or {}
        if g.get("folder"):
            add(g["folder"], g["id"])
        elif L.get("type") == "exe" and not L.get("noFolder") and len(os.path.dirname(L.get("exe", ""))) > 12:  # never a whole drive or Windows itself
            if os.path.normcase(os.path.normpath(os.path.dirname(L["exe"]))) not in SHARED_DIRS:
                add(os.path.dirname(L["exe"]), g["id"])
    RUN_DIRS[0], RUN_DIRS[1] = time.time(), found
    return found


def watch_running():
    """Which games have a window open, started from here or not: by install folder, plus anything this helper started."""
    import ctypes
    import ctypes.wintypes as W
    user32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, W.DWORD, ctypes.c_wchar_p, ctypes.POINTER(W.DWORD)]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def image(pid):
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return ""
        buf, size = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
        ok = k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        k32.CloseHandle(h)
        return os.path.normcase(buf.value) if ok else ""

    seen_at = [0.0]
    while True:
        time.sleep(3)
        try:
            windows = []

            def cb(hwnd, _):
                p, r = ctypes.c_ulong(), W.RECT()
                h = ctypes.c_void_p(hwnd)
                user32.GetWindowThreadProcessId(h, ctypes.byref(p))
                user32.GetWindowRect(h, ctypes.byref(r))
                if user32.IsWindowVisible(h) and (user32.IsIconic(h) or (r.right - r.left >= 300 and r.bottom - r.top >= 200)):
                    windows.append((hwnd, p.value))
                return True
            user32.EnumWindows(proto(cb), 0)
            folders, now = game_folders(), {}
            paths = {pid: image(pid) for pid in {w[1] for w in windows}}
            for hwnd, pid in windows:
                hit = max((d for d in folders if paths[pid].startswith(d)), key=len, default=None)
                if hit and pid != os.getpid() and not re.search(r"game frontend|ultrafrontend|ultra front end", paths[pid]):  # (paths are lower case)
                    now.setdefault(folders[hit], (hwnd, pid))
            for game, proc in list(RUNNING.items()):
                tree = game_tree(proc.pid)
                if tree and game not in now:
                    window = next((w for w in windows if w[1] in tree), None)
                    now[game] = window or (None, proc.pid)
            for game in list(SBS):  # side by side: running while either copy is
                tree = sbs_pids(game)
                if tree and game not in now:
                    now[game] = next((w for w in windows if w[1] in tree), None) or (None, min(tree))
            RUN_NOW.clear()
            RUN_NOW.update(now)
            if time.time() - seen_at[0] > 60:  # the open session's game is still there: kept, so a crash can't overcount
                seen_at[0] = time.time()
                session = open_session()
                if session and session["game"] in now:
                    session_seen(session["game"])
            if RECORD["proc"] and RECORD["entry"]["game"] not in now and time.time() - RECORD["entry"]["created"] > 10:
                stop_recording()  # the game has closed
        except Exception:
            pass


def hud_visible():
    """Only over a game: not on the frontend, and not behind the in-game menu."""
    return bool(RUN_NOW) and not overlay_open() and not frontend_in_front()


def hud_installed():
    import hud
    return bool(hud.presentmon(DATA))


def hud_mode(cycle=False, mode=None):
    import hud
    if mode in hud.MODES:  # one chosen from the list in Settings
        hud.MODE[0] = mode
        store("hud.json", {"mode": hud.MODE[0]})
    elif cycle:
        hud.MODE[0] = hud.MODES[(hud.MODES.index(hud.MODE[0]) + 1) % len(hud.MODES)]
        store("hud.json", {"mode": hud.MODE[0]})
    return hud.MODE[0]


# ---------- Quick Resume (Windows): freeze a running game, to carry on later while the PC stays on ----------
# Off unless switched on for that game (its ⋯ menu). Freezing a game's programs can break online play and trips anti-cheat,
# so a game with anti-cheat in its folder is never frozen. What's frozen is kept in a file, so it can still be woken after
# the helper restarts; quitting the app wakes everything.
QUICK_GAMES, QUICK_PAUSED = "quickresume.json", "paused.json"
QUICK_LOCK = threading.Lock()
ANTI_CHEAT = re.compile(r"easyanticheat|battleye|^beclient|^beservice|vanguard|xigncode|gameguard|nprotect|faceit|punkbuster|ricochet", re.I)


def paused_games():
    """{game id: [[pid, when it started], ..]}, only processes that are still those ones."""
    kept = {}
    for game_id, procs in load(QUICK_PAUSED, {}).items():
        alive = [[p, born] for p, born in procs if born and process_birth(p) == born]
        if alive:
            kept[game_id] = alive
    return kept


def freeze(pid, on):
    import ctypes
    k32, nt = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    call = nt.NtSuspendProcess if on else nt.NtResumeProcess
    call.argtypes = [ctypes.c_void_p]
    h = k32.OpenProcess(0x0800, False, pid)  # PROCESS_SUSPEND_RESUME
    if not h:
        return False
    try:
        return call(h) == 0
    finally:
        k32.CloseHandle(h)


def game_dir(game_id):
    return next((d for d, g in game_folders().items() if g == game_id), "")


def anti_cheat(folder):
    """The name of anti-cheat software found in the game's folder (two levels down), or ''."""
    if not folder or not os.path.isdir(folder):
        return ""
    top = folder.rstrip("\\/")
    for root, dirs, files in os.walk(top):
        hit = next((n for n in dirs + files if ANTI_CHEAT.search(n)), "")
        if hit:
            return hit
        if root[len(top):].count(os.sep) >= 2:
            dirs[:] = []
    return ""


def game_pids(game_id):
    """The running programs that are this game: what was launched and its children, the window's, and its folder's."""
    pids = set()
    proc = RUNNING.get(game_id)
    if proc:
        pids |= game_tree(proc.pid)
    window = RUN_NOW.get(game_id)
    if window:
        pids |= {window[1]} | set(process_tree(window[1]))
    folder = game_dir(game_id)
    if folder:
        pids |= folder_processes(folder)
    return {p for p in pids if p and p != os.getpid()}


def quick_pause(game_id):
    if game_id not in load(QUICK_GAMES, []):
        raise ValueError(T("Turn Quick Resume on for this game first"))
    with QUICK_LOCK:
        found = anti_cheat(game_dir(game_id))
        if found:
            raise ValueError(T("This game uses anti-cheat ({found}), so it can't be paused", found=found))
        pids = game_pids(game_id)
        if not pids:
            raise ValueError(T("The game isn't running"))
        import ctypes
        hwnd = (RUN_NOW.get(game_id) or (None, 0))[0]
        if hwnd:  # out of the way first: a frozen window can't be moved
            ctypes.windll.user32.ShowWindowAsync(ctypes.c_void_p(hwnd), 6)  # SW_MINIMIZE
            time.sleep(1)
        frozen = [[p, process_birth(p)] for p in pids if freeze(p, True)]
        if not frozen:
            raise ValueError(T("Windows wouldn't let the game be paused (it may run as administrator)"))
        store(QUICK_PAUSED, {**paused_games(), game_id: frozen})
    session_end(game_id)  # paused time isn't play time
    front = frontend_window()
    if front:
        raise_window(front, 2)


def quick_wake(game_id):
    """Unfreeze a paused game: True if it was paused."""
    with QUICK_LOCK:
        paused = paused_games()
        procs = paused.pop(game_id, None)
        if not procs:
            return False
        for pid, _ in procs:
            freeze(pid, False)
        store(QUICK_PAUSED, paused)
    return True


def quick_wake_all():
    for game_id in list(paused_games()):
        quick_wake(game_id)


def quick_set(game_id, on):
    games = [g for g in load(QUICK_GAMES, []) if g != game_id]
    if on:
        found = anti_cheat(game_dir(game_id))
        if found:
            raise ValueError(T("This game uses anti-cheat ({found}), so Quick Resume stays off", found=found))
        games.append(game_id)
    else:
        quick_wake(game_id)
    store(QUICK_GAMES, games)


def running_resume(game_id):
    if quick_wake(game_id):
        session_start(game_id)
    if game_id in SBS:  # side by side: the first copy in front, with no key pressed
        return sbs_resume(game_id)
    import ctypes
    hwnd = (RUN_NOW.get(game_id) or (None, 0))[0]
    if hwnd:
        if ctypes.windll.user32.IsIconic(ctypes.c_void_p(hwnd)):
            ctypes.windll.user32.ShowWindow(ctypes.c_void_p(hwnd), 9)  # SW_RESTORE
        take_foreground(hwnd)
    return bool(hwnd)


def running_close(game_id):
    quick_wake(game_id)
    entry = RUN_NOW.pop(game_id, None)
    if game_id in SBS:  # side by side: both copies this app started, and nothing else
        sbs_close(game_id)
    elif entry:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(entry[1])], capture_output=True)
    session_end(game_id)


def hold_steam_launch(game_id, timeout=30):
    """Steam games: keep the launch screen over Steam's own windows until a window from the game's install folder appears.
    The timeout matters: if Steam itself is asking something (a cloud conflict, say), it comes into view by then."""
    import ctypes
    import ctypes.wintypes as W
    user32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, W.DWORD, ctypes.c_wchar_p, ctypes.POINTER(W.DWORD)]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    frontend = frontend_window()
    if frontend:
        user32.SetWindowPos(frontend, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0013)  # HWND_TOPMOST, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE

    def image(pid):
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        buf, size = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
        ok = k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        k32.CloseHandle(h)
        return buf.value.lower() if ok else ""

    # this game's own install folder, so another Steam game that's still open isn't taken for it
    try:
        own = tuple(d for d, g in game_folders().items() if g == game_id)
    except Exception:
        own = ()
    mine = (lambda path: path.startswith(own)) if own else (lambda path: "steamapps" in path)

    def game_window():
        found = []

        def cb(hwnd, _):
            p, r = ctypes.c_ulong(), W.RECT()
            user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(p))
            user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
            if user32.IsWindowVisible(ctypes.c_void_p(hwnd)) and r.right - r.left >= 600 and r.bottom - r.top >= 300 and mine(image(p.value)):
                found.append(hwnd)
            return True
        user32.EnumWindows(proto(cb), 0)
        return found[0] if found else None

    def run():
        deadline, window = time.time() + timeout, None
        while time.time() < deadline and not window:
            time.sleep(0.3)
            window = game_window()
        time.sleep(0.6 if window else 0)  # let it draw its first frame
        if frontend:
            user32.SetWindowPos(frontend, ctypes.c_void_p(-2), 0, 0, 0, 0, 0x0013)  # HWND_NOTOPMOST
        if window:
            take_foreground(window)
            behind_game(frontend, window)
        LAUNCHING.discard(game_id)
    threading.Thread(target=run, daemon=True).start()


def take_foreground(hwnd):
    """Windows refuses the foreground to a background program, unless it shares input with the window that has it."""
    import ctypes
    user32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.SetForegroundWindow.argtypes = user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
    theirs, ours = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None), k32.GetCurrentThreadId()
    user32.keybd_event(0x12, 0, 0, OWN_KEYS)  # a tap of Alt also counts as this program's input
    user32.keybd_event(0x12, 0, 2, OWN_KEYS)
    attached = theirs and theirs != ours and user32.AttachThreadInput(ours, theirs, True)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    if attached:
        user32.AttachThreadInput(ours, theirs, False)


def behind_game(frontend, game):
    """Put the frontend's window just under the game's, now and again a moment later: dropping topmost lifts a window above
    every normal one, and some games make their real window after the first, so the game could end up underneath."""
    import ctypes
    user32 = ctypes.windll.user32
    user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    def place():
        if frontend and game and user32.IsWindow(ctypes.c_void_p(game)):
            user32.SetWindowPos(frontend, game, 0, 0, 0, 0, 0x0013)  # after the game's window; SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
    place()
    threading.Timer(1.5, place).start()


def focus_process(pid, timeout=120):
    """Bring the launched game's window to the front once it exists. The helper runs in the background (the tray), and
    Windows won't let a background process' children take the foreground by themselves, so a game would open behind the
    fullscreen frontend. Keeps watching a few seconds after the first window for launchers that hand over to the game."""
    import ctypes
    import ctypes.wintypes as W
    user32 = ctypes.windll.user32
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def windows_of(pids):
        found = []

        def cb(hwnd, _):
            p = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            if p.value in pids and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):  # top-level, not owned
                r = W.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                if r.right - r.left >= 300 and r.bottom - r.top >= 200:
                    found.append((hwnd, (r.right - r.left) * (r.bottom - r.top)))
            return True
        user32.EnumWindows(proto(cb), 0)
        return [h for h, _ in sorted(found, key=lambda x: -x[1])]

    FOCUS[0] += 1
    token = FOCUS[0]

    def run():
        # Only the latest request runs, or two windows pass the focus back and forth and the screen flickers. Each window is
        # brought forward once, plus a couple of tries if something else (Steam's menu) takes it back; never restored
        # unless minimized, since that alone makes a fullscreen window redraw.
        deadline, settled, shown, tries = time.time() + timeout, None, set(), 0
        while time.time() < deadline and FOCUS[0] == token and (settled is None or time.time() < settled):
            time.sleep(0.5)
            tree = game_tree(pid)
            if not tree:
                return
            wins = windows_of(tree)
            fg = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(fg))
            if not wins or fg.value in tree and wins[0] in shown:
                continue
            if wins[0] in shown and tries >= 2:
                return
            tries += wins[0] in shown
            hwnd = wins[0]
            if fg.value not in tree or hwnd not in shown:  # it can have the focus and still be under the frontend
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                take_foreground(hwnd)
            if settled is None or wins[0] not in shown:
                settled = time.time() + 20  # a launcher's window, or a slow emulator's, may give way to the game's: keep watching
            shown.add(hwnd)
    threading.Thread(target=run, daemon=True).start()


# ---------- in-game display (add-ons) ----------
# A small card in the top-right corner over the game, for add-ons: a print's progress, a timer. It never takes the
# focus or the clicks (the game keeps both), and it's only there while a game is running and an add-on has something
# to show. A third copy of the program with --hud shows app/hud.html, which asks here every two seconds.
HUD = {"items": {}, "proc": None}
HUD_PLACES = ("top-left", "top", "top-right", "bottom-left", "bottom", "bottom-right")  # where on the screen the card goes
HUD_LOCK = threading.Lock()


def hud_alive():
    return HUD["proc"] is not None and HUD["proc"].poll() is None


def fresh_env():
    """The environment for starting this app's own exe again: told to unpack itself afresh (PyInstaller would otherwise
    run it on this copy's unpacked files, which after an update are an older version's)."""
    return dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")


def step(v, limit=100):
    """A volume step from a request: a whole number from -limit to limit (anything else, like 1e400, is 0 or the limit)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0
    return 0 if v != v else int(max(-limit, min(limit, v)))


def hud_set(addon_id, item):
    """One add-on's card: {icon, text, sub, progress 0-100}, or None to take it away."""
    addon_id = str(addon_id or "")[:40]
    if item and not isinstance(item, dict):
        raise ValueError(T("A card is an object: {icon, text, sub, progress}"))
    if not item:
        HUD["items"].pop(addon_id, None)
    else:
        prog = item.get("progress")
        prog = prog if isinstance(prog, (int, float)) and not isinstance(prog, bool) and math.isfinite(prog) else None  # (Infinity breaks the card's page)
        image = str(item.get("image") or "")
        HUD["items"][addon_id] = {"icon": str(item.get("icon") or "")[:20], "text": str(item.get("text") or "")[:80],
                                  "image": image[:300] if image.startswith("/api/") else "",
                                  "place": item.get("place") if item.get("place") in HUD_PLACES else "top-left",
                                  "sub": str(item.get("sub") or "")[:100], "t": time.time(),
                                  "progress": max(0, min(100, float(prog))) if prog is not None else None}
    hud_start()


def hud_items():
    now = time.time()
    items = dict(HUD["items"])  # (a copy: add-ons change theirs from other requests meanwhile)
    for k in [k for k, v in items.items() if now - v["t"] > 120]:  # an add-on that stopped telling: its card goes
        HUD["items"].pop(k, None)
        items.pop(k)
    return [{k: v for k, v in it.items() if k != "t"} for it in items.values()]


def hud_start():
    if not (getattr(sys, "frozen", False) and open_session() and hud_items()):
        return
    with HUD_LOCK:
        if not hud_alive():
            HUD["proc"] = subprocess.Popen([frontend_exe(), "--hud"], cwd=os.path.dirname(frontend_exe()), env=fresh_env())


def hud_view():
    items = hud_items()
    # size: the card's scale (1 = normal), from data/hud-card.json, so it can be tuned without a restart
    size = load("hud-card.json", {}).get("size", 1)
    return {"items": items, "quit": not open_session() or not items, "hidden": overlay_open(), "place": items[0]["place"] if items else "top-left",
            "size": max(.5, min(2.0, float(size))) if isinstance(size, (int, float)) else 1}


# ---------- in-game overlay ----------
# Hold View + Start in a game: a see-through topmost window opens over it, like Steam's, while the game keeps running. It's a
# second copy of the program with --overlay showing app/overlay.html.
OVERLAY = {"proc": None, "game": None, "pids": [], "opened": 0.0, "shown": False}
OVERLAY_LOCK = threading.Lock()
OVERLAY_COND = threading.Condition()  # the overlay process waits on this to be shown or hidden (/api/overlay/wake)


def overlay_alive():
    return OVERLAY["proc"] is not None and OVERLAY["proc"].poll() is None


def overlay_open():
    """The menu is on screen over the game (its process may also be waiting, hidden, for the next time)."""
    return overlay_alive() and OVERLAY["shown"]


def overlay_show(shown):
    with OVERLAY_COND:
        OVERLAY["shown"] = shown
        OVERLAY_COND.notify_all()


def overlay_process(warm):
    """Start the overlay program: warm (hidden, waiting) as a game starts, or shown at once if none was ready."""
    with OVERLAY_LOCK:
        if overlay_alive():
            return OVERLAY["proc"]
        proc = subprocess.Popen([frontend_exe(), "--overlay", *(["--warm"] if warm else [])], cwd=os.path.dirname(frontend_exe()), env=fresh_env())
        OVERLAY["proc"] = proc

    def wait():
        proc.wait()
        overlay_finish(proc)
    threading.Thread(target=wait, daemon=True).start()
    return proc


def warm_overlay():
    """Made ahead while the game is still starting (so no window of ours appears once it's playing): opening the menu
    is then only the slide."""
    if getattr(sys, "frozen", False) and open_session() and not overlay_alive():
        overlay_process(warm=True)


def overlay_wake(want, timeout=25):
    """The overlay process asks: wait until the menu is wanted ("open") or put away ("hide"). "quit" once the game is over."""
    with OVERLAY_COND:
        OVERLAY_COND.wait_for(lambda: OVERLAY["shown"] == (want == "open"), timeout=timeout)
        if OVERLAY["shown"] == (want == "open"):
            return {want: True, "scale": PAGE_LOOK["scale"]}  # (the page's UI scale: the menu's window widens with it)
    if want == "open" and not open_session():
        return {"quit": True}
    return {"wait": True}


def fullscreen_process():
    """The process of the foreground window, if that window has no title bar and covers the whole screen."""
    import ctypes
    import ctypes.wintypes as W
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = user32.GetForegroundWindow()
    r, pid = W.RECT(), ctypes.c_ulong()
    user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
    user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    style = user32.GetWindowLongW(ctypes.c_void_p(hwnd), -16) & 0xFFFFFFFF
    w, h = screen_size()
    if own_window(hwnd):  # the frontend fills the screen too, but it's no game
        return 0
    return pid.value if r.right - r.left >= w and r.bottom - r.top >= h and not style & 0x00C00000 else 0


def toggle_overlay():
    """View + Start: open the overlay over the game being played, close it again, or just open the frontend if no game is."""
    if overlay_open():  # the overlay slides itself out, then resumes; closed here if it doesn't within a few seconds
        proc = OVERLAY["proc"]
        pad_emit("dismiss", "helper")
        threading.Timer(3, lambda: OVERLAY["proc"] is proc and overlay_open() and overlay_action("resume")).start()
        return
    if profile_locked():  # no game's menu for a locked profile (it shows the game and its play time): the lock screen instead
        return open_frontend()
    adopt_game()
    session = open_session()
    running = RUNNING.get(session["game"]) if session else None
    tree = game_tree(running.pid) if running else sbs_pids(session["game"]) if session else set()  # (side by side: both copies)
    if session and not tree:  # a launcher that handed over, or a store game: only a window filling the screen counts
        pid = fullscreen_process()
        tree = process_tree(pid) if pid else set()
    if not tree:
        return open_frontend()
    with OVERLAY_LOCK:
        OVERLAY.update(game=session["game"], pids=sorted(tree), opened=time.time())
    overlay_process(warm=False)  # the waiting one if there is one (it's woken below), else one shown straight away
    overlay_show(True)


def overlay_finish(proc=None):
    """Forget the overlay, once, however it ended."""
    with OVERLAY_LOCK:
        if proc is not None and OVERLAY["proc"] is not proc:
            return
        OVERLAY["pids"], OVERLAY["proc"] = [], None
    overlay_show(False)



# Keys that save a state in each emulator: (modifier, key) as virtual key codes, sent to the game, which keeps the focus.
STATE_KEYS = [(r"dolphin|mesen|melonds", (0x10, 0x70)), (r"azahar|lime3ds|citra", (0x11, 0x43))]  # Shift+F1, Ctrl+C


LOAD_KEYS = [(r"dolphin|mesen|melonds", (0x70,)), (r"azahar|lime3ds|citra", (0x11, 0x56))]  # F1, Ctrl+V


def state_keys(game_id, table=None):
    emu = os.path.basename((STATE["byId"].get(game_id) or {}).get("launch", {}).get("emu", "")).lower()
    return next((keys for pat, keys in (table or STATE_KEYS) if emu and re.search(pat, emu)), None)


def game_in_front(pids):
    """Make sure a save key would reach the game, which hands it the focus: the overlay holds it while it's up."""
    import ctypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    tree = set(pids)
    for p in pids:
        tree |= process_tree(p)
    found = []

    def cb(hwnd, _):
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in tree and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            found.append(hwnd)
        return True
    for _ in range(2):
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
        if pid.value in tree:
            return True
        user32.EnumWindows(proto(cb), 0)
        if found:
            take_foreground(found[0])
        time.sleep(0.4)
    return False


def press_keys(keys):
    import ctypes
    user32 = ctypes.windll.user32
    # The modifier goes down well before the key: Dolphin takes F1 alone as Load, and one press with both at once does Save and Load.
    for vk in keys:
        user32.keybd_event(vk, user32.MapVirtualKeyW(vk, 0), 0, OWN_KEYS)
        time.sleep(0.12)
    for vk in reversed(keys):
        user32.keybd_event(vk, user32.MapVirtualKeyW(vk, 0), 2, OWN_KEYS)
        time.sleep(0.12)


NOW_PLAYING = r"""
[void][Windows.Foundation.IAsyncOperation`1,Windows.Foundation,ContentType=WindowsRuntime]
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$as = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $as.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(3000) | Out-Null; $t.Result }
$mgrT = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
$propT = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties,Windows.Media.Control,ContentType=WindowsRuntime]
$streamT = [Windows.Storage.Streams.IRandomAccessStreamWithContentType,Windows.Storage.Streams,ContentType=WindowsRuntime]
$inT = [Windows.Storage.Streams.IInputStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$s = (Await ($mgrT::RequestAsync()) $mgrT).GetCurrentSession()
[Console]::OutputEncoding = [Text.Encoding]::UTF8
if ($s) {
  $p = Await ($s.TryGetMediaPropertiesAsync()) $propT
  $art = ''
  try {  # the player's album art. PowerShell only reaches the stream as a .NET one through reflection, by its IInputStream side
    if ($p.Thumbnail) {
      $st = Await ($p.Thumbnail.OpenReadAsync()) $streamT
      $net = [System.IO.WindowsRuntimeStreamExtensions].GetMethod('AsStreamForRead', [type[]]@($inT)).Invoke($null, @($st))
      $ms = New-Object System.IO.MemoryStream
      $net.CopyTo($ms)
      if ($ms.Length -gt 0 -and $ms.Length -le 4MB) { $art = [Convert]::ToBase64String($ms.ToArray()) }
    }
  } catch {}
  @{ title = $p.Title; artist = $p.Artist; playing = ($s.GetPlaybackInfo().PlaybackStatus -eq 'Playing'); art = $art; app = $s.SourceAppUserModelId } | ConvertTo-Json -Compress
} else { '{}' }
"""
NP_ART = {"key": "", "data": b"", "type": ""}  # the latest album art, served at /api/nowplaying/art


def now_playing():
    """The song Windows' media controls show (Spotify, a browser, ...), for the overlay."""
    import base64
    code = base64.b64encode(NOW_PLAYING.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", code], capture_output=True, timeout=8, creationflags=0x08000000)  # no console
        out = json.loads(r.stdout.decode("utf-8", "replace").strip() or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
    MEDIA_APP[0] = out.pop("app", "") or MEDIA_APP[0]
    art = out.pop("art", "") or ""
    if art:  # kept here and served by its own address: the page asks for it again only when the picture changes
        import hashlib
        try:
            data = base64.b64decode(art)
        except ValueError:
            data = b""
        if data:
            key = hashlib.sha1(data).hexdigest()[:12]
            if key != NP_ART["key"]:
                kind = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg" if data[:2] == b"\xff\xd8" else "image/bmp" if data[:2] == b"BM" else ""
                NP_ART.update(key=key, data=data, type=kind or "application/octet-stream")
            out["art"] = f"/api/nowplaying/art?v={key}"
    return out


def overlay_tip(title):
    """Once per game: a game seen to minimize when the menu opens (the overlay learns it, overlay-games.json) still pauses
    for a moment then, so the menu says how to stop that. Empty when there's nothing to say, or it was said before."""
    learned, said = load("overlay-games.json", {}), load("overlay-tips.json", [])
    exes = {os.path.basename(process_image(p) or "").lower() for p in OVERLAY["pids"]} - {""}
    exe = next((e for e in sorted(exes) if learned.get(e)), None)
    if not exe or exe in said:
        return ""
    store("overlay-tips.json", said + [exe])
    return T("{title} pauses for a moment when this menu opens, because it runs in true fullscreen. Set it to borderless window in its own display settings to keep it running.", title=title)


def overlay_state(tip=False):
    g = STATE["byId"].get(OVERLAY["game"]) or {}
    session = open_session() or {}
    return {"open": overlay_open(), "title": g.get("title", T("Game")), "cover": g.get("cover", ""), "minutes": g.get("minutes", 0),
            "session": int((time.time() - session.get("start", time.time())) / 60), "recording": bool(RECORD["proc"]), "hud": hud_mode() if hud_installed() else None, "savestate": bool(state_keys(OVERLAY["game"])),
            "pause": bool(OVERLAY["game"] in load(QUICK_GAMES, []) and not anti_cheat(game_dir(OVERLAY["game"]))),  # as quick_pause allows it
            "battery": PAD_BATTERY[0] if time.time() - PAD_RAW[1] < 60 else None, **PAGE_LOOK,
            **({"tip": overlay_tip(g.get("title") or T("This game"))} if tip else {})}


MEDIA_KEYS = {"media-prev": 0xB1, "media-play": 0xB3, "media-next": 0xB0}  # VK_MEDIA_PREV_TRACK, _PLAY_PAUSE, _NEXT_TRACK


def bring_back_game(pids):
    """The game's main window to the front, restored if it minimized itself: the biggest window of the game's processes,
    or a minimized one (which focus_process doesn't see). True if there was one."""
    if not pids:
        return False
    import ctypes
    import ctypes.wintypes as W
    user32 = ctypes.WinDLL("user32")
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    user32.EnumWindows.argtypes = [proto, ctypes.c_void_p]
    for f in (user32.IsWindowVisible, user32.IsIconic):
        f.argtypes = [ctypes.c_void_p]
    user32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    user32.GetWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    tree = set()
    for p in pids:
        tree |= process_tree(p) or {p}
    found = []

    def cb(hwnd, _):
        if hwnd and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):
            pid, r = ctypes.c_ulong(), W.RECT()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in tree:
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                iconic = bool(user32.IsIconic(hwnd))
                found.append((not iconic, (r.right - r.left) * (r.bottom - r.top) if not iconic else 0, hwnd, iconic))
        return True
    user32.EnumWindows(proto(cb), 0)
    if not found:
        return False
    _, _, hwnd, iconic = max(found)
    if iconic:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    take_foreground(hwnd)
    return True


def overlay_action(action):
    proc, game, pids = OVERLAY["proc"], OVERLAY["game"], list(OVERLAY["pids"])
    if action in MEDIA_KEYS:  # the music in Windows' media controls (Spotify, a browser, ...): the keys work whatever has the focus
        return press_keys((MEDIA_KEYS[action],))
    if action in ("savestate", "loadstate"):  # the menu stays open
        keys = state_keys(game, LOAD_KEYS if action == "loadstate" else None)
        if game_in_front(pids):  # the game has to have the focus for its keys, then the overlay takes it back
            press_keys(keys or ())
            menu = frontend_window("Ultra Front End Overlay")
            if menu:
                take_foreground(menu)
        return None
    if proc is None:
        return
    if action in ("pause", "frontend"):  # the game stays behind, not brought back: the frontend comes forward instead
        overlay_show(False)
        if action == "frontend":
            return open_frontend()  # the game keeps running; its Resume (or the menu again) brings it back
        try:
            quick_pause(game)  # freezes it, ends its session and raises the frontend, where Resume wakes it
        except Exception as e:  # it couldn't be frozen: back to the game, as Back to game does, with a card saying why
            if pids:
                focus_process(pids[0], timeout=6)
            hud_set("pause-failed", {"text": T("Couldn't pause the game"), "place": "top",
                                     "sub": str(e) if isinstance(e, ValueError) else T("Windows wouldn't let it be paused")})
            threading.Timer(8, lambda: hud_set("pause-failed", None)).start()
        return
    if action != "close" and pids:  # the game in front first, so closing the overlay doesn't hand the focus to some other window
        bring_back_game(pids)
        time.sleep(0.1)
    if action == "close":  # the game's over: the menu goes with it
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        overlay_finish(proc)
    else:  # put away, ready for the next time: hidden by its own program (it waits on /api/overlay/wake)
        overlay_show(False)
    if action == "close":
        for pid in pids:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
        session_end(game)
        open_frontend()
    elif pids:
        focus_process(pids[0], timeout=6)
        if action == "screenshot":
            threading.Timer(0.8, take_capture, ["screenshot"]).start()
        elif action == "record":  # after the overlay has gone, so it isn't in the video
            threading.Timer(0.8, take_capture, ["record"]).start()


OPENING = [0.0]


def steam_shortcut_id(running=True):
    """The frontend's id as a non-Steam game, if Steam is running (running=False: whether Steam has one at all). Opened through
    Steam, a Steam Controller acts as a gamepad; opened any other way it stays in Steam's desktop layout, as a mouse."""
    root = steam_path()
    if not root or (running and not folder_processes(root)):
        return 0
    exe = os.path.normcase(frontend_exe())
    for f in glob.glob(os.path.join(root, "userdata", "*", "config", "shortcuts.vdf")):
        try:
            with open(f, "rb") as fh:
                entries = re.findall(rb"\x02appid\x00(.{4})\x01AppName\x00([^\x00]*)\x00\x01Exe\x00([^\x00]*)\x00", fh.read(), re.S | re.I)
        except OSError:
            continue
        # the shortcut to this exe, whatever it's called in Steam; else one with the frontend's name
        for appid, name, target in sorted(entries, key=lambda e: os.path.normcase(e[2].decode("utf-8", "replace").strip('" ')) != exe):
            if os.path.normcase(target.decode("utf-8", "replace").strip('" ')) == exe or name.decode("utf-8", "replace").lower() in ("game frontend", "ultra front end"):
                return (int.from_bytes(appid, "little") << 32) | 0x02000000
    return 0




def black_cover(timeout=12):
    """A black screen while Steam starts the frontend, hiding Steam's launching popup. It lifts once the frontend's window
    is up, whose intro starts on black too. A plain Windows window, so it's there at once, and it can never outlast timeout."""
    import ctypes
    import ctypes.wintypes as W

    def run():
        user32 = ctypes.windll.user32
        user32.CreateWindowExW.restype = ctypes.c_void_p
        user32.CreateWindowExW.argtypes = [W.DWORD, ctypes.c_wchar_p, ctypes.c_wchar_p, W.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                           ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        user32.DestroyWindow.argtypes = [ctypes.c_void_p]
        user32.PeekMessageW.argtypes = [ctypes.POINTER(W.MSG), ctypes.c_void_p, W.UINT, W.UINT, W.UINT]
        user32.FindWindowW.restype = ctypes.c_void_p
        user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        ctypes.windll.gdi32.GetStockObject.restype = ctypes.c_void_p
        ctypes.windll.kernel32.GetModuleHandleW.restype = ctypes.c_void_p

        class Kind(ctypes.Structure):
            _fields_ = [("style", W.UINT), ("proc", ctypes.c_void_p), ("extra", ctypes.c_int), ("window_extra", ctypes.c_int), ("module", ctypes.c_void_p), ("icon", ctypes.c_void_p),
                        ("cursor", ctypes.c_void_p), ("brush", ctypes.c_void_p), ("menu", ctypes.c_wchar_p), ("name", ctypes.c_wchar_p)]
        module = ctypes.windll.kernel32.GetModuleHandleW(None)
        # its own window kind with the true black brush: a Static's SS_BLACKRECT is the system's frame colour, which is grey
        user32.RegisterClassW(ctypes.byref(Kind(0, ctypes.cast(user32.DefWindowProcW, ctypes.c_void_p), 0, 0, module, None, None,
                                                ctypes.windll.gdi32.GetStockObject(4), None, "UltraFrontEndCover")))
        w, h = screen_size()
        # WS_EX_TOPMOST | WS_EX_TOOLWINDOW; WS_POPUP | WS_VISIBLE
        cover = user32.CreateWindowExW(0x88, "UltraFrontEndCover", None, 0x90000000, 0, 0, w, h, None, None, module, None)
        if not cover:
            return
        user32.ShowCursor(False)
        msg, deadline, seen = W.MSG(), time.time() + timeout, 0.0
        while time.time() < deadline:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            front = frontend_window()
            if front and user32.IsWindowVisible(front):
                seen = seen or time.time()
                if time.time() - seen > 0.7:  # let it paint its own black first
                    break
            time.sleep(0.02)
        user32.ShowCursor(True)
        user32.DestroyWindow(cover)
    threading.Thread(target=run, daemon=True).start()


def process_image(pid):
    """The exe a process runs, or "" if it can't be read."""
    import ctypes
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = ctypes.c_void_p
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    buf, size = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
    ok = k32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(size))
    k32.CloseHandle(ctypes.c_void_p(h))
    return buf.value if ok else ""


def process_name(pid):
    return os.path.basename(process_image(pid)) or "?"


SYSTEM32 = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32")
POWERSHELL = os.path.join(SYSTEM32, "WindowsPowerShell", "v1.0", "powershell.exe")
# The command line and folder reach PowerShell as variables, so no path can break the script's quoting
START_ALONE = ("try { $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -ErrorAction Stop "
               "-Arguments @{CommandLine = $env:UFE_LINE; CurrentDirectory = $env:UFE_DIR}; exit [int]$r.ReturnValue } catch { exit 1 }")


BROWSE = {"on": False, "at": 0.0}  # the Browser button was used: the controller works the web browser as a mouse
BROWSER_HOME = "https://www.google.com"


def open_browser(url=BROWSER_HOME):
    """The PC's own default web browser (at url), with the controller as its mouse (browser.launcher_mouse)."""
    BROWSE.update(on=True, at=time.time())
    os.startfile(url)
    import browser  # (here: it imports this module)
    bring_forward(browser.default_browser())  # Windows opens it behind the fullscreen frontend


def start_alone(args):
    """Start the exe as a program of its own, as if from the desktop: through WMI its parent isn't this process, so Steam
    doesn't count it as part of a window it launched, and it gets a clean environment (its own unpacked copy)."""
    env = dict(os.environ, UFE_LINE=subprocess.list2cmdline([frontend_exe()] + args), UFE_DIR=ROOT)
    try:
        r = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(START_ALONE.encode("utf-16-le")).decode()],
                           capture_output=True, timeout=60, env=env, creationflags=0x08000000)
        if r.returncode == 0:
            return True
    except subprocess.TimeoutExpired:
        return False  # (it may still have started: never a second copy)
    except (OSError, subprocess.SubprocessError):
        pass
    # PowerShell or WMI not allowed on this PC (antivirus, a work PC's rules): started directly instead, on its own
    # (detached, and out of any job Steam holds this process in), unpacking itself afresh
    try:
        subprocess.Popen([frontend_exe()] + list(args), cwd=os.path.dirname(frontend_exe()), env=fresh_env(), close_fds=True,
                         creationflags=0x00000008 | 0x00000200 | 0x01000000)  # DETACHED_PROCESS | NEW_PROCESS_GROUP | BREAKAWAY_FROM_JOB
        return True
    except OSError:
        try:  # (a job that doesn't allow breaking away)
            subprocess.Popen([frontend_exe()] + list(args), cwd=os.path.dirname(frontend_exe()), env=fresh_env(), close_fds=True,
                             creationflags=0x00000008 | 0x00000200)
            return True
        except OSError:
            return False


def own_window(hwnd):
    """Whether a window belongs to this program (the exe, or Python running it from source). Windows' shell keeps windows of
    its own titled like the page (Windows.Internal.Shell.TabProxyWindow, in explorer), and they outlive the frontend's
    window: looked up by title alone, one of those passes for the frontend, which then never opens."""
    import ctypes
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    image = process_image(pid.value)
    # any exe in this program's folder (whatever it's named, and the .old.exe an update leaves running), or Python from source
    return bool(image) and (os.path.normcase(os.path.dirname(image)) == os.path.normcase(ROOT) or os.path.basename(image).lower().startswith("python"))


def frontend_window(title="Ultra Front End"):
    """The frontend's own top-level window with this exact title, or 0."""
    import ctypes
    user32 = ctypes.windll.user32
    user32.FindWindowExW.restype = ctypes.c_void_p
    user32.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    hwnd = None
    while True:
        hwnd = user32.FindWindowExW(None, hwnd, None, title)
        if not hwnd or own_window(hwnd):
            return hwnd or 0


IN_FRONT = [0.0, False]  # checked often (every frame of the controller loop): the answer is kept a quarter second


def frontend_in_front():
    """Whether the frontend (or its in-game menu) is the window in front. While the frontend shows, Windows can report one of
    its shell windows with the same title as the active one (see own_window), so that counts when the frontend's own window
    is what's on screen."""
    if time.time() - IN_FRONT[0] < 0.25:
        return IN_FRONT[1]
    import ctypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = user32.GetForegroundWindow()
    front = bool(hwnd) and foreground_title().startswith("Ultra Front End") and (own_window(hwnd) or on_screen(frontend_window()))
    IN_FRONT[0], IN_FRONT[1] = time.time(), front
    return front


def on_screen(hwnd):
    """Whether this window is the one showing in the middle of the screen (not minimized, nothing over it)."""
    if not hwnd:
        return False
    import ctypes
    import ctypes.wintypes as W
    user32 = ctypes.windll.user32
    user32.WindowFromPoint.restype = user32.GetAncestor.restype = ctypes.c_void_p
    user32.WindowFromPoint.argtypes = [W.POINT]
    user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    w, h = screen_size()
    return not user32.IsIconic(ctypes.c_void_p(hwnd)) and user32.GetAncestor(user32.WindowFromPoint(W.POINT(w // 2, h // 2)), 2) == hwnd  # GA_ROOT


def raise_window(hwnd, seconds=10):
    """Bring the frontend's own window to the front, restoring it if it was minimized (focus_process looks for a game's biggest
    window, which a minimized one never is). Keeps at it for a few seconds: Steam's own menu can open on the same press."""
    import ctypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    h = ctypes.c_void_p(hwnd)
    FOCUS[0] += 1  # and any game still being brought forward stops trying
    token = FOCUS[0]

    def run():
        deadline, tries = time.time() + seconds, 0
        while time.time() < deadline and tries < 3 and FOCUS[0] == token and user32.IsWindow(h):
            if user32.GetForegroundWindow() != h.value and not (frontend_in_front() and on_screen(h.value)):
                if user32.IsIconic(h):
                    user32.ShowWindow(h, 9)  # SW_RESTORE
                take_foreground(h.value)
                tries += 1
            time.sleep(0.5)
    threading.Thread(target=run, daemon=True).start()


def steam_windows():
    """Steam's own top-level windows on screen (its main window and chats): {hwnd: title}."""
    return windows_of("steamwebhelper.exe")


def windows_of(exe):
    """A program's top-level windows on screen, by its .exe name: {hwnd: title}."""
    import ctypes
    import ctypes.wintypes as W
    user32 = ctypes.WinDLL("user32")  # its own copy: these argtypes stay here
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    user32.EnumWindows.argtypes = [proto, ctypes.c_void_p]
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    user32.GetWindow.restype = ctypes.c_void_p
    user32.IsWindowVisible.argtypes = user32.IsIconic.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    found = {}

    def cb(hwnd, _):
        if not hwnd or not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # on screen, top-level, not owned
            return True
        pid, r = ctypes.c_ulong(), W.RECT()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        if (user32.IsIconic(hwnd) or (r.right - r.left >= 300 and r.bottom - r.top >= 200)) and process_name(pid.value).lower() == exe:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            found[hwnd] = buf.value
        return True
    user32.EnumWindows(proto(cb), 0)
    return found


def open_in_steam(target, title="Steam", timeout=8):
    """Open a steam:// page and bring its window in front of the frontend. The helper isn't the program in front, so Windows
    opens Steam's window behind the fullscreen frontend, and pressing A seemed to do nothing. title: the window wanted (a
    friend's name for a chat; Steam's main window is called Steam). A window that wasn't there before wins: Steam made it for this."""
    import ctypes
    user32 = ctypes.WinDLL("user32")  # its own copy: these argtypes stay here
    user32.IsIconic.argtypes = [ctypes.c_void_p]
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    before = steam_windows()
    FOCUS[0] += 1  # a frontend raise still going stops, so it doesn't pull the frontend back over Steam
    token = FOCUS[0]
    open_target(target)

    def run():
        deadline, start, shown = time.time() + (timeout if before else 60), time.time(), None  # Steam not open yet: starting and signing in takes a while
        while time.time() < deadline and FOCUS[0] == token:
            time.sleep(0.25)
            now = steam_windows()
            new = [h for h in now if h not in before]
            named = [h for h, t in now.items() if t == title] or [h for h, t in now.items() if title.lower() in t.lower()]
            pick = (new or (named if time.time() - start > 0.75 else []) or [None])[0]  # an old window: once Steam has had a moment to make a new one
            if not pick:
                continue
            if user32.GetForegroundWindow() == pick:
                if shown and time.time() - shown > 1.5:  # in front and staying there
                    return
                shown = shown or time.time()
                continue
            if user32.IsIconic(pick):
                user32.ShowWindow(pick, 9)  # SW_RESTORE
            take_foreground(pick)
            shown = None
    threading.Thread(target=run, daemon=True).start()


def open_frontend():
    """The Xbox button: bring the frontend's window to the front, or open it."""
    import ctypes
    user32 = ctypes.windll.user32
    hwnd = frontend_window()
    if hwnd:
        import ctypes.wintypes
        pid, r = ctypes.c_ulong(), ctypes.wintypes.RECT()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
        button_log(f"  raising the open window {hwnd:#x} of pid {pid.value} ({process_name(pid.value)}), visible={bool(user32.IsWindowVisible(ctypes.c_void_p(hwnd)))} "
                   f"minimized={bool(user32.IsIconic(ctypes.c_void_p(hwnd)))} at {r.left},{r.top} {r.right - r.left}x{r.bottom - r.top}")
        raise_window(hwnd)
    elif not os.path.isfile(frontend_exe()) or time.time() - OPENING[0] <= 8:  # its window takes a moment: a double-click asks twice
        button_log("  already opening")
    else:
        OPENING[0] = time.time()
        game_id = steam_shortcut_id()
        button_log(f"  opening through {'Steam' if game_id else 'the exe'}")
        if not game_id:  # with its own unpacked copy: this helper's goes when the helper does, and a newer build replaces it
            proc = subprocess.Popen([frontend_exe()], cwd=os.path.dirname(frontend_exe()), env=fresh_env())
            return focus_process(proc.pid, timeout=30)
        black_cover()
        time.sleep(0.05)  # on screen before Steam's popup can be
        open_target(f"steam://rungameid/{game_id}")

        def bring_forward():
            for _ in range(100):
                time.sleep(0.2)
                hwnd = frontend_window()
                if hwnd:
                    pid = ctypes.c_ulong()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    return focus_process(pid.value, timeout=10)
        threading.Thread(target=bring_forward, daemon=True).start()
# Menu navigation straight from XInput (Xbox pads, and the Steam Controller or any pad Steam Input presents as one), so the
# frontend works with a controller even when the browser's own gamepad support doesn't see it.
# Each press is named by the button it is, not by what it does: the page moves buttons to other jobs (Settings > Controllers) and the
# in-game menu is told how (PAD["map"]). Start is its own name; with no other job it is the game's menu, like Y.
PAD_BUTTONS = {0x1000: "ok", 0x2000: "back", 0x4000: "alt", 0x8000: "options", 0x0010: "start", 0x0100: "prevTab", 0x0200: "nextTab"}
PAD_DIRS = {"up": 0x0001, "down": 0x0002, "left": 0x0004, "right": 0x0008}
PAD = {"seq": 0, "events": [], "cond": threading.Condition(), "pads": 0, "seen": 0.0, "last": {}, "map": None}
PAD_ACTIONS = ("ok", "back", "options", "alt", "prevTab", "nextTab", "pageUp", "pageDown", "system")
PAD_BTN_NAMES = ("a", "b", "x", "y", "lb", "rb", "lt", "rt", "view", "start")


def pad_map_ok(m):
    return isinstance(m, dict) and set(m) == set(PAD_ACTIONS) and all(isinstance(v, str) and v in PAD_BTN_NAMES for v in m.values()) and len(set(m.values())) == len(m)


def pad_map_set(m):
    """The page's button assignments (action: button) for the in-game menu; anything not one button per action is dropped (the defaults)."""
    PAD["map"] = {k: m[k] for k in PAD_ACTIONS} if pad_map_ok(m) else None


PAGE_LOOK = {"scale": 1.0, "sound": 0}  # the page's UI scale and UI sound level (0: off), for the in-game menu: silent until told


def page_look_set(scale, sound):
    """Kept only when they're what Settings › General can set."""
    if isinstance(scale, (int, float)) and not isinstance(scale, bool) and 0.75 <= scale <= 1.25:
        PAGE_LOOK["scale"] = float(scale)
    if isinstance(sound, int) and not isinstance(sound, bool) and 0 <= sound <= 100:
        PAGE_LOOK["sound"] = sound
XSTATE = {}  # XInput slot: (when, buttons, lt, rt, lx, ly, rx, ry), the latest of each pad, for the controller tester


def pad_emit(action, src="xinput"):
    with PAD["cond"]:
        now = time.time()
        # A Steam Controller reaches us twice: through its own report and, in a game Steam started, as XInput. Its own report
        # wins while it's in use; the XInput copies (whose repeats fall at other moments) would move the highlight twice.
        if src == "steam":
            PAD["steam_seen"] = now
        elif src != "helper" and now - PAD.get("steam_seen", 0) < 1.5:
            return
        if now - PAD["last"].get(action, 0) < 0.08:
            return
        PAD["last"][action] = now
        PAD["seq"] += 1
        PAD["events"] = (PAD["events"] + [(PAD["seq"], action, overlay_open())])[-50:]  # each press goes to the overlay or the frontend, never both
        PAD["cond"].notify_all()


def pad_wait(after, overlay=False, timeout=20):
    """Long poll for the page: actions after `after`, waiting up to `timeout` seconds for the next one."""
    with PAD["cond"]:
        if after > PAD["seq"]:  # the page just opened, or the helper restarted: catch up without replaying old presses
            return {"seq": PAD["seq"], "actions": [], "pads": PAD["pads"], "map": PAD["map"]}
        PAD["cond"].wait_for(lambda: PAD["seq"] > after, timeout=timeout)
        return {"seq": PAD["seq"], "actions": [a for n, a, o in PAD["events"] if n > after and o == overlay], "pads": PAD["pads"], "map": PAD["map"]}


def watch_controller():
    """In a game, hold View (Back) and press RB for a Still screenshot, or LB to record. Read straight from XInput so it
    works while the game has the screen. Also ends link-launched sessions once the frontend is back in front."""
    import ctypes
    import ctypes.wintypes as W

    class Pad(ctypes.Structure):
        _fields_ = [("buttons", W.WORD), ("lt", ctypes.c_ubyte), ("rt", ctypes.c_ubyte), ("lx", ctypes.c_short),
                    ("ly", ctypes.c_short), ("rx", ctypes.c_short), ("ry", ctypes.c_short)]

    class State(ctypes.Structure):
        _fields_ = [("packet", W.DWORD), ("pad", Pad)]
    try:
        xinput = ctypes.WinDLL("xinput1_4")
    except OSError:
        return
    try:
        get_state = xinput[100]  # XInputGetStateEx: like XInputGetState, but also reports the Xbox (guide) button
    except (AttributeError, OSError):
        get_state = xinput.XInputGetState
    user32 = ctypes.windll.user32
    held, last_fire, last_fg, last_open, front, repeat, combo, zoom_at = {}, 0.0, 0.0, 0.0, False, {}, {}, 0.0
    trig = {}  # which triggers are down, per pad
    chord_at = {}  # when View and Start were both pressed, per pad
    while True:
        time.sleep(0.016 if front else 0.04)
        now = time.time()
        n = user32.GetWindowTextLengthW(user32.GetForegroundWindow())
        title = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(user32.GetForegroundWindow(), title, n + 1)
        front = title.value.startswith("Ultra Front End") and frontend_in_front()
        if front and now - last_fg > 2:  # the frontend is in front again: a game started through a link has ended
            last_fg = now
            session = open_session()
            running = RUNNING.get(session["game"]) if session else None
            alive = overlay_open() or (session and session["game"] in RUN_NOW)  # the in-game menu is up, or the game's window is still open (say the helper restarted while it ran)
            if not (running and game_tree(running.pid)) and not alive:  # a slow game can still be loading behind the frontend
                session_end(min_age=20)
        pads, dirs = 0, set()
        for i in range(4):
            st = State()
            if get_state(i, ctypes.byref(st)) != 0:
                held.pop(i, None)
                XSTATE.pop(i, None)
                continue
            pads += 1
            b, was = st.pad.buttons, held.get(i, 0)
            held[i] = b
            XSTATE[i] = (now, b, st.pad.lt, st.pad.rt, st.pad.lx, st.pad.ly, st.pad.rx, st.pad.ry)
            pressed = b & ~was
            if b & XINPUT_BACK and pressed & (XINPUT_RB | XINPUT_LB) and now - last_fire > 1 and open_session():
                last_fire = now
                threading.Thread(target=take_capture, args=["record" if pressed & XINPUT_LB else "screenshot"], daemon=True).start()
            # The Xbox button opens the frontend, but Steam keeps that button for itself while it runs (and a Steam
            # Controller's Steam button always), so holding View + Start does the same and gets through Steam Input.
            chord = b & XINPUT_BACK and b & XINPUT_START
            if (not front or overlay_open()) and config().get("guideOpens") and (pressed & XINPUT_GUIDE or chord) and now - last_open > 2:
                last_open = now
                toggle_overlay()
            if front and not overlay_open() and chord:  # held for 3 seconds on the frontend: the page puts the buttons back (a stuck mapping can't lock anyone out)
                since = chord_at.setdefault(i, now)
                if since and now - since > 3:
                    chord_at[i] = 0  # sent: not again until both are let go
                    pad_emit("padReset")
            else:
                chord_at.pop(i, None)
            if b & XINPUT_BACK and pressed & ~XINPUT_BACK:
                combo[i] = True
            if was & XINPUT_BACK and not b & XINPUT_BACK and not combo.pop(i, False) and front and not overlay_open():
                pad_emit("system")  # View pressed on its own (not View + a bumper or Start): Quick Access
            if not (front or overlay_open()) or b & XINPUT_BACK:  # menus only while the frontend has the screen; View+bumper is the capture combo
                continue
            for bit, action in PAD_BUTTONS.items():
                if pressed & bit:
                    pad_emit(action)
            for name, level in (("pageUp", st.pad.lt), ("pageDown", st.pad.rt)):  # LT and RT, once each press: a page of a long list
                if level > 128 and not trig.get((i, name)):
                    pad_emit(name)
                trig[i, name] = level > 128
            if b & 0x00C0 == 0x00C0 and pressed & 0x00C0:  # L3 and R3 together: zoom back to normal (a post in News)
                pad_emit("zoomReset")
            if abs(st.pad.ry) > 12000 and now >= zoom_at:  # the right stick zooms a post smoothly while it's held
                zoom_at = now + 0.05
                pad_emit("zoomIn" if st.pad.ry > 0 else "zoomOut")
            lx, ly, dead = st.pad.lx, st.pad.ly, 18000
            for d, bit in PAD_DIRS.items():
                stick = {"up": ly > dead, "down": ly < -dead, "left": lx < -dead, "right": lx > dead}[d]
                if b & bit or stick:
                    dirs.add(d)
        PAD["pads"] = pads
        for d in ("up", "down", "left", "right"):  # held directions repeat like a key: once, then steadily after a pause
            if d not in dirs:
                repeat.pop(d, None)
            elif d not in repeat:
                repeat[d] = now + 0.38
                pad_emit(d)
            elif now >= repeat[d] and (d in ("left", "right") or not overlay_open()):  # the short overlay menu: left and right only (volume)
                repeat[d] = now + 0.11
                pad_emit(d)


def adopt_game():
    """A library game filling the screen with no session open (started outside the frontend, or still running when the
    helper restarted): its session starts now, so the Steam button and View + Start open the overlay over it. Not into a
    locked profile's play time."""
    if open_session() or profile_locked():
        return None
    pid = fullscreen_process()
    game = next((g for g, (_, p) in list(RUN_NOW.items()) if pid and p == pid), None)
    if game:
        session_start(game)
    return game


def playing():
    """Is a game on screen, or the overlay over one?"""
    if overlay_open():
        return True
    adopt_game()
    session = open_session()
    running = RUNNING.get(session["game"]) if session else None
    return bool(session and ((running and game_tree(running.pid)) or sbs_pids(session["game"]) or fullscreen_process()))


def audio_volume(level=None, delta=None, mute=None):
    """The default speakers through Windows' Core Audio. Returns {"volume": 0-100, "muted": bool}. level, delta and mute change it first."""
    import ctypes
    from ctypes import wintypes as W

    def guid(text):
        g = ctypes.create_string_buffer(16)
        ctypes.windll.ole32.CLSIDFromString(text, g)
        return g

    def call(obj, slot, *types):
        vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(vtable[slot])

    ctypes.windll.ole32.CoInitialize(None)
    ctypes.windll.ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, W.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    enum, dev, vol = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if ctypes.windll.ole32.CoCreateInstance(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), None, 1, guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}"), ctypes.byref(enum)):
            raise OSError(T("No sound device"))
        if call(enum, 4, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)(enum, 0, 1, ctypes.byref(dev)):  # speakers, multimedia
            raise OSError(T("No sound device"))
        if call(dev, 3, ctypes.c_void_p, W.DWORD, ctypes.c_void_p, ctypes.c_void_p)(dev, guid("{5CDF2C82-841E-4546-9722-0CF74078229A}"), 1, None, ctypes.byref(vol)):
            raise OSError(T("No sound device"))
        now, muted = ctypes.c_float(), W.BOOL()
        call(vol, 9, ctypes.c_void_p)(vol, ctypes.byref(now))
        if delta is not None:
            level = round(now.value * 100) + delta  # whole steps: Windows keeps the level as a fraction that drifts
            if delta > 0 and mute is None:
                mute = False  # turning it up unmutes, as Windows' own volume keys do
        if level is not None:
            call(vol, 7, ctypes.c_float, ctypes.c_void_p)(vol, max(0.0, min(100.0, float(level))) / 100, None)
        if mute is not None:
            call(vol, 14, W.BOOL, ctypes.c_void_p)(vol, bool(mute), None)
        call(vol, 9, ctypes.c_void_p)(vol, ctypes.byref(now))
        call(vol, 15, ctypes.c_void_p)(vol, ctypes.byref(muted))
        return {"volume": round(now.value * 100), "muted": bool(muted.value)}
    finally:
        for obj in (vol, dev, enum):
            if obj:
                call(obj, 2)(obj)



# ---------------------------------------------------------------- Quick Access: sound output, controllers, Wi-Fi, focus, brightness
def _com():
    import ctypes
    from ctypes import wintypes as W

    def guid(text):
        g = ctypes.create_string_buffer(16)
        ctypes.windll.ole32.CLSIDFromString(text, g)
        return g

    def call(obj, slot, *types):
        vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(vtable[slot])
    ctypes.windll.ole32.CoInitialize(None)
    ctypes.windll.ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, W.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    return ctypes, W, guid, call


def sound_outputs():
    """The speakers, headsets and TVs Windows can play through, and which one it uses now: [{"id", "name", "on"}]."""
    ctypes, W, guid, call = _com()

    class PROPKEY(ctypes.Structure):
        _fields_ = [("fmtid", ctypes.c_byte * 16), ("pid", W.DWORD)]
    key = PROPKEY()
    ctypes.memmove(key.fmtid, guid("{a45c254e-df1c-4efd-8020-67d146a850e0}"), 16)
    key.pid = 14  # the device's friendly name
    enum, col, out = ctypes.c_void_p(), ctypes.c_void_p(), []
    if ctypes.windll.ole32.CoCreateInstance(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), None, 1, guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}"), ctypes.byref(enum)):
        return []
    try:
        default = ""
        dev = ctypes.c_void_p()
        if not call(enum, 4, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)(enum, 0, 1, ctypes.byref(dev)):
            p = ctypes.c_void_p()
            call(dev, 5, ctypes.c_void_p)(dev, ctypes.byref(p))
            default = ctypes.wstring_at(p.value) if p.value else ""
            ctypes.windll.ole32.CoTaskMemFree(p)
            call(dev, 2)(dev)
        if call(enum, 3, ctypes.c_int, W.DWORD, ctypes.c_void_p)(enum, 0, 1, ctypes.byref(col)):  # playback devices that are active
            return []
        n = W.UINT()
        call(col, 3, ctypes.c_void_p)(col, ctypes.byref(n))
        for i in range(n.value):
            dev, store = ctypes.c_void_p(), ctypes.c_void_p()
            if call(col, 4, W.UINT, ctypes.c_void_p)(col, i, ctypes.byref(dev)):
                continue
            p = ctypes.c_void_p()
            call(dev, 5, ctypes.c_void_p)(dev, ctypes.byref(p))
            dev_id = ctypes.wstring_at(p.value) if p.value else ""
            ctypes.windll.ole32.CoTaskMemFree(p)
            name = dev_id
            if not call(dev, 4, W.DWORD, ctypes.c_void_p)(dev, 0, ctypes.byref(store)):
                var = (ctypes.c_byte * 24)()
                if not call(store, 5, ctypes.c_void_p, ctypes.c_void_p)(store, ctypes.byref(key), ctypes.byref(var)):
                    if ctypes.cast(var, ctypes.POINTER(ctypes.c_ushort))[0] == 31:  # VT_LPWSTR
                        name = ctypes.wstring_at(ctypes.cast(ctypes.addressof(var) + 8, ctypes.POINTER(ctypes.c_void_p))[0])
                    ctypes.windll.ole32.PropVariantClear(ctypes.byref(var))
                call(store, 2)(store)
            call(dev, 2)(dev)
            out.append({"id": dev_id, "name": name, "on": dev_id == default})
        return out
    finally:
        for obj in (col, enum):
            if obj:
                call(obj, 2)(obj)


def set_sound_output(dev_id):
    """Windows plays everything through this device from now on, as choosing it in the taskbar's sound menu does."""
    if dev_id not in {d["id"] for d in sound_outputs()}:
        raise ValueError(T("That sound device isn't connected any more"))
    ctypes, W, guid, call = _com()
    pc = ctypes.c_void_p()
    if ctypes.windll.ole32.CoCreateInstance(guid("{870af99c-171d-4f9e-af0d-e63df40c2bc9}"), None, 1, guid("{f8679f50-850a-41cf-9c72-430f290290c8}"), ctypes.byref(pc)):
        raise OSError(T("Windows wouldn't switch the sound device"))
    try:
        for role in (0, 1, 2):  # games and system sounds, music and video, calls
            call(pc, 13, ctypes.c_wchar_p, ctypes.c_int)(pc, dev_id, role)
    finally:
        call(pc, 2)(pc)


def xinput_pads():
    """Each connected Xbox-style controller: its slot, battery ("empty", "low", "medium", "full", "wired" or None) and if it's wireless."""
    import ctypes
    try:
        xi = ctypes.WinDLL("xinput1_4")
    except OSError:
        return []

    class Batt(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ubyte), ("level", ctypes.c_ubyte)]
    out = []
    for i in range(4):
        if i not in XSTATE:
            continue
        b = Batt()
        xi.XInputGetBatteryInformation(i, 0, ctypes.byref(b))
        wired, wireless = b.type == 1, b.type in (2, 3)
        out.append({"slot": i, "battery": "wired" if wired else ["empty", "low", "medium", "full"][b.level & 3] if wireless else None, "wireless": wireless})
    return out


def xinput_off(slot):
    """Turns a wireless Xbox-style controller off, like holding its Xbox button (XInput's power-off call, ordinal 103)."""
    import ctypes
    for name in ("xinput1_4", "xinput1_3"):
        try:
            fn = ctypes.WinDLL(name)[103]
        except (OSError, AttributeError):
            continue
        if fn(int(slot)) == 0:
            return True
    raise OSError(T("This controller can't be turned off from here: hold its own button"))


def location_allowed():
    """Whether Windows already lets desktop apps use location. Newer Windows counts Wi-Fi network names as location data
    and shows a permission prompt when an app asks for them without it."""
    import winreg
    store = r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\location"
    for hive, path in ((winreg.HKEY_LOCAL_MACHINE, store), (winreg.HKEY_CURRENT_USER, store), (winreg.HKEY_CURRENT_USER, store + r"\NonPackaged")):
        try:
            with winreg.OpenKey(hive, path) as key:
                if winreg.QueryValueEx(key, "Value")[0] != "Allow":
                    return False
        except OSError:
            pass  # (an older Windows without the setting: nothing to ask)
    return True


def wlan_native(scan=False):
    """Windows' own Wi-Fi API (wlanapi.dll): the same answers in every Windows language, unlike netsh's text.
    Returns (status, networks) for the first Wi-Fi adapter, or None on a PC without one. The networks in range are only
    asked for with scan (the user opened the Wi-Fi list), so just showing the status never brings up the location prompt."""
    import ctypes
    from ctypes import wintypes as W

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_ubyte * 16)]

    class IFACE(ctypes.Structure):
        _fields_ = [("guid", GUID), ("desc", ctypes.c_wchar * 256), ("state", ctypes.c_int)]

    class IFACES(ctypes.Structure):
        _fields_ = [("count", W.DWORD), ("index", W.DWORD), ("items", IFACE * 1)]

    class SSID(ctypes.Structure):
        _fields_ = [("length", W.ULONG), ("ssid", ctypes.c_ubyte * 32)]

    class ASSOC(ctypes.Structure):
        _fields_ = [("ssid", SSID), ("bss", ctypes.c_int), ("mac", ctypes.c_ubyte * 6), ("phy", ctypes.c_int), ("phyIndex", W.ULONG),
                    ("quality", W.ULONG), ("rx", W.ULONG), ("tx", W.ULONG)]

    class CONN(ctypes.Structure):
        _fields_ = [("state", ctypes.c_int), ("mode", ctypes.c_int), ("profile", ctypes.c_wchar * 256), ("assoc", ASSOC)]

    class RADIO(ctypes.Structure):
        _fields_ = [("count", W.DWORD), ("phys", (W.DWORD * 3) * 64)]  # index, software state, hardware state (1 on, 2 off)

    class NET(ctypes.Structure):
        _fields_ = [("profile", ctypes.c_wchar * 256), ("ssid", SSID), ("bss", ctypes.c_int), ("bssids", W.ULONG), ("connectable", W.BOOL),
                    ("reason", W.DWORD), ("phyCount", W.ULONG), ("phys", ctypes.c_int * 8), ("morePhys", W.BOOL), ("quality", W.ULONG),
                    ("secure", W.BOOL), ("auth", ctypes.c_int), ("cipher", ctypes.c_int), ("flags", W.DWORD), ("reserved", W.DWORD)]

    class NETS(ctypes.Structure):
        _fields_ = [("count", W.DWORD), ("index", W.DWORD), ("items", NET * 1)]

    api = ctypes.WinDLL("wlanapi")
    handle, version = W.HANDLE(), W.DWORD()
    if api.WlanOpenHandle(2, None, ctypes.byref(version), ctypes.byref(handle)):
        raise OSError(T("Wi-Fi service unavailable"))
    name = lambda x: bytes(x.ssid[:min(x.length, 32)]).decode("utf-8", "replace")
    try:
        ifaces = ctypes.POINTER(IFACES)()
        if api.WlanEnumInterfaces(handle, None, ctypes.byref(ifaces)):
            raise OSError(T("Wi-Fi adapters unreadable"))
        try:
            if not ifaces.contents.count:
                return None
            iface = ctypes.cast(ctypes.addressof(ifaces.contents.items), ctypes.POINTER(IFACE))[0]
            guid = GUID.from_buffer_copy(iface.guid)
            connected = iface.state == 1  # wlan_interface_state_connected
        finally:
            api.WlanFreeMemory(ifaces)
        status = {"connected": connected, "name": "", "signal": None}
        size, data = W.DWORD(), ctypes.c_void_p()
        if not api.WlanQueryInterface(handle, ctypes.byref(guid), 4, None, ctypes.byref(size), ctypes.byref(data), None):  # radio state
            radio = ctypes.cast(data, ctypes.POINTER(RADIO)).contents
            if radio.count and all(radio.phys[i][1] == 2 or radio.phys[i][2] == 2 for i in range(min(radio.count, 64))):
                status = {"connected": False, "name": "", "signal": None, "off": True}
            api.WlanFreeMemory(data)
        if connected and (scan or location_allowed()) and not api.WlanQueryInterface(handle, ctypes.byref(guid), 7, None, ctypes.byref(size), ctypes.byref(data), None):
            conn = ctypes.cast(data, ctypes.POINTER(CONN)).contents
            status.update(name=name(conn.assoc.ssid), signal=int(conn.assoc.quality))
            api.WlanFreeMemory(data)
        nets = {}
        lst = ctypes.POINTER(NETS)()
        if scan and not status.get("off") and not api.WlanGetAvailableNetworkList(handle, ctypes.byref(guid), 0, None, ctypes.byref(lst)):
            try:
                items = ctypes.cast(ctypes.addressof(lst.contents.items), ctypes.POINTER(NET))
                for i in range(lst.contents.count):
                    n = items[i]
                    ssid = name(n.ssid)
                    if not ssid:
                        continue  # a hidden network
                    e = nets.setdefault(ssid, {"ssid": ssid, "signal": 0, "secure": bool(n.secure), "saved": False, "on": False,
                                               "auth": "wpa3" if n.auth in (8, 9, 11) else "wpa2"})  # WPA3 (enterprise, SAE)
                    e["signal"] = max(e["signal"], int(n.quality))
                    e["saved"] = e["saved"] or bool(n.flags & 2)  # WLAN_AVAILABLE_NETWORK_HAS_PROFILE
                    e["on"] = e["on"] or bool(n.flags & 1)  # ..._CONNECTED
            finally:
                api.WlanFreeMemory(lst)
        return status, sorted(nets.values(), key=lambda n: (not n["on"], not n["saved"], -n["signal"]))
    finally:
        api.WlanCloseHandle(handle, None)


def wifi_status():
    """The Wi-Fi network this PC is on and its signal (0-100), or None on a PC without Wi-Fi."""
    try:
        native = wlan_native()
        return native and native[0]
    except Exception:
        pass  # (the API itself unavailable: netsh's English text, below)
    if not location_allowed():
        return None  # (netsh asks for the network's name too)
    try:
        r = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, encoding="oem", errors="replace", timeout=5, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        return None
    info = {}
    for line in r.stdout.splitlines():
        k, _, v = line.partition(":")
        if v.strip():
            info.setdefault(k.strip().lower(), v.strip())
    if "state" not in info:
        return None  # no Wi-Fi adapter
    if "software off" in r.stdout.lower() or "hardware off" in r.stdout.lower():
        return {"connected": False, "name": "", "signal": None, "off": True}
    connected = info.get("state", "").lower() == "connected"
    sig = re.sub(r"\D", "", info.get("signal", ""))
    return {"connected": connected, "name": info.get("ssid", "") if connected else "", "signal": int(sig) if sig else None}


def wifi_networks():
    """Wi-Fi networks in range, strongest first: [{"ssid", "signal", "secure", "saved", "on"}]. Saved ones connect with one press."""
    try:
        native = wlan_native(scan=True)
        return native[1] if native else []
    except Exception:
        pass
    run = lambda *a: subprocess.run(["netsh", "wlan", *a], capture_output=True, encoding="oem", errors="replace", timeout=10, creationflags=0x08000000).stdout
    try:
        listing, profiles = run("show", "networks", "mode=bssid"), run("show", "profiles")
    except (OSError, subprocess.SubprocessError):
        return []
    saved = {m.strip() for m in re.findall(r":\s*(.+)$", "\n".join(l for l in profiles.splitlines() if "Profile" in l), re.M)}
    current = (wifi_status() or {}).get("name", "")
    nets, cur = {}, None
    for line in listing.splitlines():
        m = re.match(r"\s*SSID \d+\s*:\s*(.*)$", line)
        if m:
            cur = m.group(1).strip()
            if cur:
                nets.setdefault(cur, {"ssid": cur, "signal": 0, "secure": True, "saved": cur in saved, "on": cur == current})
            continue
        if not cur:
            continue
        k, _, v = line.partition(":")
        k, v = k.strip().lower(), v.strip()
        if k == "authentication":
            nets[cur]["secure"] = v.lower() != "open"
            nets[cur]["auth"] = "wpa3" if "wpa3" in v.lower() and "wpa2" not in v.lower() else "wpa2"
        elif k == "signal":
            nets[cur]["signal"] = max(nets[cur]["signal"], int(re.sub(r"\D", "", v) or 0))
    return sorted(nets.values(), key=lambda n: (not n["on"], not n["saved"], -n["signal"]))


def wifi_connect(ssid):
    """Joins a Wi-Fi network this PC has been on before (Windows keeps its password)."""
    net = next((n for n in wifi_networks() if n["ssid"] == ssid), None)
    if not net:
        raise ValueError(T("That network isn't in range any more"))
    if not net["saved"]:
        return "password" if net["secure"] else wifi_join_new(ssid, "")  # a new secured network: the page asks for its password
    r = subprocess.run(["netsh", "wlan", "connect", f"name={ssid}", f"ssid={ssid}"], capture_output=True, text=True, timeout=15, creationflags=0x08000000)
    if r.returncode:
        raise OSError(T("Windows couldn't join that network"))
    return "joining"


def _bt():
    import ctypes
    from ctypes import wintypes as W

    class SYSTEMTIME(ctypes.Structure):
        _fields_ = [(n, W.WORD) for n in ("y", "mo", "dow", "d", "h", "mi", "s", "ms")]

    class DEVINFO(ctypes.Structure):
        _fields_ = [("dwSize", W.DWORD), ("Address", ctypes.c_ulonglong), ("ulClassofDevice", W.ULONG), ("fConnected", W.BOOL),
                    ("fRemembered", W.BOOL), ("fAuthenticated", W.BOOL), ("stLastSeen", SYSTEMTIME), ("stLastUsed", SYSTEMTIME),
                    ("szName", ctypes.c_wchar * 248)]

    class SEARCH(ctypes.Structure):
        _fields_ = [("dwSize", W.DWORD), ("fReturnAuthenticated", W.BOOL), ("fReturnRemembered", W.BOOL), ("fReturnUnknown", W.BOOL),
                    ("fReturnConnected", W.BOOL), ("fIssueInquiry", W.BOOL), ("cTimeoutMultiplier", ctypes.c_ubyte), ("hRadio", W.HANDLE)]
    bt = ctypes.WinDLL("bthprops.cpl")
    bt.BluetoothFindFirstDevice.restype = W.HANDLE
    return ctypes, W, bt, DEVINFO, SEARCH


# Bluetooth audio: sending audio to it (A2DP) and headset calls (hands-free)
BT_AUDIO = ("{0000110b-0000-1000-8000-00805f9b34fb}", "{0000111e-0000-1000-8000-00805f9b34fb}")


def bt_audio_devices():
    """Paired Bluetooth headphones and speakers: [{"addr", "name", "connected"}]. None on a PC without Bluetooth."""
    try:
        ctypes, W, bt, DEVINFO, SEARCH = _bt()
    except OSError:
        return None
    sp = SEARCH(ctypes.sizeof(SEARCH), 1, 1, 0, 1, 0, 0, None)
    info = DEVINFO(); info.dwSize = ctypes.sizeof(DEVINFO)
    h = bt.BluetoothFindFirstDevice(ctypes.byref(sp), ctypes.byref(info))
    if not h:
        return [] if ctypes.windll.kernel32.GetLastError() in (259, 0) else None  # no devices, or no Bluetooth radio
    out = []
    try:
        while True:
            if (info.ulClassofDevice >> 8) & 0x1F == 4:  # major class: audio and video
                out.append({"addr": f"{info.Address:012x}", "name": info.szName or "Bluetooth audio", "connected": bool(info.fConnected), "kind": bt_kind(info.ulClassofDevice)})
            info = DEVINFO(); info.dwSize = ctypes.sizeof(DEVINFO)
            if not bt.BluetoothFindNextDevice(W.HANDLE(h), ctypes.byref(info)):
                break
    finally:
        bt.BluetoothFindDeviceClose(W.HANDLE(h))
    return sorted(out, key=lambda d: (not d["connected"], d["name"].lower()))


def bt_audio_connect(addr, connect=True):
    """Connects (or disconnects) paired Bluetooth headphones or a speaker by turning its audio services on (or off)."""
    ctypes, W, bt, DEVINFO, SEARCH = _bt()
    info = DEVINFO(); info.dwSize = ctypes.sizeof(DEVINFO); info.Address = int(addr, 16)
    if bt.BluetoothGetDeviceInfo(None, ctypes.byref(info)):
        raise ValueError(T("That Bluetooth device isn't paired any more"))
    ok = False
    for svc in BT_AUDIO:
        g = ctypes.create_string_buffer(16)
        ctypes.windll.ole32.CLSIDFromString(svc, g)
        if connect:  # off then on again makes Windows reconnect it now
            bt.BluetoothSetServiceState(None, ctypes.byref(info), g, 0)
        ok = bt.BluetoothSetServiceState(None, ctypes.byref(info), g, 1 if connect else 0) == 0 or ok
    if not ok:
        raise OSError(T("Windows couldn't reach it: check it's switched on and nearby"))


RADIO_PS1 = r"""param([string]$Kind = '', [string]$State = '')
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[Windows.Devices.Radios.Radio, Windows.System.Devices, ContentType = WindowsRuntime] | Out-Null
$null = Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus])
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
if ($Kind -and $State) {
  $r = $radios | Where-Object { "$($_.Kind)" -eq $Kind } | Select-Object -First 1
  if ($r) { $null = Await ($r.SetStateAsync($State)) ([Windows.Devices.Radios.RadioAccessStatus]) }
  Start-Sleep -Milliseconds 800
  $radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
}
$radios | ForEach-Object { "$($_.Kind)=$($_.State)" }
"""


def radios(kind=None, on=None):
    """Windows' radios ({"WiFi": True, "Bluetooth": False}), switching one on or off first, as the taskbar's quick settings do."""
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "ufe-radio.ps1")
    with open(path, "w", encoding="utf-8") as f:
        f.write(RADIO_PS1)
    args = ["-Kind", kind, "-State", "On" if on else "Off"] if kind else []
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", path, *args],
                           capture_output=True, text=True, timeout=20, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        return {}
    return {k: v == "On" for k, _, v in (l.strip().partition("=") for l in r.stdout.splitlines()) if v}


def wifi_join_new(ssid, password):
    """Joins a network this PC hasn't been on: a Windows Wi-Fi profile is made with the password typed in, then used."""
    net = next((n for n in wifi_networks() if n["ssid"] == ssid), None)
    if not net:
        raise ValueError(T("That network isn't in range any more"))
    if net["secure"] and len(password) < 8:
        raise ValueError(T("Wi-Fi passwords are at least 8 characters"))
    import tempfile
    from xml.sax.saxutils import escape
    auth = {"wpa3": "WPA3SAE"}.get(net.get("auth", ""), "WPA2PSK") if net["secure"] else "open"
    security = (f"<authEncryption><authentication>{auth}</authentication><encryption>AES</encryption><useOneX>false</useOneX></authEncryption>"
                f"<sharedKey><keyType>passPhrase</keyType><protected>false</protected><keyMaterial>{escape(password)}</keyMaterial></sharedKey>"
                if net["secure"] else "<authEncryption><authentication>open</authentication><encryption>none</encryption><useOneX>false</useOneX></authEncryption>")
    xml = (f'<?xml version="1.0"?><WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1"><name>{escape(ssid)}</name>'
           f"<SSIDConfig><SSID><name>{escape(ssid)}</name></SSID></SSIDConfig><connectionType>ESS</connectionType><connectionMode>auto</connectionMode>"
           f"<MSM><security>{security}</security></MSM></WLANProfile>")
    fd, path = tempfile.mkstemp(suffix=".xml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(xml)
        r = subprocess.run(["netsh", "wlan", "add", "profile", f"filename={path}", "user=current"], capture_output=True, text=True, timeout=15, creationflags=0x08000000)
    finally:
        try:
            os.remove(path)  # the password stays only in Windows' own Wi-Fi profile
        except OSError:
            pass
    if r.returncode:
        raise OSError(T("Windows wouldn't save that network"))
    subprocess.run(["netsh", "wlan", "connect", f"name={ssid}", f"ssid={ssid}"], capture_output=True, timeout=15, creationflags=0x08000000)
    for _ in range(10):  # a wrong password just never connects: wait a little, then say so
        time.sleep(1.5)
        if (wifi_status() or {}).get("name") == ssid:
            return "joined"
    subprocess.run(["netsh", "wlan", "delete", "profile", f"name={ssid}"], capture_output=True, timeout=15, creationflags=0x08000000)
    raise ValueError(T("Couldn't join: check the password and try again"))



def bt_kind(cod):
    """What a Bluetooth audio device is, from its class: "headphones" (headsets, earbuds) or "speaker" (speakers, soundbars, TVs)."""
    return "headphones" if (cod >> 2) & 0x3F in (1, 2, 6) else "speaker"


def bt_forget(addr):
    """Removes a paired Bluetooth device from Windows, so it can be paired again from scratch."""
    ctypes, W, bt, DEVINFO, SEARCH = _bt()
    a = ctypes.c_ulonglong(int(addr, 16))
    if bt.BluetoothRemoveDevice(ctypes.byref(a)) not in (0, 1168):  # 1168: already gone
        raise OSError(T("Windows wouldn't forget that device"))

def bt_scan():
    """Bluetooth headphones and speakers nearby that aren't paired yet (they must be in pairing mode). Takes about 10 seconds."""
    ctypes, W, bt, DEVINFO, SEARCH = _bt()
    sp = SEARCH(ctypes.sizeof(SEARCH), 0, 0, 1, 0, 1, 8, None)  # look for new devices for 8 x 1.28 s
    info = DEVINFO(); info.dwSize = ctypes.sizeof(DEVINFO)
    h = bt.BluetoothFindFirstDevice(ctypes.byref(sp), ctypes.byref(info))
    out = []
    if not h:
        return out
    try:
        while True:
            if (info.ulClassofDevice >> 8) & 0x1F == 4 and not info.fRemembered and not info.fAuthenticated:
                out.append({"addr": f"{info.Address:012x}", "name": info.szName or "Bluetooth audio device", "kind": bt_kind(info.ulClassofDevice)})
            info = DEVINFO(); info.dwSize = ctypes.sizeof(DEVINFO)
            if not bt.BluetoothFindNextDevice(W.HANDLE(h), ctypes.byref(info)):
                break
    finally:
        bt.BluetoothFindDeviceClose(W.HANDLE(h))
    return out


BT_PAIR_PS1 = r"""param([string]$Address)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type, $ms) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); if (-not $t.Wait($ms)) { 'timeout'; exit 2 }; $t.Result }
[Windows.Devices.Bluetooth.BluetoothDevice, Windows.Devices.Bluetooth, ContentType = WindowsRuntime] | Out-Null
[Windows.Devices.Enumeration.DeviceInformation, Windows.Devices.Enumeration, ContentType = WindowsRuntime] | Out-Null
$dev = Await ([Windows.Devices.Bluetooth.BluetoothDevice]::FromBluetoothAddressAsync([Convert]::ToUInt64($Address, 16))) ([Windows.Devices.Bluetooth.BluetoothDevice]) 8000
if (-not $dev) { 'nodevice'; exit 1 }
$pairing = $dev.DeviceInformation.Pairing
if ($pairing.IsPaired) { 'paired-already'; exit 0 }
$custom = $pairing.Custom
$null = $custom.add_PairingRequested({ param($s, $e) $e.Accept() })
$kinds = [Windows.Devices.Enumeration.DevicePairingKinds]'ConfirmOnly, ConfirmPinMatch, DisplayPin, ProvidePin'
$res = Await ($custom.PairAsync($kinds)) ([Windows.Devices.Enumeration.DevicePairingResult]) 25000
"$($res.Status)"
"""


def bt_pair_windows(addr):
    """Pairs through Windows' own pairing (the same as Settings), which also sets up the device's sound. The app accepts
    the pairing request itself, so nothing needs a click. True when it's paired."""
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "ufe-btpair.ps1")
    with open(path, "w", encoding="utf-8") as f:
        f.write(BT_PAIR_PS1)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", path, addr],
                           capture_output=True, text=True, timeout=45, creationflags=0x08000000)
    except subprocess.TimeoutExpired:
        raise ValueError(T("It didn't answer. Put it in pairing mode and try again")) from None
    except (OSError, subprocess.SubprocessError):
        return False
    out = r.stdout.strip().splitlines()[-1:] or [""]
    if out[0] == "timeout":  # (not tried the other way too: it would wait on the same silent device)
        raise ValueError(T("It didn't answer. Put it in pairing mode and try again"))
    return out[0] in ("Paired", "AlreadyPaired", "paired-already")


def bt_pair(addr):
    """Pairs new Bluetooth headphones or a speaker, then connects it, all from here: the app answers Bluetooth's pairing
    question itself (accepting the code headphones offer, or 0000 for old ones), so Windows shows no prompt to click."""
    if bt_pair_windows(addr):
        return  # Windows connects it and adds its sound output by itself
    ctypes, W, bt, DEVINFO, SEARCH = _bt()
    info = DEVINFO(); info.dwSize = ctypes.sizeof(DEVINFO); info.Address = int(addr, 16)
    bt.BluetoothGetDeviceInfo(None, ctypes.byref(info))

    class PARAMS(ctypes.Structure):
        _fields_ = [("deviceInfo", DEVINFO), ("method", ctypes.c_int), ("io", ctypes.c_int), ("req", ctypes.c_int), ("value", W.ULONG)]

    class RESPONSE(ctypes.Structure):
        _fields_ = [("addr", ctypes.c_ulonglong), ("method", ctypes.c_int), ("data", ctypes.c_ubyte * 32), ("negative", ctypes.c_ubyte)]

    answered = []

    @ctypes.WINFUNCTYPE(W.BOOL, ctypes.c_void_p, ctypes.POINTER(PARAMS))
    def on_auth(_, p):
        r = RESPONSE()
        r.addr, r.method = p.contents.deviceInfo.Address, p.contents.method
        if p.contents.method == 1:  # an old device asks for a PIN: headphones use 0000
            r.data[:4] = list(b"0000"); r.data[16] = 4
        else:  # numeric comparison / passkey: accept what the device offers (it has no screen to compare)
            ctypes.memmove(r.data, ctypes.byref(W.ULONG(p.contents.value)), 4)
        answered.append(bt.BluetoothSendAuthenticationResponseEx(None, ctypes.byref(r)))
        return True

    handle = W.HANDLE()
    bt.BluetoothRegisterForAuthenticationEx(ctypes.byref(info), ctypes.byref(handle), on_auth, None)
    try:
        err = bt.BluetoothAuthenticateDeviceEx(None, None, ctypes.byref(info), None, 0)  # MITM protection not required: headphones have no screen
    finally:
        if handle:
            bt.BluetoothUnregisterAuthentication(handle)
    if err not in (0, 183):  # 183: already paired
        raise OSError(T("Pairing didn't finish: put it in pairing mode and try again"))
    bt_audio_connect(addr, True)


DND_KEY = r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings"


def do_not_disturb(on=None):
    """Windows' notification banners off (True) or back on (False); None only reads it. This user's banners, nothing else."""
    import winreg
    if on is not None:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, DND_KEY) as k:
            winreg.SetValueEx(k, "NOC_GLOBAL_SETTING_TOASTS_ENABLED", 0, winreg.REG_DWORD, 0 if on else 1)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DND_KEY) as k:
            return winreg.QueryValueEx(k, "NOC_GLOBAL_SETTING_TOASTS_ENABLED")[0] == 0
    except OSError:
        return False


def screen_brightness(level=None):
    """The built-in screen's brightness (0-100) on laptops and handhelds; None where Windows can't set it (most monitors and TVs)."""
    script = ("$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop; "
              + (f"Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={int(level)}}} | Out-Null; " if level is not None else "")
              + "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=10, creationflags=0x08000000)
        val = re.findall(r"\d+", r.stdout)
        return int(val[0]) if r.returncode == 0 and val else None
    except (OSError, subprocess.SubprocessError):
        return None




BT_BATTERY = {"at": 0.0, "items": [], "busy": False}


HANDHELD = [None]


# Gaming handhelds, from the product name in their firmware: (pattern, name, controllers come off it)
HANDHELDS = [(r"legion\s*go", "Legion Go", True), (r"rog\s*xbox\s*ally|rc73", "ROG Xbox Ally", False), (r"ayn\s*thor", "AYN Thor", False), (r"rog\s*ally|rc71l|rc72l", "ROG Ally", False),
             (r"claw", "MSI Claw", False), (r"jupiter|galileo|steam\s*deck", "Steam Deck", False), (r"ayaneo|aya\s*neo", "AYANEO", False),
             (r"gpd\s*win|g1617|g1618|g1619|g1620", "GPD Win", False), (r"onexplayer|onexfly|one-?netbook", "OneXPlayer", False),
             (r"zotac.*zone", "Zotac Zone", False), (r"aokzoe", "AOKZOE", False)]


def handheld_info():
    """(name, controllers come off it) when this PC is a gaming handheld, else ("", False): from its firmware."""
    if HANDHELD[0] is None:
        HANDHELD[0] = ("", False)
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS") as k:
                text = " ".join(str(winreg.QueryValueEx(k, v)[0]) for v in ("SystemManufacturer", "SystemFamily", "SystemProductName", "SystemVersion", "BaseBoardProduct") if _reg_has(k, v))
            for pattern, name, detach in HANDHELDS:
                if re.search(pattern, text, re.I):
                    HANDHELD[0] = (name, detach)
                    break
        except OSError:
            pass
    return HANDHELD[0]


def handheld_name():
    return handheld_info()[0]


def system_battery():
    """This PC's own battery (a handheld's or a laptop's): {"level", "charging"}, or None without one."""
    import ctypes

    class SPS(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte), ("saver", ctypes.c_ubyte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
    st = SPS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)) or st.flag & 128 or st.pct > 100:
        return None  # 128: no battery
    return {"level": st.pct, "charging": bool(st.flag & 8) or st.ac == 1}


def _reg_has(k, v):
    import winreg
    try:
        winreg.QueryValueEx(k, v)
        return True
    except OSError:
        return False


def bt_batteries():
    """Battery levels Windows has for Bluetooth devices (headphones, controllers): [{"name", "level"}]. Reading them
    takes a few seconds, so it runs in the background at most every 2 minutes and Quick Access shows the last answer.
    Some devices (AirPods among them) don't tell Windows their battery at all."""
    if not BT_BATTERY["busy"] and time.time() - BT_BATTERY["at"] > 120:
        BT_BATTERY["busy"] = True

        def read():
            script = ("Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -match '^(BTHENUM|BTHLE|BTHLEDEVICE)\\\\' } | "
                      "Get-PnpDeviceProperty -KeyName '{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2' -ErrorAction SilentlyContinue | Where-Object Data -ne $null | "
                      "ForEach-Object { (Get-PnpDevice -InstanceId $_.InstanceId).FriendlyName + '|' + $_.Data }")
            try:
                r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=60, creationflags=0x08000000)
                items = {}
                for line in r.stdout.splitlines():
                    name, _, level = line.strip().rpartition("|")
                    if name and level.isdigit():
                        items.setdefault(name, int(level))
                            # On a handheld whose controllers come off it (Legion Go), they report to Windows as an Xbox controller
                hh, detach = handheld_info()
                rename = (lambda n: f"{hh} controllers" if re.search(r"xbox", n, re.I) else n) if detach else (lambda n: n)
                BT_BATTERY["items"] = [{"name": rename(n), "level": v} for n, v in items.items()]
            except (OSError, subprocess.SubprocessError):
                pass
            finally:
                BT_BATTERY.update(at=time.time(), busy=False)
        threading.Thread(target=read, daemon=True).start()
    return BT_BATTERY["items"]

# ---------------------------------------------------------------- AirPods battery, from what they broadcast nearby
# AirPods (and Beats) keep sending a short Bluetooth Low Energy message for Apple devices near them: Apple's
# manufacturer data (company 0x004C), message type 0x07. It holds each earbud's and the case's battery in tens of
# percent and what's charging. Any PC can hear it without pairing or a driver; it's sent while the case is open or
# they're in use. Written from the message's published layout.
PODS = {"seen": {}, "started": False}
POD_MODELS = {0x2002: "AirPods", 0x200F: "AirPods", 0x2013: "AirPods", 0x2019: "AirPods 4", 0x201B: "AirPods 4",
              0x200E: "AirPods Pro", 0x2014: "AirPods Pro", 0x2024: "AirPods Pro", 0x2027: "AirPods Pro 3", 0x200A: "AirPods Max",
              0x201F: "AirPods Max"}


def pods_decode(data):
    """{"model", "left", "right", "case", "charging": {...}} from one message (levels 0-100, None when not reported)."""
    if len(data) < 8 or data[0] != 0x07:
        return None
    model = data[3] | data[4] << 8
    hexs = data.hex()
    flip = (int(hexs[10], 16) & 0x02) == 0  # which nibble is the left earbud
    level = lambda n: None if n > 10 else n * 10  # 15: not reported (out of the case, or the case is closed)
    left, right = int(hexs[12 if flip else 13], 16), int(hexs[13 if flip else 12], 16)
    charge = int(hexs[14], 16)
    return {"model": POD_MODELS.get(model, "Beats" if model >> 8 == 0x20 else "AirPods"), "left": level(left), "right": level(right),
            "case": level(int(hexs[15], 16)), "charging": {"left": bool(charge & (0b10 if flip else 0b01)), "right": bool(charge & (0b01 if flip else 0b10)),
                                                         "case": bool(charge & 0b100)}}


def pods_watch():
    """Listens for AirPods' broadcasts in the background, from the first time Quick Access asks."""
    if PODS["started"]:
        return
    PODS["started"] = True
    try:
        from winrt.windows.devices.bluetooth.advertisement import BluetoothLEAdvertisementWatcher, BluetoothLEScanningMode
    except Exception:
        return

    def got(_, e):
        try:
            for m in e.advertisement.manufacturer_data:
                if m.company_id == 0x004C:
                    d = pods_decode(bytes(m.data))
                    if d:
                        PODS["seen"][str(e.bluetooth_address)] = {**d, "rssi": e.raw_signal_strength_in_dbm, "t": time.time()}
        except Exception:
            pass
    try:
        w = BluetoothLEAdvertisementWatcher()
        w.scanning_mode = BluetoothLEScanningMode.PASSIVE
        w.add_received(got)
        w.start()
        PODS["watcher"] = w  # kept, so it keeps listening
    except Exception:
        log_error()


def pods_battery():
    """The nearest AirPods' battery, if any were heard in the last two minutes (the strongest signal: yours, not a neighbour's)."""
    pods_watch()
    now = time.time()
    near = [p for p in PODS["seen"].values() if now - p["t"] < 120 and p["rssi"] > -80 and (p["left"] is not None or p["right"] is not None)]
    if not near:
        return None
    p = max(near, key=lambda p: p["rssi"])
    return {k: p[k] for k in ("model", "left", "right", "case", "charging")}


MEDIA_APP = ['']  # the app Windows' media controls last named (Spotify, a browser...), from now_playing


def audio_sessions(set_pids=None, level=None):
    """Each program playing sound on the speakers now: [{"pid", "name", "volume" 0-100, "muted"}], Windows' volume mixer.
    With set_pids and level, those programs' volume is set first (0-100)."""
    ctypes, W, guid, call = _com()
    enum, dev, mgr, sess_enum, out = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p(), []
    if ctypes.windll.ole32.CoCreateInstance(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), None, 1, guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}"), ctypes.byref(enum)):
        return []
    try:
        if call(enum, 4, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)(enum, 0, 1, ctypes.byref(dev)):
            return []
        if call(dev, 3, ctypes.c_void_p, W.DWORD, ctypes.c_void_p, ctypes.c_void_p)(dev, guid("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}"), 1, None, ctypes.byref(mgr)):
            return []
        if call(mgr, 5, ctypes.c_void_p)(mgr, ctypes.byref(sess_enum)):
            return []
        n = ctypes.c_int()
        call(sess_enum, 3, ctypes.c_void_p)(sess_enum, ctypes.byref(n))
        for i in range(n.value):
            ctl, ctl2, vol = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
            if call(sess_enum, 4, ctypes.c_int, ctypes.c_void_p)(sess_enum, i, ctypes.byref(ctl)):
                continue
            try:
                if call(ctl, 0, ctypes.c_void_p, ctypes.c_void_p)(ctl, guid("{bfb7ff88-7239-4fc9-8fa2-07c950be9c6d}"), ctypes.byref(ctl2)):
                    continue
                pid = W.DWORD()
                call(ctl2, 14, ctypes.c_void_p)(ctl2, ctypes.byref(pid))
                if call(ctl, 0, ctypes.c_void_p, ctypes.c_void_p)(ctl, guid("{87CE5498-68D6-44E5-9215-6DA47EF883D8}"), ctypes.byref(vol)):
                    continue
                if set_pids is not None and pid.value in set_pids and level is not None:
                    call(vol, 3, ctypes.c_float, ctypes.c_void_p)(vol, max(0.0, min(1.0, level / 100)), None)
                v, m = ctypes.c_float(), W.BOOL()
                call(vol, 4, ctypes.c_void_p)(vol, ctypes.byref(v))
                call(vol, 6, ctypes.c_void_p)(vol, ctypes.byref(m))
                if pid.value:
                    out.append({"pid": pid.value, "name": process_name(pid.value), "volume": round(v.value * 100), "muted": bool(m.value)})
            finally:
                for obj in (vol, ctl2, ctl):
                    if obj:
                        call(obj, 2)(obj)
        return out
    finally:
        for obj in (sess_enum, mgr, dev, enum):
            if obj:
                call(obj, 2)(obj)


def mixer_groups(sessions=None):
    """The three volumes Quick Access shows: the game that's running, the music or video player Windows' media controls
    name, and Ultra Front End's own sounds. {"game": [pids], "media": [pids], "ui": [pids]}"""
    sessions = sessions if sessions is not None else audio_sessions()
    groups = {"game": [], "media": [], "ui": []}
    session = open_session()
    run = RUNNING.get(session["game"]) if session else None
    game_pids = set(game_tree(run.pid)) | {run.pid} if run else set()
    if session and session["game"] in RUN_NOW:
        game_pids.add(RUN_NOW[session["game"]][1])
    mine = {os.getpid()} | set(process_tree(os.getpid()))
    aumid = MEDIA_APP[0] or ""  # "Spotify.exe", or a Store app's "SpotifyAB.SpotifyMusic_...!Spotify"
    app = re.sub(r"\.exe$", "", aumid.split("!")[-1] if "!" in aumid else os.path.basename(aumid), flags=re.I).lower()
    for s in sessions:
        name = (s["name"] or "").lower()
        if s["pid"] in game_pids:
            groups["game"].append(s["pid"])
        elif s["pid"] in mine or name.startswith("ultrafrontend") or name.startswith("game frontend"):
            groups["ui"].append(s["pid"])
        elif app and app in name:
            groups["media"].append(s["pid"])
    return groups


def mixer_view():
    """Volume (0-100) of each group that's playing sound now, or None for one that isn't."""
    sessions = audio_sessions()
    groups, by_pid = mixer_groups(sessions), {s["pid"]: s for s in sessions}
    return {k: (round(sum(by_pid[p]["volume"] for p in pids) / len(pids)) if pids else None) for k, pids in groups.items()}


def mixer_set(group, delta):
    """Turns one group's volume up or down (all its programs together)."""
    sessions = audio_sessions()
    pids = mixer_groups(sessions).get(group) or []
    if not pids:
        raise ValueError(T("Nothing is playing there right now"))
    now = round(sum(s["volume"] for s in sessions if s["pid"] in pids) / len(pids))
    audio_sessions(set(pids), max(0, min(100, now + int(delta))))
    return mixer_view()


# ---------- Quick Access: resolution and refresh rate (Windows, the main display) ----------
# Only modes Windows lists for the display are offered, each is tested before it's set, and it changes back by itself
# unless it's kept (a mode the screen can't show would leave nothing to see). Nothing is saved to Windows' settings, so a
# restart brings back the usual mode.
DISPLAY_KEEP_SECONDS = 15
DISPLAY_LOCK, DISPLAY_UNDO = threading.RLock(), {}  # while a new mode waits to be kept: {"mode", "timer", "until"}


def devmode():
    import ctypes
    from ctypes import wintypes

    class DEVMODEW(ctypes.Structure):
        _fields_ = [("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD), ("dmDriverVersion", wintypes.WORD),
                    ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
                    ("dmPositionX", wintypes.LONG), ("dmPositionY", wintypes.LONG), ("dmDisplayOrientation", wintypes.DWORD),
                    ("dmDisplayFixedOutput", wintypes.DWORD), ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                    ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short),
                    ("dmFormName", wintypes.WCHAR * 32), ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD),
                    ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD), ("dmDisplayFlags", wintypes.DWORD),
                    ("dmDisplayFrequency", wintypes.DWORD), ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
                    ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD), ("dmReserved1", wintypes.DWORD),
                    ("dmReserved2", wintypes.DWORD), ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(dm)
    return dm


def display_current():
    import ctypes
    dm = devmode()
    if not ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm)):  # -1: the mode in use
        return None
    return {"w": dm.dmPelsWidth, "h": dm.dmPelsHeight, "hz": dm.dmDisplayFrequency}


def display_view():
    """{current, modes: [{w, h, hz: [..]}] smallest first, keep: seconds left to keep a new mode}; None where it can't be set."""
    import ctypes
    current = display_current()
    if not current:
        return None
    found, i, dm = {}, 0, devmode()
    while ctypes.windll.user32.EnumDisplaySettingsW(None, i, ctypes.byref(dm)):
        i += 1
        if dm.dmBitsPerPel == 32 and dm.dmPelsWidth >= 1024 and dm.dmPelsHeight >= 600 and dm.dmDisplayFrequency >= 24:
            found.setdefault((dm.dmPelsWidth, dm.dmPelsHeight), set()).add(dm.dmDisplayFrequency)
    modes = [{"w": w, "h": h, "hz": sorted(hz)} for (w, h), hz in sorted(found.items(), key=lambda m: (m[0][0] * m[0][1], m[0][0]))]
    left = max(0, int(DISPLAY_UNDO.get("until", 0) - time.time()))
    return {"current": current, "modes": modes, "keep": left}


def display_apply(w, h, hz):
    import ctypes
    dm = devmode()
    dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency = w, h, hz
    dm.dmFields = 0x80000 | 0x100000 | 0x400000  # width, height, refresh rate
    change = ctypes.windll.user32.ChangeDisplaySettingsExW
    # tested first (CDS_TEST), then set for now only (no registry flag)
    if change(None, ctypes.byref(dm), None, 0x2, None) != 0 or change(None, ctypes.byref(dm), None, 0, None) != 0:
        raise ValueError(T("Windows wouldn't set that display mode"))


def display_set(w, h, hz):
    view = display_view()
    if not view or not any(m["w"] == w and m["h"] == h and hz in m["hz"] for m in view["modes"]):
        raise ValueError(T("The display doesn't offer that mode"))
    with DISPLAY_LOCK:
        before = DISPLAY_UNDO.get("mode") or view["current"]  # a second change before keeping still goes back to the first
        display_apply(w, h, hz)
        if DISPLAY_UNDO.get("timer"):
            DISPLAY_UNDO["timer"].cancel()
        timer = threading.Timer(DISPLAY_KEEP_SECONDS, display_undo)
        timer.daemon = True
        DISPLAY_UNDO.update(mode=before, timer=timer, until=time.time() + DISPLAY_KEEP_SECONDS)
        timer.start()


def display_keep():
    with DISPLAY_LOCK:
        if DISPLAY_UNDO.get("timer"):
            DISPLAY_UNDO["timer"].cancel()
        DISPLAY_UNDO.clear()


def display_undo():
    with DISPLAY_LOCK:
        mode = DISPLAY_UNDO.get("mode")
        DISPLAY_UNDO.clear()
        if mode:
            try:
                display_apply(mode["w"], mode["h"], mode["hz"])
            except Exception:
                log_error()


# A display mode of a game's own (its ⋯ menu): set as it starts, put back when it ends. What to put back is kept in a file,
# so it still happens if the helper restarts mid-game.
GAME_DISPLAY, DISPLAY_BEFORE = "display-games.json", "display-before.json"


def game_display_save(game_id, w, h, hz):
    """w = 0 takes the game's mode away."""
    modes = load(GAME_DISPLAY, {})
    if w:
        view = display_view()
        if not view or not any(m["w"] == w and m["h"] == h and hz in m["hz"] for m in view["modes"]):
            raise ValueError(T("The display doesn't offer that mode"))
        modes[game_id] = {"w": w, "h": h, "hz": hz}
    else:
        modes.pop(game_id, None)
    store(GAME_DISPLAY, modes)


DISPLAY_NOTE = [""]  # a line for the page when a game's display mode wasn't used: the launch reply carries it


def game_display_start(game_id):
    """Switches to the game's own mode just before it starts. What to go back to is saved first, so a crash mid-game can't
    leave the desktop in the game's mode (game_display_end puts it back, also at start-up). A mode the screen no longer
    offers, or one Windows won't set, is skipped: the game starts in the current mode and DISPLAY_NOTE says so."""
    DISPLAY_NOTE[0] = ""
    want = load(GAME_DISPLAY, {}).get(game_id)
    if not want:
        return game_display_end()
    leftover = load(DISPLAY_BEFORE, None)
    try:
        view = display_view()
        if not view or not any(m["w"] == want["w"] and m["h"] == want["h"] and want["hz"] in m["hz"] for m in view["modes"]):
            DISPLAY_NOTE[0] = T("This screen no longer offers {w} × {h} at {hz} Hz, so the game starts in the current display mode", w=want['w'], h=want['h'], hz=want['hz'])
            return
        if view["current"] == want:
            return
        display_keep()  # a change waiting to be kept in Quick Access would otherwise undo itself mid-game
        store(DISPLAY_BEFORE, leftover or view["current"])
        display_apply(want["w"], want["h"], want["hz"])
    except Exception:
        log_error()
        if not leftover:
            store(DISPLAY_BEFORE, None)  # nothing changed: nothing to put back
        DISPLAY_NOTE[0] = T("Couldn't change the display mode, so the game starts in the current one")


def game_display_end():
    """Puts the display back as it was before a game's own mode, if one is waiting to be put back."""
    before = load(DISPLAY_BEFORE, None)
    if before:
        try:
            display_apply(before["w"], before["h"], before["hz"])
            store(DISPLAY_BEFORE, None)  # (kept if Windows wouldn't: the next game's end or the next start-up tries again)
        except Exception:
            log_error()


# ---------- HDR: read and switched on the screen the app is on (Windows' display configuration, user32) ----------
# The packets are laid out as in the Windows SDK's wingdi.h (10.0.26100): a 20-byte header (type, size, adapter LUID, id)
# then the packet's own fields. Windows 11 24H2 and later answer DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO_2 (15),
# which tells HDR apart from wide colour, and take DISPLAYCONFIG_DEVICE_INFO_SET_HDR_STATE (16); older Windows answers only
# the first pair (9 and 10). Any size that isn't the documented one, or any call that fails, reads as "no HDR here", never
# as an error. Switching HDR changes Windows' own setting for that screen, so whatever a game switches is put back.
HDR_BEFORE = "hdr-before.json"  # {"on", "adapter": [low, high], "id"}: HDR as it was before a game switched it
HDR_SIZES = {"header": 20, "path": 72, "mode": 64, "info": 32, "info2": 36, "set": 24, "source": 84}


def hdr_types():
    import ctypes
    from ctypes import wintypes

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class HEADER(ctypes.Structure):  # DISPLAYCONFIG_DEVICE_INFO_HEADER
        _fields_ = [("type", ctypes.c_uint32), ("size", ctypes.c_uint32), ("adapterId", LUID), ("id", ctypes.c_uint32)]

    class SOURCE(ctypes.Structure):  # DISPLAYCONFIG_PATH_SOURCE_INFO
        _fields_ = [("adapterId", LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32), ("statusFlags", ctypes.c_uint32)]

    class TARGET(ctypes.Structure):  # DISPLAYCONFIG_PATH_TARGET_INFO (refreshRate is a DISPLAYCONFIG_RATIONAL: two UINT32)
        _fields_ = [("adapterId", LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32), ("outputTechnology", ctypes.c_uint32),
                    ("rotation", ctypes.c_uint32), ("scaling", ctypes.c_uint32), ("refreshNumerator", ctypes.c_uint32), ("refreshDenominator", ctypes.c_uint32),
                    ("scanLineOrdering", ctypes.c_uint32), ("targetAvailable", wintypes.BOOL), ("statusFlags", ctypes.c_uint32)]

    class PATH(ctypes.Structure):  # DISPLAYCONFIG_PATH_INFO
        _fields_ = [("sourceInfo", SOURCE), ("targetInfo", TARGET), ("flags", ctypes.c_uint32)]

    class INFO(ctypes.Structure):  # DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO: bit 0 supported, 1 enabled, 3 force-disabled by policy
        _fields_ = [("header", HEADER), ("value", ctypes.c_uint32), ("colorEncoding", ctypes.c_uint32), ("bitsPerColorChannel", ctypes.c_uint32)]

    class INFO2(ctypes.Structure):  # DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO_2: bit 4 HDR supported, bit 5 HDR turned on by the user
        _fields_ = [("header", HEADER), ("value", ctypes.c_uint32), ("colorEncoding", ctypes.c_uint32), ("bitsPerColorChannel", ctypes.c_uint32),
                    ("activeColorMode", ctypes.c_uint32)]

    class SET(ctypes.Structure):  # DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE and DISPLAYCONFIG_SET_HDR_STATE: bit 0 on
        _fields_ = [("header", HEADER), ("value", ctypes.c_uint32)]

    class SOURCENAME(ctypes.Structure):  # DISPLAYCONFIG_SOURCE_DEVICE_NAME (CCHDEVICENAME = 32 WCHARs)
        _fields_ = [("header", HEADER), ("viewGdiDeviceName", ctypes.c_wchar * 32)]
    t = {"header": HEADER, "path": PATH, "info": INFO, "info2": INFO2, "set": SET, "source": SOURCENAME}
    if any(ctypes.sizeof(c) != HDR_SIZES[k] for k, c in t.items()):
        return None  # not laid out as Windows expects: no HDR rather than a wrong packet
    return t


def hdr_packet(cls, kind, adapter, target_id):
    import ctypes
    p = cls()
    p.header.type, p.header.size, p.header.id = kind, ctypes.sizeof(cls), target_id
    p.header.adapterId.LowPart, p.header.adapterId.HighPart = adapter
    return p


def hdr_screen_name():
    """The GDI name (\\\\.\\DISPLAY1) of the screen the app's window is on, else of the main screen."""
    import ctypes
    from ctypes import wintypes

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD), ("szDevice", ctypes.c_wchar * 32)]
    u = ctypes.windll.user32
    u.MonitorFromWindow.restype = u.MonitorFromPoint.restype = ctypes.c_void_p
    u.MonitorFromWindow.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    hwnd = frontend_window()
    mon = u.MonitorFromWindow(hwnd, 1) if hwnd else u.MonitorFromPoint(wintypes.POINT(0, 0), 1)  # 1: MONITOR_DEFAULTTOPRIMARY
    mi = MONITORINFOEXW()
    mi.cbSize = ctypes.sizeof(mi)
    return mi.szDevice if mon and u.GetMonitorInfoW(mon, ctypes.byref(mi)) else ""


def hdr_targets(t):
    """The active screens: [(source GDI name, (adapter low, high), target id)], from QueryDisplayConfig."""
    import ctypes
    u = ctypes.windll.user32
    for _ in range(3):  # (the screens can change between the two calls: then it's asked again)
        n_paths, n_modes = ctypes.c_uint32(), ctypes.c_uint32()
        if u.GetDisplayConfigBufferSizes(2, ctypes.byref(n_paths), ctypes.byref(n_modes)) != 0:  # 2: QDC_ONLY_ACTIVE_PATHS
            return []
        paths, modes = (t["path"] * max(1, n_paths.value))(), (ctypes.c_ubyte * (HDR_SIZES["mode"] * max(1, n_modes.value)))()
        r = u.QueryDisplayConfig(2, ctypes.byref(n_paths), paths, ctypes.byref(n_modes), modes, None)
        if r == 122:  # ERROR_INSUFFICIENT_BUFFER
            continue
        if r != 0:
            return []
        out = []
        for p in paths[:n_paths.value]:
            src = (p.sourceInfo.adapterId.LowPart, p.sourceInfo.adapterId.HighPart)
            name = hdr_packet(t["source"], 1, src, p.sourceInfo.id)  # 1: DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME
            gdi = name.viewGdiDeviceName if u.DisplayConfigGetDeviceInfo(ctypes.byref(name)) == 0 else ""
            out.append((gdi, (p.targetInfo.adapterId.LowPart, p.targetInfo.adapterId.HighPart), p.targetInfo.id))
        return out
    return []


def hdr_state(where=None):
    """HDR on a screen: {"supported", "on", "api" (2 the newer pair, 1 the older), "adapter", "id"}, or None where it can't be
    read. `where` ({"adapter", "id"}) picks a screen (a game's, to put back); else the one the app is on. A screen saved before
    a restart has a new adapter id, so the same target id on another adapter counts too."""
    try:
        import ctypes
        t = hdr_types()
        if not t:
            return None
        screens = hdr_targets(t)
        if where:
            pick = next((s for s in screens if list(s[1]) == list(where.get("adapter") or []) and s[2] == where.get("id")), None) \
                or next((s for s in screens if s[2] == where.get("id")), None)
        else:
            name = hdr_screen_name()
            pick = next((s for s in screens if name and s[0].lower() == name.lower()), None)
        if not pick:
            return None
        get = ctypes.windll.user32.DisplayConfigGetDeviceInfo
        p = hdr_packet(t["info2"], 15, pick[1], pick[2])  # DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO_2
        if get(ctypes.byref(p)) == 0:
            return {"supported": bool(p.value >> 4 & 1), "on": bool(p.value >> 5 & 1), "api": 2, "adapter": list(pick[1]), "id": pick[2]}
        p = hdr_packet(t["info"], 9, pick[1], pick[2])  # DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO
        if get(ctypes.byref(p)) != 0:
            return None
        return {"supported": bool(p.value & 1) and not p.value >> 3 & 1, "on": bool(p.value >> 1 & 1), "api": 1, "adapter": list(pick[1]), "id": pick[2]}
    except Exception:
        log_error()
        return None


def hdr_apply(st, on):
    """Turns HDR on or off on the screen hdr_state described (with the pair of calls that screen answered)."""
    import ctypes
    t = hdr_types()
    if not t:
        raise ValueError(T("This screen doesn't report HDR"))
    p = hdr_packet(t["set"], 16 if st["api"] == 2 else 10, tuple(st["adapter"]), st["id"])  # SET_HDR_STATE, or SET_ADVANCED_COLOR_STATE
    p.value = 1 if on else 0
    if ctypes.windll.user32.DisplayConfigSetDeviceInfo(ctypes.byref(p)) != 0:
        raise ValueError(T("Windows wouldn't switch HDR"))


def hdr_view():
    """Quick Access: {"supported", "on"} for the screen the app is on, or None."""
    st = hdr_state()
    return st and {"supported": st["supported"], "on": st["on"]}


def hdr_set(on):
    """Quick Access's HDR row."""
    st = hdr_state()
    if not st or not st["supported"]:
        raise ValueError(T("This screen doesn't report HDR"))
    if st["on"] != bool(on):
        hdr_apply(st, bool(on))


def game_hdr_start(game_id):
    """A game set to HDR on or off (its launch options): switched just before it starts, after its display mode. What to put
    back is saved first. A screen without HDR, or a switch Windows refuses, is skipped with a note: the game starts anyway."""
    want = launch_opts(game_id).get("hdr")
    if not want:
        return game_hdr_end()
    leftover, note = load(HDR_BEFORE, None), ""
    try:
        if load(DISPLAY_BEFORE, None):
            time.sleep(1)  # the screen has just changed mode: it takes a moment to settle
        st = hdr_state()
        if not st or not st["supported"]:
            note = T("This screen doesn't report HDR, so the game starts with HDR as it was")
        elif st["on"] != (want == "on"):
            store(HDR_BEFORE, leftover or {"on": st["on"], "adapter": st["adapter"], "id": st["id"]})
            hdr_apply(st, want == "on")
    except Exception:
        log_error()
        if not leftover:
            store(HDR_BEFORE, None)  # nothing changed: nothing to put back
        note = T("Couldn't switch HDR, so the game starts with HDR as it was")
    if note:
        DISPLAY_NOTE[0] = " ".join(n for n in (DISPLAY_NOTE[0], note) if n)


def game_hdr_end():
    """Puts HDR back as it was before a game switched it, if that is waiting to be done (also at start-up, after a crash)."""
    before = load(HDR_BEFORE, None)
    if not isinstance(before, dict) or "on" not in before:
        return
    try:
        st = hdr_state(before)
        if st and st["on"] != bool(before["on"]):
            hdr_apply(st, bool(before["on"]))
        if st:
            store(HDR_BEFORE, None)  # (kept while that screen isn't there or Windows won't: the next end or start-up tries again)
    except Exception:
        log_error()


# A game's own launch options (its menu › Launch options): extra arguments for a game this app starts as a program, a
# program to run before it and one after it, and the in-game menu with Select and Back swapped. One file for the PC,
# shared by every profile. It makes this app start programs, so all of it is checked when it's saved and again each time
# it's read (whatever fails is ignored), only POST routes change it, and settings backups leave it out (BACKUP_SHARED):
# a backup made somewhere else must never be able to plant a program to run here.
LAUNCH_OPTS = "launch-games.json"
LAUNCH_OPTS_LOCK = threading.Lock()
LAUNCH_ARGS_MAX = 500
HOOK_EXTS = (".exe", ".bat", ".cmd", ".ps1")
HOOK_WAIT = 60  # seconds a game waits, at most, for a "before" program it's set to wait for
AFTER_DUE = set()  # games started with an "after" program: it runs when that game's session ends
BEFORE_WAITING = set()  # games waiting for their "before" program: not started a second time meanwhile
HOOK_PROBLEM = {}  # (game, "before" or "after"): why it couldn't start the last time, for its row
LAUNCH_NOTES = {}  # game: notes for the launch reply (a program that couldn't start, arguments not added)
PAD_DEFAULT_MAP = {"ok": "a", "back": "b", "options": "y", "alt": "x", "prevTab": "lb", "nextTab": "rb", "pageUp": "lt", "pageDown": "rt", "system": "view"}
OVERLAY_SWAP = {"at": 0.0, "on": False}  # whether the game being played has Select and Back swapped (looked up every 3 s at most)


def launch_text_ok(text):
    """Arguments as typed: at most 500 characters, with no control characters or line breaks."""
    return isinstance(text, str) and len(text) <= LAUNCH_ARGS_MAX and not re.search("[\x00-\x1f\x7f-\x9f\u2028\u2029]", text)


def launch_arg_list(text, script=False):
    """Typed arguments split into separate items the way Windows splits a command line (CommandLineToArgvW). For a .bat
    or .cmd file (script) no item may hold a quote or %: cmd.exe reads its command line, and would end the quoting or
    put a variable in."""
    if not launch_text_ok(text):
        raise ValueError(T("Arguments can be up to {n} characters, with no line breaks", n=LAUNCH_ARGS_MAX))
    args = command_args(text) if text.strip() else []
    if script and any('"' in a or "%" in a for a in args):
        raise ValueError(T("Arguments for a .bat or .cmd file can't contain \" or %"))
    return args


def hook_path_shaped(path):
    """A before/after program's path as text: absolute on a drive letter (never a \\\\server share or \\\\?\\ path), already
    normalised, with no . or .. in it, no stream (:) or wildcard, ending in .exe, .bat, .cmd or .ps1; a .bat or .cmd with no %."""
    if not isinstance(path, str) or len(path) > 1000 or not re.fullmatch(r"[A-Za-z]:\\[^\x00-\x1f\"*?<>|/:]+", path):
        return False
    ext = os.path.splitext(path)[1].lower()
    return (path == os.path.normpath(path) and not any(p in (".", "..") for p in path.split("\\")) and ext in HOOK_EXTS
            and not (ext in (".bat", ".cmd") and "%" in path))


def hook_problem(path):
    """Why a before/after program can't be used now (None: it can): its path as hook_path_shaped wants, on one of this PC's
    own drives (not a network drive with a letter), and the file there. Asked when it's chosen and again when it's run."""
    if not hook_path_shaped(path):
        return T("Choose a program (.exe) or a script (.bat, .cmd or .ps1) on this PC's own drives")
    import ctypes
    if ctypes.windll.kernel32.GetDriveTypeW(path[:3]) == 4:  # DRIVE_REMOTE
        return T("Choose a program (.exe) or a script (.bat, .cmd or .ps1) on this PC's own drives")
    if not os.path.isfile(path):
        return T("{name} isn't there any more", name=os.path.basename(path))
    return None


def launch_opts_clean(v):
    """One game's entry as it's read: only what passes the checks, the rest dropped."""
    out = {}
    if not isinstance(v, dict):
        return out
    if launch_text_ok(v.get("args")) and v["args"].strip():
        out["args"] = v["args"]
    for which in ("before", "after"):
        h = v.get(which)
        if not isinstance(h, dict) or not hook_path_shaped(h.get("path")):
            continue
        args = h.get("args", "")
        try:
            launch_arg_list(args, h["path"].lower().endswith((".bat", ".cmd")))
        except ValueError:
            continue
        out[which] = {"path": h["path"], "args": args, **({"wait": True} if which == "before" and h.get("wait") is True else {})}
    if v.get("buttons") == "swap":
        out["buttons"] = "swap"
    if v.get("hdr") in ("on", "off"):
        out["hdr"] = v["hdr"]
    return out


def launch_opts_all():
    data = load(LAUNCH_OPTS, {})
    if not isinstance(data, dict):
        return {}
    return {k: c for k, c in ((k, launch_opts_clean(v)) for k, v in data.items() if isinstance(k, str)) if c}


def launch_opts(game_id):
    return launch_opts_all().get(game_id, {})


def launch_direct(game):
    """A game this app starts as a program itself (a PC game's own program, a port, an emulator): extra arguments go on its
    command line. One started through a store's launcher or opened by Windows has none of its own here."""
    L = game.get("launch") or {}
    return L.get("type") == "emu" or (L.get("type") == "exe" and not L.get("handoff"))


def launch_opts_view(game_id):
    g = STATE["byId"].get(game_id)
    if not g:
        raise ValueError(T("Game not found"))
    o, L = launch_opts(game_id), g.get("launch") or {}
    uri = L.get("uri") or ""
    via = ("" if launch_direct(g) else T("Set launch options in Steam") if uri.startswith("steam://")
           else T("{store} starts this game: set its launch options there", store=g.get("source") or g.get("group") or "")
           if L.get("handoff") or re.match(r"[A-Za-z][\w+.-]+:", uri) else T("Windows opens this one, so no arguments can be added here"))

    def hook(which):
        h = o.get(which)
        return h and {**h, "name": os.path.basename(h["path"]), "ps1": h["path"].lower().endswith(".ps1"),
                      "problem": hook_problem(h["path"]) or HOOK_PROBLEM.get((game_id, which), "")}
    return {"direct": not via, "via": via, "args": o.get("args", ""), "before": hook("before"), "after": hook("after"),
            "buttons": o.get("buttons", "app"), "hdr": o.get("hdr", ""), "hdrSupported": bool((hdr_state() or {}).get("supported")), "count": len(o)}


def launch_opts_save(body):
    """POST /api/launchopts: one change to a game's launch options ({id, field, ...}), checked before it's written."""
    game_id, field = str(body.get("id") or ""), body.get("field")
    if game_id not in STATE["byId"]:
        raise ValueError(T("Game not found"))
    with LAUNCH_OPTS_LOCK:  # (one change at a time: two at once would lose one)
        data = load(LAUNCH_OPTS, {})
        data = {k: c for k, c in ((k, launch_opts_clean(v)) for k, v in data.items() if isinstance(k, str)) if c} if isinstance(data, dict) else {}
        o = data.get(game_id, {})
        value = body.get("value")
        if field == "args":
            if not launch_direct(STATE["byId"][game_id]):
                raise ValueError(T("This game starts through its store or Windows, so no arguments can be added here"))
            launch_arg_list(value)  # (raises for text it won't take)
            o["args"] = value.strip()
        elif field in ("before", "after"):
            path = body.get("path")
            if not path:
                o.pop(field, None)
            else:
                if not isinstance(path, str) or any(p in (".", "..") for p in re.split(r"[\\/]", path)) or path.startswith(("\\", "/")):
                    raise ValueError(T("Choose a program (.exe) or a script (.bat, .cmd or .ps1) on this PC's own drives"))
                path = os.path.normpath(path)
                problem = hook_problem(path)
                if problem:
                    raise ValueError(problem)
                o[field] = {"path": path, "args": ""}
            HOOK_PROBLEM.pop((game_id, field), None)
        elif field in ("beforeArgs", "afterArgs"):
            h = o.get(field[:-4])
            if not h:
                raise ValueError(T("Choose the program first"))
            launch_arg_list(value, h["path"].lower().endswith((".bat", ".cmd")))
            h["args"] = value.strip()
        elif field == "wait":
            if not o.get("before"):
                raise ValueError(T("Choose the program first"))
            o["before"].pop("wait", None)
            if value is True:
                o["before"]["wait"] = True
        elif field == "buttons":
            if value not in ("app", "swap"):
                raise ValueError(T("Choose one of the choices shown"))
            o["buttons"] = value
        elif field == "hdr":  # "" leaves HDR as it is
            if value not in ("", "on", "off"):
                raise ValueError(T("Choose one of the choices shown"))
            o.pop("hdr", None)
            if value:
                o["hdr"] = value
        elif field != "reset":
            raise ValueError(T("Choose one of the choices shown"))
        o = {} if field == "reset" else launch_opts_clean(o)
        if o:
            data[game_id] = o
        else:
            data.pop(game_id, None)
        store(LAUNCH_OPTS, data)
    OVERLAY_SWAP["at"] = 0.0
    return launch_opts_view(game_id)


def launch_extra(game, cmd):
    """The game's extra arguments, to go after its command so far (cmd), for a game started here as a program. A game
    that is a .bat or .cmd file is read by cmd.exe, which acts on & | % and the like: it gets them only when each is
    plain (letters, digits and - _ . , : = + / \\ @ #), else none and a note says so."""
    text = launch_opts(game["id"]).get("args")
    if not text:
        return []
    args = command_args(text)
    if cmd[0].lower().endswith((".bat", ".cmd")) and not all(re.fullmatch(r"[\w.,:=+/\\@#-]+", a) for a in args):
        LAUNCH_NOTES.setdefault(game["id"], []).append(T("The extra arguments weren't added: this game starts from a .bat or .cmd file, which takes only letters, numbers and - _ . , : = + / \\ @ #"))
        return []
    return args


def hook_command(path, args):
    """How a before/after program is started, never through a shell that reads its arguments as commands.
    A program: itself, its arguments as separate items. A .ps1: Windows PowerShell with -File, so the path and arguments
    are values, not script, and the PC's own script policy decides whether it may run (not overridden here). A .bat or
    .cmd: cmd.exe has to run it. It's given one line: /d (no AutoRun commands), /v:off (! stays as it is), /s /c and the
    command in quotes, with the path and each argument in quotes of their own. None of them can hold a quote or %
    (hook_path_shaped, launch_arg_list), so & | < > ^ ( ) in them are plain text. A string, because subprocess would
    quote a list again in a way cmd.exe doesn't read."""
    system = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32")
    ext = os.path.splitext(path)[1].lower()
    if ext == ".exe":
        return [path, *args]
    if ext == ".ps1":
        return [os.path.join(system, "WindowsPowerShell", "v1.0", "powershell.exe"), "-NoProfile", "-NonInteractive", "-File", path, *args]
    return '"%s" /d /v:off /s /c "%s"' % (os.path.join(system, "cmd.exe"), " ".join('"%s"' % a for a in [path, *args]))


def run_hook(game_id, which):
    """Starts a game's before or after program, in its own folder, never as administrator. A script's window stays
    hidden; a program shows as it would from Explorer. Gives the process, or None with HOOK_PROBLEM saying why."""
    h = launch_opts(game_id).get(which)
    if not h:
        return None
    HOOK_PROBLEM.pop((game_id, which), None)
    path, name = h["path"], os.path.basename(h["path"])
    try:
        problem = hook_problem(path)
        if problem:
            raise ValueError(problem)
        ext = os.path.splitext(path)[1].lower()
        cmd = hook_command(path, launch_arg_list(h.get("args", ""), ext in (".bat", ".cmd")))
        return local_spawn(cmd, os.path.dirname(path), console=ext == ".exe" and console_program(path), elevate=False)
    except ValueError as e:
        HOOK_PROBLEM[(game_id, which)] = str(e)
    except OSError as e:
        log_error()
        HOOK_PROBLEM[(game_id, which)] = T("{name} couldn't start: {error}", name=name, error=e.strerror or e)
    return None


def run_before(game_id):
    """launch: the game's "before" program, waited for (60 seconds at most) when it's set to be. Whatever goes wrong is a
    note on the launch reply: the game starts either way."""
    h = launch_opts(game_id).get("before")
    if not h:
        return
    proc = run_hook(game_id, "before")
    if not proc:
        LAUNCH_NOTES.setdefault(game_id, []).append(HOOK_PROBLEM.get((game_id, "before")) or "")
        return
    if h.get("wait"):
        BEFORE_WAITING.add(game_id)
        try:
            proc.wait(timeout=HOOK_WAIT)
        except subprocess.TimeoutExpired:
            LAUNCH_NOTES.setdefault(game_id, []).append(T("{name} was still running after {n} seconds, so the game started anyway", name=os.path.basename(h["path"]), n=HOOK_WAIT))
        finally:
            BEFORE_WAITING.discard(game_id)


def run_after(game_ids):
    """session_end: the "after" program of each game whose session just ended, each in a thread of its own, so the end of
    a session never waits on it. Not for a game Quick Resume paused (that ends its session too): when it really closes."""
    if not AFTER_DUE:
        return
    paused = paused_games()
    for game_id in dict.fromkeys(game_ids):
        if game_id in paused:
            continue
        try:
            AFTER_DUE.remove(game_id)  # (once, however many ends are seen at the same moment)
        except KeyError:
            continue
        threading.Thread(target=run_hook, args=(game_id, "after"), daemon=True).start()


def overlay_pad_map():
    """The in-game menu's buttons for the game being played: the page's (PAD["map"]), with Select and Back swapped for a
    game set to that in its launch options. Checked with the same rule as pad_map_set."""
    now = time.time()
    if now - OVERLAY_SWAP["at"] > 3:
        s = open_session()
        OVERLAY_SWAP.update(at=now, on=bool(s) and launch_opts(s.get("game")).get("buttons") == "swap")
    if not OVERLAY_SWAP["on"]:
        return PAD["map"]
    m = dict(PAD["map"] or PAD_DEFAULT_MAP)
    m["ok"], m["back"] = m["back"], m["ok"]
    return m if pad_map_ok(m) else PAD["map"]


# Play side by side (a PC game's menu, experimental): two copies of the game, one on each half of the screen, for two
# people who then meet in the game's own LAN or online menu. Nothing is put into the game: this only starts its program
# twice (directly, in its own folder, with the person's own rights, never through a shell), gives both copies one
# documented SDL hint, and moves their windows with Windows' own window calls. So it works only for games that allow a
# second copy, run in a window and let each copy take its own input, and each start says what happened. The settings name
# a program to run, so they're kept like launch options: checked when saved and on every read, only POST routes change
# them, and settings backups leave the file out (BACKUP_SHARED).
SBS_FILE = "sidebyside-games.json"
SBS_LOCK = threading.Lock()
SBS_WAIT = 25  # seconds each copy has to show its window
SBS_REDO = (2, 6)  # seconds after placing when both windows are placed again (games resize themselves while loading), then left alone
SBS_AREA = None  # tests only: (left, top, width, height) in pixels to place the windows in, instead of the screen's work area
SBS_ENV = {"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS": "1"}  # SDL's documented hint: controllers are still read while the window isn't in front
SBS = {}  # game id -> {"procs": the copies this app started, "step": what the start is doing, "" once it's done}
SBS_CASES = ("ok", "one", "launcher", "windowed", "admin", "needsadmin", "closed", "nowindow", "nostart")
SBS_API = []  # user32, kernel32, advapi32 and EnumWindows' callback type, set up once (sbs_api)


def sbs_case_text(case):
    return {"ok": T("Both copies started side by side"),
            "one": T("This game only allows one copy at a time"),
            "launcher": T("This game starts through its launcher, so the app can't place its windows"),
            "windowed": T("Set the game to windowed or borderless in its own settings, then try again"),
            "admin": T("The game is running as administrator, so the app can't place its window"),
            "needsadmin": T("This game asks for administrator rights, so the app won't start it side by side"),
            "closed": T("The game closed straight away"),
            "nowindow": T("The game didn't open a window within {n} seconds", n=SBS_WAIT),
            "nostart": T("Windows couldn't start the game's program")}.get(case, "")


def sbs_kind(g):
    """"direct" for a PC game this app starts as its own program (.exe), "store" for one a store's launcher starts (a link,
    or a launcher program that hands over): the person chooses its program once. "" where side by side isn't offered:
    emulated and cloud entries, folders, web pages, files Windows opens, games not installed."""
    L = g.get("launch") or {}
    if g.get("source") in ("Emulators", "Cloud") or g.get("group") == "Cloud" or g.get("isFolder") or not g.get("installed", True):
        return ""
    if L.get("type") == "exe" and not L.get("handoff"):
        return "direct" if str(L.get("exe") or "").lower().endswith(".exe") else ""
    uri = str(L.get("uri") or "")
    return "store" if L.get("type") == "exe" or (L.get("type") == "uri" and re.match(r"[A-Za-z][\w+.-]+:", uri) and not re.match(r"https?:", uri, re.I)) else ""


def sbs_problem(path):
    """Why a chosen program can't be used (None: it can): a .exe whose path is shaped as hook_path_shaped wants (a drive
    letter, never a \\\\server share), on one of this PC's own drives, and there. Asked when it's chosen and again at each start."""
    if not hook_path_shaped(path) or not path.lower().endswith(".exe"):
        return T("Choose the game's program (.exe) on this PC's own drives")
    import ctypes
    if ctypes.windll.kernel32.GetDriveTypeW(path[:3]) == 4:  # DRIVE_REMOTE
        return T("Choose the game's program (.exe) on this PC's own drives")
    if not os.path.isfile(path):
        return T("{name} isn't there any more", name=os.path.basename(path))
    return None


def sbs_clean(v):
    """One game's entry as it's read: only what passes the checks, the rest dropped."""
    out = {}
    if not isinstance(v, dict):
        return out
    if hook_path_shaped(v.get("exe")) and v["exe"].lower().endswith(".exe"):
        out["exe"] = v["exe"]
    for k in ("args1", "args2"):
        if launch_text_ok(v.get(k)) and v[k].strip():
            out[k] = v[k]
    if v.get("layout") == "tb":
        out["layout"] = "tb"
    if v.get("background") is False:
        out["background"] = False
    last = v.get("last")
    if (isinstance(last, dict) and last.get("case") in SBS_CASES and type(last.get("at")) in (int, float) and type(last.get("left")) is int
            and 0 <= last["left"] <= 2):
        out["last"] = {"case": last["case"], "at": float(last["at"]), "left": last["left"]}
    return out


def sbs_all():
    data = load(SBS_FILE, {})
    if not isinstance(data, dict):
        return {}
    return {k: c for k, c in ((k, sbs_clean(v)) for k, v in data.items() if isinstance(k, str)) if c}


def sbs_program(g, o):
    """(program, its own arguments, working folder) both copies start with, or ValueError saying why there's none."""
    if sbs_kind(g) == "direct":
        L = g["launch"]
        if not os.path.isfile(L["exe"]):
            raise ValueError(T("The selected program is missing. Change app location from the game menu."))
        return L["exe"], list(L.get("args") or []), L.get("cwd") or os.path.dirname(L["exe"])
    if not o.get("exe"):
        raise ValueError(T("Choose the game's program first"))
    problem = sbs_problem(o["exe"])
    if problem:
        raise ValueError(problem)
    return o["exe"], [], os.path.dirname(o["exe"])


def sbs_view(game_id):
    g = STATE["byId"].get(game_id)
    if not g or not sbs_kind(g):
        raise ValueError(T("Game not found"))
    o, kind, entry = sbs_all().get(game_id, {}), sbs_kind(g), SBS.get(game_id) or {}
    exe = g["launch"]["exe"] if kind == "direct" else o.get("exe", "")
    problem = "" if not exe else sbs_problem(exe) if kind == "store" else "" if os.path.isfile(exe) else T("The selected program is missing. Change app location from the game menu.")
    last = o.get("last")
    return {"kind": kind, "store": (g.get("source") or g.get("group") or "") if kind == "store" else "", "exe": exe, "name": os.path.basename(exe), "problem": problem or "",
            "args1": o.get("args1", ""), "args2": o.get("args2", ""), "layout": o.get("layout", "lr"), "background": o.get("background", True),
            "step": entry.get("step", ""), "running": bool(entry) and not entry.get("step"),
            "last": last and {"ok": last["case"] == "ok", "text": sbs_case_text(last["case"]), "at": last["at"],
                              "left": "" if last["case"] == "ok" else T("Both copies are left running") if last["left"] == 2
                              else T("What started is left running: close it as usual") if last["left"] else ""}}


def sbs_save(body):
    """POST /api/sidebyside: one change to a game's side by side settings ({id, field, ...}), checked before it's written."""
    game_id, field, value = str(body.get("id") or ""), body.get("field"), body.get("value")
    g = STATE["byId"].get(game_id)
    if not g or not sbs_kind(g):
        raise ValueError(T("Game not found"))
    with SBS_LOCK:  # (one change at a time: two at once would lose one)
        data = load(SBS_FILE, {})
        data = {k: c for k, c in ((k, sbs_clean(v)) for k, v in data.items() if isinstance(k, str)) if c} if isinstance(data, dict) else {}
        o = data.get(game_id, {})
        if field == "exe":
            if sbs_kind(g) != "store":
                raise ValueError(T("This game's own program is used"))
            path = body.get("path")
            if not path:
                o.pop("exe", None)
            else:
                if not isinstance(path, str) or any(p in (".", "..") for p in re.split(r"[\\/]", path)) or path.startswith(("\\", "/")):
                    raise ValueError(T("Choose the game's program (.exe) on this PC's own drives"))
                path = os.path.normpath(path)
                problem = sbs_problem(path)
                if problem:
                    raise ValueError(problem)
                o["exe"] = path
        elif field in ("args1", "args2"):
            launch_arg_list(value)  # (raises for text it won't take)
            o[field] = value.strip()
        elif field == "layout" and value in ("lr", "tb"):
            o["layout"] = value
        elif field == "background" and isinstance(value, bool):
            o["background"] = value
        else:
            raise ValueError(T("Choose one of the choices shown"))
        o = sbs_clean(o)
        if o:
            data[game_id] = o
        else:
            data.pop(game_id, None)
        store(SBS_FILE, data)
    return sbs_view(game_id)


def sbs_note(game_id, case, left):
    """The game's Last result: what happened (a case of SBS_CASES), when, and how many copies were left running."""
    with SBS_LOCK:
        data = sbs_all()
        data[game_id] = sbs_clean({**data.get(game_id, {}), "last": {"case": case, "at": time.time(), "left": left}})
        store(SBS_FILE, data)


def sbs_api():
    """Copies of user32, kernel32 and advapi32 of side by side's own (the argument types set here stay here)."""
    if not SBS_API:
        import ctypes
        import ctypes.wintypes as W
        u, k, a = (ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "kernel32", "advapi32"))
        H, proto = ctypes.c_void_p, ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        u.EnumWindows.argtypes = [proto, H]
        u.GetWindowThreadProcessId.argtypes, u.GetWindowThreadProcessId.restype = [H, ctypes.POINTER(W.DWORD)], W.DWORD
        for f in (u.IsWindowVisible, u.IsIconic, u.IsZoomed, u.IsWindow, u.BringWindowToTop, u.SetForegroundWindow):
            f.argtypes = [H]
        u.GetWindow.argtypes, u.GetWindow.restype = [H, W.UINT], H
        u.GetClassNameW.argtypes = [H, ctypes.c_wchar_p, ctypes.c_int]
        u.GetWindowRect.argtypes = [H, ctypes.POINTER(W.RECT)]
        u.GetWindowLongPtrW.argtypes, u.GetWindowLongPtrW.restype = [H, ctypes.c_int], ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes, u.SetWindowLongPtrW.restype = [H, ctypes.c_int, ctypes.c_ssize_t], ctypes.c_ssize_t
        u.SetWindowPos.argtypes = [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
        u.ShowWindowAsync.argtypes = [H, ctypes.c_int]
        u.MonitorFromWindow.argtypes, u.MonitorFromWindow.restype = [H, W.DWORD], H
        u.GetMonitorInfoW.argtypes = [H, H]
        u.GetForegroundWindow.restype = H
        u.AttachThreadInput.argtypes = [W.DWORD, W.DWORD, W.BOOL]
        try:
            u.SetThreadDpiAwarenessContext.argtypes, u.SetThreadDpiAwarenessContext.restype = [H], H
        except AttributeError:  # (before Windows 10 1607)
            pass
        k.OpenProcess.argtypes, k.OpenProcess.restype = [W.DWORD, W.BOOL, W.DWORD], H
        k.CloseHandle.argtypes = [H]
        a.OpenProcessToken.argtypes = [H, W.DWORD, ctypes.POINTER(H)]
        a.GetTokenInformation.argtypes = [H, ctypes.c_int, H, W.DWORD, ctypes.POINTER(W.DWORD)]
        SBS_API.extend([u, k, a, proto])
    return SBS_API


def sbs_windows(pids, skip=()):
    """The windows of these processes a game can play in, biggest first, as [(window, process id)]: visible, top-level
    (owned by no other window), not a tool window or a message box, and at least 200 × 150 pixels or minimized (a game in
    exclusive fullscreen minimizes when it loses the focus). Windows in skip are left out."""
    if not pids:
        return []
    import ctypes
    import ctypes.wintypes as W
    u, _, _, proto = sbs_api()
    found = []

    def cb(hwnd, _):
        pid, name = W.DWORD(), ctypes.create_unicode_buffer(64)
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if (pid.value in pids and hwnd not in skip and u.IsWindowVisible(hwnd) and not u.GetWindow(hwnd, 4)  # GW_OWNER
                and not u.GetWindowLongPtrW(hwnd, -20) & 0x80 and u.GetClassNameW(hwnd, name, 64) and name.value != "#32770"):  # GWL_EXSTYLE: WS_EX_TOOLWINDOW; a dialog box
            r, iconic = W.RECT(), bool(u.IsIconic(hwnd))
            u.GetWindowRect(hwnd, ctypes.byref(r))
            if iconic or (r.right - r.left >= 200 and r.bottom - r.top >= 150):
                found.append((0 if iconic else (r.right - r.left) * (r.bottom - r.top), hwnd, pid.value))
        return True
    u.EnumWindows(proto(cb), None)
    return [(h, p) for _, h, p in sorted(found, reverse=True)]


def sbs_strangers(folder, since):
    """Programs from the game's folder started after `since` (a process start time, as process_birth gives), with what they
    started: asked once the first copy's own processes have all gone, so these are ones its launcher started."""
    return set().union(*(process_tree(p) for p in folder_processes(folder) if process_birth(p) >= since))


def sbs_elevated(pid):
    """Whether this process runs as administrator. One whose token can't even be looked at from here counts as yes."""
    import ctypes
    import ctypes.wintypes as W
    _, k, a, _ = sbs_api()
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED
    try:
        token = ctypes.c_void_p()
        if not a.OpenProcessToken(h, 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
            return ctypes.get_last_error() == 5
        value, size = W.DWORD(), W.DWORD()
        ok = a.GetTokenInformation(token, 20, ctypes.byref(value), 4, ctypes.byref(size))  # TokenElevation
        k.CloseHandle(token)
        return bool(ok and value.value)
    finally:
        k.CloseHandle(h)


def sbs_area():
    """Where the two windows go, in pixels: the work area (the screen less the taskbar) of the screen this app's window is
    on, else the main screen's. Asked from sbs_run's thread, which is per-monitor DPI aware, so it's the real pixels on any screen."""
    if SBS_AREA:
        return tuple(SBS_AREA)
    import ctypes
    import ctypes.wintypes as W
    u = sbs_api()[0]

    class Info(ctypes.Structure):
        _fields_ = [("size", W.DWORD), ("monitor", W.RECT), ("work", W.RECT), ("flags", W.DWORD)]
    info = Info(ctypes.sizeof(Info))
    if u.GetMonitorInfoW(u.MonitorFromWindow(frontend_window() or None, 1), ctypes.byref(info)):  # MONITOR_DEFAULTTOPRIMARY
        r = info.work
        if r.right > r.left and r.bottom > r.top:
            return r.left, r.top, r.right - r.left, r.bottom - r.top
    return (0, 0) + tuple(screen_size())


def sbs_halves(area, layout):
    """Copy 1's rectangle and copy 2's (left, top, width, height): left and right, or top and bottom ("tb")."""
    x, y, w, h = area
    if layout == "tb":
        return [(x, y, w, h // 2), (x, y + h // 2, w, h - h // 2)]
    return [(x, y, w // 2, h), (x + w // 2, y, w - w // 2, h)]


def sbs_place(hwnd, rect, styles):
    """One window onto its half: restored if maximized or minimized, its title bar and sizing border taken off (the style
    it had is kept in styles), then moved and sized. Requests are posted to the game's own thread (SWP_ASYNCWINDOWPOS), so
    a game busy loading can't hold this up. "admin" when Windows refuses (the game runs as administrator)."""
    import ctypes
    u = sbs_api()[0]
    styles.setdefault(hwnd, u.GetWindowLongPtrW(hwnd, -16))  # GWL_STYLE
    if u.IsZoomed(hwnd) or u.IsIconic(hwnd):
        u.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
    style = u.GetWindowLongPtrW(hwnd, -16)
    if style & 0x00C40000:  # WS_CAPTION | WS_THICKFRAME
        ctypes.set_last_error(0)
        if not u.SetWindowLongPtrW(hwnd, -16, style & ~0x00C40000) and ctypes.get_last_error() == 5:  # ERROR_ACCESS_DENIED
            return "admin"
    x, y, w, h = rect
    ctypes.set_last_error(0)
    if not u.SetWindowPos(hwnd, None, x, y, w, h, 0x4234) and ctypes.get_last_error() == 5:  # ASYNCWINDOWPOS | NOOWNERZORDER | FRAMECHANGED | NOACTIVATE | NOZORDER
        return "admin"
    return ""


def sbs_placed(hwnd, rect):
    """Whether the window is still where it was put (within a few pixels) and not minimized."""
    import ctypes
    import ctypes.wintypes as W
    u, r = sbs_api()[0], W.RECT()
    if not u.IsWindow(hwnd) or u.IsIconic(hwnd) or not u.GetWindowRect(hwnd, ctypes.byref(r)):
        return False
    x, y, w, h = rect
    return max(abs(r.left - x), abs(r.top - y), abs(r.right - x - w), abs(r.bottom - y - h)) <= 8


def sbs_unstyle(styles):
    """The windows' own styles back (title bar and border), for a game that wouldn't stay placed."""
    u = sbs_api()[0]
    for hwnd, style in styles.items():
        if u.IsWindow(hwnd):
            u.SetWindowLongPtrW(hwnd, -16, style)
            u.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x4237)  # as sbs_place, with NOMOVE | NOSIZE


def sbs_focus(hwnd):
    """The foreground to this window, without pressing any key: this thread shares input with the one in front meanwhile."""
    u, k, _, _ = sbs_api()
    if not hwnd or not u.IsWindow(hwnd):
        return
    theirs, ours = u.GetWindowThreadProcessId(u.GetForegroundWindow(), None), k.GetCurrentThreadId()
    attached = theirs and theirs != ours and u.AttachThreadInput(ours, theirs, True)
    u.BringWindowToTop(hwnd)
    u.SetForegroundWindow(hwnd)
    if attached:
        u.AttachThreadInput(ours, theirs, False)


def sbs_pids(game_id):
    """Everything still running from the copies side by side started for this game (followed past a launcher that hands
    over to a child of its own), or an empty set."""
    entry = SBS.get(game_id)
    return set().union(*(game_tree(p.pid) for p in entry["procs"])) if entry else set()


def sbs_resume(game_id):
    """Resume (or Play again) while side by side runs: the first copy's window to the front, restored if minimized. True if there was one."""
    entry = SBS.get(game_id)
    wins = sbs_windows(game_tree(entry["procs"][0].pid)) if entry and entry["procs"] else []
    if wins:
        if sbs_api()[0].IsIconic(wins[0][0]):
            sbs_api()[0].ShowWindowAsync(wins[0][0], 9)  # SW_RESTORE
        sbs_focus(wins[0][0])
    return bool(wins)


def sbs_close(game_id):
    """Close game: both copies and what they started, and only those (each as game_tree still finds it)."""
    for pid in sbs_pids(game_id):
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def sbs_start(game_id):
    """POST /api/sidebyside/start: what can be checked at once is (so the page hears straight away about a missing program),
    then the two copies start in the background (sbs_run) while the page asks GET /api/sidebyside how far it has got."""
    g = STATE["byId"].get(game_id)
    if not g or not sbs_kind(g):
        raise ValueError(T("Game not found"))
    o = sbs_all().get(game_id, {})
    exe, args, cwd = sbs_program(g, o)
    cmds = [[exe, *args, *launch_arg_list(o.get(k, ""))] for k in ("args1", "args2")]  # separate items, never through a shell
    running = RUNNING.get(game_id)
    with SBS_LOCK:
        if game_id in SBS or game_id in RUN_NOW or game_id in LAUNCHING or (running and game_tree(running.pid)) or game_id in paused_games():
            raise ValueError(T("{title} is already running. Close it first.", title=g["title"]))
        entry = SBS[game_id] = {"procs": [], "step": T("Starting the first copy…")}
    env = SBS_ENV if o.get("background", True) else None
    threading.Thread(target=sbs_run, args=(g, entry, cmds, cwd, env, o.get("layout", "lr")), daemon=True).start()
    return sbs_view(game_id)


def sbs_run(g, entry, cmds, cwd, env, layout):
    """The start, in its own thread. Whatever goes wrong, what did start is left running (never closed from here), and the
    game's Last result says what happened."""
    try:
        import ctypes
        try:  # this thread works in real pixels on every screen, whatever its scaling
            sbs_api()[0].SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        except AttributeError:
            pass
        case, left = sbs_steps(g, entry, cmds, cwd, env, layout)
    except Exception:
        log_error()
        case, left = "nostart", sum(1 for p in entry["procs"] if game_tree(p.pid))
    try:
        sbs_note(g["id"], case, left)
    finally:
        entry["step"] = ""
        if not entry["procs"] and SBS.get(g["id"]) is entry:  # nothing started: nothing to follow (sbs_watch)
            del SBS[g["id"]]


def sbs_steps(g, entry, cmds, cwd, env, layout):
    """Copy 1 and its window, copy 2 and a new window of its own, then both placed: (case, copies left running)."""
    game_id, folder = g["id"], os.path.dirname(cmds[0][0])
    u = sbs_api()[0]

    def start(cmd):
        try:
            proc = local_spawn(cmd, cwd, elevate=False, extra_env=env)  # (refused, never raised, when it insists on administrator)
        except OSError as e:
            return None, "needsadmin" if getattr(e, "winerror", 0) == 740 else "nostart"
        entry["procs"].append(proc)
        return proc, ""

    since = int((time.time() + 11644473600 - 1) * 10 ** 7)  # now less a second, counted as Windows counts a process' start
    session_start(game_id)  # one play session while either copy runs (sbs_watch ends it); the display mode first, as for any game
    p1, case = start(cmds[0])
    if not p1:
        session_end(game_id)
        return case, 0
    record_play(game_id)
    threading.Thread(target=sbs_watch, args=(game_id, entry), daemon=True).start()
    deadline = time.time() + SBS_WAIT
    while True:  # copy 1: a window of its own, or of a child it handed over to
        time.sleep(0.25)
        tree = game_tree(p1.pid)
        wins = sbs_windows(tree)
        if wins:
            hwnd1, pid1 = wins[0]
            break
        if not tree and sbs_windows(sbs_strangers(folder, since)):  # gone, and the game's window belongs to no process started here
            return "launcher", 1
        if time.time() > deadline:
            return ("nowindow", 1) if tree else ("launcher", 1) if sbs_strangers(folder, since) else ("closed", 0)
    entry["step"] = T("Starting the second copy…")
    p2, case = start(cmds[1])
    if not p2:
        return case, 1
    deadline = time.time() + SBS_WAIT
    while True:  # copy 2: a new window, of a process of its own (not the first copy's)
        time.sleep(0.25)
        tree1, tree2 = game_tree(p1.pid), game_tree(p2.pid) - {pid1}
        wins = sbs_windows(tree2, skip={hwnd1})
        if wins:
            hwnd2, pid2 = wins[0]
            break
        if not tree1:
            return "closed", int(bool(tree2))
        if not tree2 or time.time() > deadline:  # it closed at once, or never showed a window, while the first copy is up
            return "one", 1 + bool(tree2)
    if sbs_elevated(pid1) or sbs_elevated(pid2):
        return "admin", 2
    entry["step"] = T("Placing the windows…")
    rects, styles, wins, t0 = sbs_halves(sbs_area(), layout), {}, [hwnd1, hwnd2], time.time()
    for n, wait in enumerate((0, *SBS_REDO)):
        time.sleep(max(0, t0 + wait - time.time()))
        if n:  # a game may have made its real window since (a first one while loading): each copy's biggest now
            for i, p in enumerate((p1, p2)):
                found = sbs_windows(game_tree(p.pid) - ({pid2} if i == 0 else {pid1}), skip={wins[1 - i]})
                wins[i] = found[0][0] if found else wins[i]
        for hwnd, rect in zip(wins, rects):
            if sbs_place(hwnd, rect, styles) == "admin":
                return "admin", 2
        front = frontend_window()
        if not n:  # the second copy up front without the focus, the first in front with it
            u.SetWindowPos(wins[1], None, 0, 0, 0, 0, 0x4213)  # HWND_TOP; ASYNCWINDOWPOS | NOOWNERZORDER | NOACTIVATE | NOMOVE | NOSIZE
            sbs_focus(wins[0])
        if front:  # the app's own window under both, as behind_game does for one game
            u.SetWindowPos(front, wins[1], 0, 0, 0, 0, 0x4213)
    time.sleep(0.6)
    if not game_tree(p1.pid) or not game_tree(p2.pid):
        return "closed", int(bool(game_tree(p1.pid))) + int(bool(game_tree(p2.pid)))
    if not all(sbs_placed(h, r) for h, r in zip(wins, rects)):  # exclusive fullscreen, or a game that puts its window back
        sbs_unstyle(styles)
        return "windowed", 2
    sbs_focus(wins[0])
    return "ok", 2


def sbs_watch(game_id, entry):
    """The play session lasts while either copy runs: it ends once both have closed (and the start has finished), and the
    app's window comes back to the front, as after any game."""
    last = time.time()
    while True:
        time.sleep(0.5)
        if entry["step"] or any(p.poll() is None or game_tree(p.pid) for p in list(entry["procs"])):
            last = time.time()
        elif time.time() - last > 3:
            break
    if SBS.get(game_id) is entry:
        del SBS[game_id]
    for p in entry["procs"]:
        SEEN_PIDS.pop(p.pid, None)
    record_play(game_id)  # last played; the time itself is counted as the session ends
    session_end(game_id)
    sbs_focus(frontend_window())


# Windows' power mode (Settings › Power: best efficiency, balanced, best performance). No administrator needed.
POWER_MODES = {"saver": "961cc777-2547-4f9d-8174-7d86181b8a7a", "balanced": "00000000-0000-0000-0000-000000000000",
               "performance": "ded574b5-45a0-4f42-8737-46345c09c238"}


def power_mode(want=None):
    """The mode now ('saver', 'balanced', 'performance'), after setting `want` if given; None where Windows has no such choice."""
    import ctypes
    import uuid
    guid = ctypes.c_ubyte * 16
    dll = ctypes.WinDLL("powrprof")
    try:
        get, put = dll.PowerGetEffectiveOverlayScheme, dll.PowerSetActiveOverlayScheme
    except AttributeError:
        return None
    if want:
        if want not in POWER_MODES:
            raise ValueError(T("Unknown power mode"))
        put.argtypes = [guid]  # (the GUID goes by value)
        if put(guid(*uuid.UUID(POWER_MODES[want]).bytes_le)) != 0:
            raise ValueError(T("Windows wouldn't set that: it needs the Balanced power plan"))
    now = guid()
    if get(ctypes.byref(now)) != 0:
        return None
    found = str(uuid.UUID(bytes_le=bytes(now)))
    return next((name for name, g in POWER_MODES.items() if g == found), None)


# The processor's limit (maximum processor state, %) and boost (processor performance boost mode) in the ACTIVE power plan,
# plugged in and on battery: powrprof's PowerRead/PowerWrite AC/DC ValueIndex, then PowerSetActiveScheme so the change takes
# effect. Windows lets the signed-in user change their power plan without administrator rights; where it doesn't, the
# write fails and nothing is changed. These stay in the power plan after the app closes, so the values from before the
# app first changed anything are kept (POWER_BEFORE, per plan) for "Reset to Windows defaults".
PROC_SUB = "54533251-82be-4824-96c1-47b60b740d00"  # GUID_PROCESSOR_SETTINGS_SUBGROUP
PROC_SETTINGS = {"max": "bc5038f7-23e0-4960-96da-33abaf5935ec", "boost": "be337238-0d82-4146-a960-4f3749d470c7"}  # PROCTHROTTLEMAX, PERFBOOSTMODE
PROC_LIMITS = (100, 90, 80, 70, 60, 50)
POWER_BEFORE = "power-before.json"
POWER_LOCK = threading.Lock()


def power_guid(text):
    import ctypes
    import uuid
    return (ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le)


def power_scheme(dll):
    """The active power plan: (its GUID as passed to powrprof, as text), or None."""
    import ctypes
    import uuid
    p = ctypes.c_void_p()
    if dll.PowerGetActiveScheme(None, ctypes.byref(p)) != 0 or not p.value:
        return None
    try:
        raw = ctypes.string_at(p.value, 16)
    finally:
        ctypes.windll.kernel32.LocalFree(p)  # (PowerGetActiveScheme's memory, freed as its documentation says)
    return (ctypes.c_ubyte * 16).from_buffer_copy(raw), str(uuid.UUID(bytes_le=raw))


def proc_read(dll, scheme, which, dc):
    import ctypes
    from ctypes import wintypes
    v = wintypes.DWORD()
    fn = dll.PowerReadDCValueIndex if dc else dll.PowerReadACValueIndex
    return v.value if fn(None, scheme, power_guid(PROC_SUB), power_guid(PROC_SETTINGS[which]), ctypes.byref(v)) == 0 else None


def proc_all(dll, scheme):
    return {f"{w}{'Dc' if dc else 'Ac'}": proc_read(dll, scheme, w, dc) for w in PROC_SETTINGS for dc in (False, True)}


def proc_write(dll, scheme, which, dc, value):
    """One value written, ERROR_SUCCESS or Windows' error code."""
    fn = dll.PowerWriteDCValueIndex if dc else dll.PowerWriteACValueIndex
    return fn(None, scheme, power_guid(PROC_SUB), power_guid(PROC_SETTINGS[which]), int(value))


def proc_refused(code):
    return ValueError(T("Windows didn't let the app change the power plan, so nothing changed") if code == 5
                      else T("Windows couldn't change the power plan, so nothing changed"))


def proc_view():
    """Quick Access: {"maxAc", "maxDc", "boostAc", "boostDc", "battery", "changed"} for the active plan, or None."""
    import ctypes
    dll = ctypes.WinDLL("powrprof")
    found = power_scheme(dll)
    if not found:
        return None
    v = proc_all(dll, found[0])
    if v["maxAc"] is None or v["boostAc"] is None:
        return None
    before = load(POWER_BEFORE, {})
    return {**v, "battery": system_battery() is not None, "changed": isinstance(before, dict) and found[1] in before}


def proc_apply(dll, scheme, changes):
    """Writes [(which, dc, new, old)] and makes the plan take them; on a refusal, what was written is put back and it raises."""
    done = []
    for which, dc, new, old in changes:
        code = proc_write(dll, scheme, which, dc, new)
        if code != 0:
            for w, d, _, o in reversed(done):
                proc_write(dll, scheme, w, d, o)
            raise proc_refused(code)
        done.append((which, dc, new, old))
    if done:
        code = dll.PowerSetActiveScheme(None, scheme)
        if code != 0:
            for w, d, _, o in reversed(done):
                proc_write(dll, scheme, w, d, o)
            raise proc_refused(code)


def proc_set(which, dc, value):
    """POST /api/qa proc: the processor limit (one of PROC_LIMITS) or boost (True/False), plugged in or (dc) on battery."""
    import ctypes
    if which not in PROC_SETTINGS or (which == "max" and value not in PROC_LIMITS) or (which == "boost" and not isinstance(value, bool)):
        raise ValueError(T("Choose one of the choices shown"))
    if dc and system_battery() is None:
        raise ValueError(T("This PC has no battery"))
    with POWER_LOCK:
        dll = ctypes.WinDLL("powrprof")
        found = power_scheme(dll)
        now = found and proc_all(dll, found[0])
        key = f"{which}{'Dc' if dc else 'Ac'}"
        if not now or now[key] is None:
            raise ValueError(T("Windows didn't say how the power plan is set, so nothing changed"))
        before = load(POWER_BEFORE, {})
        before = before if isinstance(before, dict) else {}
        first = found[1] not in before
        if which == "boost":  # on: the boost mode the plan had before the app changed it, else plain "enabled" (1)
            value = 0 if not value else (before.get(found[1], {}).get(key) or now[key] or 1)
        if now[key] == value:
            return
        if first:  # remembered before anything is written
            store(POWER_BEFORE, {**before, found[1]: now})
        try:
            proc_apply(dll, found[0], [(which, dc, value, now[key])])
        except ValueError:
            if first:
                store(POWER_BEFORE, before)  # nothing changed: nothing to remember
            raise


def proc_reset():
    """Reset to Windows defaults: the limit back to 100% and boost back to what the plan had before the app first changed it."""
    import ctypes
    with POWER_LOCK:
        dll = ctypes.WinDLL("powrprof")
        found = power_scheme(dll)
        now = found and proc_all(dll, found[0])
        if not now or now["maxAc"] is None:
            raise ValueError(T("Windows didn't say how the power plan is set, so nothing changed"))
        before = load(POWER_BEFORE, {})
        before = before if isinstance(before, dict) else {}
        was = before.get(found[1]) if isinstance(before.get(found[1]), dict) else {}
        battery = system_battery() is not None
        want = {"maxAc": 100, "maxDc": 100 if battery else None, "boostAc": was.get("boostAc"), "boostDc": was.get("boostDc") if battery else None}
        changes = [(k[:-2], k.endswith("Dc"), v, now[k]) for k, v in want.items()
                   if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100 and now[k] is not None and now[k] != v]
        proc_apply(dll, found[0], changes)
        before.pop(found[1], None)
        store(POWER_BEFORE, before)


def qa_view():
    """Everything Quick Access shows beyond volume and music, read fresh each time it opens."""
    view = {"outputs": [], "pads": [], "wifi": None, "dnd": False, "brightness": None, "bt": None, "handheld": handheld_name(), "detach": handheld_info()[1], "power": system_battery()}
    for k, fn in (("outputs", sound_outputs), ("pads", xinput_pads), ("wifi", wifi_status), ("dnd", do_not_disturb), ("brightness", screen_brightness),
                  ("bt", bt_audio_devices), ("batteries", bt_batteries), ("pods", pods_battery), ("mixer", mixer_view), ("display", display_view), ("hdr", hdr_view), ("powermode", power_mode), ("proc", proc_view), ("padmouse", lambda: bool(config().get("padMouse")))):
        try:
            view[k] = fn()
        except Exception:
            log_error()
    view["steamBattery"] = PAD_BATTERY[0] if time.time() - PAD_RAW[1] < 60 else None
    return view

def system_power(action):
    """The power menu. Restart and shut down wait a few seconds, so the frontend can say what's happening."""
    if action == "sleep":
        import ctypes
        # SetSuspendState(hibernate=False). Through rundll32 its arguments are garbage, so a PC with hibernation on hibernates.
        threading.Timer(1.0, lambda: ctypes.WinDLL("powrprof").SetSuspendState(False, False, False)).start()
        return
    cmd = {"restart": ["shutdown", "/r", "/t", "3"], "shutdown": ["shutdown", "/s", "/t", "3"]}.get(action)
    if not cmd:
        raise ValueError(T("No such power action"))
    subprocess.Popen([os.path.join(SYSTEM32, cmd[0] + ".exe")] + cmd[1:], creationflags=0x08000000)  # no console window


def steam_downloads():
    """What Steam is downloading or has queued, from its app manifests, plus anything the frontend is unpacking."""
    out = []
    sp = steam_path()
    libs = [sp] if sp else []
    if sp:
        try:
            for v in (ci(vdf(read(os.path.join(sp, "steamapps", "libraryfolders.vdf"))), "libraryfolders") or {}).values():
                if isinstance(v, dict) and v.get("path"):
                    libs.append(v["path"])
        except OSError:
            pass
    seen = set()
    for lib in dict.fromkeys(os.path.normcase(os.path.normpath(p)) for p in libs):
        for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            try:
                st = ci(vdf(read(acf)), "AppState") or {}
            except OSError:
                continue
            appid, flags = ci(st, "appid"), int(ci(st, "StateFlags") or 0)
            done, total = int(ci(st, "BytesDownloaded") or 0), int(ci(st, "BytesToDownload") or 0)
            if appid in seen or not (flags & 2 or 0 < total != done):
                continue
            seen.add(appid)
            g = next((x for x in STATE["games"] if str(x.get("appid")) == str(appid)), {})
            out.append({"id": g.get("id", ""), "title": ci(st, "name") or appid, "cover": g.get("cover", ""), "done": done, "total": total,
                        "status": N("Downloading") if flags & 1536 else N("Update queued") if flags & 2 else N("Queued")})
    for gid in list(UNPACKING):
        g = STATE["byId"].get(gid) or {}
        out.append({"id": gid, "title": g.get("title", T("Game")), "cover": g.get("cover", ""), "done": 0, "total": 0, "status": N("Unpacking")})
    return sorted(out, key=lambda d: d["status"] != "Downloading")


# ---------------------------------------------------------------- following an install handed to a store
# Install on a game that isn't installed opens the store's own app (Steam's install link, or the store's launcher). Until the
# game shows as installed it is followed here: for Steam from its app manifest on disk (read only: no Steam process, no
# network), for the other stores only as "installing" (they keep no progress on disk that can be read without signing in).
INSTALLS = {}  # game id -> {store, appid ("" unless Steam), title, since, scanned, seen (a manifest was found), state}
INSTALLS_LOCK = threading.Lock()
INSTALL_POLL = 3  # seconds between reads of the manifests (never more often)
INSTALL_RESCAN = 90  # seconds between library scans while a game of another store is being installed (a scan is what finds it installed)
INSTALL_GIVE_UP = {"steam": 900, "other": 7200}  # seconds a hand-off is followed with nothing to show for it (the person may have closed the store's dialog)
INSTALL_WATCH = [False]
STEAM_PENDING = set()  # appids Steam has a manifest for that isn't a finished install (filled by scan_steam_local)
STEAM_BUSY = 2 | 256 | 512 | 1024 | 1048576 | 2097152 | 4194304 | 8388608  # update required, running, paused, started, downloading, staging, committing, stopping
STEAM_STAGING = 2097152 | 4194304


def big(v):
    """A byte count from a value in a file that anyone could have edited; 0 for anything else."""
    return int(v) if isinstance(v, str) and v.isdigit() and len(v) < 16 else 0


def steam_libraries():
    """Every Steam library folder on this PC (its own, then the ones added in libraryfolders.vdf)."""
    sp = steam_path()
    libs = [sp] if sp else []
    if sp:
        try:
            for v in (ci(vdf(read(os.path.join(sp, "steamapps", "libraryfolders.vdf"), STEAM_FILE_LIMIT)), "libraryfolders") or {}).values():
                if isinstance(v, dict) and isinstance(v.get("path"), str):
                    libs.append(v["path"])
        except OSError:
            pass
    return list(dict.fromkeys(os.path.normcase(os.path.normpath(p)) for p in libs))


def steam_install_state(st):
    """How far Steam has got with a game, from its manifest's AppState: {state, pct (None when not known), done, total} with state
    installed, downloading, staging (writing what was downloaded), paused, queued or unknown. Bytes are the current phase's."""
    if not isinstance(st, dict) or not st:
        return {"state": "unknown", "pct": None, "done": 0, "total": 0}
    flags = whole(ci(st, "StateFlags"))
    fetched, to_fetch, staged, to_stage = (big(ci(st, k)) for k in ("BytesDownloaded", "BytesToDownload", "BytesStaged", "BytesToStage"))
    if flags & 4 and not flags & STEAM_BUSY:
        return {"state": "installed", "pct": 100, "done": 0, "total": 0}
    staging = bool(flags & STEAM_STAGING) or (to_fetch > 0 and fetched >= to_fetch and to_stage > 0 and staged < to_stage)
    done, total = (staged, to_stage) if staging and to_stage else (fetched, to_fetch)
    pct = min(100, done * 100 // total) if total else None
    if flags & 512:
        state = "paused"
    elif staging and to_stage:
        state = "staging"
    elif to_fetch and (fetched or flags & (256 | 1048576)):
        state = "downloading"
    elif flags & STEAM_BUSY or to_fetch:
        state, pct = "queued", None
    else:
        return {"state": "unknown", "pct": None, "done": 0, "total": 0}
    return {"state": state, "pct": pct, "done": done, "total": total}


def steam_read_state(appid, libs):
    """steam_install_state for one game from the first library holding its manifest; state "missing" when none does."""
    for lib in libs:
        acf = os.path.join(lib, "steamapps", f"appmanifest_{appid}.acf")
        if os.path.isfile(acf):
            try:
                return steam_install_state(ci(vdf(read(acf, STEAM_FILE_LIMIT)), "AppState"))
            except (OSError, ValueError):
                return {"state": "unknown", "pct": None, "done": 0, "total": 0}
    return {"state": "missing", "pct": None, "done": 0, "total": 0}


def note_install(g):
    """A game's Install was pressed: follow it until it is installed (or given up on)."""
    appid = str(g.get("appid") or "") if g.get("source") == "Steam" else ""
    with INSTALLS_LOCK:
        INSTALLS[g["id"]] = {"store": g.get("source") or "", "appid": appid, "title": g["title"], "since": time.time(), "scanned": time.time(),
                             "seen": False, "state": {"state": "unknown", "pct": None, "done": 0, "total": 0}}
        if not INSTALL_WATCH[0]:
            INSTALL_WATCH[0] = True
            threading.Thread(target=watch_installs, daemon=True).start()


def adopt_steam_installs():
    """After a scan: a game Steam itself is downloading (started in Steam, not here) is followed too."""
    for appid in list(STEAM_PENDING):
        g = STATE["byId"].get(f"steam-{appid}")
        if g and not g["installed"] and g["id"] not in INSTALLS and steam_read_state(appid, steam_libraries())["state"] in ("queued", "downloading", "staging", "paused"):
            note_install(g)


def install_tick(now=None):
    """One look at every followed install (watch_installs calls this every INSTALL_POLL seconds). Returns the ids dropped."""
    now = now or time.time()
    with INSTALLS_LOCK:
        items = list(INSTALLS.items())
    libs = steam_libraries() if any(e["appid"] for _, e in items) else []
    done, rescan = [], False
    for gid, e in items:
        g = STATE["byId"].get(gid)
        if g and g["installed"]:
            done.append(gid)
        elif e["appid"]:
            e["state"] = steam_read_state(e["appid"], libs)
            e["seen"] = e["seen"] or e["state"]["state"] not in ("missing", "unknown")
            if e["state"]["state"] == "installed":
                rescan = True  # (it is dropped once the scan has listed it as installed, below)
            elif not e["seen"] and now - e["since"] > INSTALL_GIVE_UP["steam"]:
                done.append(gid)
        elif now - e["since"] > INSTALL_GIVE_UP["other"]:
            done.append(gid)
        elif now - e["scanned"] > INSTALL_RESCAN:
            rescan = True
    if rescan:
        try:
            scan()
        except Exception:
            log_error()
        for gid, e in items:
            e["scanned"] = time.time()
            if e["state"]["state"] == "installed" or (STATE["byId"].get(gid) or {}).get("installed"):
                done.append(gid)
    with INSTALLS_LOCK:
        for gid in done:
            INSTALLS.pop(gid, None)
    return done


def watch_installs():
    """Runs only while something is being installed: reads the manifests every few seconds, then ends."""
    while True:
        time.sleep(INSTALL_POLL)
        try:
            install_tick()
        except Exception:
            log_error()
        with INSTALLS_LOCK:
            if not INSTALLS:
                INSTALL_WATCH[0] = False
                return


def installs_view():
    """For the page (in the ping): the installs followed, by game id."""
    with INSTALLS_LOCK:
        return {gid: {"store": e["store"], "title": e["title"], **({k: e["state"][k] for k in ("state", "pct", "done", "total")} if e["appid"] else {"state": "other"})}
                for gid, e in INSTALLS.items()}


# ---------------------------------------------------------------- Settings > About > Windows and drivers (read only)
# What Windows says about itself and the graphics driver, and a way to open Windows Update or the driver's own app. Nothing is
# looked up online, downloaded or installed here: updates are installed by Windows or by the driver's app.
GPU_CACHE = [None]  # the graphics adapters, asked once per run (one PowerShell call)
GPU_SCRIPT = ("Get-CimInstance Win32_VideoController | ForEach-Object { [pscustomobject]@{ name = [string]$_.Name; version = [string]$_.DriverVersion; "
              "date = $(if ($_.DriverDate) { $_.DriverDate.ToString('yyyy-MM-dd') } else { '' }) } } | ConvertTo-Json -Compress")
DRIVER_APPS = (  # (graphics vendor in the adapter's name, the vendor's app and where its installer puts it)
    ("NVIDIA", "NVIDIA app", [os.path.join(os.environ.get("ProgramFiles", ""), r"NVIDIA Corporation\NVIDIA app\CEF\NVIDIA app.exe")]),
    ("AMD", "AMD Software", [os.path.join(os.environ.get("ProgramFiles", ""), r"AMD\CNext\CNext\RadeonSoftware.exe")]),
)


def parse_gpus(text):
    """The adapters from the PowerShell call's JSON (one object or a list), defensively: [{name, version, date}], nothing for garbage."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return []
    out = []
    for a in data if isinstance(data, list) else [data]:
        if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"].strip():
            clean = lambda v, n: re.sub(r"[^\w .,:()/+-]", "", v if isinstance(v, str) else "")[:n].strip()
            date = a.get("date") if isinstance(a.get("date"), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", a["date"]) else ""
            out.append({"name": clean(a["name"], 80), "version": clean(a.get("version"), 40), "date": date})
    return out[:6]


def gpu_list():
    if GPU_CACHE[0] is None:
        try:
            r = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", GPU_SCRIPT], capture_output=True, text=True, timeout=25, creationflags=0x08000000)
            GPU_CACHE[0] = parse_gpus(r.stdout)
        except (OSError, subprocess.SubprocessError):
            GPU_CACHE[0] = []
    return GPU_CACHE[0]


def windows_version():
    """{name, version, build} from the registry (what winver shows), or empty strings."""
    import winreg
    out = {"name": "", "version": "", "build": ""}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
            def val(n):
                try:
                    return str(winreg.QueryValueEx(k, n)[0])
                except OSError:
                    return ""
            build, ubr = val("CurrentBuildNumber"), val("UBR")
            name = val("ProductName")
            if build.isdigit() and int(build) >= 22000:
                name = name.replace("Windows 10", "Windows 11")  # (the registry keeps saying 10)
            out = {"name": name, "version": val("DisplayVersion") or val("ReleaseId"), "build": build + ("." + ubr if ubr.isdigit() else "")}
    except OSError:
        pass
    return out


def reboot_pending():
    """True when Windows Update says a restart is needed: the RebootRequired key it documents (read only)."""
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired"))
        return True
    except OSError:
        return False


def driver_app(gpus=None):
    """The graphics driver's own app, if one of the known ones is installed and matches an adapter: {name, exe}, else None."""
    names = " ".join(g["name"] for g in (gpu_list() if gpus is None else gpus)).lower()
    for vendor, app, paths in DRIVER_APPS:
        exe = next((p for p in paths if os.path.isabs(p) and os.path.isfile(p)), None)
        if exe and (vendor.lower() in names or (vendor == "AMD" and "radeon" in names)):
            return {"name": app, "exe": exe}
    return None


def windows_view():
    app = driver_app()
    return {"windows": windows_version(), "gpus": gpu_list(), "restart": reboot_pending(), "driverApp": app["name"] if app else ""}


def windows_open(what):
    if what == "update":
        open_target("ms-settings:windowsupdate")
    elif what == "driver":
        app = driver_app()
        if not app:
            raise ValueError(T("The graphics driver's app isn't installed"))
        open_target(app["exe"])
    else:
        raise ValueError(T("Unknown action"))


PLAYERS = {}


def steam_players(appid):
    """Players in a game right now, from Steam's public count (the same number SteamDB shows). No key needed; cached for a minute."""
    hit = PLAYERS.get(appid)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    r = http_json("https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?" + urllib.parse.urlencode({"appid": appid}), timeout=6)
    count = r.get("response", {}).get("player_count")
    PLAYERS[appid] = (time.time(), count)
    return count


FRIENDS = [0.0, []]


def steam_friends():
    """Steam friends with who's online and what they're playing. The Steam key stays here; cached for a minute."""
    acc = load("accounts.json", {}).get("steam")
    if not acc or not acc.get("key"):
        raise ValueError(T("Friends need your Steam account connected with a Web API key. Do that in Settings \u203a Accounts"))
    if time.time() - FRIENDS[0] < 60:
        return FRIENDS[1]
    base = "https://api.steampowered.com/"
    q = urllib.parse.urlencode({"key": acc["key"], "steamid": acc["steamid"], "relationship": "friend"})
    try:
        ids = [f["steamid"] for f in http_json(base + "ISteamUser/GetFriendList/v1/?" + q).get("friendslist", {}).get("friends", [])]
    except urllib.error.HTTPError:
        raise ValueError(T("Steam won't share your friends list. Set it to Public in your Steam privacy settings.")) from None
    people = []
    for i in range(0, len(ids), 100):
        q = urllib.parse.urlencode({"key": acc["key"], "steamids": ",".join(ids[i:i + 100])})
        people += http_json(base + "ISteamUser/GetPlayerSummaries/v2/?" + q).get("response", {}).get("players", [])
    states = {1: T("Online"), 2: T("Busy"), 3: T("Away"), 4: T("Snooze"), 5: T("Looking to trade"), 6: T("Looking to play")}
    out = [{"id": p.get("steamid", ""), "name": p.get("personaname", T("Friend")), "avatar": p.get("avatarmedium", ""), "game": p.get("gameextrainfo", ""),
            "status": p.get("gameextrainfo") or states.get(p.get("personastate", 0), T("Offline")), "online": bool(p.get("personastate"))} for p in people]
    out.sort(key=lambda f: (not f["game"], not f["online"], f["name"].lower()))
    FRIENDS[0], FRIENDS[1] = time.time(), out
    return out


EPIC_FRIENDS = [0.0, []]


def epic_friends():
    """Epic friends: their names and when each was last online (Epic shares no live game status with other apps).
    Through the same Epic sign-in the library uses; cached for two minutes."""
    accounts = load("accounts.json", {})
    acc = accounts.get("epic")
    if not acc:
        return []
    if time.time() - EPIC_FRIENDS[0] < 120:
        return EPIC_FRIENDS[1]
    tok = epic_access()
    me, auth = tok["account_id"], {"Authorization": f"bearer {tok['access_token']}", "User-Agent": EPIC_UA}
    ids = [f["accountId"] for f in http_json(f"https://friends-public-service-prod.ol.epicgames.com/friends/api/v1/{me}/summary", headers=auth).get("friends", [])]
    names = {}
    for i in range(0, len(ids), 100):
        q = urllib.parse.urlencode([("accountId", x) for x in ids[i:i + 100]])
        for a in http_json("https://account-public-service-prod.ol.epicgames.com/account/api/public/account?" + q, headers=auth):
            names[a["id"]] = a.get("displayName") or next((x.get("externalDisplayName") for x in (a.get("externalAuths") or {}).values() if x.get("externalDisplayName")), "")
    try:
        seen = http_json(f"https://presence-public-service-prod.ol.epicgames.com/presence/api/v1/_/{me}/last-online", headers=auth)
    except (urllib.error.URLError, ValueError):
        seen = {}
    out = []
    for fid in ids:
        last = ((seen.get(fid) or [{}])[0]).get("last_online", "")
        try:
            ago = time.time() - calendar.timegm(time.strptime(last[:19], "%Y-%m-%dT%H:%M:%S")) if last else None
        except ValueError:
            ago = None
        online = ago is not None and ago < 600
        status = T("Online on Epic") if online else T("Epic · last online {ago}", ago=fmt_ago(ago)) if ago is not None else T("Epic · offline")
        out.append({"id": "epic-" + fid, "name": names.get(fid) or T("Epic friend"), "avatar": "", "game": "", "status": status,
                    "online": online, "platform": "Epic", "ago": ago if ago is not None else 1e12})
    out.sort(key=lambda f: f["ago"])
    EPIC_FRIENDS[0], EPIC_FRIENDS[1] = time.time(), out
    return out


def fmt_ago(sec):
    m = sec / 60
    return T("just now") if m < 2 else T("{n} min ago", n=int(m)) if m < 60 else T("{n} h ago", n=int(m // 60)) if m < 1440 else T("yesterday") if m < 2880 else T("{n} days ago", n=int(m // 1440))


def button_log(line):
    try:
        with open(os.path.join(DATA, "steam-button.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {line}\n")
    except OSError:
        pass


def steam_button_gesture():
    """The Steam button: one press in a game toggles the overlay; elsewhere a double-press or hold (a single press stays
    Steam's) opens the frontend."""
    title = foreground_title()
    button_log(f"front='{title[:50]}' overlay={overlay_open()} session={bool(open_session())}")
    try:
        if frontend_in_front() and not overlay_open():
            pad_emit("guide", "steam")  # on the frontend itself: its system panel (the Guide button is not one the page moves)
        elif config().get("guideOpens"):
            toggle_overlay()
    except Exception as e:
        button_log(f"  failed: {e!r}")
        raise


def foreground_title():
    import ctypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = ctypes.c_void_p(user32.GetForegroundWindow())
    title = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, title, 256)
    return title.value


PAD_BATTERY = [None, 0.0]
PAD_RAW = [b"", 0.0]  # the latest report, for the tester in Settings > Controllers
# Report 0x42: (byte, bit) of each menu control; the left stick is two signed words at bytes 10 and 12. D-pad directions repeat.
STEAM_PAD = {"system": (3, 6), "ok": (2, 0), "back": (2, 1), "alt": (2, 2), "options": (2, 3), "start": (2, 6), "up": (3, 5), "down": (3, 2), "left": (3, 4), "right": (3, 3), "prevTab": (4, 3), "nextTab": (3, 1)}


# ---------- Steam's desktop keys kept out of games Steam didn't start ----------
# Steam turns a controller into keyboard and mouse for any program it didn't launch itself (its Desktop Layout: B is
# Escape, A is Enter, the d-pad arrow keys...). An emulator started from here reads the controller itself and got those
# keys too: B took Eden out of fullscreen, and quits RetroArch. While such a game is in front, a key that was faked
# (not typed) and arrives while a controller button or stick is in use is dropped. A real keyboard always gets through,
# and so do this program's own keys (marked OWN_KEYS).
OWN_KEYS = 0x55464531  # "UFE1", in the extra info of every key this program presses
KEY_GUARD = {"on": False, "hook": None, "thread": 0, "dropped": set(), "count": 0}
PAD_MOUSE = {"active": False}  # the controller is working a launcher window as a mouse (browser.launcher_mouse)


def pad_in_use():
    """A controller button is down, or a stick or trigger pushed, right now: an Xbox pad through XInput, or a Steam
    Controller through its own reports."""
    import ctypes
    r, at = PAD_RAW[0], PAD_RAW[1]
    if r and time.time() - at < 0.5:
        sticks = [int.from_bytes(r[i:i + 2], "little", signed=True) for i in (10, 12)]
        if r[2] or r[3] or r[4] & 0xFE or any(abs(v) > 9000 for v in sticks):
            return True
    try:
        xinput = KEY_GUARD.get("xinput") or ctypes.WinDLL("xinput1_4")
        KEY_GUARD["xinput"] = xinput
    except OSError:
        return False
    st = (ctypes.c_ubyte * 16)()
    for i in range(4):
        if xinput.XInputGetState(i, st) == 0:
            buttons = st[4] | st[5] << 8
            lx, ly = int.from_bytes(bytes(st[8:10]), "little", signed=True), int.from_bytes(bytes(st[10:12]), "little", signed=True)
            if buttons or st[6] > 30 or st[7] > 30 or abs(lx) > 9000 or abs(ly) > 9000:
                return True
    return False


def key_guard_hook():
    """The low-level keyboard hook's own thread (Windows calls it there): installed while a guarded game is in front."""
    import ctypes
    import ctypes.wintypes as W
    user32, k32 = ctypes.windll.user32, ctypes.windll.kernel32

    class KB(ctypes.Structure):
        _fields_ = [("vk", W.DWORD), ("scan", W.DWORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", ctypes.c_size_t)]
    proto = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, W.WPARAM, W.LPARAM)
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, W.WPARAM, W.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, proto, ctypes.c_void_p, W.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    k32.GetModuleHandleW.restype = ctypes.c_void_p  # a 64-bit handle: cut to 32 bits, the hook isn't set

    def on_key(code, wparam, lparam):
        try:
            if code == 0 and KEY_GUARD["on"]:
                k = ctypes.cast(lparam, ctypes.POINTER(KB)).contents
                up = wparam in (0x101, 0x105)  # WM_KEYUP, WM_SYSKEYUP
                if k.flags & 0x10 and k.extra != OWN_KEYS:  # LLKHF_INJECTED, and not ours
                    if up and k.vk in KEY_GUARD["dropped"]:
                        KEY_GUARD["dropped"].discard(k.vk)
                        return 1
                    if not up and (pad_in_use() or (time.sleep(0.012) or pad_in_use())):  # (Steam can be a moment ahead of our read)
                        KEY_GUARD["dropped"].add(k.vk)
                        KEY_GUARD["count"] += 1
                        return 1
        except Exception:
            pass
        return user32.CallNextHookEx(None, code, wparam, lparam)
    callback = proto(on_key)
    KEY_GUARD["thread"] = k32.GetCurrentThreadId()
    hook = user32.SetWindowsHookExW(13, callback, k32.GetModuleHandleW(None), 0)  # WH_KEYBOARD_LL
    KEY_GUARD["hook"] = hook
    if not hook:
        KEY_GUARD["thread"] = 0
        return
    msg = W.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:  # until WM_QUIT from watch_key_guard
        pass
    if hook:
        user32.UnhookWindowsHookEx(hook)
    KEY_GUARD.update(hook=None, thread=0)


def guarded_game_in_front():
    """A game started from here that Steam didn't start (so Steam types its desktop keys into it) has the screen."""
    session = open_session()
    g = STATE["byId"].get(session["game"]) if session else None
    if not g or g.get("appid") or (g.get("launch") or {}).get("uri", "").startswith("steam:"):
        return False  # Steam's own games get the controller as a gamepad: nothing to keep out
    running = RUNNING.get(session["game"])
    tree = game_tree(running.pid) if running else set()
    import ctypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(ctypes.c_void_p(user32.GetForegroundWindow()), ctypes.byref(pid))
    if pid.value in tree:
        return True
    # still running from before the helper restarted (an update mid-game), so not followed: the program in front is the
    # game's emulator, or the game's own program, windowed or not
    L = g.get("launch") or {}
    program = L.get("emu") or L.get("exe") or ""
    image = process_image(pid.value) if pid.value else ""
    return bool(program and image) and os.path.normcase(os.path.abspath(image)) == os.path.normcase(os.path.abspath(program))


def watch_pad_mouse():
    import browser  # (here: it imports this module)
    browser.launcher_mouse()


def watch_key_guard():
    """The keyboard hook exists only while a guarded game is in front, so nothing else on the PC ever goes through it."""
    import ctypes
    while True:
        try:
            game = bool(open_session()) and guarded_game_in_front()
        except Exception:
            game = False
        on = game or PAD_MOUSE["active"]
        was, KEY_GUARD["on"] = KEY_GUARD["on"], on
        if on and not KEY_GUARD["thread"]:
            threading.Thread(target=key_guard_hook, daemon=True).start()
        elif not on and KEY_GUARD["thread"]:
            ctypes.windll.user32.PostThreadMessageW(KEY_GUARD["thread"], 0x0012, 0, 0)  # WM_QUIT: the hook goes
            KEY_GUARD["thread"] = 0
        if game and not was:  # (a launcher keeps Steam's keyboard, for typing a password)
            threading.Thread(target=keep_steam_keyboard_shut, daemon=True).start()
        time.sleep(0.25 if on else 0.5)


STEAM_KEYBOARD = "Steam Input On-screen Keyboard"  # steamwebhelper's window, a new one for each time it opens


def keep_steam_keyboard_shut():
    """Steam's Desktop Layout puts its on-screen keyboard on X (not a key, so the hook can't catch it): in a guarded game
    it's closed as it appears, checked 50 times a second. If it won't close, it's hidden."""
    import ctypes
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    while KEY_GUARD["on"]:
        hwnd = user32.FindWindowW("SDL_app", STEAM_KEYBOARD)
        if hwnd and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)  # WM_CLOSE
            time.sleep(0.08)
            if user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
                user32.ShowWindow(ctypes.c_void_p(hwnd), 0)  # SW_HIDE
            KEY_GUARD["keyboards"] = KEY_GUARD.get("keyboards", 0) + 1
        time.sleep(0.02)


def steam_button_reader(path, active):
    """Steam keeps its button away from XInput, but the controller's own reports can be read alongside it: 2026 Steam
    Controller, report 0x42, byte 4 bit 0."""
    import ctypes
    import ctypes.wintypes as W
    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.CreateFileW.argtypes = [ctypes.c_wchar_p, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD, W.DWORD, ctypes.c_void_p]
    k32.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.c_void_p]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k32.CreateFileW(path, 0x80000000, 3, None, 3, 0, None)  # read, shared with Steam
    if h in (None, ctypes.c_void_p(-1).value):
        active.discard(path)
        return
    buf, got = ctypes.create_string_buffer(256), W.DWORD()
    down, pressed, released, fired = False, 0.0, 0.0, False
    held, repeat, checked, menus = set(), {}, 0.0, False
    while k32.ReadFile(h, buf, 256, ctypes.byref(got), None):  # waits for each report, about 260 a second
        if got.value >= 3 and buf.raw[0] == 0x43:  # battery report: charge state, then level in percent (SDL's Steam Controller driver)
            PAD_BATTERY[0], PAD_BATTERY[1] = buf.raw[2], time.time()
            continue
        if got.value < 14 or buf.raw[0] != 0x42:
            continue
        now, on, r = time.time(), bool(buf.raw[4] & 1), buf.raw
        PAD_RAW[0], PAD_RAW[1] = r[:30], now
        if now - checked > 0.1:
            checked, menus = now, overlay_open() or frontend_in_front()
        if menus:  # navigation: Steam leaves this controller as a mouse for anything it didn't launch itself
            lx, ly = int.from_bytes(r[10:12], "little", signed=True), int.from_bytes(r[12:14], "little", signed=True)
            state = {k for k, (byte, bit) in STEAM_PAD.items() if r[byte] >> bit & 1}
            state |= {d for d, hit in (("up", ly > 18000), ("down", ly < -18000), ("left", lx < -18000), ("right", lx > 18000)) if hit}
            for k in state - held:
                pad_emit(k, "steam")
                repeat[k] = now + 0.38
            for k in state & set(repeat) & {"up", "down", "left", "right"}:  # directions only; in the short overlay menu just left and right (volume)
                if now >= repeat[k] and (k in ("left", "right") or not overlay_open()):
                    repeat[k] = now + 0.11
                    pad_emit(k, "steam")
            held = state
        else:
            held, repeat = set(), {}
        if on and not down:
            if playing():  # in a game one press is enough
                fired = True
                threading.Thread(target=steam_button_gesture, daemon=True).start()
            elif now - released < 0.4 and not fired:
                fired = True
                threading.Thread(target=steam_button_gesture, daemon=True).start()
            pressed = now
        elif on and now - pressed > 0.6 and not fired:
            fired = True
            threading.Thread(target=steam_button_gesture, daemon=True).start()
        elif down and not on:
            released = 0.0 if fired else now  # after a gesture, the next press starts afresh
            fired = False
        down = on
    k32.CloseHandle(h)
    active.discard(path)


def steam_hid_paths():
    """The device paths of Valve's controller interfaces connected now."""
    import ctypes
    import ctypes.wintypes as W

    class GUID(ctypes.Structure):
        _fields_ = [("a", W.DWORD), ("b", W.WORD), ("c", W.WORD), ("d", ctypes.c_ubyte * 8)]

    class Iface(ctypes.Structure):
        _fields_ = [("cbSize", W.DWORD), ("guid", GUID), ("flags", W.DWORD), ("res", ctypes.c_void_p)]
    setup = ctypes.windll.setupapi
    setup.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    setup.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), ctypes.c_wchar_p, ctypes.c_void_p, W.DWORD]
    setup.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), W.DWORD, ctypes.POINTER(Iface)]
    setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(Iface), ctypes.c_void_p, W.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    setup.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    guid, found = GUID(), []
    ctypes.windll.hid.HidD_GetHidGuid(ctypes.byref(guid))
    devs = setup.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x12)  # present, device interfaces
    i, iface = 0, Iface()
    iface.cbSize = ctypes.sizeof(Iface)
    while setup.SetupDiEnumDeviceInterfaces(devs, None, ctypes.byref(guid), i, ctypes.byref(iface)):
        i += 1
        buf = ctypes.create_string_buffer(1024)
        ctypes.cast(buf, ctypes.POINTER(W.DWORD))[0] = 8
        if setup.SetupDiGetDeviceInterfaceDetailW(devs, ctypes.byref(iface), buf, 1024, None, None):
            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            if "vid_28de" in path.lower():
                found.append(path)
    setup.SetupDiDestroyDeviceInfoList(devs)
    return found


def watch_steam_button():
    """Keep a reader on each Valve controller interface, picking up controllers as they connect."""
    active = set()
    while True:
        for path in steam_hid_paths():
            if path not in active:
                active.add(path)
                threading.Thread(target=steam_button_reader, args=[path, active], daemon=True).start()
        time.sleep(30)


def played_seconds(p, game_id, sessions=None):
    """Time played as seconds. Logs from before 1.2.7 kept whole minutes per launch (rounded down, so short launches
    counted nothing) and missed launches the helper wasn't watching to the end: those take the session total if larger."""
    if "seconds" not in p:
        if sessions is None:
            sessions = load("sessions.json", [])
        total = sum(min(s["end"] - s["start"], 8 * 3600) for s in sessions if s.get("game") == game_id and s.get("end"))
        p["seconds"] = max(p.get("minutes", 0) * 60, int(total))
    return p["seconds"]


PLAYLOG_LOCK = threading.Lock()  # a game ending while another starts: both their times kept


def record_play(game_id, seconds=0):
    with PLAYLOG_LOCK:
        log = load("playlog.json", {})
        p = log.setdefault(game_id, {"lastPlayed": 0, "minutes": 0, "seconds": 0})
        p["lastPlayed"] = int(time.time())
        p["seconds"] = played_seconds(p, game_id) + int(seconds)
        p["minutes"] = p["seconds"] // 60
        store("playlog.json", log)
    g = STATE["byId"].get(game_id)
    if g:
        g["lastPlayed"] = p["lastPlayed"]
        g["minutes"] = max(g["minutes"], p["minutes"])


YEAR_RANGE = (2000, 2100)  # the years /api/stats/year answers for


def year_stats(year, sessions, lookup, zone, now):
    """The "Your year" numbers for `year` from this app's own play sessions. Days, months, weekdays and hours are the ones on
    the person's clock (`zone`, None for this PC's own), and a session that crosses midnight (or New Year) is cut there.
    `lookup` maps a game id to {id, title, cover, source, added} for games still in the library; others count in the totals only."""
    hour = datetime.timedelta(hours=1)
    months, weekdays, parts, days, per_game, sources, years = [0.0] * 12, [0.0] * 7, [0.0] * 4, set(), {}, {}, set()
    first_ever, longest, first = {}, (0, None), None
    for s in sessions if isinstance(sessions, list) else []:
        try:
            a, e = s["start"], s.get("end")
            b = now if e is None else e  # a session still open counts up to now
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (a, b)):
                continue
            b = min(b, now, a + 8 * 3600)  # as in played_seconds: one session never counts more than 8 hours
            gid = s["game"]
            if not isinstance(gid, str) or not 0 < a < b < 4e9:
                continue
            src = (lookup.get(gid) or {}).get("source")  # (the store of the copy played)
            gid = (lookup.get(gid) or {}).get("id", gid)  # a copy of a game owned on several stores is that game
            first_ever[gid] = min(first_ever.get(gid, a), a)
            start, end = datetime.datetime.fromtimestamp(a, zone), datetime.datetime.fromtimestamp(b - 0.001, zone)
            years.update((start.year, end.year))
            if year not in (start.year, end.year):
                continue
            t, mine, began = a, 0, None
            while t < b:  # cut at every local hour: that includes midnight
                dt = datetime.datetime.fromtimestamp(t, zone)
                nxt = (dt.replace(minute=0, second=0, microsecond=0) + hour).timestamp()
                nxt = min(b, nxt if nxt > t else t + 3600)
                if dt.year == year:
                    sec = nxt - t
                    mine += sec
                    began = began or t
                    months[dt.month - 1] += sec
                    weekdays[dt.weekday()] += sec
                    parts[0 if 5 <= dt.hour < 12 else 1 if 12 <= dt.hour < 17 else 2 if 17 <= dt.hour < 22 else 3] += sec
                    days.add(dt.date())
                t = nxt
            if mine:
                per_game[gid] = per_game.get(gid, 0) + mine
                if src:
                    sources[src] = sources.get(src, 0) + mine
                if mine > longest[0]:
                    longest = (mine, gid)
                if first is None or began < first[0]:
                    first = (began, gid)
        except (KeyError, TypeError, ValueError, OverflowError, OSError, AttributeError):
            continue  # a damaged entry
    total = sum(per_game.values())
    cfg = config()

    def game(gid):
        g = lookup.get(gid) or {}
        return {"id": g.get("id", gid), "title": g.get("title"), "cover": web_art(g.get("cover") or "", cfg) if g else ""}

    streak = run = 0
    last = None
    for d in sorted(days):
        run = run + 1 if last is not None and d.toordinal() == last + 1 else 1
        streak, last = max(streak, run), d.toordinal()
    known = [g for g in per_game if g in lookup]
    top = sorted(known, key=lambda g: (-per_game[g], lookup[g].get("title") or ""))[:5]
    # the newest to the library among what was played: when a game's file arrived, else when it was first played
    newest = max(known, key=lambda g: (lookup[g].get("added") or first_ever.get(g, 0), lookup[g].get("title") or ""), default=None)
    return {"year": year, "years": sorted(years), "total": round(total), "games": len(per_game), "days": len(days), "streak": streak,
            "longest": longest[1] and {**game(longest[1]), "seconds": round(longest[0])},
            "top": [{**game(g), "seconds": round(per_game[g]), "share": per_game[g] / total} for g in top],
            "months": [round(m) for m in months], "weekdays": [round(m) for m in weekdays], "parts": [round(m) for m in parts],
            "sources": [{"name": n, "seconds": round(v), "share": v / total} for n, v in sorted(sources.items(), key=lambda kv: (-kv[1], kv[0]))],
            "first": first and game(first[1]), "newest": newest and game(newest)}


def year_view(year=None):
    """/api/stats/year: year_stats for the profile in use, on the profile's own time zone."""
    zone = None
    tz = profile().get("timezone")
    if tz and tz != "auto":
        try:
            from zoneinfo import ZoneInfo
            zone = ZoneInfo(tz)
        except Exception:
            zone = None  # no time zone data on this PC: the PC's own clock
    now = time.time()
    this = datetime.datetime.fromtimestamp(now, zone).year
    if year is None:
        year = this
    lookup = {}
    for g in STATE["games"]:
        lookup[g["id"]] = info = {"id": g["id"], "title": g.get("title"), "cover": g.get("cover"), "source": g.get("source"), "added": g.get("added")}
        for c in g.get("copies") or []:
            lookup.setdefault(c["id"], {**info, "source": c.get("source") or info["source"]})
    out = year_stats(year, load("sessions.json", []), lookup, zone, now)
    out["years"] = sorted({*out["years"], this})
    return out


UNPACK_ERRORS, UNPACKING = {}, set()  # read by the page through /api/unpack while it waits for a zipped game


def clean_unpacked(days=30):
    """data/unpacked holds a copy of each zipped game played with an emulator that can't open archives. A copy goes when
    its game has left the library or hasn't been played for a month (it's unpacked again next time it's played)."""
    root = os.path.join(DATA, "unpacked")
    if not os.path.isdir(root):
        return
    keep = {safe_name(g["id"]) for g in STATE["games"]}
    busy = {safe_name(g) for g in set(RUN_NOW) | UNPACKING | LAUNCHING}
    for name in os.listdir(root):
        path = os.path.join(root, name)
        base = name[:-5] if name.endswith(".done") else name
        if base in busy:
            continue
        marker = os.path.join(root, base + ".done")
        try:
            old = time.time() - os.path.getmtime(marker) > days * 86400 if os.path.isfile(marker) else True
        except OSError:
            continue
        if base not in keep or old:
            (shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) else os.remove(path)) if os.path.exists(path) else None


def unpacked_rom(game, L):
    """Unpack a zipped game into data/unpacked (once; reused while the archive is unchanged) and return the game file inside."""
    src = L["rom"]
    dest = os.path.join(DATA, "unpacked", safe_name(game["id"]))
    stamp = f"{os.path.getsize(src)}:{int(os.path.getmtime(src))}"
    marker = dest + ".done"
    if os.path.isfile(marker):
        try:
            os.utime(marker)  # played now: kept by clean_unpacked for another month
        except OSError:
            pass
    if not (os.path.isdir(dest) and os.path.isfile(marker) and read(marker) == stamp):
        shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest)
        if src.lower().endswith(".zip"):
            import zipfile
            with zipfile.ZipFile(src) as z:
                root = os.path.realpath(dest)
                for m in z.infolist():  # never write outside the folder ("zip slip")
                    if not os.path.realpath(os.path.join(dest, m.filename)).startswith(root + os.sep):
                        raise ValueError(T("That archive has unsafe paths in it"))
                z.extractall(dest)
        else:
            sz = seven_zip()
            if not sz:
                raise ValueError(T("Install 7-Zip to play .7z games"))
            r = subprocess.run([sz, "x", "-y", "-spe", f"-o{dest}", src], capture_output=True, timeout=1800)
            if r.returncode != 0:
                raise ValueError(T("Couldn't unpack that .7z"))
        with open(marker, "w", encoding="utf-8") as f:
            f.write(stamp)
    files = [os.path.join(d, n) for d, _, ns in os.walk(dest) for n in ns]
    for ext in L.get("exts") or []:  # the console's preferred type first (e.g. .cue before .bin), the biggest if several
        hits = [f for f in files if os.path.basename(f).lower() == ext or f.lower().endswith(ext)]
        if hits:
            return max(hits, key=os.path.getsize)
    if not files:
        raise ValueError(T("That archive is empty"))
    return max(files, key=os.path.getsize)


def screen_size():
    """The main screen's real resolution in pixels (ignores Windows display scaling)."""
    try:
        import ctypes
        user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        user32.GetDC.restype = ctypes.c_void_p
        user32.GetDC.argtypes, gdi32.GetDeviceCaps.argtypes = [ctypes.c_void_p], [ctypes.c_void_p, ctypes.c_int]
        user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        dc = user32.GetDC(None)
        w, h = gdi32.GetDeviceCaps(dc, 118), gdi32.GetDeviceCaps(dc, 117)  # DESKTOPHORZRES, DESKTOPVERTRES
        user32.ReleaseDC(None, dc)
        return (w, h) if w and h else (1920, 1080)
    except (OSError, AttributeError):
        return 1920, 1080


def run_emulator(game, L, rom):
    if re.search(r"kyty", os.path.basename(L["emu"]), re.I) and os.path.basename(rom).lower() == "eboot.bin":
        rom = os.path.dirname(rom)  # Kyty loads the whole game folder (eboot.bin, sce_sys, ...)
    cmd = [L["emu"]] + launch_args(game, L, rom)
    proc = spawn(cmd + launch_extra(game, cmd), os.path.dirname(L["emu"].rstrip("/")))  # (the game's extra arguments last)
    RUNNING[game["id"]] = proc
    hold_until_fullscreen(game["id"], proc.pid)
    threading.Thread(target=wait_game, args=[game, proc, time.time()], daemon=True).start()


def launch(game):
    L = game["launch"]
    if L["type"] == "none":  # (the text is English when the library was read: worded again here, in the page's language)
        raise NoEmulator(T("Choose an emulator for {system} in Settings › Systems", system=L["system"]) if L.get("system") else Tv(L["message"]))
    if game["id"] in paused_games():
        running_resume(game["id"])
        return "running"
    running = RUNNING.get(game["id"])
    if running and game_tree(running.pid):  # already playing: bring it back instead of a second copy
        focus_process(running.pid, timeout=5)
        return "running"
    if game["id"] in RUN_NOW:  # never a second copy, however this was asked for
        running_resume(game["id"])
        return "running"
    if game["id"] in SBS:  # playing side by side (or starting to): the first copy brought back, never a third
        sbs_resume(game["id"])
        return "running"
    if game["id"] in LAUNCHING or game["id"] in BEFORE_WAITING:  # already on its way
        return "running"
    LAUNCH_NOTES.pop(game["id"], None)
    if L["type"] == "exe" and not os.path.exists(L["exe"]):
        raise ValueError(T("The selected program is missing. Change app location from the game menu."))
    if L["type"] == "emu" and not os.path.exists(L.get("emu") or ""):
        raise NoEmulator(T("The emulator for {system} is missing. Choose it again in Settings › Systems.", system=game.get('system') or T("this console")))
    if L["type"] == "emu" and config().get("keepOnScreen", True):
        try:
            make_borderless(L["emu"])  # exclusive fullscreen would pause the game whenever the in-game menu opens
        except Exception:
            log_error()
    if L["type"] != "uri" and not L.get("handoff"):
        LAUNCHING.add(game["id"])
    if game.get("installed", True):  # (not for a store's install link: time in its install dialog isn't play time)
        run_before(game["id"])  # its launch options' "before" program (never raises), and the "after" one due at its end
        if launch_opts(game["id"]).get("after"):
            AFTER_DUE.add(game["id"])
        session_start(game["id"])  # Still captures from now until it ends belong to this game
    try:
        started = start_game(game, L)
        if started != "unpacking":  # that one is recorded once it has unpacked and started
            record_play(game["id"])
        return started
    except Exception:  # it never started: nothing is on its way and no session is open, so updates and the next try aren't held up
        LAUNCHING.discard(game["id"])
        session_end(game["id"])
        raise


def start_game(game, L):
    if L["type"] == "uri":
        steam = os.path.join(steam_path() or "", "steam.exe")
        if L["uri"].startswith("steam://rungameid/") and os.path.isfile(steam):
            LAUNCHING.add(game["id"])
            hold_steam_launch(game["id"])
            local_spawn([steam, "-silent", L["uri"]], os.path.dirname(steam))  # -silent: no main Steam window
        else:
            open_target(L["uri"])
        return
    if L["type"] == "exe":
        cmd, cwd = [L["exe"], *L.get("args", [])], L.get("cwd") or os.path.dirname(L["exe"].rstrip("/"))
        if L.get("handoff"):
            # Battle.net or GOG Galaxy starts the game and stays open after it: the game is followed by its install
            # folder (watch_running), like a store link, never by the launcher's own process
            local_spawn(cmd, cwd)
            return
        cmd += launch_extra(game, cmd)  # the game's extra arguments, after its own: separate items, never through a shell
    else:  # emulator: no shell, the ROM path is passed as a single argument
        rom = L["rom"]
        try:
            apply_bios(game.get("system"), wait=False)  # the console's BIOS files set up in its emulator first (not waiting on an install already doing it)
        except Exception:
            log_error()
        if (os.path.splitext(rom)[1].lower() in ARCHIVES and not ZIP_OK.search(os.path.basename(L["emu"]))
                and game.get("system") not in ZIP_GAMES):
            # this emulator can't read archives: unpack (once, kept for next time) in the background, then start it
            def unpack_and_run():
                try:
                    run_emulator(game, L, unpacked_rom(game, L))
                    record_play(game["id"])
                except Exception as e:
                    UNPACK_ERRORS[game["id"]] = str(e) or T("The game couldn't be unpacked")
                    LAUNCHING.discard(game["id"])
                    session_end(game["id"])
                finally:
                    UNPACKING.discard(game["id"])
            UNPACK_ERRORS.pop(game["id"], None)
            UNPACKING.add(game["id"])
            threading.Thread(target=unpack_and_run, daemon=True).start()
            return "unpacking"
        return run_emulator(game, L, rom)
    proc = spawn(cmd, cwd, console=console_program(L["exe"]))
    RUNNING[game["id"]] = proc
    if re.search(r"[\\/]Ports[\\/]", L["exe"]):  # a port's folder is its own, unlike an emulator's shared install
        PORT_DIRS[proc.pid] = cwd
    hold_until_fullscreen(game["id"], proc.pid)
    threading.Thread(target=wait_game, args=[game, proc, time.time()], daemon=True).start()


def change_app_location(game_id, reset=False, body=None):
    if game_id not in STATE["byId"]:
        raise ValueError(T("Game not found"))
    exe = None if reset else chosen_path(body or {}, "path", "file", T("Choose the game or launcher program (.exe)"))
    if not reset and not exe:
        return {"cancelled": True}
    if not reset and (not os.path.isfile(exe) or not exe.lower().endswith(".exe")):
        raise ValueError(T("Choose an existing Windows program (.exe)"))
    with OVERRIDES_LOCK:  # (one change at a time: two at once would lose one)
        overrides = load("overrides.json", {})
        entry = overrides.setdefault(game_id, {})
        if reset:
            entry.pop("appPath", None)
            if not entry:
                overrides.pop(game_id, None)
        else:
            entry["appPath"] = os.path.abspath(exe)
        store("overrides.json", overrides)
    scan()
    return {"ok": True}


# ---------------------------------------------------------------- native file pickers
PICK_LOCK = threading.Lock()


def pick(kind, title, filetypes=None):
    with PICK_LOCK:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        root.update()
        # The dialog is Windows' own, so a controller can't drive it: the controller-mouse is on while it's open (browser.py
        # lets it work a dialog too), and goes back to how it was when it closes, even if the dialog raised
        was = dict(BROWSE)
        BROWSE.update(on=True, at=time.time(), dialog=True)
        try:
            if kind == "dir":
                path = filedialog.askdirectory(parent=root, title=title, mustexist=True)
            else:
                path = filedialog.askopenfilename(parent=root, title=title, filetypes=filetypes or [("Programs", "*.exe")])
            return os.path.normpath(path) if path else None
        finally:
            BROWSE.update(on=was["on"], at=was["at"], dialog=False)
            root.destroy()


# The page's own folder and file picker (a controller can't drive the native dialogs above). It asks for one folder at a
# time and sends back only names; the path it ends up choosing comes back with the request that needs it (chosen_path).
BROWSE_MAX = 3000  # entries listed from one folder


def browse_start():
    """The first list: each drive, then the person's own folders."""
    home = os.path.expanduser("~")
    places = [(name, os.path.join(home, n)) for n, name in (("Desktop", T("Desktop")), ("Documents", T("Documents")), ("Downloads", T("Downloads")), ("Pictures", T("Pictures")))]
    import ctypes
    bits = ctypes.windll.kernel32.GetLogicalDrives()
    roots = [(chr(65 + i) + ":", chr(65 + i) + ":\\") for i in range(26) if bits >> i & 1]  # (not asked what's in them: an empty card reader would stall)
    return [{"name": n, "path": p} for n, p in [(T("Home"), home), *places] if os.path.isdir(p)] + [{"name": n, "path": p} for n, p in roots]


def browse(path, exts=None):
    """One folder for the picker: its sub-folders and, when files are wanted, those ending in one of exts. Names and
    paths only, never what's inside a file; hidden and system entries are left out."""
    if not path:
        return {"path": "", "parent": None, "dirs": browse_start(), "files": []}
    if not isinstance(path, str) or not os.path.isabs(path):
        raise ValueError(T("Send the full path of a folder"))
    if not os.path.isdir(path):
        raise ValueError(T("That folder isn't there any more"))
    path = os.path.normpath(path)
    up = os.path.dirname(path)
    out = {"path": path, "parent": up if up != path else "", "dirs": [], "files": [], "problem": None}
    want = tuple(e.lower() for e in exts) if isinstance(exts, list) and all(isinstance(e, str) for e in exts) else None
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    if e.name.startswith(".") or e.stat().st_file_attributes & 0x6:  # hidden or system
                        continue
                    if e.is_dir():
                        out["dirs"].append({"name": e.name, "path": e.path})
                    elif want is not None and e.name.lower().endswith(want) and e.is_file():
                        out["files"].append({"name": e.name, "path": e.path})
                except OSError:
                    continue  # one entry that can't be read (a broken link) doesn't hide the rest
                if len(out["dirs"]) + len(out["files"]) >= BROWSE_MAX:
                    out["problem"] = T("Only the first {n} are shown", n=BROWSE_MAX)
                    break
    except PermissionError:
        out["problem"] = T("You don't have access to look inside this folder")
    except OSError:
        out["problem"] = T("This folder can't be opened")
    for k in ("dirs", "files"):
        out[k].sort(key=lambda x: x["name"].lower())
    return out


def browse_mkdir(path, name):
    """New folder in the picker: one folder called `name` inside `path`, a folder browse() lists. os.mkdir only, so nothing
    but that one folder is ever made, and one that is already there is an error, never reused."""
    if not isinstance(path, str) or not os.path.isabs(path) or not os.path.isdir(path):
        raise ValueError(T("That folder isn't there any more"))
    if not isinstance(name, str) or not name or len(name) > 100:
        raise ValueError(T("Type a name of up to {n} letters", n=100))
    if re.search(r'[\\/:*?"<>|\x00-\x1f\x7f]', name) or name in (".", "..") or name[-1] in ". ":
        raise ValueError(T("A folder name can't hold \\ / : * ? \" < > | or end with a dot or a space"))
    if BACKUP_DEVICES.fullmatch(name):
        raise ValueError(T("Windows keeps that name for itself. Choose another"))
    path = os.path.normpath(path)
    made = os.path.join(path, name)
    try:
        if os.path.exists(made):
            raise FileExistsError
        os.mkdir(made)
    except FileExistsError:
        raise ValueError(T("There is already a folder or file called {name} here", name=name))
    except OSError:
        raise ValueError(T("The folder couldn't be made here. Check that you can change this folder"))
    return {"path": made}


def chosen_path(body, key, kind, title, filetypes=None):
    """A path the page's picker chose, sent with the request: it must be an existing folder (kind "dir") or file, the
    same as what the native dialog gives back. With none sent (no page to show the picker in) the native dialog asks."""
    p = body.get(key)
    if p is None:
        return pick(kind, title, filetypes)
    if not isinstance(p, str) or not os.path.isabs(p) or not (os.path.isdir(p) if kind == "dir" else os.path.isfile(p)):
        raise ValueError(T("That folder isn't there any more") if kind == "dir" else T("That file isn't there any more"))
    return os.path.normpath(p)


LOCAL_PROVIDERS = {"ea": "EA app", "ubisoft": "Ubisoft Connect", "gog": "GOG", "rockstar": "Rockstar Games", "battlenet": "Battle.net",
                   "amazon": "Amazon Games", "xbox": "Xbox"}


# ---------------------------------------------------------------- EA app, Ubisoft Connect, GOG, Battle.net: installed games
# None of them share your owned-games list without their own sign-in, so (like "Installed Steam games") this finds what
# each launcher has installed on this PC from the entries it writes to Windows' installed-programs list, and starts
# games through the launcher so sign-in, updates and cloud saves still work.
SERVICE_SCANS = ("ea", "ubisoft", "gog", "battlenet", "rockstar", "amazon", "xbox")   # each has an on/off option "<id>Local" (on by default)
OPTION_KEYS = ("steamLocal", "onlineCovers", "showUninstalled", "artBackground", "showScore", "scoreSteam", "scoreUsers", "scoreOpenCritic", "guideOpens", "keepOnScreen", "dndWhilePlaying", "stayAwake", "cloudGeforce", "cloudXbox", "cloudPs", "cloudMoonlight", "groupCopies") + tuple(p + "Local" for p in SERVICE_SCANS)
# The options that change which games the scan lists or where it gets them from (scan_all and scan_cloud read them, and
# onlineCovers decides whether it looks covers up online). Every other option is read when it's used, so changing it only saves.
RESCAN_OPTIONS = frozenset(("steamLocal", "onlineCovers", "cloudGeforce", "cloudXbox", "cloudPs", "cloudMoonlight", "groupCopies") + tuple(p + "Local" for p in SERVICE_SCANS))
SERVICE_APPS = {
    "amazon": [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Amazon Games", "App", "Amazon Games.exe")],
    "xbox": [],  # a Store app with no program to point at: seen by its games folders (service_app)
    "ea": [r"C:\Program Files\Electronic Arts\EA Desktop\EA Desktop\EADesktop.exe"],
    "ubisoft": [r"C:\Program Files (x86)\Ubisoft\Ubisoft Game Launcher\UbisoftConnect.exe", r"C:\Program Files (x86)\Ubisoft\Ubisoft Game Launcher\upc.exe"],
    "battlenet": [r"C:\Program Files (x86)\Battle.net\Battle.net.exe", r"C:\Program Files\Battle.net\Battle.net.exe"],
    "gog": [r"C:\Program Files (x86)\GOG Galaxy\GalaxyClient.exe", r"C:\Program Files\GOG Galaxy\GalaxyClient.exe"],
    "rockstar": [r"C:\Program Files\Rockstar Games\Launcher\Launcher.exe", r"C:\Program Files (x86)\Rockstar Games\Launcher\Launcher.exe"],
}
# Battle.net starts a game by its product code; games not listed here start from their own launcher program instead.
BNET_CODES = {"wow": "WoW", "d3": "D3", "pro": "Pro", "hs_beta": "WTCG", "heroes": "Hero", "s1": "S1", "s2": "S2", "w3": "W3",
              "fenris": "Fen", "osi": "OSI"}


def service_app(provider):
    if provider == "xbox":
        return next(iter(xbox_folders()), None)
    return next((p for p in SERVICE_APPS[provider] if os.path.isfile(p)), None)


def installed_programs():
    """Windows' installed-programs list (what Settings > Apps shows): key name, title, folder and uninstall command."""
    import winreg
    out = []
    for hive, path in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                       (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                       (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
        try:
            root = winreg.OpenKey(hive, path)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    key = winreg.EnumKey(root, i)
                    with winreg.OpenKey(root, key) as k:
                        def val(name):
                            try:
                                return str(winreg.QueryValueEx(k, name)[0] or "")
                            except OSError:
                                return ""
                        out.append({"key": key, "name": val("DisplayName"), "location": val("InstallLocation").strip('"'),
                                    "uninstall": val("UninstallString")})
                except OSError:
                    continue
    return out


def service_game(provider, key, title, folder, launch, cfg):
    gid_, title = gid(provider, key), re.sub(r"\s*[™®©]\s*", " ", title).strip()  # "Battlefield™ 2042": cleaner for artwork searches
    img = find_image([folder], {"cover", "boxart", "poster", title}) if folder and os.path.isdir(folder) else None
    cover = local_art(gid_, img) if img else ""
    return {"id": gid_, "title": title, "group": LOCAL_PROVIDERS[provider], "source": LOCAL_PROVIDERS[provider], "installed": True,
            "minutes": 0, "lastPlayed": 0, "cover": cover, "launch": launch, "folder": folder}


def scan_ea(programs, cfg):
    games = []
    for p in programs:
        folder = p["location"]
        data = os.path.join(folder, "__Installer", "installerdata.xml") if folder else ""
        if not p["name"] or not (os.path.isfile(data) or "eainstaller" in p["uninstall"].lower()) or not os.path.isdir(folder):
            continue
        offer = re.search(r"<contentID>\s*([\w.:-]+)\s*</contentID>", read(data) if os.path.isfile(data) else "")
        if offer and service_app("ea"):
            launch = {"type": "uri", "uri": "origin2://game/launch?offerIds=" + urllib.parse.quote(offer.group(1))}
        else:
            exe = best_exe(folder)
            if not exe:
                continue
            launch = {"type": "exe", "exe": exe, "args": []}
        games.append(service_game("ea", p["key"], clean_title(p["name"]), folder, launch, cfg))
    return games


def scan_ubisoft(programs, cfg):
    import winreg
    names = {p["key"][len("Uplay Install "):]: p["name"] for p in programs if p["key"].startswith("Uplay Install ")}
    games = []
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs")
    except OSError:
        return []
    with root:
        for i in range(winreg.QueryInfoKey(root)[0]):
            try:
                game_id = winreg.EnumKey(root, i)
                with winreg.OpenKey(root, game_id) as k:
                    folder = os.path.normpath(str(winreg.QueryValueEx(k, "InstallDir")[0]))
            except OSError:
                continue
            if not re.fullmatch(r"\d+", game_id) or not os.path.isdir(folder):
                continue
            title = names.get(game_id) or os.path.basename(folder.rstrip("\\/"))
            games.append(service_game("ubisoft", game_id, clean_title(title), folder, {"type": "uri", "uri": f"uplay://launch/{game_id}/0"}, cfg))
    return games


def scan_battlenet(programs, cfg):
    app, games = service_app("battlenet"), []
    for p in programs:
        u = p["uninstall"]
        m = re.search(r"--uid=([\w-]+)", u)
        folder = p["location"]
        if not m or not re.search(r"battle\.net|blizzard", u, re.I) or not p["name"] or not os.path.isdir(folder or ""):
            continue
        uid = m.group(1).lower()
        code = BNET_CODES.get(uid) or BNET_CODES.get(uid.split("_")[0])
        if code and app:
            launch = {"type": "exe", "exe": app, "args": [f"--exec=launch {code}"], "handoff": True}
        else:  # Blizzard games ship a "<Game> Launcher.exe" that goes through Battle.net
            own = [f for f in glob.glob(os.path.join(folder, "* Launcher.exe")) if "battle.net" not in f.lower()]
            exe = own[0] if own else best_exe(folder)
            if not exe:
                continue
            launch = {"type": "exe", "exe": exe, "args": []}
        games.append(service_game("battlenet", uid, clean_title(p["name"]), folder, launch, cfg))
    return games


AMAZON_DB = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Amazon Games", "Data", "Games", "Sql", "GameInstallInfo.sqlite")
AMAZON_FOUND = {"installed": 0, "missing": 0}   # what the last scan found, for Settings > Accounts
_AMAZON_ID_COLS = ("id", "productid", "productidstr", "productasin", "asin")
_AMAZON_TITLE_COLS = ("producttitle", "title", "name")


def amazon_rows(db_path):
    """Every game row found in one of Amazon's databases as (id, title, folder, installed). It is read, never written, and
    uses only the tables and columns that are there, since the layout differs between versions of the Amazon Games app.
    A database it can't open or make sense of gives no rows."""
    import sqlite3
    import tempfile

    def read(path, uri):
        db = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            out = []
            for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
                cols = [r[1] for r in db.execute('PRAGMA table_info("' + table.replace('"', '""') + '")').fetchall()]
                low = {c.lower(): c for c in cols}
                idc = next((low[c] for c in _AMAZON_ID_COLS if c in low), None)
                titlec = next((low[c] for c in _AMAZON_TITLE_COLS if c in low), None)
                if not idc or not titlec:
                    continue
                dirc, instc = low.get("installdirectory"), low.get("installed")
                sel = ", ".join('"%s"' % c for c in (idc, titlec, dirc, instc) if c)
                for row in db.execute('SELECT ' + sel + ' FROM "' + table.replace('"', '""') + '"').fetchall():
                    key, title = row[0], row[1]
                    folder = row[2] if dirc else ""
                    flag = row[-1] if instc else None
                    if flag is None:  # no flag: it is installed when it has a folder that is there
                        flag = 1 if dirc and folder and os.path.isdir(str(folder)) else 0
                    if key and title:
                        out.append((str(key), str(title), str(folder or ""), bool(flag) and str(flag).lower() not in ("0", "false")))
            return out
        finally:
            db.close()

    try:
        return read(db_path, "file:" + urllib.request.pathname2url(db_path) + "?mode=ro&immutable=1")
    except Exception:
        pass
    try:  # locked or in use: read a copy in a temp folder (with its journal, so it is as current as the original)
        with tempfile.TemporaryDirectory() as tmp:
            copy = os.path.join(tmp, "amazon.sqlite")
            shutil.copyfile(db_path, copy)
            for ext in ("-wal", "-shm"):
                if os.path.isfile(db_path + ext):
                    shutil.copyfile(db_path + ext, copy + ext)
            return read(copy, "file:" + urllib.request.pathname2url(copy) + "?mode=ro")
    except Exception:
        return []


def scan_amazon(programs, cfg):
    """Amazon Games keeps its games in small databases of its own, read here without changing them. Installed games start
    through its amazon-games:// link; the ones owned but not installed open the Amazon Games app to install. Anything
    that can't be read means no extra games, never a failed scan."""
    folder = os.path.dirname(AMAZON_DB)
    files = [AMAZON_DB] if os.path.isfile(AMAZON_DB) else []
    try:
        files += sorted(f for f in glob.glob(os.path.join(folder, "*.sqlite")) if os.path.normcase(f) != os.path.normcase(AMAZON_DB))
    except Exception:
        pass
    installed, others, seen_ids, seen_titles = [], [], set(), set()
    for f in files:
        for key, title, where, is_installed in amazon_rows(f):
            if is_installed:  # (also when its folder has gone: it is not an owned-only game then)
                seen_ids.add(key)
                seen_titles.add(clean_title(title).lower())
                if os.path.isdir(where):
                    installed.append((key, title, where))
            else:
                others.append((key, title))
    games = {}
    uri = lambda key: {"type": "uri", "uri": "amazon-games://play/" + urllib.parse.quote(key)} if service_app("amazon") else \
        {"type": "none", "message": N("Install the Amazon Games app to play Amazon games")}
    for key, title, where in installed:
        games.setdefault(key, service_game("amazon", key, clean_title(title), where,
                                           {"type": "uri", "uri": "amazon-games://play/" + urllib.parse.quote(key)}, cfg))
    AMAZON_FOUND["installed"] = len(games)
    missing = 0
    for key, title in others:
        name = clean_title(title)
        if key in seen_ids or key in games or name.lower() in seen_titles:
            continue
        g = service_game("amazon", key, name, "", uri(key), cfg)
        g["installed"] = False
        games[key] = g
        seen_titles.add(name.lower())
        missing += 1
    AMAZON_FOUND["missing"] = missing
    return list(games.values())


def xbox_folders():
    """Each drive's XboxGames folder, where the Xbox app installs PC and Game Pass games."""
    import ctypes
    drives = ctypes.windll.kernel32.GetLogicalDrives()
    found = (chr(65 + i) + ":\\XboxGames" for i in range(2, 26) if drives >> i & 1)
    return [f for f in found if os.path.isdir(f)]


def xbox_families():
    """{package name: package family name} for this account's installed Store packages."""
    r = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                        "Get-AppxPackage | ForEach-Object { $_.Name + '|' + $_.PackageFamilyName }"],
                       capture_output=True, text=True, errors="replace", timeout=60, creationflags=0x08000000)
    return dict(line.strip().split("|", 1) for line in r.stdout.splitlines() if "|" in line)


def xbox_config(path):
    """(package name, app id, title) from a game's MicrosoftGame.config, or None."""
    import xml.etree.ElementTree as ET
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    identity, exe, look = root.find("Identity"), root.find("ExecutableList/Executable"), root.find("ShellVisuals")
    name = identity.get("Name", "") if identity is not None else ""
    if not name or exe is None:
        return None
    title = look.get("DefaultDisplayName", "") if look is not None else ""
    return name, exe.get("Id") or "Game", "" if title.startswith("ms-resource:") else title


def scan_xbox(programs, cfg):
    """Games in the XboxGames folders, started the way the Start menu starts a Store app."""
    found = []
    for root in xbox_folders():
        for name in sorted(os.listdir(root)):
            folder = os.path.join(root, name, "Content")
            info = xbox_config(os.path.join(folder, "MicrosoftGame.config"))
            if info:
                found.append((name, folder, info))
    families = xbox_families() if found else {}
    games = []
    for name, folder, (package, app_id, title) in found:
        family = families.get(package)
        if family:  # (not installed for this account: it couldn't start)
            games.append(service_game("xbox", package, clean_title(title or name), folder,
                                      {"type": "uri", "uri": f"shell:AppsFolder\\{family}!{app_id}"}, cfg))
    return games


def scan_gog(programs, cfg):
    """GOG games: GOG Galaxy and GOG's own offline installers both list each installed game under GOG.com\\Games in the
    registry. With Galaxy installed a game starts through it (cloud saves, achievements); otherwise its own program starts."""
    import winreg
    app, games = service_app("gog"), []
    for path in (r"SOFTWARE\WOW6432Node\GOG.com\Games", r"SOFTWARE\GOG.com\Games"):
        try:
            root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    game_id = winreg.EnumKey(root, i)
                    with winreg.OpenKey(root, game_id) as k:
                        def val(name):
                            try:
                                return str(winreg.QueryValueEx(k, name)[0] or "")
                            except OSError:
                                return ""
                        title, folder, exe, args, depends = val("gameName"), val("path"), val("exe"), val("launchParam"), val("dependsOn")
                        workdir = val("workingDir")
                except OSError:
                    continue
                if not re.fullmatch(r"\d+", game_id) or depends or not title or not os.path.isdir(folder):  # dependsOn: a DLC, not a game
                    continue
                if any(g["id"] == gid("gog", game_id) for g in games):
                    continue
                if app:
                    launch = {"type": "exe", "exe": app, "args": ["/command=runGame", f"/gameId={game_id}", f"/path={folder}"], "handoff": True}
                elif exe and os.path.isfile(exe):
                    # DOSBox and ScummVM classics pass quoted paths ("-conf "..\\dosbox.conf""): split as Windows does
                    launch = {"type": "exe", "exe": exe, "args": command_args(args) if args else [],
                              **({"cwd": workdir} if workdir and os.path.isdir(workdir) else {})}
                else:
                    found = best_exe(folder)
                    if not found:
                        continue
                    launch = {"type": "exe", "exe": found, "args": []}
                games.append(service_game("gog", game_id, clean_title(title), folder, launch, cfg))
    return games


def scan_rockstar(programs, cfg):
    """Rockstar Games Launcher games: each installed one is listed under Rockstar Games in the registry with its folder. A
    game starts from its own program, which goes through the launcher (sign-in, updates) and hands over to the game, so
    it's followed by its folder like Battle.net's."""
    import winreg
    games = []
    for path in (r"SOFTWARE\WOW6432Node\Rockstar Games", r"SOFTWARE\Rockstar Games"):
        try:
            root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    name = winreg.EnumKey(root, i)
                    with winreg.OpenKey(root, name) as k:
                        folder = str(winreg.QueryValueEx(k, "InstallFolder")[0] or "")
                except OSError:
                    continue
                if re.search(r"launcher|social ?club", name, re.I) or not os.path.isdir(folder):
                    continue
                key = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
                if any(g["id"] == gid("rockstar", key) for g in games):
                    continue
                play = [f for f in glob.glob(os.path.join(folder, "Play*.exe"))]  # GTA V's PlayGTAV.exe
                exe = play[0] if play else best_exe(folder)
                if not exe:
                    continue
                games.append(service_game("rockstar", key, clean_title(name), folder, {"type": "exe", "exe": exe, "args": [], "handoff": True}, cfg))
    return games


# ---------------------------------------------------------------- game launchers: installed from setup or Settings when missing
# (id, name, winget package). Each comes from its maker through winget, like the emulators, in the same install queue.
LAUNCHERS = [("steam", "Steam", "Valve.Steam"), ("epic", "Epic Games Launcher", "EpicGames.EpicGamesLauncher"),
             ("ea", "EA app", "ElectronicArts.EADesktop"), ("ubisoft", "Ubisoft Connect", "Ubisoft.Connect"),
             ("gog", "GOG Galaxy", "GOG.Galaxy"), ("battlenet", "Battle.net", "Blizzard.BattleNet"),
             ("rockstar", "Rockstar Games Launcher", "RockstarGames.Launcher")]
LAUNCHER_FILES = {
    "epic": [r"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
             r"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win32\EpicGamesLauncher.exe",
             r"C:\Program Files\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe"],
    "rockstar": [r"C:\Program Files\Rockstar Games\Launcher\Launcher.exe", r"C:\Program Files (x86)\Rockstar Games\Launcher\Launcher.exe"],
}


def launcher_installed(lid):
    if lid == "steam":
        return bool(steam_path())
    if lid in SERVICE_APPS:
        return bool(service_app(lid))
    return any(os.path.isfile(f) for f in LAUNCHER_FILES.get(lid, []))


def queue_launcher(lid):
    entry = next((l for l in LAUNCHERS if l[0] == lid), None)
    if not entry:
        raise ValueError(T("No such launcher"))
    with QUEUE_COND:
        if not any(j.get("launcher") == lid and j["state"] in ("waiting", "installing") for j in QUEUE["jobs"]):
            new_batch()
            QUEUE["next"] += 1
            QUEUE["jobs"].append({"id": QUEUE["next"], "emulator": entry[1], "package": (entry[2], "launcher"), "systems": [], "launcher": lid,
                                  "state": "waiting", "error": ""})
    queue_install([])  # starts the worker if need be and wakes it


def launchers_view():
    out = []
    for lid, name, _ in LAUNCHERS:
        job = next((j for j in reversed(QUEUE["jobs"]) if j.get("launcher") == lid), None)
        out.append({"id": lid, "name": name, "installed": launcher_installed(lid), "job": job_info(job) if job else None})
    return out


def add_library(kind, provider=None, body=None):
    if provider and (provider not in LOCAL_PROVIDERS or kind not in ("pc", "game")):  # (not "folder")
        raise ValueError(T("Unknown game service"))
    cfg, body = config(), body or {}  # (body: the paths the page's picker chose, if it has)
    if kind == "pc":
        path = chosen_path(body, "path", "dir", T("Choose a folder of PC games (one game per subfolder)"))
        if not path:
            return None
        lib = {"type": "pc", "path": path, "name": os.path.basename(path) or path}
    elif kind == "folder":
        path = chosen_path(body, "path", "dir", T("Choose a folder to open from the home screen"))
        if not path:
            return None
        lib = {"type": "folder", "path": path, "name": "Folders", "title": os.path.basename(path.rstrip("\\/")) or path}
    elif kind == "game":
        path = chosen_path(body, "path", "file", "Choose the game's .exe")
        if not path:
            return None
        lib = {"type": "game", "path": path, "name": "PC Ports", "title": title_for_exe(path)}
    elif kind == "roms":
        path = chosen_path(body, "path", "dir", T("Choose a folder of ROMs for one system"))
        if not path:
            return None
        emu = chosen_path(body, "emulator", "file", T("Choose the emulator that plays these games"))
        if not emu:
            return None
        s = detect_system(path)
        lib = {"type": "roms", "path": path, "name": s["system"], "emulator": emu, "args": emulator_args(emu, s["cores"], s["system"]),
               "exts": s["exts"], "thumbs": s["thumbs"]}
    else:
        raise ValueError(T("Unknown library type"))
    if provider:
        lib["name"] = LOCAL_PROVIDERS[provider]
        lib["provider"] = provider
    lib["id"] = gid("lib", lib["type"] + lib["path"])
    if kind == "game":  # adding a game means seeing it: one hidden earlier (by this name or another) is shown again
        with OVERRIDES_LOCK:  # (one change at a time: two at once would lose one)
            overrides = load("overrides.json", {})
            o = overrides.get(gid("pc", path))
            if o and o.pop("hidden", None):
                if not o:
                    overrides.pop(gid("pc", path))
                store("overrides.json", overrides)
            if any(x["id"] == lib["id"] for x in cfg["libraries"]):
                return next(x for x in cfg["libraries"] if x["id"] == lib["id"])
    if any(x["id"] == lib["id"] for x in cfg["libraries"]):
        raise ValueError(T("That library is already added"))
    cfg["libraries"].append(lib)
    store("config.json", cfg)
    return lib


# ---------- many games at once, from a folder of shortcuts (Settings › Libraries) ----------
SHORTCUTS_MAX = 300  # shortcuts looked at in one folder
SHORTCUT_TITLE_MAX = 120  # as long as a title can be renamed to
LAUNCHER_SCHEMES = ("steam", "com.epicgames.launcher", "origin2", "uplay", "amazon-games")  # the links the app already starts games with


def launcher_uri_ok(uri):
    """A link to a game in one of the launchers the app already starts games through: Steam (rungameid or run, with a game's
    number), Epic Games, the EA app, Ubisoft Connect or Amazon Games. Nothing else is ever opened from a shortcut."""
    if not isinstance(uri, str) or len(uri) > 1000 or re.search(r"[\x00-\x20\x7f-\x9f\"<>^|]", uri):
        return False
    m = re.match(r"([a-z][a-z0-9+.-]*)://", uri, re.I)
    if not m or m.group(1).lower() not in LAUNCHER_SCHEMES:
        return False
    if m.group(1).lower() == "steam":
        s = re.fullmatch(r"steam://(?:rungameid|run)/(\d{1,10})", uri, re.I)
        return bool(s) and int(s.group(1)) < 2 ** 32
    return len(uri) > len(m.group(0))


def shortcut_candidates(folder):
    """The shortcuts (.lnk and .url) directly in a folder, at most SHORTCUTS_MAX, each as {"file", "name", "target", "ok",
    "reason", "lib"}: lib is the library entry that adds it (as the single add does: a program as a game, a launcher link as
    a link), and ok says whether it may be added. Plain web links (http, https) are left out and counted. Nothing is run:
    a .lnk is read with Windows' own shortcut object, a .url as text. Returns (items, left_out_by_the_limit, web_links)."""
    try:
        files = sorted((f for f in os.listdir(folder) if f.lower().endswith((".lnk", ".url")) and os.path.isfile(os.path.join(folder, f))), key=str.lower)
    except OSError:
        raise ValueError(T("That folder isn't there any more"))
    more, files = max(0, len(files) - SHORTCUTS_MAX), files[:SHORTCUTS_MAX]
    links = shortcut_targets([os.path.join(folder, f) for f in files if f.lower().endswith(".lnk")])
    cfg, windows = config(), os.path.normcase(os.environ.get("SystemRoot") or r"C:\Windows") + os.sep
    have_libs, have_ids = {l["id"] for l in cfg["libraries"]}, set(STATE["byId"])
    have_runs = {(os.path.normcase(g["launch"]["exe"]), tuple(g["launch"].get("args") or [])) for g in STATE["games"] if (g.get("launch") or {}).get("type") == "exe"}
    have_uris = {g["launch"]["uri"].lower() for g in STATE["games"] if (g.get("launch") or {}).get("type") == "uri"}
    items, seen, web = [], {}, 0
    for f in files:
        path = os.path.join(folder, f)
        link = links.get(path) or {}
        target = (url_of(path) if f.lower().endswith(".url") else link.get("target") or "").strip()
        if re.match(r"https?://", target, re.I):
            web += 1
            continue
        name = re.sub(r"\s*-\s*Shortcut$", "", clean_title(os.path.splitext(f)[0]), flags=re.I)
        name = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", name).split())[:SHORTCUT_TITLE_MAX] or "Game"
        item, lib, dup = {"file": f, "name": name, "target": target[:300], "ok": False, "reason": "", "lib": None}, None, None
        if target.lower().endswith(".exe") and not re.match(r"[a-z][a-z0-9+.-]+://", target, re.I):  # (a file:// address isn't a path)
            args = link.get("args") or ""
            if not os.path.isabs(target) or not os.path.isfile(target):
                item["reason"] = T("Its target isn't there any more")
            elif os.path.normcase(target).startswith(windows):
                item["reason"] = T("It opens a Windows program, not a game")
            elif not launch_text_ok(args):  # the same check as a game's own extra arguments
                item["reason"] = T("Its arguments are too long or have line breaks")
            else:
                exe = os.path.normpath(target)
                lib = {"type": "game", "path": exe, "name": "PC Ports", "title": name}
                if args.strip():
                    lib["args"] = launch_arg_list(args)
                dup = gid("pc", exe) in have_ids or (os.path.normcase(exe), tuple(lib.get("args") or [])) in have_runs
        elif launcher_uri_ok(target):
            lib = {"type": "link", "path": target, "name": "PC Ports", "title": name}
            steam = re.fullmatch(r"steam://(?:rungameid|run)/(\d+)", target, re.I)
            dup = (f"steam-{steam.group(1)}" in have_ids) if steam else (gid("link", target) in have_ids or target.lower() in have_uris)
        else:
            item["reason"] = T("It doesn't open a program or a game launcher")
        if lib:
            lib["id"] = gid("lib", lib["type"] + lib["path"])
            if dup or lib["id"] in have_libs:
                item["reason"] = T("Already in your library")
            elif lib["id"] in seen:
                item["reason"] = T("Same game as {name}", name=seen[lib["id"]])
            else:
                item.update(ok=True, lib=lib)
                seen[lib["id"]] = name
        items.append(item)
    return items, more, web


def add_shortcut_games(folder, files):
    """Add the chosen shortcuts of a folder as games, as many as pass shortcut_candidates' checks now (the page's list is
    only a list of names: what is added is read from the folder again). Nothing is started. Returns (added, skipped)."""
    if not isinstance(files, list) or len(files) > SHORTCUTS_MAX or not all(isinstance(f, str) and f == os.path.basename(f) for f in files):
        raise ValueError(T("Choose the shortcuts again"))
    items = {i["file"]: i for i in shortcut_candidates(folder)[0]}
    chosen = [items[f]["lib"] for f in dict.fromkeys(files) if f in items and items[f]["ok"]]
    if chosen:
        with OVERRIDES_LOCK:  # adding a game means seeing it: one hidden earlier is shown again
            overrides, changed = load("overrides.json", {}), False
            for lib in chosen:
                if lib["type"] == "game" and (o := overrides.get(gid("pc", lib["path"]))) and o.pop("hidden", None):
                    changed = True
                    if not o:
                        overrides.pop(gid("pc", lib["path"]))
            if changed:
                store("overrides.json", overrides)
        with CONFIG_LOCK:
            cfg = config()
            known = {l["id"] for l in cfg["libraries"]}
            chosen = [l for l in chosen if l["id"] not in known]
            cfg["libraries"] += chosen
            store("config.json", cfg)
    return len(chosen), len(set(files)) - len(chosen)


def settings_view():
    cfg, accounts = config(), load("accounts.json", {})
    libs = [{"id": l["id"], "type": l["type"], "name": l["name"], "path": l["path"], "emulator": l.get("emulator"),
             "provider": l.get("provider"), "title": l.get("title") if l["type"] in ("game", "link") else None, "count": STATE["counts"].get("lib:" + l["id"], 0)} for l in cfg["libraries"]]
    acc = {}
    users = steam_users()
    if "steam" in accounts:
        key = accounts["steam"].get("key")  # no key: linked to the Steam on this PC
        acc["steam"] = {"label": users.get(accounts["steam"]["steamid"]) or accounts["steam"]["steamid"], "local": not key,
                        "count": STATE["counts"].get("Steam account" if key else "Steam (installed)", 0), "status": account_failed("steam")}
    if "epic" in accounts:
        acc["epic"] = {"label": accounts["epic"].get("name") or T("connected"), "count": STATE["counts"].get("Epic account", 0), "status": account_failed("epic")}
    if "gog" in accounts:
        acc["gog"] = {"label": "connected", "status": account_failed("gog")}
    if "sgdb" in accounts:
        acc["sgdb"] = {"label": "API key saved", "status": account_failed("sgdb")}
    if "itad" in accounts:
        acc["itad"] = {"label": "API key saved", "status": account_failed("itad")}
    if "ra" in accounts:
        acc["ra"] = {"label": accounts["ra"]["user"], "points": accounts["ra"].get("points", 0), "status": account_failed("ra")}
    extra = sorted({k.split("/", 1)[1] for k in STATE["counts"] if k.startswith("ROMs/")} - set(ROM_FOLDERS))  # folders it doesn't know
    chosen = set(cfg.get("systems") or []) | set(extra)
    platforms = [system_view(p, cfg, chosen) for p in ROM_FOLDERS + extra]
    services = {p: {"detected": bool(service_app(p)), "count": STATE["counts"].get(f"{LOCAL_PROVIDERS[p]} (installed)", 0)} for p in SERVICE_SCANS}
    services["amazon"]["count"], services["amazon"]["notInstalled"] = AMAZON_FOUND["installed"], AMAZON_FOUND["missing"]
    return {"options": {**{k: cfg.get(k, True) for k in OPTION_KEYS}, "dndWhilePlaying": cfg.get("dndWhilePlaying", False), **{k: bool(cfg.get(k)) for k, *_ in CLOUD},
                        "startup": cfg.get("startup")}, "services": services, "libraries": libs, "accounts": acc,
            "errors": STATE["errors"], "steamDetected": bool(steam_path()), "steamSuggestedId": next(iter(users), None), "steamUser": next(iter(users.values()), ""),
            "localSteamCount": STATE["counts"].get("Steam (installed)", 0), "romRoot": cfg.get("romRoot") or "", "platforms": platforms,
            "emuUpdates": {"checked": EMU_UPDATES["checked"], "list": [{"name": n, "to": i.get("to", ""), "systems": i["systems"], "installer": k == "winget"}
                                                                   for k in ("github", "winget") for n, i in EMU_UPDATES[k].items()]},
            "homeMove": (lambda m: {"roms": bool(m["roms"]), "emus": [os.path.basename(a) for a, _ in m["emus"]], "why": m["why"], "home": UFE_HOME})(home_move_plan(cfg)),
            "queue": queue_view(), "profile": profile(), "update": update_view(), "extras": extras_view(),
            "launchers": launchers_view(), "autologon": autologon_view(), "moonlight": bool(moonlight_exe())}


def profile(pid=None):
    """A profile's name, icon, picture and time zone: the one in use, or `pid`'s. setupDone is everyone's (config.json)."""
    pid = PROFILE["id"] if pid is None else pid
    first = config().get("profile", {})
    own = first if not pid else load("profile.json", {}, profile_folder(pid))
    p = {"name": "", "avatar": "", "timezone": "auto", **own, "setupDone": bool(first.get("setupDone")), "id": pid}
    pic = glob.glob(os.path.join(profile_folder(pid), "avatar.*"))
    p["picture"] = f"/api/avatar?id={pid}&v={int(os.path.getmtime(pic[0]))}" if pic else ""
    p["saves"] = os.path.join(profile_folder(pid), "saves") if pid else ""  # its own emulator saves (see profile_saves)
    p["pin"] = has_pin(pid)  # (see pin_check)
    return p


def default_rom_root():
    """C:\\Ultra-Front-End\\ROMs, made if it isn't there: where setup puts ROMs unless you choose another folder."""
    folder = os.path.join(UFE_HOME, "ROMs")
    os.makedirs(folder, exist_ok=True)
    return folder


def set_rom_root(path):
    """Use this folder as the ROMs folder, with a subfolder for every system you play that doesn't have one."""
    emus = find_emulators()  # (the slow search before reading the settings it changes)
    with CONFIG_LOCK:
        cfg = config()
        cfg["romRoot"] = path
        found = auto_emulators(cfg, emus)
        store("config.json", cfg)
    made = sum(ensure_folders(s, cfg) for s in cfg.get("systems") or [])
    apply_soon()
    return made, found


# ---------------------------------------------------------------- moving everything into C:\Ultra-Front-End
# For people set up before 1.2.5 (ROMs in C:\ROMs, downloaded emulators in ~\Emulators): one press in Settings moves them.
# A game's id comes from its path, so everything kept by id (playtime, favourites, art, captures...) goes to the new id.
OWN_EMUS = None  # the emulator folders Ultra Front End itself downloads into ~\Emulators (never the user's own others)
ID_STORES = ("overrides.json", "playlog.json", "ra-match.json", "info-cache.json")  # {game id: ...}
ID_LISTS = ("sessions.json", "captures.json")  # [{"game": game id, ...}]
CONFIG_TEXT = (".yml", ".yaml", ".ini", ".cfg", ".json", ".toml", ".xml", ".conf")


def own_emu_names():
    return set(GITHUB_EMUS) | {"Dolphin-2609a", "Hatari", "MAME"}


def under(path, root):
    """path is root or inside it (Windows: any case)."""
    a, b = os.path.normcase(os.path.abspath(path or "")), os.path.normcase(os.path.abspath(root)).rstrip("\\/")
    return a == b or a.startswith(b + os.sep)


def moved_path(path, moves):
    for old, new in moves:
        if path and under(path, old):
            return new + os.path.abspath(path)[len(os.path.abspath(old).rstrip("\\/")):]
    return path


def home_move_plan(cfg=None):
    """What a move would do: {"roms": (from, to) or None, "emus": [(from, to)], "why": reason it can't, or ""}."""
    cfg = cfg or config()
    plan = {"roms": None, "emus": [], "why": ""}
    root, target = cfg.get("romRoot") or "", os.path.join(UFE_HOME, "ROMs")
    if root and os.path.isdir(root) and not under(root, UFE_HOME):
        if os.path.splitdrive(os.path.abspath(root))[0].lower() != os.path.splitdrive(target)[0].lower():
            plan["why"] = T("Your ROMs folder is on another drive ({drive}), so it stays there", drive=os.path.splitdrive(root)[0])
        elif os.path.exists(target) and os.listdir(target):
            plan["why"] = T("{folder} already has files in it, so your ROMs folder stays where it is", folder=target)
        else:
            plan["roms"] = (os.path.abspath(root), target)
    paths = [e.get("path", "") for e in (cfg.get("emulators") or {}).values()]
    paths += [l.get("emulator") or "" for l in cfg.get("libraries", [])] + [l.get("path", "") for l in cfg.get("libraries", []) if l.get("type") == "game"]
    names = own_emu_names()
    for name in sorted(names):
        src = os.path.join(OLD_EMU_HOME, name)
        if os.path.isdir(src) and any(under(x, src) for x in paths) and not os.path.exists(os.path.join(EMU_HOME, name)):
            plan["emus"].append((src, os.path.join(EMU_HOME, name)))
    return plan


def game_id_sources(g):
    """The text a game's id was made from (its file, its game folder, or an emulator and its arguments), found by trying."""
    L = g.get("launch") or {}
    cands = []  # (program or file, its arguments): the id was made from the file, or from the program and arguments joined
    if L.get("rom"):
        f = L["rom"]
        cands.append((f, []))
        d = os.path.dirname(f)
        for _ in range(6):  # a Switch game kept as a folder: the id is the folder's
            cands.append((d, []))
            d = os.path.dirname(d)
    if L.get("exe"):
        cands += [(L["exe"], []), (L["exe"], list(L.get("args") or []))]
    prefix = g["id"].split("-", 1)[0]
    return [c for c in cands if gid(prefix, " ".join([c[0], *c[1]])) == g["id"]]


def rekey_games(mapping):
    """Everything kept by game id goes to the game's new id."""
    if not mapping:
        return
    folders = [profile_folder(p) for p in ["", *profile_ids()]]  # every profile's own files, not only the one in use's
    for name in ID_STORES:
        for folder in folders if name in PROFILE_FILES else [DATA]:
            d = load(name, {}, folder)
            if isinstance(d, dict) and any(k in mapping for k in d):
                store(name, {mapping.get(k, k): v for k, v in d.items()}, folder)
    for name in ID_LISTS:
        for folder in folders if name in PROFILE_FILES else [DATA]:
            d = load(name, [], folder)
            if isinstance(d, list) and any(isinstance(x, dict) and x.get("game") in mapping for x in d):
                store(name, [{**x, "game": mapping[x["game"]]} if isinstance(x, dict) and x.get("game") in mapping else x for x in d], folder)


def fix_emulator_settings(folder, old, new):
    """A moved emulator's own settings files that name its old folder name the new one instead (RPCS3's games.yml, ...)."""
    pairs = [(old, new), (old.replace("\\", "/"), new.replace("\\", "/")), (old.replace("\\", "\\\\"), new.replace("\\", "\\\\"))]
    base = folder.rstrip("\\/").count(os.sep)
    for dirpath, dirs, files in os.walk(folder):
        if dirpath.count(os.sep) - base >= 4:
            dirs[:] = []
        for f in files:
            full = os.path.join(dirpath, f)
            try:
                if not f.lower().endswith(CONFIG_TEXT) or os.path.getsize(full) > 2 << 20:
                    continue
                with open(full, "rb") as fh:
                    raw = fh.read()
                text = raw.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            changed = text
            for a, b in pairs:
                changed = re.sub(re.escape(a), lambda m: b, changed, flags=re.I)
            if changed != text:
                with open(full, "w", encoding="utf-8", newline="") as fh:
                    fh.write(changed)


def held_inside(folder):
    """Which folders in this one Windows won't let go of (a program has a file in them open), as "PS5" or "PS5, PS3": each
    is renamed and straight back. "" if none is (the folder itself is what's held)."""
    held = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return ""
    for name in names:
        a = os.path.join(folder, name)
        if not os.path.isdir(a):
            continue
        b = a + ".ufe-check"
        try:
            os.rename(a, b)
            os.rename(b, a)
        except OSError:
            held.append(name)
    return ", ".join(held)


def move_to_home():
    """Settings › Libraries: the ROMs folder and Ultra Front End's own emulator downloads into C:\\Ultra-Front-End."""
    busy = busy_with()
    if busy:
        raise ValueError(Tv(BUSY_FIRST[busy]))
    cfg = config()
    plan = home_move_plan(cfg)
    moves = ([plan["roms"]] if plan["roms"] else []) + plan["emus"]
    if not moves:
        raise ValueError(plan["why"] or T("Everything is already in C:\\Ultra-Front-End"))
    with SCAN_LOCK:
        before = {g["id"]: game_id_sources(g) for g in STATE["games"]}
    os.makedirs(EMU_HOME, exist_ok=True)
    done, failed = [], []
    MOVING[0] = True  # (our own look through the folders could be the moment that holds one)
    try:
        for src, dst in moves:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.isdir(dst) and not os.listdir(dst):
                os.rmdir(dst)  # (the empty one a fresh setup may have made)
            for _ in range(40):  # Windows' indexer or antivirus can hold a folder for a moment: up to 20 seconds of tries
                try:
                    os.rename(src, dst)  # same drive: instant, nothing copied
                    done.append((src, dst))
                    break
                except OSError:
                    time.sleep(0.5)
            else:
                failed.append(held_inside(src) or os.path.basename(src))
    finally:
        MOVING[0] = False
    for src, dst in done:
        if under(dst, EMU_HOME):
            fix_emulator_settings(dst, src, dst)
    if plan["roms"] and plan["roms"] in done:
        cfg["romRoot"] = plan["roms"][1]
    for e in (cfg.get("emulators") or {}).values():
        e["path"] = moved_path(e.get("path", ""), done)
        if isinstance(e.get("args"), list):
            e["args"] = [moved_path(a, done) if isinstance(a, str) and os.path.isabs(a) else a for a in e["args"]]
    for l in cfg.get("libraries", []):
        for k in ("path", "emulator"):
            if l.get(k):
                l[k] = moved_path(l[k], done)
        if isinstance(l.get("args"), list):
            l["args"] = [moved_path(a, done) if isinstance(a, str) and os.path.isabs(a) else a for a in l["args"]]
    store("config.json", cfg)
    mapping = {}
    for old_id, sources in before.items():
        for first, args in sources:
            new_x = " ".join([moved_path(first, done), *[moved_path(a, done) if os.path.isabs(a) else a for a in args]])
            new_id = gid(old_id.split("-", 1)[0], new_x)
            if new_id != old_id:
                mapping[old_id] = new_id
                break
    rekey_games(mapping)
    scan()
    return {"moved": [os.path.basename(d) for _, d in done], "failed": failed, "games": len(mapping)}


# ---------------------------------------------------------------- systems: the consoles you play, and their BIOS files
# Each system you choose gets ROMs\<console>\ and, when its emulator needs or can use files of the console's own, a
# ROMs\<console>\BIOS\ with a README. What's found there is set up for the emulator (BIOS_APPLY): a setting pointed at the
# folder, the emulator's own installer, arguments at launch, or (only adding, never replacing) a copy.
def need(file, short, req, why, *alts):
    """A file a console's emulator wants: shown on its page and in the README. alts: ways to recognise it (any one)."""
    return {"file": file, "short": short, "req": req, "why": why, "alts": alts}


def crc(*values, **more):
    return {"crc": values, **more}


SHAD_MODULES = ("libSceNgs2 libSceUlt libSceAvPlayer libSceAvPlayerStreaming libSceRtc libSceJpegDec libSceJpegEnc libScePngDec libScePngEnc "
                "libSceJson libSceJson2 libSceCesCs libSceAt9Enc libSceAudiodec libSceAudiodecCpu libSceAudiodecCpuDdp libSceAudiodecCpuM4aac "
                "libSceAudiodecCpuDtsHdLbr libSceAudiodecCpuHevag libSceFont libSceFontFt libSceFreeTypeOt libSceFreeTypeOl libSceFreeTypeOptOl "
                "libSceBeisobmf libSceBemp2sys libSceVideoNativeExtEssential libSceRudp libSceWkFontConfig libScePsmKitSystem libSceDepth "
                "libScePadTracker libSceMoveTracker libSceSystemGesture libSceXml").split()
SNES_CHIPS = ["dsp1.rom", "dsp1b.rom", "dsp2.rom", "dsp3.rom", "dsp4.rom", "dsp?.program.rom", "dsp?.data.rom", "st010.rom", "st011.rom",
              "st01?.program.rom", "st01?.data.rom", "st018.rom", "bs-x.bin", "sufamiturbo.sfc", "sgb1.sfc", "sgb2.sfc", "sgb_boot.bin", "sgb2_boot.bin"]
FDS = need(N("disksys.rom (or FdsBios.bin, 8 KB)"), "disksys.rom", False, N("The Famicom Disk System BIOS, for .fds games."), {"names": ["disksys.rom", "fdsbios.bin"], "sizes": (8192,)})
SWITCH = [
    need("prod.keys", "prod.keys", True, N("The console’s keys. Without them games can’t be read."), {"names": ["prod.keys"]}),
    need("title.keys", "", False, N("Keys for some games and add-ons."), {"names": ["title.keys"]}),
    need("key_retail.bin", "", False, N("Only for amiibo."), {"names": ["key_retail.bin"]}),
    need(N("Firmware: the .nca files, loose, in a subfolder or as one .zip"), N("Firmware"), True, N("System fonts and menus. Many games won’t start without it."),
         {"names": ["*.nca"], "deep": True}, {"names": ["*.zip"], "zipnca": True}),
]
FLYCAST_BIOS = {"NAOMI": "naomi", "NAOMI 2": "naomi2", "Atomiswave": "awbios"}
BIOS_NEEDS = {
    "PS1": [need(N("PS1 BIOS (any name, 512 KB, for example scph1001.bin)"), "BIOS", True,
                 N("Games won’t start without it. One for each region (USA, Japan, Europe) works best."), {"sizes": (524288, 4194304, 4089584)})],
    "PS2": [need(N("PS2 BIOS (any name, about 4 MB)"), "BIOS", True, N("PCSX2 can’t start any game without it."), {"range": (4 << 20, 8 << 20)})],
    "PS3": [need(N("PS3UPDAT.PUP (the PS3 system update)"), "PS3UPDAT.PUP", True, N("The PS3 system software. It is installed into RPCS3 once; no game starts without it."),
                 {"names": ["ps3updat.pup"]}),
            need(N("Licence files (*.rap)"), "", False, N("Only for some downloaded games."), {"names": ["*.rap"]})],
    "PS4": [need(N("System modules (*.sprx, for example libSceNgs2.sprx)"), "", False, N("Some games need them for sound, video or text."),
                 {"names": [m.lower() + ".sprx" for m in SHAD_MODULES]}),
            need(N("System fonts, in fonts\\font and fonts\\font2"), "", False, N("Some games need them for text."), {"dirs": ["fonts/font", "fonts/font2"]})],
    "PS Vita": [need(N("Firmware update and font package (.PUP files, for example PSVUPDAT.PUP)"), N("Firmware"), True,
                     N("Most games won’t start without the firmware; the font package fixes missing text. They are installed into Vita3K once."),
                     {"names": ["*.pup"], "magic": b"SCEUF"})],
    "Switch": SWITCH,
    "Wii U": [need("keys.txt", "", False, N("Only for WUD/WUX disc images."), {"names": ["keys.txt"]}),
              need(N("otp.bin (1 KB)"), "", False, N("Only for online play."), {"names": ["otp.bin"], "sizes": (1024,)}),
              need(N("seeprom.bin (512 bytes)"), "", False, N("Only for online play."), {"names": ["seeprom.bin"], "sizes": (512,)})],
    "GameCube": [need(N("IPL.bin, in a USA, EUR or JAP folder here for its region"), "", False, N("Only for the GameCube boot animation and menu."), {"names": ["ipl.bin"], "deep": True}),
                 need(N("dsp_rom.bin (8 KB)"), "", False, N("Only for the most accurate sound setting."), {"names": ["dsp_rom.bin"], "sizes": (8192,)}),
                 need(N("dsp_coef.bin (4 KB)"), "", False, N("Goes with dsp_rom.bin."), {"names": ["dsp_coef.bin"], "sizes": (4096,)}),
                 need(N("gba_bios.bin (16 KB)"), "", False, N("Only for linking a Game Boy Advance."), {"names": ["gba_bios.bin"], "sizes": (16384,)})],
    "3DS": [need("otp.bin, SecureInfo_A, LocalFriendCodeSeed_B, movable.sed", "", False, N("Only for the HOME Menu and system features."),
                 {"names": ["otp.bin", "secureinfo_a", "localfriendcodeseed_b", "movable.sed"]}),
            need("seeddb.bin", "", False, N("Only for a few newer games."), {"names": ["seeddb.bin"]}),
            need("shared_font.bin, keys.txt", "", False, N("The system font, and extra keys."), {"names": ["shared_font.bin", "keys.txt"]})],
    "DS": [need(N("bios9.bin (4 KB)"), "", False, N("Only for the real DS menu or better accuracy, with the next two."), {"names": ["bios9.bin"], "sizes": (4096,)}),
           need(N("bios7.bin (16 KB)"), "", False, N("Goes with bios9.bin."), {"names": ["bios7.bin"], "sizes": (16384,)}),
           need(N("firmware.bin (256 KB)"), "", False, N("Goes with bios9.bin."), {"names": ["firmware.bin"], "sizes": (262144, 524288)}),
           need("dsi_bios9.bin", "", False, N("DSi mode only, with the next three."), {"names": ["dsi_bios9.bin"], "sizes": (65536,)}),
           need("dsi_bios7.bin", "", False, N("DSi mode only."), {"names": ["dsi_bios7.bin"], "sizes": (65536,)}),
           need("dsi_firmware.bin", "", False, N("DSi mode only."), {"names": ["dsi_firmware.bin"], "sizes": (131072,)}),
           need("dsi_nand.bin", "", False, N("DSi mode only."), {"names": ["dsi_nand.bin"]})],
    "GBA": [need(N("gba_bios.bin (16 KB)"), "", False, N("Only for the real boot screen; a few games run better with it."), {"names": ["gba_bios.bin"], "sizes": (16384,)})],
    "GBC": [need("gbc_bios.bin", "", False, N("Only for the real boot animation."), {"names": ["gbc_bios.bin"], "sizes": (2304,)})],
    "Game Boy": [need("gb_bios.bin", "", False, N("Only for the real boot screen."), {"names": ["gb_bios.bin"], "sizes": (256,)}),
                 need("sgb_bios.bin", "", False, N("Only for Super Game Boy mode."), {"names": ["sgb_bios.bin"], "sizes": (256,)})],
    "SNES": [need(N("Chip files such as dsp1b.rom, st010.rom, st018.rom"), "", False, N("Only for the few games with those chips, like Super Mario Kart and Pilotwings."),
                  {"names": SNES_CHIPS})],
    "NES": [FDS],
    "FDS": [{**FDS, "short": "disksys.rom", "req": True, "why": N("The Famicom Disk System BIOS. No disk game starts without it.")}],
    "Xbox": [need(N("MCPX boot ROM (512 bytes, often mcpx_1.0.bin)"), N("Boot ROM"), True, N("The console’s boot ROM."), {"names": ["*.bin"], "sizes": (512,)}),
             need(N("Flash BIOS (.bin, 256 KB or 1 MB)"), "BIOS", True, N("The Xbox BIOS."), {"names": ["*.bin"], "sizes": (262144, 524288, 1048576)}),
             need(N("Hard disk image (.qcow2)"), N("Hard disk"), True, N("The Xbox hard disk."), {"names": ["*.qcow2"], "magic": b"QFI\xfb"}),
             need(N("eeprom.bin (256 bytes)"), "", False, N("Made by xemu if it’s missing."), {"names": ["*.bin"], "sizes": (256,)})],
    "Sega CD": [need(N("Sega CD BIOS for your games’ region (any name, for example bios_CD_U.bin)"), "BIOS", True, N("No CD game starts without it."),
                     {"sha256": ("fb477cdbf94c84424c2feca4fe40656d85393fe7b7b401911b45ad2eb991258c", "7133fc2dd2fe5b7d0acd53a5f10f3d00b5d31270239ad20d74ef32393e24af88",
                                 "fe608a2a07676a23ab5fd5eee2f53c9e2526d69a28aa16ccd85c0ec42e6933cb")})],
    "Master System": [need(N("Master System BIOS"), "", False, N("Only adds the boot screen."),
                           {"sha256": ("477617917a12a30f9f43844909dc2de6e6a617430f5c9a36306c86414a670d50", "67846e26764bd862f19179294347f7353a4166b62ac4198a5ec32933b7da486e")})],
    "Game Gear": [need(N("Game Gear BIOS"), "", False, N("Only adds the boot screen."), {"sha256": ("8c8a21335038285cfa03dc076100c1f0bfadf3e4ff70796f11f3dfaaab60eee2",)})],
    "64DD": [need(N("64DD IPL, Japan (any name)"), "IPL", True, N("No 64DD disk starts without it."), {"sha256": ("806400ec0df94b0755de6c5b8249d6b6a9866124c5ddbdac198bde22499bfb8b",)}),
             need(N("64DD IPL, US or development"), "", False, N("Only for disks made for those."),
                  {"sha256": ("e9fec87a45fba02399e88064b9e2f8cf0f2106e351c58279a87f05da5bc984ad", "9c2962a8b994a29e4cd04b3a6e4ed730a751414655ab6a9799ebf5fc08b79d44")})],
    "Saturn": [need(N("Saturn BIOS for your games’ region (any name)"), "BIOS", True, N("No game starts without it."), {"names": ["*"], "sizes": (524288,)})],  # every Saturn IPL is 512 KB
    "Dreamcast": [need("dc_boot.bin", "", False, N("Some games run better with it."), {"names": ["dc_boot.bin"]}),
                  need("dc_flash.bin", "", False, N("Goes with dc_boot.bin."), {"names": ["dc_flash.bin"]})],
    **{s: [need(f"{z}.zip", f"{z}.zip", True, N("The board’s BIOS. No game starts without it."), {"names": [z + ".zip", z + ".7z"]})] for s, z in FLYCAST_BIOS.items()},
    "PC Engine CD": [need(N("syscard3.pce (System Card 3.0, 256 KB)"), "syscard3.pce", True, N("Every CD game needs it."),
                          {"names": ["syscard3.pce", "[bios] super cd-rom system (japan) (v3.0).pce"], "sizes": (262144,)}),
                     need("gecard.pce", "", False, N("Only for the Games Express games."), {"names": ["gecard.pce", "[bios] games express cd card (japan).pce"], "sizes": (32768, 16384)})],
    "WonderSwan": [need("bootrom.ws, bootrom.wsc, bootrom_sc.wsc", "", False, N("Only for the boot screens, when they’re turned on in Mesen."),
                        {"names": ["bootrom.ws"], "sizes": (4096,)}, {"names": ["bootrom.wsc", "bootrom_sc.wsc"], "sizes": (8192,)})],
    "Atari 7800": [need(N("7800.u7 (4 KB), loose or in a7800.zip"), "7800.u7", True, N("The 7800 BIOS. MAME won’t start a game without it."),
                        crc("5d13730c"), {"names": ["a7800.zip", "a7800.7z"]}),
                   need("c300558-001b.u7 (16 KB)", "", False, N("Only for European (PAL) games."), crc("d5b61170"))],
    "Atari Lynx": [need(N("lynxboot.img (512 bytes)"), "lynxboot.img", True, N("The Lynx boot ROM. No game starts without it."), crc("e1ffecb6", "0d973c9d", sizes=(512,)))],
    "ColecoVision": [need(N("ColecoVision BIOS (any name, 8 KB)"), "BIOS", True, N("No game starts without it."), {"sha1": ("45bedc4cbdeac66c7df59e9e599195c778d86a92",)})],
    "MSX": [need(N("MSX system ROMs (any names)"), "", False, N("Only for disk, tape and BASIC software, or games that won’t run on the built-in C-BIOS."), {"names": ["*"], "range": (8192, 1 << 20)})],
    "Arcade": [need(N("BIOS sets, for example neogeo.zip"), "", False, N("Some games need their board’s BIOS set beside them or here."), {"names": ["*.zip", "*.7z"]})],
    "Neo Geo": [need("neogeo.zip", "neogeo.zip", True, N("The Neo Geo BIOS. No game starts without it."), {"names": ["neogeo.zip", "neogeo.7z"]})],
    "Neo Geo CD": [need(N("neocdz.zip (neocd.bin and 000-lo.lo)"), "neocdz.zip", True, N("The Neo Geo CDZ BIOS. No game starts without it."),
                        {"names": ["neocdz.zip", "neocdz.7z"]}, crc("df9de490", "5a86cff2"))],
    "PC-FX": [need(N("pcfx.rom (BIOS v1.00)"), "pcfx.rom", True, N("No game starts without it."), {"sha256": ("4b44ccf5d84cc83daa2e6a2bee00fdafa14eb58bdf5859e96d8861a891675417",)})],
    "3DO": [need(N("panafz10.bin (or panafz1.bin, panafz1j.bin, goldstar.bin, sanyotry.bin…)"), "BIOS", True, N("A 3DO system ROM. No game starts without one."),
                 {"names": ["panafz10.bin", "panafz1.bin", "panafz1j.bin", "panafz10-norsa.bin", "panafz10e-anvil.bin", "panafz10e-anvil-norsa.bin",
                            "panafz1j-norsa.bin", "goldstar.bin", "sanyotry.bin", "3do_arcade_saot.bin"]}),
            need(N("Kanji ROMs (panafz1-kanji.bin and similar)"), "", False, N("Only for some Japanese games."), {"names": ["*kanji.bin"]})],
    "CD-i": [need(N("cdimono1.zip (cdi200.rom or cdi220b.rom, plus the servo and slave ROMs)"), "cdimono1.zip", True, N("No disc starts without it."),
                  {"names": ["cdimono1.zip", "cdimono1.7z"]}, crc("40c4e6b9", "279683ca"))],
    "Atari 5200": [need(N("5200.rom (2 KB)"), "", False, N("The real 5200 OS. A free one is built in."), crc("4248d3e3", "c2ba2613"))],
    "Intellivision": [need(N("exec.bin (8 KB), loose or in intv.zip"), "exec.bin", True, N("No game starts without it."), crc("cbce86f7"), {"names": ["intv.zip", "intv.7z"]}),
                      need(N("grom.bin (2 KB)"), "grom.bin", True, N("No game starts without it."), crc("683a4158"), {"names": ["intv.zip", "intv.7z"]})],
    "Vectrex": [need(N("exec_rom.bin (8 KB), loose or in vectrex.zip"), "exec_rom.bin", True, N("No game starts without it."), crc("ba13fb57"), {"names": ["vectrex.zip", "vectrex.7z"]})],
    "Odyssey 2": [need(N("o2bios.rom (1 KB), loose or in videopac.zip"), "o2bios.rom", True, N("No game starts without it."), crc("8016a315"),
                       {"names": ["videopac.zip", "odyssey2.zip", "videopac.7z", "odyssey2.7z"]})],
    "Pokemon Mini": [need(N("bios.min (4 KB)"), "", False, N("The real BIOS. A free one is built in."), {"names": ["bios.min"]})],
    "N-Gage": [need(N("N-Gage firmware: a .rpkg with its .rom, or a .vpl"), N("Firmware"), True, N("EKA2L1 runs the phone’s own system, installed once."), {"names": ["*.rpkg", "*.vpl"]})],
    "Amiga": [need(N("Kickstart 1.3 (A500, often kick34005.A500)"), "Kickstart 1.3", True, N("Most older games need it."), crc("c4f0f55f")),
              need(N("Kickstart 3.1 (A1200, often kick40068.A1200)"), "Kickstart 3.1", True, N("WHDLoad games and A1200 games need it."), crc("1483a091")),
              need(N("Kickstart 2.05 (A600, often kick37350.A600)"), "Kickstart 2.05", True, N("WHDLoad games need it."), crc("43b0df7b")),
              need(N("Kickstart 1.2 or 3.1 (A4000)"), "", False, N("Only for a few games."), crc("a6ce1636", "d6bae334"))],
    "Atari ST": [need(N("TOS ROM image (.img, .rom or .tos)"), "", False, N("Some games run better on the real TOS. Hatari’s free EmuTOS is used otherwise."),
                      {"names": ["*.img", "*.rom", "*.tos"], "sizes": (196608, 262144)})],
    "Atari 8-bit": [need(N("ATARIXL.ROM (16 KB)"), "", False, N("The real XL/XE OS. A free one is built in."), {"sizes": (16384,)}),
                    need(N("ATARIOSB.ROM (10 KB)"), "", False, N("The real 400/800 OS."), {"sizes": (10240,)}),
                    need(N("ATARIBAS.ROM (8 KB)"), "", False, N("Atari BASIC."), {"sizes": (8192,)})],
    "DOS": [need(N("Roland MT-32 or CM-32L ROMs, Sound Canvas ROMs, .sf2 SoundFonts"), "", False, N("Only for the original music of games made for them."), {"names": ["*"], "deep": True})],
    "ScummVM": [need(N("MT-32 ROMs (MT32_CONTROL.ROM, MT32_PCM.ROM), .sf2 SoundFonts, engine data files"), "", False, N("Only for the original music, or the few engines that need extra files."),
                     {"names": ["*"]})],
}
# Steps in the emulator's own menus, shown on the system's page (for what can't be set up from here)
BIOS_STEPS = {
    "PS3": N("If it doesn’t install: in RPCS3 choose File › Install Firmware and pick PS3UPDAT.PUP in the BIOS folder."),
    "PS Vita": N("If it doesn’t install: in Vita3K choose File › Install Firmware and pick each .PUP file in the BIOS folder, the firmware first."),
    "Switch": N("Or in Eden: Tools › Install Decryption Keys, then Tools › Install Firmware."),
    "Wii": N("Wii games need nothing extra. For a Wii NAND backup (nand.bin and keys.bin), in Dolphin choose Tools › Manage NAND › Import BootMii NAND Backup."),
    "3DS": N("For the HOME Menu, run the Azahar Artic Setup Tool on your 3DS, then in Azahar choose File › Set Up System Files and enter the address it shows."),
    "N-Gage": N("In EKA2L1, open its device installer (Install device), pick the firmware files in the BIOS folder and finish. The N-Gage shows up as RH-29."),
    "Xbox": N("If it doesn’t work: in xemu choose Machine › Settings › System › Files and pick each file in the BIOS folder."),
}


class BiosLater(Exception):
    """The files can't be set up yet (the emulator is open, has never run...): said on the system's page."""


HASHES = {}  # (path, size, mtime) -> {"crc": ..., "sha1": ..., "sha256": ...}


def file_digest(path, kind, size, mtime):
    key = (path, size, mtime)
    if key not in HASHES:
        if size > 64 << 20:  # firmware updates and disk images are told apart by name and size alone
            HASHES[key] = {}
        else:
            import zlib
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError:  # held open by another program, or still being copied: unknown for now, and not remembered
                return ""
            HASHES[key] = {"crc": f"{zlib.crc32(data) & 0xffffffff:08x}", "sha1": hashlib.sha1(data).hexdigest(), "sha256": hashlib.sha256(data).hexdigest()}
    return HASHES[key].get(kind, "")


def bios_files(folder):
    """(path, name, size, mtime, in a subfolder) for everything in a BIOS folder but its README."""
    out = []
    for dirpath, dirs, names in os.walk(folder):
        if dirpath.count(os.sep) - folder.count(os.sep) >= 3:
            dirs[:] = []
        for n in names:
            p = os.path.join(dirpath, n)
            if n.lower() in ("readme.txt", "thumbs.db", "desktop.ini", ".ds_store") or n.startswith(".") or not os.path.isfile(p):
                continue
            st = os.stat(p)
            out.append((p, n.lower(), st.st_size, st.st_mtime_ns, dirpath != folder))
    return out


def zip_has_nca(path):
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            return any(n.lower().endswith(".nca") for n in z.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def file_matches(alt, f):
    import fnmatch
    path, name, size, mtime, deep = f
    if deep and not alt.get("deep") and not alt.get("crc"):  # set folders (a7800\7800.u7) are searched by checksum
        return False
    if "names" in alt and not any(fnmatch.fnmatch(name, p) for p in alt["names"]):
        return False
    if "sizes" in alt and size not in alt["sizes"]:
        return False
    if "range" in alt and not alt["range"][0] <= size <= alt["range"][1]:
        return False
    try:  # one that can't be read (still being copied, held open by another program) counts as not there yet
        if "magic" in alt:
            with open(path, "rb") as fh:
                if fh.read(len(alt["magic"])) != alt["magic"]:
                    return False
        if alt.get("zipnca") and not zip_has_nca(path):
            return False
        return all(file_digest(path, k, size, mtime) in alt[k] for k in ("crc", "sha1", "sha256") if k in alt)
    except OSError:
        return False


BIOS_UNPACKED = {}  # zip path -> (size, modified) once unpacked this run; a note beside it keeps that across runs


def unpack_bios_zips(folder):
    """A BIOS often comes zipped (ps2-bios.zip): each zip in the BIOS folder is unpacked into it, once, so its files count
    and get set up. Flattened (only file names, so nothing lands outside the folder), nothing already there replaced, at
    most 2 GB, the zip kept. Returns how many files came out."""
    import zipfile
    out = 0
    try:
        zips = [os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(".zip")]
    except OSError:
        return 0
    for z in zips:
        try:
            st = os.stat(z)
        except OSError:
            continue
        mark, stamp = z + ".unpacked", (st.st_size, int(st.st_mtime))
        if BIOS_UNPACKED.get(z) == stamp or os.path.exists(mark):
            continue
        try:
            with zipfile.ZipFile(z) as zf:
                total = 0
                for info in zf.infolist():
                    name = os.path.basename(info.filename.replace("\\", "/"))
                    if info.is_dir() or not name or name.startswith(".") or name.lower().endswith(".zip"):
                        continue
                    total += info.file_size
                    dest = os.path.join(folder, name)
                    if total > 2 << 30 or os.path.exists(dest):
                        continue
                    with zf.open(info) as src, open(dest + ".part", "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    os.replace(dest + ".part", dest)
                    out += 1
            with open(mark, "w", encoding="utf-8") as f:
                f.write(f"Ultra Front End unpacked {os.path.basename(z)} into this folder. Delete this note to unpack it again.\n")
            BIOS_UNPACKED[z] = stamp
        except (OSError, zipfile.BadZipFile, RuntimeError):  # (a password-protected zip is a RuntimeError)
            BIOS_UNPACKED[z] = stamp
    return out


def bios_found(system, folder):
    """For each of the system's needs, the files in its BIOS folder that are it."""
    needs = BIOS_NEEDS.get(system, [])
    if needs and folder and os.path.isdir(folder):
        unpack_bios_zips(folder)
    try:
        files = bios_files(folder) if folder and os.path.isdir(folder) else []
    except OSError:
        files = []
    out = []
    for n in needs:
        hits = []
        for alt in n["alts"]:
            if "dirs" in alt:
                ok = all(os.path.isdir(os.path.join(folder, d)) and os.listdir(os.path.join(folder, d)) for d in alt["dirs"]) if files else False
                hits += [os.path.join(folder, d) for d in alt["dirs"]] if ok else []
            else:
                hits += [f[0] for f in files if f[0] not in hits and file_matches(alt, f)]
        out.append(hits)
    return out


def bios_state(system, folder):
    needs = BIOS_NEEDS.get(system, [])
    found = bios_found(system, folder) if needs else []
    missing = [n for n, f in zip(needs, found) if n["req"] and not f]
    label = (T("{file} missing", file=Tv(missing[0]['short'])) if missing else "BIOS ✓" if any(found) else T("Nothing needed")) if needs else T("Nothing needed")
    return {"label": label, "ok": not missing, "folder": bool(needs), "needs": [{"file": Tv(n["file"]), "req": n["req"], "why": Tv(n["why"]), "found": bool(f)}
                                                                              for n, f in zip(needs, found)]}


def bios_readme(system):
    needs = BIOS_NEEDS[system]
    emu = emulator_for(system) or "its emulator"
    lines = [f"{system} BIOS files", "", f"Put these files in this folder. Ultra Front End sets them up for {emu} for you",
             "(it may ask you to close the emulator first).", ""]
    for title, req in (("Needed:", True), ("Optional:", False)):
        items = [n for n in needs if n["req"] == req]
        if items:
            lines += [title] + [f"- {n['file']}: {n['why']}" for n in items] + [""]
    return "\r\n".join(lines)


def system_folder(root, system, create=False):
    """The ROMs subfolder that holds this system's games (whatever it's called), made when asked and missing."""
    try:
        for d in sorted(os.listdir(root)):
            if os.path.isdir(os.path.join(root, d)) and detect_system(os.path.join(root, d))["system"] == system:
                return os.path.join(root, d)
    except OSError:
        return None
    if create:
        os.makedirs(os.path.join(root, system), exist_ok=True)
        return os.path.join(root, system)
    return None


def bios_dir(cfg, system, create=False):
    root = cfg.get("romRoot")
    sub = root and os.path.isdir(root) and system_folder(root, system, create)
    return os.path.join(sub, "BIOS") if sub else None


def ensure_folders(system, cfg=None):
    """A chosen system's ROMs folder, and its BIOS folder with a README when its emulator can use any. True if one was made."""
    cfg = cfg or config()
    root = cfg.get("romRoot")
    if not root or not os.path.isdir(root) or system not in SYSTEM_GROUP:
        return False
    made = not system_folder(root, system)
    try:  # (a file named BIOS, or a folder named README.txt, is left alone; the other systems still get theirs)
        folder = bios_dir(cfg, system, create=True)
        if system in BIOS_NEEDS:
            for sub in {"PS4": ["fonts/font", "fonts/font2"], "GameCube": ["USA", "EUR", "JAP"]}.get(system, [""]):
                os.makedirs(os.path.join(folder, sub), exist_ok=True)
            readme, text = os.path.join(folder, "README.txt"), bios_readme(system)
            old = None
            if os.path.isfile(readme):
                with open(readme, encoding="utf-8", errors="replace", newline="") as f:  # newline="": the CRLFs as written
                    old = f.read()
            if old != text and (old is None or old.startswith(f"{system} BIOS files")):  # never over a README of the user's own
                with open(readme, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
    except OSError:
        log_error()
    return made


# --- changing an emulator's files: only while it's closed, backed up once, nothing replaced
def real_dir(exe):
    return os.path.dirname(os.path.realpath(exe))  # through WinGet's links to the real folder


def documents():
    """The Documents folder, wherever Windows keeps it (OneDrive can move it)."""
    try:
        import ctypes
        import uuid
        g = uuid.UUID("FDD39AD0-238F-46AF-ADB4-6C85480369C7").bytes_le
        path = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.c_char_p(g), 0, None, ctypes.byref(path)) == 0:
            value = path.value
            ctypes.windll.ole32.CoTaskMemFree(path)
            return value
    except (OSError, AttributeError, ValueError):
        pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def appdata(local=False):
    return os.environ.get("LOCALAPPDATA" if local else "APPDATA") or os.path.expanduser("~")


def reg_value(key, name):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except (OSError, ImportError):
        return None


def emu_running(exe):
    return bool(folder_processes(real_dir(exe)))


def backup_once(path):
    if os.path.isfile(path) and not os.path.exists(path + ".bak"):
        shutil.copy2(path, path + ".bak")


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(path + ".part", path)


def edit_text(path, change, create=False):
    """Change a settings file through change(lines) -> lines, keeping its line endings. True if it changed."""
    if not os.path.isfile(path) and not create:
        return False
    raw = ""
    if os.path.isfile(path):
        if not os.access(path, os.W_OK):
            raise ValueError(T("{name} is read-only", name=os.path.basename(path)))
        with open(path, "rb") as f:
            if f.read(2) in (b"\xff\xfe", b"\xfe\xff"):
                raise ValueError(T("{name} isn't a UTF-8 text file", name=os.path.basename(path)))
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            raw = f.read()
    bom = "\ufeff" if raw.startswith("\ufeff") else ""
    nl = "\r\n" if "\r\n" in raw else "\n"
    new = bom + nl.join(change(raw[len(bom):].splitlines())) + nl
    if new == raw:
        return False
    backup_once(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path + ".part", "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(new)
        os.replace(path + ".part", path)
    except OSError:
        try:
            os.remove(path + ".part")
        except OSError:
            pass
        raise
    return True


def set_keys(lines, section, values):
    """INI or TOML: set key = value under [section], keeping every other line (and each line's own spacing)."""
    lines = list(lines)
    head = next((i for i, l in enumerate(lines) if re.fullmatch(r"\[\s*" + re.escape(section) + r"\s*\]", l.strip())), None)  # [ BIOS ] too
    spaced = not any(re.match(r"[^=\s]+=", l) for l in lines) or any(" = " in l for l in lines)
    if head is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ([""] if lines else []) + [f"[{section}]"] + [f"{k} = {v}" if spaced else f"{k}={v}" for k, v in values.items()]
        return lines
    end = next((i for i in range(head + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    for k, v in values.items():
        at = next((i for i in range(head + 1, end) if "=" in lines[i] and lines[i].split("=", 1)[0].strip() == k), None)
        if at is not None:
            lines[at] = f"{k} = {v}" if " = " in lines[at] else f"{k}={v}"
        else:
            last = max([i for i in range(head, end) if lines[i].strip()])
            lines.insert(last + 1, f"{k} = {v}" if spaced else f"{k}={v}")
            end += 1
    return lines


def get_key(path, section, key):
    try:
        lines = read(path).splitlines()
    except OSError:
        return None
    inside = False
    for l in lines:
        if l.strip().startswith("["):
            inside = l.strip() == f"[{section}]"
        elif inside and "=" in l and l.split("=", 1)[0].strip() == key:
            return l.split("=", 1)[1].strip()
    return None


def toml_str(s):
    return f"'{s}'" if "'" not in s and "\n" not in s else json.dumps(s)


def add_file(src, dest):
    """Copy only into an empty place: "added", "same" (already there) or "kept" (a different file has that name)."""
    if os.path.exists(dest):
        return "same" if os.path.getsize(dest) == os.path.getsize(src) and file_sha256(dest) == file_sha256(src) else "kept"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copy2(src, dest + ".part")
    os.replace(dest + ".part", dest)
    return "added"


def copied(results, where):
    n, kept = results.count("added"), results.count("kept")
    say = Tn(n, "Copied {n} file into {where}", "Copied {n} files into {where}", where=where) if n else T("Set up in {where}", where=where) if results.count("same") else T("Nothing to copy into {where}", where=where)
    return say + (". " + (T("{n} left as they were: a different file with that name is already there", n=kept) if kept > 1
                          else T("{n} left as it was: a different file with that name is already there", n=kept)) if kept else "")


def add_files(paths, folder, name=None):
    return [add_file(p, os.path.join(folder, name or os.path.basename(p))) for p in paths]


def flat(found):
    return [p for hits in found for p in hits if os.path.isfile(p)]


def ran(cmd, cwd):
    """Run an emulator's own command-line installer and wait for it."""
    try:
        subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=900, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        pass


def stamp(path):
    st = os.stat(path)
    return f"{st.st_size}:{st.st_mtime_ns}"


# --- what each emulator does with them: (exe, BIOS folder, files found per need) -> what happened
def apply_duckstation(exe, bios, found):
    d = real_dir(exe)
    root = (d if any(os.path.isfile(os.path.join(d, n)) for n in ("portable.txt", "settings.ini")) else
            os.path.join(documents(), "DuckStation") if os.path.isdir(os.path.join(documents(), "DuckStation")) else os.path.join(appdata(True), "DuckStation"))
    ini = os.path.join(root, "settings.ini")
    if os.path.isfile(ini):  # a named BIOS that isn't in the new folder would fail to load, so they go back to "choose from the folder"
        edit_text(ini, lambda l: set_keys(l, "BIOS", {"SearchDirectory": bios, "PathNTSCU": "", "PathNTSCJ": "", "PathPAL": ""}))
        return T("DuckStation looks for the BIOS in this folder")
    return copied(add_files(found[0], os.path.join(root, "bios")), T("DuckStation’s BIOS folder"))  # never run: it makes settings.ini itself


def apply_pcsx2(exe, bios, found):
    d = real_dir(exe)
    portable = next((os.path.join(d, n) for n in ("portable.ini", "portable.txt") if os.path.isfile(os.path.join(d, n))), None)
    root = os.path.join(d, read(portable).strip() if portable and portable.endswith(".txt") else "") if portable else os.path.join(documents(), "PCSX2")
    ini = os.path.join(root, "inis", "PCSX2.ini")
    names = [os.path.basename(p) for p in found[0]]
    if get_key(ini, "Folders", "Bios") is not None:  # only an INI PCSX2 wrote itself: a partial one makes it reset everything
        edit_text(ini, lambda l: set_keys(l, "Folders", {"Bios": bios}))
        if get_key(ini, "Filenames", "BIOS") not in names:
            edit_text(ini, lambda l: set_keys(l, "Filenames", {"BIOS": names[0]}))
        return T("PCSX2 looks for the BIOS in this folder")
    extra = [os.path.join(bios, n) for n in os.listdir(bios) if n.lower().endswith((".rom1", ".rom2"))]
    return copied(add_files(found[0] + extra, os.path.join(root, "bios")), T("PCSX2’s BIOS folder"))


def rpcs3_paths(d):
    vfs, out = os.path.join(d, "config", "vfs.yml"), {}
    try:
        for l in read(vfs).splitlines():
            m = re.match(r'\s*"?([^":]+)"?\s*:\s*"?(.*?)"?\s*$', l)
            if m:
                out[m.group(1)] = m.group(2)
    except OSError:
        pass
    base = out.get("$(EmulatorDir)") or d + os.sep
    return [os.path.normpath((out.get(k) or default).replace("$(EmulatorDir)", base)) for k, default in
            (("/dev_flash/", "$(EmulatorDir)dev_flash/"), ("/dev_hdd0/", "$(EmulatorDir)dev_hdd0/"))]


def apply_rpcs3(exe, bios, found):
    d = real_dir(exe)
    flash, hdd = rpcs3_paths(d)
    version, say = os.path.join(flash, "vsh", "etc", "version.txt"), []
    if found[0] and not os.path.isfile(version):
        pup, state = found[0][0], load("bios-state.json", {})
        if state.get("rpcs3:" + pup) != stamp(pup):  # tried once per file: a failed install isn't retried on every scan
            ran([exe, "--headless", "--installfw", pup], d)  # not --no-gui: that refuses to install
            store("bios-state.json", {**state, "rpcs3:" + pup: stamp(pup)})
        if not os.path.isfile(version):
            raise BiosLater(T("RPCS3 couldn’t install PS3UPDAT.PUP.") + " " + Tv(BIOS_STEPS["PS3"]))
    if os.path.isfile(version):
        say.append(T("RPCS3 has the PS3 system software"))
    if found[1]:
        say.append(copied(add_files(found[1], os.path.join(hdd, "home", "00000001", "exdata")), T("RPCS3’s licence folder")))
    return ". ".join(say)


def full(folder):
    return os.path.isdir(folder) and bool(os.listdir(folder))


def apply_vita3k(exe, bios, found):
    d = real_dir(exe)
    portable = os.path.isdir(os.path.join(d, "portable"))
    conf = os.path.join(d, "portable", "config.yml") if portable else os.path.join(d, "config.yml")
    pref = ""
    try:
        pref = next((m.group(1).strip().strip("'\"") for m in (re.match(r"pref-path\s*:\s*(.*)$", l) for l in read(conf).splitlines()) if m), "")
    except OSError:
        pass
    fs = os.path.join(d, "portable", "fs") if portable else pref or os.path.join(appdata(), "Vita3K", "Vita3K")
    pups = sorted(found[0], key=os.path.getsize, reverse=True)  # the firmware (biggest) first, then the font package
    if full(os.path.join(fs, "vs0")):
        # the firmware's in: only a font package left to add (one PUP on its own may be just that)
        pups = (pups[1:] if len(pups) > 1 else pups) if not full(os.path.join(fs, "sa0")) else []
    state = load("bios-state.json", {})
    todo = [p for p in pups if state.get("vita3k:" + p) != stamp(p)]
    if todo and not os.path.isfile(conf):
        ran([exe, "--version"], d)  # writes its config first, or the firmware would land in the wrong folder
    for p in todo:
        ran([exe, "--firmware", p], d)
        state["vita3k:" + p] = stamp(p)
    if todo:
        store("bios-state.json", state)
    if not full(os.path.join(fs, "vs0")):
        raise BiosLater(T("Vita3K couldn’t install the firmware.") + " " + Tv(BIOS_STEPS["PS Vita"]))
    return T("Vita3K has the PS Vita firmware") if full(os.path.join(fs, "sa0")) else T("Vita3K has the PS Vita firmware (no font package yet)")


def apply_shadps4(exe, bios, found):
    d = real_dir(exe)
    user = os.path.join(d, "user") if os.path.isdir(os.path.join(d, "user")) else os.path.join(appdata(), "shadPS4")
    conf = os.path.join(user, "config.json")
    if os.path.isfile(conf):
        def change(lines):
            data = json.loads("\n".join(lines))
            general = data.setdefault("General", {}) if isinstance(data, dict) else None
            if not isinstance(general, dict):
                raise ValueError(T("shadPS4’s config.json isn’t what was expected"))
            if found[0]:
                general["sys_modules_dir"] = bios
            if found[1]:
                general["font_dir"] = os.path.join(bios, "fonts")
            return json.dumps(data, indent=4, ensure_ascii=False).splitlines()
        edit_text(conf, change)
        return T("shadPS4 loads them from this folder")
    say = [copied(add_files(found[0], os.path.join(user, "sys_modules")), T("shadPS4’s module folder"))] if found[0] else []
    for sub in (["fonts/font", "fonts/font2"] if found[1] else []):
        src = os.path.join(bios, sub)
        add_files([os.path.join(src, n) for n in os.listdir(src) if os.path.isfile(os.path.join(src, n))], os.path.join(user, *sub.split("/")))
    return ". ".join(say) or T("Copied the fonts into shadPS4")


def apply_eden(exe, bios, found):
    import zipfile
    d = real_dir(exe)
    root = os.path.join(d, "user") if os.path.isdir(os.path.join(d, "user")) else os.path.join(appdata(), "eden")
    nand = (get_key(os.path.join(root, "config", "qt-config.ini"), "Data%20Storage", "nand_directory") or "").strip('"')
    reg = os.path.join(os.path.normpath(nand) if nand and not nand.startswith("@") else os.path.join(root, "nand"), "system", "Contents", "registered")
    say = [copied(add_files(found[0] + found[1] + found[2], os.path.join(root, "keys")), T("Eden’s keys folder"))] if found[0] + found[1] + found[2] else []
    if os.path.isdir(reg) and any(n.lower().endswith(".nca") for n in os.listdir(reg)):
        say.append(T("Eden already has firmware, so it was left as it is"))  # replacing it would mean emptying that folder first
    elif found[3]:
        n = 0
        for p in found[3]:
            if p.lower().endswith(".nca"):
                n += add_file(p, os.path.join(reg, os.path.basename(p))) == "added"
                continue
            with zipfile.ZipFile(p) as z:
                for m in z.infolist():
                    name = os.path.basename(m.filename)
                    if name.lower().endswith(".nca") and not os.path.exists(os.path.join(reg, name)):
                        os.makedirs(reg, exist_ok=True)
                        with z.open(m) as src, open(os.path.join(reg, name), "wb") as out:
                            shutil.copyfileobj(src, out)
                        n += 1
        say.append(T("Installed the firmware into Eden ({n} files)", n=n))
    return ". ".join(say)


def apply_cemu(exe, bios, found):
    d = real_dir(exe)
    user = (os.path.join(d, "portable") if os.path.isdir(os.path.join(d, "portable")) else d if os.path.isfile(os.path.join(d, "settings.xml"))
            else os.path.join(appdata(), "Cemu"))
    results = add_files(found[1] + found[2], user)
    for src in found[0]:  # keys.txt: the user's own lines stay, new disc keys are added under them
        dest = os.path.join(user, "keys.txt")
        if not os.path.exists(dest):
            results.append(add_file(src, dest))
            continue
        have = set(re.findall(r"\b[0-9a-f]{32}\b", read(dest).lower()))
        new = [l for l in read(src).splitlines() if re.fullmatch(r"\s*[0-9a-fA-F]{32}\s*(#.*)?", l) and l.split("#")[0].strip().lower() not in have]
        if new and edit_text(dest, lambda lines: lines + new):
            results.append("added")
    return copied(results, T("Cemu’s folder"))


def dolphin_user(exe):
    d = real_dir(exe)
    if reg_value(r"Software\Dolphin Emulator", "LocalUserConfig") or os.path.isfile(os.path.join(d, "portable.txt")):
        return os.path.join(d, "User")
    custom = reg_value(r"Software\Dolphin Emulator", "UserConfigPath")
    if custom:
        return custom
    docs = os.path.join(documents(), "Dolphin Emulator")
    return docs if os.path.isdir(docs) else os.path.join(appdata(), "Dolphin Emulator")


def apply_dolphin(exe, bios, found):
    user, results, say = dolphin_user(exe), [], []
    for p in found[0]:
        region = os.path.basename(os.path.dirname(p)).upper()
        if region in ("USA", "EUR", "JAP"):
            results.append(add_file(p, os.path.join(user, "GC", region, "IPL.bin")))
        else:
            say.append(T("Put IPL.bin in the USA, EUR or JAP folder for its region"))
    results += add_files(found[1] + found[2], os.path.join(user, "GC"))
    ini = os.path.join(user, "Config", "Dolphin.ini")
    if found[3] and os.path.isfile(ini):
        edit_text(ini, lambda l: set_keys(l, "GBA", {"BIOS": found[3][0]}))
        say.append(T("Dolphin uses gba_bios.bin from this folder"))
    return ". ".join(([copied(results, T("Dolphin’s GC folder"))] if results else []) + say)


AZAHAR_PLACES = {"otp.bin": "sysdata", "seeddb.bin": "sysdata", "shared_font.bin": "sysdata", "keys.txt": "sysdata", "secureinfo_a": "nand/rw/sys",
                 "localfriendcodeseed_b": "nand/rw/sys", "movable.sed": "nand/private"}


def apply_azahar(exe, bios, found):
    d = real_dir(exe)
    user = os.path.join(d, "user") if os.path.isdir(os.path.join(d, "user")) else os.path.join(appdata(), "Azahar")
    try:
        custom = bool(re.search(r"use_custom_storage\s*=\s*true", read(os.path.join(user, "config", "qt-config.ini"))))
    except OSError:
        custom = False
    results = [add_file(p, os.path.join(user, *AZAHAR_PLACES[os.path.basename(p).lower()].split("/"), os.path.basename(p))) for p in flat(found)
               if not (custom and AZAHAR_PLACES[os.path.basename(p).lower()].startswith("nand"))]  # a NAND moved elsewhere is set up in Azahar
    return copied(results, T("Azahar’s folders")) + (". " + T("Azahar keeps its NAND elsewhere: set those up with File › Set Up System Files") if custom else "")


def apply_melonds(exe, bios, found):
    d = real_dir(exe)
    conf = os.path.join(d, "portable", "melonDS.toml") if os.path.isdir(os.path.join(d, "portable")) else os.path.join(d, "melonDS.toml")
    if not os.path.isfile(conf):
        raise BiosLater(T("Open melonDS once and close it, then the frontend points it at these files"))
    say = []
    if found[0] and found[1] and found[2]:  # all three, or melonDS couldn't start a game with its own ones switched off
        edit_text(conf, lambda l: set_keys(set_keys(l, "Emu", {"ExternalBIOSEnable": "true"}), "DS",
                                           {"BIOS9Path": toml_str(found[0][0]), "BIOS7Path": toml_str(found[1][0]), "FirmwarePath": toml_str(found[2][0])}))
        say.append(T("melonDS uses the DS BIOS from this folder"))
    if all(found[3:7]):
        edit_text(conf, lambda l: set_keys(l, "DSi", {"BIOS9Path": toml_str(found[3][0]), "BIOS7Path": toml_str(found[4][0]),
                                                     "FirmwarePath": toml_str(found[5][0]), "NANDPath": toml_str(found[6][0])}))
        say.append(T("DSi mode uses the DSi files"))
    return ". ".join(say) or T("melonDS needs bios9.bin, bios7.bin and firmware.bin together. Until then it uses its own")


MGBA_KEYS = {"GBA": ["gba.bios"], "GBC": ["gbc.bios"], "Game Boy": ["gb.bios", "sgb.bios"]}


def mgba_apply(system):
    def apply(exe, bios, found):
        d = real_dir(exe)
        conf = os.path.join(d, "config.ini") if os.path.isfile(os.path.join(d, "portable.ini")) else os.path.join(appdata(), "mGBA", "config.ini")
        values = {k: f[0] for k, f in zip(MGBA_KEYS[system], found) if f}
        edit_text(conf, lambda l: set_keys(l, "ports.qt", {**values, "useBios": "1"}), create=True)
        return T("mGBA uses the BIOS from this folder")
    return apply


def mesen_home(exe):
    d, docs = real_dir(exe), documents()
    return next((h for h in (d, os.path.join(docs, "MesenCE"), os.path.join(docs, "Mesen2")) if os.path.isfile(os.path.join(h, "settings.json"))), None)


def apply_mesen(exe, bios, found):
    home = mesen_home(exe)  # its first-time setup decides where it keeps its files
    if not home:
        raise BiosLater(T("Open Mesen once and finish its first-time setup, then the frontend copies these files into it"))
    return copied(add_files(flat(found), os.path.join(home, "Firmware")), T("Mesen’s Firmware folder"))


def apply_xemu(exe, bios, found):
    d = real_dir(exe)
    conf = os.path.join(d, "xemu.toml") if os.path.isfile(os.path.join(d, "xemu.toml")) else os.path.join(appdata(), "xemu", "xemu", "xemu.toml")
    if os.path.isfile(conf) and re.search(r"^\s*files\s*(=|\.)", read(conf), re.M):  # written inline: no safe place to add the keys
        raise BiosLater(Tv(BIOS_STEPS["Xbox"]))
    keys = {k: toml_str(f[0]) for k, f in zip(("bootrom_path", "flashrom_path", "hdd_path", "eeprom_path"), found) if f}
    edit_text(conf, lambda l: set_keys(l, "sys.files", keys), create=True)
    if all(found[:3]):  # while the welcome screen shows, xemu doesn't load the BIOS
        edit_text(conf, lambda l: set_keys(l, "general", {"show_welcome": "false"}))
    return T("xemu uses the files in this folder")


def apply_ymir(exe, bios, found):
    d = real_dir(exe)
    conf = os.path.join(d, "Ymir.toml")
    if os.path.isfile(conf) and "[General.PathOverrides]" in read(conf).splitlines():
        edit_text(conf, lambda l: set_keys(l, "General.PathOverrides", {"IPLROMImages": toml_str(bios)}))
        return T("Ymir looks for the BIOS in this folder")
    return copied(add_files(found[0], os.path.join(d, "roms", "ipl")), T("Ymir’s BIOS folder"))


# MAME looks for a system's ROMs in a folder named after it: loose files found by checksum go into one here
MAME_SETS = {"5d13730c": ("a7800", "7800.u7"), "d5b61170": ("a7800p", "c300558-001b.u7"), "cbce86f7": ("intv", "exec.bin"),
             "683a4158": ("intv", "ro-3-9503-003.u21"), "ba13fb57": ("vectrex", "exec_rom.bin"), "8016a315": ("videopac", "o2bios.rom"),
             "df9de490": ("neocdz", "neocd.bin"), "5a86cff2": ("neocdz", "000-lo.lo"), "40c4e6b9": ("cdimono1", "cdi200.rom"),
             "279683ca": ("cdimono1", "cdi220b.rom"), "7a3af407": ("cdimono1", "zx405037p__cdi_servo_2.1__b43t__llek9215.mc68hc705c8a_withtestrom.7201"),
             "688cda63": ("cdimono1", "zx405042p__cdi_slave_2.0__b43t__zzmk9213.mc68hc705c8a_withtestrom.7206")}


def apply_mame(exe, bios, found):
    results = []
    for f in bios_files(bios):
        p, name, size, mtime, deep = f
        if not deep and not name.endswith((".zip", ".7z")) and size <= 1 << 20:
            hit = MAME_SETS.get(file_digest(p, "crc", size, mtime))
            if hit:
                results.append(add_file(p, os.path.join(bios, *hit)))
    return (copied(results, T("the BIOS folder, where MAME looks")) + ". " if results.count("added") else "") + T("MAME finds them here when a game starts")


def alias(name, emu):
    """Mednafen wants one exact file name in the folder: the file found is copied under it when it's called something else."""
    def apply(exe, bios, found):
        if not os.path.exists(os.path.join(bios, name)):
            add_file(found[0][0], os.path.join(bios, name))
        return T("{emu} reads {file} from this folder when a game starts", emu=emu, file=name)
    return apply


def apply_openmsx(exe, bios, found):
    return copied(add_files(flat(found), os.path.join(documents(), "openMSX", "share", "systemroms")), T("openMSX’s system ROM folder"))


def at_launch(emu):
    return lambda exe, bios, found: T("{emu} gets these files each time a game starts", emu=emu)


def apply_ngage(exe, bios, found):
    raise BiosLater(Tv(BIOS_STEPS["N-Gage"]))


BIOS_APPLY = {
    "PS1": apply_duckstation, "PS2": apply_pcsx2, "PS3": apply_rpcs3, "PS4": apply_shadps4, "PS Vita": apply_vita3k, "Switch": apply_eden,
    "Wii U": apply_cemu, "GameCube": apply_dolphin, "3DS": apply_azahar, "DS": apply_melonds, "Xbox": apply_xemu, "Saturn": apply_ymir,
    **{s: mgba_apply(s) for s in MGBA_KEYS},
    **{s: apply_mesen for s in ("SNES", "NES", "FDS", "PC Engine CD", "WonderSwan")},
    **{s: apply_mame for s in ("Atari 7800", "Intellivision", "Vectrex", "Odyssey 2", "Neo Geo CD", "CD-i")},
    **{s: at_launch("MAME") for s in ("Arcade", "Neo Geo")},
    **{s: at_launch("ares") for s in ("Sega CD", "Master System", "Game Gear", "64DD")},
    **{s: at_launch("Flycast") for s in ("Dreamcast", "NAOMI", "NAOMI 2", "Atomiswave")},
    **{s: at_launch("RetroArch") for s in RA_BIOS},
    **{s: at_launch("Atari800") for s in ("Atari 5200", "Atari 8-bit")},
    "Atari ST": at_launch("Hatari"), "Amiga": at_launch("Amiberry"), "DOS": at_launch("DOSBox Staging"), "ScummVM": at_launch("ScummVM"),
    "Atari Lynx": alias("lynxboot.img", "Mednafen"), "PC-FX": alias("pcfx.rom", "Mednafen"),
    "ColecoVision": apply_openmsx, "MSX": apply_openmsx, "N-Gage": apply_ngage,
}
BIOS_EMUS = {apply_duckstation: ("duckstation",), apply_pcsx2: ("pcsx2",), apply_rpcs3: ("rpcs3",), apply_shadps4: ("shadps4",),
             apply_vita3k: ("vita3k",), apply_eden: ("eden", "citron", "sudachi", "suyu", "yuzu"), apply_cemu: ("cemu",),
             apply_dolphin: ("dolphin",), apply_azahar: ("azahar", "lime3ds", "citra"), apply_melonds: ("melonds",), apply_xemu: ("xemu",),
             apply_ymir: ("ymir",), apply_mesen: ("mesen",), apply_mame: ("mame",), apply_openmsx: ("openmsx",)}


def bios_emulator(system):
    """Names the program of the emulator this console's BIOS set-up is written for (None: any, as it's done at launch)."""
    return ("mgba",) if system in MGBA_KEYS else BIOS_EMUS.get(BIOS_APPLY.get(system))


APPLIED = {}  # system -> {"msg": what happened last, "ok": False when something is left to do}
APPLY_LOCKS = {}  # one per emulator program: an installer run (RPCS3, Vita3K firmware) holds up only that emulator's systems
APPLY_LOCK = threading.Lock()  # guards APPLY_LOCKS and APPLY_SOON


def apply_bios(system, wait=True):
    """Set up the BIOS files found in this system's folder for its emulator, when there are any. wait=False (at launch):
    skipped while that emulator's files are already being set up."""
    if system not in BIOS_APPLY:
        return
    cfg = config()
    folder = bios_dir(cfg, system)
    found = bios_found(system, folder) if folder else []
    if not any(found):
        APPLIED.pop(system, None)
        return
    exe = cfg.get("emulators", {}).get(system, {}).get("path", "")
    name = emulator_for(system) or T("its emulator")
    if not os.path.isfile(exe):
        APPLIED[system] = {"msg": T("Install {name} to use these files", name=name), "ok": False}
        return
    # Each set-up writes one emulator's own settings: only for that emulator. RetroArch is given the folder at each
    # launch (launch_args); another emulator chosen by hand keeps its own BIOS settings.
    program, wants = os.path.basename(exe).lower(), bios_emulator(system)
    if wants and not any(t in program for t in wants):
        if "retroarch" in program:
            APPLIED[system] = {"msg": T("RetroArch gets these files each time a game starts"), "ok": True}
        else:
            APPLIED[system] = {"msg": T("Add these files in {name}’s own settings", name=os.path.splitext(os.path.basename(exe))[0]), "ok": False}
        return
    if emu_running(exe):
        APPLIED[system] = {"msg": T("Close {name} so the frontend can set these files up", name=name), "ok": False}
        return
    with APPLY_LOCK:
        lock = APPLY_LOCKS.setdefault(os.path.normcase(os.path.abspath(exe)), threading.Lock())
    if not lock.acquire(blocking=wait):
        return
    try:
        APPLIED[system] = {"msg": BIOS_APPLY[system](exe, folder, found), "ok": True}
    except BiosLater as e:
        APPLIED[system] = {"msg": str(e), "ok": False}
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as e:  # (an emulator config of an unexpected shape too)
        APPLIED[system] = {"msg": T("Couldn’t set them up: {error}", error=e), "ok": False}
        log_error()
    finally:
        lock.release()


APPLY_SOON = {"busy": False, "again": False}


def apply_soon():
    """Every chosen system's BIOS files, set up in the background (again once more if asked while it runs)."""
    def run():
        while True:
            for s in config().get("systems") or []:
                try:
                    apply_bios(s)
                except Exception:
                    log_error()
            with APPLY_LOCK:
                if not APPLY_SOON["again"]:
                    APPLY_SOON["busy"] = False
                    return
                APPLY_SOON["again"] = False
    with APPLY_LOCK:
        if APPLY_SOON["busy"]:
            APPLY_SOON["again"] = True
            return
        APPLY_SOON["busy"] = True
    threading.Thread(target=run, daemon=True).start()


# --- arguments worked out at launch ({auto})
def ares_firmware(prefix, regions):
    def args(rom, bios, found):
        files = bios_files(bios) if os.path.isdir(bios) else []
        out = []
        for region, digests in regions.items():
            hit = next((f[0] for f in files if not f[4] and f[2] <= 4 << 20 and file_digest(f[0], "sha256", f[2], f[3]) in digests), None)
            out += ["--setting", f"{prefix}/Firmware/BIOS.{region}={hit}"] if hit else []
        return out
    return args


SMS_WEST = ("477617917a12a30f9f43844909dc2de6e6a617430f5c9a36306c86414a670d50",)  # the US and European BIOS are one file


def atari5200_args(rom, bios, found):
    kind = None if rom.lower().endswith(".car") else {4096: "20", 8192: "19", 16384: "6", 32768: "4", 40960: "7"}.get(os.path.getsize(rom))
    return (["-cart-type", kind] if kind else []) + (["-5200_rom", found[0][0]] if found and found[0] else [])  # or it asks for the type


def amiga_args(rom, bios, found):
    now = sorted((f[1], f[2], f[3]) for f in bios_files(bios)) if os.path.isdir(bios) else []
    state = load("bios-state.json", {})
    if state.get("amiga:" + bios) == repr(now):
        return []
    store("bios-state.json", {**state, "amiga:" + bios: repr(now)})
    return ["--rescan-roms"]  # new Kickstarts: Amiberry looks through the folder again


PAL_TAG = re.compile(r"\([^)]*\b(Europe|PAL)\b[^)]*\)", re.I)


def pal_machine(ntsc, pal, pal_only):
    """MAME's PAL machine for a game tagged (Europe) or (PAL), or when only a PAL BIOS is there."""
    return lambda rom, bios, found: [pal if PAL_TAG.search(os.path.basename(rom)) or pal_only(found) else ntsc]


AUTO_ARGS = {
    "Atari 7800": pal_machine("a7800", "a7800p", lambda found: len(found) > 1 and found[1] and not found[0]),
    "Odyssey 2": pal_machine("odyssey2", "videopac", lambda found: bool(found and found[0]) and all(os.path.basename(p).lower().startswith("videopac") for p in found[0])),
    "Sega CD": ares_firmware("MegaCD", {"US": ("fb477cdbf94c84424c2feca4fe40656d85393fe7b7b401911b45ad2eb991258c",),
                                        "Japan": ("7133fc2dd2fe5b7d0acd53a5f10f3d00b5d31270239ad20d74ef32393e24af88",),
                                        "Europe": ("fe608a2a07676a23ab5fd5eee2f53c9e2526d69a28aa16ccd85c0ec42e6933cb",)}),
    "Master System": ares_firmware("MasterSystem", {"US": SMS_WEST, "Europe": SMS_WEST, "Japan": ("67846e26764bd862f19179294347f7353a4166b62ac4198a5ec32933b7da486e",)}),
    "Game Gear": ares_firmware("GameGear", {"World": ("8c8a21335038285cfa03dc076100c1f0bfadf3e4ff70796f11f3dfaaab60eee2",)}),
    "64DD": ares_firmware("Nintendo64DD", {"Japan": ("806400ec0df94b0755de6c5b8249d6b6a9866124c5ddbdac198bde22499bfb8b",),
                                           "US": ("e9fec87a45fba02399e88064b9e2f8cf0f2106e351c58279a87f05da5bc984ad",),
                                           "DEV": ("9c2962a8b994a29e4cd04b3a6e4ed730a751414655ab6a9799ebf5fc08b79d44",)}),
    "Atari 5200": atari5200_args,
    "Atari 8-bit": lambda rom, bios, found: [a for flag, f in zip(("-xlxe_rom", "-osb_rom", "-basic_rom"), found) if f for a in (flag, f[0])],
    "Atari ST": lambda rom, bios, found: ["--tos", found[0][0]] if found and found[0] else [],
    "Amiga": amiga_args,
    "DOS": lambda rom, bios, found: ["--set", f"romdir={bios}", "--set", f"soundcanvas_rom_dir={bios}"] if any(found) else [],  # only when there's something to use
}


def scummvm_id(folder):
    """A game folder's ScummVM id from a .scummvm or .svm file inside it, or let ScummVM work it out."""
    try:
        for n in os.listdir(folder):
            if n.lower().endswith((".scummvm", ".svm")):
                gid_ = read(os.path.join(folder, n)).strip().splitlines()[:1]
                if gid_ and re.fullmatch(r"[A-Za-z0-9_:-]{1,64}", gid_[0].strip()):
                    return gid_[0].strip()
    except OSError:
        pass
    return "--auto-detect"


def retroarch_cfg(system, bios, pid=""):
    """A config RetroArch adds for this launch only: the BIOS folder, and never saving it into its own settings. For a
    profile other than the first (pid) it is that profile's own, in its folder, and also names its save and save state
    folders (bios None: those alone). Saves are then never put beside the game, where the first profile's are, even when
    RetroArch is set to; its options that sort them into a folder per core or per game still work, inside these."""
    if not pid:
        path = os.path.join(DATA, f"retroarch-{safe_name(system)}.cfg")
        write_text(path, f'system_directory = "{bios}"\nconfig_save_on_exit = "false"\n')
        return path
    saves, states = profile_saves(pid, "retroarch", "saves"), profile_saves(pid, "retroarch", "states")
    path = os.path.join(profile_folder(pid), f"retroarch-{safe_name(system)}.cfg")
    write_text(path, (f'system_directory = "{bios}"\n' if bios is not None else "") + 'config_save_on_exit = "false"\n'
               f'savefile_directory = "{saves}"\nsavestate_directory = "{states}"\n'
               'savefiles_in_content_dir = "false"\nsavestates_in_content_dir = "false"\n')
    return path


def launch_args(game, L, rom):
    w, h = screen_size()
    system, pid = game.get("system"), PROFILE["id"]
    romdir = L.get("romdir") or os.path.dirname(rom)
    bios = os.path.join(romdir, "BIOS")
    values = {"{rom}": rom, "{screenw}": str(w), "{screenh}": str(h), "{bios}": bios, "{romdir}": romdir, "{romfolder}": os.path.dirname(rom),
              "{gamedir}": rom if os.path.isdir(rom) else os.path.dirname(rom), "{basename}": os.path.splitext(os.path.basename(rom))[0]}
    out = []
    for a in L["args"]:
        if a == "{auto}":
            out += AUTO_ARGS[system](rom, bios, bios_found(system, bios)) if system in AUTO_ARGS else []
            continue
        if a == "{gameid}":
            out.append(scummvm_id(rom))
            continue
        if "{bioscfg}" in a:
            a = a.replace("{bioscfg}", retroarch_cfg(system, bios, pid))
        folders = "{romfolder}" in a
        for k, v in values.items():
            a = a.replace(k, v)
        if folders:  # a game at the top of its ROMs folder: that folder once
            a = ";".join(dict.fromkeys(a.split(";")))
        out.append(a)
    # RetroArch chosen for a console whose BIOS files are in its BIOS folder: RetroArch is told where they are, whichever
    # console it is (its cores read them from its "system" folder, which this sets for the one launch)
    if ("retroarch" in os.path.basename(L.get("emu") or "").lower() and "--appendconfig" not in out and rom in out
            and os.path.isdir(bios) and any(not n.lower().startswith("readme") for n in os.listdir(bios))):
        i = out.index(rom)
        out[i:i] = ["--appendconfig", retroarch_cfg(system, bios, pid)]
    return profile_save_args(L, out, system, rom, pid) if pid else out  # (the first profile: as it always was)


# --- each profile's own emulator saves
# The first profile keeps every emulator's saves where they always were: its launches don't change at all. Each other
# profile has its own, in profiles/<id>/saves/<emulator>: its launch points the emulator there for that one launch through
# an option the emulator documents (RetroArch: the config added for the launch; Mednafen: an override file it only reads;
# the others: a command-line option), never by changing the emulator's own settings files. An emulator with no such option
# keeps one set of saves for everyone. Nothing here moves, changes or deletes a file: it makes folders and, for Dolphin,
# PCSX2, PPSSPP and ares, whose option moves their settings along with their saves, copies those settings into the
# profile once (never their saves). A folder that can't be made stops the launch: the emulator would otherwise use the
# first profile's saves.
def profile_saves(pid, *parts):
    """A profile's own save folder (or one inside it), made if it isn't there. Raises when it can't be made."""
    folder = os.path.join(profile_folder(pid), "saves", *parts)
    try:
        os.makedirs(folder, exist_ok=True)  # (a file of that name raises too)
    except OSError as e:
        raise ValueError(T("Couldn't make this profile's save folder ({error}), so the game wasn't started: it would have used the first profile's saves", error=e.strerror or e))
    return folder


def linked(path):
    """A symbolic link or a junction: a folder that is really somewhere else."""
    return os.path.islink(path) or getattr(os.path, "isjunction", lambda p: False)(path)


def copy_settings(emu, src, dest, folders, change=None, keep=None):
    """Once per profile, for an emulator whose option moves its settings as well as its saves: its settings (these folders
    of src, which hold no saves) are copied into the profile's folder for it (dest), so its controls and options come along.
    The originals are only read. A file already in dest stays as it is: each copy is written under another name, then
    renamed, which never replaces a file. change(path inside src, bytes) adjusts one on the way (a save folder named in
    it would be the first profile's); keep(path inside src), when given, picks the files copied (the others aren't). A note
    in dest says it's done; until then a failed copy stops the launch and the next one carries on from where it got to."""
    done = os.path.join(dest, "settings-copied.txt")
    if os.path.exists(done):
        return
    try:
        for top in folders:
            for d, dirs, files in os.walk(os.path.join(src, top)):
                dirs[:] = [x for x in dirs if not linked(os.path.join(d, x))]
                for f in files:
                    s = os.path.join(d, f)
                    rel = os.path.relpath(s, src)
                    t = os.path.join(dest, rel)
                    if keep and not keep(rel):
                        continue
                    if os.path.lexists(t) or linked(s) or os.path.getsize(s) > 16 << 20:  # (settings files are small)
                        continue
                    with open(s, "rb") as fi:
                        data = fi.read()
                    os.makedirs(os.path.dirname(t), exist_ok=True)
                    with open(t + ".part", "wb") as fo:
                        fo.write(change(rel, data) if change else data)
                    try:
                        os.rename(t + ".part", t)  # (refuses, rather than replacing, a file that appeared meanwhile)
                    except FileExistsError:
                        pass
        with open(done, "w", encoding="utf-8") as fo:
            fo.write(f"{emu}'s settings were copied here from {src} on {time.strftime('%Y-%m-%d %H:%M')}. Its saves were not.\n")
    except OSError as e:
        raise ValueError(T("Couldn't copy {emu}'s settings into this profile ({error}), so the game wasn't started", emu=emu, error=e.strerror or e))


# Dolphin.ini's settings that name where saves go (memory cards, the Wii NAND and SD card, GBA saves, Skylanders): left
# out of a profile's copy, so Dolphin uses its own folders inside the profile's
DOLPHIN_SAVE_KEYS = {"memcardapath", "memcardbpath", "agpcartapath", "agpcartbpath", "gcifolderapath", "gcifolderbpath",
                     "gcifolderapathoverride", "gcifolderbpathoverride", "nandrootpath", "wiisdcardpath", "wiisdcardsyncfolder",
                     "wfspath", "savespath", "skylanderscollectionpath"}


def dolphin_settings(rel, data):
    if os.path.normcase(rel) != os.path.normcase(os.path.join("Config", "Dolphin.ini")):
        return data
    text = data.decode("utf-8", "surrogateescape")
    nl = "\r\n" if "\r\n" in text else "\n"
    keep = [l for l in text.splitlines() if "=" not in l or l.split("=", 1)[0].strip().lower() not in DOLPHIN_SAVE_KEYS]
    return (nl.join(keep) + nl).encode("utf-8", "surrogateescape")


def pcsx2_settings(shared):
    """PCSX2.ini for a profile: its memory cards and save states in the profile's own folders (PCSX2's defaults, inside
    the folder it's given), and every other folder it names (BIOS, cheats, game settings...) still the shared one."""
    def change(rel, data):
        if os.path.normcase(rel) != os.path.normcase(os.path.join("inis", "PCSX2.ini")):
            return data
        text = data.decode("utf-8", "surrogateescape")
        nl, lines, inside, folders = "\r\n" if "\r\n" in text else "\n", text.splitlines(), False, {}
        for l in lines:
            if l.strip().startswith("["):
                inside = l.strip() == "[Folders]"
            elif inside and "=" in l:
                folders[l.split("=", 1)[0].strip()] = l.split("=", 1)[1].strip()
        values = {k: v if not v or os.path.isabs(v) else os.path.join(shared, v) for k, v in folders.items()
                  if k not in ("MemoryCards", "Savestates") and not k.startswith("Debugger")}  # (those two are read from inis)
        for k, default in (("GameSettings", "gamesettings"), ("Covers", "covers")):  # (not written until changed)
            values.setdefault(k, os.path.join(shared, default))
        values.update(MemoryCards="memcards", Savestates="sstates")
        return (nl.join(set_keys(lines, "Folders", values)) + nl).encode("utf-8", "surrogateescape")
    return change


def retroarch_profile(exe, args, system, rom, pid):
    mine = os.path.join(profile_folder(pid), f"retroarch-{safe_name(system)}.cfg")
    if mine in args:  # already added, with the BIOS folder
        return args
    cfg = retroarch_cfg(system, None, pid)
    at = next((i for i, a in enumerate(args) if a == "--appendconfig" or a.startswith("--appendconfig=")), None)
    if at is None:
        i = args.index(rom) if rom in args else 0
        return args[:i] + ["--appendconfig", cfg] + args[i:]
    # a config of the user's own: RetroArch reads several, split by |, each over the last, so the profile's folders win
    if args[at] == "--appendconfig" and at + 1 < len(args):
        at += 1
    elif args[at] == "--appendconfig":
        return args + [cfg]
    args[at] += "|" + cfg
    return args


def dolphin_profile(exe, args, system, rom, pid):
    folder = profile_saves(pid, "dolphin")  # its whole user folder: memory cards, Wii saves, save states
    copy_settings("Dolphin", dolphin_user(exe), folder, ("Config", "GameSettings"), dolphin_settings)
    return ["-u", folder, *args]


def pcsx2_profile(exe, args, system, rom, pid):
    d = real_dir(exe)
    if any(os.path.isfile(os.path.join(d, n)) for n in ("portable.ini", "portable.txt")):  # (portable mode wins over -datapath)
        raise ValueError(T("PCSX2 is set up as portable on this PC, so it can't keep this profile's saves apart from the first profile's. Play PS2 games from the first profile"))
    folder = profile_saves(pid, "pcsx2")  # PCSX2 keeps its data in a PCSX2 folder inside the one it's given
    shared = os.path.join(documents(), "PCSX2")
    copy_settings("PCSX2", shared, profile_saves(pid, "pcsx2", "PCSX2"), ("inis",), pcsx2_settings(shared))
    return ["-datapath", folder, *args]


def mgba_profile(exe, args, system, rom, pid):  # -C: for this launch only, never written into its config.ini
    return ["-C", "savegamePath=" + profile_saves(pid, "mgba", "saves"), "-C", "savestatePath=" + profile_saves(pid, "mgba", "states"), *args]


def mame_profile(exe, args, system, rom, pid):
    return [*args, "-nvram_directory", profile_saves(pid, "mame", "nvram"), "-state_directory", profile_saves(pid, "mame", "sta"),
            "-diff_directory", profile_saves(pid, "mame", "diff")]


def scummvm_profile(exe, args, system, rom, pid):  # (for this session only, never written into scummvm.ini)
    return ["--savepath=" + profile_saves(pid, "scummvm"), *args]


def version_at_least(exe, emu, need, pattern, least):
    """An emulator whose option for a profile's saves only its newer versions know (an older one would quietly use the
    first profile's saves, or not start): its program's version, read from the program, must be at least least, else
    the launch is refused. pattern finds the number in that version."""
    version = (exe_version(exe) or "").strip()
    m = re.match(pattern, version)
    if not m or tuple(int(n) for n in m.groups()) < least:
        raise ValueError(T("{emu} can't keep this profile's saves apart from the first profile's: that needs {need} or newer. Play it from the first profile until it's updated",
                           emu=f"{emu} {version}" if version else emu, need=need))


def ppsspp_memstick(exe):
    """PPSSPP's own memory stick when it isn't given one (as its Windows/main.cpp finds it): the folder named on the first
    line of installed.txt beside it (Documents\\PPSSPP when that's empty), else the memstick folder beside it."""
    d = real_dir(exe)
    try:
        with open(os.path.join(d, "installed.txt"), "rb") as f:
            line = f.readline(2047).decode("utf-8", "replace")
    except OSError:
        return os.path.join(d, "memstick")
    return line.removeprefix("﻿").rstrip("\r\n") or os.path.join(documents(), "PPSSPP")


def ppsspp_profile(exe, args, system, rom, pid):  # --memstick (PPSSPP 2.0): for this launch only, never written into its settings
    version_at_least(exe, "PPSSPP", "PPSSPP 2.0", r"v?(\d+)\.(\d+)", (2, 0))
    folder = profile_saves(pid, "ppsspp")  # a whole memory stick of its own: saves, save states, and its settings in PSP\SYSTEM
    copy_settings("PPSSPP", ppsspp_memstick(exe), folder, (os.path.join("PSP", "SYSTEM"),),
                  keep=lambda rel: os.path.dirname(rel) == os.path.join("PSP", "SYSTEM") and rel.lower().endswith(".ini"))
    return ["--memstick=" + folder, *args]


# The settings that choose where Mednafen saves (save games, their backups, save states) and how those files are named:
# a profile's override file sets them all, so each is the profile's own whatever its main settings say
MEDNAFEN_SAVE_KEYS = ("filesys.path_sav", "filesys.path_savbackup", "filesys.path_state", "filesys.fname_sav", "filesys.fname_savbackup",
                      "filesys.fname_state", "path_sav", "path_state")


def mednafen_bases(exe):
    """The folders Mednafen may use as its base folder: MEDNAFEN_HOME, else HOME\\.mednafen, else its program's folder."""
    if os.environ.get("MEDNAFEN_HOME"):
        return [os.environ["MEDNAFEN_HOME"]]
    if "HOME" in os.environ:
        return [os.path.join(os.environ["HOME"], ".mednafen")]
    return list(dict.fromkeys([os.path.dirname(exe), real_dir(exe)]))


def mednafen_overrides(exe):
    """Mednafen's own per-system and per-game override files (<system>.cfg in its base folder, and those in its pgconfig
    folder) that name where it saves: those win over the override file a profile's launch gives it. Only read."""
    found = []
    for base in mednafen_bases(exe):
        pg = "pgconfig"
        try:
            with open(os.path.join(base, "mednafen.cfg"), encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.split(" ", 1)[0].strip().lower() == "filesys.path_pgconfig" and " " in line.strip():
                        pg = line.split(" ", 1)[1].strip()
        except OSError:
            pass
        files = [p for p in glob.glob(os.path.join(base, "*.cfg")) if os.path.basename(p).lower() not in ("mednafen.cfg", "mednafen-09x.cfg")]
        files += glob.glob(os.path.join(pg if os.path.isabs(pg) else os.path.join(base, pg), "*.cfg"))
        for p in files:
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    if any(line.split(" ", 1)[0].strip().lower() in MEDNAFEN_SAVE_KEYS for line in f):
                        found.append(os.path.basename(p))
            except OSError:
                pass
    return found


def mednafen_profile(exe, args, system, rom, pid):
    """-ovconfig: Mednafen reads the profile's own save folders from an override file it never writes to or saves into
    its own settings (settings given on its command line, by contrast, it keeps in mednafen.cfg)."""
    found = mednafen_overrides(exe)
    if found:
        raise ValueError(T("Mednafen's own override settings ({file}) choose where it saves, so this profile can't have its own saves in it. Play it from the first profile", file=", ".join(found)))
    keys = {"filesys.path_sav": profile_saves(pid, "mednafen", "sav"), "filesys.path_savbackup": profile_saves(pid, "mednafen", "b"),
            "filesys.path_state": profile_saves(pid, "mednafen", "mcs"),
            "filesys.fname_sav": "%f.%M%x", "filesys.fname_savbackup": "%f.%m%z%p.%x", "filesys.fname_state": "%f.%M%X"}  # (Mednafen's own)
    cfg = os.path.join(profile_folder(pid), "mednafen-saves.cfg")
    write_text(cfg, "".join(f"{k} {v}\n" for k, v in keys.items()))
    return ["-ovconfig", cfg, *args]


def ares_settings_folder(exe):
    """Where ares reads settings.bml from (as its desktop-ui finds it): its program's folder, then its folders in local
    AppData and ProgramData; its program's folder when there's none yet."""
    d = os.path.dirname(exe)
    shared = [os.path.join(os.environ["ProgramData"], "ares")] if os.environ.get("ProgramData") else []
    for folder in [*dict.fromkeys([d, real_dir(exe)]), os.path.join(appdata(local=True), "ares"), *shared]:  # (through WinGet's links too)
        if os.path.isfile(os.path.join(folder, "settings.bml")):
            return folder
    return d


def ares_profile(exe, args, system, rom, pid):
    """--settings-file (ares v148): a settings file of the profile's own, copied once from the first profile's so its
    controls come along, and --setting Paths/Saves for its saves and save states (otherwise beside the game)."""
    version_at_least(exe, "ares", "ares v148", r"v(\d+)", (148,))
    folder = profile_saves(pid, "ares")
    copy_settings("ares", ares_settings_folder(exe), folder, ("",), keep=lambda rel: rel == "settings.bml")
    saves = profile_saves(pid, "ares", "saves").replace("\\", "/") + "/"
    return ["--settings-file", os.path.join(folder, "settings.bml"), "--setting", "Paths/Saves=" + saves, *args]


def ruffle_profile(exe, args, system, rom, pid):  # --save-directory: for this launch only, never written into its settings
    return ["--save-directory=" + profile_saves(pid, "ruffle"), *args]


# The emulators whose saves each profile has its own of: (program pattern, emulator, its options that choose where it
# saves, so a launch with one of them is refused: it could be the first profile's folder, what a profile's launch adds)
PROFILE_SAVES = [
    (r"retroarch", "RetroArch", ("-s", "-S", "--save", "--savestate"), retroarch_profile),
    (r"dolphin", "Dolphin", ("-u", "--user"), dolphin_profile),
    (r"pcsx2", "PCSX2", ("-datapath", "-portable"), pcsx2_profile),
    (r"mgba", "mGBA", ("savegamePath", "savestatePath"), mgba_profile),
    (r"^mame", "MAME", ("-nvram_directory", "-state_directory", "-diff_directory"), mame_profile),
    (r"scummvm", "ScummVM", ("--savepath",), scummvm_profile),
    (r"ppsspp", "PPSSPP", ("--memstick",), ppsspp_profile),
    (r"mednafen", "Mednafen", tuple(p + k for p in ("-", "--") for k in ("ovconfig",) + MEDNAFEN_SAVE_KEYS), mednafen_profile),
    (r"^ares", "ares", ("--settings-file", "Paths/Saves"), ares_profile),
    (r"ruffle", "Ruffle", ("--save-directory",), ruffle_profile),
]


def profile_save_args(L, args, system, rom, pid):
    """A launch for a profile other than the first: its emulator pointed at the profile's own saves, or as it is when the
    emulator has no option for that (its saves are everyone's)."""
    exe = L.get("emu") or ""
    name = os.path.basename(exe).lower()
    for pattern, emu, own, add in PROFILE_SAVES:
        if re.search(pattern, name):
            if any(a == o or a.startswith(o + "=") for a in args for o in own):
                raise ValueError(T("{emu}'s launch options for {system} choose where it saves, so this profile can't have its own saves in it. Play it from the first profile", emu=emu, system=system or T("this console")))
            return add(exe, list(args), system, rom, pid)
    return args


# --- which systems are chosen
def sync_systems(counts):
    with CONFIG_LOCK:
        sync_systems_now(counts)


def sync_systems_now(counts):
    """Systems with games are added by themselves; the first time (an older setup), so is every one with an emulator."""
    cfg = config()
    have, removed = cfg.get("systems"), set(cfg.get("systemsRemoved") or [])
    chosen = list(have) if have is not None else [s for s in ROM_FOLDERS if cfg.get("emulators", {}).get(s, {}).get("path")]
    added = [s for s in ROM_FOLDERS if counts.get(f"ROMs/{s}") and s not in chosen and s not in removed]
    if have is not None and not added:
        return
    cfg["systems"] = [s for s in ROM_FOLDERS if s in chosen or s in added]
    store("config.json", cfg)
    for s in cfg["systems"] if have is None else added:
        ensure_folders(s, cfg)
    apply_soon()


def choose_systems(systems, install):
    cfg = config()
    old = set(cfg.get("systems") or [])
    picked = [s for s in ROM_FOLDERS if s in systems]
    with_games = {s for s in ROM_FOLDERS if STATE["counts"].get(f"ROMs/{s}")}
    cfg["systems"] = picked
    cfg["systemsRemoved"] = sorted(((set(cfg.get("systemsRemoved") or []) | (with_games | old)) - set(picked)) & set(ROM_FOLDERS))  # left unticked: not added back
    store("config.json", cfg)
    for s in picked:
        ensure_folders(s, cfg)
    unqueue(set(ROM_FOLDERS) - set(picked))
    if install:
        queue_install(picked)
    apply_soon()


def add_system(system):
    cfg = config()
    cfg["systems"] = [s for s in ROM_FOLDERS if s in (cfg.get("systems") or []) or s == system]
    cfg["systemsRemoved"] = [s for s in cfg.get("systemsRemoved") or [] if s != system]
    store("config.json", cfg)
    ensure_folders(system, cfg)
    queue_install([system])
    apply_soon()


def remove_system(system):
    """Only stops listing it: its games, BIOS files and emulator stay where they are."""
    cfg = config()
    cfg["systems"] = [s for s in cfg.get("systems") or [] if s != system]
    cfg["systemsRemoved"] = sorted(set(cfg.get("systemsRemoved") or []) | {system})
    store("config.json", cfg)
    unqueue({system})


def unqueue(systems):
    """Take these systems out of installs still waiting their turn; a job left with none is dropped."""
    with QUEUE_COND:
        for j in QUEUE["jobs"]:
            if j["state"] == "waiting" and not j.get("extra"):
                j["systems"] = [s for s in j["systems"] if s not in systems]
        QUEUE["jobs"] = [j for j in QUEUE["jobs"] if j["systems"] or j.get("extra") or j["state"] != "waiting"]


# --- installing emulators one at a time, in the background
QUEUE = {"jobs": [], "next": 0, "worker": None, "batch": 0}  # batch: the first job queued since it was last idle ("2 of 5")
QUEUE_COND = threading.Condition()
CANCELLED_UPDATES = {}  # {emulator: the version whose update was cancelled}: the daily check doesn't queue that one again by itself


def new_batch():
    """(Under QUEUE_COND, before a job goes in.) Queued when nothing is waiting or installing: the count starts again from it."""
    if not any(j["state"] in ("waiting", "installing") for j in QUEUE["jobs"]):
        QUEUE["batch"] = QUEUE["next"] + 1


def queue_install(systems):
    emus = config().get("emulators", {})
    with QUEUE_COND:
        for s in systems:
            package = emu_table().get(s)
            if not package or package[1] == "manual" or os.path.exists(emus.get(s, {}).get("path", "")):
                continue
            job = next((j for j in QUEUE["jobs"] if j["package"] == package and j["state"] in ("waiting", "installing")), None)
            if job:  # one emulator for several systems (ares, MAME...) installs once
                job["systems"] += [] if s in job["systems"] else [s]
                continue
            new_batch()
            QUEUE["next"] += 1
            QUEUE["jobs"].append({"id": QUEUE["next"], "emulator": package[0], "package": package, "systems": [s], "state": "waiting", "error": ""})
        if not QUEUE["worker"]:
            QUEUE["worker"] = threading.Thread(target=install_worker, daemon=True)
            QUEUE["worker"].start()
        QUEUE_COND.notify_all()


def install_worker():
    while True:
        with QUEUE_COND:
            QUEUE_COND.wait_for(lambda: any(j["state"] == "waiting" for j in QUEUE["jobs"]))
            job = next(j for j in QUEUE["jobs"] if j["state"] == "waiting")
            job["state"] = "installing"
        JOB_LOCAL.job = job  # the downloads and winget report their progress to it
        try:
            install_job(job)
        finally:
            JOB_LOCAL.job = None
        with QUEUE_COND:
            job["finished"] = time.time()
            if job.get("stopped"):  # cancelled while it downloaded: nothing is kept of it, and it leaves the list
                QUEUE["jobs"].remove(job)


def cancel_job(jid):
    """Take a job out of the queue. One still waiting just goes. One that's running stops at the next piece of its download
    (copy_progress) and cleans up after itself; an installer or an unpacking already under way can't be cut off safely, so
    that is refused. Returns "removed" or "stopping"."""
    with QUEUE_COND:
        job = next((j for j in QUEUE["jobs"] if j["id"] == jid), None)
        if not job or job["state"] not in ("waiting", "installing"):
            raise ValueError(T("That download has already finished"))
        if job["state"] == "installing" and not job.get("cancellable"):
            raise ValueError(T("{name} can't be stopped just now: it is installing. Try again in a moment.", name=job["emulator"]))
        if job.get("update"):
            CANCELLED_UPDATES[job["update"]] = job.get("to") or ""
        if job["state"] == "waiting":
            QUEUE["jobs"].remove(job)
            return "removed"
        job["cancel"] = True
        return "stopping"


def retry_job(jid):
    """Put a failed job back at the end of the queue (the same thing again; the failed one leaves the list)."""
    with QUEUE_COND:
        job = next((j for j in QUEUE["jobs"] if j["id"] == jid), None)
    if not job or job["state"] != "failed":
        raise ValueError(T("That one isn't waiting to be tried again"))
    if job.get("update"):
        queued = queue_emulator_updates([job["update"]])
    elif job.get("extra"):
        queued = queue_extra(job["extra"]) or 1
    elif job.get("launcher"):
        queued = queue_launcher(job["launcher"]) or 1
    else:
        queue_install(job["systems"])
        queued = 1
    with QUEUE_COND:
        if job in QUEUE["jobs"]:
            QUEUE["jobs"].remove(job)
    if not queued:
        raise ValueError(T("{name} is up to date", name=job["emulator"]))


def install_job(job):
    if job.get("update"):  # a newer version of an emulator that's already set up
        try:
            to = (EMU_UPDATES["github"].get(job["update"]) or EMU_UPDATES["winget"].get(job["update"]) or {}).get("to", "")
            update_emulator(job["update"])
            job.update(state="ready", error="", version=(load("emu-versions.json", {}).get(job["update"]) or {}).get("tag") or to)
        except Exception as e:
            job.update(state="failed", error=(str(e) or type(e).__name__)[:200])
            if not isinstance(e, ValueError):
                log_error()
        return
    if job.get("launcher"):  # a game launcher (Steam, GOG Galaxy...): winget, then its games are looked for
        try:
            winget_install(job["package"][0], job["emulator"])
            job.update(state="ready" if launcher_installed(job["launcher"]) else "failed",
                       error="" if launcher_installed(job["launcher"]) else "Installed, but it wasn’t found where expected. Restart the frontend.")
        except Exception as e:
            job.update(state="failed", error=(str(e) or type(e).__name__)[:200])
            if not isinstance(e, ValueError):
                log_error()
        try:
            scan()
        except Exception:
            log_error()
        return
    if job.get("extra"):  # an extra (PresentMon): no systems to connect or rescan
        try:
            EXTRAS[job["extra"]][1]()
            job.update(state="ready", error="")
        except Exception as e:
            job.update(state="failed", error=(str(e) or type(e).__name__)[:200])
            if not isinstance(e, ValueError):
                log_error()
        return
    try:
        connect_emulator(job["package"])  # already on this PC: nothing to download
        if not all(os.path.exists(config().get("emulators", {}).get(s, {}).get("path", "")) for s in job["systems"]):
            install_emulator(job["systems"][0])
        emus = config().get("emulators", {})
        missing = [s for s in job["systems"] if not os.path.exists(emus.get(s, {}).get("path", ""))]
        job.update(state="failed" if missing else "ready", error="Installed, but its program wasn’t found. Use Choose program." if missing else "")
    except Exception as e:
        job.update(state="failed", error=(str(e) or type(e).__name__)[:200])
        if not isinstance(e, ValueError):
            log_error()
    try:
        scan()
    except Exception:
        log_error()
    apply_soon()


# ---------------------------------------------------------------- emulators kept up to date
EMU_SETTINGS = (".yml", ".yaml", ".ini", ".cfg", ".json", ".toml", ".xml", ".conf", ".txt")
EMU_UPDATES = {"checked": 0.0, "github": {}, "winget": {}, "error": ""}  # what's newer: {name: {"system", "from", "to"}}
EMU_UPDATE_LOCK = threading.Lock()


# PC ports that publish Windows builds on GitHub: kept up to date like the emulators (Settings › Systems › Emulator
# updates), once someone adds a port's project from its quick menu. Found by their program, wherever they were installed;
# their saves and settings stay (only the files in the new build are written).
def port_updates():
    """Ports kept up to date from their GitHub releases: {name: {repo, asset (pattern, optional), program}}. Each person
    adds their own from a game's quick menu (Updates from GitHub); kept in data/port-updates.json, not in the app."""
    out = {}
    for name, e in load("port-updates.json", {}).items():
        if isinstance(e, dict) and re.fullmatch(r"[\w.-]+/[\w.-]+", str(e.get("repo", ""))) and e.get("program"):
            out[name] = (e["repo"], e.get("asset") or r"(?i)win(dows)?[-_ .]?(x64|x86_64|64)?.*\.(zip|7z)$", e["program"])
    return out


def port_update_set(name, repo, program):
    """Adds (or with no repo, removes) one port's GitHub updates."""
    entries = load("port-updates.json", {})
    repo = re.sub(r"^https?://github\.com/|\.git$|/+$", "", str(repo or "").strip())
    if not repo:
        entries.pop(name, None)
    else:
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            raise ValueError(T("That isn't a GitHub project: type it as owner/name"))
        PORT_REPOS.pop(repo, None)
        if not port_repo_ok(repo):
            parent = (PORT_REPOS.get(repo) or (0, 0, None))[2]
            raise ValueError(T("{repo} is a copy of {parent}: use the original project", repo=repo, parent=parent) if parent else
                             T("{repo} doesn't look like a port's own project (too new, no source code, or archived), so it isn't used", repo=repo))
        releases = http_json(f"https://api.github.com/repos/{repo}/releases?per_page=5", timeout=20)
        if not any(re.search(r"(?i)win(dows)?[-_ .]?(x64|x86_64|64)?.*\.(zip|7z)$", a["name"]) for r in releases for a in r.get("assets", [])):
            raise ValueError(T("{repo} has no Windows download in its releases", repo=repo))
        entries[name] = {"repo": repo, "program": os.path.basename(program)}
    store("port-updates.json", entries)
    sync_port_updates()


def sync_port_updates():
    for name in [n for n in GITHUB_EMUS if n in PORT_NAMES and n not in port_updates()]:
        GITHUB_EMUS.pop(name, None)
        PORT_NAMES.discard(name)
    for name, entry in port_updates().items():
        GITHUB_EMUS[name] = entry
        PORT_NAMES.add(name)


PORT_NAMES = set()
PORT_HOMES = [os.path.expanduser(r"~\Games\Ports"), r"C:\Ultra-Front-End\Ports"]


def own_ports(cfg=None):
    """The ports above that are installed: {name: folder of its program}, from the library's games, then the ports folders."""
    cfg = cfg or config()
    out = {}
    paths = [l.get("path", "") for l in cfg.get("libraries", []) if l.get("type") == "game"]
    sync_port_updates()
    for name, (_, _, program) in port_updates().items():
        hit = next((p for p in paths if os.path.basename(p).lower() == program.lower() and os.path.isfile(p)), None)
        if not hit:
            for home in PORT_HOMES:
                for root, dirs, files in os.walk(home) if os.path.isdir(home) else []:
                    if root.count(os.sep) - home.count(os.sep) > 3:
                        dirs[:] = []
                        continue
                    if any(f.lower() == program.lower() for f in files):
                        hit = os.path.join(root, program)
                        break
                if hit:
                    break
        if hit:
            out[name] = os.path.dirname(hit)
    return out


def own_github_emus(cfg=None):
    """The downloaded emulators Ultra Front End installed and uses: {name: (folder, systems)}. Only its own folders in
    C:\\Ultra-Front-End\\Emulators or ~\\Emulators (never a build you put somewhere yourself)."""
    cfg = cfg or config()
    out = {}
    for name, (_, _, program) in GITHUB_EMUS.items():
        for home in (EMU_HOME, OLD_EMU_HOME):
            folder = os.path.join(home, name)
            systems = [s for s, e in (cfg.get("emulators") or {}).items() if under(e.get("path", ""), folder)]
            if systems and os.path.isfile(os.path.join(folder, program)):
                out[name] = (folder, systems)
                break
    for name, folder in own_ports(cfg).items():
        out[name] = (folder, ["PC port"])
    return out


def winget_emus(cfg=None):
    """Emulators with an installer from winget that Ultra Front End can install: {package id: (name, systems)}."""
    cfg = cfg or config()
    out = {}
    for system, entry in EMU_INSTALL.items():
        if not entry:
            continue
        name, source = entry
        pkg = "Libretro.RetroArch" if source.startswith("retroarch:") else source
        if re.fullmatch(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", pkg or "") and os.path.exists((cfg.get("emulators") or {}).get(system, {}).get("path", "")):
            n, systems = out.get(pkg, ("RetroArch" if pkg == "Libretro.RetroArch" else name, []))
            out[pkg] = (n, systems + [system])
    return out


def winget_upgrades(ids):
    """{package id: (installed version, newer version)} for those of ids that winget has an update for."""
    winget = shutil.which("winget")
    if not winget or not ids:
        return {}
    r = subprocess.run([winget, "upgrade", "--source", "winget", "--accept-source-agreements", "--disable-interactivity"],
                       capture_output=True, timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    text = r.stdout.decode("utf-8", "replace")
    out = {}
    for line in text.splitlines():
        words = line.split()
        for i, w in enumerate(words):
            if w in ids and len(words) > i + 2 and re.match(r"^[<>]?[0-9v]", words[i + 1]):
                out[w] = (words[i + 1].lstrip("<>"), words[i + 2])
    return out


def check_emulator_updates():
    """Which of the app's own emulators have something newer (GitHub downloads by release date, installers by winget)."""
    refind_moved(list(config().get("emulators") or {}))  # any whose program has moved since (an update, or by hand)
    cfg, versions = config(), load("emu-versions.json", {})
    github, before = {}, EMU_UPDATES.get("github") or {}
    for name, (folder, systems) in own_github_emus(cfg).items():
        try:
            asset, published = github_latest(name)
        except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
            if name in before:  # couldn't ask (offline, or GitHub's hourly limit): what was found last time still holds
                github[name] = before[name]
            continue
        if not asset:
            continue
        had = versions.get(name) or {}
        if had.get("keep"):  # a build picked by hand (emu-versions.json "keep": true) stays until it's set back
            continue
        if had.get("asset"):
            newer = asset["name"] != had["asset"] or published > (had.get("published") or "")
        else:  # installed before versions were kept: newer than the program on disk, by more than a day
            exe = os.path.join(folder, GITHUB_EMUS[name][2])
            newer = published > time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(os.path.getmtime(exe) + 86400))
        if newer:
            github[name] = {"systems": systems, "to": asset["name"], "folder": folder}
    wing = winget_emus(cfg)
    try:
        ups = winget_upgrades(set(wing))
    except (OSError, subprocess.TimeoutExpired):
        ups = {}
    winget = {wing[p][0]: {"systems": wing[p][1], "package": p, "from": a, "to": b} for p, (a, b) in ups.items()}
    try:
        installed = winget_installed(set(wing))
    except (OSError, subprocess.TimeoutExpired):
        installed = EMU_UPDATES.get("installed") or {}
    EMU_UPDATES.update(checked=time.time(), github=github, winget=winget, installed=installed, error="")
    EMU_VERSIONS.clear()
    versions = load("emu-versions.json", {})  # read again: an update that finished meanwhile wrote its version there
    versions["_checked"] = time.time()
    store("emu-versions.json", versions)


def emulator_running(folder):
    """A program from this emulator's folder is running (an update would fail on its files, or pull them from under it)."""
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "Get-Process | Where-Object { $_.Path } | ForEach-Object { $_.Path }"],
                           capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return any(under(p.strip(), folder) for p in r.stdout.decode("utf-8", "replace").splitlines() if p.strip())
    except (OSError, subprocess.TimeoutExpired):
        return True  # can't tell: try another time


def refind_moved(systems):
    """Systems whose emulator program isn't where it was any more (an update moved it): found again and set, keeping
    their arguments. Returns the systems fixed."""
    emus = config().get("emulators") or {}
    gone = [s for s in systems if emus.get(s, {}).get("path") and not os.path.exists(emus[s]["path"])]
    if not gone:
        return []
    found = find_emulators()  # (slow: before the settings are read to change them)
    fixed = []
    with CONFIG_LOCK:
        cfg = config()
        emus = cfg.get("emulators") or {}
        for s in gone:
            if found.get(s) and emus.get(s, {}).get("path") and not os.path.exists(emus[s]["path"]):
                old, new = os.path.dirname(emus[s]["path"]), os.path.dirname(found[s])
                emus[s]["path"] = found[s]
                # arguments that name files in its old folder (RetroArch's core, "-L ...\cores\x_libretro.dll") move with it
                emus[s]["args"] = [new + a[len(old):] if old and a.lower().startswith(old.lower() + os.sep.lower()) else a
                                   for a in emus[s].get("args") or []] or emus[s].get("args")
                fixed.append(s)
        if fixed:
            store("config.json", cfg)
    if fixed:
        EMU_VERSIONS.clear()
    return fixed


def update_emulator(name):
    """Bring one of the app's emulators up to date: a newer download unpacked over it, or its installer through winget."""
    info = EMU_UPDATES["github"].get(name)
    if info:
        if emulator_running(info["folder"]):
            raise ValueError(T("Close {name} first, then try again", name=name))
        install_from_github(name, info["folder"])
        EMU_UPDATES["github"].pop(name, None)
        return
    info = EMU_UPDATES["winget"].get(name)
    if info:
        winget_install(info["package"], name)  # installing a package that's there brings it up to date
        EMU_UPDATES["winget"].pop(name, None)
        refind_moved(info["systems"])  # an update can move it (into C:\\Ultra-Front-End\\Emulators): follow it there
        return
    raise ValueError(T("{name} is up to date", name=name))


def queue_emulator_updates(names):
    """Each into the install queue as an update job (progress in Settings › Systems)."""
    added = 0
    with QUEUE_COND:
        for name in names:
            info = EMU_UPDATES["github"].get(name) or EMU_UPDATES["winget"].get(name)
            if not info or any(j.get("update") == name and j["state"] in ("waiting", "installing") for j in QUEUE["jobs"]):
                continue
            new_batch()
            QUEUE["next"] += 1
            QUEUE["jobs"].append({"id": QUEUE["next"], "emulator": name, "update": name, "systems": list(info["systems"]),
                                  "package": (name, "update"), "state": "waiting", "error": "", "to": info.get("to", "")})
            CANCELLED_UPDATES.pop(name, None)  # asked for now: that is not "by itself" any more
            added += 1
        if added and not QUEUE["worker"]:
            QUEUE["worker"] = threading.Thread(target=install_worker, daemon=True)
            QUEUE["worker"].start()
        QUEUE_COND.notify_all()
    return added


# ---------- which version each emulator is ----------
EMU_VERSIONS = {}  # (program, modified) -> what to show


def exe_version(path):
    """The version written in a Windows program (its version resource), or ""."""
    import ctypes
    import ctypes.wintypes as W
    ver = ctypes.windll.version
    size = ver.GetFileVersionInfoSizeW(path, None)
    buf = ctypes.create_string_buffer(size) if size else None
    if not buf or not ver.GetFileVersionInfoW(path, 0, size, buf):
        return ""
    ptr, n = ctypes.c_void_p(), W.UINT()
    if ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(n)) and n.value >= 4:
        lang, cp = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ushort * 2)).contents
        for key in ("ProductVersion", "FileVersion"):
            sptr, sn = ctypes.c_void_p(), W.UINT()
            if ver.VerQueryValueW(buf, f"\\StringFileInfo\\{lang:04x}{cp:04x}\\{key}", ctypes.byref(sptr), ctypes.byref(sn)) and sn.value:
                text = ctypes.wstring_at(sptr, sn.value).strip("\x00 ").strip()
                if text and text not in ("0.0.0.0", "1.0.0.0"):
                    return text
    if ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(n)) and n.value >= 52:
        f = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint32 * 13)).contents
        nums = (f[4] >> 16, f[4] & 0xFFFF, f[5] >> 16, f[5] & 0xFFFF)
        if any(nums) and nums != (1, 0, 0, 0):
            return ".".join(map(str, nums))
    return ""


def tidy_version(v):
    """"2.1.1+137ae7ce3bf3..." -> "2.1.1+137ae7c"; ".0.1.5664-2df3434" -> "0.1.5664-2df3434"."""
    v = v.strip().lstrip(".")
    return re.sub(r"([+-])([0-9a-f]{7})[0-9a-f]{5,}$", r"\1\2", v)


def emulator_version(program, system=None):
    """What version an emulator is, from the best place there is: the release Ultra Front End installed, the version in
    the program, Windows' list of installed apps (winget, read with the daily update check), a build code in its folder's
    name, or when the program was built."""
    try:
        stamp = os.path.getmtime(program)
    except OSError:
        return ""
    key = (os.path.normcase(program), stamp)
    if key in EMU_VERSIONS:
        return EMU_VERSIONS[key]
    v = ""
    versions = load("emu-versions.json", {})
    for name in GITHUB_EMUS:
        rec = versions.get(name) or {}
        if rec.get("folder") and under(program, rec["folder"]):
            v = rec.get("tag") or (f"build of {rec['published'][:10]}" if rec.get("published") else "")
            break
    v = v or tidy_version(exe_version(program))
    if not v and system:
        package = (EMU_INSTALL.get(system) or (None, ""))[1]
        v = (EMU_UPDATES.get("installed") or {}).get(package, "")
    if not v:  # "eglantine-windows-x86_64-ec667e25f9ab...", "Dolphin-2609a" (its program is a folder further in): the build in the folder's name
        here = os.path.dirname(program)
        for folder in (os.path.basename(here), os.path.basename(os.path.dirname(here))):
            m = re.search(r"[-_ ]v?(\d+(?:\.\d+)+[\w.-]*|\d{3,6}[a-z]?|[0-9a-f]{7,40})$", folder, re.I)
            if m and not re.search(r"x86|x64|win(32|64)|_[0-9a-z]{13}$", m.group(0), re.I):  # (not "x86_64", nor a Windows package's publisher code)
                code = m.group(1)
                v = f"build {code[:7]}" if re.fullmatch(r"[0-9a-f]{7,40}", code, re.I) and re.search(r"[a-f]", code, re.I) and len(code) >= 7 and not re.fullmatch(r"\d{3,6}[a-z]?", code) else code
                break
    v = v or time.strftime("build of %d %b %Y", time.localtime(stamp))
    EMU_VERSIONS[key] = v
    return v


def winget_installed(ids):
    """{package id: installed version} from winget's list, for the emulators that don't say their version themselves."""
    winget = shutil.which("winget")
    if not winget or not ids:
        return {}
    r = subprocess.run([winget, "list", "--source", "winget", "--accept-source-agreements", "--disable-interactivity"],
                       capture_output=True, timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = {}
    for line in r.stdout.decode("utf-8", "replace").splitlines():
        words = line.split()
        for i, w in enumerate(words):
            if w in ids and len(words) > i + 1 and re.match(r"^[<>]?[0-9v]", words[i + 1]):
                out[w] = words[i + 1].lstrip("<>")
    return out


def watch_emulator_updates():
    """Once a day: look for newer emulators. Downloaded ones update by themselves while nothing is running; ones with an
    installer wait for a press in Settings › Systems (their installers may ask Windows for permission)."""
    time.sleep(300)  # after start-up, an update of the app itself, and the first scans
    wait_for_setup()
    while True:
        try:
            if time.time() - (load("emu-versions.json", {}).get("_checked") or 0) > 86400 or not EMU_UPDATES["checked"]:
                with EMU_UPDATE_LOCK:
                    check_emulator_updates()
            if EMU_UPDATES["github"] and not update_busy() and not any(j["state"] in ("waiting", "installing") for j in QUEUE["jobs"]):
                queue_emulator_updates([n for n, i in EMU_UPDATES["github"].items() if CANCELLED_UPDATES.get(n) != i.get("to") and not emulator_running(i["folder"])])
        except Exception:
            log_error()
        time.sleep(1800)


def job_for(system):
    return next((j for j in reversed(QUEUE["jobs"]) if system in j["systems"]), None)


def job_info(job):
    """What the page shows of a job: its state, and while installing its stage and progress (None: not known)."""
    live = {k: job.get(k) for k in ("stage", "progress", "done", "total")} if job["state"] == "installing" else {}
    return {"id": job["id"], "state": job["state"], "error": job["error"], **live}


def queue_view():
    """Every job of this session, in order. kind: update, launcher, extra or emulator; cancellable: it can be cancelled now (a
    waiting job always; a running one only while it downloads); finished: when it ended (0: not yet)."""
    return {"jobs": [{"emulator": j["emulator"], "systems": j["systems"], "update": j.get("update") or "", **job_info(j),
                      "kind": "update" if j.get("update") else "launcher" if j.get("launcher") else "extra" if j.get("extra") else "emulator",
                      "version": j.get("version") or "", "finished": j.get("finished") or 0,
                      "cancellable": j["state"] == "waiting" or bool(j.get("cancellable") and not j.get("cancel")), "cancelling": bool(j.get("cancel"))} for j in QUEUE["jobs"]],
            "busy": any(j["state"] in ("waiting", "installing") for j in QUEUE["jobs"]), "batch": QUEUE["batch"]}


# --- extras: optional tools, installed through the same queue (Settings › General and the setup guide)
PRESENTMON_REPO = "GameTechDev/PresentMon"
PERF_LOG_USERS = "S-1-5-32-559"  # Performance Log Users, by SID: its name depends on Windows' language
TOKEN_GROUPS = [None]  # this process's groups don't change until the user signs in again


def install_presentmon():
    """Intel's PresentMon console program (one exe) from its own GitHub releases into data/tools, for the performance overlay's FPS."""
    rel = http_json(f"https://api.github.com/repos/{PRESENTMON_REPO}/releases/latest", timeout=30)
    asset = next((a for a in rel.get("assets", []) if re.fullmatch(r"PresentMon-[0-9.]+-x64\.exe", a.get("name", ""))), None)
    if not asset:
        raise ValueError(T("PresentMon has no Windows download right now. Try again later."))
    url, digest = asset["browser_download_url"], str(asset.get("digest") or "").lower()
    if not on_project(url, PRESENTMON_REPO):
        raise ValueError(T("PresentMon's download isn't on its own project"))
    if not digest.startswith("sha256:"):  # a lone exe: never kept without GitHub's checksum
        raise ValueError(T("PresentMon's download has no checksum to check it against. Try again later."))
    folder = os.path.join(DATA, "tools")
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, asset["name"])
    part = target + ".part"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=120) as response, open(part, "wb") as output:
            copy_progress(response, output, asset.get("size") or 0)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    job_progress(N("Setting up"))
    with open(part, "rb") as f:
        head = f.read(2)
    if head != b"MZ" or file_sha256(part) != digest[7:] or (asset.get("size") and os.path.getsize(part) != asset["size"]):
        os.remove(part)
        raise ValueError(T("The PresentMon download was damaged. Try again."))
    os.replace(part, target)
    for old in glob.glob(os.path.join(folder, "PresentMon*.exe")):  # older versions: the overlay uses the newest anyway
        if os.path.normcase(old) != os.path.normcase(target):
            try:
                os.remove(old)
            except OSError:
                pass
    return target


def remove_presentmon():
    import hud
    hud.MODE[0] = "off"  # its row goes with it, so nothing could turn the overlay off again
    store("hud.json", {"mode": "off"})
    hud.stop()
    time.sleep(0.5)
    for exe in glob.glob(os.path.join(DATA, "tools", "PresentMon*.exe")):
        os.remove(exe)


def token_groups():
    """This process's group SIDs, from whoami (read only)."""
    if TOKEN_GROUPS[0] is None:
        try:
            out = subprocess.run(["whoami", "/groups", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace", timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            TOKEN_GROUPS[0] = set(re.findall(r"S-1-[0-9-]+", out))
        except (OSError, subprocess.TimeoutExpired):
            return set()
    return TOKEN_GROUPS[0]


def perf_group_name():
    """Performance Log Users' name on this PC, looked up from its SID."""
    import ctypes
    import ctypes.wintypes as W
    adv, kernel = ctypes.WinDLL("advapi32"), ctypes.WinDLL("kernel32")
    adv.ConvertStringSidToSidW.argtypes = [W.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    adv.LookupAccountSidW.argtypes = [W.LPCWSTR, ctypes.c_void_p, W.LPWSTR, ctypes.POINTER(W.DWORD), W.LPWSTR, ctypes.POINTER(W.DWORD), ctypes.POINTER(W.DWORD)]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    sid = ctypes.c_void_p()
    if not adv.ConvertStringSidToSidW(PERF_LOG_USERS, ctypes.byref(sid)):
        return "Performance Log Users"
    try:
        name, domain, n, d, use = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256), W.DWORD(256), W.DWORD(256), W.DWORD()
        ok = adv.LookupAccountSidW(None, sid, name, ctypes.byref(n), domain, ctypes.byref(d), ctypes.byref(use))
        return name.value if ok and name.value else "Performance Log Users"
    finally:
        kernel.LocalFree(sid)


def account_name():
    return f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".lstrip("\\")


def account_in_group(group):
    """Whether this account is in a local group now, signed in again or not (read only: NetUserGetLocalGroups)."""
    import ctypes
    import ctypes.wintypes as W
    net = ctypes.WinDLL("netapi32")
    net.NetUserGetLocalGroups.argtypes = [W.LPCWSTR, W.LPCWSTR, W.DWORD, W.DWORD, ctypes.POINTER(ctypes.c_void_p), W.DWORD, ctypes.POINTER(W.DWORD), ctypes.POINTER(W.DWORD)]
    net.NetApiBufferFree.argtypes = [ctypes.c_void_p]
    buf, read, total = ctypes.c_void_p(), W.DWORD(), W.DWORD()
    if net.NetUserGetLocalGroups(None, account_name(), 0, 1, ctypes.byref(buf), 0xFFFFFFFF, ctypes.byref(read), ctypes.byref(total)):  # 1: LG_INCLUDE_INDIRECT
        return False
    try:
        names = ctypes.cast(buf, ctypes.POINTER(ctypes.c_wchar_p))
        return any((names[i] or "").lower() == group.lower() for i in range(read.value))
    finally:
        net.NetApiBufferFree(buf)


def presentmon_rights():
    """PresentMon reads frame data as an administrator or a member of Performance Log Users: 'ready', 'signout' (added, but
    this sign-in doesn't have it yet) or 'needed'."""
    groups = token_groups()
    if PERF_LOG_USERS in groups or "S-1-16-12288" in groups or "S-1-16-16384" in groups:  # in the group, or running elevated (high or system level)
        return "ready"
    try:
        return "signout" if account_in_group(perf_group_name()) else "needed"
    except (OSError, AttributeError):
        return "needed"


def run_elevated(program, params, wait=120000):
    """Run a program through Windows' administrator prompt (UAC), hidden, and wait for it: its exit code."""
    import ctypes
    import ctypes.wintypes as W

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", W.DWORD), ("fMask", W.ULONG), ("hwnd", W.HWND), ("lpVerb", W.LPCWSTR), ("lpFile", W.LPCWSTR), ("lpParameters", W.LPCWSTR),
                    ("lpDirectory", W.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", W.HINSTANCE), ("lpIDList", ctypes.c_void_p), ("lpClass", W.LPCWSTR),
                    ("hkeyClass", W.HKEY), ("dwHotKey", W.DWORD), ("hIcon", W.HANDLE), ("hProcess", W.HANDLE)]
    shell, kernel = ctypes.WinDLL("shell32", use_last_error=True), ctypes.WinDLL("kernel32")
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(Info)]
    kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    kernel.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    info = Info(cbSize=ctypes.sizeof(Info), fMask=0x40 | 0x100, lpVerb="runas", lpFile=program, lpParameters=params, nShow=0)  # NOCLOSEPROCESS | NOASYNC, hidden
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        if ctypes.get_last_error() == 1223:
            raise ValueError(T("Windows' permission prompt was cancelled"))
        raise ValueError(T("Windows' permission prompt couldn't open"))
    code = W.DWORD(1)
    try:
        kernel.WaitForSingleObject(info.hProcess, wait)
        kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    finally:
        kernel.CloseHandle(info.hProcess)
    return code.value


# ---------- signing in to Windows automatically (an option: the setup guide's start-up step and Settings > General) ----------
# The app never sees a password. An account without one is set up here; for one with a password, Windows' own User
# Accounts window (netplwiz) asks for it and keeps it encrypted. Either way waking from sleep stops asking too.
WINLOGON = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"


def my_sign_in_names():
    """The names Windows may use for this account in its auto sign-in setting: the account name, its Microsoft account
    email (netplwiz writes that for a Microsoft account) and its work or school sign-in (UPN). Lower case."""
    import ctypes
    import winreg
    names = {os.environ.get("USERNAME", "").lower()}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\IdentityCRL\UserExtendedProperties") as k:
            i = 0
            while True:
                try:
                    names.add(winreg.EnumKey(k, i).lower())
                except OSError:
                    break
                i += 1
    except OSError:
        pass
    try:
        sec = ctypes.WinDLL("secur32")
        size = ctypes.c_ulong(512)
        buf = ctypes.create_unicode_buffer(512)
        if sec.GetUserNameExW(8, buf, ctypes.byref(size)):  # NameUserPrincipal
            names.add(buf.value.lower())
    except (OSError, AttributeError):
        pass
    names.discard("")
    return names


def autologon_view():
    """Read only: whether Windows signs this account in by itself, or another one."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, WINLOGON) as k:
            def get(name):
                try:
                    return str(winreg.QueryValueEx(k, name)[0])
                except OSError:
                    return ""
            on, user = get("AutoAdminLogon") == "1", get("DefaultUserName")
    except OSError:
        return {"available": False}
    mine = bool(user) and user.split("\\")[-1].lower() in my_sign_in_names()
    return {"available": True, "on": on and mine, "other": user if on and user and not mine else "", "user": os.environ.get("USERNAME", "")}


def blank_password():
    """Whether this account has no password: True, False, or None when it can't tell. Asked once, only when the option is
    turned on: Windows answers a blank-password sign-in with 'account restriction' (1327) or lets it in when there's none,
    and 'wrong password' (1326) when there is one."""
    import ctypes
    import ctypes.wintypes as W
    adv, k32 = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32")
    adv.LogonUserW.argtypes = [W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, W.DWORD, W.DWORD, ctypes.POINTER(W.HANDLE)]
    k32.CloseHandle.argtypes = [W.HANDLE]
    token = W.HANDLE()
    if adv.LogonUserW(os.environ.get("USERNAME", ""), ".", "", 2, 0, ctypes.byref(token)):  # LOGON32_LOGON_INTERACTIVE
        k32.CloseHandle(token)
        return True
    err = ctypes.get_last_error()
    return True if err == 1327 else False if err == 1326 else None


def ps_text(text):
    """A string for the administrator script, passed as data (base64) so no name can break out of it."""
    return "([Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('" + base64.b64encode(str(text).encode("utf-16-le")).decode() + "')))"


AUTOLOGON_HEAD = r"""$ErrorActionPreference = 'Stop'
trap { exit 1 }
$w = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$d = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\PasswordLess\Device'
$keep = 'HKLM:\SOFTWARE\Ultra Front End'
function Get-Value($key, $name) { $v = Get-ItemProperty $key -Name $name -ErrorAction SilentlyContinue; if ($v) { $v.$name } }
function Set-Wake($lock) {  # asking for the sign-in on wake, in every power plan (a laptop's modes switch plans)
  $plans = (powercfg /list | Select-String '[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}' -AllMatches).Matches.Value | Select-Object -Unique
  foreach ($g in $plans) { powercfg /setacvalueindex $g SUB_NONE CONSOLELOCK $lock; powercfg /setdcvalueindex $g SUB_NONE CONSOLELOCK $lock }
  powercfg /setactive SCHEME_CURRENT
}
function Hello-Off {  # 'only allow Windows Hello sign-in' hides netplwiz's tick box: noted first, so it can be put back
  if (-not (Test-Path $keep)) { New-Item $keep -Force | Out-Null }
  if ($null -eq (Get-Value $keep 'HelloBefore')) { Set-ItemProperty $keep HelloBefore ([string](Get-Value $d 'DevicePasswordLessBuildVersion')) -Type String }
  if (-not (Test-Path $d)) { New-Item $d -Force | Out-Null }
  Set-ItemProperty $d DevicePasswordLessBuildVersion 0 -Type DWord
}
function Hello-Back {
  $b = Get-Value $keep 'HelloBefore'
  if ($null -eq $b) { return }
  if ($b -eq '') { Remove-ItemProperty $d DevicePasswordLessBuildVersion -ErrorAction SilentlyContinue }
  else { Set-ItemProperty $d DevicePasswordLessBuildVersion ([int]$b) -Type DWord }
  Remove-ItemProperty $keep HelloBefore
}
"""
AUTOLOGON_FORGET = r"""
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices;
public static class UfeLsa {
  [StructLayout(LayoutKind.Sequential)] struct U { public ushort Length; public ushort MaximumLength; public IntPtr Buffer; }
  [StructLayout(LayoutKind.Sequential)] struct A { public int Length; public IntPtr RootDirectory; public IntPtr ObjectName; public uint Attributes; public IntPtr SecurityDescriptor; public IntPtr SecurityQualityOfService; }
  [DllImport("advapi32.dll")] static extern uint LsaOpenPolicy(IntPtr system, ref A attributes, uint access, out IntPtr policy);
  [DllImport("advapi32.dll")] static extern uint LsaStorePrivateData(IntPtr policy, ref U key, IntPtr data);
  [DllImport("advapi32.dll")] static extern uint LsaClose(IntPtr policy);
  public static uint Forget(string name) {
    A a = new A(); a.Length = Marshal.SizeOf(typeof(A)); IntPtr policy;
    uint r = LsaOpenPolicy(IntPtr.Zero, ref a, 0x00F0FFF, out policy);
    if (r != 0) return r;
    U key = new U(); key.Buffer = Marshal.StringToHGlobalUni(name); key.Length = (ushort)(name.Length * 2); key.MaximumLength = (ushort)(key.Length + 2);
    try { return LsaStorePrivateData(policy, ref key, IntPtr.Zero); } finally { Marshal.FreeHGlobal(key.Buffer); LsaClose(policy); }
  }
}
'@
[void][UfeLsa]::Forget('DefaultPassword')
"""
AUTOLOGON_CANCELLED = 3  # the User Accounts window was closed without turning it on: everything was put back


def autologon_script(on, blank):
    """The administrator script: no file on disk, so nothing can swap it before Windows' prompt. The account is named as
    data: the person approving Windows' prompt can be a different administrator, so the script can't ask who it runs as."""
    user = os.environ.get("USERNAME", "")
    domain = os.environ.get("USERDOMAIN", "") or os.environ.get("COMPUTERNAME", "")
    head = AUTOLOGON_HEAD + f"$u = {ps_text(user)}\n$dom = {ps_text(domain)}\n"
    if not on:  # off: the saved sign-in goes too, wherever Windows kept it, whoever it was for
        return head + ("Set-ItemProperty $w AutoAdminLogon '0'\n"
                       "foreach ($n in 'DefaultPassword', 'AutoLogonCount') { Remove-ItemProperty $w $n -ErrorAction SilentlyContinue }\n"
                       + AUTOLOGON_FORGET + "Set-Wake 1\nHello-Back\nexit 0\n")
    if blank:
        return head + (AUTOLOGON_FORGET  # a password Windows keeps from another account's auto sign-in would be tried first
                       + "Set-ItemProperty $w DefaultUserName $u\n"
                       "Set-ItemProperty $w DefaultDomainName $dom\n"
                       "Set-ItemProperty $w DefaultPassword ''\n"
                       "Remove-ItemProperty $w AutoLogonCount -ErrorAction SilentlyContinue\n"  # it would turn itself off after that many
                       "Set-ItemProperty $w AutoAdminLogon '1'\n"
                       "Set-Wake 0\nexit 0\n")
    # A password: Windows' User Accounts window asks for it. Waited for: done, the rest follows; closed, all is put back.
    return head + ("Hello-Off\n"
                   "$was = @{ on = (Get-Value $w 'AutoAdminLogon'); user = (Get-Value $w 'DefaultUserName'); dom = (Get-Value $w 'DefaultDomainName') }\n"
                   "if ($was.on -ne '1') { Set-ItemProperty $w DefaultUserName $u; Set-ItemProperty $w DefaultDomainName $dom }  # its name box starts on this account\n"
                   "$p = Start-Process \"$env:SystemRoot\\System32\\netplwiz.exe\" -PassThru\n"
                   "$p.WaitForExit()\n"
                   "$now = @{ on = (Get-Value $w 'AutoAdminLogon'); user = (Get-Value $w 'DefaultUserName') }\n"
                   "if ($now.on -eq '1' -and ($was.on -ne '1' -or $now.user -ne $was.user)) {\n"
                   "  Remove-ItemProperty $w AutoLogonCount -ErrorAction SilentlyContinue\n"
                   "  Set-Wake 0\n  exit 0\n}\n"
                   "if ($was.on -ne '1') {\n"
                   "  foreach ($n in 'user', 'dom') { $name = @{ user = 'DefaultUserName'; dom = 'DefaultDomainName' }[$n]\n"
                   "    if ($null -eq $was[$n]) { Remove-ItemProperty $w $name -ErrorAction SilentlyContinue } else { Set-ItemProperty $w $name $was[$n] } }\n"
                   "}\n"
                   f"Hello-Back\nexit {AUTOLOGON_CANCELLED}\n")


def set_autologon(on):
    """Turn signing in automatically on or off, after Windows' administrator prompt: 'on', 'off', or 'cancelled' when
    Windows' User Accounts window was closed without turning it on."""
    blank = blank_password() if on else None
    powershell = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    encoded = base64.b64encode(autologon_script(on, blank).encode("utf-16-le")).decode()
    window = on and not blank
    if window:  # Windows opens it behind the fullscreen frontend
        bring_forward("netplwiz.exe", "User Accounts", timeout=90)
    code = run_elevated(powershell, f"-NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand {encoded}", wait=900000 if window else 120000)
    if window and code == AUTOLOGON_CANCELLED:
        return "cancelled"
    if code:
        raise ValueError(T("Windows couldn't change the sign-in setting"))
    return "on" if on else "off"


def bring_forward(exe, title="", timeout=10):
    """Bring a program's window in front of the fullscreen frontend once it shows (Windows opens it behind). By its .exe,
    or by its title when the program runs as another account (an administrator who approved the prompt) and can't be read."""
    import ctypes
    user32 = ctypes.WinDLL("user32")
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    FOCUS[0] += 1
    token = FOCUS[0]

    def run():
        deadline = time.time() + timeout
        while time.time() < deadline and FOCUS[0] == token:
            time.sleep(0.3)
            found = list(windows_of(exe)) or ([user32.FindWindowW("#32770", title)] if title else [])
            if found and found[0]:
                take_foreground(found[0])
                return
    threading.Thread(target=run, daemon=True).start()


def presentmon_permission():
    """Add this account to Performance Log Users: net localgroup, as administrator, after Windows' own prompt."""
    if presentmon_rights() != "needed":
        return
    net = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "net.exe")
    code = run_elevated(net, f'localgroup "{perf_group_name()}" "{account_name()}" /add')
    if code and presentmon_rights() == "needed":  # (2 is also 'already a member')
        raise ValueError(T("Windows couldn't add you to Performance Log Users (code {code})", code=code))


# ---------- recording: the app's own copy of FFmpeg, fetched into data/tools ----------
# FFmpeg's official Windows builds (BtbN/FFmpeg-Builds, linked from ffmpeg.org): the LGPL "shared" edition of the newest
# stable version, about 80 MB, checked against GitHub's checksum. Only ffmpeg.exe and its DLLs are kept.
RECORDER_REPO = "BtbN/FFmpeg-Builds"
RECORDER_DIR = os.path.join(DATA, "tools", "ffmpeg")


def own_ffmpeg():
    exe = os.path.join(RECORDER_DIR, "ffmpeg.exe")
    return exe if os.path.isfile(exe) else ""


def install_recorder():
    import zipfile
    rel = http_json(f"https://api.github.com/repos/{RECORDER_REPO}/releases/latest", timeout=30)
    pick = None
    for a in rel.get("assets", []):
        m = re.fullmatch(r"ffmpeg-n(\d+(?:\.\d+)*)-latest-win64-lgpl-shared-[\d.]+\.zip", a.get("name", ""))
        if m and (not pick or version_key(m.group(1)) > version_key(pick[0])):
            pick = (m.group(1), a)
    if not pick:
        raise ValueError(T("FFmpeg has no Windows download right now. Try again later."))
    asset = pick[1]
    url, digest = asset["browser_download_url"], str(asset.get("digest") or "").lower()
    if not on_project(url, RECORDER_REPO) or not digest.startswith("sha256:"):
        raise ValueError(T("FFmpeg's download couldn't be checked. Try again later."))
    os.makedirs(os.path.dirname(RECORDER_DIR), exist_ok=True)
    part = RECORDER_DIR + ".zip.part"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=120) as response, open(part, "wb") as output:
            copy_progress(response, output, asset.get("size") or 0)
        job_progress(N("Setting up"))
        if file_sha256(part) != digest[7:]:
            raise ValueError(T("The FFmpeg download was damaged. Try again."))
        fresh = RECORDER_DIR + ".new"
        shutil.rmtree(fresh, ignore_errors=True)
        os.makedirs(fresh)
        with zipfile.ZipFile(part) as z:
            for name in z.namelist():  # only the program and the libraries it needs, never paths from the archive
                base = name.rsplit("/", 1)[-1]
                if "/bin/" in name and re.fullmatch(r"ffmpeg\.exe|[\w.-]+\.dll", base, re.I):
                    with z.open(name) as src, open(os.path.join(fresh, base), "wb") as dst:
                        shutil.copyfileobj(src, dst)
        exe = os.path.join(fresh, "ffmpeg.exe")
        if not os.path.isfile(exe) or subprocess.run([exe, "-hide_banner", "-version"], capture_output=True, timeout=30).returncode:
            raise ValueError(T("FFmpeg didn't start. Try again."))
        shutil.rmtree(RECORDER_DIR, ignore_errors=True)
        os.replace(fresh, RECORDER_DIR)
        ENCODER[0] = None  # look for the best encoder again with this copy
    finally:
        try:
            os.remove(part)
        except OSError:
            pass
    return own_ffmpeg()


def remove_recorder():
    if RECORD["proc"]:
        raise ValueError(T("Stop the recording first"))
    shutil.rmtree(RECORDER_DIR)
    ENCODER[0] = None


EXTRAS = {"presentmon": (N("Performance overlay"), install_presentmon, remove_presentmon),  # name: (what it's called, install, remove)
          "recorder": (N("Video recording"), install_recorder, remove_recorder)}


def queue_extra(name):
    with QUEUE_COND:
        if not any(j.get("extra") == name and j["state"] in ("waiting", "installing") for j in QUEUE["jobs"]):
            new_batch()
            QUEUE["next"] += 1
            QUEUE["jobs"].append({"id": QUEUE["next"], "emulator": Tv(EXTRAS[name][0]), "package": (name, "extra"), "systems": [], "extra": name, "state": "waiting", "error": ""})
    queue_install([])  # starts the worker if need be and wakes it


def extras_view():
    import hud
    exe = hud.presentmon(DATA)
    job = next((j for j in reversed(QUEUE["jobs"]) if j.get("extra") == "presentmon"), None)
    pm = {"installed": bool(exe), "version": (re.findall(r"\d+(?:\.\d+)+", os.path.basename(exe)) or [""])[0] if exe else "",
          "job": job_info(job) if job else None, "available": True}
    if exe:
        pm["rights"] = presentmon_rights()
        pm["mode"] = hud_mode()  # Off, Compact or Full: chosen in Settings
    rjob = next((j for j in reversed(QUEUE["jobs"]) if j.get("extra") == "recorder"), None)
    rec = {"installed": bool(own_ffmpeg()), "elsewhere": bool(not own_ffmpeg() and ffmpeg_path()), "job": job_info(rjob) if rjob else None, "available": True}
    return {"presentmon": pm, "recorder": rec}


def system_view(system, cfg, chosen):
    emu = cfg.get("emulators", {}).get(system, {}).get("path", "")
    package, job = emu_table().get(system), job_for(system)
    view = {"name": system, "group": SYSTEM_GROUP.get(system, "Other"), "chosen": system in chosen, "count": STATE["counts"].get(f"ROMs/{system}", 0),
            "emulator": os.path.basename(emu), "emulatorDir": os.path.dirname(emu) if emu else "",
            "emulatorVersion": emulator_version(emu, system) if emu else "", "install": package[0] if package and package[1] != "manual" else None,
            "recommended": emulator_for(system), "site": system_site(system), "steps": Tv(BIOS_STEPS[system]) if system in BIOS_STEPS else None,
            "job": job_info(job) if job else None}
    if system in chosen:  # (only these are looked through: hashing every console's folder would slow Settings down)
        view["bios"] = {**bios_state(system, bios_dir(cfg, system)), "note": APPLIED.get(system)}
    return view


# ---------------------------------------------------------------- HTTP
LAST_PING = [time.time()]


def page_version():
    """Changes when a page file changes, so an open frontend can refresh itself."""
    try:
        return max(int(os.path.getmtime(os.path.join(APP, n))) for n in ("app.js", "styles.css", "index.html", "quickaccess.js", "quickaccess.css"))
    except OSError:
        return 0


def read_clipboard():
    """The clipboard's text, or "" when it holds none."""
    import ctypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetClipboardData.restype = kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    for _ in range(10):  # another program may have it open for a moment
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise ValueError(T("The clipboard is busy. Try again."))
    try:
        handle = user32.GetClipboardData(13)  # CF_UNICODETEXT
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        try:
            return ctypes.wstring_at(pointer)[:4000] if pointer else ""
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def log_error():
    """An unexpected error in a request, kept in data/errors.log (the exe has no console to print to): the newest 200 KB."""
    import traceback
    try:
        path = os.path.join(DATA, "errors.log")
        if os.path.exists(path) and os.path.getsize(path) > 200_000:
            os.replace(path, path + ".old")
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
    except OSError:
        pass


class Handler(SimpleHTTPRequestHandler):
    timeout = 30  # a client that stops mid-request gives its thread back (long polls wait in our code, not on the socket)

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=APP, **kw)

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", getattr(self, "cache", "no-store"))
        # Never inside another page: frame-ancestors for current browsers, X-Frame-Options for old ones
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        super().end_headers()

    def revalidate(self, f, immutable=False):
        """Images and the app's own files can be kept by the page: it asks again each time, and an unchanged file
        costs a 304 instead of being read and sent again. An address that changes whenever its file does (immutable)
        isn't asked about again at all."""
        st = os.stat(f)
        self.cache, self.etag = "max-age=31536000, immutable" if immutable else "no-cache", f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if self.etag not in self.headers.get("If-None-Match", ""):
            return False
        self.send_response(304)
        self.send_header("ETag", self.etag)
        self.end_headers()
        return True

    def local_host(self):
        # Blocks DNS-rebinding: only answer requests addressed to this machine.
        return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def reply(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_lang(self):
        """The page's dictionary as a script it loads before its own (index.html): window.L10N = {lang, dict}. The language asked
        for, else Windows' display language; "ui" (the in-game menu) is the one the page shows."""
        want = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("l") or [""])[0]
        lang = UI_LANG[0] if want == "ui" else want if want in LANGS + ("xx",) else windows_language()
        UI_LANG[0] = lang
        body = ("window.L10N = " + json.dumps({"lang": lang, "dict": lang_dict(lang) if lang in LANGS else {}}).replace("</", "<\\/") + ";\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_path(self, f):
        """A file from disk, with byte ranges so recordings can be scrubbed."""
        ctype = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
                 ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime", ".mkv": "video/x-matroska"}.get(os.path.splitext(f)[1].lower(), "application/octet-stream")
        if ctype.startswith("image/") and self.revalidate(f):  # not videos: they're big, and seeking asks for ranges
            return
        size = os.path.getsize(f)
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
        start, end = 0, size - 1
        if m and (m.group(1) or m.group(2)):
            start, end = (int(m.group(1)), min(int(m.group(2) or size - 1), size - 1)) if m.group(1) else (max(0, size - int(m.group(2))), size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                return self.end_headers()
        self.send_response(206 if m and (m.group(1) or m.group(2)) else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        if self.etag:
            self.send_header("ETag", self.etag)
        self.send_header("Content-Length", str(end - start + 1))
        if m and (m.group(1) or m.group(2)):
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(f, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = fh.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (ConnectionError, OSError):
                pass  # the player moved on (seeking closes the old request)

    def do_HEAD(self):
        if not self.local_host():
            return self.send_error(403)
        return super().do_HEAD()

    def do_GET(self):
        try:
            return self.handle_get()
        except (ConnectionError, TimeoutError):
            pass
        except Exception as e:  # a bug in one route: still an answer the page can show, not a dropped connection
            log_error()
            try:
                return self.reply({"error": T("Something went wrong ({error})", error=f"{type(e).__name__}: {e}")}, 500)
            except OSError:
                pass

    def handle_get(self):
        self.cache, self.etag = "no-store", None
        if "\x00" in urllib.parse.unquote(self.path):
            return self.send_error(404)
        if not self.local_host():
            return self.send_error(403)
        path = urllib.parse.urlparse(self.path).path
        # Another website's page can't use the API through its own requests (an image tag or fetch to this address): it
        # could use your accounts' keys. Its pings are answered and change nothing.
        cross = self.headers.get("Sec-Fetch-Site", "") in ("cross-site", "same-site")
        if cross and path.startswith("/api/") and path != "/api/ping":
            return self.send_error(403)
        lang = self.headers.get("X-Lang", "")
        if lang in LANGS or lang == "xx":  # the page's language, for what the helper words for it
            UI_LANG[0] = lang
        if path == "/api/lang.js":
            return self.send_lang()
        LAST_PING[0] = time.time()
        if path.startswith("/api/") and path not in LOCKED_GET and profile_locked():
            return self.reply(locked_reply(), 423)
        if path == "/api/library":
            if not STATE["scanned"]:
                scan(only_if_never=True)
            return self.reply({"games": public_games(), "errors": STATE["errors"], "scanned": STATE["scanned"], "accountToasts": account_toasts(),
                               "accountErrors": [f"{l}: {p['text']}" for l, p in STATE["problems"].items() if l in ("Steam account", "Epic account")]})
        if path == "/api/filters":
            return self.reply({"filters": saved_filters()})
        if path == "/api/settings":
            return self.reply(settings_view())
        if path == "/api/systems/queue":
            return self.reply(queue_view())
        if path == "/api/pad":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                after = int((q.get("after") or ["0"])[0])
            except ValueError:
                after = 0
            r = pad_wait(after, bool(q.get("overlay")))
            return self.reply({**r, "map": overlay_pad_map()} if q.get("overlay") else r)  # the in-game menu: the played game's buttons
        if path == "/api/ping":
            return self.reply({"ok": True, "scanned": STATE["scanned"], "page": page_version(), "build": BUILD, "pid": os.getpid(), "root": ROOT,
                               "version": VERSION, "scan": scan_progress(), "work": None if profile_locked() else work_view(), "profile": PROFILE["id"], "locked": profile_locked()})  # (no game names behind a lock)
        if path == "/api/scan":  # polled quickly while a scan is under way, for its progress window
            return self.reply({**scan_progress(), "scanned": STATE["scanned"]})
        if path == "/api/profile":
            return self.reply(profile())
        if path == "/api/profiles":
            return self.reply(profiles_view())
        if path == "/api/avatar":  # ?id: that profile's picture (empty: the first profile's), else the one in use
            pid = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query, keep_blank_values=True).get("id") or [PROFILE["id"]])[0]
            pic = glob.glob(os.path.join(profile_folder(pid), "avatar.*")) if not pid or pid in profile_ids() else []
            if not pic:
                return self.send_error(404)
            if self.revalidate(pic[0]):
                return
            with open(pic[0], "rb") as fh:
                data = fh.read()
            ext = os.path.splitext(pic[0])[1].lower().lstrip(".")
            self.send_response(200)
            self.send_header("Content-Type", {"jpg": "image/jpeg", "jpeg": "image/jpeg"}.get(ext, f"image/{ext}"))
            self.send_header("ETag", self.etag)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        if path == "/api/overlay":  # ?tip: the menu page itself, which shows a game's once-only tip
            return self.reply(overlay_state(tip="tip" in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query, keep_blank_values=True)))
        if path == "/api/overlay/wake":  # the overlay program, waiting to be shown or hidden
            want = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("want") or ["open"])[0]
            return self.reply(overlay_wake("hide" if want == "hide" else "open"))
        if path == "/api/nowplaying":
            return self.reply(now_playing())
        if path == "/api/nowplaying/art":
            if not NP_ART["data"] or not NP_ART["type"].startswith("image/"):
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", NP_ART["type"])
            self.send_header("Cache-Control", "max-age=86400")  # its address changes with the picture
            self.send_header("Content-Length", str(len(NP_ART["data"])))
            self.end_headers()
            return self.wfile.write(NP_ART["data"])
        if path == "/api/spawn/next":
            return self.reply(spawn_next())
        if path == "/api/qa":  # Quick Access: sound outputs, controllers, Wi-Fi, notifications, brightness
            return self.reply(qa_view())
        if path == "/api/gamedisplay":
            gid_ = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]
            return self.reply({"modes": (display_view() or {}).get("modes", []), "set": load(GAME_DISPLAY, {}).get(gid_)})
        if path == "/api/wake":  # read only: the devices that can wake this PC
            return self.reply(wake_devices())
        if path == "/api/launchopts":  # read only: changed by POST /api/launchopts
            return self.reply(launch_opts_view((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]))
        if path == "/api/sidebyside":  # read only: changed by POST /api/sidebyside, started by POST /api/sidebyside/start
            return self.reply(sbs_view((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]))
        if path == "/api/padraw":
            return self.reply({"hex": PAD_RAW[0].hex(), "age": time.time() - PAD_RAW[1], "battery": PAD_BATTERY[0] if time.time() - PAD_RAW[1] < 60 else None})
        if path == "/api/xinput":  # the controller tester, when the browser can't see an Xbox pad (Steam Input can hide it)
            keys = ("buttons", "lt", "rt", "lx", "ly", "rx", "ry")
            return self.reply({"pads": [{"slot": i, **dict(zip(keys, v[1:]))} for i, v in sorted(XSTATE.items()) if time.time() - v[0] < 2]})
        if path == "/api/launching":
            gid_ = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]
            exited = gid_ in EXITED_EARLY and gid_ not in LAUNCHING
            EXITED_EARLY.discard(gid_) if exited else None
            return self.reply({"waiting": gid_ in LAUNCHING, "exited": exited})
        if path == "/api/volume":
            try:
                return self.reply(audio_volume())
            except OSError:
                return self.reply({"volume": None, "muted": False})
        if path == "/api/game/players":
            g = STATE["byId"].get((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]) or {}
            try:
                return self.reply({"players": steam_players(g["appid"]) if g.get("appid") else None})
            except (OSError, ValueError):
                return self.reply({"players": None})
        if path == "/api/hud":
            import hud
            return self.reply({"mode": hud_mode(), "fps": bool(hud.presentmon(DATA))})  # the overlay is an extra: shown once PresentMon is in data/tools
        if path == "/api/update":
            return self.reply(update_view())
        if path == "/api/running":
            paused = paused_games()
            return self.reply({"games": list(dict.fromkeys([*RUN_NOW, *paused])), "folders": len(RUN_DIRS[1]), "paused": list(paused),
                               "quick": load(QUICK_GAMES, [])})
        if path == "/api/stats/year":  # ?y=2026: the Play Stats "Your year" view (no y: this year)
            y = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("y") or [""])[0]
            if y and not (y.isascii() and y.isdigit() and YEAR_RANGE[0] <= int(y) <= YEAR_RANGE[1]):
                return self.reply({"error": T("Not a year this can show")}, 400)
            return self.reply(year_view(int(y) if y else None))
        if path == "/api/downloads":
            return self.reply({"items": steam_downloads()})
        if path == "/api/windows":  # Settings > About > Windows and drivers
            return self.reply(windows_view())
        if path == "/api/friends":  # Steam friends, then Epic friends (each platform's own list; one failing doesn't hide the other)
            items, error = [], ""
            try:
                items = [{**f, "platform": "Steam"} for f in steam_friends()]
            except ValueError as e:
                error = str(e)
            except OSError:
                error = T("Couldn't reach Steam. Check your connection.")
            try:
                items += epic_friends()
            except (OSError, ValueError, KeyError):
                pass
            return self.reply({"items": items, **({"error": error} if error and not items else {})})
        if path == "/api/unpack":
            gid_ = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]
            return self.reply({"unpacking": gid_ in UNPACKING, "error": UNPACK_ERRORS.get(gid_, "")})
        if path == "/api/hero":
            g = STATE["byId"].get((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0])
            if not g:
                return self.reply({"hero": ""})
            still, anim = animated_hero(g)
            return self.reply({"hero": still, "heroAnim": anim} if still else {"hero": hero_local(g, hero_for(g))})
        if path == "/api/heroimg":
            g = STATE["byId"].get((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0])
            f = g and os.path.join(HERO_IMG, safe_name(g["id"]) + ".jpg")
            return self.send_path(f) if f and os.path.isfile(f) else self.send_error(404)
        if path == "/api/wishlist":
            fresh = wishlist_deals(seen_now=True)
            return self.reply({**wishlist(), "fresh": fresh})
        if path == "/api/wishlist/deals":  # for the Store button's dot: looks, notes nothing
            listed = wishlist()  # "has": whether the Store shows a Wishlist tab (kept when a list couldn't be fetched)
            return self.reply({"new": len(wishlist_deals()), "has": bool(listed["items"]) or listed["error"].startswith("Couldn't")})
        if path == "/api/storegame":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            return self.reply(store_game_named(q["name"][0]) if q.get("name") else store_game((q.get("appid") or [""])[0]))
        if path == "/api/priceart":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            return self.reply(price_art((q.get("name") or [""])[0]))
        if path == "/api/saves":  # a PC game's Save backups page: where its saves are and its backups (reads only)
            return self.reply(save_view((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]))
        if path == "/api/saves/settings":
            return self.reply(save_settings_view())
        if path == "/api/homeapp":  # Settings › General › Windows full-screen mode home app: the checklist (reads only)
            return self.reply(home_app_view())
        if path == "/api/discover":
            return self.reply(discover())
        if path == "/api/calendar":
            return self.reply(release_calendar())
        if path == "/api/prices":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("more"):
                return self.reply(more_deals(int(q["more"][0]) if q["more"][0].isdigit() else 0))
            if q.get("info"):  # (each shop's price is added fresh, not kept with the rest)
                return self.reply({**price_info(q["info"][0]), "shops": price_deals(q["info"][0])["deals"][:10]})
            if q.get("history"):
                return self.reply(price_history(q["history"][0]))
            if q.get("game"):
                return self.reply(price_deals(q["game"][0]))
            return self.reply(price_search(q["q"][0]) if q.get("q") else prices())
        if path == "/api/news":
            items, offline_now = all_news()
            return self.reply({"news": items, "offline": offline_now})
        if path == "/api/broker/next":  # the elevated install helper asking for work (it waits here up to 25 s)
            token = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("token") or [""])[0]
            if not BROKER["token"] or not secrets_equal(token, BROKER["token"]):
                return self.reply({"error": "Not the install helper"}, 403)
            with BROKER_COND:
                BROKER["seen"] = time.time()
                BROKER_COND.notify_all()
                BROKER_COND.wait_for(lambda: BROKER["jobs"], timeout=25)
                BROKER["seen"] = time.time()
                job = BROKER["jobs"].pop(0) if BROKER["jobs"] else {}
            return self.reply(job)
        if path == "/api/whatsnew":
            items, error = whats_new()
            return self.reply({"items": items, "error": error, "version": VERSION, "unseen": whats_new_unseen()})
        if path == "/api/whatsnew/unseen":  # for the News button's dot: no network
            return self.reply({"unseen": whats_new_unseen(), "version": VERSION})
        if path == "/api/game/achievements":
            g = STATE["byId"].get((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0])
            return self.reply({"achievements": quiet(POOL.submit(achievements, g), None) if g else None})
        if path == "/api/game/news":
            g = STATE["byId"].get((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0])
            return self.reply({"news": game_news(g) if g else []})
        if path == "/api/game":
            g = STATE["byId"].get((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0])
            if not g:
                return self.reply({"error": T("Game not found")}, 404)
            return self.reply(game_details(g))
        if path == "/api/bambu":
            return self.reply(bambu_view())
        if path == "/api/bambu/preview":
            try:
                f = bambu_preview()
            except Exception:
                log_error()
                f = None
            return self.send_path(f) if f else self.send_error(404)
        if path in ("/api/themes/cached", "/api/themes/file"):  # ?id=: a saved theme song: whether it's there, or the file
            vid = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]
            f = theme_file(vid)
            if path.endswith("file"):
                return self.send_path(f) if f else self.send_error(404)
            return self.reply({"saved": bool(f), "state": THEME_JOBS.get(vid, "")})
        if path == "/api/youtube/search":  # ?q=: for add-ons (theme music)
            q = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("q") or [""])[0]
            try:
                return self.reply({"results": youtube_search(q)})
            except (urllib.error.URLError, ValueError, TimeoutError):
                return self.reply({"results": []})
        if path == "/api/addon-hud":
            return self.reply(hud_view())
        if path == "/api/addons":
            return self.reply({"addons": user_addons(), "folder": USER_ADDONS})
        if path == "/api/addons/files":  # ?dir=: the files in one of your add-ons' folders (its own songs, pictures)
            d = os.path.basename((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("dir") or [""])[0])
            folder = os.path.join(USER_ADDONS, d)
            ok = d not in ("", ".", "..") and os.path.isdir(folder)  # (".." would be the data folder)
            return self.reply({"files": sorted(os.listdir(folder)) if ok else []})
        if path == "/api/addons/file":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            f = user_addon_file((q.get("dir") or [""])[0], (q.get("f") or [""])[0])
            return self.send_path(f) if f else self.send_error(404)
        if path == "/api/album/presets":
            return self.reply({"screenshot": [{"id": k, "label": Tv(v[0])} for k, v in SHOT_PRESETS.items()],
                               "video": [{"id": k, "label": Tv(v[0])} for k, v in VIDEO_PRESETS.items()]})
        if path == "/api/album":
            return self.reply({"captures": album(), "still": True})
        if path in ("/api/album/file", "/api/album/thumb"):
            cid = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]
            f = album_file(cid) if path.endswith("file") else album_thumb(cid)
            return self.send_path(f) if f else self.send_error(404)
        if path.startswith("/api/still/"):  # a full-size frame cut from a trailer (still_make)
            name = path.rsplit("/", 1)[-1]
            f = os.path.join(STILL_DIR, name) if re.fullmatch(r"[A-Za-z0-9_-]{11}-[1-6]\.jpg", name) else ""
            if not f or not os.path.isfile(f):
                return self.send_error(404)
            return self.send_path(f)
        if path.startswith("/api/art/"):
            key = path.rsplit("/", 1)[-1]
            f = ART.get(key) or DETAIL_ART.get(key) or remote_art_file(key)
            if not f or not os.path.isfile(f):
                return self.send_error(404)
            # The address carries ?v=<the file's modified time>, so one that matches the file now names exactly this
            # content and can be kept for good; without it (or an old one) the page keeps asking, as before.
            v = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("v") or [""])[0]
            fixed = v == str(int(os.path.getmtime(f)))
            if key.endswith("--anim"):
                f = light_anim(f)  # only ever the light copy (a cover is offered as animated once it exists)
                if not f:
                    return self.send_error(404)
            if self.revalidate(f, fixed):
                return
            with open(f, "rb") as fh:
                data = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", {"png": "image/png", "webp": "image/webp", "gif": "image/gif"}.get(f.rsplit(".", 1)[-1].lower(), "image/jpeg"))
            self.send_header("ETag", self.etag)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        self.cache = "no-cache"  # the app's files: revalidated with Last-Modified, so an edit still shows on the next load
        return super().do_GET()

    def do_POST(self):
        self.cache = "no-store"
        # The custom header can't be sent cross-site without a CORS preflight, which we never approve.
        if not self.local_host() or self.headers.get("X-Frontend") != "1":
            return self.send_error(403)
        if self.headers.get("X-Lang", "") in LANGS + ("xx",):
            UI_LANG[0] = self.headers["X-Lang"]
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 <= size <= 1_000_000:
                self.close_connection = True  # the body isn't read, so this connection can't take another request
                raise ValueError(T("Bad Content-Length") if size < 0 else T("That request is too big"))
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
            except RecursionError:
                raise ValueError(T("Send a JSON object"))
            if not isinstance(body, dict):
                raise ValueError(T("Send a JSON object"))
            TEXT_FIELDS = ("id", "system", "provider", "key", "user", "code", "query", "url", "kind", "name", "profile", "action", "timezone", "avatar")
            if urllib.parse.urlparse(self.path).path != "/api/spawn/done" and any(  # (the window's spawn jobs have numbered ids)
                    k in body and body[k] is not None and not isinstance(body[k], str) for k in TEXT_FIELDS) or ("pid" in body and not isinstance(body["pid"], int)):
                raise ValueError(T("A field has the wrong type"))
            path = urllib.parse.urlparse(self.path).path
            if path not in LOCKED_POST and profile_locked():
                return self.reply(locked_reply(), 423)
            if path == "/api/spawn/done":
                spawn_done(body.get("id"), int(body.get("pid") or 0), str(body.get("error") or "")[:300])
                return self.reply({"ok": True})
            if path in ("/api/broker/out", "/api/broker/done"):  # the elevated install helper's output and result
                if not BROKER["token"] or not secrets_equal(str(body.get("token") or ""), BROKER["token"]):
                    return self.reply({"error": "Not the install helper"}, 403)
                with BROKER_COND:
                    BROKER["seen"] = time.time()
                    job = body.get("job")  # (numbers: the request check wants "id" and "code" to be text)
                    if path.endswith("out") and job in BROKER["out"]:
                        BROKER["out"][job].append(str(body.get("text") or ""))
                    elif path.endswith("done") and isinstance(job, int):
                        BROKER["done"][job] = int(body.get("exit") or 0)
                    BROKER_COND.notify_all()
                return self.reply({"ok": True})
            if path == "/api/padmap":  # the page's button assignments, for the in-game menu
                pad_map_set(body.get("map"))
                page_look_set(body.get("scale"), body.get("sound"))  # (and its UI scale and sounds, for the in-game menu's look)
                import hud
                hud.accent_set(body.get("accent"))  # (the page's accent colour, for the on-screen display)
                return self.reply({"ok": True})
            if path == "/api/gamedisplay":
                game_display_save(str(body.get("id") or ""), int(body.get("w") or 0), int(body.get("h") or 0), int(body.get("hz") or 0))
                return self.reply({"ok": True})
            if path == "/api/launchopts":  # {id, field, value/path}: one change to a game's launch options
                return self.reply(launch_opts_save(body))
            if path == "/api/sidebyside":  # {id, field, value/path}: one change to a game's side by side settings
                return self.reply(sbs_save(body))
            if path == "/api/sidebyside/start":  # {id}: its two copies, started in the background (GET /api/sidebyside says how it went)
                return self.reply(sbs_start(str(body.get("id") or "")))
            if path == "/api/wishlist":
                wishlist_open(str(body.get("id") or ""))
                return self.reply({"ok": True})
            if path == "/api/prices":
                price_open(str(body.get("id") or ""), int(body.get("n") or 0))
                return self.reply({"ok": True})
            if path == "/api/accounts/itad/open":
                open_link(ITAD_KEY_PAGE)
                return self.reply({"ok": True})
            if path == "/api/accounts/itad":
                key = (body.get("key") or "").strip()
                if not re.fullmatch(r"[0-9A-Za-z]{20,64}", key):
                    raise ValueError(T("Paste the API key from your IsThereAnyDeal app page (not the client ID or secret)"))
                try:
                    itad("/games/search/v1", key, title="portal", results=1)
                except urllib.error.HTTPError as e:
                    raise ValueError(T("IsThereAnyDeal didn't accept that key")) from e
                accounts = load("accounts.json", {})
                accounts["itad"] = {"key": key}
                store("accounts.json", accounts)
                ACCOUNT_STATUS.pop("itad", None)
                PRICES.update(at=0.0, view=None, deals={})
                return self.reply(settings_view())
            if path == "/api/browser":
                open_browser()
                return self.reply({"ok": True})
            if path == "/api/windows/open":  # {what: update | driver}: Windows Update, or the graphics driver's own app
                windows_open(body.get("what"))
                return self.reply({"ok": True})
            if path == "/api/whatsnew":  # this version's notes were read: the News button's dot goes
                store("whatsnew.json", {**load("whatsnew.json", {}), "seen": VERSION})
                return self.reply({"unseen": False})
            if path == "/api/update":  # Settings > About: check now, install now, or the page has shown "Updated"
                if body.get("action") == "seen":
                    store("update.json", {**load("update.json", {}), "updated": None})
                elif body.get("action") in ("check", "install"):
                    threading.Thread(target=update_step, args=[body["action"]], daemon=True).start()
                    time.sleep(0.3)
                return self.reply(update_view())
            if path == "/api/quit":  # a newer build is taking over
                threading.Timer(0.2, QUIT[0]).start()
                return self.reply({"ok": True})
            if path == "/api/overlay":
                if body.get("action") == "toggle":  # for testing without a controller
                    toggle_overlay()
                else:
                    threading.Thread(target=overlay_action, args=[body.get("action")], daemon=True).start()
                return self.reply({"ok": True})
            if path == "/api/launch":
                g = STATE["byId"].get(body.get("id"))
                if not g:
                    raise ValueError(T("Game not found"))
                result = launch(g)
                note, DISPLAY_NOTE[0] = " ".join(n for n in [DISPLAY_NOTE[0], *LAUNCH_NOTES.pop(g["id"], [])] if n), ""
                if not g["installed"]:
                    note_install(g)  # (Settings: follows how far the store has got, see INSTALLS)
                return self.reply({"ok": True, "installing": not g["installed"], "unpacking": result == "unpacking", "note": note})
            if path == "/api/game/playfrom":  # {id, copy}: which store's copy of a game owned on several is played and installed
                g = STATE["byId"].get(body.get("id"))
                if not g or body.get("copy") not in [c["id"] for c in g.get("copies", [])]:
                    raise ValueError(T("Game not found"))
                with OVERRIDES_LOCK:  # (one change at a time: two at once would lose one)
                    overrides = load("overrides.json", {})
                    overrides["group:" + copy_key(g["title"])] = {"playFrom": body["copy"]}  # (kept by title: it outlives a change of the shown copy)
                    store("overrides.json", overrides)
                scan()
                return self.reply({"ok": True})
            if path == "/api/game/app-location":
                return self.reply(change_app_location(body.get("id"), bool(body.get("reset")), body))
            if path == "/api/ports/updates":  # {id, repo}: a PC game added by hand updates from its GitHub project (no repo: stops)
                g = STATE["byId"].get(body.get("id"))
                exe = ((g or {}).get("launch") or {}).get("exe") or ""
                if not g or not g.get("port") or not os.path.isfile(exe):
                    raise ValueError(T("Only a game added from its program can update from GitHub"))
                port_update_set(g["title"], body.get("repo"), exe)
                return self.reply({"ok": True, "repo": (load("port-updates.json", {}).get(g["title"]) or {}).get("repo", "")})
            if path == "/api/game/hide":
                g = STATE["byId"].get(body.get("id"))
                if not g:
                    raise ValueError(T("Game not found"))
                with OVERRIDES_LOCK:  # (one change at a time: two at once would lose one)
                    overrides = load("overrides.json", {})
                    o = overrides.setdefault(g["id"], {})
                    if body.get("hidden"):
                        o["hidden"] = True
                    else:
                        o.pop("hidden", None)
                        if not o:
                            overrides.pop(g["id"])
                    store("overrides.json", overrides)
                g["hidden"] = bool(body.get("hidden"))
                return self.reply({"ok": True})
            if path == "/api/game/names":  # {query}: Wikipedia's games by that name, to pick from when renaming
                return self.reply({"games": wiki_game_choices(" ".join(str(body.get("query") or "").split())[:120])})
            if path == "/api/game/rename":  # a name of the user's own; an empty one goes back to the game's own name
                g = STATE["byId"].get(body.get("id"))
                if not g:
                    raise ValueError(T("Game not found"))
                title = " ".join(str(body.get("title") or "").split())[:120]
                page = " ".join(str(body.get("wiki") or "").split())[:200]
                with OVERRIDES_LOCK:  # (one change at a time: two at once would lose one)
                    overrides = load("overrides.json", {})
                    o = overrides.setdefault(g["id"], {})
                    if page and title:
                        o["wiki"] = page  # picked from Wikipedia's games: its details come from that article
                    else:
                        o.pop("wiki", None)
                    if title:
                        o["title"] = title
                    else:
                        o.pop("title", None)
                        if not o:
                            overrides.pop(g["id"])
                    store("overrides.json", overrides)
                scan()
                return self.reply({"ok": True, "title": title})
            if path == "/api/game/favorite":
                g = STATE["byId"].get(body.get("id"))
                if not g:
                    raise ValueError(T("Game not found"))
                with OVERRIDES_LOCK:  # (one change at a time: two at once would lose one)
                    overrides = load("overrides.json", {})
                    o = overrides.setdefault(g["id"], {})
                    if body.get("favorite"):
                        o["favorite"] = g["favorite"] = True
                    else:
                        o.pop("favorite", None)
                        g.pop("favorite", None)
                        if not o:
                            overrides.pop(g["id"])
                    store("overrides.json", overrides)
                return self.reply({"ok": True})
            if path == "/api/game/collection":
                g, name = STATE["byId"].get(body.get("id")), str(body.get("name") or "").strip()[:40]
                if not g:
                    raise ValueError(T("Game not found"))
                if not name:
                    raise ValueError(T("Type a name for the collection"))
                with OVERRIDES_LOCK:  # (one change at a time: two at once would lose one)
                    overrides = load("overrides.json", {})
                    o = overrides.setdefault(g["id"], {})
                    names = [n for n in o.get("collections", []) if n != name] + ([name] if body.get("member") else [])
                    if names:
                        o["collections"] = g["collections"] = names
                    else:
                        o.pop("collections", None)
                        g.pop("collections", None)
                        if not o:
                            overrides.pop(g["id"])
                    store("overrides.json", overrides)
                return self.reply({"ok": True})
            if path == "/api/game/status":  # {id, status}: Want to play / Playing / Finished / Dropped; an empty one clears it
                g = STATE["byId"].get(body.get("id"))
                if not g:
                    raise ValueError(T("Game not found"))
                status = body.get("status") or ""
                if status and status not in STATUSES:
                    raise ValueError(T("That isn't a status"))
                with OVERRIDES_LOCK:  # (one change at a time: two at once would lose one)
                    overrides = load("overrides.json", {})
                    o = overrides.setdefault(g["id"], {})
                    if status:
                        o["status"] = g["status"] = status
                    else:
                        o.pop("status", None)
                        g.pop("status", None)
                        if not o:
                            overrides.pop(g["id"])
                    store("overrides.json", overrides)
                return self.reply({"ok": True})
            if path == "/api/filters":  # {filters: [...]}: the Library's saved filters, all of them (checked by clean_filters)
                with FILTERS_LOCK:
                    filters = clean_filters(body.get("filters"))
                    store("filters.json", filters)
                return self.reply({"ok": True, "filters": filters})
            if path == "/api/friends/message":  # Steam's own chat window: its Web API can't send messages
                sid = str(body.get("id") or "")
                if not re.fullmatch(r"7656[0-9]{13}", sid):
                    raise ValueError(T("That friend couldn't be found"))
                open_in_steam("steam://friends/message/" + sid, str(body.get("name") or "")[:100] or "Steam")
                return self.reply({"ok": True})
            if path == "/api/introsound":  # played here because a page can't start sound by itself
                import winsound
                if body.get("play"):
                    name = "outro.wav" if body.get("outro") else "intro.wav"  # the closing sound, or the opening one
                    own = os.path.join(DATA, name)  # put your own sound there to replace the one that ships
                    winsound.PlaySound(own if os.path.isfile(own) else os.path.join(APP, "assets", name), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
                else:
                    winsound.PlaySound(None, 0)
                return self.reply({"ok": True})
            if path == "/api/hud":
                import hud
                if not hud.presentmon(DATA):
                    raise ValueError(T("Install the performance overlay in Settings › General first"))
                return self.reply({"mode": hud_mode(cycle=True, mode=body.get("mode"))})
            if path == "/api/launchers/install":  # a missing game launcher, through the install queue
                queue_launcher(body.get("id") or "")
                return self.reply(settings_view())
            if path == "/api/autologon":  # after Windows' administrator prompt
                state = set_autologon(bool(body.get("on")))
                return self.reply({**settings_view(), "autologonState": state})
            if path in ("/api/extras/install", "/api/extras/remove", "/api/extras/permission"):
                if body.get("name") not in EXTRAS:
                    raise ValueError(T("No such extra"))
                if path.endswith("install"):
                    queue_extra(body["name"])
                elif path.endswith("remove"):
                    EXTRAS[body["name"]][2]()
                else:  # waits for Windows' prompt to be answered
                    presentmon_permission()
                return self.reply(settings_view())
            if path == "/api/album/delete":
                delete_capture(body.get("id"))
                return self.reply({"ok": True})
            if path == "/api/themes/save":  # {id}: save this theme song's audio on the PC (the add-on's own setting)
                theme_save(body.get("id"))
                return self.reply({"ok": True})
            if path == "/api/addon-hud":  # {id, item}: an add-on's card over the game (item null takes it away)
                hud_set(body.get("id"), body.get("item"))
                return self.reply({"ok": True})
            if path == "/api/addons/open":  # the folder, to drop an add-on into
                os.makedirs(USER_ADDONS, exist_ok=True)
                subprocess.Popen(["explorer.exe", USER_ADDONS])
                return self.reply({"ok": True})
            if path == "/api/bambu":  # {ip?, serial?, code?}: the printer the Bambu Lab add-on shows
                return self.reply(bambu_setup(body))
            if path == "/api/album/export":  # {id, preset, start?, end?}: a trimmed or resized copy for sharing
                EXPORTING.append(1)  # (update_busy: an update would cut the video short)
                try:
                    return self.reply(export_view(export_capture(body.get("id"), str(body.get("preset") or "original"), body.get("start"), body.get("end"))))
                finally:
                    EXPORTING.pop()
            if path == "/api/album/reveal":  # shows an export in its folder
                target = os.path.realpath(str(body.get("path") or ""))
                if not any(target.startswith(os.path.realpath(export_dir(v)) + os.sep) for v in (False, True)) or not os.path.isfile(target):
                    raise ValueError(T("Not an export"))
                subprocess.Popen(["explorer.exe", "/select,", target])
                return self.reply({"ok": True})
            if path in ("/api/running/pause", "/api/running/quick"):
                if body.get("id") not in STATE["byId"]:
                    raise ValueError(T("Game not found"))
                if path.endswith("pause"):
                    quick_pause(body["id"])
                else:
                    quick_set(body["id"], bool(body.get("on")))
                return self.reply({"ok": True})
            if path in ("/api/running/resume", "/api/running/close"):
                if body.get("id") not in STATE["byId"]:
                    raise ValueError(T("Game not found"))
                (running_resume if path.endswith("resume") else running_close)(body["id"])
                return self.reply({"ok": True})
            if path == "/api/system":
                system_power(body.get("action"))
                return self.reply({"ok": True})
            if path == "/api/wake/devices":  # Device Manager, where a device's Power Management tab changes whether it wakes the PC
                open_target(os.path.join(SYSTEM32, "devmgmt.msc"))
                return self.reply({"ok": True})
            if path == "/api/volume":
                return self.reply(audio_volume(delta=None if body.get("delta") is None else step(body.get("delta")), mute=body.get("mute")))
            if path == "/api/qa":
                act = body.get("action")
                if act == "output":
                    set_sound_output(str(body.get("id") or ""))
                elif act == "padoff":
                    xinput_off(int(body.get("slot", -1)))
                elif act == "dnd":
                    do_not_disturb(bool(body.get("on")))
                elif act == "brightness":
                    screen_brightness(max(5, min(100, int(body.get("level", 50)))))
                elif act == "display":
                    display_set(int(body.get("w", 0)), int(body.get("h", 0)), int(body.get("hz", 0)))
                    time.sleep(1)  # the screen takes a moment to come back
                elif act == "padmouse":
                    store("config.json", {**config(), "padMouse": not config().get("padMouse")})
                elif act == "powermode":
                    power_mode(str(body.get("name") or ""))
                elif act == "hdr":
                    hdr_set(bool(body.get("on")))
                    time.sleep(1)  # the screen takes a moment to come back
                elif act == "proc":  # {which: "max" or "boost", dc, value}: the active power plan's processor limit or boost
                    proc_set(str(body.get("which") or ""), bool(body.get("dc")), body.get("value"))
                elif act == "procreset":
                    proc_reset()
                elif act == "displaykeep":
                    display_keep()
                elif act == "wifijoin":
                    return self.reply({**qa_view(), "joined": wifi_connect(str(body.get("ssid") or ""))})
                elif act == "wifiscan":
                    return self.reply({**qa_view(), "networks": wifi_networks()})
                elif act == "wifiradio":
                    radios("WiFi", bool(body.get("on")))
                    time.sleep(3)  # it takes a moment to find networks after switching on
                    return self.reply({**qa_view(), "networks": wifi_networks() if body.get("on") else []})
                elif act == "wifinew":
                    return self.reply({**qa_view(), "joined": wifi_join_new(str(body.get("ssid") or ""), str(body.get("password") or ""))})
                elif act == "btscan":
                    return self.reply({**qa_view(), "found": bt_scan()})
                elif act == "mix":
                    return self.reply({"mixer": mixer_set(str(body.get("group")), step(body.get("delta", 0)))})  # quick: only the mixer
                elif act == "btforget":
                    bt_forget(str(body.get("addr") or ""))
                elif act == "btpair":
                    bt_pair(str(body.get("addr") or ""))
                    time.sleep(3)  # its sound output takes a moment to appear
                elif act == "bt":
                    bt_audio_connect(str(body.get("addr") or ""), bool(body.get("connect", True)))
                elif act in ("wifi", "nightlight", "bluetooth"):
                    open_target({"wifi": "ms-availablenetworks:", "nightlight": "ms-settings:nightlight", "bluetooth": "ms-settings:bluetooth"}[act])
                else:
                    raise ValueError(T("Unknown action"))
                return self.reply(qa_view())
            if path == "/api/rescan":
                scan()
                return self.reply({"ok": True})
            if path == "/api/options":
                cfg = config()
                for k in OPTION_KEYS:
                    if k in body:
                        cfg[k] = bool(body[k])
                if body.get("startup") in STARTUP_MODES:
                    cfg["startup"] = body["startup"]
                store("config.json", cfg)
                if "startup" in body:
                    set_autostart(cfg["startup"])
                if "keepOnScreen" in body:
                    keep_on_screen(cfg["keepOnScreen"])
                if RESCAN_OPTIONS & body.keys():
                    scan()
                return self.reply(settings_view())
            if path == "/api/profile":
                cfg, pid = config(), PROFILE["id"]
                first = cfg.setdefault("profile", {})
                was_pending = not first.get("setupDone")
                p = first if not pid else load("profile.json", {}, profile_folder(pid))  # the name, icon and time zone of the one in use
                if isinstance(body.get("name"), str):
                    p["name"] = body["name"].strip()[:32]
                if "avatar" in body:
                    p["avatar"] = re.sub(r"[^a-z0-9-]", "", str(body["avatar"]))[:24]
                if "timezone" in body:
                    zone = str(body["timezone"])
                    p["timezone"] = zone if re.fullmatch(r"[A-Za-z]+(/[A-Za-z0-9_+-]+){1,2}", zone) else "auto"
                if "setupDone" in body:
                    first["setupDone"] = bool(body["setupDone"])
                if pid:
                    store("profile.json", p, profile_folder(pid))
                store("config.json", cfg)
                note_data_folder(DATA)  # a finished setup is the one a new copy should find
                if was_pending and first.get("setupDone"):  # the covers held back until now
                    threading.Thread(target=scan, daemon=True).start()
                return self.reply(profile(pid))
            if path == "/api/profiles/create":  # a new profile; "switch": and use it now
                create_profile(str(body.get("name") or ""), bool(body.get("switch")))
                return self.reply(profiles_view())
            if path == "/api/profiles/switch":  # "pin": needed for a profile that has one
                switch_profile(body.get("id") or "", body.get("pin"))
                return self.reply(profiles_view())
            if path == "/api/profiles/remove":
                remove_profile(body.get("id") or "", body.get("pin"))
                return self.reply(profiles_view())
            if path == "/api/profiles/unlock":  # the lock screen: the profile in use's PIN
                pin_unlock(body.get("pin"))
                return self.reply({"ok": True})
            if path == "/api/profiles/pin":  # Settings › Profile: {action: set|remove, old, new} for the profile in use
                return self.reply(pin_set(body.get("action"), body.get("old"), body.get("new")))
            if path == "/api/profiles/folder":  # the profile in use's folder in File Explorer (where its pin.json is)
                open_target(profile_folder(PROFILE["id"]))
                return self.reply({"ok": True})
            if path == "/api/backup":  # Settings › About: one zip of the settings into a folder the picker chose
                folder = chosen_path(body, "path", "dir", T("Choose where to save the backup"))
                if not folder:
                    return self.reply({"cancelled": True})
                return self.reply(make_backup(folder, bool(body.get("accounts"))))
            if path == "/api/restore":  # "action": status (is there a restore to undo), inspect (what a backup holds), restore, undo
                action = body.get("action") or "status"
                if action == "status":
                    return self.reply(backup_status())
                if action == "undo":
                    return self.reply(restore_undo(body.get("pin")))
                if action not in ("inspect", "restore"):
                    raise ValueError(T("Send an action"))
                zipped = chosen_path(body, "path", "file", T("Choose a backup to restore"), [(T("Backups"), "*.zip")])
                if not zipped:
                    return self.reply({"cancelled": True})
                if not zipped.lower().endswith(".zip"):
                    raise ValueError(T("Choose a backup file (.zip)"))
                return self.reply(backup_inspect(zipped) if action == "inspect" else restore_backup(zipped, body.get("pin")))
            if path == "/api/saves/folder":  # a PC game's save folder, from the page's picker; "reset": found by itself again
                if body.get("reset"):
                    return self.reply(save_choose(body.get("id") or "", reset=True))
                if not isinstance(body.get("path"), str):
                    raise ValueError(T("Choose a folder"))
                return self.reply(save_choose(body.get("id") or "", chosen_path(body, "path", "dir", T("Choose the save folder"))))
            if path == "/api/saves/restore":  # only ever from the page, after the person confirmed twice
                return self.reply(save_restore(body.get("id") or "", body.get("name") or ""))
            if path == "/api/saves/settings":
                keep = body.get("keep")
                if keep is not None and (not isinstance(keep, int) or isinstance(keep, bool)):
                    raise ValueError(T("Choose 3, 5 or 10"))
                return self.reply(save_set(on=body["on"] if isinstance(body.get("on"), bool) else None, keep=keep,
                                           find=body["find"] if isinstance(body.get("find"), bool) else None))
            if path == "/api/homeapp":  # the home app page's buttons: Windows' own settings pages, or Add / Remove when pressed
                act = body.get("action")
                if act in ("devsettings", "fullscreen"):
                    open_target({"devsettings": "ms-settings:developers", "fullscreen": "ms-settings:gaming-fullscreen"}[act])
                    return self.reply({"ok": True})
                if act == "install":
                    return self.reply(home_app_install())
                if act == "remove":
                    return self.reply(home_app_remove())
                raise ValueError(T("Unknown action"))
            if path == "/api/saves/open":  # the save backups folder in File Explorer (made if missing)
                os.makedirs(save_root(), exist_ok=True)
                open_target(save_root())
                return self.reply({"ok": True})
            if path == "/api/profiles/saves":  # the profile in use's own emulator saves, in File Explorer (made if missing)
                if not PROFILE["id"]:
                    raise ValueError(T("The first profile's saves are where each emulator keeps them"))
                open_target(profile_saves(PROFILE["id"]))
                return self.reply({"ok": True})
            if path == "/api/browse":  # the page's folder and file picker: one folder's names, nothing written, no file read
                return self.reply(browse(body.get("path"), body.get("exts")))
            if path == "/api/browse/mkdir":  # the picker's New folder: one new folder inside the one being shown
                return self.reply(browse_mkdir(body.get("path"), body.get("name")))
            if path == "/api/profile/picture":
                pid = PROFILE["id"]
                src = chosen_path(body, "path", "file", T("Choose a profile picture"), [(T("Images"), "*.png *.jpg *.jpeg *.webp *.gif")])
                if not src:
                    return self.reply({"cancelled": True})
                ext = os.path.splitext(src)[1].lower()
                if ext not in IMG_EXT + (".gif",) or os.path.getsize(src) > 15 * 1024 * 1024:
                    raise ValueError(T("Choose a PNG, JPG, WEBP or GIF under 15 MB"))
                try:
                    from PIL import Image
                    with Image.open(src) as im:
                        im.verify()
                except Exception:
                    raise ValueError(T("That file isn't a picture that can be opened"))
                for old in glob.glob(os.path.join(profile_folder(pid), "avatar.*")):
                    os.remove(old)
                with open(src, "rb") as fi, open(os.path.join(profile_folder(pid), "avatar" + ext), "wb") as fo:
                    fo.write(fi.read())
                if pid:
                    store("profile.json", {**load("profile.json", {}, profile_folder(pid)), "avatar": "picture"}, profile_folder(pid))
                else:
                    cfg = config()
                    cfg.setdefault("profile", {})["avatar"] = "picture"
                    store("config.json", cfg)
                return self.reply(profile(pid))
            if path in ("/api/romroot/choose", "/api/romroot/default"):
                folder = default_rom_root() if path.endswith("default") else chosen_path(body, "path", "dir", T("Choose or create your ROMs folder (a subfolder for each console goes inside)"))
                if not folder:
                    return self.reply({"cancelled": True})
                made, found = set_rom_root(folder)
                scan()
                return self.reply({**settings_view(), "made": made, "found": found})
            if path == "/api/home/move":  # Settings › Libraries: ROMs and downloaded emulators into C:\Ultra-Front-End
                r = move_to_home()
                return self.reply({**settings_view(), **r})
            if path == "/api/romroot/open":
                root = config().get("romRoot")
                if not root or not os.path.isdir(root):
                    raise ValueError(T("Set up your ROMs folder first"))
                open_target(root)
                return self.reply({"ok": True})
            if path == "/api/emulators/update":  # Settings › Systems: one emulator ("name"), or every one with an update
                if body.get("check"):
                    with EMU_UPDATE_LOCK:
                        check_emulator_updates()
                else:
                    names = [body["name"]] if isinstance(body.get("name"), str) else [*EMU_UPDATES["github"], *EMU_UPDATES["winget"]]
                    queue_emulator_updates(names)
                return self.reply(settings_view())
            if path in ("/api/downloads/cancel", "/api/downloads/retry"):  # the Downloads page: one job of the install queue, by its id
                job = body.get("job")  # (a number: not "id", which the helper only takes as text)
                if not isinstance(job, int) or isinstance(job, bool):
                    raise ValueError(T("No such download"))
                result = cancel_job(job) if path.endswith("cancel") else retry_job(job)
                return self.reply({**settings_view(), "result": result or "queued"})
            if path == "/api/emulators/install":  # waits its turn in the install queue (/api/systems/queue)
                if body.get("system") not in EMU_INSTALL:
                    raise ValueError(T("No such console"))
                queue_install([body["system"]])
                return self.reply(settings_view())
            if path == "/api/systems/choose":  # the setup guide's list: these systems and no others, installing their emulators if asked
                picked = body.get("systems")
                if not isinstance(picked, list) or not all(isinstance(x, str) for x in picked):
                    raise ValueError(T("Send a list of systems"))
                choose_systems(picked, bool(body.get("install")))
                return self.reply(settings_view())
            if path in ("/api/systems/add", "/api/systems/remove", "/api/systems/bios", "/api/systems/emulator-folder"):
                system = body.get("system") or ""
                if system not in SYSTEM_GROUP:
                    raise ValueError(T("No such system"))
                if path.endswith("emulator-folder"):  # where its emulator is: the folder of the program in its settings, never a path from the page
                    emu = config().get("emulators", {}).get(system, {}).get("path", "")
                    folder = emu if os.path.isdir(emu) else os.path.dirname(emu)
                    if not emu or not os.path.isdir(folder):
                        raise ValueError(T("{system} has no emulator on this PC yet", system=system))
                    open_target(folder)
                    return self.reply({"ok": True})
                if path.endswith("bios"):  # its BIOS folder, made if missing: a path built here, never one from the page
                    if system not in BIOS_NEEDS:
                        raise ValueError(T("{system} needs no BIOS files", system=system))
                    cfg = config()
                    if not cfg.get("romRoot") or not os.path.isdir(cfg["romRoot"]):
                        raise ValueError(T("Set up your ROMs folder first"))
                    ensure_folders(system, cfg)
                    folder = bios_dir(cfg, system, create=True)
                    os.makedirs(folder, exist_ok=True)
                    open_target(folder)
                    return self.reply({"ok": True})
                (add_system if path.endswith("add") else remove_system)(system)
                return self.reply(settings_view())
            if path == "/api/emulators/set":
                system = body.get("system") or ""
                if system not in {s[1] for s in SYSTEMS}:
                    raise ValueError(T("No such console"))
                exe = chosen_path(body, "path", "file", T("Choose the emulator for {system}", system=system))
                if not exe:
                    return self.reply({"cancelled": True})
                cfg = config()
                cfg.setdefault("emulators", {})[system] = {"path": exe, "args": emulator_args(exe, (system_info(system) or {"cores": []})["cores"], system)}
                store("config.json", cfg)
                scan()
                apply_soon()
                return self.reply(settings_view())
            if path == "/api/launching/cancel":  # B on the launch screen
                LAUNCH_CANCEL.add(body.get("id"))
                LAUNCHING.discard(body.get("id"))
                return self.reply({"ok": True})
            if path == "/api/clipboard":  # the on-screen keyboard's Paste (POST: a web page elsewhere can't ask for it)
                return self.reply({"text": read_clipboard()})
            if path == "/api/emulators/site":  # only the project pages listed above, never an address from the page
                site = system_site(body.get("system") or "")
                if not site:
                    raise ValueError(T("No project page for this console"))
                open_link(site)
                return self.reply({"ok": True})
            if path == "/api/emulators/clear":
                cfg = config()
                cfg.get("emulators", {}).pop(body.get("system") or "", None)
                store("config.json", cfg)
                scan()
                return self.reply(settings_view())
            if path == "/api/emulators/find":
                emus = find_emulators()
                with CONFIG_LOCK:
                    cfg = config()
                    found = auto_emulators(cfg, emus)
                    store("config.json", cfg)
                scan()
                return self.reply({**settings_view(), "found": found})
            if path == "/api/libraries/add":
                lib = add_library(body.get("kind"), body.get("provider"), body)
                if lib:
                    scan()
                return self.reply({"added": lib["name"] if lib else None, "count": STATE["counts"].get("lib:" + lib["id"], 0) if lib else 0})
            if path in ("/api/shortcuts/list", "/api/shortcuts/add"):  # Settings › Libraries › Add games from a folder of shortcuts
                folder = chosen_path(body, "path", "dir", T("Choose a folder of shortcuts"))
                if not folder:
                    return self.reply({"cancelled": True})
                if path.endswith("list"):
                    items, more, web = shortcut_candidates(folder)
                    return self.reply({"folder": folder, "items": [{k: v for k, v in i.items() if k != "lib"} for i in items], "more": more, "web": web})
                added, skipped = add_shortcut_games(folder, body.get("files"))
                if added:
                    scan()
                return self.reply({**settings_view(), "added": added, "skipped": skipped})
            if path == "/api/libraries/remove":
                cfg = config()
                cfg["libraries"] = [l for l in cfg["libraries"] if l["id"] != body.get("id")]
                store("config.json", cfg)
                scan()
                return self.reply(settings_view())
            if path == "/api/accounts/steam":
                key = (body.get("key") or "").strip()
                if not re.fullmatch(r"[0-9A-Fa-f]{32}", key):
                    raise ValueError(T("A Steam Web API key is 32 letters and numbers"))
                try:
                    sid = resolve_steam_id(body.get("profile") or "", key)
                    try:
                        scan_steam_account({"steamid": sid, "key": key})  # fails here if the key or profile is wrong/private
                    except StaleScan as s:  # the list kept from last time is no proof that this key works
                        raise s.cause from None
                except urllib.error.HTTPError as e:
                    raise ValueError(T("Steam didn't accept that API key") if e.code in (401, 403) else T("Steam couldn't be reached. Try again.")) from e
                accounts = load("accounts.json", {})
                accounts["steam"] = {"steamid": sid, "key": key}
                store("accounts.json", accounts)
                scan()
                return self.reply(settings_view())
            if path == "/api/accounts/steam/local":  # the Steam signed in on this PC, with no key: see steam_users
                accounts = load("accounts.json", {})
                if (accounts.get("steam") or {}).get("key"):
                    raise ValueError(T("Steam is already connected with a key"))
                if not steam_path():
                    raise ValueError(T("Steam isn't installed on this PC"))
                sid = next(iter(steam_users()), None)
                if not sid:
                    raise ValueError(T("Nobody has signed in to Steam on this PC yet. Sign in to Steam, then try again"))
                accounts["steam"] = {"steamid": sid}
                store("accounts.json", accounts)
                scan()
                return self.reply(settings_view())
            if path == "/api/accounts/epic/open":
                open_link(EPIC_LOGIN_URL)
                return self.reply({"ok": True})
            if path == "/api/steam/downloads":  # pause, resume and reorder happen there
                open_in_steam("steam://open/downloads")
                return self.reply({"ok": True})
            if path == "/api/accounts/steam/open":
                open_link("https://steamcommunity.com/dev/apikey")
                return self.reply({"ok": True})
            if path == "/api/accounts/epic":
                accounts = load("accounts.json", {})
                try:
                    accounts["epic"] = epic_login(body.get("code") or "")
                except urllib.error.HTTPError as e:
                    raise ValueError(T("That Epic code is wrong or has expired. Sign in again and copy a new one.")) from e
                store("accounts.json", accounts)
                scan()
                return self.reply(settings_view())
            if path == "/api/accounts/gog/open":
                open_link(GOG_LOGIN_URL)
                return self.reply({"ok": True})
            if path == "/api/accounts/gog":
                accounts = load("accounts.json", {})
                try:
                    accounts["gog"] = gog_login(body.get("code") or "")
                except urllib.error.HTTPError as e:
                    raise ValueError(T("That GOG code is wrong or has expired. Sign in again and copy the new address.")) from e
                store("accounts.json", accounts)
                ACCOUNT_STATUS.pop("gog", None)
                WISHLIST.update(at=0.0, view=None)
                return self.reply(settings_view())
            if path == "/api/free":
                epic_store_open(str(body.get("id") or ""))
                return self.reply({"ok": True})
            if path == "/api/accounts/sgdb":
                key = (body.get("key") or "").strip()
                if not re.fullmatch(r"[0-9A-Za-z]{20,64}", key):
                    raise ValueError(T("Paste the API key from SteamGridDB's preferences page"))
                try:
                    sgdb_search(key, "portal")
                except urllib.error.HTTPError as e:
                    raise ValueError(T("SteamGridDB didn't accept that key")) from e
                accounts = load("accounts.json", {})
                accounts["sgdb"] = {"key": key}
                store("accounts.json", accounts)
                ACCOUNT_STATUS.pop("sgdb", None)
                scan()
                return self.reply(settings_view())
            if path == "/api/accounts/sgdb/open":
                open_link(SGDB_KEY_PAGE)
                return self.reply({"ok": True})
            if path == "/api/accounts/ra/open":
                open_link(RA_KEY_PAGE)
                return self.reply({"ok": True})
            if path == "/api/accounts/ra":
                user, key = (body.get("user") or "").strip(), (body.get("key") or "").strip()
                if not re.fullmatch(r"[A-Za-z0-9_.-]{2,32}", user):
                    raise ValueError(T("Type your RetroAchievements username"))
                if not re.fullmatch(r"[0-9A-Za-z]{20,64}", key):
                    raise ValueError(T("Paste the Web API key from RetroAchievements' settings page"))
                try:
                    found = ra("API_GetUserProfile.php", {"user": user, "key": key}, u=user)  # not "profile": that would hide profile() from all of do_POST
                except urllib.error.HTTPError as e:
                    raise ValueError(T("RetroAchievements didn't accept that username and key")) from e
                if not isinstance(found, dict) or not found.get("User"):
                    raise ValueError(T("RetroAchievements didn't find that user"))
                accounts = load("accounts.json", {})
                accounts["ra"] = {"user": found["User"], "key": key, "ulid": found.get("ULID", ""), "points": found.get("TotalPoints", 0),
                                  "pic": RA_MEDIA + found["UserPic"] if str(found.get("UserPic", "")).startswith("/") else ""}
                store("accounts.json", accounts)
                ACCOUNT_STATUS.pop("ra", None)
                ACH.clear()
                return self.reply(settings_view())
            if path == "/api/art/options":
                key = (load("accounts.json", {}).get("sgdb") or {}).get("key")
                g = STATE["byId"].get(body.get("id"))
                if not g:
                    raise ValueError(T("Game not found"))
                query = (body.get("query") or "").strip()
                kind = body.get("kind") if body.get("kind") in ("hero", "logo") else "cover"
                extra = [] if kind == "logo" else libretro_art(g, kind, query)  # emulated games: libretro's box art and screens too
                if not key:
                    if g.get("source") != "Emulators":
                        raise ValueError(T("Connect SteamGridDB first"))
                    return self.reply({"current": None, "games": [], "grids": extra})
                try:
                    found, words = art_search(key, g, query)
                    current = next((f for f in found if f["id"] == body.get("sgdbId")), None)
                    if not current and not query:
                        current = sgdb_game_for(key, g)
                    # a typed search shows its top hit's art only when that hit has every word of it: else the list asks
                    current = current or (found[0] if found and query and words <= title_words(found[0]["name"]) else None)
                    results = ([current] if current else []) + [f for f in found if not current or f["id"] != current["id"]]
                    grids = sgdb_grids(key, current["id"], kind) if current else []
                except urllib.error.URLError as e:
                    if extra:  # libretro still answered: its art to choose from, and a word on why SteamGridDB's isn't there
                        return self.reply({"current": None, "games": [], "grids": extra, "note": Tv(SGDB_UNREACHABLE)})
                    raise ValueError(Tv(SGDB_UNREACHABLE) if offline(e) else T("SteamGridDB isn't answering right now ({code}). Try again in a little while.", code=e.code)) from e
                missing = not current and not any(words <= title_words(f["name"]) for f in found)  # SteamGridDB has no such game (yet)
                return self.reply({"current": current, "games": results[:6], "grids": grids + extra, **({"missing": query or g["title"]} if missing else {})})
            if path == "/api/art/set":
                if body.get("id") not in STATE["byId"]:
                    raise ValueError(T("Game not found"))
                set_art(body["id"], body.get("url") or "", body.get("kind") if body.get("kind") in ("hero", "logo") else "cover")
                scan()
                return self.reply({"ok": True})
            if path == "/api/art/reset":
                reset_art(body.get("id") or "", body.get("kind") if body.get("kind") in ("hero", "logo") else "cover")
                scan()
                return self.reply({"ok": True})
            if path == "/api/accounts/remove":
                accounts = load("accounts.json", {})
                accounts.pop(body.get("name"), None)
                ACCOUNT_STATUS.pop(body.get("name"), None)
                if body.get("name") == "itad":
                    PRICES.update(at=0.0, view=None, deals={})
                    store("prices-cache.json", {})
                store("accounts.json", accounts)
                scan()
                return self.reply(settings_view())
            return self.send_error(404)
        except urllib.error.HTTPError as e:
            return self.reply({"error": T("The service said no ({code}). Check the details and try again.", code=e.code)}, 400)
        except (urllib.error.URLError, TimeoutError):
            return self.reply({"error": T("Couldn't reach the internet service. Check your internet connection and try again.")}, 400)
        except (ValueError, KeyError, OSError) as e:
            return self.reply({"error": str(e), **({"noEmulator": True} if isinstance(e, NoEmulator) else {}),
                               **({"pin": e.kind} if isinstance(e, PinError) else {})}, 400)
        except Exception as e:  # a bug rather than bad input
            log_error()
            return self.reply({"error": T("Something went wrong ({error})", error=f"{type(e).__name__}: {e}")}, 500)


# ---------------------------------------------------------------- updates from the GitHub project
# A copy of the exe (not the project folder, not one run from source) keeps itself current from the project's GitHub releases:
# the newest release's exe is downloaded beside this one and checked against GitHub's SHA-256, then swapped in once nothing is
# open or running. The new copy takes over from this one (frontend.py replace_old_helper); if it never starts, the old exe goes
# back and that version waits a day.
UPDATE = {"state": "", "latest": None, "error": "", "checked": 0.0, "retry": 0.0, "done": None, "quick": 0.0,
          "got": 0, "size": 0}  # (got / size: how far the download is, for Settings › About's bar)
QUICK_EVERY = 60  # how often github.com is asked which release is the latest: a tiny request, not the API (no hourly limit)


def latest_tag():
    """The newest release's version, from github.com's own "latest release" redirect, or "" if it can't tell. Asked every
    minute, so an update starts downloading within a minute of being published; the API is asked only when this changes."""
    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None  # read where it points instead of going there
    req = urllib.request.Request(f"https://github.com/{UPDATE_REPO}/releases/latest", method="HEAD", headers={"User-Agent": UA})
    try:
        urllib.request.build_opener(Stay).open(req, timeout=10)
    except urllib.error.HTTPError as e:
        where = e.headers.get("Location", "") if e.code in (301, 302, 303, 307, 308) else ""
        m = re.search(r"/releases/tag/v?([0-9][\w.-]*)$", where)
        return m.group(1) if m else ""
    except (OSError, ValueError):
        return ""
    return ""
UPDATE_LOCK = threading.Lock()
UPDATE_EVERY = 3600  # GitHub is asked this often (fixes reach everyone within the hour); an unchanged answer (ETag) doesn't count against its hourly limit
UPDATE_ASSET = "UltraFrontEnd.exe"  # the release file tools/release.py uploads


def version_key(v):
    """A version as three numbers, to compare."""
    nums = tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])
    return nums + (0,) * (3 - len(nums))


def wanted_release(rel):
    """Whether this copy should move to that release: only to a newer one."""
    return bool(rel and rel.get("version")) and version_key(rel["version"]) > version_key(VERSION)


def exe_build(path):
    """The build stamp (as BUILD) of the exe at a path, or "" if there's none."""
    try:
        return "%d-%d" % (int(os.path.getmtime(path)), os.path.getsize(path))
    except OSError:
        return ""


def file_sha256(path):
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                digest.update(chunk)
    except OSError:
        return ""
    return digest.hexdigest()


def updates_off():
    """Why this copy doesn't update itself, or "" when it does."""
    if not getattr(sys, "frozen", False):
        return T("Only the downloaded exe updates itself")
    if os.path.isdir(os.path.join(ROOT, ".git")):
        return T("This copy runs from the project folder: build it again to update")
    import tempfile
    try:  # os.access can't tell on Windows, so try it
        tempfile.TemporaryFile(dir=ROOT).close()
    except OSError:
        return T("Windows won't let it change the folder it's in. Move it to a folder of your own to get updates")
    return ""


def latest_release():
    """The newest release (version, notes, and its exe with GitHub's SHA-256), or None while there's none. Remembered in
    update.json (with its ETag, so an unchanged answer is free)."""
    saved = load("update.json", {})
    # a stand-in for GitHub's answer on this PC, to try an update end to end without publishing one
    test = os.environ.get("UFE_UPDATE_API", "")
    test = test if test.startswith(("http://127.0.0.1:", "http://localhost:")) else ""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": UA}
    if saved.get("etag") and saved.get("release") and not test:
        headers["If-None-Match"] = saved["etag"]
    try:
        with urllib.request.urlopen(urllib.request.Request(test or f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest", headers=headers), timeout=15) as r:
            rel, etag = json.loads(r.read().decode("utf-8")), r.headers.get("ETag", "")
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return saved["release"]
        if e.code == 404:  # nothing published yet
            return None
        raise
    asset = next((a for a in rel.get("assets") or [] if a.get("name") == UPDATE_ASSET), None) or {}
    url, digest = asset.get("browser_download_url", ""), str(asset.get("digest") or "").lower()
    # only this project's own download, and only with a SHA-256 to check it against
    ok = digest.startswith("sha256:") and asset.get("size") and (test or on_project(url, UPDATE_REPO))
    release = {"version": str(rel.get("tag_name") or "").strip().lstrip("vV"), "notes": str(rel.get("body") or ""), "page": str(rel.get("html_url") or ""),
               "exe": {"url": url, "size": asset["size"], "sha256": digest[7:]} if ok else None}
    if not test:
        store("update.json", {**load("update.json", {}), "etag": etag, "release": release})
    return release


def download_update(release):
    """The release's exe, saved beside this one as <exe>.new once its size and SHA-256 match what GitHub lists."""
    exe, asset = frontend_exe(), release["exe"]
    part, ready = update_paths()
    digest = hashlib.sha256()
    try:
        get = urllib.request.urlopen(urllib.request.Request(asset["url"], headers={"User-Agent": UA}), timeout=60)
        UPDATE["got"], UPDATE["size"] = 0, asset["size"]
        with get as r, open(part, "wb") as f:
            while chunk := r.read(1 << 18):  # (a quarter of a megabyte at a time, so the bar moves smoothly)
                digest.update(chunk)
                f.write(chunk)
                UPDATE["got"] += len(chunk)
        with open(part, "rb") as f:
            head = f.read(2)
        if head != b"MZ" or os.path.getsize(part) != asset["size"] or digest.hexdigest() != asset["sha256"]:
            raise ValueError(T("the download didn't match the release, so it wasn't used"))
        os.replace(part, ready)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    return ready


def busy_with():
    """What is going on that an update or a move of the folders would cut into, or "" when nothing is: a game (or its
    in-game menu), a recording, an Album export, an emulator or launcher install, or a library scan."""
    if RUN_NOW or RUNNING or LAUNCHING or overlay_open():
        return "game"
    if RECORD["proc"]:
        return "recording"
    if EXPORTING:
        return "export"
    if any(j["state"] in ("waiting", "installing") for j in QUEUE["jobs"]):
        return "install"
    return "scan" if SCAN_PROG["active"] else ""


# Kept awake while the app itself downloads or installs something (an emulator, launcher or extra in the queue, its own
# update, a zipped game being unpacked): SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) from one thread of its
# own, cleared with ES_CONTINUOUS as soon as nothing is left. Never ES_DISPLAY_REQUIRED: the screen still turns off. Windows
# drops the request by itself if the thread or the app ends. Installs a store runs itself aren't seen here.
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def exec_state(flags):
    import ctypes
    k = ctypes.windll.kernel32
    k.SetThreadExecutionState.restype = ctypes.c_uint32
    k.SetThreadExecutionState.argtypes = [ctypes.c_uint32]
    return k.SetThreadExecutionState(flags)


def downloading_now():
    return (any(j["state"] in ("waiting", "installing") for j in QUEUE["jobs"]) or bool(UNPACKING)
            or UPDATE["state"] == "downloading")


def watch_keep_awake(every=3):
    awake = False
    try:
        while True:
            want = downloading_now() and config().get("stayAwake", True) is not False
            if want != awake:
                exec_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED if want else ES_CONTINUOUS)
                awake = want
            time.sleep(every)
    finally:
        if awake:
            exec_state(ES_CONTINUOUS)  # (a watcher that fails never leaves the PC kept awake)


def wake_devices():
    """GET /api/wake: the devices Windows lets wake this PC (powercfg /devicequery wake_armed, which needs no administrator).
    Changing them does, so the page only lists them."""
    try:
        r = subprocess.run([os.path.join(SYSTEM32, "powercfg.exe"), "/devicequery", "wake_armed"], capture_output=True, timeout=20,
                           creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        return {"devices": [], "error": T("Windows didn't say which devices can wake this PC")}
    if r.returncode != 0:
        return {"devices": [], "error": T("Windows didn't say which devices can wake this PC")}
    out = []
    for line in r.stdout.decode("oem", "replace").splitlines():
        name = re.sub(r"[\x00-\x1f\x7f]", "", line).strip()[:200]
        if name and name.upper() != "NONE" and name not in out:
            out.append(name)
    return {"devices": out[:100], "error": ""}


# What to say for each: what has to end first, and what a waiting update is waiting for
BUSY_FIRST = {"game": N("Close the game first, then try again"), "recording": N("Stop the recording first, then try again"),
              "export": N("Wait for the Album export to finish, then try again"), "install": N("Wait for the install that's running to finish, then try again"),
              "scan": N("Wait for the library to finish updating, then try again")}
BUSY_UNTIL = {"game": N("It installs once the game is closed"), "recording": N("It installs once the recording has stopped"),
              "export": N("It installs once the Album export has finished"), "install": N("It installs once the install that's running has finished"),
              "scan": N("It installs once the library has finished updating")}


def update_busy():
    return bool(busy_with())


def work_view():
    """What the app is quietly working on, for the status line at the bottom left of Home and the Library (a scan has its own
    progress, scan_progress): pictures fetched of those queued, the emulator or launcher being installed or updated and how far
    it has got (None until it is downloading), and the list of save locations being downloaded."""
    with REMOTE_LOCK:
        art = {"done": REMOTE_STAT["done"], "total": REMOTE_STAT["total"]} if REMOTE_QUEUED else None
    jobs = [j for j in QUEUE["jobs"] if j["state"] in ("installing", "waiting")]
    job = next((j for j in jobs if j["state"] == "installing"), jobs[0] if jobs else None)
    install = {"name": job["emulator"], "update": bool(job.get("update")), "progress": job.get("progress") if job["state"] == "installing" else None} if job else None
    return {"art": art, "install": install, "saveList": SAVE_LIST_BUSY[0], "installs": installs_view()}


# ---------------------------------------------------------------- profiles (see PROFILE_FILES)
PROFILE_LOCK = threading.RLock()  # one new profile, switch or removal at a time


def profiles_view():
    """Every profile, for the list at the top left: the first, then the others oldest first. Names and pictures only (and
    whether each has a PIN, so the page asks for it): this list is shown on the lock screen too."""
    return {"profiles": [{"id": pid, "name": p["name"], "avatar": p["avatar"], "picture": p["picture"], "active": pid == PROFILE["id"],
                          "pin": p["pin"]} for pid, p in ((pid, profile(pid)) for pid in ["", *profile_ids()])]}


def forget_profile():
    """What is kept in memory from the profile in use's files and accounts goes, so none of it shows for the next one."""
    STATE.update(games=[], byId={}, errors=[], problems={}, counts={}, scanned=0)  # (the page waits for the new scan, as at the start)
    WISHLIST.update(at=0.0, who="", view=None)
    ACCOUNT_STATUS.clear()
    DISCOVER.update(at=0.0, view=None)
    PRICES.update(at=0.0, view=None, deals={})
    FRIENDS[:], EPIC_FRIENDS[:] = [0.0, []], [0.0, []]
    for kept in (DETAILS, HEROES, HERO_STILLS, ACH, EPIC_ACCESS):  # (a game's details and background show the profile's own art)
        kept.clear()
    for key in [k for k in DETAIL_ART if "-custom" in k]:
        DETAIL_ART.pop(key, None)


def switch_profile(pid, pin=None):
    """Use another profile. Not while a game, a recording, an Album export or an install is under way: they write to the
    profile they began in. Sign-ins being refreshed and changes to the profile's files finish first; then the library is
    scanned for the new profile. A profile with a PIN needs it here, every time (see pin_check)."""
    with PROFILE_LOCK:
        if pid and pid not in profile_ids():
            raise ValueError(T("There's no such profile"))
        if pid == PROFILE["id"]:
            return
        busy = busy_with()
        if busy and busy != "scan":  # (a scan under way is left to finish: what it finds isn't kept, see scan_all)
            raise ValueError(Tv(BUSY_FIRST[busy]))
        pin_check(pid, pin)
        with GOG_LOCK, EPIC_LOCK, OVERRIDES_LOCK, SESSION_LOCK, PLAYLOG_LOCK:
            listed = load("profiles.json", {})
            store("profiles.json", {**(listed if isinstance(listed, dict) else {}), "active": pid})
            PROFILE.update(id=pid, gen=PROFILE["gen"] + 1)
            PIN_OPEN.clear()  # (the last one's PIN is asked again when it's next used)
            PIN_OPEN.add(pid)
            forget_profile()
    threading.Thread(target=scan, args=[True], daemon=True).start()  # (unless a page asking for the library started it first)


def create_profile(name, switch=False):
    """A new, empty profile: no accounts, favourites or play time (the games found on the PC still show). Its id is made
    here, never taken from a request."""
    name = name.strip()[:32]
    if not name:
        raise ValueError(T("Type a name for the new profile"))
    with PROFILE_LOCK:
        busy = switch and busy_with()
        if busy and busy != "scan":  # (asked before it's made, so it isn't made and then not used)
            raise ValueError(Tv(BUSY_FIRST[busy]))
        pid = os.urandom(4).hex()
        while os.path.exists(profile_folder(pid)):  # (nor the folder of one whose removal couldn't finish)
            pid = os.urandom(4).hex()
        os.makedirs(profile_folder(pid))
        store("profile.json", {"name": name, "avatar": "", "timezone": "auto"}, profile_folder(pid))
        listed = load("profiles.json", {})
        store("profiles.json", {**(listed if isinstance(listed, dict) else {}), "profiles": profile_ids() + [pid]})
        if switch:
            switch_profile(pid)
    return pid


def remove_profile(pid, pin=None):
    """Deletes one of the other profiles with its own files, artwork and emulator saves (saves/ in its folder): never the
    first (the data folder itself), nor the one in use. Only a listed id, whose folder really is the one inside profiles/
    and holds no link to a folder somewhere else (a save folder linked to the first profile's, say), is deleted. One with a
    PIN needs it; its pin.json goes with the folder."""
    with PROFILE_LOCK:
        if not pid:
            raise ValueError(T("The first profile can't be removed"))
        if pid not in profile_ids():
            raise ValueError(T("There's no such profile"))
        if pid == PROFILE["id"]:
            raise ValueError(T("Switch to another profile first"))
        pin_check(pid, pin)
        folder = profile_folder(pid)
        if os.path.normcase(os.path.realpath(folder)) != os.path.normcase(os.path.join(os.path.realpath(DATA), "profiles", pid)):
            raise ValueError(T("That profile's folder is a link to somewhere else, so it's left alone"))
        for d, dirs, files in os.walk(folder):  # (links aren't followed: one is found, not gone into)
            if any(linked(os.path.join(d, n)) for n in dirs + files):
                raise ValueError(T("That profile's folder holds a link to a folder somewhere else, so it's left alone"))
        listed = load("profiles.json", {})
        store("profiles.json", {**(listed if isinstance(listed, dict) else {}), "profiles": [p for p in profile_ids() if p != pid]})
        shutil.rmtree(folder, ignore_errors=True)
        for f in glob.glob(os.path.join(ART_DIR, pid + "-*")):  # (its own covers and backgrounds, see set_art)
            try:
                os.remove(f)
            except OSError:
                pass


# ---------------------------------------------------------------- profile PINs
# A profile can have a PIN of 4 to 8 digits. pin.json in its folder (the data folder for the first profile) holds a salted
# PBKDF2 hash of it, never the PIN, and is never put in a settings backup (BACKUP_MEMBER doesn't allow it). It keeps other
# people in the house out of that profile from inside the app: nothing is encrypted, and anyone who can open the PC's files
# can read the profile's files, or delete pin.json to take the PIN away. The helper checks every PIN itself: a profile with
# one is switched to only with it, and when the one in use at the start has one, it is locked until the PIN is entered (every
# route but LOCKED_GET and LOCKED_POST is refused). Which profiles were unlocked, and the wrong tries, are kept in memory only.
PIN_FILE, PIN_ROUNDS = "pin.json", 200_000
PIN_TRIES, PIN_WAIT, PIN_WAIT_MAX = 5, 30, 900  # after 5 wrong tries in a row each wrong one shuts tries for 30 s, doubling up to 15 min
PIN_LOCK = threading.Lock()  # one PIN check at a time, so tries sent side by side are still counted one by one
PIN_OPEN = set()  # profile ids unlocked in this run: only the one in use (emptied when another is put in use)
PIN_FAILS = {}  # profile id -> [wrong tries in a row, no tries until this pin_now()]
# All that answers while the profile in use is locked (Handler checks before any route): the page's own files and /api/lang.js
# (answered before this check), the profile list with names and pictures, unlocking or choosing another profile, the
# controller's presses and button map, the intro sound, and the plumbing of the helper's own programs (the window's game
# starter, the in-game menu waiting to be shown, the install helper), which only ever carries work a refused route starts.
LOCKED_GET = frozenset({"/api/ping", "/api/profiles", "/api/avatar", "/api/pad", "/api/spawn/next", "/api/overlay/wake", "/api/broker/next"})
LOCKED_POST = frozenset({"/api/profiles/unlock", "/api/profiles/switch", "/api/padmap", "/api/introsound", "/api/spawn/done",
                         "/api/broker/out", "/api/broker/done"})


class PinError(ValueError):
    """A PIN that is missing ("needed"), wrong ("wrong"), not to be tried yet ("wait") or can't be checked ("damaged")."""
    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind


def pin_now():
    return time.monotonic()


def has_pin(pid):
    return os.path.isfile(os.path.join(profile_folder(pid), PIN_FILE))


def profile_locked():
    """The profile in use has a PIN that hasn't been entered in this run."""
    pid = PROFILE["id"]
    return pid not in PIN_OPEN and has_pin(pid)


def locked_reply():
    return {"locked": True, "error": T("This profile is locked. Enter its PIN first")}


def pin_ok(pin):
    return isinstance(pin, str) and re.fullmatch(r"[0-9]{4,8}", pin) is not None


def pin_hash(pin, salt, rounds=PIN_ROUNDS):
    return hashlib.pbkdf2_hmac("sha256", pin.encode("ascii"), salt, rounds)


def pin_check(pid, pin):
    """Nothing when `pin` is pid's PIN or pid has none; PinError otherwise. The PIN is never kept, logged or put in a text."""
    import hmac
    if not has_pin(pid):
        return
    if not isinstance(pin, str) or not pin:
        raise PinError("needed", T("Enter this profile's PIN"))
    with PIN_LOCK:
        fails = PIN_FAILS.setdefault(pid, [0, 0.0])
        wait = fails[1] - pin_now()
        if wait > 0:
            raise PinError("wait", pin_wait_text(wait))
        saved = load(PIN_FILE, None, profile_folder(pid))
        try:
            salt, want, rounds = bytes.fromhex(saved["salt"]), bytes.fromhex(saved["hash"]), saved["n"]
            readable = len(salt) >= 16 and len(want) == 32 and type(rounds) is int and 100_000 <= rounds <= 10_000_000
        except (TypeError, KeyError, ValueError):
            readable = False
        if not readable:  # (never taken as no PIN: the way out is deleting the file, see the note in Settings › Profile)
            raise PinError("damaged", T("This profile's PIN file can't be read. Delete pin.json in its folder to remove the PIN"))
        if pin_ok(pin) and hmac.compare_digest(pin_hash(pin, salt, rounds), want):
            PIN_FAILS.pop(pid, None)
            return
        fails[0] += 1
        if fails[0] >= PIN_TRIES:
            fails[1] = pin_now() + min(PIN_WAIT_MAX, PIN_WAIT * 2 ** min(fails[0] - PIN_TRIES, 10))
            raise PinError("wait", pin_wait_text(fails[1] - pin_now()))
        raise PinError("wrong", T("Wrong PIN"))


def pin_wait_text(seconds):
    s = max(1, math.ceil(round(seconds, 3)))  # (rounded first: 900.0000001 seconds is still 15 minutes)
    return Tn(s, "Too many wrong PINs. Try again in {n} second", "Too many wrong PINs. Try again in {n} seconds") if s < 120 \
        else Tn(math.ceil(s / 60), "Too many wrong PINs. Try again in {n} minute", "Too many wrong PINs. Try again in {n} minutes")


def pin_set(action, old=None, new=None):
    """The profile in use's PIN: "set" (a first one, or a new one after the old), or "remove" (after the old one)."""
    import secrets
    with PROFILE_LOCK:
        pid = PROFILE["id"]
        if action == "set" and not pin_ok(new):
            raise ValueError(T("A PIN is 4 to 8 digits"))
        if action == "remove" and not has_pin(pid):
            raise ValueError(T("This profile has no PIN"))
        if action not in ("set", "remove"):
            raise ValueError(T("Unknown action"))
        pin_check(pid, old)
        if action == "remove":
            os.remove(os.path.join(profile_folder(pid), PIN_FILE))
        else:
            salt = secrets.token_bytes(16)
            store(PIN_FILE, {"salt": salt.hex(), "hash": pin_hash(new, salt).hex(), "n": PIN_ROUNDS}, profile_folder(pid))
            PIN_OPEN.add(pid)  # (set from inside the profile: it stays open)
    return profile(pid)


def pin_unlock(pin):
    """The lock screen: the profile in use's PIN, which opens it for the rest of this run."""
    with PROFILE_LOCK:
        pid = PROFILE["id"]
        pin_check(pid, pin)
        PIN_OPEN.add(pid)


# ---------------------------------------------------------------- PC game save backups
# After a PC game's session ends, its save folder is copied into one zip in DATA/save-backups/<game>/ when anything in it
# changed. Nothing here ever deletes or changes a save file by itself: the only files it removes are its own older zips in
# that folder (and its own temp files), and save files are written only by a restore the person chose and confirmed twice,
# after the folder as it is then has been backed up first. Where a game's saves are, in this order: the folder the person
# chose for it, the Steam account's cloud folder for a Steam game, and (only when switched on) a community list of save
# locations downloaded from GitHub. Emulated games are left out: their saves are handled per profile (see profile_saves).
SAVE_FOLDERS = "save-folders.json"  # game id -> the save folder chosen for it in its menu (shared by all profiles)
SAVE_STATE = "save-backup-state.json"  # game id -> {"sig": what its folder looked like at the last backup, "tooLarge", "note"}
SAVE_LIST = "save-list.json"  # the list of save locations, as a small index made when it is downloaded (save_list_parse)
SAVE_LIST_META = "save-list-meta.json"  # its ETag, when it was last checked, and when a download last failed
SAVE_LIST_URL = "https://raw.githubusercontent.com/mtkennerly/ludusavi-manifest/refs/heads/data/data/manifest.yaml"
SAVE_LIST_MAX = 64 * 1024 ** 2  # the download is about 18 MB; anything past this isn't read
SAVE_LIST_AGE = 7 * 86400  # checked for a newer copy at most once a week
SAVE_FILE_MAX, SAVE_FOLDER_MAX, SAVE_FILES_MAX = 200 * 1024 ** 2, 1024 ** 3, 20000
SAVE_KEEP = (3, 5, 10)  # Settings › General › Backups kept per game
SAVE_DELAY = [15]  # seconds after a session ends before its backup starts: games write their saves as they close
SAVE_ZIP = re.compile(r"(\d{8}-\d{6})(?:-(\d{1,2}))?\.zip", re.ASCII)  # this feature's own backup files, and only those
SAVE_LOCK = threading.Lock()  # around each read-change-write of the save files above
SAVE_BUSY = set()  # games whose saves are being backed up or restored right now
SAVE_LIST_LOCK = threading.Lock()  # one download of the list at a time
SAVE_LIST_BUSY = [False]  # the list is being downloaded right now (the status line says so)
SAVE_LIST_MEM = {"key": None, "data": None}  # the index as last read, and the file's (time, size) it was read from


class SaveTooLarge(Exception):
    pass


def save_settings():
    cfg = config()
    keep = cfg.get("saveBackupsKeep")
    return {"on": cfg.get("saveBackups", True) is not False, "keep": keep if keep in SAVE_KEEP else 5, "find": cfg.get("saveLocations") is True}


def save_set(on=None, keep=None, find=None):
    """Settings › General: backups on or off, how many to keep, and whether the list of save locations is used."""
    with CONFIG_LOCK:
        cfg = config()
        if on is not None:
            cfg["saveBackups"] = bool(on)
        if keep is not None:
            if keep not in SAVE_KEEP:
                raise ValueError(T("Choose 3, 5 or 10"))
            cfg["saveBackupsKeep"] = keep
        if find is not None:
            cfg["saveLocations"] = bool(find)
        store("config.json", cfg)
    if find:  # switched on: the list comes now, in the background
        threading.Thread(target=save_list_refresh, daemon=True).start()
    return save_settings_view()


def save_settings_view():
    meta = load(SAVE_LIST_META, {}, DATA)
    meta = meta if isinstance(meta, dict) else {}
    return {**save_settings(), "listGames": int(meta.get("games") or 0) if os.path.isfile(os.path.join(DATA, SAVE_LIST)) else 0,
            "folder": save_root()}


def save_root():
    return os.path.join(DATA, "save-backups")


def save_backup_dir(game_id):
    return os.path.join(save_root(), safe_name(game_id)[:120])


def save_game(game_id):
    """The game a backup is for ({"id", "title", "appid", "source"}), or None for a game this doesn't cover (emulated,
    cloud, a folder tile) or doesn't know. A copy hidden behind the tile of another store's copy is found too."""
    if not isinstance(game_id, str) or not game_id or len(game_id) > 300:
        return None
    g = STATE["byId"].get(game_id)
    if not g:
        for shown in STATE["games"]:
            c = next((c for c in shown.get("copies") or [] if c.get("id") == game_id), None)
            if c:
                g = {**shown, "id": game_id, "source": c.get("source"), "appid": None}
                break
    m = re.fullmatch(r"steam-(\d{1,10})", game_id)
    if not g and m:
        g = {"id": game_id, "title": game_id, "source": "Steam"}
    if not g or g.get("source") in ("Emulators", "Cloud") or g.get("isFolder") or g.get("system"):
        return None
    appid = str(g.get("appid") or (m.group(1) if m else ""))
    return {"id": game_id, "title": str(g.get("title") or game_id)[:200], "appid": appid if appid.isdigit() else "", "source": g.get("source")}


def save_game_running(game_id):
    """True while the game is open (or paused by Quick Resume): its saves are left alone then."""
    s = open_session()
    if s and s.get("game") == game_id:
        return True
    if game_id in RUN_NOW or game_id in paused_games():
        return True
    proc = RUNNING.get(game_id)
    if proc is not None and getattr(proc, "poll", lambda: 0)() is None:
        return True
    try:
        return bool(game_pids(game_id))
    except Exception:
        return False


def save_places():
    """What the list's placeholders stand for on this PC."""
    home = os.path.expanduser("~")
    env = os.environ.get
    return {"home": home, "winAppData": env("APPDATA") or os.path.join(home, "AppData", "Roaming"),
            "winLocalAppData": env("LOCALAPPDATA") or os.path.join(home, "AppData", "Local"),
            "winLocalAppDataLow": os.path.join(home, "AppData", "LocalLow"), "winDocuments": documents(),
            "winPublic": env("PUBLIC") or "", "winProgramData": env("ProgramData") or "", "osUserName": env("USERNAME") or ""}


def save_protected():
    """Folders that are never a game's save folder, nor is any folder that holds one of them: the drive's own folders, the
    person's home and the shared folders in it, Windows, Program Files, Steam's own folders and this app's data folder."""
    p, home = save_places(), os.path.expanduser("~")
    env = os.environ.get
    found = [home, p["winDocuments"], os.path.join(home, "Documents"), os.path.join(p["winDocuments"], "My Games"),
             os.path.join(home, "Documents", "My Games"), os.path.join(home, "Saved Games"), os.path.join(home, "AppData"),
             p["winAppData"], p["winLocalAppData"], p["winLocalAppDataLow"], os.path.join(home, "Desktop"), os.path.join(home, "Downloads"),
             os.path.join(home, "OneDrive"), os.path.join(home, "OneDrive", "Documents"), p["winPublic"],
             os.path.join(p["winPublic"], "Documents") if p["winPublic"] else "", p["winProgramData"], env("SystemRoot"), env("WINDIR"),
             env("ProgramFiles"), env("ProgramFiles(x86)"), env("ProgramW6432"), DATA, ROOT]
    sp = steam_path()
    if sp:
        found += [sp, os.path.join(sp, "userdata"), os.path.join(sp, "steamapps"), os.path.join(sp, "steamapps", "common")]
        found += glob.glob(os.path.join(sp, "userdata", "*"))  # one Steam user's folder holds every game's
    return [d for d in found if d]


def save_path_problem(path, extra=()):
    """Why `path` can't be used as a save folder, as a plain sentence, or "" when it can. Only a full path on one of this
    PC's drives, with no "..", that isn't a drive itself or one of the folders save_protected names (nor holds one), and
    isn't inside Windows' folder or this app's data folder. Checked as written and again where it really leads (a link)."""
    if not isinstance(path, str) or not path or "\x00" in path or len(path) > 400:
        return T("That isn't a folder")
    if not re.match(r"[A-Za-z]:[\\/]", path):
        return T("Choose a folder on one of this PC's drives")
    if ".." in re.split(r"[\\/]", path):
        return T("That folder's path isn't usable")
    windows = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or ""
    protected = [os.path.normcase(os.path.normpath(d)) for d in [*save_protected(), *extra] if d]
    for p in dict.fromkeys((os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.realpath(path)))):
        if len(p) <= 3 or os.path.dirname(p) == p:
            return T("Choose the game's own save folder, not a whole drive")
        for d in protected:
            if p == d or d.startswith(p.rstrip(os.sep) + os.sep):
                return T("Choose the game's own save folder, not {folder} itself", folder=os.path.basename(path.rstrip(chr(92) + '/')) or path)
        for d in (DATA, windows):
            d = os.path.normcase(os.path.normpath(d)) if d else ""
            if d and p.startswith(d.rstrip(os.sep) + os.sep):
                return T("That folder can't hold game saves")
    return ""


def save_nonempty(folder):
    try:
        with os.scandir(folder) as it:
            return any(True for _ in it)
    except OSError:
        return False


def steam_remote(appid):
    """<Steam>/userdata/<account>/<appid>/remote of the Steam user signed in on this PC, when it's there and not empty."""
    sp, users = steam_path(), steam_users()
    if not sp or not users or not str(appid).isdigit():
        return ""
    account = int(next(iter(users))) - 76561197960265728
    folder = os.path.join(sp, "userdata", str(account), str(int(appid)), "remote")
    return folder if account > 0 and os.path.isdir(folder) and save_nonempty(folder) else ""


def save_chosen(game_id):
    chosen = load(SAVE_FOLDERS, {}, DATA)
    p = chosen.get(game_id) if isinstance(chosen, dict) else None
    return p if isinstance(p, str) else ""


def save_sources(g):
    """(kind, [folders]) where this game's saves are: "chosen", "steam", "list", or ("", []) when none is known. The chosen
    folder wins even when it's gone (then nothing is backed up until it's back or another is chosen)."""
    chosen = save_chosen(g["id"])
    if chosen:
        ok = not save_path_problem(chosen) and os.path.isdir(chosen)
        return ("chosen", [chosen] if ok else [])
    remote = steam_remote(g["appid"]) if g["appid"] else ""
    if remote and not save_path_problem(remote):
        return ("steam", [remote])
    found = save_list_folders(g)
    return ("list", found) if found else ("", [])


# ---- the list of save locations: off by default; downloaded only when switched on, then at most weekly
def save_list_refresh(force=False):
    """Downloads the list when it's switched on and the copy here is missing or a week old (a 304 keeps the copy). Returns
    True when a new copy was saved. Never raises: without the list, games just have no folder from it."""
    if not save_settings()["find"] or not SAVE_LIST_LOCK.acquire(blocking=False):
        return False
    try:
        meta = load(SAVE_LIST_META, {}, DATA)
        meta = meta if isinstance(meta, dict) else {}
        have, now = os.path.isfile(os.path.join(DATA, SAVE_LIST)), time.time()
        if not force and ((have and now - float(meta.get("checked") or 0) < SAVE_LIST_AGE) or now - float(meta.get("failed") or 0) < 3600):
            return False
        headers = {"User-Agent": UA}
        if have and isinstance(meta.get("etag"), str):
            headers["If-None-Match"] = meta["etag"][:200]
        SAVE_LIST_BUSY[0] = True
        try:
            with urllib.request.urlopen(urllib.request.Request(SAVE_LIST_URL, headers=headers), timeout=60) as r:
                if int(r.headers.get("Content-Length") or 0) > SAVE_LIST_MAX:
                    raise ValueError("too big")
                data = r.read(SAVE_LIST_MAX + 1)
                etag = r.headers.get("ETag") or ""
            if len(data) > SAVE_LIST_MAX:
                raise ValueError("too big")
        except urllib.error.HTTPError as e:
            if e.code == 304 and have:
                store(SAVE_LIST_META, {**meta, "checked": now}, DATA)
                return False
            store(SAVE_LIST_META, {**meta, "failed": now}, DATA)
            return False
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
            store(SAVE_LIST_META, {**meta, "failed": now}, DATA)
            return False
        finally:
            SAVE_LIST_BUSY[0] = False
        index = save_list_parse(data.decode("utf-8", "replace"))
        del data
        if not index or not index["games"]:
            store(SAVE_LIST_META, {**meta, "failed": now}, DATA)
            return False
        store(SAVE_LIST, index, DATA)
        store(SAVE_LIST_META, {"etag": etag[:200], "checked": now, "games": len(index["games"])}, DATA)
        return True
    except Exception:
        log_error()
        return False
    finally:
        SAVE_LIST_LOCK.release()


def save_list():
    """The list's index, or None when it's switched off or there's no usable copy."""
    if not save_settings()["find"]:
        return None
    path = os.path.join(DATA, SAVE_LIST)
    try:
        key = (os.path.getmtime(path), os.path.getsize(path))
    except OSError:
        return None
    if SAVE_LIST_MEM["key"] != key:
        data = load(SAVE_LIST, None, DATA)
        ok = (isinstance(data, dict) and isinstance(data.get("games"), list) and isinstance(data.get("steam"), dict)
              and isinstance(data.get("title"), dict))
        SAVE_LIST_MEM.update(key=key, data=data if ok else None)
    return SAVE_LIST_MEM["data"]


def save_list_folders(g):
    """The folders the list names for this game that are on this PC, usable and not empty. Matched by Steam app id, then
    by the exact title (as copy_key compares them)."""
    index = save_list()
    if not index:
        return []
    n = index["steam"].get(g["appid"]) if g["appid"] else None
    if n is None:
        n = index["title"].get(copy_key(g["title"]))
    if not isinstance(n, int) or not 0 <= n < len(index["games"]):
        return []
    entry = index["games"][n]
    paths = entry[1] if isinstance(entry, list) and len(entry) == 2 and isinstance(entry[1], list) else []
    places, base = save_places(), ""
    if any("<base>" in p or "<root>" in p for p in paths if isinstance(p, str)):
        base = game_dir(g["id"]).rstrip("\\/")
    found = []
    for raw in paths[:40]:
        folder = save_expand(raw, places, base, g["appid"])
        # an entry naming the game's whole install folder (or what holds it) would copy the game itself
        if (folder and os.path.isdir(folder) and not save_path_problem(folder, [base] if base else [])
                and folder not in found and save_nonempty(folder)):
            found.append(folder)
    # one folder inside another is the same files twice: only the outer one
    return [f for f in found if not any(o != f and os.path.normcase(f).startswith(os.path.normcase(o).rstrip(os.sep) + os.sep) for o in found)][:8]


def save_expand(raw, places, base="", store_id=""):
    """One path from the list as a folder on this PC: placeholders filled in, then cut back to before the first part with a
    wildcard in it (the folder then holds what the pattern matches). "" when it can't be used here (a placeholder with no
    meaning here, a relative path, ".."). The caller still checks the result with save_path_problem."""
    if not isinstance(raw, str) or not raw or len(raw) > 400 or "\x00" in raw:
        return ""
    s = raw.replace("\\", "/")
    if base:
        s = s.replace("<root>/<game>", "<base>").replace("<base>", base.replace("\\", "/"))

    def fill(m):
        name = m.group(1)
        if places.get(name):
            return places[name].replace("\\", "/")
        if name == "storeGameId" and store_id:
            return store_id
        if name in ("storeUserId", "storeGameId"):
            return "*"  # not known here: a wildcard, so the folder stops before it
        raise KeyError(name)
    try:
        s = re.sub(r"<(\w+)>", fill, s)
    except KeyError:
        return ""
    parts = s.split("/")
    if ".." in parts or "." in parts or "<" in s or ">" in s:
        return ""
    keep = []
    for part in parts:
        if any(c in part for c in "*?[]{}"):
            break
        keep.append(part)
    folder = "/".join(keep).rstrip("/")
    if not re.match(r"[A-Za-z]:/", folder + "/"):
        return ""
    return os.path.normpath(folder)


def save_list_parse(text):
    """The list (YAML) as a compact index: {"games": [[name, [path, ...]]], "steam": {appid: n}, "title": {key: n}}, with
    only the paths that hold saves on Windows. A small reader for the plain block layout the file is written in (maps,
    "- " lists, plain and quoted text); it never runs anything, and a game whose part it can't follow is skipped. Returns
    None when the text isn't the list at all."""
    if not isinstance(text, str) or len(text) > SAVE_LIST_MAX:
        return None
    games, steam_ids, titles, aliases = [], {}, {}, []
    block, name = [], None

    def finish():
        if name is None:
            return
        try:
            data = yaml_block(block)
        except (ValueError, IndexError, RecursionError):
            return
        if not isinstance(data, dict):
            return
        paths = []
        files = data.get("files")
        for path, spec in (files.items() if isinstance(files, dict) else []):
            if not isinstance(path, str) or len(path) > 400 or path.startswith(("./", "../", ".\\", "..\\")):
                continue
            spec = spec if isinstance(spec, dict) else {}
            tags, when = spec.get("tags"), spec.get("when")
            if isinstance(tags, list) and tags and "save" not in tags:
                continue  # config files and the like
            if isinstance(when, list) and when and not any(isinstance(w, dict) and w.get("os") in (None, "windows") for w in when):
                continue  # another operating system's
            paths.append(path)
        ids = []
        st = data.get("steam")
        if isinstance(st, dict) and str(st.get("id") or "").isdigit():
            ids.append(str(st["id"]))
        extra = (data.get("id") or {}).get("steamExtra") if isinstance(data.get("id"), dict) else None
        ids += [str(i) for i in extra if str(i).isdigit()] if isinstance(extra, list) else []
        alias = data.get("alias")
        if paths:
            n = len(games)
            games.append([name[:200], paths[:40]])
            titles.setdefault(copy_key(name), n)
            for i in ids:
                steam_ids.setdefault(i, n)
        elif isinstance(alias, str) and alias:
            aliases.append((name, alias, ids))

    lines = text.splitlines()
    if not lines or not any(l.strip() for l in lines[:50]):
        return None
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#") or line.strip() in ("---", "..."):
            continue
        if not line.startswith((" ", "\t")):
            finish()
            block, name = [], None
            try:
                key, rest = yaml_key(line.rstrip())
            except ValueError:
                continue
            if rest:  # a game is a map: "name: something" on one line isn't one
                continue
            name = key
        elif name is not None:
            block.append(line)
    finish()
    by_name = {g[0]: n for n, g in enumerate(games)}
    for name, alias, ids in aliases:  # a second name for a game listed under another
        n = by_name.get(alias)
        if n is not None:
            titles.setdefault(copy_key(name), n)
            for i in ids:
                steam_ids.setdefault(i, n)
    return {"games": games, "steam": steam_ids, "title": titles} if games or steam_ids else None


YAML_ESCAPES = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r", "e": "\x1b", " ": " ",
                '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0"}


def yaml_scalar(s):
    """A scalar from the list: (value, the rest of the line). Double-quoted with escapes, single-quoted, or plain (up to a
    " #" comment). `{}` and `[]` are an empty map and list."""
    s = s.strip()
    if s.startswith('"'):
        out, i = [], 1
        while i < len(s):
            c = s[i]
            if c == '"':
                return "".join(out), s[i + 1:]
            if c == "\\" and i + 1 < len(s):
                e = s[i + 1]
                width = {"x": 2, "u": 4, "U": 8}.get(e)
                if width:
                    code = s[i + 2:i + 2 + width]
                    if len(code) != width or not all(h in "0123456789abcdefABCDEF" for h in code):
                        raise ValueError("bad escape")
                    out.append(chr(min(int(code, 16), 0x10FFFF)))
                    i += 2 + width
                    continue
                out.append(YAML_ESCAPES.get(e, e))
                i += 2
                continue
            out.append(c)
            i += 1
        raise ValueError("unclosed quote")
    if s.startswith("'"):
        out, i = [], 1
        while i < len(s):
            if s[i] == "'":
                if s[i + 1:i + 2] == "'":
                    out.append("'")
                    i += 2
                    continue
                return "".join(out), s[i + 1:]
            out.append(s[i])
            i += 1
        raise ValueError("unclosed quote")
    if s == "{}":
        return {}, ""
    if s == "[]":
        return [], ""
    if s[:1] in "[{&*!|>":
        raise ValueError("not handled")  # flow collections, anchors, tags and block text: the list doesn't use them
    cut = s.find(" #")
    return (s[:cut] if cut >= 0 else s).strip(), ""


def yaml_key(s):
    """("key", "value text") from "key: value" or "key:" (the key plain or quoted)."""
    s = s.strip()
    if s[:1] in "\"'":
        key, rest = yaml_scalar(s)
        rest = rest.lstrip()
        if not rest.startswith(":"):
            raise ValueError("no colon")
        return key, rest[1:].strip()
    i = s.find(": ")
    if i < 0:
        if not s.endswith(":"):
            raise ValueError("no colon")
        i = len(s) - 1
    key = s[:i].strip()
    if not key or key[:1] in "[{&*!|>-?":
        raise ValueError("not handled")
    return key, s[i + 1:].strip()


def yaml_value(text):
    if not text:
        return None
    value, rest = yaml_scalar(text)
    if rest.strip() and not rest.strip().startswith("#"):
        raise ValueError("text after a value")
    return value


def yaml_block(lines):
    """One game's lines (all indented) as nested dicts and lists. Indentation decides the nesting; a "- " item may sit at
    its key's own indentation or deeper. Anything else raises ValueError (and that game is skipped)."""
    root, stack, pending = {}, [], None  # stack: (indentation, container); pending: (indentation, dict, key) awaiting its value
    for line in lines[:5000]:
        lead = line[:len(line) - len(line.lstrip())]
        if "\t" in lead:
            raise ValueError("tab")
        ind, s = len(lead), line.strip()
        item = s == "-" or s.startswith("- ")
        if not stack:
            if item:
                raise ValueError("a game is a map")
            stack.append((ind, root))  # the game's own keys are at the first indentation
        if pending:
            p_ind, p_dict, p_key = pending
            pending = None
            if ind > p_ind or (item and ind == p_ind):
                p_dict[p_key] = [] if item else {}
                stack.append((ind, p_dict[p_key]))
        # out of the containers this line isn't inside (a key at a list's own indentation ends that list)
        while len(stack) > 1 and (stack[-1][0] > ind or (stack[-1][0] == ind and not item and isinstance(stack[-1][1], list))):
            stack.pop()
        top_ind, top = stack[-1]
        if top_ind != ind:
            raise ValueError("bad indentation")
        if item:
            if not isinstance(top, list):
                raise ValueError("item outside a list")
            rest = s[1:].strip()
            if not rest:
                raise ValueError("nested list")
            try:
                key, value = yaml_key(rest)
            except ValueError:
                top.append(yaml_value(rest))
                continue
            d = {}
            top.append(d)
            sub = ind + (len(s) - len(rest))  # the item's other keys line up with its first
            stack.append((sub, d))
            d[key] = yaml_value(value)
            if not value:
                pending = (sub, d, key)
            continue
        if not isinstance(top, dict):
            raise ValueError("key inside a list")
        key, value = yaml_key(s)
        top[key] = yaml_value(value)
        if not value:
            pending = (ind, top, key)
    return root


# ---- making a backup
SAVE_LINK_TAGS = (0xA000000C, 0xA0000003)  # a symbolic link, a junction (mount point)


def save_is_link(path, st, is_dir):
    """True for a link or junction, and for a folder that is any other kind of reparse point except a cloud folder
    (OneDrive's): neither is gone into, so nothing outside a save folder is read or written through one."""
    if os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path)):
        return True
    if not getattr(st, "st_file_attributes", 0) & 0x400:
        return False
    tag = getattr(st, "st_reparse_tag", 0)
    return tag in SAVE_LINK_TAGS or (is_dir and (tag & 0xFFFF0FFF) != 0x9000001A)


def save_skip_entry(entry):
    """Why a folder entry isn't copied ("link", "online-only"), or "": links and junctions are never followed out of the
    save folder, and files that are only in the cloud (OneDrive's placeholders) aren't downloaded to copy them."""
    try:
        if entry.is_symlink() or (getattr(entry, "is_junction", None) and entry.is_junction()):
            return "link"
        st = os.lstat(entry.path)
        is_dir = entry.is_dir(follow_symlinks=False)
    except OSError:
        return "unreadable"
    if save_is_link(entry.path, st, is_dir):
        return "link"
    if getattr(st, "st_file_attributes", 0) & (0x1000 | 0x40000 | 0x400000) and not is_dir:  # offline, recall on open or on read
        return "online-only"
    return ""


def save_scan(folders):
    """Every file in the save folders, without following links: (files [(member, path, size, mtime)], skipped [{path, why}],
    signature [newest mtime, total size, count]). Raises SaveTooLarge past SAVE_FOLDER_MAX or SAVE_FILES_MAX."""
    files, skipped, newest, total, count = [], [], 0, 0, 0
    for n, top in enumerate(folders):
        stack = [(top, "")]
        while stack:
            folder, rel = stack.pop()
            try:
                with os.scandir(folder) as it:
                    entries = list(it)
            except OSError:
                skipped.append({"path": f"{n}/{rel}".rstrip("/"), "why": "unreadable"})
                continue
            for e in entries:
                member = f"{n}/{rel}{e.name}"
                why = save_skip_entry(e)
                if why:
                    skipped.append({"path": member, "why": why})
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        stack.append((e.path, f"{rel}{e.name}/"))
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    skipped.append({"path": member, "why": "unreadable"})
                    continue
                count += 1
                total += st.st_size
                newest = max(newest, st.st_mtime_ns)
                if count > SAVE_FILES_MAX or total > SAVE_FOLDER_MAX:
                    raise SaveTooLarge("over 1 GB" if total > SAVE_FOLDER_MAX else f"over {SAVE_FILES_MAX:,} files")
                if st.st_size > SAVE_FILE_MAX:
                    skipped.append({"path": member, "why": "over 200 MB"})
                    continue
                files.append((member, e.path, st.st_size, st.st_mtime))
    return files, skipped, [newest, total, count]


def save_state(game_id, **changes):
    with SAVE_LOCK:
        state = load(SAVE_STATE, {}, DATA)
        state = state if isinstance(state, dict) else {}
        if changes:
            mine = state.get(game_id) if isinstance(state.get(game_id), dict) else {}
            state[game_id] = {**mine, **changes}
            store(SAVE_STATE, state, DATA)
        return state.get(game_id) if isinstance(state.get(game_id), dict) else {}


def save_busy(game_id):
    """A context that marks the game busy, or raises ValueError when a backup or restore of it is already running."""
    import contextlib

    @contextlib.contextmanager
    def held():
        with SAVE_LOCK:
            if game_id in SAVE_BUSY:
                raise ValueError(T("A backup of this game's saves is being made. Try again in a moment"))
            SAVE_BUSY.add(game_id)
        try:
            yield
        finally:
            with SAVE_LOCK:
                SAVE_BUSY.discard(game_id)
    return held()


def save_backup(game_id, reason="auto", force=False, protect=()):
    """Backs up the game's save folder when anything in it changed since the last backup (or always, with force). Returns
    {"made": file name or None, "why": why not, ...}. reason "auto" (after a session) needs the setting on."""
    if reason == "auto" and not save_settings()["on"]:
        return {"made": None, "why": "off"}
    g = save_game(game_id)
    if not g:
        return {"made": None, "why": "not covered"}
    try:
        with save_busy(game_id):
            return save_backup_now(g, reason, force, protect)
    except ValueError:
        return {"made": None, "why": "busy"}


def save_backup_now(g, reason, force=False, protect=()):
    """save_backup's work, with the game already marked busy."""
    import zipfile
    kind, folders = save_sources(g)
    if not folders:
        return {"made": None, "why": "no folder"}
    try:
        files, skipped, sig = save_scan(folders)
    except SaveTooLarge as e:
        save_state(g["id"], tooLarge=True, note=f"Too large to back up automatically ({e})")
        return {"made": None, "why": "too large"}
    last = save_state(g["id"])
    if last.get("tooLarge"):
        save_state(g["id"], tooLarge=False, note="")
    if not files:
        return {"made": None, "why": "empty", "skipped": skipped, "folders": folders}
    if not force and last.get("sig") == sig and last.get("folders") == folders and save_list_backups(g["id"]):
        return {"made": None, "why": "unchanged"}
    out = save_backup_dir(g["id"])
    os.makedirs(out, exist_ok=True)
    if os.path.islink(out) or save_path_inside(out, save_root()) is None:
        raise ValueError(T("The save backups folder isn't usable"))
    for attempt in range(3):  # a file that stops reading part way (another program locked part of it): again without it
        # a second backup in the same second is numbered after the highest number used in it (never a pruned one's
        # name again), so the names keep the order the backups were made in
        stamp = time.strftime("%Y%m%d-%H%M%S")
        used = [save_zip_key(n[:-5] if n.endswith(".part") else n)[1] for n in os.listdir(out) if n.startswith(stamp)]
        n = max(used, default=0) + 1
        if n > 99:
            return {"made": None, "why": "busy"}
        target = os.path.join(out, stamp + ("" if n == 1 else f"-{n}") + ".zip")
        part, done, locked, failed_mid = target + ".part", 0, [], None
        try:
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
                for member, path, size, mtime in files:
                    try:
                        src = open(path, "rb")  # a file the game holds open without sharing fails here
                    except OSError:
                        locked.append(member)
                        continue
                    with src:
                        info = zipfile.ZipInfo(member, time.localtime(max(mtime, 315532800))[:6])
                        info.compress_type = zipfile.ZIP_DEFLATED
                        try:
                            if size <= 32 * 1024 ** 2:
                                data = src.read(SAVE_FILE_MAX + 1)
                                if len(data) > SAVE_FILE_MAX:
                                    skipped.append({"path": member, "why": "over 200 MB"})
                                    continue
                                zf.writestr(info, data)
                            else:
                                with zf.open(info, "w", force_zip64=True) as dst:
                                    got = 0
                                    while True:
                                        try:
                                            chunk = src.read(1024 * 1024)
                                        except OSError:
                                            failed_mid = member
                                            raise
                                        if not chunk:
                                            break
                                        got += len(chunk)
                                        if got > SAVE_FILE_MAX:
                                            failed_mid = member
                                            raise OSError("grew past the limit")
                                        dst.write(chunk)
                        except OSError:
                            if failed_mid:
                                raise
                            locked.append(member)
                            continue
                    done += 1
                manifest = {"format": 1, "app": VERSION, "game": g["title"], "id": g["id"], "kind": kind, "reason": reason,
                            "sources": [{"n": n, "path": f} for n, f in enumerate(folders)], "files": done,
                            "size": sum(size for member, path, size, mtime in files if member not in locked), "time": time.time(),
                            "date": time.strftime("%Y-%m-%d %H:%M:%S"), "sig": sig, "locked": locked[:500], "skipped": skipped[:500]}
                zf.writestr("backup.json", json.dumps(manifest, indent=1))
            replace_retry(part, target)
        except OSError:
            try:
                os.remove(part)
            except OSError:
                pass
            if failed_mid and attempt < 2:
                files = [f for f in files if f[0] != failed_mid]
                skipped.append({"path": failed_mid, "why": "locked"})
                continue
            raise
        except BaseException:
            try:
                os.remove(part)
            except OSError:
                pass
            raise
        break
    save_state(g["id"], sig=sig, folders=folders, last=time.time(), tooLarge=False, note="")
    save_prune(g["id"], save_settings()["keep"], {os.path.basename(target), *protect})
    return {"made": os.path.basename(target), "files": done, "locked": locked, "skipped": skipped, "folders": folders}


def save_path_inside(path, folder):
    """`path` as a real path when it is inside `folder` (both followed to where they really lead), else None."""
    try:
        real, base = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(folder))
    except (OSError, ValueError):
        return None
    return real if real != base and real.startswith(base.rstrip(os.sep) + os.sep) else None


def save_zip_key(name):
    m = SAVE_ZIP.fullmatch(name)
    return (m.group(1), int(m.group(2) or 1)) if m else ("", 0)


def save_prune(game_id, keep, protect=()):
    """Keeps the newest `keep` backups of the game. Only files this feature named (SAVE_ZIP) in the game's own folder in
    DATA/save-backups are ever removed, only when they open as one of its backups, and never one in `protect`."""
    import zipfile
    folder = save_backup_dir(game_id)
    if keep not in SAVE_KEEP or os.path.islink(folder) or not os.path.isdir(folder) or save_path_inside(folder, save_root()) is None:
        return []
    found = []
    with os.scandir(folder) as it:
        for e in it:
            if SAVE_ZIP.fullmatch(e.name) and not e.is_symlink() and e.is_file(follow_symlinks=False):
                found.append(e)
    found.sort(key=lambda e: save_zip_key(e.name), reverse=True)
    removed = []
    for e in found[keep:]:
        if e.name in protect or save_path_inside(e.path, folder) is None:
            continue
        try:
            with zipfile.ZipFile(e.path) as z:
                meta = json.loads(z.read("backup.json").decode("utf-8")) if z.getinfo("backup.json").file_size < 1024 ** 2 else {}
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            continue  # not one of ours after all: left where it is
        if not isinstance(meta, dict) or meta.get("id") != game_id:
            continue
        try:
            os.remove(e.path)
            removed.append(e.name)
        except OSError:
            pass
    return removed


def save_read_manifest(path):
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("backup.json")
            if info.file_size > 1024 ** 2:
                return None
            meta = json.loads(z.read(info).decode("utf-8"))
    except (OSError, KeyError, ValueError, RecursionError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return None
    return meta if isinstance(meta, dict) else None


def save_list_backups(game_id):
    """The game's backups, newest first: [{name, time, files, size, reason, locked}]."""
    folder, out = save_backup_dir(game_id), []
    try:
        names = [n for n in os.listdir(folder) if SAVE_ZIP.fullmatch(n)]
    except OSError:
        return []
    for n in sorted(names, key=save_zip_key, reverse=True)[:50]:
        meta = save_read_manifest(os.path.join(folder, n))
        if not meta or meta.get("id") != game_id:
            continue
        num = lambda k: meta.get(k) if isinstance(meta.get(k), (int, float)) and not isinstance(meta.get(k), bool) else 0
        out.append({"name": n, "time": num("time"), "files": int(num("files")), "size": int(num("size")),
                    "reason": meta.get("reason") if meta.get("reason") in ("auto", "before-restore") else "auto",
                    "locked": len(meta.get("locked") or []) if isinstance(meta.get("locked"), list) else 0})
    return out


def save_view(game_id):
    """What the game's Save backups page shows."""
    g = save_game(game_id)
    if not g:
        return {"id": game_id, "covered": False}
    kind, folders = save_sources(g)
    state, chosen = save_state(game_id), save_chosen(game_id)
    backups = save_list_backups(game_id)
    return {"id": game_id, "covered": True, "title": g["title"], "kind": kind, "folders": folders, "chosen": chosen,
            "missing": bool(chosen and not folders), "backups": backups, "last": backups[0]["time"] if backups else 0,
            "tooLarge": bool(state.get("tooLarge")), "note": str(state.get("note") or ""), "running": save_game_running(game_id),
            **save_settings()}


def save_choose(game_id, path=None, reset=False):
    """The save folder chosen in the game's menu (path from the page's picker), or back to finding it (reset)."""
    if not save_game(game_id):
        raise ValueError(T("Save backups are for PC games"))
    with SAVE_LOCK:
        chosen = load(SAVE_FOLDERS, {}, DATA)
        chosen = chosen if isinstance(chosen, dict) else {}
        if reset:
            chosen.pop(game_id, None)
        else:
            problem = save_path_problem(path)
            if problem:
                raise ValueError(problem)
            if not os.path.isdir(path):
                raise ValueError(T("That folder isn't there any more"))
            chosen[game_id] = os.path.normpath(path)
        store(SAVE_FOLDERS, chosen, DATA)
    return save_view(game_id)


def save_after_session(game_ids):
    """session_end: each PC game that just closed gets a backup, a little later, in the background."""
    for game_id in dict.fromkeys(game_ids):
        if isinstance(game_id, str) and save_settings()["on"] and save_game(game_id):
            threading.Thread(target=save_backup_later, args=(game_id,), daemon=True).start()


def save_low_priority():
    """This thread's CPU and disk use at background priority (Windows), so a backup never slows the app or a game."""
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.GetCurrentThread.restype = ctypes.c_void_p
        if not k32.SetThreadPriority(ctypes.c_void_p(k32.GetCurrentThread()), 0x00010000):  # THREAD_MODE_BACKGROUND_BEGIN
            k32.SetThreadPriority(ctypes.c_void_p(k32.GetCurrentThread()), -2)  # THREAD_PRIORITY_LOWEST
    except (OSError, AttributeError):
        pass


def save_backup_later(game_id):
    try:
        save_low_priority()
        time.sleep(SAVE_DELAY[0])
        if save_game_running(game_id):  # started again, or only paused: next time it closes
            return
        if save_settings()["find"]:
            save_list_refresh()
        save_backup(game_id)
    except Exception:
        log_error()


# ---- restoring: only when the person chooses a backup and confirms twice
SAVE_DEVICES = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)(?:\..*)?", re.I)


def save_member_parts(info, sources):
    """The checked parts of one zip member ([source number, name, ...]), or raises ValueError: relative paths only, no
    "..", no drive letters or absolute paths, no backslashes, colons or device names, no links or encrypted entries, and
    only into a save folder the backup recorded."""
    n, orig = info.filename, info.orig_filename
    if ("\\" in orig or "\x00" in orig or ":" in n or n.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", n)
            or any(ord(c) < 32 for c in n) or len(n) > 600):
        raise ValueError(n)
    if info.flag_bits & 0x1 or (info.external_attr >> 16) & 0o170000 == 0o120000:
        raise ValueError(n)
    parts = n.split("/")
    if not parts[0].isdigit() or int(parts[0]) not in sources or len(parts) < 2:
        raise ValueError(n)
    for part in parts[1:]:
        if not part or part in (".", "..") or part != part.rstrip(". ") or SAVE_DEVICES.fullmatch(part) or len(part) > 255 or any(c in part for c in '<>"|?*'):
            raise ValueError(n)
    return [int(parts[0]), *parts[1:]]


def save_restore(game_id, name):
    """Puts a backup's files back into the game's save folder. Refused while the game runs. Every member is checked
    before anything is written, the folder as it is now is backed up first (so the restore can be undone), and files in
    the folder that aren't in the backup are left where they are. Returns {"restored", "safety", "failed"}."""
    import zipfile
    if not isinstance(name, str) or not SAVE_ZIP.fullmatch(name):
        raise ValueError(T("Choose one of this game's backups"))
    g = save_game(game_id)
    if not g:
        raise ValueError(T("Save backups are for PC games"))
    if save_game_running(game_id):
        raise ValueError(T("Close {title} first, then restore its saves", title=g['title']))
    path = os.path.join(save_backup_dir(game_id), name)
    if not os.path.isfile(path) or os.path.islink(path) or save_path_inside(path, save_root()) is None:
        raise ValueError(T("That backup isn't there any more"))
    with save_busy(game_id):
        meta = save_read_manifest(path)
        if not meta or meta.get("id") != game_id or not isinstance(meta.get("sources"), list):
            raise ValueError(T("That backup can't be read, so nothing was restored"))
        kind, folders = save_sources(g)
        now = {os.path.normcase(os.path.normpath(f)): f for f in folders}
        sources = {}
        for s in meta["sources"][:20]:
            if not (isinstance(s, dict) and isinstance(s.get("n"), int) and not isinstance(s.get("n"), bool) and isinstance(s.get("path"), str)):
                raise ValueError(T("That backup can't be read, so nothing was restored"))
            dest = now.get(os.path.normcase(os.path.normpath(s["path"])))
            if not dest or save_path_problem(dest):
                raise ValueError(T("That backup was made from {path}, which isn't this game's save folder now. Nothing was restored", path=s['path']))
            sources[s["n"]] = dest
        try:
            zf = zipfile.ZipFile(path)
        except (OSError, zipfile.BadZipFile):
            raise ValueError(T("That backup is damaged, so nothing was restored"))
        with zf:
            plan, seen, total = [], set(), 0
            infos = zf.infolist()
            if len(infos) > SAVE_FILES_MAX + 1:
                raise ValueError(T("That backup holds too many files, so nothing was restored"))
            for info in infos:
                if info.filename == "backup.json":
                    continue
                if info.filename.endswith("/"):
                    continue  # a folder entry: folders are made as files need them
                try:
                    parts = save_member_parts(info, sources)
                except ValueError:
                    raise ValueError(T("That backup holds a file with a path that isn't allowed, so nothing was restored"))
                if info.file_size > SAVE_FILE_MAX:
                    raise ValueError(T("That backup holds a file that is too big, so nothing was restored"))
                total += info.file_size
                if total > SAVE_FOLDER_MAX:
                    raise ValueError(T("That backup is too big, so nothing was restored"))
                folder = sources[parts[0]]
                target = os.path.normpath(os.path.join(folder, *parts[1:]))
                key = os.path.normcase(target)
                if key in seen or not key.startswith(os.path.normcase(os.path.normpath(folder)).rstrip(os.sep) + os.sep):
                    raise ValueError(T("That backup holds a file with a path that isn't allowed, so nothing was restored"))
                seen.add(key)
                problem = save_target_problem(folder, parts[1:])
                if problem:
                    raise ValueError(T("{problem}, so nothing was restored", problem=problem))
                plan.append((info, folder, parts[1:], target, "/".join(str(p) for p in parts)))
            if save_game_running(game_id):
                raise ValueError(T("Close {title} first, then restore its saves", title=g['title']))
            # the folder as it is now, first: a restore can be undone by restoring this one
            safety = save_backup_now(g, "before-restore", force=True, protect={name})
            if safety.get("why") == "too large":
                raise ValueError(T("The save folder is too large to back up first, so nothing was restored"))
            if not safety.get("made") and safety.get("why") != "empty":
                raise ValueError(T("The save folder couldn't be backed up first, so nothing was restored"))
            # a file the safety backup couldn't hold (in use, too big, only online) is never written over
            held = set()
            for m in [*(safety.get("locked") or []), *(s["path"] for s in safety.get("skipped") or [])]:
                n, _, rel = m.partition("/")
                if n.isdigit() and int(n) < len(safety.get("folders") or []) and rel:
                    held.add(os.path.normcase(os.path.normpath(os.path.join(safety["folders"][int(n)], *rel.split("/")))))
            if any(t == h or t.startswith(h + os.sep) for t in (os.path.normcase(p[3]) for p in plan) for h in held):
                raise ValueError(T("Some save files are in use and couldn't be backed up first, so nothing was restored. Close the game and try again"))
            restored, failed = 0, []
            for info, folder, rel, target, member in plan:
                try:
                    save_write_member(zf, info, folder, rel, target)
                    restored += 1
                except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, EOFError, NotImplementedError):
                    failed.append(member)
    save_state(game_id, sig=None)  # the next session's backup is made whatever the folder looks like then
    return {"restored": restored, "safety": safety.get("made"), "failed": failed[:50]}


def save_target_problem(folder, rel):
    """Why a file can't be written at folder/rel, or "": every folder on the way must be a real folder (no link or junction
    that could lead out of the save folder), and an existing file there must be a plain file."""
    cur = folder
    for i, part in enumerate(rel):
        cur = os.path.join(cur, part)
        if not os.path.lexists(cur):
            return ""
        try:
            st = os.lstat(cur)
        except OSError:
            return T("A save file can't be reached")
        last = i == len(rel) - 1
        if save_is_link(cur, st, not last or os.path.isdir(cur)):
            return T("The save folder holds a link where the backup has a file")
        if last and not os.path.isfile(cur):
            return T("The save folder holds a folder where the backup has a file")
        if not last and not os.path.isdir(cur):
            return T("The save folder holds a file where the backup has a folder")
    return ""


def save_write_member(zf, info, folder, rel, target):
    """One file from the zip into the save folder: folders made one at a time (each checked not to be a link), written to a
    temp file beside it, then swapped in. Never more bytes than the zip's directory said."""
    if save_target_problem(folder, rel):
        raise ValueError("path changed")
    cur = folder
    for part in rel[:-1]:
        cur = os.path.join(cur, part)
        if not os.path.lexists(cur):
            os.mkdir(cur)
    real, base = os.path.normcase(os.path.realpath(os.path.dirname(target))), os.path.normcase(os.path.realpath(folder))
    if real != base and not real.startswith(base.rstrip(os.sep) + os.sep):
        raise ValueError("outside")  # (a folder on the way was swapped for a link since it was checked)
    tmp = os.path.join(os.path.dirname(target), f".{rel[-1][:80]}.{os.getpid()}.restore-part")
    try:
        with zf.open(info) as src, open(tmp, "xb") as dst:
            got = 0
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                got += len(chunk)
                if got > info.file_size or got > SAVE_FILE_MAX:
                    raise ValueError("bigger than it said")
                dst.write(chunk)
        try:
            stamp = time.mktime(info.date_time + (0, 0, -1))
            os.utime(tmp, (stamp, stamp))
        except (OverflowError, ValueError, OSError):
            pass
        replace_retry(tmp, target)
    except BaseException:
        try:
            if os.path.lexists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------- back up and restore settings
# One zip file holds the choices that are the person's own: settings, profiles, favourites and play time, the artwork they
# chose, and a few small per-game choices. It leaves out whatever can be found or downloaded again (caches, tools, emulators),
# whatever belongs to this PC's running state (captures, logs, what a game paused) and the printer's access code. The sign-ins
# (accounts.json) go in only when asked. A restore reads the zip into a staging folder and checks all of it before it changes
# anything, keeps what it replaces in restore-undo-<time>/ (the last two are kept), and writes with temp file + os.replace.
BACKUP_FORMAT = 1
# (Never launch-games.json or sidebyside-games.json: games' launch options and side by side settings name programs to run,
# and a backup made elsewhere mustn't plant one.)
BACKUP_SHARED = ("config.json", "profiles.json", "display-games.json", "quickresume.json", "hud.json", "hud-card.json")
BACKUP_OPTIONAL = ("save-folders.json",)  # shared files an older backup lacks: a restore leaves the one here alone when the backup has none
BACKUP_OWN = ("overrides.json", "playlog.json", "sessions.json")  # each profile's own (accounts.json: only when asked)
BACKUP_OWN_OPTIONAL = ("filters.json",)  # a profile's own that an older backup lacks: a restore leaves the one here alone when the backup has none
BACKUP_TYPES = {"config.json": dict, "profiles.json": dict, "display-games.json": dict, "quickresume.json": list, "hud.json": dict,
                "hud-card.json": dict, "overrides.json": dict, "playlog.json": dict, "sessions.json": list, "accounts.json": dict, "filters.json": list,
                "profile.json": dict, "manifest.json": dict, "save-folders.json": dict}
BACKUP_IMG = (".png", ".jpg", ".jpeg", ".webp", ".gif")
BACKUP_MAX_JSON, BACKUP_MAX_IMG, BACKUP_MAX_TOTAL, BACKUP_MAX_MEMBERS = 5 * 1024 ** 2, 20 * 1024 ** 2, 300 * 1024 ** 2, 5000
_HEX8 = r"[0-9a-f]{8}"
# Every member a backup may hold, by pattern: anything else is refused, so a crafted zip can't put a file anywhere else
BACKUP_MEMBER = re.compile(
    r"manifest\.json|(?:config|profiles|display-games|quickresume|hud|hud-card|save-folders)\.json"
    rf"|profiles/(?:main|{_HEX8})/(?:overrides|playlog|sessions|accounts|filters)\.json"
    rf"|profiles/{_HEX8}/profile\.json"
    rf"|profiles/(?:main|{_HEX8})/avatar\.(?:png|jpg|jpeg|webp|gif)"
    r"|art/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,150}\.(?:png|jpg|jpeg|webp|gif)", re.ASCII)
BACKUP_DEVICES = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", re.I)  # names Windows opens as devices
BACKUP_UNDO_KEEP = 2


def backup_locks():
    """The locks a profile switch takes, and the config's: nothing changes these files while they are read or replaced."""
    import contextlib
    stack = contextlib.ExitStack()
    for lock in (PROFILE_LOCK, CONFIG_LOCK, GOG_LOCK, EPIC_LOCK, OVERRIDES_LOCK, SESSION_LOCK, PLAYLOG_LOCK):
        stack.enter_context(lock)
    return stack


def replace_retry(src, dst):
    for attempt in range(20):  # (Windows briefly refuses while another program reads the file)
        try:
            return os.replace(src, dst)
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def make_backup(folder, accounts=False):
    """Writes UltraFrontEnd-backup-<date>.zip into `folder` (never over an earlier one) and says what it holds."""
    import zipfile
    if not isinstance(folder, str) or not os.path.isdir(folder):
        raise ValueError(T("That folder isn't there any more"))
    with backup_locks():
        entries, blobs, skipped, total, profiles = [], {}, 0, 0, []  # entries: (member name, file); blobs: members made here
        art = set()

        def add(member, path, limit):
            nonlocal skipped, total
            size = os.path.getsize(path)
            if size > limit:
                if member.startswith("art/") or "avatar." in member:
                    skipped += 1  # (a picture too big to restore is left out, and counted)
                    return False
                raise ValueError(T("{name} is too big to put in a backup", name=os.path.basename(path)))
            total += size
            entries.append((member, path))
            return True

        for name in BACKUP_SHARED + BACKUP_OPTIONAL:
            if os.path.isfile(os.path.join(DATA, name)):
                add(name, os.path.join(DATA, name), BACKUP_MAX_JSON)
        if not os.path.isfile(os.path.join(DATA, "config.json")):  # (nothing saved yet: a restore still wants the file)
            blobs["config.json"] = "{}"
        listed = load("profiles.json", {})
        listed = listed if isinstance(listed, dict) else {}
        if not os.path.isfile(os.path.join(DATA, "profiles.json")) or listed.get("profiles", []) != profile_ids():  # no file, or one naming a profile that is gone: the list a restore can match
            blobs["profiles.json"] = json.dumps({**listed, "profiles": profile_ids(), "active": listed.get("active") if listed.get("active") in profile_ids() else ""}, indent=1)
            entries[:] = [e for e in entries if e[0] != "profiles.json"]
        for pid in ["", *profile_ids()]:
            base, tag = profile_folder(pid), pid or "main"
            profiles.append({"id": tag, "name": str(profile(pid).get("name") or "")[:32]})
            for name in [*BACKUP_OWN, *BACKUP_OWN_OPTIONAL, *(["accounts.json"] if accounts else []), *(["profile.json"] if pid else [])]:
                if os.path.isfile(os.path.join(base, name)):
                    add(f"profiles/{tag}/{name}", os.path.join(base, name), BACKUP_MAX_JSON)
            for pic in sorted(glob.glob(os.path.join(base, "avatar.*"))):
                if os.path.splitext(pic)[1].lower() in BACKUP_IMG:
                    add(f"profiles/{tag}/avatar{os.path.splitext(pic)[1].lower()}", pic, BACKUP_MAX_IMG)
                    break
            # the artwork this profile chose (covers, backgrounds, logos: set_art): what overrides.json names, no downloaded copies
            for o in (load("overrides.json", {}, base) or {}).values():
                for key in ("cover", "coverStill", "hero", "logo"):
                    n = o.get(key) if isinstance(o, dict) else None
                    if isinstance(n, str) and BACKUP_MEMBER.fullmatch("art/" + n) and ".." not in n and not BACKUP_DEVICES.fullmatch(n):
                        art.add(n)
        for n in sorted(art):
            if os.path.isfile(os.path.join(ART_DIR, n)):
                add("art/" + n, os.path.join(ART_DIR, n), BACKUP_MAX_IMG)
        if total > BACKUP_MAX_TOTAL:
            raise ValueError(T("Your settings and artwork are too big for one backup file"))
        manifest = {"format": BACKUP_FORMAT, "app": VERSION, "date": time.strftime("%Y-%m-%d %H:%M"), "accounts": bool(accounts),
                    "profiles": profiles, "files": len(entries), "skippedArt": skipped}
        stem = "UltraFrontEnd-backup-" + time.strftime("%Y-%m-%d")
        target = next(p for p in (os.path.join(folder, stem + ("" if n == 1 else f"-{n}") + ".zip") for n in range(1, 1000)) if not os.path.exists(p))
        part = target + ".part"
        try:
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("manifest.json", json.dumps(manifest, indent=1))
                for member, text in blobs.items():
                    zf.writestr(member, text)
                for member, path in entries:
                    zf.write(path, member)
            os.replace(part, target)
        except BaseException:
            try:
                os.remove(part)
            except OSError:
                pass
            raise
    return {"file": target, "name": os.path.basename(target), "profiles": len(profiles), "accounts": bool(accounts), "skipped": skipped}


def backup_read(path, stage):
    """Checks a backup zip all the way and writes its members into `stage` (a new folder), never anywhere else. Raises
    ValueError with a plain sentence for anything that isn't a backup this version can restore."""
    import zipfile
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise ValueError(T("That isn't an Ultra Front End backup"))
    with zf:
        infos = zf.infolist()
        if len(infos) > BACKUP_MAX_MEMBERS:
            raise ValueError(T("That file holds too many items to be a backup"))
        files = [i for i in infos if not i.filename.endswith("/")]
        if len({i.filename.lower() for i in files}) != len(files):
            raise ValueError(T("That backup lists the same file twice, so it wasn't used"))
        first = next((i for i in files if i.filename == "manifest.json"), None)
        if not first:
            raise ValueError(T("That isn't an Ultra Front End backup (it has no manifest)"))
        if first.file_size > 1024 ** 2:
            raise ValueError(T("That backup's manifest is too big, so it wasn't used"))
        try:
            manifest = json.loads(zf.read(first).decode("utf-8"))
        except (ValueError, zipfile.BadZipFile):
            raise ValueError(T("That backup's manifest can't be read, so it wasn't used"))
        fmt = manifest.get("format") if isinstance(manifest, dict) else None
        if not isinstance(fmt, int) or isinstance(fmt, bool) or fmt < 1:
            raise ValueError(T("That isn't an Ultra Front End backup (its manifest isn't one)"))
        if fmt > BACKUP_FORMAT:
            raise ValueError(T("That backup was made by a newer Ultra Front End. Update this one, then restore it"))
        mp = manifest.get("profiles")
        if not (isinstance(mp, list) and 1 <= len(mp) <= 500 and all(isinstance(p, dict) and isinstance(p.get("id"), str) for p in mp)):
            raise ValueError(T("That backup's profile list is damaged, so it wasn't used"))
        ids = [p["id"] for p in mp]
        if ids[0] != "main" or len(set(ids)) != len(ids) or not all(i == "main" or re.fullmatch(_HEX8, i) for i in ids):
            raise ValueError(T("That backup's profile list is damaged, so it wasn't used"))
        accounts = manifest.get("accounts")
        if not isinstance(accounts, bool):
            raise ValueError(T("That backup's manifest is damaged, so it wasn't used"))
        total = 0
        for i in infos:
            n = i.filename
            if n.endswith("/"):  # a folder entry: nothing is made from it, but a known one is no harm
                if i.file_size or not re.fullmatch(rf"(?:profiles|art|profiles/(?:main|{_HEX8}))/", n, re.ASCII):
                    raise ValueError(T("That backup holds something it shouldn't, so it wasn't used"))
                continue
            if "\\" in i.orig_filename or n.startswith("/") or ".." in n or ":" in n or not BACKUP_MEMBER.fullmatch(n):
                raise ValueError(T("That backup holds something it shouldn't, so it wasn't used"))
            if n.startswith("art/") and BACKUP_DEVICES.fullmatch(n[4:]):
                raise ValueError(T("That backup holds something it shouldn't, so it wasn't used"))
            m = re.match(r"profiles/(main|[0-9a-f]{8})/", n)
            if m and m.group(1) not in ids:
                raise ValueError(T("That backup holds a profile its manifest doesn't list, so it wasn't used"))
            if n.endswith("accounts.json") and not accounts:
                raise ValueError(T("That backup holds sign-ins its manifest doesn't mention, so it wasn't used"))
            if i.flag_bits & 0x1 or (i.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(T("That backup holds something it shouldn't, so it wasn't used"))
            if i.file_size > (BACKUP_MAX_JSON if n.endswith(".json") else BACKUP_MAX_IMG):
                raise ValueError(T("That backup holds a file that is too big, so it wasn't used"))
            total += i.file_size
            if total > BACKUP_MAX_TOTAL:
                raise ValueError(T("That backup is too big, so it wasn't used"))
        names = {i.filename for i in files}
        for need in ("config.json", "profiles.json"):
            if need not in names:
                raise ValueError(T("That backup has no {need}, so it wasn't used", need=need))
        for pid in ids[1:]:
            if f"profiles/{pid}/profile.json" not in names:
                raise ValueError(T("That backup is missing a profile's details, so it wasn't used"))
        # read each member (counting what really comes out, not what the directory says) into the staging folder
        os.makedirs(stage)
        staged, got, art = {}, 0, 0
        for k, i in enumerate(files):
            limit = BACKUP_MAX_JSON if i.filename.endswith(".json") else BACKUP_MAX_IMG
            out = os.path.join(stage, f"{k}.part")
            try:
                with zf.open(i) as src, open(out, "wb") as dst:
                    size = 0
                    while True:
                        chunk = src.read(1024 * 256)
                        if not chunk:
                            break
                        size += len(chunk)
                        got += len(chunk)
                        if size > limit or got > BACKUP_MAX_TOTAL:
                            raise ValueError(T("That backup holds a file that is too big, so it wasn't used"))
                        dst.write(chunk)
            except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError):
                raise ValueError(T("That backup is damaged, so it wasn't used"))
            if i.filename.endswith(".json"):
                try:
                    with open(out, "rb") as f:
                        data = json.loads(f.read().decode("utf-8"))
                except (ValueError, RecursionError):
                    raise ValueError(T("{name} in that backup is damaged, so it wasn't used", name=os.path.basename(i.filename)))
                if not isinstance(data, BACKUP_TYPES[os.path.basename(i.filename)]):
                    raise ValueError(T("{name} in that backup is damaged, so it wasn't used", name=os.path.basename(i.filename)))
                if i.filename.endswith("/filters.json"):
                    try:
                        clean_filters(data)
                    except ValueError:
                        raise ValueError(T("{name} in that backup is damaged, so it wasn't used", name="filters.json"))
            else:
                with open(out, "rb") as f:
                    head = f.read(12)
                if not (head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")) or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")):
                    raise ValueError(T("{name} in that backup isn't a picture, so it wasn't used", name=os.path.basename(i.filename)))
                art += i.filename.startswith("art/")
            staged[i.filename] = out
    # profiles.json must list the profiles the manifest does; a stale "active" one falls back to the first profile
    with open(staged["profiles.json"], encoding="utf-8") as f:
        listed = json.load(f)
    if listed.get("profiles", []) != ids[1:]:
        raise ValueError(T("That backup's profile list doesn't match its files, so it wasn't used"))
    active = listed.get("active", "")
    if active not in ["", *ids[1:]]:
        active = ""
        with open(staged["profiles.json"], "w", encoding="utf-8") as f:
            json.dump({**listed, "active": ""}, f, indent=1)
    names = [str(p.get("name") or "")[:32] or "Player" for p in mp]
    return {"staged": staged, "ids": ids, "accounts": accounts, "active": active,
            "summary": {"date": str(manifest.get("date") or "")[:20], "app": str(manifest.get("app") or "")[:20], "profiles": names,
                        "accounts": accounts, "art": art}}


def backup_stage_folder():
    """A new staging folder in the data folder (same drive as what it will replace); older ones a crash left are removed."""
    for old in glob.glob(os.path.join(DATA, "restore-stage-*")):
        shutil.rmtree(old, ignore_errors=True)
    return os.path.join(DATA, f"restore-stage-{os.getpid()}-{int(time.time() * 1000)}")


def backup_inspect(path):
    """What a backup holds, for the page to show before it asks. All of it is checked (and nothing is kept)."""
    stage = backup_stage_folder()
    try:
        return backup_read(path, stage)["summary"]
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def backup_undo_folders():
    """The restore-undo folders, newest first: [(when, folder)]."""
    found = []
    for folder in glob.glob(os.path.join(DATA, "restore-undo-*")):
        try:
            with open(os.path.join(folder, "undo.json"), encoding="utf-8") as f:
                found.append((float(json.load(f).get("at", 0)), folder))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return sorted(found, reverse=True)


def backup_status():
    undo = backup_undo_folders()
    return {"undo": {"at": undo[0][0]} if undo else None}


def backup_rel(rel):
    """A path under DATA from a relative name, or an error when the name leads anywhere else."""
    full = os.path.normpath(os.path.join(DATA, rel))
    if os.path.isabs(rel) or not full.startswith(os.path.normpath(DATA) + os.sep):
        raise ValueError(T("A path in the undo folder points outside the data folder"))
    return full


def backup_missing(cfg):
    """The folders and programs a restored config.json names that aren't on this PC (it may be another PC)."""
    paths = [cfg.get("romRoot")]
    for lib in cfg.get("libraries") or []:
        if isinstance(lib, dict) and lib.get("type") != "link":  # (a link is an address, not a file)
            paths += [lib.get("path"), lib.get("emulator")]
    for emu in (cfg.get("emulators") or {}).values():
        if isinstance(emu, dict):
            paths.append(emu.get("path"))
    out = []
    for p in paths:
        if isinstance(p, str) and p and p not in out and not os.path.exists(p):
            out.append(p)
    return out[:50]


def backup_adopt(pid):
    """What a profile switch does after the files change: the profile in use, and nothing kept in memory from the last one.
    Another profile put in use this way is locked if it has a PIN (its PIN wasn't asked for)."""
    if pid != PROFILE["id"]:
        PIN_OPEN.clear()
    PROFILE.update(id=pid, gen=PROFILE["gen"] + 1)
    forget_profile()
    threading.Thread(target=scan, args=[True], daemon=True).start()


def restore_backup(path, pin=None):
    """Replaces the settings with a backup's. Everything is checked first; what is replaced is kept for an undo. The profile
    in use's PIN first, when it has one."""
    busy = busy_with()
    if busy:
        raise ValueError(Tv(BUSY_FIRST[busy]))
    stage = backup_stage_folder()
    try:
        with PROFILE_LOCK:
            pin_check(PROFILE["id"], pin)
            info = backup_read(path, stage)
            with backup_locks():
                busy = busy_with()
                if busy:
                    raise ValueError(Tv(BUSY_FIRST[busy]))
                incoming = {}  # where it goes (relative to DATA) -> its staged file
                for member, src in info["staged"].items():
                    m = re.fullmatch(r"profiles/(main|[0-9a-f]{8})/(.+)", member)
                    if not m:
                        incoming[member] = src
                    elif m.group(1) == "main":
                        incoming[m.group(2)] = src
                    else:
                        incoming[f"profiles/{m.group(1)}/{m.group(2)}"] = src
                incoming.pop("manifest.json")
                have = lambda rel: os.path.isfile(os.path.join(DATA, rel))
                replace = {rel for rel in incoming if have(rel)}  # (written over)
                gone = [p for p in profile_ids() if p not in info["ids"]]  # profiles that aren't in the backup: moved aside whole
                ours = set(BACKUP_OWN) | set(BACKUP_OWN_OPTIONAL) | ({"accounts.json"} if info["accounts"] else set())
                caches = (PROFILE_FILES - ours - {"accounts.json", "first-seen.json"}) if info["accounts"] else set()  # (a cache of the accounts that were)
                for tag in info["ids"]:
                    base = "" if tag == "main" else f"profiles/{tag}/"
                    for name in [*ours, *caches, *(["profile.json"] if base else [])]:
                        if name in BACKUP_OWN_OPTIONAL and base + name not in incoming:
                            continue  # (an older backup has none: the saved filters here stay)
                        for rel in (base + name, base + name + ".bak"):
                            if have(rel):
                                replace.add(rel)
                    folder = DATA if tag == "main" else profile_folder(tag)
                    for pic in glob.glob(os.path.join(folder, "avatar.*")):
                        replace.add(base + os.path.basename(pic))
                for name in BACKUP_SHARED:
                    for rel in (name, name + ".bak"):
                        if have(rel):
                            replace.add(rel)
                art_gone = [os.path.relpath(f, DATA).replace(os.sep, "/") for pid in gone for f in glob.glob(os.path.join(ART_DIR, pid + "-*")) if os.path.isfile(f)]
                added = sorted(rel for rel in incoming if rel not in replace)
                added_dirs = [f"profiles/{t}" for t in info["ids"][1:] if not os.path.isdir(profile_folder(t))]
                undo = os.path.join(DATA, "restore-undo-" + time.strftime("%Y%m%d-%H%M%S"))
                while os.path.exists(undo):
                    undo += "-x"
                try:
                    os.makedirs(undo)
                    for rel in sorted(replace) + art_gone:
                        os.makedirs(os.path.dirname(os.path.join(undo, rel)), exist_ok=True)
                        shutil.copy2(os.path.join(DATA, rel), os.path.join(undo, rel))
                    with open(os.path.join(undo, "undo.json"), "w", encoding="utf-8") as f:
                        json.dump({"at": time.time(), "added": added, "addedDirs": added_dirs, "movedDirs": [f"profiles/{p}" for p in gone],
                                   "was": PROFILE["id"]}, f, indent=1)
                    for p in gone:  # (a profile that isn't in the backup is kept whole in the undo folder, not deleted)
                        os.makedirs(os.path.join(undo, "profiles"), exist_ok=True)
                        shutil.move(profile_folder(p), os.path.join(undo, "profiles", p))
                    for rel in art_gone:
                        os.remove(os.path.join(DATA, rel))
                    for rel in sorted(replace):
                        if rel not in incoming:
                            os.remove(os.path.join(DATA, rel))
                    for rel, src in incoming.items():
                        dest = os.path.join(DATA, rel)
                        os.makedirs(os.path.dirname(dest), exist_ok=True)
                        replace_retry(src, dest)
                except BaseException as e:  # nothing half done: what was replaced goes back
                    try:
                        backup_undo_apply(undo)
                    except Exception:
                        pass
                    shutil.rmtree(undo, ignore_errors=True)
                    if isinstance(e, (OSError, shutil.Error)):
                        raise ValueError(T("The restore couldn't finish, so your settings were put back as they were. Close other programs that may hold them, then try again"))
                    raise
                for old in backup_undo_folders()[BACKUP_UNDO_KEEP:]:
                    shutil.rmtree(old[1], ignore_errors=True)
                backup_adopt(info["active"])
                missing = backup_missing(load("config.json", {}))
        return {"missing": missing, "accounts": info["accounts"], "profile": info["active"]}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def backup_undo_apply(folder):
    """Puts back what the restore in `folder` replaced and takes away what it added."""
    with open(os.path.join(folder, "undo.json"), encoding="utf-8") as f:
        meta = json.load(f)
    for rel in meta.get("added") or []:
        try:
            os.remove(backup_rel(rel))
        except FileNotFoundError:
            pass
    for rel in meta.get("addedDirs") or []:
        if re.fullmatch(rf"profiles/{_HEX8}", rel):
            shutil.rmtree(backup_rel(rel), ignore_errors=True)
    for rel in meta.get("movedDirs") or []:
        if re.fullmatch(rf"profiles/{_HEX8}", rel) and os.path.isdir(os.path.join(folder, rel)):
            os.makedirs(os.path.join(DATA, "profiles"), exist_ok=True)
            shutil.rmtree(backup_rel(rel), ignore_errors=True)
            shutil.move(os.path.join(folder, rel), backup_rel(rel))
    for root, dirs, files in os.walk(folder):
        for name in files:
            src = os.path.join(root, name)
            rel = os.path.relpath(src, folder).replace(os.sep, "/")
            if rel == "undo.json":
                continue
            dest = backup_rel(rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".undo.tmp"
            shutil.copy2(src, tmp)
            replace_retry(tmp, dest)


def restore_undo(pin=None):
    """Brings back the settings from before the last restore (the profile in use's PIN first, when it has one)."""
    busy = busy_with()
    if busy:
        raise ValueError(Tv(BUSY_FIRST[busy]))
    with PROFILE_LOCK, backup_locks():
        pin_check(PROFILE["id"], pin)
        found = backup_undo_folders()
        if not found:
            raise ValueError(T("There's no restore to undo"))
        busy = busy_with()
        if busy:
            raise ValueError(Tv(BUSY_FIRST[busy]))
        try:
            backup_undo_apply(found[0][1])
        except (OSError, shutil.Error):
            raise ValueError(T("The undo couldn't finish. Close other programs that may hold your settings, then try again"))
        shutil.rmtree(found[0][1], ignore_errors=True)
        listed = load("profiles.json", {})
        active = listed.get("active") if isinstance(listed, dict) else ""
        backup_adopt(active if active in profile_ids() else "")
    return {"profile": PROFILE["id"]}


def note_start():
    """The copy that is (or is about to be) the helper says so, so an update can tell its new copy ran. Also written when that
    copy leaves an older helper running because a game had started: it works, it just waits."""
    if getattr(sys, "frozen", False):
        try:
            store("started.json", {"version": VERSION, "build": BUILD, "at": time.time()})
        except OSError:
            pass


def started_since(version, since):
    s = load("started.json", {})
    return s.get("version") == version and s.get("at", 0) >= since


def fail_version(version, days=1):
    """Leave a version alone for a while: it didn't start, or it isn't what its release says it is."""
    saved = load("update.json", {})
    failed = saved.get("failed") if isinstance(saved.get("failed"), dict) else {}
    store("update.json", {**saved, "failed": {**failed, version: time.time() + days * 86400}, "installing": None})


def follow_rename(path):
    """PyInstaller reads this copy's not-yet-used modules from its own exe, by name: after renaming the exe, read them from
    the new name, or the first screenshot or folder picker after an update would fail."""
    pyz = getattr(sys.modules.get("pyimod02_importers"), "pyz_archive", None)
    if pyz is not None and hasattr(pyz, "_filename"):
        pyz._filename = path


def close_window(hwnd, seconds=10):
    import ctypes
    ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)  # WM_CLOSE, as the tray's Exit does
    deadline = time.time() + seconds
    while frontend_window() and time.time() < deadline:
        time.sleep(0.2)
    return not frontend_window()


def install_update(ready, version, reopen=False):
    """Swap the new exe in (the running one is renamed, which Windows allows) and start it; it asks this copy to quit once it
    has taken over. If it never gets that far, the old exe goes back."""
    exe = frontend_exe()
    base = exe[:-4] if exe.lower().endswith(".exe") else exe
    old = base + ".old.exe"
    try:
        os.remove(old)
    except FileNotFoundError:
        pass
    except OSError:  # still running: a window from before an earlier update. Set this one aside under its own name
        old = f"{base}.old-{int(time.time())}.exe"
    os.replace(exe, old)
    follow_rename(old)
    try:
        os.replace(ready, exe)
    except OSError:
        os.replace(old, exe)
        follow_rename(exe)
        raise
    store("update.json", {**load("update.json", {}), "installing": version, "from": VERSION, "reopen": reopen})
    since = time.time()
    if start_alone(["--background"] + (["--port", str(PORT)] if PORT != 8137 else [])):
        for waited in range(900):  # counted, not timed: a PC that sleeps meanwhile doesn't make the new copy look dead
            time.sleep(1)
            if started_since(version, since):
                UPDATE["done"], UPDATE["state"] = version, "installed"  # it's taking over now, or will once the game ends
                return
            # three minutes, or longer while the new copy is still running (antivirus checking a new exe on a slow
            # handheld can hold its start for minutes): put back while it's coming up, it would take over anyway
            if waited >= 180 and not exe_processes(exe):
                break
        for pid in exe_processes(exe):  # still not up after 15 minutes: stopped before the old version goes back
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=0x08000000)
    fail_version(version)  # first, so it isn't tried again straight away whatever happens below
    try:
        os.replace(exe, f"{base}.bad-{int(time.time())}.exe")
    except OSError:
        pass  # gone (antivirus took it) or still held: putting the old one back below still works
    os.replace(old, exe)
    follow_rename(exe)
    UPDATE["state"], UPDATE["error"] = "", T("Version {version} didn't start, so this one was kept", version=version)


def update_step(action=None):
    """Ask GitHub if it's time, fetch a newer release, and install it if nothing is in the way. action comes from Settings:
    "check" asks GitHub now and gives a version that failed another go; "install" also goes ahead while the frontend is
    open (it closes, and the new copy opens it again)."""
    if updates_off() or UPDATE["done"] or not UPDATE_LOCK.acquire(blocking=False):
        return
    closed = False  # the frontend was closed for this install: it opens again if the install doesn't go through
    try:
        now = time.time()
        if not action and now < UPDATE["retry"]:
            return
        newer = False
        if not action and now - UPDATE["quick"] >= QUICK_EVERY - 1:  # each minute: has a newer release appeared?
            UPDATE["quick"] = now
            tag = latest_tag()
            known = (UPDATE["latest"] or {}).get("version") or VERSION
            newer = bool(tag) and version_key(tag) > version_key(known)
        if action or newer or now - UPDATE["checked"] > UPDATE_EVERY:
            UPDATE["checked"], UPDATE["state"] = now, "checking"
            UPDATE["latest"] = latest_release()
        rel, saved = UPDATE["latest"], load("update.json", {})
        failed = saved.get("failed") if isinstance(saved.get("failed"), dict) else {}
        if rel and action and rel["version"] in failed:
            failed.pop(rel["version"])
            store("update.json", {**saved, "failed": failed})
        if not rel or not rel.get("exe") or not wanted_release(rel) or failed.get(rel["version"], 0) > now:
            UPDATE["state"], UPDATE["error"] = "current", ""
            return
        exe, digest = frontend_exe(), rel["exe"]["sha256"]
        if exe_build(exe) != BUILD:  # the exe on disk isn't this copy any more: an update is in place, waiting to take over
            UPDATE["done"], UPDATE["state"] = rel["version"], "installed"
            return
        ready = update_paths()[1]
        if saved.get("ready") != digest or not os.path.isfile(ready):
            UPDATE["state"] = "downloading"
            download_update(rel)
            store("update.json", {**load("update.json", {}), "ready": digest})
        UPDATE["state"], UPDATE["error"] = "ready", ""
        busy = busy_with()
        if busy:
            if action == "install":
                UPDATE["error"] = Tv(BUSY_UNTIL[busy])
            return
        window = frontend_window()
        if window and action != "install":
            return  # it goes in once the frontend is closed
        if file_sha256(ready) != digest:  # changed since it was downloaded
            os.remove(ready)
            raise ValueError(T("the downloaded update changed on disk, so it will be fetched again"))
        if window and not close_window(window):
            raise ValueError(T("the frontend didn't close"))
        closed = bool(window)
        UPDATE["state"] = "installing"
        install_update(ready, rel["version"], reopen=bool(window))
        if closed and not UPDATE["done"]:  # the new version didn't start and the old one was put back
            open_frontend()
    except Exception as e:
        if closed and not UPDATE["done"]:
            try:
                open_frontend()
            except Exception:
                log_error()
        UPDATE["state"], UPDATE["error"] = "", T("Couldn't update: {error}", error=e)
        UPDATE["retry"] = time.time() + 3600  # a failed download or install waits an hour (Settings can try sooner)
    finally:
        UPDATE_LOCK.release()


def clean_after_update():
    """The exes an update leaves beside this one (the previous version, a bad one, a broken download), once they're not in use."""
    exe = frontend_exe()
    base = exe[:-4] if exe.lower().endswith(".exe") else exe
    for f in glob.glob(glob.escape(base) + ".old*.exe") + glob.glob(glob.escape(base) + ".bad-*.exe") + [exe + ".download"]:
        try:
            os.remove(f)
        except OSError:
            pass  # still running (a window from before the update) or already gone


def watch_updates():
    """In the helper, once it has the port: finish an update that just went in, then look for the next one now and then."""
    if updates_off():
        return
    saved = load("update.json", {})
    if saved.get("installing") == VERSION:  # this copy is the update: the page says so once, and reopens if it was open
        store("update.json", {**saved, "installing": None, "reopen": False,
                              "updated": {"version": VERSION, "from": saved.get("from"),
                                          "notes": (saved.get("release") or {}).get("notes", "")}})
        if saved.get("reopen"):
            threading.Thread(target=open_frontend, daemon=True).start()
    elif saved.get("installing"):  # the release said one version but its exe is another: don't install it over and over
        fail_version(saved["installing"], days=3650)
    clean_after_update()
    if PORT != 8137:
        return  # a test copy updates only when asked (Settings, or POST /api/update)
    wait_for_setup()  # (no look at GitHub before the privacy step has been answered)
    time.sleep(90)  # after the first scan, and after a takeover has settled
    while True:
        update_step()
        time.sleep(QUICK_EVERY)  # new releases are noticed, and a waiting update goes in, within a minute


def update_view():
    saved = load("update.json", {})
    rel = UPDATE["latest"] or saved.get("release") or {}
    newer = wanted_release(rel)
    return {"version": VERSION, "off": updates_off(), "state": UPDATE["state"], "error": UPDATE["error"],
            **({"progress": min(100, round(UPDATE["got"] * 100 / UPDATE["size"])), "got": UPDATE["got"], "size": UPDATE["size"]}
               if UPDATE["state"] == "downloading" and UPDATE["size"] else {}),
            "latest": rel.get("version") if newer else None, "notes": rel.get("notes", "") if newer else "", "updated": saved.get("updated")}


def update_paths():
    """Where an update is downloaded (part) and kept once checked (ready): beside the exe."""
    exe = frontend_exe()
    return exe + ".download", exe + ".new"


def emu_table():
    return EMU_INSTALL


def keep_running(fn):
    """Run a watcher in its own thread, starting it again if it fails (one bad moment shouldn't stop the controller
    for the rest of the session). A watcher that returns on its own (no XInput, say) stays stopped."""
    def run():
        while True:
            try:
                fn()
                return
            except Exception:
                log_error()
                time.sleep(1)
    threading.Thread(target=run, daemon=True).start()


def main():
    def start():
        # the controller first: the Xbox button works while the first scan (with its slow online lookups) runs
        if PORT == 8137:  # only the real helper (a test copy would fire every shortcut twice)
            keep_running(watch_controller)
            keep_running(watch_steam_button)
            keep_running(watch_running)
            keep_running(watch_focus)
            threading.Thread(target=warm_discover, daemon=True).start()
            keep_running(watch_key_guard)  # Steam's desktop keys kept out of games it didn't start
            keep_running(watch_pad_mouse)
        try:
            scan()
        except Exception:
            log_error()  # the next scan (a folder change, or the page asking) tries again
        keep_running(watch_folders)
        threading.Thread(target=lambda: (time.sleep(15), open_session() or (game_hdr_end(), game_display_end())), daemon=True).start()  # a game's HDR and display mode left by a crash
        keep_running(watch_keep_awake)  # the PC kept from sleeping while the app downloads or installs something
        try:  # the countdown tile's saved pictures (the tile is gone)
            shutil.rmtree(os.path.join(ART_DIR, "egg"), ignore_errors=True)
            os.remove(os.path.join(DATA, "egg.json"))
        except OSError:
            pass
        if STATE["scanned"]:  # (only with the library known: a game's copy is never taken for one that left it)
            threading.Thread(target=lambda: (time.sleep(120), clean_unpacked()), daemon=True).start()

        def tidy_art():  # saved artwork nothing asks for any more: a while after starting, then once a day
            time.sleep(600)
            while True:
                try:
                    prune_remote_art()
                except Exception:
                    log_error()
                time.sleep(86400)
        threading.Thread(target=tidy_art, daemon=True).start()
        if PORT == 8137:
            keep_running(watch_emulator_updates)  # the app's own emulators, kept up to date
            threading.Thread(target=sync_keep_on_screen, daemon=True).start()  # Settings › General › Keep games on screen
            try:
                import hud
                hud.T = T  # the panel's words in the language the page last reported
                hud.start(DATA, hud_visible, load("hud.json", {}).get("mode") if hud.presentmon(DATA) else "off")  # an extra: off until installed
            except Exception:
                log_error()
            sync_autostart()
            note_installed_version()
        warm_details()
    threading.Thread(target=start, daemon=True).start()
    if "--auto-exit" in sys.argv:
        # Started by the launcher: quit once the UI has been closed for two minutes.
        def watchdog():
            while time.time() - LAST_PING[0] < 120:
                time.sleep(10)
            os._exit(0)
        threading.Thread(target=watchdog, daemon=True).start()
    try:
        class Server(ThreadingHTTPServer):
            allow_reuse_address = False  # on Windows that lets a second helper bind the same port beside the first
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"Port {PORT} is busy; the frontend helper is probably already running.")
        return
    print(f"Game frontend on http://127.0.0.1:{PORT}")
    threading.Thread(target=watch_updates, daemon=True).start()  # once this copy really has the port
    server.serve_forever()


if __name__ == "__main__":
    main()
