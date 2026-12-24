"""Proves the repairs around other Windows accounts and other programs on the same PC, on functions cut out of the app's files.

    python tools/repair_accounts_test.py [FOLDER]   the files of this project, or of another folder (older ones fail)

Nothing of the app is started, no window opens, no setting changes: each part runs in a temp folder, with a small server of its
own on a free port of this PC where one is needed. Windows only, no network, under a minute.
"""
import ast
import builtins
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="ufe-accounts-")
FAILED = []
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "appdata")  # (the key's folder: never this account's own)
sys.path.insert(0, ROOT)
try:
    import winuser
except ImportError:  # (older files)
    winuser = None


def names_of(file):
    """Every top-level name of a file -> the statement that makes it."""
    found = {}
    with open(os.path.join(ROOT, file), encoding="utf-8") as f:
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


FILES = {}


def cut(file, want, alone=False, **stubs):
    """The functions named, with whatever of their file they lean on, and `stubs` in place of the rest. alone: only the ones
    named, and everything else of the file they mention does nothing."""
    names = FILES.setdefault(file, names_of(file))
    ns = {"__name__": "cut", "__file__": os.path.join(ROOT, file), "MAC": False, "T": lambda s, **k: s.format(**k) if k else s, "log_error": lambda: None, **stubs}
    nodes, todo = {}, list(want)
    while todo:
        name = todo.pop()
        if name in ns or name not in names or id(names[name]) in nodes:
            continue
        nodes[id(names[name])] = names[name]
        if alone and not isinstance(names[name], (ast.Import, ast.ImportFrom)):
            for x in ast.walk(names[name]):
                if isinstance(x, ast.Name) and x.id in names and x.id not in want:
                    if isinstance(names[x.id], (ast.Import, ast.ImportFrom)):
                        todo.append(x.id)
                    else:
                        ns.setdefault(x.id, lambda *a, **k: None)
            continue
        todo += [x.id for x in ast.walk(names[name]) if isinstance(x, ast.Name) and not hasattr(builtins, x.id)]
    for node in sorted(nodes.values(), key=lambda n: n.lineno):
        try:
            exec(compile(ast.Module(body=[node], type_ignores=[]), file, "exec"), ns)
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
        except Exception as e:  # (older files may not get to the end of it)
            check("ran to the end", False, f"{type(e).__name__}: {e}")
        return fn
    return deco


