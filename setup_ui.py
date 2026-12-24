"""Setup and Uninstall, in a window of Ultra Front End's own (app/setup.html).

UltraFrontEnd-Setup.exe is the app itself under another name: started under that name (or with --setup) it installs a
copy of itself into C:\\Ultra-Front-End\\App, beside the ROMs and Emulators folders (a folder users may make without an
administrator prompt, so the copy keeps updating itself; %LOCALAPPDATA%\\Programs\\Ultra Front End on a PC that won't allow
it, which is also where Setup installed before 1.2.5: an install there is moved over, settings and all), adds Start menu and desktop shortcuts and an entry in
Settings > Apps, then offers to open it. That entry runs the installed copy with --uninstall, which shows the same window.
With --silent (how winget runs it: --setup --silent, and --uninstall --silent) there's no window: it does the same work,
keeps the settings on uninstall, and exits 0 when it worked, 1 when it didn't.

Runs before the helper (server.py) is imported, so Setup never makes a data folder beside the download. Settings aren't
copied: the installed app finds the ones the copy used before where they are (server.data_folder). Only where that is a
rename (the same drive) do they come into the new folder; on another drive they stay, and the last page says where.
"""
import base64
import ctypes
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import winreg

import winuser

NAME = "Ultra Front End"
KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\UltraFrontEnd"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
LOCAL = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
OLD_TARGET = os.path.join(LOCAL, "Programs", NAME)  # where Setup installed before 1.2.5
HOME = os.path.join((os.environ.get("SystemDrive") or "C:") + os.sep, "Ultra-Front-End")  # App, ROMs and Emulators, side by side


def target():
    """C:\\Ultra-Front-End\\App, beside the ROMs and Emulators folders. A PC that doesn't let its users make folders on C:
    (some school or work PCs) gets the old place in the user's own app data instead, and so does a second person on this PC
    when the app there is someone else's: their settings and sign-ins aren't shared. A test can install elsewhere."""
    if os.environ.get("UFE_SETUP_TARGET"):
        return os.environ["UFE_SETUP_TARGET"]
    app = os.path.join(HOME, "App")
    if someone_elses_copy(app, HOME):
        return OLD_TARGET
    try:
        os.makedirs(app, exist_ok=True)
        probe = os.path.join(app, f".setup-{os.getpid()}")
        open(probe, "w").close()
        os.remove(probe)
        return app
    except OSError:
        return OLD_TARGET


def someone_elses_copy(app, around=""):
    """Whether the app (or its settings) in this folder is another Windows account's, or the folder around it is (whoever made
    that one can put another in this one's place). Not one this account installed, going by its own Settings > Apps entry,
    whoever made the folder."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            mine = str(winreg.QueryValueEx(k, "InstallLocation")[0]).rstrip("\\/")
        if os.path.normcase(os.path.abspath(mine)) == os.path.normcase(os.path.abspath(app)):
            return False
    except OSError:
        pass
    return any(p and winuser.someone_elses(p) for p in (around, app, os.path.join(app, "UltraFrontEnd.exe"), os.path.join(app, "data"),
                                                        os.path.join(app, "data", "config.json")))


def keep_to_this_account(app):
    """The app's folder just made for a first install: closed to the PC's other accounts, which could read the sign-ins in it or
    swap the program (a new folder on C: is open to all of them). Its ROMs and Emulators neighbours stay open as they were.
    One with anything in it already is left as it is: another account may be using it."""
    if os.path.normcase(app) == os.path.normcase(OLD_TARGET) or os.listdir(app):
        return
    home = os.path.dirname(app)
    if os.path.normcase(home) == os.path.normcase(HOME) and os.listdir(home) == [os.path.basename(app)]:
        winuser.keep_home(home)
    winuser.keep_private(app)


TARGET = OLD_TARGET  # set by main(): worked out only when Setup runs (this module is loaded at every start, to check for that)
NOTE = os.path.join(LOCAL, NAME, "settings-folder.txt")  # where the last copy's settings live (server.note_data_folder)
BUNDLE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(BUNDLE, "app")
PROGRAMS = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")
NO_WINDOW = 0x08000000


# ---------- language ----------
# Setup speaks the app's language, with the dictionary the app downloaded for it (data/lang/<code>.json, a language pack),
# written in English as T("...") like the app's. The language is the one the installed app shows: the app keeps it in
# data/lang.txt (server.note_lang); with no such file (a first install, or an app from before it), Windows' display language,
# the same pick the app makes at its first start (server.windows_language). Anything else, or any doubt: English.
_LANG = {}  # "code" and "dict", filled in on first use


def windows_language():
    """Windows' display language, where the app has a language for it (English for any other); the same as server.windows_language."""
    try:
        primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
    except (AttributeError, OSError):
        return "en"
    return {0x0A: "es", 0x16: "pt-BR", 0x0C: "fr", 0x07: "de"}.get(primary, "en")


