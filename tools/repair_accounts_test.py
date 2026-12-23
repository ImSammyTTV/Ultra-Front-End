"""Proves the repairs around other Windows accounts and other programs on the same PC, on functions cut out of the app's files.

    python tools/repair_accounts_test.py [FOLDER]   the files of this project, or of another folder (older ones fail)

Nothing of the app is started, no window opens, no setting changes: each part runs in a temp folder, with a small server of its
own on a free port of this PC where one is needed. Windows only, no network, under a minute.
"""
import ast
import builtins
import os
import shutil
import subprocess
import sys
import tempfile
import types

ROOT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="ufe-accounts-")
FAILED = []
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


def cut(file, want, **stubs):
    """The functions named, with whatever of their file they lean on, and `stubs` in place of the rest."""
    names = FILES.setdefault(file, names_of(file))
    ns = {"__name__": "cut", "__file__": os.path.join(ROOT, file), "MAC": False, "T": lambda s, **k: s.format(**k) if k else s, "log_error": lambda: None, **stubs}
    nodes, todo = {}, list(want)
    while todo:
        name = todo.pop()
        if name in ns or name not in names or id(names[name]) in nodes:
            continue
        nodes[id(names[name])] = names[name]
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
                      (r"C:\Users\a\Downloads\UltraFrontEnd-Setup.exe", False), ("", False)):
        image[0] = path
        check(f"{'its own' if own else 'not its own'}: {path or 'unreadable'}", ns["own_window"](0) is own)

    def takes_over(installed):
        up, exe = [True], os.path.join(TMP, "launcher.exe")
        open(exe, "w").close()
        server = types.SimpleNamespace(
            BUILD="2-2", VERSION="1.3.4", DEV_BUILD="", PORT=1, ROOT=r"C:\Ultra-Front-End\App", SYSTEM32=r"C:\none", version_key=lambda v: v, load=lambda *a: {},
            process_image=lambda pid: r"C:\Users\a\Downloads\UltraFrontEnd.exe" if pid == 5 else exe, installed_copy=lambda: installed, read_key=lambda: "")
        answers = {"/api/ping": {"build": "1-1", "version": "1.3.4", "dev": "", "pid": 5}, "/api/running": {"games": []}, "/api/overlay": {"open": False}}
        ns = cut("frontend.py", ["replace_old_helper"], server=server, TRAY={}, helper_get=answers.get, helper_up=lambda: up[0],
                 sys=types.SimpleNamespace(frozen=True, argv=["x"], executable=exe), helper_open=lambda *a, **k: up.__setitem__(0, False),
                 urllib=types.SimpleNamespace(request=types.SimpleNamespace(Request=lambda *a, **k: None, urlopen=lambda *a, **k: up.__setitem__(0, False))))
        return ns["replace_old_helper"]()
    check("the installed copy takes over from a download's helper of the same version", takes_over(True) is True)
    check("a download leaves another copy's helper alone, as before", takes_over(False) is False)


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

    entry[0] = app  # a second account already in the first one's folder (an earlier Setup): it goes on as before
    check("one that shares the folder already keeps it", setup()["TARGET"] == app)
    with open(places["NOTE"], "w") as f:
        f.write(os.path.join(app, "data"))
    api = setup(os.path.join(app, "UltraFrontEnd.exe"), app)["Api"]("uninstall")
    api._uninstall(True)
    check("  uninstalling there, settings too, leaves the first account's app and settings", api.removal is None and api.work.kept is True, api.removal)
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


shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(FAILED)} failed" if FAILED else "\nAll passed")
sys.exit(bool(FAILED))
