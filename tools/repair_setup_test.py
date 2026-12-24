"""Proves the repairs to Setup, the setup guide and moving folders, on functions cut out of server.py, setup_ui.py and app.js.

    python tools/repair_setup_test.py [SERVER.PY [SETUP_UI.PY [APP.JS]]]   the ones of this project, or others (older ones fail)

Nothing of the app is started: each part runs in a temp folder of its own. Windows only, no window, no network, under a minute.
"""
import ast
import builtins
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "server.py")
SETUP = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.join(ROOT, "setup_ui.py")
APPJS = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else os.path.join(ROOT, "app", "app.js")
TMP = tempfile.mkdtemp(prefix="ufe-repair-")
FAILED = []


def index(path):
    """Every top-level name of a Python file -> the statement that makes it."""
    found = {}
    with open(path, encoding="utf-8") as f:
        for node in ast.parse(f.read()).body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                found[node.name] = node
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    for x in ast.walk(target):
                        if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
                            found.setdefault(x.id, node)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    found[(a.asname or a.name).split(".")[0]] = node
    return found


NAMES = {SERVER: index(SERVER), SETUP: index(SETUP)}


def cut(want, source=SERVER, **stubs):
    """The functions named, with whatever of the file they lean on, and `stubs` in place of the rest."""
    names = NAMES[source]
    data = tempfile.mkdtemp(dir=TMP)
    ns = {"__name__": "cut", "__file__": source, "DATA": data, "ROOT": data, "MAC": False, "T": lambda s, **k: s.format(**k) if k else s,
          "log_error": lambda: ns["errors"].append(repr(sys.exc_info()[1])), "errors": [], **stubs}
    nodes, todo = {}, list(want)
    while todo:
        name = todo.pop()
        if name in stubs or name in ns or name not in names or id(names[name]) in nodes:
            continue
        nodes[id(names[name])] = names[name]
        todo += [x.id for x in ast.walk(names[name]) if isinstance(x, ast.Name) and not hasattr(builtins, x.id)]
    for node in sorted(nodes.values(), key=lambda n: n.lineno):
        try:
            exec(compile(ast.Module(body=[node], type_ignores=[]), source, "exec"), ns)
        except (ImportError, NameError):
            pass  # (another file of the app, and what is made with it: not needed here)
    ns.update(stubs)
    return ns


def method(source, cls, name, **stubs):
    """One method of a class (or several: a list), as functions (their `self` is whatever is passed), with the names of its file and `stubs`."""
    ns = cut(["os", "shutil", "time", "json", "remove_old_install", "settings_done", "stop_copies", "rename_when_free", "subprocess"], source, **stubs)
    for c in ast.parse(open(source, encoding="utf-8").read()).body:
        if isinstance(c, ast.ClassDef) and c.name == cls:
            for fn in c.body:
                if isinstance(fn, ast.FunctionDef) and fn.name in ([name] if isinstance(name, str) else name):
                    exec(compile(ast.Module(body=[fn], type_ignores=[]), source, "exec"), ns)
    return ns


def check(what, ok, note=""):
    print(("  ok    " if ok else "  FAIL  ") + what + (f"  ({note})" if note and not ok else ""))
    if not ok:
        FAILED.append(what)


def part(name):
    def deco(fn):
        print(f"\n{name}")
        try:
            fn()
        except Exception as e:  # (an older file may not get to the end of it)
            check("ran to the end", False, f"{type(e).__name__}: {e}")
        return fn
    return deco