def data_folders():
    """Where the installed app's data folder may be: where the app says its settings are, then the places an install keeps them."""
    folders = []
    try:
        with open(NOTE, encoding="utf-8") as f:
            folders.append(f.read().strip())
    except OSError:
        pass
    if getattr(sys, "frozen", False):
        folders.append(os.path.join(os.path.dirname(sys.executable), "data"))
    folders += [os.path.join(t, "data") for t in (TARGET, os.path.join(HOME, "App"), OLD_TARGET)] + [os.path.join(LOCAL, NAME, "data")]
    return [f for f in folders if f]


def pack_words(code):
    """A downloaded language's dictionary from the installed app's data folder ({} where there's none). Only entries with
    exactly the {placeholders}, tags and entities of their English are taken, as the app does: Setup shows them as HTML."""
    if not re.fullmatch(r"[a-z]{2,3}(-[A-Z]{2})?", code or ""):
        return {}
    marks = lambda t: tuple(sorted(r.findall(t)) for r in (re.compile(r"\{\w+\}"), re.compile(r"<[^>]*>|&#?\w+;")))
    for folder in data_folders():
        try:
            with open(os.path.join(folder, "lang", code + ".json"), encoding="utf-8-sig") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict):
            return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str) and v and len(v) <= 4000 and marks(k) == marks(v)}
    return {}


def saved_language():
    """The language the installed app was last showing (its data/lang.txt), or "" when no file says."""
    for folder in data_folders():
        try:
            with open(os.path.join(folder, "lang.txt"), encoding="utf-8") as f:
                code = f.read().strip()
        except (OSError, ValueError):
            continue
        if re.fullmatch(r"[a-z]{2,3}(-[A-Z]{2})?", code):
            return code
    return ""


def use_language(code=None):
    """Picks the language (the app's saved one, else Windows') and reads its dictionary; English where either can't be read."""
    code = code or saved_language() or windows_language()
    words = pack_words(code) if code != "en" else {}
    if not words:
        code = "en"
    _LANG.update(code=code, dict=words)
    return code


# Choosing one here (the button at the top left): the list and the language come from the project's own lang-packs folder,
# each checked against the size and SHA-256 the list gives, as the app does. The chosen one is put in the installed app's
# data folder at the end of the install (data/lang/<code>.json, its packs.json note and lang.txt), so the app opens in it.
PACKS_BASE = "https://raw.githubusercontent.com/ImSammyTTV/Ultra-Front-End/main/lang-packs/"
_CHOSEN = {}  # "code", and "data" + "entry" for a downloaded one: written at the end of the install
_LIST = []


def pack_get(name, limit):
    import urllib.parse
    import urllib.request
    req = urllib.request.Request(PACKS_BASE + urllib.parse.quote(name), headers={"User-Agent": "UltraFrontEnd-Setup"})
    with urllib.request.urlopen(req, timeout=20) as r:
        where = urllib.parse.urlparse(r.geturl())
        if where.scheme != "https" or where.hostname != "raw.githubusercontent.com":
            raise ValueError("unexpected")
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("too big")
    return data


def pack_list():
    if not _LIST:
        raw = json.loads(pack_get("languages.json", 256 * 1024).decode("utf-8-sig"))
        for e in (raw.get("languages") if isinstance(raw, dict) else raw or [])[:300]:
            if (isinstance(e, dict) and re.fullmatch(r"[a-z]{2,3}(-[A-Z]{2})?", str(e.get("code") or "")) and isinstance(e.get("name"), str)
                    and 0 < len(e["name"]) <= 40 and "<" not in e["name"] and isinstance(e.get("size"), int) and 0 < e["size"] <= 4 * 1024 * 1024
                    and re.fullmatch(r"[0-9a-f]{64}", str(e.get("sha256") or ""))):
                _LIST.append({"code": e["code"], "name": e["name"], "size": e["size"], "sha256": e["sha256"]})
    return _LIST


def choose_language(code):
    """Setup in another language, chosen from the list: downloaded and checked first. Returns "" or what went wrong."""
    import hashlib
    if code == "en":
        _CHOSEN.clear(); _CHOSEN["code"] = "en"
        _LANG.update(code="en", dict={})
        return ""
    entry = next((e for e in pack_list() if e["code"] == code), None)
    if not entry:
        return T("That language isn’t in the list")
    data = pack_get(code + ".json", entry["size"])
    if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
        return T("The download didn’t match the list, so nothing was installed")
    marks = lambda t: tuple(sorted(r.findall(t)) for r in (re.compile(r"\{\w+\}"), re.compile(r"<[^>]*>|&#?\w+;")))
    raw = json.loads(data.decode("utf-8-sig"))
    words = {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str) and v and len(v) <= 4000 and marks(k) == marks(v)} if isinstance(raw, dict) else {}
    if not words:
        return T("The download didn’t match the list, so nothing was installed")
    _CHOSEN.clear(); _CHOSEN.update(code=code, data=data, entry=entry)
    _LANG.update(code=code, dict=words)
    return ""


