"""Proves the repairs of six faults around downloads, on functions cut out of server.py, steam_download.py and app/app.js.

    python tools/repair_downloads_test.py [FOLDER]   this project, or another copy of it (an older one fails)

Nothing of the app is started, nothing is opened and there is no network: each part runs in a temp folder, with made-up
stores and a made-up download server. Windows only, under a minute.
"""
import _winapi
import ast
import builtins
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER, PAGE = os.path.join(ROOT, "server.py"), os.path.join(ROOT, "app", "app.js")
TMP = tempfile.mkdtemp(prefix="ufe-downloads-")
FAILED = []
NOTHING = lambda *a, **k: None


def index():
    """Every top-level name of server.py -> the statement that makes it."""
    found = {}
    with open(SERVER, encoding="utf-8") as f:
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


NAMES = index()


def refuse(*a, **k):
    raise AssertionError("the test reached something it must never touch")


# whatever a part doesn't stand in for itself must not reach this PC
SAFE = {"open_target": refuse, "open_browser": refuse, "system_power": refuse, "exec_state": refuse, "steam_path": refuse, "installed_programs": refuse,
        "xbox_folders": refuse, "http_json": refuse, "local_spawn": refuse, "take_foreground": refuse, "bring_forward": refuse, "scan": refuse}


def cut(want, **stubs):
    """The functions named, with whatever of server.py they lean on, and `stubs` in place of the rest. DATA is a new folder."""
    stubs = {**{k: v for k, v in SAFE.items() if k not in want}, **stubs}
    data = tempfile.mkdtemp(dir=TMP)
    ns = {"__name__": "cut", "__file__": SERVER, "DATA": data, "ROOT": data, "MAC": False, "T": lambda s, **k: s.format(**k) if k else s,
          "log_error": lambda: ns["errors"].append(repr(sys.exc_info()[1])), "errors": [], "SHARED_DIRS": set(), **stubs}
    nodes, todo = {}, list(want)
    while todo:
        name = todo.pop()
        if name in stubs or name in ns or name not in NAMES or id(NAMES[name]) in nodes:
            continue
        nodes[id(NAMES[name])] = NAMES[name]
        todo += [x.id for x in ast.walk(NAMES[name]) if isinstance(x, ast.Name) and not hasattr(builtins, x.id)]
    for node in sorted(nodes.values(), key=lambda n: n.lineno):
        try:
            exec(compile(ast.Module(body=[node], type_ignores=[]), SERVER, "exec"), ns)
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
        except Exception as e:  # (an older copy may not get to the end of it)
            check("ran to the end", False, f"{type(e).__name__}: {e}")
        return fn
    return deco


