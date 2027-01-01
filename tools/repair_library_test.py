"""Proves the repairs of the library, wishlist, weather and Spotify faults, on functions cut out of server.py and the page.

    python tools/repair_library_test.py [SERVER.PY]   the one of this project, or another (an older one fails; its app/ and
                                                      addon-store/ folders are read from beside it)

Nothing of the app is started: each part runs on a temp folder, with stand-ins for the network and for the files the app
keeps. No window, no network, under a minute. (Node runs the three bits of page and add-on script: it is needed for those.)
"""
import ast
import builtins
import copy
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time as real_time
import types
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "server.py")
APP_JS = os.path.join(os.path.dirname(SERVER), "app", "app.js")  # (an older checkout's page and add-on go with its server.py)
WEATHER_JS = os.path.join(os.path.dirname(SERVER), "addon-store", "weather", "addon.js")
TMP = tempfile.mkdtemp(prefix="ufe-repair-library-")
FAILED = []
NOTHING = lambda *a, **k: None
DAY = 86400
NODE = shutil.which("node")


def index():
    """Every top-level name of server.py -> the statement that makes it."""
    found = {}
    with open(SERVER, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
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
    return found, tree


NAMES, TREE = index()


def cut(want, **stubs):
    """The functions named, with whatever of server.py they lean on, and `stubs` in place of the rest."""
    data = tempfile.mkdtemp(dir=TMP)
    ns = {"__name__": "cut", "__file__": SERVER, "DATA": data, "MAC": False, "T": lambda s, **k: s.format(**k) if k else s, "N": lambda s: s,
          "log_error": NOTHING, **stubs}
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
        except Exception as e:  # (an older server.py may not get to the end of it)
            check("ran to the end", False, f"{type(e).__name__}: {e}")
        return fn
    return deco


def memory():
    """Stand-ins for load() and store(): the files the app keeps, in a dict. Gives (files, load, store, loads), loads counting
    each file's reads."""
    files, loads = {}, {}

    def load(name, default, folder=None):
        loads[name] = loads.get(name, 0) + 1
        return copy.deepcopy(files[name]) if name in files else default

    def store(name, obj, folder=None):
        files[name] = copy.deepcopy(obj)

    return files, load, store, loads


def write(path, data=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def run_node(code, **env):
    r = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=60, env={**os.environ, **env}, creationflags=0x08000000)
    return r.stdout.strip(), r.stderr.strip()


# ---------------------------------------------------------------- 14. the folder watcher with a shortcut in a PC games folder
@part("14. Folder watcher: a shortcut beside game folders")
def watcher():
    games = os.path.join(TMP, "pcgames")
    os.makedirs(os.path.join(games, "Some Game"))
    write(os.path.join(games, "Linked.lnk"))
    write(os.path.join(games, "Web.url"))
    cfg = {"romRoot": "", "libraries": [{"type": "pc", "path": games}]}
    ns = cut(["folder_snapshot"], config=lambda: cfg, store_records=lambda: [])  # (what the stores have installed is not this PC's business here)
    snap = ns["folder_snapshot"]()  # (the old one raises TypeError here: strings and tuples don't sort together)
    check("the snapshot is made with a folder and shortcuts together", len(snap) == 3, snap)
    check("  the shortcuts are in it", any(e[0].endswith("Linked.lnk") for e in snap) and any(e[0].endswith("Web.url") for e in snap))
    check("  and the same again when nothing changed", ns["folder_snapshot"]() == snap)
    write(os.path.join(games, "New.lnk"))
    check("  a new shortcut changes it", ns["folder_snapshot"]() != snap)
    check("  and the watcher's own test of new files (a tuple of three) still skips them", all(len(e) in (1, 3) for e in ns["folder_snapshot"]()))


# ---------------------------------------------------------------- 35. signing in is not buying
@part("35. Recently added: a first sign-in is not a purchase")
def first_seen():
    files, load, store, _ = memory()
    clock = [1_000_000]
    ns = cut(["note_first_seen"], load=load, store=store, time=types.SimpleNamespace(time=lambda: clock[0], sleep=NOTHING))
    note = ns["note_first_seen"]
    takes_accounts = "listed" in inspect.signature(note).parameters

    def scan(ids, **listed):
        games = {i: {"id": i, "installed": i in installed} for i in ids}
        note(games, listed) if takes_accounts else note(games)
        return {i: g["firstSeen"] for i, g in games.items()}

    installed = ["steam-1", "steam-2"]
    scan(installed)  # the first scan at start: no account yet
    clock[0] += 5 * DAY
    owned = [f"steam-{n}" for n in range(3, 60)]
    got = scan(installed + owned, steam="765")  # Steam signed in: the whole library arrives at once
    check("the games that arrive with a sign-in are not stamped as just bought", all(got[i] == 0 for i in owned), got["steam-3"])
    check("  the installed ones keep their place", got["steam-1"] == 0)
    clock[0] += 2 * DAY
    got = scan(installed + owned + ["steam-99", "epic-new"], steam="765")
    check("a game bought later still goes first (stamped now)", got["steam-99"] == clock[0], got["steam-99"])
    check("  and an Epic game that is new while Epic is not signed in is stamped now too", got["epic-new"] == clock[0])
    clock[0] += DAY
    got = scan(installed + owned + ["steam-99", "epic-new", "epic-a", "epic-b"], steam="765", epic="e1")
    check("Epic signing in later: its list is not stamped as bought", got["epic-a"] == 0 and got["epic-b"] == 0 and got["steam-99"] != 0)
    clock[0] += DAY
    got = scan(installed + owned + ["steam-99", "steam-100"], steam="765", epic="e1")
    check("  a new game after that is stamped now", got["steam-100"] == clock[0])
    got = scan(installed + owned + ["steam-99", "steam-100", "steam-x1", "steam-x2"], steam="other")
    check("another Steam account's list is not stamped as bought either", got["steam-x1"] == 0 and got["steam-x2"] == 0)
    got = scan(installed + owned + ["steam-99", "steam-100", "steam-x1", "steam-x2", "steam-y"])  # (the list failed this time, nothing says its account)
    check("a game found while no account list came back is stamped now (as before)", got["steam-y"] == clock[0])
    check("the file keeps the games' times beside the marks (older readers only look games up by id)", all(isinstance(files["first-seen.json"][k], int) for k in ("steam-1", "steam-99")))

    # the update itself: Steam and Epic were linked long before, and the file an older version wrote has no marks
    epics = [f"epic-{n}" for n in range(20)]
    files["first-seen.json"] = {i: 0 for i in installed + owned + epics}
    clock[0] += DAY
    got = scan(installed + owned + epics + ["steam-bought", "epic-bought"], steam="765", epic="e1")
    check("after the update, with the accounts linked long before: a game bought meanwhile still goes first",
          got["steam-bought"] == clock[0] and got["epic-bought"] == clock[0], (got["steam-bought"], got["epic-bought"]))
    check("  and the accounts are marked from then on", files["first-seen.json"].get("@steam") == "765" and files["first-seen.json"].get("@epic") == "e1")
    # a first sign-in on a PC where a few of the account's games were installed once and removed again
    files["first-seen.json"] = {i: 0 for i in installed + owned[:4]}
    got = scan(installed + owned, steam="765")
    check("a first sign-in with a few games known from earlier installs is still not a purchase", all(got[i] == 0 for i in owned), sum(1 for i in owned if got[i]))
    files["first-seen.json"] = {"steam-1": 0, "steam-2": 0}
    joined = {"steam-1": {"id": "steam-1", "installed": True, "copies": [{"id": "steam-1", "installed": True}, {"id": "epic-1", "installed": False}]},
              **{i: {"id": i, "installed": False} for i in epics[2:]}}
    note(joined, {"epic": "e1"}) if takes_accounts else note(joined)
    check("  nor is a copy on the new account of a game already there", files["first-seen.json"].get("epic-1") == 0 and joined["steam-1"]["firstSeen"] == 0, files["first-seen.json"].get("epic-1"))


# ---------------------------------------------------------------- 34. a hidden second copy
@part("34. A game whose second copy was hidden before the copies were joined")
def hidden_copy():
    def games():
        return {"steam-9": {"id": "steam-9", "title": "Some Game", "source": "Steam", "installed": True, "minutes": 900, "lastPlayed": 5},
                "epic-x": {"id": "epic-x", "title": "Some Game™", "source": "Epic", "installed": False, "minutes": 0, "lastPlayed": 0}}

    files, load, store, _ = memory()
    ns = cut(["group_copies"], load=load, store=store)
    files["overrides.json"] = {"epic-x": {"hidden": True}}
    ns["group_copies"](games(), {"groupCopies": True})
    o = files["overrides.json"]
    check("a copy hidden on its own does not hide the joined game", not (o.get("steam-9") or {}).get("hidden"), o)
    check("  its mark stays with it, for when the games are not joined", (o.get("epic-x") or {}).get("hidden") is True, o)
    files["overrides.json"] = {"steam-9": {"hidden": True, "favorite": True}}  # hidden as one game in 1.3.0 to 1.3.4: the mark is on the shown copy only
    ns["group_copies"](games(), {"groupCopies": True})
    other = games()
    other["steam-9"]["installed"], other["epic-x"]["installed"] = False, True  # the other copy becomes the shown one
    ns["group_copies"](other, {"groupCopies": True})
    o = files["overrides.json"]
    check("a game hidden by an earlier version stays hidden when another copy becomes the shown one",
          list(other) == ["epic-x"] and (o.get("epic-x") or {}).get("hidden") is True and (o.get("steam-9") or {}).get("hidden") is True, o)
    check("  its favourite went across with it", (o.get("epic-x") or {}).get("favorite") is True, o)
    files["overrides.json"] = {"steam-9": {"hidden": True}}
    alone = games()
    ns["group_copies"](alone, {"groupCopies": True})
    del alone["steam-9"]  # (its account is disconnected: the other copy is all that is left)
    check("  and when the copy that was shown is gone", (files["overrides.json"].get("epic-x") or {}).get("hidden") is True, files["overrides.json"])
    files["overrides.json"] = {"steam-9": {"status": "playing"}, "epic-x": {"status": "finished", "favorite": True}}
    ns["group_copies"](games(), {"groupCopies": True})
    o = files["overrides.json"]
    check("the shown copy keeps its own status", o["steam-9"].get("status") == "playing", o)
    check("  a favourite still moves across", o["steam-9"].get("favorite") is True and "favorite" not in o.get("epic-x", {}), o)

    # /api/game/hide: its own block of the server's request handler, run as a function
    block = next(n for n in ast.walk(TREE) if isinstance(n, ast.If) and isinstance(n.test, ast.Compare) and isinstance(n.test.comparators[0], ast.Constant)
                 and n.test.comparators[0].value == "/api/game/hide")
    fn = ast.parse("def hide(self, body):\n    pass").body[0]
    fn.body = block.body
    state = {"byId": {}}
    ns2 = cut(["OVERRIDES_LOCK"], load=load, store=store, STATE=state)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[])), SERVER, "exec"), ns2)
    me = types.SimpleNamespace(reply=lambda x: x)
    joined = {"id": "steam-9", "copies": [{"id": "steam-9"}, {"id": "epic-x"}]}
    state["byId"]["steam-9"] = joined
    files["overrides.json"] = {}
    ns2["hide"](me, {"id": "steam-9", "hidden": True})
    check("hiding a joined game marks every copy, so it stays hidden when another copy is the shown one",
          files["overrides.json"] == {"steam-9": {"hidden": True}, "epic-x": {"hidden": True}}, files["overrides.json"])
    ns2["hide"](me, {"id": "steam-9", "hidden": False})
    check("  showing it again clears every copy", files["overrides.json"] == {}, files["overrides.json"])
    state["byId"]["solo"] = {"id": "solo"}
    ns2["hide"](me, {"id": "solo", "hidden": True})
    check("a game of one copy is hidden as before", files["overrides.json"] == {"solo": {"hidden": True}}, files["overrides.json"])