def lang_name():
    """The name of the language Setup speaks, in that language (from the list when it was read, else the pack's own note)."""
    code = _LANG.get("code", "en")
    if code == "en":
        return "English"
    for e in _LIST:
        if e["code"] == code:
            return e["name"]
    for folder in data_folders():
        try:
            with open(os.path.join(folder, "lang", "packs.json"), encoding="utf-8") as f:
                name = json.load(f).get(code, {}).get("name")
            if isinstance(name, str) and 0 < len(name) <= 40:
                return name
        except (OSError, ValueError, AttributeError):
            continue
    return code


def keep_chosen_language():
    """At the end of an install: the language chosen in Setup, put where the installed app looks for it."""
    if not _CHOSEN.get("code"):
        return
    try:
        with open(NOTE, encoding="utf-8") as f:
            folder = f.read().strip()
    except OSError:
        folder = ""
    for data_dir in ([folder] if folder and os.path.isdir(folder) else []) + [os.path.join(TARGET, "data"), os.path.join(LOCAL, NAME, "data")]:
        try:
            if _CHOSEN.get("data"):
                lang_dir = os.path.join(data_dir, "lang")
                os.makedirs(lang_dir, exist_ok=True)
                code, entry = _CHOSEN["code"], _CHOSEN["entry"]
                with open(os.path.join(lang_dir, code + ".json.tmp"), "wb") as f:
                    f.write(_CHOSEN["data"])
                os.replace(os.path.join(lang_dir, code + ".json.tmp"), os.path.join(lang_dir, code + ".json"))
                try:
                    with open(os.path.join(lang_dir, "packs.json"), encoding="utf-8") as f:
                        noted = json.load(f)
                except (OSError, ValueError):
                    noted = {}
                noted = noted if isinstance(noted, dict) else {}
                noted[code] = {"name": entry["name"], "sha256": entry["sha256"], "at": int(time.time())}
                with open(os.path.join(lang_dir, "packs.json"), "w", encoding="utf-8") as f:
                    json.dump(noted, f, ensure_ascii=False)
            os.makedirs(data_dir, exist_ok=True)
            with open(os.path.join(data_dir, "lang.txt"), "w", encoding="utf-8") as f:
                f.write(_CHOSEN["code"])
            return
        except OSError:
            continue


def T(text, **values):
    """A text in Setup's language, its {placeholders} filled in (tools/lang_check.py reads the literals)."""
    if "code" not in _LANG:
        use_language()
    text = _LANG["dict"].get(text, text)
    return re.sub(r"\{(\w+)\}", lambda m: str(values[m[1]]) if m[1] in values else m[0], text) if values else text


def is_setup():
    """Started as the installer: named UltraFrontEnd-Setup*.exe (a browser may add " (1)"), or with --setup."""
    name = os.path.basename(sys.executable if getattr(sys, "frozen", False) else sys.argv[0]).lower()
    return "--setup" in sys.argv or name.startswith("ultrafrontend-setup")


def first_start_of_download():
    """The plain UltraFrontEnd.exe opened for the first time from wherever it was saved (Downloads, the desktop): Setup
    runs instead, so the app, its settings, the ROMs and the emulators all end up together in C:\\Ultra-Front-End. Not for
    a copy that's already installed, one that already has settings beside it (someone keeping it portable), or a copy
    started with options (at sign-in, the overlay, a test on another port)."""
    if not getattr(sys, "frozen", False) or len(sys.argv) > 1:
        return False
    here = os.path.normcase(os.path.dirname(os.path.abspath(sys.executable)))
    if here in (os.path.normcase(os.path.join(HOME, "App")), os.path.normcase(OLD_TARGET)):
        return False
    if any(os.path.isfile(os.path.join(t, "UltraFrontEnd.exe")) and not someone_elses_copy(t) for t in (os.path.join(HOME, "App"), OLD_TARGET)):
        return False  # installed already: this download just runs (its settings are found where the installed copy keeps them)
    return not os.path.isfile(os.path.join(os.path.dirname(sys.executable), "data", "config.json"))