def fails(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValueError as e:
        return str(e)
    return ""


def until(fn, seconds=10):
    end = time.time() + seconds
    while not fn() and time.time() < end:
        time.sleep(0.01)
    return fn()


# ---------------------------------------------------------------- a made-up download server
spec = importlib.util.spec_from_file_location("steam_download", os.path.join(ROOT, "steam_download.py"))
SD = sys.modules["steam_download"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SD)
PIECES, FETCHED, SLOW = {}, [], [0.0]


def cdn_get(host, path, limit=0):
    sha = path.rsplit("/", 1)[1]
    time.sleep(SLOW[0])
    FETCHED.append(sha)
    return PIECES[sha]


SD.cdn_get, SD.chunk_data, SD.CM, SD.http_json = cdn_get, lambda key, raw, c: raw, refuse, refuse


def made_up(apps, appid, files, folder="Game"):
    """What prepare() gives for a game of these files: {name: number of pieces of 1000 bytes}."""
    os.makedirs(os.path.join(apps, "common"), exist_ok=True)
    out = [{"name": "Empty", "size": 0, "flags": SD.FLAG_DIR, "sha": b"", "chunks": [], "link": "", "depot": 1, "key": b""}]
    for name, n in files.items():
        chunks = []
        for i in range(n):
            data = hashlib.sha256(f"{appid}{name}{i}".encode()).digest() * 31 + b"12345678"
            sha = hashlib.sha1(data).digest()
            PIECES[sha.hex()] = data
            chunks.append({"offset": i * 1000, "size": 1000, "sha": sha})
        out.append({"name": name, "size": n * 1000, "flags": 0, "sha": b"", "chunks": chunks, "link": "", "depot": 1, "key": b""})
    return {"appid": appid, "name": f"Game {appid}", "installdir": folder, "apps": apps, "servers": ["here"], "files": out, "depots": [{"depot": 1, "gid": 2}],
            "buildid": "3", "size": sum(f["size"] for f in out), "launch": None, "owner": "0"}


def start(plan):
    def run():
        try:
            SD.run(plan)
        except Exception:
            pass
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def field(acf, name):
    m = re.search(rf'"{name}"\s+"([^"]*)"', open(acf, encoding="utf-8").read())
    return m and m.group(1)


def manifest(apps, appid, folder, flags="4", **more):
    os.makedirs(os.path.join(apps, "common", folder), exist_ok=True)
    SD.write_acf(apps, appid, {"appid": str(appid), "name": f"Game {appid}", "StateFlags": flags, "installdir": folder, **more})
    return os.path.join(apps, f"appmanifest_{appid}.acf")


# ---------------------------------------------------------------- 1. the progress file being read
@part("1. The progress file is being read while it is rewritten")
def being_read():
    lib = tempfile.mkdtemp(dir=TMP)
    apps = os.path.join(lib, "steamapps")
    plan, acf, over, held = made_up(apps, 10, {"a.bin": 300}), os.path.join(apps, "appmanifest_10.acf"), threading.Event(), [0]

    def reader():  # any program that reads it the ordinary way, half of the time
        while not over.is_set():
            try:
                with open(acf, encoding="utf-8") as f:
                    f.read()
                    held[0] += 1
                    time.sleep(0.06)
            except OSError:
                pass
            time.sleep(0.03)
    threading.Thread(target=reader, daemon=True).start()
    real, SLOW[0] = SD.time.time, 0.02
    SD.time.time = lambda at=real(): at + (real() - at) * 200  # (its "every 2 seconds" is every hundredth)
    try:
        start(plan).join(40)
    finally:
        SD.time.time, SLOW[0] = real, 0.0
        over.set()
    d = SD.DOWNLOADS[10]
    check("the download gets to its end", d["state"] == "done" and held[0] > 3, f"{d['state']}: {d['text']}")
    check("the last word on the disk is that it is installed", field(acf, "StateFlags") == "4")
    f = open(acf, encoding="utf-8")
    threading.Timer(0.3, f.close).start()
    try:
        SD.write_acf(apps, 10, {"appid": "10", "StateFlags": "4"})
        ok = True
    except OSError:
        ok = False
    f.close()
    check("a write waits for a reader that is quick", ok)


# ---------------------------------------------------------------- 2. stopping one
def stop_ns(lib, **more):
    return cut(["steam_stop", "resume_steam_downloads", "installs_view", "steam_install_state", "steam_downloads", "adopt_steam_installs", "load", "store"],
               steam_libraries=lambda: [lib], own_steam_library=lambda: os.path.join(TMP, "none"), steam_home=lambda: lib, win_layer_here=lambda: None,
               STATE={"byId": {}, "games": []}, UNPACKING=set(), **more)


@part("2. A Steam game the app downloads can be stopped")
def stopping():
    lib = tempfile.mkdtemp(dir=TMP)
    apps, asked = os.path.join(lib, "steamapps"), []
    del FETCHED[:]
    ns = stop_ns(lib, steam_get=lambda appid, plan_only=False: asked.append(str(appid)))
    plan, acf, SLOW[0] = made_up(apps, 20, {"bin/a.bin": 200, "b.bin": 200}), os.path.join(apps, "appmanifest_20.acf"), 0.02
    root = os.path.join(apps, "common", "Game")
    ns["INSTALLS"]["steam-20"] = {"store": "Steam", "appid": "20", "title": "Game", "state": {"state": "downloading", "pct": 1, "done": 0, "total": 0}}
    first = start(plan)
    until(lambda: SD.DOWNLOADS.get(20, {}).get("done", 0) > 20000)
    ns["resume_steam_downloads"]()
    check("one under way carries on when the app starts again", asked == ["20"], asked)
    ns["steam_stop"]("steam-20")
    check("the page is told it is stopping", ns["installs_view"]()["steam-20"].get("stopping") or SD.DOWNLOADS[20]["state"] == "error")
    first.join(10)
    got, d, view = len(FETCHED), SD.DOWNLOADS[20], ns["installs_view"]()["steam-20"]
    check("it stops at once", not first.is_alive() and d["state"] == "error" and d["done"] < 300000, d["done"])
    check("the page says so, and how to carry on", view["state"] == "error" and view["text"] == "Stopped. Press Install to carry on", view)
    check("what was downloaded is still there", os.path.getsize(os.path.join(root, "bin", "a.bin")) == 200000 and d["done"] > 20000)
    del asked[:]
    ns["resume_steam_downloads"]()
    check("it doesn't start by itself with the app", not asked, asked)
    st = ns["ci"](ns["vdf"](ns["read"](acf)), "AppState")
    check("its manifest says stopped, not downloading (nothing waits for it)", ns["steam_install_state"](st)["state"] == "stopped" and st["StateFlags"] == "1538")
    item = ns["steam_downloads"]()
    check("the Downloads page lists it as the app's own, stopped", [(i["id"], i["own"], i["status"]) for i in item] == [("steam-20", True, "Stopped")], item)
    # after a start of the app: known from the manifest alone
    kept = SD.DOWNLOADS.pop(20)
    ns["INSTALLS"].clear()
    ns["note_install"] = lambda g: ns["INSTALLS"].update({g["id"]: {"store": "Steam", "appid": "20", "title": "Game", "state": {"state": "stopped"}}})
    ns["STATE"]["byId"]["steam-20"] = {"id": "steam-20", "installed": False, "title": "Game"}
    ns["STEAM_PENDING"].add("20")
    ns["adopt_steam_installs"]()
    check("so it is after the app has started again", ns["installs_view"]().get("steam-20", {}).get("text") == "Stopped. Press Install to carry on")
    SD.DOWNLOADS[20] = kept
    SLOW[0] = 0.0
    start(plan).join(20)
    check("Install carries on with only what is missing", SD.DOWNLOADS[20]["state"] == "done" and len(FETCHED) == 400 and 20 < got < 400, (got, len(FETCHED)))
    check("the game is whole", open(os.path.join(root, "b.bin"), "rb").read() == b"".join(PIECES[c["sha"].hex()] for f in plan["files"] if f["name"] == "b.bin" for c in f["chunks"]))
    check("an installed game can't be stopped or deleted", fails(ns["steam_stop"], "steam-20", True) == "No such download" and os.path.exists(os.path.join(root, "b.bin")))


@part("3. Stop and delete")
def deleting():
    lib, away = tempfile.mkdtemp(dir=TMP), tempfile.mkdtemp(dir=TMP)
    apps, asked = os.path.join(lib, "steamapps"), []
    root, common = os.path.join(apps, "common", "Game"), os.path.join(apps, "common")
    ns = stop_ns(lib)
    ns["store"]("steam-direct.json", {"30": {"dir": root}, "5": {"dir": "x"}})
    os.makedirs(os.path.join(root, "saves"))
    open(os.path.join(root, "saves", "mine.sav"), "w").close()
    _winapi.CreateJunction(away, os.path.join(root, "linked"))  # a folder the person keeps somewhere else
    open(os.path.join(away, "theirs.bin"), "w").close()
    neighbour = manifest(apps, 31, "Other")
    open(os.path.join(common, "Other", "o.bin"), "w").close()
    plan, SLOW[0] = made_up(apps, 30, {"bin/deep/a.bin": 200, "b.bin": 200}), 0.02
    t = start(plan)
    until(lambda: SD.DOWNLOADS.get(30, {}).get("done", 0) > 20000)
    plan["files"].append({**plan["files"][1], "name": "linked/theirs.bin"})
    os.chmod(os.path.join(root, "bin", "deep", "a.bin"), 0o444)
    ns["steam_stop"]("steam-30", True)
    check("the download has ended", not t.is_alive() or not t.join(1) and not t.is_alive())
    check("its files and its folders are gone", not os.path.exists(os.path.join(root, "bin")) and not os.path.exists(os.path.join(root, "b.bin")) and not os.path.exists(os.path.join(root, "Empty")), os.listdir(root))
    check("a save in the game's folder stays", os.path.exists(os.path.join(root, "saves", "mine.sav")))
    check("nothing behind a link to another folder is touched", os.path.exists(os.path.join(away, "theirs.bin")))
    check("the game next to it stays", os.path.exists(neighbour) and os.path.exists(os.path.join(common, "Other", "o.bin")))
    check("Steam no longer has a record of it, nor has the app", not os.path.exists(os.path.join(apps, "appmanifest_30.acf")) and 30 not in SD.DOWNLOADS
          and ns["load"]("steam-direct.json", {}) == {"5": {"dir": "x"}} and not ns["errors"])
    # one stopped before the app was started again: its list of files is asked for
    plan = made_up(apps, 32, {"c.bin": 200}, "Third")
    t = start(plan)
    until(lambda: SD.DOWNLOADS.get(32, {}).get("done", 0) > 5000)
    SD.stop(32)
    t.join(10)
    SD.DOWNLOADS.pop(32)
    ns["steam_get"] = lambda appid, plan_only=False: plan if plan_only else refuse()
    ns["steam_stop"]("steam-32", True)
    check("one stopped before the app was started again goes too, with its folder", not os.path.exists(os.path.join(common, "Third")) and not os.path.exists(os.path.join(apps, "appmanifest_32.acf")))
    # Steam's own
    theirs = manifest(apps, 33, "Steams", "1026", BytesToDownload="100", BytesDownloaded="50")
    open(os.path.join(common, "Steams", "s.bin"), "w").close()
    check("a download of Steam's own is never touched", fails(ns["steam_stop"], "steam-33", True) and fails(ns["steam_stop"], "steam-33") and os.path.exists(theirs)
          and os.path.exists(os.path.join(common, "Steams", "s.bin")) and field(theirs, "StateFlags") == "1026")
    check("a made-up id is refused", fails(ns["steam_stop"], "../x", True) == "No such download")
    # one of the app's own that Steam carried on with: Steam's figures are in its manifest, beside what is left of the app's mark
    for appid, mark in ((35, "0"), (36, "1")):
        taken = manifest(apps, appid, f"Taken{appid}", "1026", UltraFrontEnd=mark, BytesToDownload="100", BytesDownloaded="50", BytesToStage="100", BytesStaged="0")
        open(os.path.join(common, f"Taken{appid}", "t.bin"), "w").close()
        st = ns["ci"](ns["vdf"](ns["read"](taken)), "AppState")
        row = [i for i in ns["steam_downloads"]() if i["title"] == f"Game {appid}"]
        del asked[:]
        ns["steam_get"] = lambda appid, plan_only=False: asked.append(appid)
        ns["resume_steam_downloads"]()
        check(f"one Steam has carried on with is Steam's (the app's mark still says {mark})", bool(fails(ns["steam_stop"], f"steam-{appid}", True)) and bool(fails(ns["steam_stop"], f"steam-{appid}"))
              and os.path.exists(os.path.join(common, f"Taken{appid}", "t.bin")) and field(taken, "StateFlags") == "1026" and ns["steam_install_state"](st)["state"] == "downloading"
              and [(i["own"], i["status"]) for i in row] == [(False, "Downloading")] and not asked, (row, asked, ns["steam_install_state"](st)))
    # one that didn't get going when the app started (no internet yet): it isn't under way, but would start again the next time
    waiting = manifest(apps, 37, "Waiting", "1049602", UltraFrontEnd="1", BytesToDownload="100", BytesDownloaded="50", name='The "Wait"')
    open(os.path.join(common, "Waiting", "w.bin"), "w").close()
    said = fails(ns["steam_stop"], "steam-37")
    del asked[:]
    ns["resume_steam_downloads"]()
    st = ns["ci"](ns["vdf"](ns["read"](waiting)), "AppState")
    check("one that isn't under way can be stopped too: it no longer starts with the app, and its files stay", not said and not asked and ns["steam_install_state"](st)["state"] == "stopped"
          and st["BytesDownloaded"] == "50" and os.path.exists(os.path.join(common, "Waiting", "w.bin")) and '"The \\"Wait\\""' in ns["read"](waiting), (said, asked, st))
    check("stopping one that is stopped already is fine", not fails(ns["steam_stop"], "steam-37") and field(waiting, "UltraFrontEnd") == "0")
    # the game's own folder is a link the person made to a folder on another drive
    far = tempfile.mkdtemp(dir=TMP)
    _winapi.CreateJunction(far, os.path.join(common, "Far"))
    plan = made_up(apps, 38, {"d.bin": 2}, "Far")
    for name in ("d.bin", "mine.sav"):
        open(os.path.join(far, name), "w").close()
    manifest(apps, 38, "Far", "1538", UltraFrontEnd="0")
    ns["steam_get"] = lambda appid, plan_only=False: plan if plan_only else refuse()
    ns["steam_stop"]("steam-38", True)
    check("a game folder that is a link: what was downloaded goes, the link and a save behind it stay", not os.path.exists(os.path.join(far, "d.bin"))
          and os.path.exists(os.path.join(far, "mine.sav")) and os.path.exists(os.path.join(common, "Far", "mine.sav")) and not os.path.exists(os.path.join(apps, "appmanifest_38.acf")))
    # two games in one folder
    shared = manifest(apps, 34, "Steams", "1538", UltraFrontEnd="0")
    check("a folder another game uses too is left alone", "same folder" in fails(ns["steam_stop"], "steam-34", True) and os.path.exists(shared) and os.path.exists(os.path.join(common, "Steams", "s.bin")))
    SLOW[0] = 0.0


NODE = shutil.which("node")


def page(first, last, more):
    """A piece of app.js with `more` after it, run by node: what it printed."""
    with open(PAGE, encoding="utf-8") as f:
        src = f.read()
    code = src[src.index(first):src.index(last, src.index(first))] + more
    r = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=20, creationflags=0x08000000, encoding="utf-8")
    return r.stdout.strip() or r.stderr[-400:]


