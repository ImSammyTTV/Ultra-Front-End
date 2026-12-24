"""Proves two repairs: PlayStation and Switch pads in the in-game menu, and saves that profiles share.

    python tools/repair_players_test.py [FOLDER]   the app in this project, or in another folder (an older one fails)

Functions are cut out of server.py, browser.py and app.js. Windows, the pads and the clock are stand-ins: no window, no key or
mouse press, no real controller, no network, a few seconds. The page's part needs Node; without it that part is skipped.
"""
import ast
import builtins
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import types

ROOT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="ufe-players-")
FAILED = []
NOTHING = lambda *a, **k: None


def index(path):
    """Every top-level name of a file -> the statement that makes it."""
    found = {}
    with open(path, encoding="utf-8") as f:
        for node in ast.parse(f.read()).body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                found[node.name] = node
            elif isinstance(node, ast.Assign):
                for x in [x for target in node.targets for x in ast.walk(target)]:
                    if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
                        found.setdefault(x.id, node)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    found[(a.asname or a.name).split(".")[0]] = node
    return found


FILES = {name: index(os.path.join(ROOT, name)) for name in ("server.py", "browser.py")}


def cut(file, want, **stubs):
    """The functions named, with whatever of the file they lean on, and `stubs` in place of the rest."""
    names, ns = FILES[file], {"__name__": "cut", "__file__": file, "DATA": TMP, "MAC": False, "T": lambda s, **k: s.format(**k) if k else s, "log_error": NOTHING, **stubs}
    nodes, todo = {}, list(want)
    while todo:
        name = todo.pop()
        if name in ns or name not in names or id(names[name]) in nodes:
            continue
        nodes[id(names[name])] = names[name]
        todo += [x.id for x in ast.walk(names[name]) if isinstance(x, ast.Name) and not hasattr(builtins, x.id)]
    for node in sorted(nodes.values(), key=lambda n: n.lineno):
        exec(compile(ast.Module(body=[node], type_ignores=[]), file, "exec"), ns)
    ns.update(stubs)
    return ns


def check(what, ok, note=""):
    print(("  ok    " if ok else "  FAIL  ") + what + (f"  ({note})" if note and not ok else ""))
    if not ok:
        FAILED.append(what)


def part(fn):
    print(f"\n{fn.__doc__}")
    try:
        fn()
    except Exception as e:  # (an older server.py may not get to the end of it)
        check("ran to the end", False, f"{type(e).__name__}: {e}")


# ---------------------------------------------------------------- stand-ins
class Done(Exception):
    pass


class Clock:
    """The time module for a loop that never ends: each sleep moves the clock and runs the next step; Done after the last."""

    def __init__(self, steps):
        self.now, self.steps = 1000.0, iter(steps)

    def time(self):
        return self.now

    perf_counter = monotonic = time

    def sleep(self, seconds):
        self.now += max(seconds, 0.016)
        step = next(self.steps, None)
        if step is None:
            raise Done
        step()


class Dll:
    """A Windows library whose every function does nothing, but for the ones given."""

    def __init__(self, **functions):
        self.__dict__.update(functions)

    def __getattr__(self, name):
        def call(*a):
            return 0
        self.__dict__[name] = call
        return call


class Windows:
    """ctypes with stand-in libraries while the test runs. XINPUT: slot -> bytes of its pad."""

    def __init__(self, **dlls):
        self.dlls = dlls

    def __enter__(self):
        self.was = ctypes.WinDLL, ctypes.windll
        ctypes.windll = Dll(**{**{k: Dll() for k in ("user32", "kernel32", "setupapi", "hid")}, **self.dlls})
        ctypes.WinDLL = lambda name, *a, **k: Xinput() if name.startswith("xinput") else ctypes.windll

    def __exit__(self, *a):
        ctypes.WinDLL, ctypes.windll = self.was


XINPUT = {}