def version():
    """VERSION from server.py, read from its code without running it (running it would set up a data folder)."""
    import dis
    import importlib.util
    try:
        code = importlib.util.find_spec("server").loader.get_code("server")
        last = None
        for ins in dis.get_instructions(code):
            if ins.opname == "LOAD_CONST":
                last = ins.argval
            elif ins.opname == "STORE_NAME" and ins.argval == "VERSION" and isinstance(last, str):
                return last
    except Exception:
        pass
    return ""


def installed_version():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            v = str(winreg.QueryValueEx(k, "DisplayVersion")[0])
        return v if any(os.path.isfile(os.path.join(t, "UltraFrontEnd.exe")) for t in (TARGET, OLD_TARGET)) else ""
    except OSError:
        return ""


def old_install():
    """An install in the old place (AppData\\Local\\Programs), when Setup now installs somewhere else: moved over, settings and all."""
    same = os.path.normcase(os.path.abspath(OLD_TARGET)) == os.path.normcase(os.path.abspath(TARGET))
    return "" if same or not os.path.isfile(os.path.join(OLD_TARGET, "UltraFrontEnd.exe")) else OLD_TARGET


def settings_done(folder):
    """Whether a data folder holds a finished setup."""
    try:
        with open(os.path.join(folder, "config.json"), encoding="utf-8") as f:
            return bool((json.load(f).get("profile") or {}).get("setupDone"))
    except (OSError, ValueError, AttributeError):
        return False


def remove_old_install(old):
    """The old install's folder goes, unless its settings are still in it: they are moved out, never deleted unseen."""
    if not os.path.isdir(os.path.join(old, "data")):
        shutil.rmtree(old, ignore_errors=True)


HELD_WAIT = 5  # seconds a rename is tried again for


def rename_when_free(src, dst):
    """A rename, tried again for a few seconds while Windows says a file in the folder is open: a copy that was just stopped
    lets go of its files a moment later (its web view closes after it)."""
    end = time.monotonic() + HELD_WAIT
    while True:
        try:
            return os.rename(src, dst)
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.25)


def stop_copies(folder, only_ours=False):
    """Ends Ultra Front End running from this folder (the window and the helper in the tray), and no other copy. Not this
    program, nor the one-file exe's own launcher that started it (its parent): killing that would end it with -1.
    only_ours: for a folder that is not the app's own (Downloads): nothing but a program named like Ultra Front End."""
    enc = base64.b64encode(folder.rstrip("\\").encode("utf-16-le")).decode()
    ours = " -and $_.Name -match '^(ultrafrontend|ultra front end|game frontend)'" if only_ours else ""
    script = (f"$d = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('{enc}')) + '\\'; "
              f"Get-Process -ErrorAction SilentlyContinue | Where-Object {{ $_.Id -ne {os.getpid()} -and $_.Id -ne {os.getppid()} -and $_.Path -and "
              f"$_.Path.StartsWith($d, [StringComparison]::OrdinalIgnoreCase){ours} }} | Stop-Process -Force")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode()],
                   capture_output=True, timeout=60, creationflags=NO_WINDOW)


def shortcut(path, target):
    """A .lnk through Windows' own shortcut object (paths passed as data, base64, so no name can break the script)."""
    enc = lambda s: base64.b64encode(s.encode("utf-16-le")).decode()
    dec = lambda s: f"([Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('{enc(s)}')))"
    script = (f"$l = (New-Object -ComObject WScript.Shell).CreateShortcut({dec(path)}); $l.TargetPath = {dec(target)}; "
              f"$l.WorkingDirectory = {dec(os.path.dirname(target))}; $l.IconLocation = {dec(target + ',0')}; "
              f"$l.Description = {dec(NAME)}; $l.Save()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode()],
                   capture_output=True, timeout=60, creationflags=NO_WINDOW)
    if not os.path.isfile(path):
        raise OSError(T("Windows didn't make the shortcut {path}", path=path))


def desktop():
    """The desktop folder, wherever it is (OneDrive can move it)."""
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
        return buf.value
    return os.path.join(os.path.expanduser("~"), "Desktop")


def clear_keep_on_screen():
    """Uninstall: takes away the SDL switch Settings › General › Keep games on screen put in the account's environment
    (server.keep_on_screen), only when it still holds the app's own "0", and tells Windows."""
    name = "SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            if str(winreg.QueryValueEx(k, name)[0]) != "0":
                return
            winreg.DeleteValue(k, name)
    except OSError:
        return
    result = ctypes.c_size_t()
    ctypes.windll.user32.SendMessageTimeoutW(ctypes.c_void_p(0xFFFF), 0x001A, 0, "Environment", 0x0002, 3000, ctypes.byref(result))


HOME_APP_KEY = r"Software\Ultra Front End\Home app"  # (server.py HOME_APP_NAME, HOME_APP_KEY, HOME_APP_DIR)