# ---------------------------------------------------------------- 1. a window of another folder
@part("The window of a copy in another folder (41)")
def _():
    image = [""]
    ns = cut("server.py", ["own_window"], ROOT=r"C:\Ultra-Front-End\App", process_image=lambda pid: image[0])
    for path, own in ((r"C:\Ultra-Front-End\App\UltraFrontEnd.exe", True), (r"C:\Users\a\Downloads\UltraFrontEnd.exe", True),
                      (r"C:\Users\a\Downloads\UltraFrontEnd (1).old.exe", True), (r"C:\py\pythonw.exe", True), (r"C:\Windows\explorer.exe", False),
                      (r"C:\Users\a\Downloads\UltraFrontEnd-Setup.exe", False), (r"C:\Ultra-Front-End\App\data\windows-home-app\UltraFrontEndHome.exe", False), ("", False)):
        image[0] = path
        check(f"{'its own' if own else 'not its own'}: {path or 'unreadable'}", ns["own_window"](0) is own)
    port = [8141]  # a test copy (--port) has a helper of its own: its window isn't this helper's
    ns = cut("server.py", ["own_window"], ROOT=r"C:\Ultra-Front-End\App", PORT=8137, process_image=lambda pid: image[0], process_port=lambda pid: port[0])
    image[0] = r"C:\Users\a\Downloads\UltraFrontEnd.exe"
    check("not its own: a test copy's window from another folder", ns["own_window"](0) is False)
    port[0] = 0
    check("its own when Windows won't say what that copy was started with", ns["own_window"](0) is True)
    port[0] = 8141
    for path in (r"C:\Ultra-Front-End\App\UltraFrontEnd.exe", r"C:\py\pythonw.exe"):
        image[0] = path
        check(f"as before, whatever the port: {path}", ns["own_window"](0) is True)
    said = cut("server.py", ["process_port"])["process_port"]
    others = [subprocess.Popen(f'"{sys.executable}" -c "import time; time.sleep(30)" {how}', creationflags=0x08000000) for how in ("--port 8141", '"--port" "8142"')]
    try:
        for _ in range(50):
            if [said(o.pid) for o in others] == [8141, 8142]:
                break
            time.sleep(0.1)
        check("the port a copy was started for is read from Windows", [said(o.pid) for o in others] == [8141, 8142] and said(os.getpid()) == 8137 and said(0) == 0,
              ([said(o.pid) for o in others], said(os.getpid())))
    finally:
        for o in others:
            o.kill()

    def takes_over(installed, **doing):
        up, exe = [True], os.path.join(TMP, "launcher.exe")
        open(exe, "w").close()
        server = types.SimpleNamespace(
            BUILD="2-2", VERSION="1.3.4", DEV_BUILD="", PORT=1, ROOT=r"C:\Ultra-Front-End\App", SYSTEM32=r"C:\none", version_key=lambda v: v, load=lambda *a: {},
            process_image=lambda pid: r"C:\Users\a\Downloads\UltraFrontEnd.exe" if pid == 5 else exe, installed_copy=lambda: installed, read_key=lambda: "")
        answers = {"/api/ping": {"build": "1-1", "version": "1.3.4", "dev": "", "pid": 5, **doing}, "/api/running": {"games": []}, "/api/overlay": {"open": False}}
        ns = cut("frontend.py", ["replace_old_helper"], server=server, TRAY={}, helper_get=answers.get, helper_up=lambda: up[0],
                 sys=types.SimpleNamespace(frozen=True, argv=["x"], executable=exe), helper_open=lambda *a, **k: up.__setitem__(0, False),
                 urllib=types.SimpleNamespace(request=types.SimpleNamespace(Request=lambda *a, **k: None, urlopen=lambda *a, **k: up.__setitem__(0, False))))
        return ns["replace_old_helper"]()
    check("the installed copy takes over from a download's helper of the same version", takes_over(True) is True)
    check("a download leaves another copy's helper alone, as before", takes_over(False) is False)
    check("  with nothing going on there, said or not", takes_over(True, scan={"active": False}, work={"install": None, "art": {"done": 1, "total": 9}}) is True and takes_over(True, work=None) is True)
    check("  not while that helper is scanning the library", takes_over(True, scan={"active": True}, work=None) is False)
    check("  nor while it is installing an emulator", takes_over(True, scan={"active": False}, work={"install": {"name": "x", "progress": 40}}) is False)
    steam = lambda **e: {"install": None, "installs": {"steam:1": {"store": "Steam", "title": "x", **e}}}
    check("  nor while it downloads a Steam game itself", takes_over(True, work=steam(state="downloading", own=True)) is False)
    check("  but one Steam downloads, or one that stopped, doesn't hold it up", takes_over(True, work=steam(state="downloading")) is True and takes_over(True, work=steam(state="error", own=True)) is True)