# ---------------------------------------------------------------- 27. details cache read again and again
@part("27. Start-up lookups read the details file once")
def warm():
    files, load, store, loads = memory()
    games = [{"id": f"g{n}", "title": f"G{n}", "lastPlayed": n} for n in range(40)]
    files["info-cache.json"] = {g["id"]: {"fresh": True, "d": {"metacritic": 1, "userScore": 1}} for g in games[:30]}
    for g in games[30:35]:  # saved without the scores
        files["info-cache.json"][g["id"]] = {"fresh": True, "d": {}}
    files["info-cache.json"]["g99"] = {"fresh": True, "d": {}}  # (a game that is no longer in the library)
    looked, scored, held = [], [], []
    holds = lambda: held.append(isinstance(sys._getframe(2).f_locals.get("cache"), dict))  # (asked from inside a lookup: what warm_details has by then)
    ns = cut(["warm_details", "has_scores"], load=load, store=store, STATE={"games": games}, WIKI_BG=types.SimpleNamespace(on=False),
             time=types.SimpleNamespace(sleep=NOTHING, time=real_time.time), wait_for_setup=NOTHING, all_news=NOTHING,
             info_fresh=lambda hit, g: bool(hit and hit.get("fresh")), config=lambda: {"onlineCovers": True},
             steam_appid_for=lambda g: None, local_steam_art=lambda g, a: {},
             remote_info=lambda g, a, art: (looked.append(g["id"]), holds()), fill_metacritic=lambda g: (scored.append(g["id"]), holds()))
    ns["warm_details"]()
    reads = loads.get("info-cache.json", 0)
    check("the file is read twice at the most (the old one: about three times for each game)", reads <= 2, f"{reads} reads for 40 games")
    check("  only the games without saved details are looked up", sorted(looked) == [f"g{n}" for n in range(35, 40)], sorted(looked))
    check("  only the games saved without scores are asked for them", sorted(scored) == [f"g{n}" for n in range(30, 35)], sorted(scored))
    check("  the whole file is not held in memory while the lookups run (hours, on a big library)", len(held) == 10 and not any(held), held)