def write(path, data=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def read(path):
    with open(path, "rb") as f:
        return f.read().decode("utf-8")


# ---------------------------------------------------------------- 5. a read-only emulator settings file stops the move
@part("5. moving into C:\\Ultra-Front-End: one settings file that can't be written doesn't stop the others")
def _():
    ns = cut(["fix_emulator_settings"])
    folder = os.path.join(TMP, "emu5", "Dolphin")
    old, new = r"C:\Users\x\Emulators\Dolphin", r"C:\Ultra-Front-End\Emulators\Dolphin"
    write(os.path.join(folder, "a.ini"), f"path={old}\n")
    write(os.path.join(folder, "b.ini"), f"path={old}\n")
    os.chmod(os.path.join(folder, "a.ini"), stat.S_IREAD)  # (people make emulator settings read-only to keep them)
    try:
        ns["fix_emulator_settings"](folder, old, new)
        went_on = True
    except OSError as e:
        went_on = False
    check("a read-only file that names the old folder doesn't raise", went_on)
    check("  the read-only file is left as it was", read(os.path.join(folder, "a.ini")) == f"path={old}\n")
    check("  a writable one after it is still fixed", read(os.path.join(folder, "b.ini")) == f"path={new}\n")
    # the whole move: whatever goes wrong with an emulator's settings files, the new places are saved first
    import json
    base = os.path.join(TMP, "move5")
    old_emus, home = os.path.join(base, "Emulators"), os.path.join(base, "Ultra-Front-End")
    write(os.path.join(old_emus, "Dolphin", "Dolphin.exe"))
    cfg = {"emulators": {"GameCube": {"path": os.path.join(old_emus, "Dolphin", "Dolphin.exe")}}, "libraries": []}
    saved, did = [], []

    def broken(*a):
        did.append(f"settings after {len(saved)} save(s)")
        raise RuntimeError("something else in the settings files")

    ns = cut(["move_to_home"], busy_with=lambda: "", config=lambda: cfg, STATE={"games": []}, SCAN_LOCK=threading.Lock(), MOVING=[False],
             EMU_HOME=os.path.join(home, "Emulators"), fix_emulator_settings=broken,
             home_move_plan=lambda c: {"roms": None, "emus": [(os.path.join(old_emus, "Dolphin"), os.path.join(home, "Emulators", "Dolphin"))], "why": ""},
             store=lambda name, d, *a: saved.append(json.loads(json.dumps(d))), rekey_games=lambda m: did.append("rekey"), scan=lambda: did.append("scan"))
    try:
        ns["move_to_home"]()
        went_on = True
    except Exception:
        went_on = False
    there = os.path.join(home, "Emulators", "Dolphin", "Dolphin.exe")
    check("the whole move: the folder is moved and the new place saved before its settings files are touched",
          os.path.isfile(there) and bool(saved) and saved[0]["emulators"]["GameCube"]["path"] == there and did[:1] == ["settings after 1 save(s)"], str(did))
    check("  a failure in those files doesn't stop it: the games are matched and looked for again", went_on and did[1:] == ["rekey", "scan"], str(did))


# ---------------------------------------------------------------- 6. leaving the Systems step drops waiting launchers
@part("6. choosing systems keeps the game launchers still waiting to install")
def _():
    ns = cut(["unqueue"], QUEUE={"jobs": []}, QUEUE_COND=threading.Condition())
    jobs = [{"id": 1, "emulator": "Steam", "package": ("Valve.Steam", "launcher"), "systems": [], "launcher": "steam", "state": "waiting", "error": ""},
            {"id": 2, "emulator": "GOG", "package": ("GOG.Galaxy", "launcher"), "systems": [], "launcher": "gog", "state": "waiting", "error": ""},
            {"id": 3, "emulator": "Recorder", "package": ("rec", "extra"), "systems": [], "extra": "rec", "state": "waiting", "error": ""},
            {"id": 4, "emulator": "PCSX2", "package": ("pcsx2", "x"), "systems": ["PS2", "SNES"], "state": "waiting", "error": ""},
            {"id": 5, "emulator": "Dolphin", "package": ("dolphin", "x"), "systems": ["GameCube"], "state": "waiting", "error": ""}]
    ns["QUEUE"]["jobs"] = jobs
    ns["unqueue"]({"PS2", "GameCube"})
    left = {j["id"]: j for j in ns["QUEUE"]["jobs"]}
    check("waiting launchers are kept", 1 in left and 2 in left)
    check("  a waiting extra is kept as before", 3 in left)
    check("  a system removed from a job is still taken out of it", left.get(4, {}).get("systems") == ["SNES"])
    check("  a job left with no system is still dropped", 5 not in left)
    ns["unqueue"](set())
    check("  choosing no systems at all still keeps the launchers", {1, 2, 3} <= {j["id"] for j in ns["QUEUE"]["jobs"]})


# ---------------------------------------------------------------- 8. the update check in a folder Windows won't write to
@part("8. a folder it can't write to: the update check and the data folder answer at once")
def _():
    tried = []

    def hang(*a, **k):  # (Python 3.12 on Windows tries again for hours here: seen as one call, then an answer)
        tried.append(1)
        raise PermissionError(13, "Access is denied")

    real = tempfile.TemporaryFile
    tempfile.TemporaryFile = hang
    sys.frozen = True
    try:
        good = os.path.join(TMP, "w8", "good")
        os.makedirs(good)
        locked = os.path.join(TMP, "w8", "locked")  # (a file where the folder should be: nothing can be made in it)
        write(locked)
        ns = cut(["updates_off"], ROOT=good)
        check("a folder it can write to: updates are on", ns["updates_off"]() == "")
        check("  the probe file is removed again", os.listdir(good) == [])
        ns = cut(["updates_off"], ROOT=locked)
        why = ns["updates_off"]()
        check("a folder it can't write to: says so", why.startswith("Windows won't let it change the folder"), why)
        check("  without going through tempfile", not tried, f"{len(tried)} call(s)")
        calls = []
        if "can_write_in" in ns:
            inner = ns["can_write_in"]
            ns["can_write_in"] = lambda folder: calls.append(folder) or inner(folder)
            ns["updates_off"]()
            ns["updates_off"]()
            check("  and asks the folder once, not at every page load", not calls, f"{len(calls)} more")
        here = os.path.join(TMP, "w8", "app")
        os.makedirs(here)
        mine = os.path.join(TMP, "w8", "mine")
        ns = cut(["data_folder"], ROOT=here, USER_APP_DIR=mine)
        check("data folder: beside the exe when it can be written", ns["data_folder"]() == os.path.join(here, "data"))
        check("  without going through tempfile", not tried, f"{len(tried)} call(s)")
        write(os.path.join(TMP, "w8", "app2", "data"))  # (a file where the data folder should be: nothing can be made there)
        ns = cut(["data_folder"], ROOT=os.path.join(TMP, "w8", "app2"), USER_APP_DIR=mine)
        check("  in the user's own app data when it can't", ns["data_folder"]() == os.path.join(mine, "data"))
        check("  without going through tempfile", not tried, f"{len(tried)} call(s)")
        real_remove = os.remove  # (the probe is made, but something holds it for a moment: an antivirus looking at the new file)
        os.remove = lambda p, *a, **k: (_ for _ in ()).throw(PermissionError(13, "in use")) if str(p).endswith(".probe") else real_remove(p, *a, **k)
        try:
            ns = cut(["data_folder"], ROOT=here, USER_APP_DIR=mine)
            check("a probe that was made but can't be removed at once: the settings still stay beside the exe", ns["data_folder"]() == os.path.join(here, "data"))
        finally:
            os.remove = real_remove
    finally:
        tempfile.TemporaryFile = real
        del sys.frozen


# ---------------------------------------------------------------- 17. Setup moving an old install's settings
@part("17. an old install's settings: a move that failed halfway is done again, and the old folder isn't deleted with what wasn't copied")
def _():
    import json
    base = os.path.join(TMP, "s17")
    old, new = os.path.join(base, "Programs", "old"), os.path.join(base, "App")
    held = os.path.join(old, "data", "clips", "held.mp4")
    write(os.path.join(old, "UltraFrontEnd.exe"), b"exe")
    write(os.path.join(old, "data", "config.json"), json.dumps({"profile": {"setupDone": True}}))
    write(held, b"x" * 1000)
    write(os.path.join(old, "data", "clips", "other.mp4"), b"y" * 1000)
    os.makedirs(new)
    note = os.path.join(base, "note.txt")
    ns = method(SETUP, "Api", "_move_settings", NOTE=note, HELD_WAIT=0)
    ns["remove_old_install"] = ns.get("remove_old_install") or (lambda folder: shutil.rmtree(folder, ignore_errors=True))  # (before: a plain rmtree)
    real_rename, real_copytree = os.rename, shutil.copytree

    def locked(src, dst, *a, **k):  # (a file in the folder is open: Windows refuses the rename)
        if os.path.normcase(src) == os.path.normcase(os.path.dirname(held).rsplit(os.sep, 1)[0]):
            raise PermissionError(5, "Access is denied")
        return real_rename(src, dst, *a, **k)

    def no_space(src, dst, *a, **k):  # (copies what it can, config.json first, and the disk is full)
        real_copytree(src, dst, *a, ignore=lambda d, names: [n for n in names if n in ("clips",)], **k)
        raise OSError(28, "No space left on device")

    os.rename, shutil.copytree = locked, no_space
    try:
        failed = False
        try:
            ns["_move_settings"](type("S", (), {})(), os.path.join(old, "data"), os.path.join(new, "data"))
        except OSError:
            failed = True
        os.rename, shutil.copytree = locked, real_copytree  # Try again: the folder is still held, the disk has room
        ns["_move_settings"](type("S", (), {})(), os.path.join(old, "data"), os.path.join(new, "data"))
        ns["remove_old_install"](old)  # what the install does next
    finally:
        os.rename, shutil.copytree = real_rename, real_copytree
    check("the first try fails and says so", failed)
    check("Try again moves the settings and the clips", os.path.isfile(os.path.join(new, "data", "clips", "held.mp4")) and os.path.isfile(os.path.join(new, "data", "config.json")))
    check("  nothing is lost: every file is in the new folder", all(os.path.isfile(os.path.join(new, "data", "clips", n)) for n in ("held.mp4", "other.mp4")))
    check("  no half-copy is left beside it", not os.path.exists(os.path.join(new, "data.moving")))
    check("  the old folder is gone once its settings are", not os.path.exists(old))
    # two finished setups: the old one's settings stay, so does its folder
    write(os.path.join(old, "UltraFrontEnd.exe"), b"exe")
    write(os.path.join(old, "data", "config.json"), json.dumps({"profile": {"setupDone": True}}))
    write(os.path.join(old, "data", "clips", "mine.mp4"), b"z")
    ns["_move_settings"](type("S", (), {})(), os.path.join(old, "data"), os.path.join(new, "data"))
    ns["remove_old_install"](old)
    check("settings still in the old folder (the new one is set up already): the folder is left alone", os.path.isfile(os.path.join(old, "data", "clips", "mine.mp4")))
    shutil.rmtree(os.path.join(old, "data"))
    ns["remove_old_install"](old)
    check("an old folder with no settings in it is removed as before", not os.path.exists(old))
    # the copy that was just stopped still has a file open for a moment: the rename is tried again, nothing is copied
    shutil.rmtree(new)
    os.makedirs(new)
    write(os.path.join(old, "data", "config.json"), json.dumps({"profile": {"setupDone": True}}))
    write(os.path.join(old, "data", "clips", "big.mp4"), b"z" * 1000)
    ns = method(SETUP, "Api", "_move_settings", NOTE=note)
    tries, copies = [], []

    def for_a_moment(src, dst, *a, **k):
        tries.append(src)
        if len(tries) < 3:
            raise PermissionError(5, "Access is denied")
        return real_rename(src, dst, *a, **k)

    os.rename, shutil.copytree = for_a_moment, lambda *a, **k: copies.append(a) or real_copytree(*a, **k)
    try:
        ns["_move_settings"](type("S", (), {})(), os.path.join(old, "data"), os.path.join(new, "data"))
    finally:
        os.rename, shutil.copytree = real_rename, real_copytree
    check("a folder held only for a moment (the copy just stopped): renamed on a later try, with no copy made",
          os.path.isfile(os.path.join(new, "data", "clips", "big.mp4")) and not os.path.exists(os.path.join(old, "data")) and not copies and len(tries) == 3, f"{len(tries)} tries, {len(copies)} copies")


# ---------------------------------------------------------------- 31. systems chosen with no ROMs folder set
@part("31. choosing systems with no ROMs folder set: C:\\Ultra-Front-End\\ROMs is the one, and the console folders get made")
def _():
    home = os.path.join(TMP, "s31", "home")
    made, saved = [], []
    cfg = {}

    def stubs(cfg):
        return dict(UFE_HOME=home, ROM_FOLDERS=["PS2", "SNES", "NES"], STATE={"counts": {}}, config=lambda: cfg, store=lambda n, c: saved.append(dict(c)),
                    ensure_folders=lambda s, c=None: made.append((s, c.get("romRoot"))), unqueue=lambda s: None, queue_install=lambda s: None, apply_soon=lambda: None)

    ns = cut(["choose_systems", "default_rom_root", "default_rom_root_if_none"], **stubs(cfg))
    ns["choose_systems"]({"PS2", "SNES"}, True)
    want = os.path.join(home, "ROMs")
    check("no folder set: the default one is saved with the systems", saved and saved[-1].get("romRoot") == want, str(saved[-1:]))
    check("  and the console folders are made in it", made == [("PS2", want), ("SNES", want)], str(made))
    check("  the folder itself exists", os.path.isdir(want))
    cfg2 = {"romRoot": os.path.join(TMP, "s31", "unplugged", "ROMs")}  # (set, but the drive is not there: left alone)
    saved.clear()
    ns = cut(["choose_systems", "default_rom_root", "default_rom_root_if_none"], **stubs(cfg2))
    ns["choose_systems"]({"PS2"}, True)
    check("a folder that is set (even a missing one) is left alone", saved and saved[-1]["romRoot"] == cfg2["romRoot"])
    cfg3 = {}
    saved.clear()
    ns = cut(["choose_systems", "default_rom_root", "default_rom_root_if_none"], **stubs(cfg3))
    ns["choose_systems"](set(), False)
    check("no system chosen: no folder is made", not saved[-1].get("romRoot"))
    cfg4 = {"systems": ["NES"]}
    saved.clear()
    made.clear()
    ns = cut(["add_system", "default_rom_root", "default_rom_root_if_none"], **stubs(cfg4))
    ns["add_system"]("SNES")
    check("adding a system does the same", saved and saved[-1].get("romRoot") == want and made == [("SNES", want)], str(made))
    locked = os.path.join(TMP, "s31", "file")  # (a file where C:\\Ultra-Front-End should be: nothing can be made there)
    write(locked)
    cfg5 = {}
    saved.clear()
    ns = cut(["choose_systems", "default_rom_root", "default_rom_root_if_none"], **{**stubs(cfg5), "UFE_HOME": locked})
    ns["choose_systems"]({"PS2"}, True)
    check("a place Windows won't let it make: the choice still goes through, with no folder", saved and not saved[-1].get("romRoot"))


# ---------------------------------------------------------------- 40. Q and E in the setup guide
@part("40. the setup guide (a panel) takes Q / E / Page up / Page down for Back and Next, and a field still types them")
def _():
    src = read(APPJS).replace("\r\n", "\n")
    line = re.search(r"^  let act = KEYS\[k\].*$", src, re.M)
    table = re.search(r"^const (PANEL_TAB_KEYS|LETTER_KEYS) = \{.*?\};", src, re.M | re.S)
    keys = re.search(r"^const KEYS = \{.*?\};", src, re.M | re.S)
    check("the line that turns a key into an action is found", bool(line and keys))
    if not (line and keys):
        return
    extra = "".join(m.group(0) + "\n" for m in re.finditer(r"^const (PANEL_TAB_KEYS|LETTER_KEYS) = \{.*?\};", src, re.M | re.S))
    js = keys.group(0) + "\n" + extra + """
function act(k, panel, typing) { const P = { open: panel };\n%s\n return act; }
const out = {};
for (const [k, panel, typing] of [['e', true, false], ['q', true, false], ['pagedown', true, false], ['pageup', true, false], ['e', true, true],
    [' ', true, false], ['w', true, false], ['e', false, false], ['arrowleft', true, false]]) out[[k, panel, typing]] = act(k, panel, typing);
console.log(JSON.stringify(out));
""" % line.group(0).strip()
    f = os.path.join(TMP, "keys40.js")
    write(f, js)
    r = subprocess.run(["node", f], capture_output=True, text=True, timeout=30)
    check("it runs", r.returncode == 0, (r.stderr or "")[-200:])
    if r.returncode:
        return
    import json
    out = json.loads(r.stdout)
    check("in a panel: E is Next, Q is Back", out["e,true,false"] == "nextTab" and out["q,true,false"] == "prevTab", str(out))
    check("  and Page down / Page up the same", out["pagedown,true,false"] == "nextTab" and out["pageup,true,false"] == "prevTab")
    check("  in a field E types the letter: no action", out["e,true,true"] is None or out["e,true,true"] is False, str(out["e,true,true"]))
    check("  Space is still Select, W still no action in a panel, arrows as before", out["  ,true,false".replace("  ", " ", 1)] == "ok" and out["w,true,false"] in (None, False) and out["arrowleft,true,false"] == "left")
    check("no panel open: E is still Next", out["e,false,false"] == "nextTab")


# ---------------------------------------------------------------- 48. a plain download's settings beside it
@part("48. Setup: a plain download's settings come into the new folder on the same drive, and are named when they stay")
def _():
    import json
    base = os.path.join(TMP, "s48")
    target, mine = os.path.join(base, "Ultra-Front-End", "App"), os.path.join(base, "AppData")
    note = os.path.join(mine, "Ultra Front End", "settings-folder.txt")
    stopped = []
    done = json.dumps({"profile": {"setupDone": True}})

    def setup(name, data_in, new_done=False, tell=None):
        """A fresh state: settings in `data_in`, the note naming `tell` (default: it), and the object that stands for Api."""
        shutil.rmtree(target, ignore_errors=True)
        os.makedirs(target)  # (Setup makes it before this)
        write(os.path.join(data_in, "config.json"), done)
        write(os.path.join(data_in, "clips", "big.mp4"), b"x" * 1000)
        if new_done:
            write(os.path.join(target, "data", "config.json"), done)
        write(note, tell or data_in)
        stopped.clear()
        ns = method(SETUP, "Api", ["_bring_settings", "_move_settings"], NOTE=note, TARGET=target, LOCAL=mine, NAME="Ultra Front End", HELD_WAIT=0,
                    winuser=type("Mine", (), {"someone_elses": staticmethod(lambda p: False), "keep_private": staticmethod(lambda p: True)}),
                    stop_copies=lambda folder, only_ours=False: stopped.append((folder, only_ours)))
        S = type("S", (), {"work": type("W", (), {"left": ""})(), "_say": lambda self, *a: None})
        S._move_settings = ns["_move_settings"]
        return ns, S()

    dl = os.path.join(base, "Downloads", "data")
    ns, s = setup("same drive", dl)
    ns["_bring_settings"](s)
    check("same drive: the settings and clips are in the new folder", os.path.isfile(os.path.join(target, "data", "clips", "big.mp4")) and os.path.isfile(os.path.join(target, "data", "config.json")))
    check("  the old data folder is gone, the note points at the new one", not os.path.exists(dl) and read(note) == os.path.join(target, "data"))
    check("  only copies of the app in that folder were stopped", stopped == [(os.path.dirname(dl), True)], str(stopped))
    check("  nothing is said to stay behind", s.work.left == "")

    real_rename = os.rename
    os.rename = lambda a, b: (_ for _ in ()).throw(PermissionError(5, "Access is denied")) if os.path.normcase(a) == os.path.normcase(dl) else real_rename(a, b)
    try:
        ns, s = setup("held", dl)
        ns["_bring_settings"](s)
    finally:
        os.rename = real_rename
    check("a folder that can't be renamed (a file is open): it stays whole, no copy is made", os.path.isfile(os.path.join(dl, "clips", "big.mp4")) and not os.path.exists(os.path.join(target, "data.moving")) and not os.path.exists(os.path.join(target, "data", "config.json")))
    check("  and its place is named for the last page", s.work.left == os.path.abspath(dl), s.work.left)

    os.rename = lambda a, b: (_ for _ in ()).throw(PermissionError(5, "Access is denied")) if os.path.normcase(a) == os.path.normcase(dl) else real_rename(a, b)
    try:
        ns, s = setup("held, with a start already in the new folder", dl)
        write(os.path.join(target, "data", "lang", "de.json"), "{}")  # (the language chosen in an earlier Setup: no finished setup)
        ns["_bring_settings"](s)
    finally:
        os.rename = real_rename
    check("held, and the new folder had a start of its own: that is put back, nothing is set aside for good",
          os.path.isfile(os.path.join(target, "data", "lang", "de.json")) and sorted(os.listdir(target)) == ["data"] and os.path.isfile(os.path.join(dl, "config.json")), str(os.listdir(target)))

    real_replace = os.replace
    os.replace = lambda a, b: (_ for _ in ()).throw(PermissionError(5, "Access is denied"))
    try:
        ns, s = setup("the new folder's own start can't be set aside", dl)
        write(os.path.join(target, "data", "lang", "de.json"), "{}")
        try:
            ns["_bring_settings"](s)
            went_on = True
        except Exception:
            went_on = False
    finally:
        os.replace = real_replace
    check("a move that goes wrong never stops the install: the settings stay, and are named", went_on and os.path.isfile(os.path.join(dl, "clips", "big.mp4")) and s.work.left == os.path.abspath(dl), s.work.left)

    ns, s = setup("home app", dl)
    write(os.path.join(dl, "windows-home-app", "AppxManifest.xml"), "<Package/>")
    ns["_bring_settings"](s)
    check("settings with the full-screen home app in them (Windows starts it from there): left in place, named, nothing stopped",
          os.path.isfile(os.path.join(dl, "windows-home-app", "AppxManifest.xml")) and not os.path.exists(os.path.join(target, "data")) and s.work.left == os.path.abspath(dl) and not stopped, f"{s.work.left} {stopped}")
    shutil.rmtree(dl)

    real_drive = os.path.splitdrive
    os.path.splitdrive = lambda p: ("D:" if "Downloads" in p else "C:", p)
    try:
        ns, s = setup("other drive", dl)
        ns["_bring_settings"](s)
    finally:
        os.path.splitdrive = real_drive
    check("another drive: left where it is, named, and nothing stopped", os.path.isfile(os.path.join(dl, "config.json")) and s.work.left == os.path.abspath(dl) and not stopped, f"{s.work.left} {stopped}")

    ns, s = setup("app data", os.path.join(mine, "Ultra Front End", "data"))
    ns["_bring_settings"](s)
    check("the settings in the app's own app data folder stay where they are, unnamed", os.path.isfile(os.path.join(mine, "Ultra Front End", "data", "config.json")) and s.work.left == "" and not stopped)
    ns, s = setup("already", dl, new_done=True)
    ns["_bring_settings"](s)
    check("a new folder that is set up already is left alone", os.path.isfile(os.path.join(dl, "config.json")) and s.work.left == "" and not stopped)
    ns, s = setup("not data", os.path.join(base, "Downloads", "stuff"))
    ns["_bring_settings"](s)
    check("a folder not named data is never moved", os.path.isfile(os.path.join(base, "Downloads", "stuff", "config.json")) and not stopped)

    seen = []
    real_run = subprocess.run
    subprocess.run = lambda args, **k: seen.append(__import__("base64").b64decode(args[-1]).decode("utf-16-le"))
    try:
        ns = cut(["stop_copies"], SETUP, subprocess=subprocess, NO_WINDOW=0)
        ns["stop_copies"](os.path.join(base, "Downloads"), only_ours=True)
        ns["stop_copies"](os.path.join(base, "Downloads"))
    finally:
        subprocess.run = real_run
    check("stopping in Downloads names the app's exe only; the app's own folder as before", len(seen) == 2 and "ultrafrontend" in seen[0] and "ultrafrontend" not in seen[1], str(seen)[:200])

    # for real, on stand-ins of this test's own (Windows' sort.exe under other names, waiting for input) in this test's folder
    tool = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "sort.exe")
    if os.path.isfile(tool):
        down, away = os.path.abspath(os.path.join(base, "Down loads")), os.path.abspath(os.path.join(base, "Elsewhere"))
        exes = {"the app": os.path.join(down, "UltraFrontEnd.exe"), "a second download": os.path.join(down, "UltraFrontEnd (1).exe"),
                "another program": os.path.join(down, "SomeGame.exe"), "the app elsewhere": os.path.join(away, "UltraFrontEnd.exe")}
        running = {}
        try:
            for name, exe in exes.items():
                write(exe, open(tool, "rb").read())
                running[name] = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
            time.sleep(0.3)
            ns = cut(["stop_copies"], SETUP)
            ns["stop_copies"](down, only_ours=True)
            ended = set()
            for name, p in running.items():
                try:
                    p.wait(timeout=2 if name in ("the app", "a second download") else 0.3)
                    ended.add(name)
                except subprocess.TimeoutExpired:
                    pass
            check("for real: the app's copies in that folder are ended, another program there and the app elsewhere are not",
                  ended == {"the app", "a second download"}, str(sorted(ended)))
        finally:
            for p in running.values():
                if p.poll() is None:
                    p.kill()
                p.wait()


# ---------------------------------------------------------------- the end
for d, dirs, names in os.walk(TMP):
    for name in dirs + names:
        try:
            os.chmod(os.path.join(d, name), 0o700)
        except OSError:
            pass
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(FAILED)} failed" if FAILED else "\nAll passed")
sys.exit(bool(FAILED))