class Xinput:
    def XInputGetState(self, slot, ref):
        if slot not in XINPUT:
            return 1167
        target = getattr(ref, "_obj", ref)
        ctypes.memmove(ctypes.byref(target), b"\0\0\0\0" + XINPUT[slot], 16)
        return 0

    def __getitem__(self, ordinal):
        return self.XInputGetState


def xpad(buttons=0, lx=0, ly=0):
    return bytes([buttons & 255, buttons >> 8, 0, 0]) + b"".join(v.to_bytes(2, "little", signed=True) for v in (lx, ly, 0, 0))


A, B, X, Y, VIEW, START, LB, RB, UP, DOWN = 0x1000, 0x2000, 0x4000, 0x8000, 0x20, 0x10, 0x100, 0x200, 0x1, 0x2
PAD = r"\\?\hid#vid_054c&pid_0ce6&mi_03#8&1&0&0000#{4d1e55b2-f16f-11cf-88cb-001111000030}"


def other(buttons=0, lx=0, ly=0):
    return (buttons, 0, 0, lx, ly, 0, 0)


def watch(steps, front=False, overlay=False, session=True):
    """watch_controller through `steps`, each a dict of what changes. Returns what it did."""
    did, now, others = types.SimpleNamespace(toggles=0, captures=[], emits=[]), {"overlay": overlay}, {}
    XINPUT.clear()

    def toggle():
        did.toggles += 1
        now["overlay"] = not now["overlay"]

    def step(s):
        def run():
            others.clear()
            XINPUT.clear()
            if s.get("pad") is not None:
                others[PAD] = s["pad"]
            if s.get("x") is not None:
                XINPUT[0] = s["x"]
        return run
    clock = Clock([step(s) for s in steps])
    title = "Ultra Front End" if front else "A game"
    user32 = Dll(GetWindowTextLengthW=lambda h: len(title), GetWindowTextW=lambda h, buf, n: setattr(buf, "value", title))
    ns = cut("server.py", ["watch_controller", "pad_emit"], OTHER_PADS=others, time=clock, toggle_overlay=toggle, overlay_open=lambda: now["overlay"],
             frontend_in_front=lambda: front, open_session=lambda: {"game": "g"} if session else None, session_end=NOTHING, config=lambda: {"guideOpens": True}, RUN_NOW={"g": 1}, RUNNING={},
             REPLAY={"proc": None}, take_capture=lambda kind: did.captures.append(kind), replay_save=NOTHING, game_tree=lambda pid: set(),
             threading=types.SimpleNamespace(Condition=threading.Condition, Thread=lambda target, args=(), daemon=None: types.SimpleNamespace(start=lambda: target(*args))))
    with Windows(user32=user32):
        try:
            ns["watch_controller"]()
        except Done:
            pass
    did.emits = [(a, o) for _, a, o in ns["PAD"]["events"]]
    did.pads = ns["PAD"]["pads"]
    return did