@part("27. The library list reads the genres again only when the details file changed")
def genres():
    files, load, store, loads = memory()
    state = {"games": [{"id": "a", "installed": True, "cover": "", "minutes": 0}, {"id": "b", "installed": True, "cover": "", "minutes": 0}]}
    files["info-cache.json"] = {"a": {"d": {"genres": ["Racing video game"]}}}
    path = os.path.join(TMP, "info-cache.json")
    ns = cut(["public_games", "tidy_genres"], load=load, store=store, STATE=state, DATA=TMP, GAME_DISPLAY="display.json", SIDE_BY_SIDE=False,
             config=lambda: {"showUninstalled": True}, web_art=lambda c, cfg: c, launch_opts_all=lambda: {}, sbs_kind=lambda g: None)

    def listed():
        out = ns["public_games"]()
        return {g["id"]: g["genres"] for g in out}

    def save(obj):  # (the real file, whose time and size the list goes by; the stand-in load gives what the dict holds)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f)
        files["info-cache.json"] = obj

    save(files["info-cache.json"])
    first = listed()
    check("the genres are tidied as before", first == {"a": ["Racing"], "b": []}, first)
    listed(), listed()
    check("a second and third list read nothing again (the old one: every time)", loads.get("info-cache.json", 0) <= 1, f"{loads.get('info-cache.json', 0)} reads for 3 lists")
    save({"a": {"d": {"genres": ["Racing video game"]}}, "b": {"d": {"genres": ["Puzzle"]}}})
    check("  a changed file is read again", listed() == {"a": ["Racing"], "b": ["Puzzle"]})
    save({"a": {"d": {"genres": ["Racing video game"]}}, "gone-1": {"d": {"genres": [None]}}, "gone-2": ["not details"], "gone-3": None})
    try:
        odd = listed()
    except Exception as e:
        odd = type(e).__name__
    check("  an odd entry of a game that is no longer there doesn't take the list down", odd == {"a": ["Racing"], "b": []}, odd)