@part("4. The page: its menu, and what it says")
def menus():
    if not NODE:
        return print("  (no node here: left out)")
    base = """
const T = (s, v = {}) => s.replace(/\\{(\\w+)\\}/g, (m, k) => v[k] ?? m), icon = () => '', gbOne = n => n, toast = () => {}, paintInstalls = () => {}, asked = [], menus = [], LIB = [{ id: 'steam-1' }], P = {}, HUB = {};
const api = async (p, b) => { asked.push(b); return { installs: {} }; }, sysMenu = (t, items) => menus.push(items); let launched = 0; const launchGame = () => launched++;
let INST = { 'steam-1': { state: 'downloading', own: true } };"""
    said = page("function instText(", "const dlBadge", base + "console.log(instText({ state: 'other', store: 'Epic' }) + '|' + instText({ state: 'staging', store: 'Steam', pct: 5 }) + '|' + instText({ state: 'x', store: 'Steam' }))")
    check("an install handed to another store says what is left to do", said == "Finish the install in Epic|Installing in Steam · 5%|Installing in Steam…", said)
    said = page("function ownDownloadMenu(", "// The store (or", base + """
(async () => { ownDownloadMenu('steam-1', 'G'); menus[0][0].run(); menus[0][1].run(); const n = asked.length; menus[1][0].run(); const m = asked.length; menus[1][1].run();
INST = { 'steam-1': { state: 'error', own: true } }; ownDownloadMenu('steam-1', 'G'); menus[2][0].run(); console.log(JSON.stringify([asked, n, m, launched, menus.map(m => m.length)])); })();""")
    check("stopping keeps the files; deleting them asks first; a stopped one can carry on", said == '[[{"id":"steam-1","remove":false},{"id":"steam-1","remove":true}],1,1,1,[2,2,2]]', said)
    said = page("const gameDownloads", "// a failure still shown", base + """
const needsInstall = g => true, Tn = (n, one) => T(one, { n }), setView = () => {}, downloadsFailed = () => [];
const one = downloadsRow({}).sub; INST = { 'steam-1': { state: 'error', own: true } }; console.log(one + '|' + downloadsRow({}).value);""")
    check("a stopped download isn't counted as downloading or waiting in Settings", said == "1 downloading or waiting|", said)