@part
def reports():
    """A PlayStation or Switch pad's report is read as the right buttons"""
    state, names = cut("server.py", ["other_pad_state"])["other_pad_state"], cut("server.py", ["OTHER_PAD_ID"])["OTHER_PAD_ID"]

    def at(size, **bytes_):
        r = bytearray(size)
        for k, v in bytes_.items():
            r[int(k[1:])] = v
        return bytes(r)
    mid = {"_1": 128, "_2": 128, "_3": 128, "_4": 128}
    rest = lambda s: all(abs(v) < 300 for v in s[3:])
    s = state("0ce6", at(16, _0=1, **mid, _8=0x28, _9=0x30), 64)
    check("DualSense by cable: cross, Create and Options, sticks at rest", s and s[0] == A | VIEW | START and rest(s), s)
    s = state("0ce6", at(16, _0=1, **mid, _5=0x40 | 4, _6=2, _8=200), 78)
    check("DualSense's short Bluetooth report: circle, down, R1 and L2", s and s[:3] == (B | DOWN | RB, 200, 0), s)
    s = state("0df2", at(16, _0=0x31, _1=0x10, _2=128, _3=0, _4=128, _5=255, _9=0x18, _10=1), 78)
    check("DualSense's full Bluetooth report: square and L1, left stick up, right stick down", s and s[0] == X | LB and s[4] > 32000 and s[6] < -32000, s)
    s = state("05c4", at(16, _0=1, **mid, _5=0x88, _6=0x20), 64)
    check("DualShock 4 by cable: triangle and Options", s and s[0] == Y | START, s)
    s = state("09cc", at(16, _0=1, **mid, _5=0, _6=0x10), 547)
    check("DualShock 4's short Bluetooth report: up and Share", s and s[0] == UP | VIEW, s)
    s = state("09cc", at(16, _0=0x11, _1=0xC0, _3=0, _4=128, _5=128, _6=128, _7=0x28), 547)
    check("DualShock 4's full Bluetooth report: cross, left stick left", s and s[0] == A and s[3] < -32000, s)
    s = state("2009", at(16, _0=0x30, _3=4, _4=3, _5=2, _7=8, _8=0x80, _10=8, _11=0x80), 64)
    check("Switch Pro's full report: the bottom button is A, minus and plus, up, sticks at rest", s and s[0] == A | VIEW | START | UP and rest(s), s)
    s = state("2009", at(16, _0=0x3F, _1=2, _2=2, _3=8, _5=0x80, _7=0, _9=0x80, _11=0x80), 64)
    check("Switch Pro's short report: the right button is B, plus, left stick up", s and s[0] == B | START and s[4] > 32000 and abs(s[3]) < 300, s)
    check("the PlayStation button is left to Steam and the game", state("0ce6", at(16, _0=1, **mid, _8=8, _10=1), 64)[0] == 0)
    check("reports that aren't about buttons are passed over", state("0ce6", at(16, _0=2), 64) is None and state("2009", at(16, _0=0x81), 64) is None and state("09cc", at(16, _0=0x11), 547) is None)
    check("found by cable and over Bluetooth", names.search(PAD) and names.search("hid#{00001124-0000-1000-8000-00805f9b34fb}_vid&0002054c_pid&09cc#8&1") and names.search("hid#{00001124}_vid&0002057e_pid&2009#9"))
    check("other devices aren't touched", not any(names.search(p) for p in ("hid#vid_045e&pid_02ff&ig_00#", "hid#vid_054c&pid_0ba0#", "hid#vid_057e&pid_2006#", "hid#vid_046d&pid_c52b#")))


