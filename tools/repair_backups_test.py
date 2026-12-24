"""Proves the repairs of six faults in backups, restore, undo and uninstall, on functions cut out of the app's files.

    python tools/repair_backups_test.py [FOLDER]   the files of this project, or of another copy (an older one fails)

Nothing of the app is started: each part runs in a temp folder. No window, no network, under a minute.
"""
import ast
import builtins
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

FROM = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="ufe-backups-")
CHILDREN, FAILED = [], []
NOTHING = lambda *a, **k: None
TEXT = lambda s, **k: s.format(**k) if k else s
KID = "aabbccdd"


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


FILES = {name: index(os.path.join(FROM, name)) for name in ("server.py", "setup_ui.py")}


def cut(want, file="server.py", **stubs):
    """The functions named, with what they lean on, and `stubs` in place of the rest. DATA is a new folder."""
    names, data = FILES[file], tempfile.mkdtemp(dir=TMP)
    ns = {"__name__": "cut", "__file__": os.path.join(FROM, file), "DATA": data, "ROOT": data, "MAC": False, "T": TEXT, "SHARED_DIRS": set(),
          "errors": [], "log_error": lambda: ns["errors"].append(repr(sys.exc_info()[1])), **stubs}
    nodes, todo = {}, list(want)
    while todo:
        name = todo.pop()
        if name in stubs or name in ns or name not in names or id(names[name]) in nodes:
            continue
        nodes[id(names[name])] = names[name]
        todo += [x.id for x in ast.walk(names[name]) if isinstance(x, ast.Name) and not hasattr(builtins, x.id)]
    for node in sorted(nodes.values(), key=lambda n: n.lineno):
        try:
            exec(compile(ast.Module(body=[node], type_ignores=[]), file, "exec"), ns)
        except (ImportError, NameError):
            pass
    ns.update(stubs)
    return ns


def check(what, ok, note=""):
    print(("  ok    " if ok else "  FAIL  ") + what + (f"  ({note})" if note != "" and not ok else ""))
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


def write(path, data=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else json.dumps(data).encode())


def read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def hold(path):
    """Another program that has the file open: others may read it, but not replace, move or delete it."""
    p = subprocess.Popen([sys.executable, "-I", "-c", "import sys; f = open(sys.argv[1], 'rb'); print('ready', flush=True); sys.stdin.read()", path],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=0x08000000)
    CHILDREN.append(p)
    p.stdout.readline()
    return p


def let_go(p):
    p.stdin.close()
    p.wait()


def refused(fn, *a, **k):
    """What it says when it refuses, or "" when it doesn't."""
    try:
        fn(*a, **k)
    except ValueError as e:
        return str(e) or "refused"
    return ""


def find(folder, name):
    return sorted(os.path.relpath(os.path.join(d, name), folder).replace(os.sep, "/") for d, _, names in os.walk(folder) if name in names)


# ---------------------------------------------------------------- settings: restore and undo
def settings():
    """A data folder with settings, a backup of it from before the profile Kid, and then Kid with a save."""
    ns = cut(["make_backup", "restore_backup", "restore_undo", "backup_undo_folders", "backup_status", "profile_ids"], busy_with=lambda: "", scan=NOTHING,
             pin_check=NOTHING, forget_profile=NOTHING, full_version=lambda: "1", backup_missing=lambda cfg: [])
    data, out = ns["DATA"], tempfile.mkdtemp(dir=TMP)
    put = lambda rel, obj: write(os.path.join(data, rel), obj)
    put("config.json", {"which": "backup"})
    put("overrides.json", {"which": "backup"})
    put("playlog.json", {"which": "backup"})
    put("profiles.json", {"active": "", "profiles": []})
    ns["make_backup"](out)
    for name in ("config.json", "overrides.json", "playlog.json"):
        put(name, {"which": "mine"})
    put("profiles.json", {"active": "", "profiles": [KID]})
    put(f"profiles/{KID}/profile.json", {"name": "Kid"})
    put(f"profiles/{KID}/saves/card.mcr", b"kid's save")
    return ns, data, os.path.join(out, os.listdir(out)[0]), put