def remove_home_app():
    """Uninstall: the experimental full-screen mode home app, if it was added (Settings › General). Windows' registration
    of the package for this account goes (a fixed command for the package's own name: no administrator rights), then the
    values its stub reads and the package's copy in the data folder. A package Windows won't remove keeps its files, so
    it isn't left broken."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, HOME_APP_KEY) as k:
            folder = str(winreg.QueryValueEx(k, "Folder")[0])
    except OSError:
        folder = ""
    script = ("$ProgressPreference = 'SilentlyContinue'; Get-AppxPackage -Name 'UltraFrontEnd.HomeApp' | Remove-AppxPackage; "
              "if (Get-AppxPackage -Name 'UltraFrontEnd.HomeApp') { exit 1 }")
    try:
        if subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode()],
                          capture_output=True, timeout=120, creationflags=NO_WINDOW).returncode:
            return
    except (OSError, subprocess.SubprocessError):
        return
    if (folder and os.path.basename(folder.rstrip("\\/")).lower() == "windows-home-app"
            and os.path.isfile(os.path.join(folder, "AppxManifest.xml"))):
        shutil.rmtree(folder, ignore_errors=True)
    for key in (HOME_APP_KEY, os.path.dirname(HOME_APP_KEY)):
        try:
            if key != HOME_APP_KEY:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                    if winreg.QueryInfoKey(k)[:2] != (0, 0):  # (anything else in it, and it stays)
                        continue
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except OSError:
            pass


def settings_folders(folder):
    """The settings of the app in `folder`: its own data folder first. They can live outside it too (an older download's, or
    the user's app data when the folder wasn't writable): wherever the note says, and the app-data one. Only a folder that is
    this app's settings (named data, with its config.json in it) counts, and never what another account made."""
    places = [os.path.join(LOCAL, NAME, "data")]
    try:
        with open(NOTE, encoding="utf-8") as f:
            places.append(f.read().strip())
    except OSError:
        pass
    found = [] if winuser.someone_elses(folder) else [os.path.abspath(os.path.join(folder, "data"))]
    for d in places:
        d = os.path.abspath(d) if d else ""
        if (d and os.path.normcase(d) not in [os.path.normcase(f) for f in found] and os.path.basename(d).lower() == "data"
                and os.path.isfile(os.path.join(d, "config.json")) and not winuser.someone_elses(os.path.dirname(d))):
            found.append(d)
    return found