# ---------------------------------------------------------------- 5. busy
@part("5. A game being downloaded keeps the PC awake, and an update waits")
def busy():
    SD.DOWNLOADS.clear()
    put = []
    ns = cut(["update_step", "downloading_now", "busy_with"], updates_off=lambda: False, latest_tag=lambda: "", latest_release=lambda: {}, dev_channel=lambda: False,
             target_release=lambda *a: {"version": "9", "exe": {"sha256": "x"}}, frontend_exe=lambda: "x.exe", exe_build=lambda e: 1, BUILD=1, update_paths=lambda: ("", SERVER, ""),
             frontend_window=lambda: 0, file_sha256=lambda p: "x", install_update=lambda *a, **k: put.append(1), overlay_open=lambda: False, Tv=lambda s: s, UNPACKING=set())
    ns["store"]("update.json", {"ready": "x"})
    check("nothing downloading: not kept awake", ns["downloading_now"]() is False)
    SD.DOWNLOADS[40] = {"state": "downloading"}
    check("a game downloading: kept awake", ns["downloading_now"]() is True)
    ns["update_step"]("install")
    check("the update waits, and says so", not put and "install" in ns["UPDATE"]["error"] and ns["UPDATE"]["state"] == "ready", ns["UPDATE"])
    check("a profile switch or a restore doesn't have to wait", ns["busy_with"]() == "")
    SD.DOWNLOADS[40]["state"] = "error"
    check("once it has stopped: not kept awake", ns["downloading_now"]() is False)
    ns["update_step"]("install")
    check("and the update goes in", put == [1] and not ns["errors"], (ns["errors"], ns["UPDATE"]))