# ---------------------------------------------------------------- 2. two accounts, one install
@part("Setup on a PC with two Windows accounts (16)")
def _():
    home, local = os.path.join(TMP, "c", "Ultra-Front-End"), os.path.join(TMP, "local")
    app, own_place = os.path.join(home, "App"), os.path.join(local, "Programs", "Ultra Front End")
    exe = os.path.join(TMP, "UltraFrontEnd-Setup.exe")
    with open(exe, "wb") as f:
        f.write(b"MZ new")
    os.makedirs(os.path.dirname(home))
    # what a new folder on C: gives the PC's other accounts
    subprocess.run(["icacls", os.path.dirname(home), "/grant", "*S-1-5-11:(OI)(CI)M", "*S-1-5-32-545:(OI)(CI)RX"], capture_output=True, creationflags=0x08000000)
    theirs, entry = set(), [""]  # the folders another account made; this account's own Settings > Apps entry

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def open_key(root, name, *a):  # (never the real registry)
        if entry[0] and name.endswith("UltraFrontEnd"):
            return Key()
        raise OSError(name)
    nothing = lambda *a, **k: None
    reg = types.SimpleNamespace(HKEY_CURRENT_USER=0, KEY_SET_VALUE=0, KEY_READ=0, REG_SZ=0, REG_DWORD=0, OpenKey=open_key, CreateKey=lambda *a: Key(),
                                QueryValueEx=lambda k, n: (entry[0], 0), SetValueEx=nothing, DeleteValue=nothing, DeleteKey=nothing)
    who = types.SimpleNamespace(**{n: getattr(winuser, n) for n in ("keep_home", "keep_private")} if winuser else {}, someone_elses=lambda p: os.path.exists(p) and p in theirs)
    places = {"winreg": reg, "winuser": who, "HOME": home, "LOCAL": local, "OLD_TARGET": own_place, "NOTE": os.path.join(local, "note.txt"), "BUNDLE": TMP,
              "PROGRAMS": os.path.join(TMP, "menu"), "desktop": lambda: os.path.join(TMP, "desktop"), "shortcut": nothing, "stop_copies": nothing, "version": lambda: "1",
              "clear_keep_on_screen": nothing, "remove_home_app": nothing, "keep_chosen_language": nothing, "threading": None, "subprocess": None}

    def setup(executable=exe, folder=None):
        ns = cut("setup_ui.py", ["Api", "target", "first_start_of_download"], sys=types.SimpleNamespace(frozen=True, executable=executable, argv=["x"]), **places)
        ns["TARGET"] = folder or ns["target"]()
        return ns

    def sddl(folder):
        out = os.path.join(TMP, "acl.txt")
        subprocess.run(["icacls", folder, "/save", out], capture_output=True, creationflags=0x08000000)
        with open(out, encoding="utf-16-le") as f:
            return f.read()

    os.makedirs(home)
    theirs.add(home)  # another account made C:\Ultra-Front-End before anyone installed: it could put an App of its own there later
    check("a folder around it that is another account's: a place of this account's own, and nothing made there", setup()["TARGET"] == own_place and not os.listdir(home), os.listdir(home))
    theirs.clear()
    ns = setup()
    check("the first account: the usual folder", ns["TARGET"] == app)
    ns["Api"]("install")._install(False)
    check("  installed", open(os.path.join(app, "UltraFrontEnd.exe"), "rb").read() == b"MZ new")
    check("  other accounts can't open it (their rights are gone)", ";AU)" not in sddl(app) and ";BU)" not in sddl(app), sddl(app))
    check("  nor rename the folder around it, but still use a ROMs folder beside it",
          "(A;;0x1200af;;;AU)(A;OICIIO;0x1301bf;;;AU)" in sddl(home) and not 0x1200af & 0x10000, sddl(home))  # 0x10000: delete or rename it
    os.makedirs(os.path.join(home, "ROMs"))
    check("  (ROMs is open as before)", "0x1301bf;;;AU)" in sddl(os.path.join(home, "ROMs")), sddl(os.path.join(home, "ROMs")))

    os.makedirs(os.path.join(app, "data"))
    with open(os.path.join(app, "data", "config.json"), "w") as f:
        f.write("{}")
    before = sddl(app)
    entry[0] = app
    ns = setup()
    ns["Api"]("install")._install(False)
    check("the same account again: the same folder, its settings there, nothing else changed", ns["TARGET"] == app and sddl(app) == before and os.path.isfile(os.path.join(app, "data", "config.json")))
    entry[0] = ""
    check("the same account with no entry left: the same folder", setup()["TARGET"] == app)

    theirs.update({app, os.path.join(app, "data")})  # from here on this is the second account
    ns = setup()
    check("a second account gets a place of its own", ns["TARGET"] == own_place, ns["TARGET"])
    with open(os.path.join(app, "UltraFrontEnd.exe"), "wb") as f:
        f.write(b"MZ the first account's")
    ns["Api"]("install")._install(False)
    check("  and the first one's app isn't overwritten", open(os.path.join(app, "UltraFrontEnd.exe"), "rb").read() == b"MZ the first account's")
    shutil.rmtree(own_place, ignore_errors=True)
    check("  its first download offers Setup, though the other account has the app", setup(os.path.join(TMP, "UltraFrontEnd.exe"))["first_start_of_download"]() is True)

    shutil.rmtree(own_place, ignore_errors=True)
    mine, done = os.path.join(TMP, "c", "Games", "data"), '{"profile": {"setupDone": true}}'
    for folder in (os.path.join(app, "data"), mine):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "config.json"), "w") as f:
            f.write(done)
    for folder in (os.path.join(app, "data"), mine):  # what the note of this account names: it used the first one's app before, or a download of its own
        with open(places["NOTE"], "w") as f:
            f.write(folder)
        setup()["Api"]("install")._install(False)
        if folder != mine:
            check("  settings of the first account's that this one used stay where they are", os.path.isfile(os.path.join(folder, "config.json")) and not os.path.exists(os.path.join(own_place, "data")))
    moved = os.path.join(own_place, "data")
    check("  a download's settings of its own come with it", os.path.isfile(os.path.join(moved, "config.json")) and not os.path.exists(mine))
    check("  and are closed to other accounts, wherever they were", ";AU)" not in sddl(moved) and ";BU)" not in sddl(moved), sddl(moved))
    shutil.rmtree(own_place, ignore_errors=True)

    entry[0] = app  # a second account already in the first one's folder (an earlier Setup): it goes on as before
    check("one that shares the folder already keeps it", setup()["TARGET"] == app)
    with open(places["NOTE"], "w") as f:
        f.write(os.path.join(app, "data"))
    save = os.path.join(app, "data", "save-backups", "game", "1.zip")
    os.makedirs(os.path.dirname(save))
    open(save, "w").close()
    api = setup(os.path.join(app, "UltraFrontEnd.exe"), app)["Api"]("uninstall")
    check("  uninstalling there doesn't ask about the first account's game saves", api.info()["saves"] is False)
    api._uninstall(True)
    check("  uninstalling there, settings too, leaves the first account's app and settings", api.removal is None and api.work.kept is True
          and os.path.isfile(save) and os.path.isfile(os.path.join(app, "data", "config.json")) and not api.work.saves, api.removal)
    shutil.rmtree(os.path.join(app, "data", "save-backups"))
    with open(places["NOTE"], "w") as f:
        f.write(os.path.join(app, "data"))
    api = setup(os.path.join(own_place, "UltraFrontEnd.exe"), own_place)["Api"]("uninstall")
    api._uninstall(True)
    check("  uninstalling its own copy takes that one only", api.removal == (own_place, True) and os.path.isfile(os.path.join(app, "data", "config.json")))
    theirs.clear()
    api = setup(os.path.join(app, "UltraFrontEnd.exe"), app)["Api"]("uninstall")
    api._uninstall(True)
    check("the first account's own uninstall still takes the folder", api.removal == (app, True) and api.work.kept is False)


