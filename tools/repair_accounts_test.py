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
sys.path.insert(0, ROOT)  # (winuser.py)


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


shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(FAILED)} failed" if FAILED else "\nAll passed")
sys.exit(bool(FAILED))