# ---------------------------------------------------------------- 6. Sleep when done
@part("6. Sleep when done, over a long install in another store")
def sleep_when_done():
    def night(store_game, finished=None):
        slept, clock = [], [1000.0]
        ns = cut(["install_tick", "sleep_after_tick", "sleep_after_set"], steam_libraries=lambda: [], scan=NOTHING, open_session=lambda: None, system_power=slept.append,
                 downloading_now=lambda: False, STATE={"byId": {"e": store_game}, "games": []}, downloads_view=NOTHING)
        ns["INSTALLS"]["e"] = {"store": "Epic", "appid": "", "title": "Big", "since": clock[0], "scanned": clock[0], "seen": False, "state": {"state": "unknown"}}
        ns["sleep_after_set"](True)
        while clock[0] < 12000:
            clock[0] += 15
            if finished and clock[0] > finished:
                store_game["installed"] = True
            ns["install_tick"](clock[0])
            ns["sleep_after_tick"](clock[0])
        return slept, ns["SLEEP_AFTER"]["on"]
    check("still installing after two hours: the PC isn't put to sleep, and the switch is off", night({"installed": False}) == ([], False))
    check("done after an hour: it sleeps", night({"installed": False}, 4600) == (["sleep"], False))
    # a download of the app's own that failed in the night: its manifest still says downloading, but nothing is
    lib, going = tempfile.mkdtemp(dir=TMP), [False]
    ns = cut(["downloads_busy"], steam_libraries=lambda: [lib], downloading_now=lambda: going[0])
    manifest(os.path.join(lib, "steamapps"), 60, "Own", "1049602", UltraFrontEnd="1", BytesToDownload="100", BytesDownloaded="50")
    check("a download here that failed doesn't keep Sleep when done waiting for ever", ns["downloads_busy"]() is False)
    going[0] = True
    check("one that is under way does", ns["downloads_busy"]() is True)
    going[0] = False
    manifest(os.path.join(lib, "steamapps"), 61, "Steams", "1026", BytesToDownload="100", BytesDownloaded="50")
    check("and so does one Steam is downloading", ns["downloads_busy"]() is True)
    epic = os.path.join(TMP, "Epic")
    os.makedirs(os.path.join(epic, "Data", "Manifests"))
    for name, half in (("A", False), ("B", True)):
        with open(os.path.join(epic, "Data", "Manifests", name + ".item"), "w") as f:
            json.dump({"AppName": name, "bIsIncompleteInstall": half}, f)
    check("an Epic game that is half installed isn't counted as installed", cut(["epic_installed"], EPIC_DIR=epic)["epic_installed"]() == {"A"})