def game_saves(data):
    """The game saves in a settings folder, which nothing can bring back: the emulator saves of each profile but the first
    (those a restore or its undo put aside too), side by side's second copies, what playing left in an unpacked game, and
    the save backups. Returns the files and folders."""
    def files(top):
        return [os.path.join(d, n) for d, _, names in os.walk(top) for n in names]
    here = glob.escape(data)
    found = [f for p in ("save-backups", "profiles/*/saves", "restore-und*/profiles/*/saves", "sidebyside/copy2-*")
             for f in glob.glob(os.path.join(here, *p.split("/"))) if files(f)]
    for game in glob.glob(os.path.join(here, "unpacked", "*")):
        if not os.path.isdir(game) or game.endswith(".part"):
            continue
        try:  # the note beside it says what the archive brought (server.unpacked_note)
            with open(game + ".done", encoding="utf-8") as f:
                brought = {os.path.normcase(os.path.normpath(k)): v for k, v in json.load(f)["files"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            brought = {}  # (it can't be told: all of it is kept)
        for path in files(game):
            was = brought.get(os.path.normcase(os.path.relpath(path, game)))
            try:
                st = os.stat(path)
                same = bool(was) and st.st_size == was[0] and abs(st.st_mtime - was[1]) <= 2
            except (OSError, TypeError, IndexError):
                same = False
            if not same:
                found.append(path)
    return found


def wipe_settings(folder, keep):
    """Deletes what is in a settings folder but for the paths in `keep`. A link to a folder somewhere else is never gone into."""
    low = lambda p: os.path.normcase(os.path.abspath(p))
    keep = {low(p) for p in keep}
    holds = {up for p in keep for up in parents(p)}
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        link = os.path.islink(path) or getattr(os.path, "isjunction", lambda p: False)(path)
        if low(path) in keep or link and low(path) in holds:
            continue
        if low(path) in holds:
            wipe_settings(path, keep)
            continue
        for _ in range(5):  # (something the app started may still be closing; and nothing "read-only" can be deleted)
            try:
                if link:
                    os.rmdir(path) if os.path.isdir(path) else os.remove(path)
                elif os.path.isdir(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
                break
            except OSError:
                for d, dirs, inside in [] if link else os.walk(path):
                    for n in dirs + inside:
                        try:
                            os.chmod(os.path.join(d, n), 0o700)
                        except OSError:
                            pass
                try:
                    os.chmod(path, 0o700)
                except OSError:
                    pass
                time.sleep(0.2)


def parents(path):
    while os.path.dirname(path) != path:
        path = os.path.dirname(path)
        yield path


class Work:
    """What the page shows while Setup or Uninstall runs."""
    def __init__(self):
        self.progress, self.step, self.error, self.done, self.kept, self.left = 0.0, "", "", False, True, ""  # left: where settings stayed
        self.saves = []  # settings folders deleted but for the game saves in them


class Api:
    def __init__(self, mode):
        self.mode, self.work, self.window = mode, Work(), None

    def info(self):
        here = os.path.dirname(sys.executable) if self.mode == "uninstall" and getattr(sys, "frozen", False) else TARGET
        return {"mode": self.mode, "version": version(), "installed": installed_version(), "target": here,
                "user": os.environ.get("USERNAME") or "you", "langName": lang_name(),
                "saves": self.mode == "uninstall" and any(game_saves(d) for d in settings_folders(here))}

    def languages(self):
        """The language button's list: English first, then the project's list by name (English alone when it can't be read)."""
        try:
            listed = sorted(({"code": e["code"], "name": e["name"]} for e in pack_list()), key=lambda e: e["name"].casefold())
        except Exception:
            listed = []
        return {"current": _LANG.get("code", "en"), "list": [{"code": "en", "name": "English"}] + listed, "offline": not listed}

    def language(self, code):
        """Setup in the chosen language: the page is drawn again in it."""
        try:
            wrong = choose_language(str(code or ""))
        except Exception:
            wrong = T("Couldn’t download that language. Check the internet connection")
        if wrong:
            return wrong
        self.window.load_html(page_html())
        return ""

    def state(self):
        w = self.work
        return {"progress": w.progress, "step": w.step, "error": w.error, "done": w.done, "kept": w.kept, "saves": w.saves, "left": w.left}

    def install(self, want_desktop, count_me=False):
        self.work = Work()
        self.count_me = bool(count_me)
        threading.Thread(target=self._run, args=[self._install, bool(want_desktop)], daemon=True).start()

    def uninstall(self, wipe, drop_saves=False):
        self.work = Work()
        self.drop_saves = bool(drop_saves)
        threading.Thread(target=self._run, args=[self._uninstall, bool(wipe)], daemon=True).start()

    def _run(self, job, arg):
        try:
            job(arg)
            self.work.progress, self.work.done = 1.0, True
        except Exception as e:  # said in words on the page, with Try again
            self.work.error = T("That didn't work: {error}", error=e)

    def _say(self, step, progress):
        self.work.step, self.work.progress = step, progress

    def _install(self, want_desktop):
        exe = os.path.join(TARGET, "UltraFrontEnd.exe")
        self._say(T("Closing Ultra Front End if it's open…"), 0.04)
        stop_copies(TARGET)
        os.makedirs(TARGET, exist_ok=True)
        keep_to_this_account(TARGET)
        old = old_install()
        if old:  # installed in the old place before: its settings come too, and the old copy goes
            self._say(T("Moving your settings to the new folder…"), 0.06)
            stop_copies(old)
            self._move_settings(os.path.join(old, "data"), os.path.join(TARGET, "data"))
        self._bring_settings()
        if os.path.isfile(exe):  # a copy that's still closing can be renamed, not overwritten: the app removes the old one later
            try:
                os.remove(exe)
            except OSError:
                os.replace(exe, os.path.join(TARGET, f"UltraFrontEnd.old-{int(time.time())}.exe"))
        source = sys.executable if getattr(sys, "frozen", False) else None
        if not source:
            raise OSError(T("Setup only installs from the built UltraFrontEnd-Setup.exe"))
        total, done = os.path.getsize(source), 0
        with open(source, "rb") as src, open(exe + ".part", "wb") as dst:
            while chunk := src.read(1 << 20):
                dst.write(chunk)
                done += len(chunk)
                self._say(T("Copying the app…"), 0.08 + 0.62 * done / total)
        os.replace(exe + ".part", exe)
        notices = os.path.join(BUNDLE, "THIRD_PARTY_NOTICES.md")
        if os.path.isfile(notices):
            shutil.copyfile(notices, os.path.join(TARGET, "THIRD_PARTY_NOTICES.md"))
        self._say(T("Adding it to the Start menu…"), 0.74)
        os.makedirs(PROGRAMS, exist_ok=True)
        shortcut(os.path.join(PROGRAMS, f"{NAME}.lnk"), exe)
        place = os.path.join(desktop(), f"{NAME}.lnk")
        if want_desktop:
            self._say(T("Putting a shortcut on the desktop…"), 0.84)
            shortcut(place, exe)
        elif want_desktop is not None and os.path.isfile(place):  # (None, a silent install: one already there stays)
            os.remove(place)
        if getattr(self, "count_me", False):  # (ticked: the app turns on Count me as a user when it starts; unticked changes nothing)
            os.makedirs(os.path.join(TARGET, "data"), exist_ok=True)
            with open(os.path.join(TARGET, "data", "count-yes"), "w") as f:
                f.write("1")
        self._say(T("Adding it to Settings › Apps…"), 0.94)
        size = sum(os.path.getsize(os.path.join(TARGET, f)) for f in os.listdir(TARGET) if os.path.isfile(os.path.join(TARGET, f))) // 1024
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            for name, value in (("DisplayName", NAME), ("DisplayVersion", version()), ("Publisher", "ImSammyTTV"),
                                ("DisplayIcon", f"{exe},0"), ("InstallLocation", TARGET), ("UninstallString", f'"{exe}" --uninstall'),
                                ("QuietUninstallString", f'"{exe}" --uninstall --silent'), ("URLInfoAbout", "https://github.com/ImSammyTTV/Ultra-Front-End")):
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
            for name, value in (("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", size)):
                winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, value)
        keep_chosen_language()
        if old:
            self._say(T("Removing the old copy…"), 0.97)
            remove_old_install(old)  # (its settings are in the new folder now, or it stays)
        self._say(T("Done"), 1.0)

    def _bring_settings(self):
        """A plain download run before Setup keeps its settings beside it, and the installed app goes on using them there: where
        that is a rename (the same drive, so instant at any size) they come into the new folder, else they stay and are named."""
        try:
            with open(NOTE, encoding="utf-8") as f:
                noted = f.read().strip()
        except OSError:
            return
        new = os.path.join(TARGET, "data")
        same = lambda a, b: os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
        if (not noted or os.path.basename(noted.rstrip("\\/")).lower() != "data" or same(noted, new) or same(noted, os.path.join(LOCAL, NAME, "data"))
                or not settings_done(noted) or settings_done(new)):  # (the app's own app data folder is safe where it is)
            return
        home_app = os.path.isdir(os.path.join(noted, "windows-home-app"))  # (Windows starts the home app from where its files are: they stay)
        theirs = winuser.someone_elses(os.path.dirname(os.path.abspath(noted)))  # (another account's, used by this one too: never taken from it)
        if not home_app and not theirs and os.path.splitdrive(os.path.abspath(noted))[0].lower() == os.path.splitdrive(os.path.abspath(TARGET))[0].lower():
            self._say(T("Moving your settings to the new folder…"), 0.06)
            try:
                stop_copies(os.path.dirname(os.path.abspath(noted)), only_ours=True)
                self._move_settings(noted, new, rename_only=True)
                if not os.path.isdir(noted):  # come over: closed to the PC's other accounts like the app's folder (a rename keeps the rights it had)
                    winuser.keep_private(new)
            except (OSError, subprocess.SubprocessError):  # (they stay where they are, and the install goes on)
                pass
        if os.path.isdir(noted) and not same(noted, new) and settings_done(noted):
            self.work.left = os.path.abspath(noted)  # (the last page says where)

    def _move_settings(self, src, dst, rename_only=False):
        """The old install's data folder into the new one: a rename on the same drive. One that's already set up there is
        kept, and the note of where the settings are points at the new place. rename_only: no copy when the rename fails."""
        if not os.path.isdir(src) or settings_done(dst):
            return
        aside = ""
        if os.path.isdir(dst):  # an empty start made there earlier: set aside, not deleted
            aside = f"{dst}.before-{int(time.time())}"
            os.replace(dst, aside)
        try:
            rename_when_free(src, dst)  # same drive: instant
        except OSError:  # a file in it is open, or it's another drive: copied beside it, and the whole copy takes the place
            if rename_only:
                if aside:  # (nothing came, so what was there goes back)
                    os.replace(aside, dst)
                return
            part = f"{dst}.moving"
            shutil.rmtree(part, ignore_errors=True)  # (what a try before left)
            shutil.copytree(src, part)
            os.replace(part, dst)
            shutil.rmtree(src, ignore_errors=True)
        try:
            with open(NOTE, encoding="utf-8") as f:
                noted = f.read().strip()
        except OSError:
            noted = ""
        if not noted or os.path.normcase(os.path.abspath(noted)) == os.path.normcase(os.path.abspath(src)):
            os.makedirs(os.path.dirname(NOTE), exist_ok=True)
            with open(NOTE, "w", encoding="utf-8") as f:
                f.write(dst)

    def _uninstall(self, wipe):
        folder = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else TARGET
        # made by another account that uses it too (Setup up to 1.3.4 put everyone's in one folder): only this account's part goes
        shared = winuser.someone_elses(folder)
        self._say(T("Closing Ultra Front End…"), 0.15)
        stop_copies(folder)
        self._say(T("Removing shortcuts…"), 0.4)
        for lnk in (os.path.join(PROGRAMS, f"{NAME}.lnk"), os.path.join(desktop(), f"{NAME}.lnk")):
            try:
                os.remove(lnk)
            except OSError:
                pass
        self._say(T("Removing it from Settings › Apps…"), 0.6)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                for name in (NAME, "Game Frontend"):
                    try:
                        winreg.DeleteValue(k, name)
                    except OSError:
                        pass
        except OSError:
            pass
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
        except OSError:
            pass
        self._say(T("Undoing Keep games on screen…"), 0.68)
        clear_keep_on_screen()
        self._say(T("Removing the full-screen mode home app, if it was added…"), 0.7)
        remove_home_app()
        if wipe:
            self._say(T("Deleting your settings…"), 0.75)
            own = os.path.abspath(os.path.join(folder, "data"))
            for d in settings_folders(folder):
                saves = [] if getattr(self, "drop_saves", False) else game_saves(d)
                if saves:  # game saves in it: they stay, unless the second tick said otherwise
                    wipe_settings(d, saves)
                    self.work.saves.append(d)
                elif d != own:
                    shutil.rmtree(d, ignore_errors=True)
            try:
                os.remove(NOTE)
            except OSError:
                pass
        self.work.kept = not wipe or shared
        self.removal = None if shared else (folder, wipe and own not in self.work.saves)  # the folder itself goes once this program has left (a running exe can't be deleted)
        self._say(T("Done"), 1.0)

    def open_app(self):
        exe = os.path.join(TARGET, "UltraFrontEnd.exe")
        subprocess.Popen([exe], cwd=TARGET, creationflags=0x00000008 | 0x00000200, close_fds=True)  # detached
        self.close()

    def close(self):
        removal = getattr(self, "removal", None)
        if removal:
            folder, wipe = removal
            enc = lambda text: base64.b64encode(text.encode("utf-16-le")).decode()
            script = (f"Start-Sleep -Seconds 2; $f = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('{enc(folder)}')); "
                      + ("Remove-Item -LiteralPath $f -Recurse -Force -ErrorAction SilentlyContinue" if wipe
                         else "Get-ChildItem -LiteralPath $f | Where-Object { $_.Name -ne 'data' } | "
                              "ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }")
                      # C:\Ultra-Front-End itself goes only if nothing is left in it (ROMs and emulators stay where they are)
                      + "; $p = Split-Path -LiteralPath $f; if ((Split-Path -Leaf $p) -eq 'Ultra-Front-End' -and "
                        "-not (Get-ChildItem -LiteralPath $p -Force -ErrorAction SilentlyContinue)) { Remove-Item -LiteralPath $p -ErrorAction SilentlyContinue }")
            subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc(script)],
                             creationflags=0x00000200 | NO_WINDOW, close_fds=True)
        if self.window:
            self.window.destroy()