@part("11. A file of a profile is in use while a restore puts the profile aside")
def profile_in_use():
    ns, data, backup, put = settings()
    p = hold(os.path.join(data, "profiles", KID, "saves", "card.mcr"))
    said = refused(ns["restore_backup"], backup)
    check("the restore is refused", bool(said))
    check("the profile is whole and in its place", find(data, "card.mcr") == [f"profiles/{KID}/saves/card.mcr"] and find(data, "profile.json") == [f"profiles/{KID}/profile.json"],
          find(data, "profile.json") + find(data, "card.mcr"))
    check("the other settings are as they were", b"mine" in read(os.path.join(data, "config.json")) and ns["profile_ids"]() == [KID])
    let_go(p)
    ns["restore_backup"](backup)
    # (a leftover folder of that name, with something in it, when the undo brings the profile back)
    put(f"profiles/{KID}/left.txt", b"left")
    ns["restore_undo"]()
    check("an undo that finds a folder of that name puts the profile in its place, and loses neither",
          f"profiles/{KID}/saves/card.mcr" in find(data, "card.mcr") and bool(find(data, "left.txt")), find(data, "card.mcr") + find(data, "left.txt"))


@part("12. A settings file is in use, so a restore fails part way")
def settings_in_use():
    ns, data, backup, put = settings()
    was = {n: read(os.path.join(data, n)) for n in ("config.json", "overrides.json", "playlog.json", "profiles.json")}
    p = hold(os.path.join(data, "playlog.json"))
    said = refused(ns["restore_backup"], backup)
    now = {n: read(os.path.join(data, n)) for n in was}
    check("all of the old settings are back, as the message says", bool(said) and now == was, [n for n in was if now[n] != was[n]])
    check("  and the profile", ns["profile_ids"]() == [KID] and len(find(data, "card.mcr")) == 1)
    check("  with nothing half written left behind", not [n for n in os.listdir(data) if n.endswith(".undo.tmp")])
    let_go(p)

    # and when a file can't be put back: held only from the moment it was replaced
    ns, data, backup, put = settings()
    real, held = ns["replace_retry"], [None]

    def replace(src, dst):
        if "restore-stage" in src and os.path.basename(dst) == "playlog.json":  # the last straw: config.json is held once it is replaced
            held[0] = held[0] or hold(os.path.join(data, "config.json"))
            raise PermissionError("held")
        real(src, dst)
    ns["replace_retry"] = replace
    order = ns["restore_backup"]
    said = refused(order, backup)
    ns["replace_retry"] = real
    replaced = b"backup" in read(os.path.join(data, "config.json"))  # (only then was there something that couldn't go back)
    check("a file that can't be put back: the rest is back", replaced and b"mine" in read(os.path.join(data, "overrides.json")) and ns["profile_ids"]() == [KID], replaced)
    check("  the copy is kept and can be undone", bool(ns["backup_status"]()["undo"]) and "Undo the last restore" in said, said)
    let_go(held[0])
    ns["restore_undo"]()
    check("  Undo the last restore then finishes it", b"mine" in read(os.path.join(data, "config.json")) and not ns["backup_status"]()["undo"])