@part("Whose is it: what Windows says (16, 49, 50)")
def _():
    import socket
    windows = os.environ.get("SystemRoot") or r"C:\Windows"
    mine = os.path.join(TMP, "mine")
    os.makedirs(mine)
    check("a folder this account made isn't someone else's", not winuser.someone_elses(mine))
    check("nor is one of Windows' own, or one that isn't there", not winuser.someone_elses(windows) and not winuser.someone_elses(os.path.join(TMP, "none")))
    check("an account gone since Windows was reinstalled is nobody's", not winuser.is_person("S-1-5-21-1-2-3-1001") and not winuser.is_person(winuser.ADMINS))
    check("this account is a person", winuser.is_person(winuser.process_account(os.getpid())))
    check("this program is this account's; Windows' own programs aren't", winuser.same_account(os.getpid()) and not winuser.same_account(4) and not winuser.same_account(0))
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port)) as c:
            check("who listens on a port, and who is connected to it", winuser.tcp_pid(port) == os.getpid() == winuser.tcp_pid(c.getsockname()[1], port))
    check("nobody on a port that's free again", winuser.tcp_pid(port) == 0)


# ---------------------------------------------------------------- 3. the helper's key
ALL_KEY = ["Handler", "KEY", "KEY_FILE", "KEY_COOKIE", "KEY_TEXT", "PAGE_PASSES", "make_key", "read_key", "page_pass", "secrets_equal", "NO_KEY", "LOCKED_GET", "LOCKED_POST",
           "USER_APP_DIR"]
MINE = [True]  # whether the program asking is this account's