@part
def reading():
    """A pad's reader keeps its latest report, and forgets the pad when it goes"""
    others, active, seen = {}, {PAD}, []
    reports_ = [bytes([1, 128, 128, 128, 128, 0, 0, 0, 0x28, 0]) + bytes(54), bytes([2]) + bytes(63)]
    opened = []

    def read_file(h, buf, size, got, _):
        seen.append(dict(others))
        if not reports_:
            return 0  # unplugged
        r = reports_.pop(0)
        ctypes.memmove(buf, r, len(r))
        got._obj.value = len(r)
        return size >= 547  # (Windows refuses a buffer shorter than the pad's longest report)
    ns = cut("server.py", ["other_pad_reader"], OTHER_PADS=others)
    with Windows(kernel32=Dll(CreateFileW=lambda *a: opened.append(a) or 5, ReadFile=read_file)):
        ns["other_pad_reader"](PAD, active)
    check("its cross button is read, and stays until the next report about buttons", len(seen) == 3 and seen[1].get(PAD, (0,))[0] == A and seen[2] == seen[1], seen)
    check("opened for reading only, and shared", opened and opened[0][1:3] == (0x80000000, 3), opened)
    check("gone when it's unplugged", not others and not active)
    # The helper was busy for a moment and two reports waited: cross down, then let go. Windows hands over as many as the
    # buffer has room for, the oldest first.
    cable = lambda face: bytes([1, 128, 128, 128, 128, 0, 0, 0, face, 0]) + bytes(54)
    for waiting, what in (([cable(0x28), cable(8)], "two reports that waited are read one after the other: a button let go is let go"),
                          ([cable(8), cable(8)], "and a pad at rest is never read as pressing up")):
        others, active, seen, sizes = {}, {PAD}, [], []

        def read_file(h, buf, size, got, _):
            seen.append(others.get(PAD, (0,))[0])
            sizes.append(size)
            n = min(len(waiting), size // 64)
            if not n:
                return 0
            data = b"".join(waiting.pop(0) for _ in range(n))
            ctypes.memmove(buf, data, len(data))
            got._obj.value = len(data)
            return 1
        hid = Dll(HidD_GetPreparsedData=lambda h, ref: setattr(ref._obj, "value", 7) or 1, HidP_GetCaps=lambda parsed, caps: caps.__setitem__(2, 64))
        ns = cut("server.py", ["other_pad_reader"], OTHER_PADS=others)
        with Windows(kernel32=Dll(CreateFileW=lambda *a: 5, ReadFile=read_file), hid=hid):
            ns["other_pad_reader"](PAD, active)
        check(what, seen[1:] == ([A, 0] if "let go" in what else [0, 0]), (seen, sizes))


@part
def menu():
    """Create + Options and the menu's own buttons, on a pad Windows doesn't show as an Xbox one"""
    idle, chord = {"pad": other()}, {"pad": other(VIEW | START)}
    did = watch([idle, chord, chord, idle])
    check("in a game, Create + Options opens the in-game menu, once", did.toggles == 1, did.toggles)
    did = watch([idle, {"pad": other(DOWN)}, idle, {"pad": other(A)}, idle, {"pad": other(B)}, idle], front=True, overlay=True)
    check("down, cross and circle reach the menu", did.emits == [("down", True), ("ok", True), ("back", True)], did.emits)
    did = watch([idle, {"pad": other(0, 0, 30000)}, idle], front=True, overlay=True)
    check("so does the left stick", did.emits == [("up", True)], did.emits)
    did = watch([idle, {"pad": other(VIEW)}, {"pad": other(VIEW | RB)}, idle])
    check("Create + R1 takes a screenshot", did.captures == ["screenshot"], did.captures)
    did = watch([idle, {"pad": other(DOWN)}, idle, {"pad": other(A)}, idle, {"pad": other(VIEW)}, idle] + [chord] * 260 + [idle], front=True)
    check("on the app's own screens the page reads the pad: the helper adds nothing", not did.emits and not did.toggles, (did.emits, did.toggles))
    did = watch([idle, {"pad": other(A)}, idle])
    check("in a game its buttons are the game's", not did.emits, did.emits)
    check("it isn't counted as an Xbox pad", did.pads == 0)
    # through Steam the same pad arrives a moment later as an Xbox one, and a Switch pad's A and B can be the other way round
    did = watch([idle, {"pad": other(A), "x": xpad()}, {"pad": other(A), "x": xpad(B)}, {"pad": other(), "x": xpad(B)}, {"pad": other(), "x": xpad()}], front=True, overlay=True)
    check("a pad that Steam also shows as an Xbox one presses once", did.emits == [("ok", True)], did.emits)
    did = watch([{"pad": other(), "x": xpad()}, {"pad": other(VIEW | START), "x": xpad()}, {"pad": other(VIEW | START), "x": xpad(VIEW | START)}, {"pad": other(), "x": xpad()}])
    check("and opens the menu once", did.toggles == 1, did.toggles)
    both = lambda b=0: {"pad": other(), "x": xpad(b)}
    did = watch([both(), both(DOWN), both(), both(A), both()], front=True, overlay=True)
    check("with one lying unused, an Xbox pad still works the menu", did.emits == [("down", True), ("ok", True)], did.emits)
    did = watch([idle, {"pad": other(DOWN)}] + [{}] * 60, front=True, overlay=True)
    check("switched off with a direction held, it stops moving the menu", did.emits == [("down", True)], did.emits)


@part
def xbox():
    """Xbox pads work as they did"""
    idle, press = {"x": xpad()}, lambda b, **k: {"x": xpad(b, **k)}
    did = watch([idle, press(VIEW | START), idle])
    check("View + Start opens the in-game menu", did.toggles == 1, did.toggles)
    did = watch([idle, press(A), idle, press(DOWN), idle, press(VIEW), idle], front=True)
    check("A, down and View work the app's own screens", did.emits == [("ok", False), ("down", False), ("system", False)], did.emits)
    did = watch([idle] + [press(VIEW | START)] * 260 + [idle], front=True)
    check("View + Start held puts the buttons back, once", did.emits == [("padReset", False)], did.emits)
    did = watch([idle] + [press(0, ly=-30000)] * 40 + [idle], front=True, overlay=True)
    check("a held stick repeats", 2 <= len(did.emits) <= 5 and set(did.emits) == {("down", True)}, did.emits)
    check("it is counted", did.pads == 1)


@part
def pointer():
    """The pointer in the browser and launchers, on such a pad"""
    def run(steps, on=True):
        sent, others, clock = [], {}, Clock([])
        server = types.SimpleNamespace(PAD_RAW=[b"", 0.0], OTHER_PADS=others, OWN_KEYS=1, other_pad_busy=cut("server.py", ["other_pad_busy"]).get("other_pad_busy"))
        moved, left = [], iter(steps)

        class Closed:
            def wait(self, seconds):
                clock.now += 0.01
                if seconds > 0.05:
                    return False
                s = next(left, None)
                if s is None:
                    return True
                others.clear()
                XINPUT.clear()
                if s.get("pad"):
                    others[PAD] = s["pad"]
                if s.get("x"):
                    XINPUT[0] = s["x"]
                return False
        user32 = Dll(GetSystemMetrics=lambda n: 1080, SetCursorPos=lambda x, y: moved.append((x, y)))
        with Windows(user32=user32):
            ns = cut("browser.py", ["controller"], server=server, time=clock, send=lambda *a: sent.append(a), mouse=lambda flags, data=0: ("mouse", flags), tap=lambda vk: sent.append(("key", vk)))
            ns["controller"](Closed(), lambda: on, NOTHING, lambda b: sent.append(("press", b)))
        return sent, moved
    sent, moved = run([{"pad": other()}, {"pad": other(A)}, {"pad": other()}, {"pad": other(B)}, {"pad": other()}])
    check("cross clicks and circle goes back", sent == [(("mouse", 2),), (("mouse", 4),), ("press", B)], sent)
    sent, moved = run([{"pad": other()}] + [{"pad": other(0, 32767)}] * 5)
    check("the left stick moves the pointer", moved and all(x > 0 for x, _ in moved), moved)
    sent, moved = run([{"pad": other(), "x": xpad()}, {"pad": other(A), "x": xpad()}, {"pad": other(A), "x": xpad(B)}, {"pad": other(), "x": xpad(B)}, {"pad": other(), "x": xpad()}])
    check("Steam's copy of it as an Xbox pad presses nothing more", sent == [(("mouse", 2),), (("mouse", 4),)], sent)
    sent, moved = run([{"x": xpad()}, {"x": xpad(A)}, {"x": xpad()}, {"x": xpad(B)}, {"x": xpad()}])
    check("an Xbox pad works as it did", sent == [(("mouse", 2),), (("mouse", 4),), ("press", B)], sent)
    for on in (True, False):
        ns = cut("server.py", ["pad_in_use"], OTHER_PADS={PAD: other(A)}, PAD_MOUSE={"active": on}, PAD_RAW=[b"", 0.0], KEY_GUARD={"xinput": Xinput()})
        XINPUT.clear()
        check("Steam's keys for it are kept out while it is the pointer" if on else "keys another program makes from it still reach a game", ns["pad_in_use"]() == on)


# ---------------------------------------------------------------- saves that profiles share
@part
def shared():
    """The helper says so before a game starts, once for each profile and emulator"""
    pid = "0a1b2c3d"
    folder = os.path.join(TMP, "profiles", pid)
    os.makedirs(folder)
    with open(os.path.join(folder, "profile.json"), "w") as f:
        json.dump({"name": "Two", "avatar": "fox"}, f)
    emus = {}
    for name in ("Mesen.exe", "duckstation-qt-x64-ReleaseLTCG.exe", "retroarch.exe", "Dolphin.exe"):
        emus[name] = os.path.join(TMP, name)
        open(emus[name], "w").close()
    game = lambda name, gid="g": {"id": gid, "launch": {"type": "emu", "emu": emus.get(name) or os.path.join(TMP, name), "args": []}}
    profile, playing = {"id": pid, "gen": 0}, {}
    # what /api/launch does with a game: the lines of its own, from finding the game to starting it
    with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as f:
        src = f.read()
    body_src = src[src.index('            if path == "/api/launch":\n'):]
    body_src = "def ask(self, path, body):\n" + "\n".join(line[8:] for line in body_src[:body_src.index("            if path == ", 20)].split("\n"))
    games, started = {}, []
    ns = cut("server.py", ["saves_shared", "launch_note", "load", "store"], PROFILE=profile, RUN_NOW=playing, STATE={"byId": games}, DISPLAY_NOTE=[""], LAUNCH_NOTES={}, launch=lambda g: started.append(g["id"]), note_install=NOTHING)
    exec(body_src, ns)

    def play(name, told=False, gid="g"):
        games[gid] = {**game(name, gid), "installed": True}
        started.clear()
        body = {"id": gid} if told is None else {"id": gid, "told": told}
        r = ns["ask"](types.SimpleNamespace(reply=lambda r: r), "/api/launch", body)
        return "said" if r.get("savesShared") and not started else "started" if started == [gid] and r.get("ok") else "?"
    check("a second profile hears it before anything starts", play("Mesen.exe") == "said")
    check("and again if it chose not to play", play("Mesen.exe") == "said")
    check("Play there starts the game", play("Mesen.exe", told=True) == "started")
    check("after that this emulator just starts", play("Mesen.exe") == "started" and play("Mesen.exe", gid="h") == "started")
    check("another emulator is told of by itself", play("duckstation-qt-x64-ReleaseLTCG.exe") == "said")
    check("one with saves for each profile just starts", play("retroarch.exe") == play("Dolphin.exe") == "started")
    check("a missing emulator is still told of as missing", play("gone.exe") == "started")
    playing["g"] = 1
    check("a game already running is brought back", play("duckstation-qt-x64-ReleaseLTCG.exe") == "started")
    playing.clear()
    check("a PC game just starts", not ns["saves_shared"]({"id": "p", "launch": {"type": "exe", "exe": "x"}}, False) if "saves_shared" in ns else False)
    with open(os.path.join(folder, "profile.json")) as f:
        p = json.load(f)
    check("the profile's name and picture stay", p.get("name") == "Two" and p.get("avatar") == "fox" and p.get("savesShared") == ["mesen.exe"], p)
    with open(os.path.join(folder, "profile.json"), "w") as f:
        f.write('{"name": "Tw')  # (cut short, as after a power cut)
    said, went = play("duckstation-qt-x64-ReleaseLTCG.exe"), play("duckstation-qt-x64-ReleaseLTCG.exe", told=True)
    with open(os.path.join(folder, "profile.json")) as f:
        check("a profile file that can't be read: still said, Play still starts, and the file is left as it is", (said, went) == ("said", "started") and f.read() == '{"name": "Tw', (said, went))
    profile["id"] = ""
    check("the first profile's games start as they always did", play("duckstation-qt-x64-ReleaseLTCG.exe") == "started")


@part
def page():
    """The page asks before the launch, with Play and Not now"""
    node = shutil.which("node")
    if not node:
        return print("  --    skipped: no Node here")
    with open(os.path.join(ROOT, "app", "app.js"), encoding="utf-8") as f:
        src = f.read()
    a = src.find("function askShared")
    code = src[a if a >= 0 else src.index("async function launchGame"):src.index("// Refresh after returning from a game")]
    test = r"""
const el = () => ({ classList: { add() {}, remove() {}, contains: () => false }, style: {}, querySelector: () => el(), removeAttribute() {} });
const $ = el, S = {}, RUN = new Map(), D = {}, API = true, ICON_PLAY = '', window = { addonEmit: n => log.push(n) }, log = [], PROFILE = { id: '0a1b2c3d' };
const T = (s, o) => s.replace(/\{(\w+)\}/g, (_, k) => o?.[k] ?? _), btn = k => k, icon = k => k, tick = () => {}, colorOf = () => '', heroOf = async () => '', detailsFor = () => null, renderStats = () => {}, openEmulatorFor = () => {};
const toast = t => log.push('toast ' + t), emulatorName = async () => 'Mesen', setTimeout = (f, ms) => globalThis.setTimeout(f, 0);
let LAUNCH = null, menu = null;
const sysMenu = (title, items, meta) => { menu = { title, items, meta, busy: S.busy }; };
const api = async (path, body) => { if (path !== '/api/launch') return { waiting: false }; log.push('launch ' + JSON.stringify(body.told)); return body.told ? { ok: true } : ANSWER; };
let ANSWER = { savesShared: true };
CODE
(async () => {
  const g = { id: 'g', title: 'A game', system: 'NES', source: 'Emulators' };
  await launchGame(g);
  const asked = menu && { title: menu.title, meta: menu.meta, labels: menu.items.map(i => i.label), busy: !!menu.busy }, first = [...log], played = !!g.lastPlayed;
  await menu?.items[1]?.run();
  const no = log.length === first.length;
  await menu?.items[0]?.run(); await new Promise(r => globalThis.setTimeout(r, 50));
  const all = [...log]; menu = null; ANSWER = { ok: true };
  await launchGame({ id: 'h', title: 'Other' });
  const plain = !menu, at = log.length; PROFILE.id = '';
  await launchGame({ id: 'i', title: 'Third' });
  console.log(JSON.stringify({ asked, first, played, no, all, plain, busy: !!S.busy, other: log.slice(all.length, at), one: log.slice(at) }));
})();
""".replace("CODE", code)
    path = os.path.join(TMP, "page.js")
    with open(path, "w", encoding="utf-8") as f:
        f.write(test)
    p = subprocess.run([node, path], capture_output=True, text=True, encoding="utf-8", timeout=30, creationflags=0x08000000)  # no console
    if p.returncode:
        raise RuntimeError(p.stderr.strip().splitlines()[-1] if p.stderr.strip() else "node failed")
    r = json.loads(p.stdout)
    asked = r["asked"] or {}
    check("it says so on the launch, with the emulator's name", asked.get("title") == "A game" and "Mesen" in asked.get("meta", ""), r)
    check("with the launch screen gone, and the game not marked as played", asked.get("busy") is False and not r["played"], r)
    check("Play and Not now; Not now starts nothing", asked.get("labels") == ["Play", "Not now"] and r["no"], r)
    check("add-ons hear of no start until Play is pressed, then of one", r["first"] == ["launch false"] and r["all"] == ["launch false", "game:start", "launch true"], r["all"])
    check("a game with nothing to say just starts, and add-ons hear of it", r["plain"] and not r["busy"] and r["other"] == ["launch false", "game:start"], r)
    check("for the first profile add-ons hear of the start at once, as they did", r["one"] == ["game:start", "launch false"], r["one"])


@part
def promise():
    """The website and the answers don't promise saves for each profile in every emulator"""
    for name in ("site/index.html", "discord-bot/faq.json"):
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            text = f.read()
        check(name, "favourites and saves" not in text and re.search(r"others share one set", text))


shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(FAILED)} failed" if FAILED else "\nAll passed")
sys.exit(bool(FAILED))
