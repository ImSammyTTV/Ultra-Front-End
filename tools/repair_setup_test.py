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
    finally:
        tempfile.TemporaryFile = real
        del sys.frozen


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