# ---------------------------------------------------------------- 7. in front
@part("7. A store's window comes in front")
def in_front():
    did = []
    note = lambda what: lambda *a, **k: did.append((what, *a))
    ns = cut(["start_game", "wishlist_open", "epic_store_open"], open_target=note("open"), open_in_steam=note("steam"), bring_forward=note("front"), open_browser=note("web"),
             launcher_installed=lambda l: True, steam_path=lambda: TMP, EPIC_DIR=TMP, DISCOVER={"view": {"items": [{"epic": "free"}]}})

    def run(fn, *a):
        del did[:]
        ns[fn](*a)
        return list(did)
    uri = lambda u: {"type": "uri", "uri": u}
    epic = "com.epicgames.launcher://apps/x?action=install&silent=true"
    check("Install in Epic", run("start_game", {"id": "e", "installed": False}, uri(epic)) == [("open", epic), ("front", ("epicgameslauncher.exe",))], did)
    got = run("start_game", {"id": "a", "installed": False}, uri("amazon-games://play/x"))
    check("Install in Amazon Games", got[0] == ("open", "amazon-games://play/x") and "amazon games.exe" in got[-1][1], did)
    check("Install in Steam's own app", run("start_game", {"id": "steam-1", "appid": 1, "installed": False}, uri("steam://install/1")) == [("steam", "steam://install/1")], did)
    check("a game that is installed starts as before", run("start_game", {"id": "e", "installed": True}, uri(epic)) == [("open", epic)], did)
    check("Buy on Steam", run("wishlist_open", "7") == [("steam", "steam://store/7")], did)
    check("a free game's page in Epic", run("epic_store_open", "free") == [("open", "com.epicgames.launcher://store/p/free"), ("front", "epicgameslauncher.exe")], did)
    ns["steam_path"], ns["EPIC_DIR"] = lambda: None, os.path.join(TMP, "none")
    check("neither here: their web pages", [run("wishlist_open", "7")[0][0], run("epic_store_open", "free")[0][0]] == ["web", "web"], did)