# ---------------------------------------------------------------- 24. Epic games with no internet
@part("24. Epic games stay in the library when Epic can't be asked")
def epic():
    files, load, store, _ = memory()
    state = {"online": True, "installed": {"AppA"}, "catalog_up": True}
    records = [{"namespace": "ns1", "catalogItemId": "c1", "appName": "AppA"}, {"namespace": "ns2", "catalogItemId": "c2", "appName": "AppB"}]
    titles = {"c1": "Game A", "c2": "Game B"}

    def http_json(url, data=None, headers=None, timeout=15):
        if not state["online"]:
            raise urllib.error.URLError("no internet")
        if url.startswith("https://lib/"):
            return {"records": records}
        if not state["catalog_up"]:
            raise urllib.error.URLError("catalog down")
        cid = url.split("id=")[1].split("&")[0]
        return {cid: {"title": titles[cid], "categories": [{"path": "games"}], "keyImages": [], "description": "d"}}

    def epic_access():
        if not state["online"]:
            raise urllib.error.URLError("no internet")
        return {"access_token": "t"}

    folder = os.path.join(TMP, "epic-launcher")
    os.makedirs(folder, exist_ok=True)
    ns = cut(["scan_epic", "StaleScan"] + [n for n in ("epic_listed", "epic_launch") if n in NAMES],
             load=load, store=store, http_json=http_json, epic_access=epic_access, epic_installed=lambda: set(state["installed"]),
             EPIC_LIBRARY="https://lib/", EPIC_CATALOG="https://cat/{}", EPIC_UA="x", EPIC_DIR=folder)
    scan = ns["scan_epic"]
    accounts = {"epic": {"account_id": "acc1", "refresh_token": "r"}}
    online = scan(accounts)
    check("a scan with Epic reachable lists the games", sorted(g["id"] for g in online) == ["epic-AppA", "epic-AppB"])
    check("  one installed, one not", {g["id"]: g["installed"] for g in online} == {"epic-AppA": True, "epic-AppB": False})
    state["online"] = False
    state["installed"] = {"AppB"}
    try:
        got = scan(accounts)
        stale = None
    except ns["StaleScan"] as s:
        got, stale = s.games, s
    except urllib.error.URLError:
        got, stale = [], None
    check("offline: the games kept from the last good scan stand in (a StaleScan, as Steam's)", stale is not None and sorted(g["id"] for g in got) == ["epic-AppA", "epic-AppB"],
          "no kept list: the games vanish" if stale is None else "")
    if stale is not None:
        check("  it says why (the connection)", isinstance(stale.cause, urllib.error.URLError))
        now = {g["id"]: (g["installed"], g["launch"]["uri"].split("action=")[1].split("&")[0]) for g in got}
        check("  what is installed is looked at again, not what it was", now == {"epic-AppA": (False, "install"), "epic-AppB": (True, "launch")}, now)
    check("  the kept list holds games only, never the sign-in", "refresh_token" not in json.dumps(files.get("epic-owned-cache.json", {})))
    try:
        scan({"epic": {"account_id": "someone-else", "refresh_token": "r"}})
        other = "nothing raised"
    except urllib.error.URLError:
        other = "raised"
    except Exception as e:
        other = type(e).__name__
    check("  another account's list is never shown as this one's", other == "raised", other)
    state["online"] = True
    state["catalog_up"] = False
    files["epic-catalog.json"] = {}  # (catalog saved earlier is gone, and the lookup fails now)
    again = scan(accounts)
    check("one game whose lookup fails keeps its place from the kept list", sorted(g["id"] for g in again) == ["epic-AppA", "epic-AppB"], [g["id"] for g in again])
    state["catalog_up"] = True
    for junk in (None, ["x"], {"account_id": "acc1", "games": "x"}, {"account_id": "acc1", "games": [{"id": "epic-AppA", "epic": {}}]}, {"account_id": "acc1"}):
        files["epic-owned-cache.json"] = junk  # (a kept file that is not such a list)
        try:
            state["online"] = True
            fine = sorted(g["id"] for g in scan(accounts)) == ["epic-AppA", "epic-AppB"]
            files["epic-owned-cache.json"], state["online"] = junk, False
            try:
                scan(accounts)
                fine = False
            except urllib.error.URLError:
                pass  # (nothing kept that can be used: the plain failure, as with no file)
        except Exception as e:
            fine = type(e).__name__
        check(f"a kept file that can't be used never stops Epic being asked ({json.dumps(junk)[:40]})", fine is True, fine)