@part("13. Undo, a month after a restore")
def late_undo():
    ns, data, backup, put = settings()
    out = tempfile.mkdtemp(dir=TMP)
    ns["make_backup"](out)  # (with Kid in it)
    shutil.rmtree(os.path.join(data, "profiles", KID))
    put("profiles.json", {"active": "", "profiles": []})
    ns["restore_backup"](os.path.join(out, os.listdir(out)[0]))
    put(f"profiles/{KID}/saves/card.mcr", b"a month of playing")
    put("playlog.json", {"which": "a month of play time"})
    late = "11223344"
    put(f"profiles/{late}/profile.json", {"name": "Late"})
    put("profiles.json", {"active": "", "profiles": [KID, late]})

    p = hold(os.path.join(data, "profiles", KID, "saves", "card.mcr"))
    said = refused(ns["restore_undo"])
    check("with a save in use it is refused, and nothing has changed", bool(said) and b"a month" in read(os.path.join(data, "playlog.json"))
          and find(data, "card.mcr") == [f"profiles/{KID}/saves/card.mcr"] and ns["profile_ids"]() == [KID, late], said or "not refused")
    let_go(p)
    r = ns["restore_undo"]() if ns["backup_undo_folders"]() else {}
    kept = r.get("kept") or os.path.join(data, "nowhere")
    check("the settings from before are back", b"mine" in read(os.path.join(data, "playlog.json")) and KID not in ns["profile_ids"]())
    check("the emulator saves since then are kept, where it says", read(os.path.join(kept, "profiles", KID, "saves", "card.mcr")) == b"a month of playing", os.listdir(data))
    check("  and the play time", b"a month" in (read(os.path.join(kept, "playlog.json")) or b""))
    check("a profile made since then is still in the list", late in ns["profile_ids"](), ns["profile_ids"]())
    check("there is nothing more to undo", not ns["backup_undo_folders"]())

    # a profile's folder with only its saves in it (as an uninstall that kept the game saves leaves it), filled by a restore
    ns, data, backup, put = settings()
    out = tempfile.mkdtemp(dir=TMP)
    ns["make_backup"](out)  # (with Kid in it)
    shutil.rmtree(os.path.join(data, "profiles", KID))
    put("profiles.json", {"active": "", "profiles": []})
    put(f"profiles/{KID}/saves/card.mcr", b"kept by the uninstall")
    ns["restore_backup"](os.path.join(out, os.listdir(out)[0]))
    check("saves left in a profile's folder are that profile's again after a restore", ns["profile_ids"]() == [KID] and read(os.path.join(data, "profiles", KID, "saves", "card.mcr")) == b"kept by the uninstall")
    ns["restore_undo"]()
    check("  and after an undo it is out of the list again, not a profile without a name", ns["profile_ids"]() == [], ns["profile_ids"]())
    check("  with the saves where they were", read(os.path.join(data, "profiles", KID, "saves", "card.mcr")) == b"kept by the uninstall", find(data, "card.mcr"))


@part("13. An undo that a file in use stops part way")
def undo_part_way():
    ns, data, backup, put = settings()
    out = tempfile.mkdtemp(dir=TMP)
    ns["make_backup"](out)  # (with Kid in it)
    shutil.rmtree(os.path.join(data, "profiles", KID))
    put("profiles.json", {"active": "", "profiles": []})
    ns["restore_backup"](os.path.join(out, os.listdir(out)[0]))
    put(f"profiles/{KID}/saves/card.mcr", b"a month of playing")
    put("overrides.json", {"which": "a month of favourites"})
    put("playlog.json", {"which": "a month of play time"})
    ns["PROFILE"]["id"] = KID  # (the profile the restore added is the one in use)
    p = hold(os.path.join(data, "overrides.json"))
    r = ns["restore_undo"]()
    first = r.get("kept") or os.path.join(data, "nowhere")
    check("it says that it couldn't finish, and is still there to choose", bool(r.get("unfinished")) and bool(ns["backup_undo_folders"]()), r)
    check("  the rest is done", b"mine" in read(os.path.join(data, "playlog.json")) and b"a month" in read(os.path.join(data, "overrides.json")))
    check("  the profile whose folder went aside is no longer the one in use", ns["PROFILE"]["id"] == "", ns["PROFILE"])
    check("  and it says where the month of playing is kept", read(os.path.join(first, "profiles", KID, "saves", "card.mcr")) == b"a month of playing", os.listdir(data))
    let_go(p)
    put("playlog.json", {"which": "between the tries"})
    r = ns["restore_undo"]()
    aside = [n for n in os.listdir(data) if n.startswith("restore-undone")]
    check("the next try finishes it", not r.get("unfinished") and b"mine" in read(os.path.join(data, "overrides.json")) and not ns["backup_undo_folders"]())
    check("  and names the same folder, the only one, with all of it", r.get("kept") == first and aside == [os.path.basename(first)]
          and all(b"a month" in (read(os.path.join(first, n)) or b"") for n in ("overrides.json", "playlog.json")), aside)
    check("  what was written between the tries is kept beside it, over nothing", b"between" in (read(os.path.join(first, "playlog.json-later")) or b""), find(first, "playlog.json-later"))

    # many files that can't be put back (here: read-only): the settings aren't locked for a second each
    ns, data, backup, put = settings()
    ns["restore_backup"](backup)
    undo, pictures = ns["backup_undo_folders"]()[0][1], [f"art/{n}.png" for n in range(12)]
    for rel in pictures:
        write(os.path.join(undo, rel), b"old")
        put(rel, b"new")
        os.chmod(os.path.join(data, rel), 0o400)
    began = time.time()
    r = ns["restore_undo"]()
    check("twelve files that can't be put back don't keep the settings locked for twelve seconds", bool(r.get("unfinished")) and time.time() - began < 8, round(time.time() - began, 1))
    for rel in pictures:
        os.chmod(os.path.join(data, rel), 0o600)
    r = ns["restore_undo"]()
    check("  and once they can, the next try puts them back", not r.get("unfinished") and all(read(os.path.join(data, rel)) == b"old" for rel in pictures))