# ---------------------------------------------------------------- 8. noticed
@part("8. A game installed or removed in its own store is noticed")
def noticed():
    lib, epic, pc = tempfile.mkdtemp(dir=TMP), tempfile.mkdtemp(dir=TMP), tempfile.mkdtemp(dir=TMP)
    apps, items, programs, reads = os.path.join(lib, "steamapps"), os.path.join(epic, "Data", "Manifests"), [{"key": "Old"}], []
    os.makedirs(items)
    os.makedirs(os.path.join(pc, "A game"))
    for n in ("One.lnk", "Two.url"):
        open(os.path.join(pc, n), "w").close()
    ns = cut(["folder_snapshot", "read"], config=lambda: {"romRoot": "", "libraries": [{"type": "pc", "path": pc}]}, steam_libraries=lambda: [lib], EPIC_DIR=epic,
             installed_programs=lambda: programs, xbox_folders=lambda: [])
    real = ns["read"]
    ns["read"] = lambda path, limit=None: reads.append(path) or real(path, limit)

    def look():
        if "STORE_RECORDS" in ns:
            ns["STORE_RECORDS"]["at"] = float("-inf")  # (half a minute later)
        return ns["folder_snapshot"]()
    manifest(apps, 50, "Here")
    try:
        was = look()
        check("a folder with a game and shortcuts in it can be watched", True)
    except TypeError as e:
        check("a folder with a game and shortcuts in it can be watched", False, e)
        shutil.rmtree(pc)
        os.makedirs(pc)
        was = look()
    check("nothing changed: nothing to do, and no file is read again", look() == was and len(reads) == 1, reads)
    manifest(apps, 51, "Coming", "1026", BytesToDownload="100", BytesDownloaded="1")
    manifest(apps, 51, "Coming", "1026", BytesToDownload="100", BytesDownloaded="50")
    check("a download under way: no scan for that", look() == was)
    manifest(apps, 51, "Coming")
    now = look()
    check("installed in Steam: noticed", now != was)
    manifest(apps, 51, "Coming", "1026", InstalledDepots={"1": {"manifest": "2"}})
    check("being updated: still installed", look() == now)
    os.remove(os.path.join(apps, "appmanifest_51.acf"))
    check("removed in Steam: noticed", look() == was and now != was)
    item = os.path.join(items, "e.item")
    for half, what in ((True, "half installed in Epic: not yet"), (False, "installed in Epic: noticed")):
        with open(item, "w") as f:
            json.dump({"AppName": "E", "bIsIncompleteInstall": half}, f)
        os.utime(item, (half + 1000, half + 1000))
        check(what, (look() == was) == half)
    now = look()
    programs.append({"key": "New game"})
    check("installed in EA, Ubisoft, GOG or another: noticed", look() != now)
    # a store's file that is damaged, or half written, never ends the watching
    SD.write_acf(apps, 52, {"appid": "52", "StateFlags": {"4": "x"}, "installdir": {"a": "b"}})
    with open(os.path.join(apps, "appmanifest_53.acf"), "wb") as f:
        f.write(b'"AppState"\n{\n\t"appid"\t"53"\n\t"StateFlags"\t"4"\n\t"installdir"\t{\n\xff\xfe')
    with open(os.path.join(items, "bad.item"), "w") as f:
        f.write('["a list", {"bIsIncomplete')
    with open(os.path.join(items, "list.item"), "w") as f:
        f.write('[1, 2]')
    try:
        check("a damaged file of a store doesn't end the watching", look() == look() and not ns["errors"], ns["errors"])
    except Exception as e:
        check("a damaged file of a store doesn't end the watching", False, f"{type(e).__name__}: {e}")


for d, _, names in os.walk(TMP):
    for name in names:
        os.chmod(os.path.join(d, name), 0o700)
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(FAILED)} failed" if FAILED else "\nAll passed")
sys.exit(bool(FAILED))