# ---------------------------------------------------------------- 29. coming soon: the date
@part("29. Wishlist cards that are coming soon show the date")
def soon():
    if not NODE:
        return check("node is there", False, "not found")
    src = open(APP_JS, encoding="utf-8").read()
    fmt = src[src.index("function fmtDate(ts) {"):]
    fmt = fmt[:fmt.index("\n}\n") + 3]
    zone = next(l for l in src.splitlines() if l.startswith("const zoneOpt = "))
    when = src[src.index("  // (fmtDate counts days") if "  // (fmtDate counts days" in src else src.index("  const when = "):]
    when = when[:when.index("  const group =")]
    code = ("const PROFILE = { timezone: 'auto' }, T = (s, o) => o ? s.replace(/\\{(\\w+)\\}/g, (m, k) => o[k]) : s, LOC = d => d, fixed = x => x;\n"
            + zone + "\n" + fmt + "\n" + when + """
const at = days => Math.floor(Date.now() / 1000) + days * 86400, year = new Date().getFullYear();
const out = [
  when({ date: at(40), dated: '' }), when({ date: at(1), dated: 'date_full' }), when({ date: at(400), dated: '' }),
  when({ date: at(60), dated: 'date_month' }), when({ date: at(500), dated: 'date_year' }), when({ date: 0 }), when({ when: 'Q3 2027', date: at(5) }),
  when({ date: at(500), dated: 'date_quarter' }), when({ date: at(300), dated: 'text_comingsoon' }), when({ date: at(300), dated: 'text_tba' }),
];
console.log(JSON.stringify(out));
""")
    out, err = run_node(code)
    try:
        got = json.loads(out)
    except ValueError:
        return check("the page's own date code ran", False, err[:200] or out[:200])
    check("a date still to come is not called Today", "Today" not in got[:5], got)
    check("  a day is shown as a day (with the year only when it is another one)", all(re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}(, \d{4})?", x) for x in got[:2]), got[:2])
    check("  one in another year says the year", bool(re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}, \d{4}", got[2])), got[2])
    check("  a month is shown as a month and year", bool(re.fullmatch(r"[A-Z][a-z]+ \d{4}", got[3])), got[3])
    check("  a year alone as the year", bool(re.fullmatch(r"\d{4}", got[4])), got[4])
    check("  no date yet: it says so; a message from the store is kept", got[5] == "Date to be announced" and got[6] == "Q3 2027", got[5:])
    check("  a quarter as its year", bool(re.fullmatch(r"\d{4}", got[7])), got[7])
    check("  a game the store only calls coming soon gets no year made up from the placeholder date", got[8:] == ["Date to be announced"] * 2, got[8:])


@part("29. A GOG game's release day is that day wherever the PC is")
def gog_day():
    def down(*a, **k):
        raise urllib.error.URLError("no internet")

    ns = cut(["gog_item"], http_json=down, store_country=lambda: "US")
    item = ns["gog_item"]({"id": 7, "title": "Some Game", "release_date": "2031-02-02T00:00:00+0200"})
    days = {real_time.gmtime(item["date"] + hours * 3600)[:3] for hours in range(-10, 14)}
    check("the card and the calendar say the store's day from Hawaii to New Zealand (the old one: the day before in the Americas)", days == {(2031, 2, 2)}, sorted(days))
    check("  it is still coming soon, and one with no date has none", item["soon"] is True and ns["gog_item"]({"id": 8})["date"] == 0, item)


# ---------------------------------------------------------------- 28. the weather add-on and a time zone left on Automatic
@part("28. Weather: a time zone left on Automatic is this PC's own")
def weather():
    if not NODE:
        return check("node is there", False, "not found")
    code = """
const fs = require('fs'); let addon;
global.UFE = { addon: o => { addon = o; } };
eval(fs.readFileSync(process.env.ADDON, 'utf8'));
const urls = [];
global.fetch = async url => { urls.push(String(url)); return { json: async () => ({ results: [{ name: 'X', latitude: 1, longitude: 2 }], current: { temperature_2m: 20, relative_humidity_2m: 5, weather_code: 0 } }) }; };
global.setInterval = () => 0;
const el = () => ({ before() {}, prepend() {}, remove() {}, set innerHTML(v) {}, set textContent(v) {} });
global.document = { createElement: el, getElementById: () => null };
const run = async (tz, city) => {
  urls.length = 0; addon.places = {};
  const slot = { querySelector: () => null, prepend() {} };
  await addon.mount({ slot: () => slot, settings: () => (city ? { city } : {}), timezone: () => tz });
  await new Promise(r => setTimeout(r, 30));
  return urls.filter(u => u.includes('geocoding')).map(u => decodeURIComponent(u.split('name=')[1]));
};
(async () => { console.log(JSON.stringify([await run('auto'), await run(''), await run('Australia/Sydney'), await run('auto', 'Oslo')])); })();
"""
    out, err = run_node(code, ADDON=WEATHER_JS, TZ="Europe/London")
    try:
        got = json.loads(out)
    except ValueError:
        return check("the add-on ran", False, err[:200] or out[:200])
    check("on Automatic it asks for the city of this PC's zone, not for 'auto'", got[0] == ["London"], got[0])
    check("  an empty zone the same", got[1] == ["London"], got[1])
    check("  a zone the person chose is still used", got[2] == ["Sydney"], got[2])
    check("  a city typed in the add-on still wins", got[3] == ["Oslo"], got[3])


# ---------------------------------------------------------------- 30. the Spotify page is a sub-page
@part("30. The Spotify connect page is a Settings sub-page")
def spotify():
    if not NODE:
        return check("node is there", False, "not found")
    src = open(APP_JS, encoding="utf-8").read()
    sub = next(l for l in src.splitlines() if l.startswith("const SUB_VIEW = "))
    scenes = src[src.index("const VIEW_SCENES = "):]
    scenes = scenes[:scenes.index("};") + 2]
    title = next(l for l in src.splitlines() if l.lstrip().startswith("let title = { steam:"))
    out, err = run_node(f"{sub}\n{scenes}\nconsole.log(JSON.stringify([SUB_VIEW.spotify, SUB_VIEW.steam, VIEW_SCENES.spotify, VIEW_SCENES.steam]))")
    try:
        got = json.loads(out)
    except ValueError:
        return check("the page's tables ran", False, err[:200] or out[:200])
    check("Back from it leads to Accounts, as from Steam's", got[0] == "accounts" == got[1], got)
    check("  it has the scene of the other connect pages", got[2] == "connect" == got[3], got)
    check("  and a title of its own", "spotify: T('Connect Spotify')" in title)


for d, dirs, names in os.walk(TMP):
    for name in dirs + names:
        os.chmod(os.path.join(d, name), 0o700)
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(FAILED)} failed" if FAILED else "\nAll passed")
sys.exit(bool(FAILED))