class Helper:
    """The app's own request handler and main() on a free port, everything behind them doing nothing."""
    def __init__(self, **more):
        app = os.path.join(TMP, "app")
        os.makedirs(app, exist_ok=True)
        for name in ("index.html", "overlay.html"):
            with open(os.path.join(app, name), "w") as f:
                f.write("<html>page</html>")
        import socket
        with socket.create_server(("127.0.0.1", 0)) as s:
            self.port = s.getsockname()[1]
        self.done, self.notices, self.broker = [], [], {"token": "t0", "seen": 0, "out": {}, "done": {}}
        who = types.SimpleNamespace(tcp_pid=winuser.tcp_pid if winuser else None, same_account=lambda pid: pid == os.getpid() and MINE[0])
        self.ns = cut("server.py", ALL_KEY + ["main"], alone=True, PORT=self.port, APP=app, winuser=who, UI_LANG=["en"], LAST_PING=[0], STATE={"scanned": 5}, BUILD="source", BROKER=self.broker, BROKER_COND=threading.Condition(),
                      VERSION="1.3.4", DEV_BUILD="", ROOT="x", PROFILE={"id": ""}, UPDATE={}, print=lambda *a: None, scan_progress=lambda: {"active": False}, work_view=lambda: {"install": "a name"},
                      low_battery_take=lambda: self.notices.append(1) or {"text": "low"}, wu_restart_take=lambda: False, spawn_next=lambda: {},
                      spawn_done=lambda *a: self.done.append(a), profile_locked=lambda: False, sys=types.SimpleNamespace(argv=["x"], exc_info=sys.exc_info),
                      threading=types.SimpleNamespace(Thread=lambda **k: types.SimpleNamespace(start=lambda: None)), **more)
        self.start()

    def start(self):
        threading.Thread(target=self.ns["main"], daemon=True).start()
        for _ in range(100):
            try:
                return self.get("/api/ping")
            except OSError:
                time.sleep(0.05)

    def get(self, path, body=None, **headers):
        """(status, body, headers); body: a POST."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            headers = {k.replace("_", "-"): v for k, v in headers.items()}
            if body is not None:
                headers.update({"X-Frontend": "1", "Content-Type": "application/json"})
            c.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), headers)
            r = c.getresponse()
            return r.status, r.read(), r.headers
        finally:
            c.close()


@part("The helper asks for its key (49)")
def _():
    h = Helper()
    job = {"id": 1, "pid": 7}
    check("no key: nothing of the app is given", h.get("/api/scan")[0] == 403 and h.get("/api/spawn/next")[0] == 403)
    check("  and nothing is done", h.get("/api/spawn/done", job)[0] == 403 and not h.done)
    status, said, _ = h.get("/api/ping?notice=1")
    said = json.loads(said)
    check("  only whether it's there, without what it's doing", status == 200 and said["version"] == "1.3.4" and said["work"] is None and said["notice"] is None and not h.notices, said)
    check("the install helper's own way in stays, with its own token", h.get("/api/broker/done", {"token": "t0", "job": 3, "exit": 0})[0] == 200 and h.broker["done"] == {3: 0}
          and b"Not the install helper" in h.get("/api/broker/done", {"token": "no", "job": 4})[1])
    key = h.ns["read_key"]()
    check("with the key it answers", h.get("/api/scan", X_UFE_Key=key)[0] == 200 and h.get("/api/spawn/done", job, X_UFE_Key=key)[0] == 200 and h.done == [(1, 7, "")], h.done)
    check("a wrong one, an empty one or a strange one isn't it", [h.get("/api/scan", X_UFE_Key=k)[0] for k in ("x" * 43, "", "\xe9" * 43, key + "x")] == [403] * 4)
    check("the key still isn't enough for another website's page", h.get("/api/scan", X_UFE_Key=key, Sec_Fetch_Site="cross-site")[0] == 403)

    MINE[0] = False  # a program of another account
    page = h.get("/")
    check("another account's browser gets no key with the page", page[0] == 200 and not page[2]["Set-Cookie"] and b"page" in page[1])
    made = json.loads(h.get("/api/page-pass", X_UFE_Key=key)[1])["pass"]
    page = h.get(f"/overlay.html?warm&k={made}")
    cookie = (page[2]["Set-Cookie"] or "").split(";")[0]
    check("a window of the app gets it with its page", cookie.endswith(key) and "HttpOnly; SameSite=Strict" in page[2]["Set-Cookie"] and key not in made)
    check("  and its page is let in", h.get("/api/scan", Cookie="other=1; " + cookie)[0] == 200 and json.loads(h.get("/api/ping", Cookie=cookie)[1])["in"] is True)
    check("  its address doesn't work a second time", not h.get(f"/overlay.html?warm&k={made}")[2]["Set-Cookie"] and not h.get(f"/?k={made}")[2]["Set-Cookie"])
    made = json.loads(h.get("/api/page-pass", X_UFE_Key=key)[1])["pass"]
    h.ns["PAGE_PASSES"][made] -= 601
    check("  nor one that was never used, ten minutes on", not h.get(f"/?k={made}")[2]["Set-Cookie"])
    check("  nor a made-up one", not h.get("/?k=" + "a" * 32)[2]["Set-Cookie"] and not h.get("/?k=")[2]["Set-Cookie"])
    MINE[0] = True
    page = h.get("/", If_Modified_Since="Fri, 01 Jan 2100 00:00:00 GMT")
    check("the address typed in this account's own browser, or a window from before an update: let in", page[0] == 200 and key in (page[2]["Set-Cookie"] or ""))
    check("  not when another website opens it", not h.get("/", Sec_Fetch_Site="cross-site")[2]["Set-Cookie"])

    # the app's own programs
    front = cut("frontend.py", ["helper_open", "helper_get", "helper_up", "page_url"], server=types.SimpleNamespace(read_key=h.ns["read_key"], PORT=h.port), URL=f"http://127.0.0.1:{h.port}")
    check("the window, the menu and the card on screen get in", front["helper_get"]("/api/scan") == {"active": False, "scanned": 5} and front["helper_up"]())
    front["helper_open"]("/api/spawn/done", {"id": 2, "pid": 8, "error": ""}, 5)
    check("  and hand things over", h.done[-1] == (2, 8, ""))
    address = front["page_url"]("/overlay.html?warm").split(str(h.port), 1)[1]
    check("  a window's address has a pass, never the key", address.startswith("/overlay.html?warm&k=") and key not in address and h.get(address)[2]["Set-Cookie"], address)

    h.ns["make_key"]()  # the helper started again
    check("each start has another key, and the last one's is worth nothing", h.ns["read_key"]() != key and h.get("/api/scan", X_UFE_Key=key)[0] == 403)
    kept = h.ns["read_key"]()
    for damaged in ("line one\nline two", "\u2603" * 30, ""):
        with open(h.ns["KEY_FILE"], "w", encoding="utf-8") as f:
            f.write(damaged)
        check(f"  a damaged key file ({len(damaged)} letters) reads as no key, and a request still goes out", h.ns["read_key"]() == "" and front["helper_get"]("/api/ping") is not None)
    with open(h.ns["KEY_FILE"], "w", encoding="utf-8") as f:
        f.write(kept)
    check("  the programs read the new one", front["helper_get"]("/api/scan") is not None)
    check("  a page that was open is told, and gets in again when it reloads", json.loads(h.get("/api/ping", Cookie=cookie)[1])["in"] is False and h.get("/", Cookie=cookie)[2]["Set-Cookie"])
    check("an older version's menu and card, left over from before an update, go", [json.loads(h.get(p)[1]) for p in ("/api/overlay/wake?want=open", "/api/addon-hud")] == [{"quit": True}] * 2)

    h.ns["KEY_FILE"] = os.path.join(TMP, "none", "x.key")  # nowhere to keep it
    h.ns["make_key"]()
    check("a key that can't be kept: this account's programs still get in", h.get("/api/scan")[0] == 200)
    MINE[0] = False
    check("  and another account's still don't", h.get("/api/scan")[0] == 403)
    MINE[0] = True


@part("A new window with the helper of an older version, before an update takes over (49)")
def _():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Old(BaseHTTPRequestHandler):  # it knows nothing of a key
        log_message = lambda *a: None

        def do_GET(self):
            self.send_response(200 if self.path in ("/api/ping", "/api/running") else 404)
            self.end_headers()
            self.wfile.write(b'{"games": []}')
    with ThreadingHTTPServer(("127.0.0.1", 0), Old) as s:
        threading.Thread(target=s.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{s.server_port}"
        for kept in ("", "a" * 43):  # no key on this PC yet, or one left by another start
            front = cut("frontend.py", ["helper_get", "page_url"], server=types.SimpleNamespace(read_key=lambda: kept), URL=url)
            check(f"it answers, and the page opens at its plain address ({'an old' if kept else 'no'} key)", front["helper_get"]("/api/running") == {"games": []} and front["page_url"]() == url + "/")
        s.shutdown()


# ---------------------------------------------------------------- 4. who answers on the port
@part("Only this account's own helper is used (50)")
def _():
    class Left(BaseException):
        pass

    def leave(*a):
        raise Left
    whose = [os.getpid()]  # the program on the port
    who = types.SimpleNamespace(tcp_pid=lambda port: whose[0], same_account=winuser.same_account if winuser else None)

    ran, told, asks = [], [], []
    job = {"id": 1, "cmd": ["x.exe"], "cwd": "."}

    def answer():
        asks.append(1)
        if len(asks) > 2:
            raise Left
        return types.SimpleNamespace(__enter__=0)

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(job).encode()

    def ask(path, body=None, timeout=2):
        path = getattr(path, "full_url", path)
        if path.endswith("/api/spawn/next"):
            answer()
            return Reply()
        told.append(path)
    server = types.SimpleNamespace(PORT=1, local_spawn=lambda *a: ran.append(a) or types.SimpleNamespace(pid=9))
    waits = []
    ns = cut("frontend.py", ["spawn_games", "helper_is_mine"], server=server, winuser=who, port_owner=lambda p: 0, URL="", helper_open=ask, time=types.SimpleNamespace(sleep=waits.append),
             urllib=types.SimpleNamespace(request=types.SimpleNamespace(urlopen=ask, Request=lambda url, **k: types.SimpleNamespace(full_url=url))))

    def games(pid):
        whose[0] = pid
        ran.clear(), told.clear(), asks.clear()
        try:
            ns["spawn_games"]()
        except Left:
            pass
        return len(ran), len(told)
    check("a game this account's helper hands over is started", games(os.getpid()) == (2, 2), (ran, told))
    check("a command from another account's program isn't", games(4) == (0, 0), (ran, told))
    check("  and that program isn't asked again at once", waits[-2:] == [2, 2], waits)
    check("nor one from nobody Windows can name", games(0) == (0, 0), (ran, told))

    def start(pid, *argv, up=True, leaving=False):
        """What main() does with this program on the port. leaving: it answers once more, then it's gone."""
        whose[0], did = pid, []
        here, asked = [up], []

        def is_up():
            asked.append(1)
            return True if leaving and len(asked) == 1 else here[0]

        def start_helper():
            here[0] = True
            if leaving:
                whose[0] = os.getpid()
            did.append("helper")
            return True
        note = lambda name, value=None: lambda *a, **k: did.append(name) or value
        server = types.SimpleNamespace(PORT=1, DATA=TMP, main=lambda: None, note_start=note("note"), other_account_box=note("told"))

        def window(*a, **k):
            did.append("window")
            raise Left
        ns = cut("frontend.py", ["main", "helper_is_mine", "helper_is_theirs", "other_account"], alone=True, server=server, winuser=who, port_owner=lambda p: 0, URL="", window_log=lambda *a: None, already_open=lambda: False,
                 TRAY={"icon": None}, helper_up=is_up, replace_old_helper=note("replace", False), start_helper=start_helper, time=types.SimpleNamespace(sleep=lambda s: None, time=time.time),
                 sys=types.SimpleNamespace(argv=["x", *argv], frozen=True), webview_args=lambda: None, page_url=lambda: "", logging=__import__("logging"), WindowLogHandler=lambda level: __import__("logging").NullHandler(),
                 threading=types.SimpleNamespace(Thread=lambda target=None, **k: types.SimpleNamespace(start=note("thread"))), webview=types.SimpleNamespace(create_window=window),
                 os=types.SimpleNamespace(getppid=lambda: 0, getpid=os.getpid, path=os.path, _exit=leave))
        try:
            ns["main"]()
        except Left:
            pass
        return did
    check("this account's helper: the window opens on it, as before", start(os.getpid()) == ["replace", "thread", "window"], start(os.getpid()))
    check("no helper yet: it's started, and the window opens", start(os.getpid(), up=False) == ["helper", "thread", "window"])
    check("another account's: the person is told, no window opens and nothing listens for commands", start(4) == ["told"], start(4))
    check("  the same when it took the port meanwhile", start(4, up=False) == ["helper", "told"], start(4, up=False))
    check("  at sign-in it only leaves", start(4, "--background") == [], start(4, "--background"))
    check("at sign-in with this account's helper there: left to it, as before", start(os.getpid(), "--background") == ["replace"])
    # Exit in the tray and the app opened again at once: the old helper answers once more, then nobody has the port
    check("a helper that's just leaving isn't taken for another account's: the app opens", start(0, up=False, leaving=True) == ["helper", "thread", "window"], start(0, up=False, leaving=True))
    check("  nor at sign-in: this copy's own helper starts", start(0, "--background", up=False, leaving=True)[:1] == ["thread"], start(0, "--background", up=False, leaving=True))


shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(FAILED)} failed" if FAILED else "\nAll passed")
sys.exit(bool(FAILED))