def page_html():
    with open(os.path.join(APP, "setup.html"), encoding="utf-8") as f:
        return f.read().replace("{/*L10N*/}", json.dumps({"lang": _LANG["code"], "dict": _LANG["dict"]}).replace("</", "<\\/")).replace('src="icon.png"', 'src="data:image/png;base64,'
                                + base64.b64encode(open(os.path.join(APP, "icon.png"), "rb").read()).decode() + '"')


def round_corners(window):
    """Windows 11's rounded corners and shadow on the borderless window."""
    try:
        hwnd = window.native.Handle.ToInt32()
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass


def main(mode="install"):
    global TARGET
    import webview
    if mode == "install":
        TARGET = target()
    elif getattr(sys, "frozen", False):
        TARGET = os.path.dirname(sys.executable)  # Uninstall removes the copy it was started from
    use_language()  # (after TARGET: the installed app's saved language is looked for there)
    api = Api(mode)
    if "--silent" in sys.argv:  # winget: no window, no questions (no desktop shortcut; settings kept on uninstall)
        if mode == "install":
            api._run(api._install, None)
        else:
            api._run(api._uninstall, False)
        if api.work.error:
            sys.stderr.write(api.work.error + "\n")
            raise SystemExit(1)
        api.close()  # (an uninstall's folder goes once this has exited)
        raise SystemExit(0)
    page = page_html()
    title = T("Ultra Front End Uninstall") if mode == "uninstall" else T("Ultra Front End Setup")
    api.window = webview.create_window(title, html=page, js_api=api, width=820, height=540, resizable=False, frameless=True,
                                       easy_drag=False, background_color="#070c1a")
    api.window.events.shown += lambda: round_corners(api.window)
    webview.start(private_mode=True)