@part("13. The page after an undo")
def undo_page():
    node = shutil.which("node")
    if not node:
        return print("  (no node here: left out)")
    with open(os.path.join(FROM, "app", "app.js"), encoding="utf-8") as f:
        src = f.read()
    code = src[src.index("async function bkUndo(pin) {"):src.index("function backupRows() {")] + r"""
let said = '', reloads = 0, answer = null;
const T = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => v && k in v ? v[k] : m), P = {}, BK = {}, pinFirst = () => false, api = () => null, work = async () => answer,
  toast = s => { said = s; }, renderPanel = () => {}, profileReload = () => { reloads++; };
(async () => {
  const out = [];
  for (answer of [{ kept: '', unfinished: '' }, { kept: 'D:\\kept', unfinished: '' }, { kept: 'D:\\kept', unfinished: 'Not all of it' }, null]) {
    said = ''; reloads = 0; BK.undo = { at: 1 }; BK.done = null;
    await bkUndo();
    out.push({ said, reloads, offered: !!BK.undo, notes: BK.done ? BK.done.notes : null });
  }
  console.log(JSON.stringify(out));
})();"""
    r = subprocess.run([node, "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=20, creationflags=0x08000000)
    got = json.loads(r.stdout or "[]")
    got += [{"said": r.stderr[-300:], "reloads": 0, "offered": None, "notes": None}] * (4 - len(got))
    check("nothing kept: it says the settings are back and starts again, as before", bool(got[0]["said"]) and got[0]["reloads"] == 1 and not got[0]["offered"], got[0])
    check("something kept: it says where, and waits for Continue", got[1]["reloads"] == 0 and not got[1]["offered"] and "D:\\kept" in " ".join(got[1]["notes"] or []), got[1])
    check("not finished: it says so and where the copy is, and the undo is still offered",
          got[2]["offered"] is True and "Not all of it" in (got[2]["notes"] or []) and "D:\\kept" in " ".join(got[2]["notes"] or []), got[2])
    check("refused: nothing changes on the page", got[3]["offered"] is True and got[3]["notes"] is None and got[3]["reloads"] == 0, got[3])


# ---------------------------------------------------------------- PC game save backups
def game(**stubs):
    """A Steam game with saves, in a Steam folder of its own. Returns (functions, its save folder, the folder of its backups)."""
    steam = tempfile.mkdtemp(dir=TMP)
    ns = cut(["save_backup", "save_restore", "save_view", "save_prune", "save_choose", "save_set", "save_scan", "save_root"], **{
        "steam_path": lambda: steam, "steam_users": lambda: {str(76561197960265728 + 42): {}}, "save_game_running": lambda i: False,
        "save_protected": lambda: [], "game_dir": lambda i: "", "documents": lambda: os.path.join(steam, "docs"), "STATE": {"byId": {}, "games": []}, **stubs})
    # (what is in the temp folder may be used here: only the rule about the app's own data folder is left)
    return ns, os.path.join(steam, "userdata", "42", "440", "remote"), os.path.join(ns["DATA"], "save-backups", "steam-440")


@part("10. The save folder is empty or gone when a backup is to be restored")
def saves_gone():
    ns, folder, zips = game()
    save = os.path.join(folder, "slot", "1.sav")
    write(save, b"good")
    name = ns["save_backup"]("steam-440")["made"]
    for how in ("empty", "gone"):
        shutil.rmtree(folder if how == "gone" else os.path.join(folder, "slot"))
        view = ns["save_view"]("steam-440")
        check(f"{how}: the page offers it, with where it is from", view["backups"][0].get("usable") is True and view["backups"][0].get("folders") == [folder], view["backups"])
        said = refused(ns["save_restore"], "steam-440", name)
        check(f"{how}: it is restored", not said and read(save) == b"good", said)
    write(save, b"newer")
    r = ns["save_restore"]("steam-440", name)
    check("with saves there, they are backed up first, as before", bool(r["safety"]) and read(save) == b"good")

    ns, folder, zips = game()  # the folder chosen by the person has gone, and one that was another game's is still refused
    chosen, other = os.path.join(TMP, "chosen", "saves"), os.path.join(TMP, "other")
    write(os.path.join(chosen, "a.sav"), b"good")
    os.makedirs(other, exist_ok=True)
    ns["save_choose"]("steam-440", chosen)
    name = ns["save_backup"]("steam-440")["made"]
    shutil.rmtree(chosen)
    check("a chosen folder that has gone is made again", not refused(ns["save_restore"], "steam-440", name) and read(os.path.join(chosen, "a.sav")) == b"good")
    ns["save_choose"]("steam-440", other)
    said = refused(ns["save_restore"], "steam-440", name)
    check("a backup from a folder that isn't the game's is still refused", "isn't this game's save folder" in said and not os.listdir(other), said)
    check("  and the page knows", ns["save_view"]("steam-440")["backups"][0].get("usable") is False)

    # two folders of the list, one gone: what is in the other is backed up before it is written over
    one, two = os.path.join(TMP, "list", "one"), os.path.join(TMP, "list", "two")
    index = {"games": [["G", [one.replace(os.sep, "/"), two.replace(os.sep, "/") + "/*.sav"]]], "steam": {"440": 0}, "title": {}}
    ns, folder, zips = game(save_list=lambda: index)
    write(os.path.join(one, "a.sav"), b"one")
    write(os.path.join(two, "b.sav"), b"two")
    name = ns["save_backup"]("steam-440")["made"]
    shutil.rmtree(two)
    write(os.path.join(one, "a.sav"), b"newer")
    said = refused(ns["save_restore"], "steam-440", name)
    check("two folders, one gone: both are restored", not said and read(os.path.join(one, "a.sav")) == b"one" and read(os.path.join(two, "b.sav")) == b"two", said)
    # Steam has saves of its own now, so the list's folders aren't the ones in use: still backed up before being written over
    write(os.path.join(folder, "cloud.sav"), b"cloud")
    write(os.path.join(one, "a.sav"), b"newest")
    r = ns["save_restore"]("steam-440", name)
    import zipfile
    with zipfile.ZipFile(os.path.join(zips, r["safety"])) as z:
        held = [z.read(n) for n in z.namelist() if n != "backup.json"]
    check("what is written over is what is backed up first", b"newest" in held and read(os.path.join(one, "a.sav")) == b"one", held)


@part("47. Trying to restore a game's saves")
def tries():
    ns, folder, zips = game()
    save = os.path.join(folder, "1.sav")
    ns["save_set"](keep=3)
    names = []
    for n in range(3):
        write(save, b"save %d" % n)
        names.append(ns["save_backup"]("steam-440", force=True)["made"])
    scan = ns["save_scan"]

    def locked(folders):  # (one file another program holds: it can't be backed up first)
        files, skipped, sig = scan(folders)
        return files, skipped + [{"path": "0/1.sav", "why": "locked"}], sig
    ns["save_scan"] = locked
    said = [refused(ns["save_restore"], "steam-440", names[-1]) for _ in range(3)]
    check("three refused tries leave the backups as they were", all(said) and sorted(os.listdir(zips)) == sorted(names), sorted(os.listdir(zips)))
    ns["save_scan"] = scan
    check("  and the saves now are still backed up after the next session", bool(ns["save_backup"]("steam-440")["made"]))
    names = sorted(os.listdir(zips))
    check("the newest 3 are kept, as chosen", len(names) == 3, names)
    for n in range(6):
        write(save, b"try %d" % n)
        ns["save_restore"]("steam-440", names[n % 3])
    left = sorted(os.listdir(zips))
    check("six restores don't push the 3 backups off the end", set(names) <= set(left), left)
    check("  and only 3 copies from before a restore are kept", len(left) == 6, left)


@part("10. The page of a game's save backups")
def saves_page():
    node = shutil.which("node")
    if not node:
        return print("  (no node here: left out)")
    with open(os.path.join(FROM, "app", "app.js"), encoding="utf-8") as f:
        src = f.read()
    code = src[src.index("function saveRows() {"):src.index("// Settings › General: on/off, how many to keep")] + r"""
let said = '', restored = '';
const T = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => v && k in v ? v[k] : m), Tn = (n, a, b) => T(n === 1 ? a : b, { n }), P = { confirm: null },
  toast = s => { said = s; }, renderPanel = () => {}, icon = () => '', btn = () => 'A', fmtWhen = () => 'then', fmtSize = () => '1 KB', closePanel = () => {}, svRestore = b => { restored = b.name; };
const at = usable => ({ covered: true, folders: [], backups: [{ name: 'z', time: 1, files: 2, size: 1, locked: 0, reason: 'auto', folders: ['C:\\Saves\\G'], usable }], on: true, last: 1 });
const SV = { game: { title: 'G' }, data: at(true) }, row = () => saveRows().find(r => r.key === 'sv-z');
const subs = [row().sub]; row().act(); subs.push(row().sub); row().act(); subs.push(row().sub); row().act();
SV.data = at(false); P.confirm = null; row().act();
console.log(JSON.stringify({ subs, restored, said }));"""
    r = subprocess.run([node, "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=20, creationflags=0x08000000)
    got = json.loads(r.stdout or "{}") or {"subs": [], "restored": "", "said": r.stderr[-300:]}
    check("with no folder it can still be chosen, three presses restore it", got["restored"] == "z", got)
    check("  and each step says where it goes", len(got["subs"]) == 3 and all("C:\\Saves\\G" in s for s in got["subs"]), got["subs"])
    check("one that can't go back says which folder to choose", "C:\\Saves\\G" in got["said"], got["said"])


# ---------------------------------------------------------------- uninstall
@part("1. Uninstall with Also delete my settings")
def uninstall():
    def installed(outside=False):
        home = tempfile.mkdtemp(dir=TMP)
        app, local = os.path.join(home, "App"), os.path.join(home, "local")
        ns = cut(["Api", "game_saves", "NAME"], "setup_ui.py", winuser=type("Mine", (), {"someone_elses": staticmethod(lambda p: False), "keep_private": staticmethod(lambda p: True)}), LOCAL=local, NOTE=os.path.join(local, "note.txt"), TARGET=app, PROGRAMS=home, desktop=lambda: home,
                 stop_copies=NOTHING, clear_keep_on_screen=NOTHING, remove_home_app=NOTHING, version=lambda: "1", installed_version=lambda: "1", lang_name=lambda: "")
        # (this PC's registry is never touched)
        ns["winreg"] = type("winreg", (), {"HKEY_CURRENT_USER": 0, "KEY_SET_VALUE": 0, "OpenKey": staticmethod(none_there), "DeleteKey": staticmethod(none_there)})
        data = os.path.join(home, "old", "data") if outside else os.path.join(app, "data")
        if outside:
            write(os.path.join(local, "note.txt"), data.encode())
        write(os.path.join(app, "UltraFrontEnd.exe"), b"app")
        for rel in ("config.json", "art/a.png", "captures/c.png", "profiles.json", f"profiles/{KID}/profile.json", "lang.txt"):
            write(os.path.join(data, rel), b"{}")
        if not outside:
            os.chmod(os.path.join(data, "captures", "c.png"), 0o400)
        return ns, app, data

    def none_there(*a, **k):
        raise OSError("not here")

    def saves(data):
        write(os.path.join(data, "profiles", KID, "saves", "gba", "g.srm"), b"kid")
        write(os.path.join(data, "restore-undone-1", "profiles", "11223344", "saves", "h.srm"), b"aside")
        write(os.path.join(data, "restore-undone-1", "playlog.json"), b"{}")
        write(os.path.join(data, "save-backups", "steam-440", "20260101-000000.zip"), b"zip")
        write(os.path.join(data, "sidebyside", "copy2-main", "saves", "s.srm"), b"two")
        write(os.path.join(data, "sidebyside", "retroarch-copy2.cfg"), b"cfg")
        game = os.path.join(data, "unpacked", "g")
        write(os.path.join(game, "Disc", "g.iso"), b"iso")
        write(os.path.join(game, "Disc", "g.sav"), b"beside")
        write(game + ".done", {"stamp": "1:1", "files": {"Disc/g.iso": [3, os.path.getmtime(os.path.join(game, "Disc", "g.iso"))]}})

    def remove(ns, wipe, *drop):
        """What the page's button and then Close do. PowerShell isn't run: its script is read instead."""
        api, scripts = ns["Api"]("uninstall"), []
        if drop:
            api.drop_saves = drop[0]
        api._uninstall(wipe)
        ns["subprocess"] = type("sub", (), {"Popen": staticmethod(lambda args, **k: scripts.append(args))})
        api.close()
        import base64
        script = base64.b64decode(scripts[0][-1]).decode("utf-16-le")
        if "-ne 'data'" not in script:
            for d, _, names in os.walk(ns["TARGET"]):  # (as Remove-Item -Force does)
                for n in names:
                    os.chmod(os.path.join(d, n), 0o700)
            shutil.rmtree(ns["TARGET"], ignore_errors=True)
        return api
    left = lambda top: sorted(os.path.relpath(os.path.join(d, n), top).replace(os.sep, "/") for d, _, ns in os.walk(top) for n in ns)
    mine = ["g.sav", "g.srm", "h.srm", "s.srm", "20260101-000000.zip"]

    for outside in (False, True):
        where = "settings kept elsewhere: " if outside else ""
        ns, app, data = installed(outside)
        saves(data)
        info = ns["Api"]("uninstall").info()
        check(f"{where}the page knows there are game saves", info.get("saves") is True)
        api = remove(ns, True)
        check(f"{where}the game saves and save backups are still there", sorted(map(os.path.basename, left(data))) == sorted(mine), left(data))
        check(f"{where}  and it says where", api.state().get("saves") == [os.path.abspath(data)], api.state())
        ns, app, data = installed(outside)
        saves(data)
        remove(ns, True, True)
        check(f"{where}with the second tick all of it goes", not left(data), left(data))
    ns, app, data = installed()
    check("without any there is no second tick", not ns["Api"]("uninstall").info().get("saves"))
    remove(ns, True)
    check("  and all of it goes, as before", not left(data), left(data))
    ns, app, data = installed()
    saves(data)
    before = left(data)
    remove(ns, False)
    check("without the first tick nothing in the settings is touched", left(data) == before)


for p in CHILDREN:
    if p.poll() is None:
        p.kill()
    p.wait()
for d, dirs, names in os.walk(TMP):
    for name in dirs + names:
        os.chmod(os.path.join(d, name), 0o700)
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(FAILED)} failed" if FAILED else "\nAll passed")
sys.exit(bool(FAILED))
