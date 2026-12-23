"""Proves the repairs in play sessions, the in-game menu and the anti-cheat checks, on functions cut out of server.py and app.js.

    python tools/repair_sessions_test.py [FOLDER]   the app of this project, or another copy of it (an older one fails)

Nothing of the app is started and no window opens: each part runs in a temp folder. Windows only, no network, under a minute.
"""
import ast
import builtins
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "server.py")
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
TMP = tempfile.mkdtemp(prefix="ufe-sessions-")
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


def cut(want, **stubs):
    """The functions named, with whatever of server.py they lean on, and `stubs` in place of the rest. DATA is a new folder."""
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


def write(path, data=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


QUIET = dict(dnd_for_game=NOTHING, game_display_start=NOTHING, game_hdr_start=NOTHING, game_fps_start=NOTHING, game_display_end=NOTHING, game_hdr_end=NOTHING,
             game_fps_end=NOTHING, replay_stop=NOTHING, ingame_release=NOTHING, save_after_session=NOTHING, run_after=NOTHING, booted_at=lambda: 0,
             warm_overlay=NOTHING, hud_start=NOTHING, replay_start=NOTHING)  # what a session switches on this PC: nothing here


class Over(Exception):
    pass


class Pads:
    """XInput and user32 as watch_controller uses them, with a clock of its own: `script` says at each moment which title is
    in front and which buttons are down."""
    def __init__(self, script, seconds):
        self.now, self.end, self.script, self.reads = 1_000_000.0, 1_000_000.0 + seconds, script, 0
        self.began = self.now

    def step(self):
        return self.script(self.now - self.began)

    def time(self):
        return self.now
    monotonic = time

    def sleep(self, s):
        self.now += s
        if self.now > self.end:
            raise Over


def controller(pads, **stubs):
    """watch_controller run through a Pads script; gives the names it was cut with."""
    import ctypes
    front = lambda: pads.step()[0]
    title = lambda: "Ultra Front End" if front() else "Game"

    def state(i, at):
        if i:
            return 1
        ctypes.cast(at, ctypes.POINTER(ctypes.c_ushort))[2] = pads.step()[1]  # (after the packet's number: the buttons)
        return 0

    class User32:
        GetForegroundWindow = staticmethod(lambda: 1)
        GetWindowTextLengthW = staticmethod(lambda h: len(title()))

        @staticmethod
        def GetWindowTextW(h, buf, n):
            buf.value = title()
    real, dll = ctypes.windll, ctypes.WinDLL
    ns = cut(["watch_controller", "session_start", "SEEN_RUNNING"], time=pads, frontend_in_front=front, overlay_open=lambda: False,
             record_play=lambda g, s=0: ns["played"].append((g, round(s))), played=[], **{**QUIET, **stubs})
    ns["threading"] = type("T", (), {"Timer": lambda *a: type("X", (), {"start": NOTHING})(), "Thread": lambda *a, **k: type("X", (), {"start": NOTHING})(),
                                     "Lock": threading.Lock, "get_ident": threading.get_ident, "local": threading.local})
    ctypes.windll = type("W", (), {"user32": User32, "kernel32": real.kernel32})
    ctypes.WinDLL = lambda name, *a, **k: {100: state} if name == "xinput1_4" else dll(name, *a, **k)
    try:
        ns["before"](ns) if "before" in ns else None
        ns["watch_controller"]()
    except Over:
        pass
    finally:
        ctypes.windll, ctypes.WinDLL = real, dll
    return ns


# ---------------------------------------------------------------- 1. sessions of games that are slow to start
@part("1. A game that takes long to show its window")
def slow_start():
    def run(front, seconds, seen=None, **sets):
        """A session that starts now, the frontend in front as front(t) says; seen: (from, to) its window is open."""
        running = {}
        pads = Pads(lambda t: (front(t), 0), seconds)
        whole = pads.sleep

        def sleep(s):  # what watch_running keeps, as it does
            t = pads.now - pads.began
            up = seen and seen[0] <= t < seen[1]
            running.update({"g": (1, 2)}) if up else running.pop("g", None)
            if up:
                ns_["SEEN_RUNNING"].add("g") if "SEEN_RUNNING" in ns_ else None
            for name, until in sets.items():
                if t > until:
                    ns_[name].discard("g")
            whole(s)
        pads.sleep, ns_ = sleep, {}

        def before(ns):
            ns_.update({k: ns[k] for k in ns if k in ("SEEN_RUNNING", "LAUNCHING", "UNPACKING")})
            ns["session_start"]("g")
            for name in sets:
                ns[name].add("g")
        ns = controller(pads, RUNNING={}, RUN_NOW=running, before=before, LAUNCHING=set(), UNPACKING=set())
        open_ = [s for s in ns["load"]("sessions.json", []) if not s["end"]]
        return bool(open_), ns["played"]

    there = lambda t: True
    check("its window up after 60 seconds, the frontend in front until then: the session is still open", run(there, 70, seen=(60, 999)) == (True, []), run(there, 70, seen=(60, 999)))
    still, played = run(lambda t: not 60 < t < 400, 430, seen=(60, 400))
    check("  it ends when the game does, with all of its time", not still and len(played) == 1 and 395 < played[0][1] < 410, played)
    check("a launch screen up for longer than 3 minutes: still open", run(there, 195, LAUNCHING=199)[0])
    still, played = run(there, 200)
    check("a launch that never brings a game: over after 3 minutes, and no time counts", not still and played == [("g", 0)], (still, played))
    still, played = run(lambda t: not 5 < t < 100, 200)
    check("a game whose window isn't known: its time counts up to when it went", not still and len(played) == 1 and 98 <= played[0][1] <= 102, (still, played))
    still, played = run(lambda t: not 5 < t < 1000, 1004)
    check("  and after a long play it ends at once", not still and len(played) == 1 and 995 < played[0][1] < 1005, (still, played))
    still, played = run(lambda t: not 5 < t < 40, 44, seen=(6, 40))
    check("a game seen running that has gone ends at once, as before", not still and len(played) == 1 and 38 < played[0][1] < 44, (still, played))


@part("1b. Sleep when done, with a game open")
def sleep_when_done():
    slept, paused = [], {}
    ns = cut(["sleep_after_tick"], downloads_busy=lambda: False, open_session=NOTHING, RUNNING={}, RUN_NOW={"g": (1, 2)}, paused_games=lambda: paused,
             system_power=slept.append)
    ns["SLEEP_AFTER"].update(on=True, quiet=0.0)
    now = 1000.0
    for n in range(100):
        ns["sleep_after_tick"](now + 15 * n)
    check("a game opened outside the frontend keeps the PC awake", not slept, slept)
    paused["g"] = [[2, 1]]
    ns["SLEEP_AFTER"].update(on=True, quiet=0.0)
    for n in range(100):
        ns["sleep_after_tick"](now + 15 * n)
    check("one that is paused doesn't", slept == ["sleep"], slept)


# ---------------------------------------------------------------- 2. a zipped game's session
def launcher(calls, **stubs):
    """launch(), with everything around it only noted in `calls`."""
    note = lambda name: lambda *a, **k: calls.append((name, a[0] if a and isinstance(a[0], str) else a[0]["id"] if a and isinstance(a[0], dict) else None))
    return cut(["launch", "UNPACKING", "UNPACK_ERRORS", *(["launch_note"] if "launch_note" in NAMES else [])], **{**dict(RUNNING={}, RUN_NOW={}, SBS={}, paused_games=dict, config=lambda: {"keepOnScreen": False}, run_before=NOTHING,
                 launch_opts=lambda g: {}, session_start=note("session"), session_end=note("end"), record_play=note("played"), apply_bios=NOTHING,
                 run_emulator=note("emulator"), local_spawn=note("other program")), **stubs})


def settled(ns, seconds=5):
    end = time.time() + seconds
    while ns["UNPACKING"] and time.time() < end:
        time.sleep(0.02)


@part("2. A zipped game: its session begins when the game does")
def zipped_session():
    calls, emu, rom = [], os.path.join(TMP, "emus", "emu.exe"), os.path.join(TMP, "roms", "disc.zip")
    write(emu)
    write(rom, b"zip")
    game = {"id": "disc", "system": "PlayStation 2", "launch": {"type": "emu", "emu": emu, "rom": rom, "exts": [".iso"]}}

    def unpacked(g, L):
        time.sleep(0.2)
        calls.append(("unpacked", g["id"]))
        return "disc.iso"
    ns = launcher(calls, unpacked_rom=unpacked)
    got = ns["launch"](game)
    settled(ns)
    check("unpacked, then its session, then the emulator", got == "unpacking" and [c[0] for c in calls] == ["unpacked", "session", "emulator", "played"], calls)
    ns["LAUNCH_NOTES"]["disc"] = ["no arguments"]
    ns["DISPLAY_NOTE"][0] = "no such mode"
    check("  what it couldn't do is told once", (ns["launch_note"]("disc"), ns["launch_note"]("disc")) == ("no such mode no arguments", ""))

    def broken(g, L):
        raise ValueError("damaged")
    calls.clear()
    ns = launcher(calls, unpacked_rom=broken)
    ns["launch"](game)
    settled(ns)
    check("one that can't be unpacked has none, and isn't on its way any more", "session" not in [c[0] for c in calls] and not ns["LAUNCHING"] and ns["UNPACK_ERRORS"] == {"disc": "damaged"}, calls)
    calls.clear()
    write(os.path.join(TMP, "roms", "disc.iso"))
    ns = launcher(calls)
    ns["launch"]({**game, "launch": {**game["launch"], "rom": os.path.join(TMP, "roms", "disc.iso")}})
    check("a game that isn't zipped: its session first, as before", [c[0] for c in calls] == ["session", "emulator", "played"], calls)
    calls.clear()
    ns = launcher(calls)
    with open(os.path.join(ns["DATA"], "launch-instead.json"), "w", encoding="utf-8") as f:
        json.dump({"disc": [emu]}, f)
    ns["launch"](game)
    check("one another program starts still gets its session, once", sorted(c[0] for c in calls) == ["other program", "played", "session"], calls)


@part("3. A launch on a full disk")
def full_disk():
    calls, emu = [], os.path.join(TMP, "emus", "emu.exe")
    write(emu)
    game = {"id": "disc", "system": "PlayStation 2", "launch": {"type": "emu", "emu": emu, "rom": "disc.iso", "exts": [".iso"]}}
    full = [True]
    ns = launcher(calls)

    def begins(game_id):
        if full[0]:
            raise OSError(28, "No space left on device")
        calls.append(("session", game_id))
    ns["session_start"] = begins
    try:
        ns["launch"](game)
        said = ""
    except OSError as e:
        said = str(e)
    check("it says so, and the game isn't on its way", "No space" in said and not ns["LAUNCHING"], (said, ns["LAUNCHING"]))
    full[0] = False
    calls.clear()
    ns["launch"](game)
    check("with room again, the next press starts it", [c[0] for c in calls] == ["session", "emulator", "played"], calls)
    rom = os.path.join(TMP, "roms", "full.zip")
    write(rom, b"zip")
    zipped = {**game, "launch": {**game["launch"], "rom": rom}}
    full[0] = True
    calls.clear()
    ns = launcher(calls, unpacked_rom=lambda g, L: "disc.iso")
    ns["session_start"] = begins
    try:
        got = ns["launch"](zipped)
    except OSError:
        got = "refused"
    settled(ns)
    check("a zipped game, the disk full once it has unpacked: not started, it says so, and it isn't on its way",
          got == "unpacking" and "emulator" not in [c[0] for c in calls] and not ns["LAUNCHING"] and not ns["UNPACKING"] and "No space" in ns["UNPACK_ERRORS"].get("disc", ""),
          (got, calls, ns["LAUNCHING"], ns["UNPACK_ERRORS"]))
    full[0] = False
    calls.clear()
    ns["launch"](zipped)
    settled(ns)
    check("  with room again, the next press starts it", [c[0] for c in calls] == ["session", "emulator", "played"] and not ns["UNPACK_ERRORS"], calls)
    on = []
    switch = lambda name: lambda *a: on.append(name)
    ns = cut(["session_start"], **{**QUIET, "record_play": NOTHING, **{n: switch(n) for n in ("dnd_for_game", "game_display_start", "game_hdr_start", "game_fps_start")}})
    keep = ns["store"]

    def no_room(*a, **k):
        raise OSError(28, "No space left on device")
    ns["store"] = no_room
    try:
        ns["session_start"]("disc")
    except OSError:
        pass
    check("the screen and the pop-ups aren't changed for a session that couldn't be noted", not on, on)
    ns["store"] = keep
    ns["threading"] = type("T", (), {"Timer": lambda *a: type("X", (), {"start": NOTHING})(), "get_ident": threading.get_ident})
    ns["session_start"]("disc")
    check("  and are, in the same order, for one that was", on == ["dnd_for_game", "game_display_start", "game_hdr_start", "game_fps_start"], on)


@part("4. The controller while a game is in front")
def settings_reads():
    GUIDE, VIEW, START = 0x0400, 0x0020, 0x0010

    def play(buttons, on=True, front=False):
        reads, opened = [], []
        controller(Pads(lambda t: (front, buttons(t)), 30), RUNNING={}, RUN_NOW={}, config=lambda: reads.append(1) or {"guideOpens": on},
                   toggle_overlay=lambda: opened.append(1), pad_emit=NOTHING)
        return len(reads), len(opened)
    none = play(lambda t: 0)
    check("half a minute of play doesn't read the settings file", none == (0, 0), none)
    check("the Xbox button opens the menu, once a press", play(lambda t: GUIDE if 5 < t < 5.5 or 15 < t < 15.5 else 0)[1] == 2)
    check("View and Start do too", play(lambda t: VIEW | START if 5 < t < 5.5 else 0)[1] == 1)
    check("not when that is switched off, nor with the app in front", play(lambda t: GUIDE if 5 < t < 5.5 else 0, on=False)[1] == 0
          and play(lambda t: GUIDE if 5 < t < 5.5 else 0, front=True)[1] == 0)


# ---------------------------------------------------------------- 5. the game's volume under the in-game menu
class Mixer:
    """Windows' volume mixer: a program starts as loud as it last was, and one that has ended can't be set any more."""
    def __init__(self):
        self.kept, self.running = {}, {}

    def start(self, pid, path):
        self.running[pid] = path

    def sessions(self, pids=None, level=None):
        for p in self.running:
            if pids is not None and p in pids:
                self.kept[self.running[p]] = level
        return [{"pid": p, "name": "", "volume": self.kept.get(path, 100), "muted": False} for p, path in self.running.items()]


def ducking(**stubs):
    m, overlay = Mixer(), {"pids": [], "proc": None, "game": "g", "shown": False}
    ns = cut(["menu_duck"] + [n for n in ("duck_owed", "duck_look") if n in NAMES], audio_sessions=m.sessions, process_image=lambda p: m.running.get(p, ""), config=lambda: {}, OVERLAY=overlay, **stubs)

    def played(pid, path=r"C:\Games\Game.exe"):  # the game starts, watch_running comes by, the menu opens over it
        m.start(pid, path)
        if "duck_owed" in ns:
            ns["duck_owed"]()
        overlay["pids"] = [pid]
        before = m.sessions()[0]["volume"]
        ns["menu_duck"](True)
        return before, m.sessions()[0]["volume"]
    return ns, m, played


@part("5. The game's volume after Close game in the in-game menu")
def closed_volume():
    ns, m, played = ducking()
    seen = []
    for pid in (11, 12, 13):
        seen.append(played(pid))
        fade = threading.Thread(target=ns["menu_duck"], args=[False])  # what the menu going away does
        ns["menu_duck"](False, True) if "at_once" in ns["menu_duck"].__code__.co_varnames else None
        fade.start()
        time.sleep(0.12)  # and the game is gone this soon after
        m.running.clear()
        fade.join()
    check("closed from the menu three times: as loud as ever", seen == [(100, 35)] * 3 and m.kept[r"C:\Games\Game.exe"] == 100, (seen, m.kept))

    ns, m, played = ducking()
    seen = []
    for pid in (11, 12, 13):
        seen.append(played(pid))
        m.running.clear()  # it ends by itself, the menu open over it
        ns["menu_duck"](False)
    check("ended under the open menu: loud again the next time it plays", seen == [(100, 35)] * 3, seen)
    m.start(14, r"C:\Games\Game.exe")
    m.sessions({14}, 20)
    if "duck_owed" in ns:
        ns["duck_owed"]()
    check("  but not over a volume chosen since", m.sessions()[0]["volume"] == 20)

    ns, m, played = ducking()
    m.sessions({}, 0)
    seen = played(11)
    ns["duck_owed"]() if "duck_owed" in ns else None
    under = m.sessions()[0]["volume"]
    ns["menu_duck"](False)
    check("opened and closed over a running game: quieter, stays so while it's up, then back", (seen, under, m.sessions()[0]["volume"]) == ((100, 35), 35, 100), (seen, under))
    check("  and nothing is left to put back", not ns["load"]("duck-before.json", None) and not ns["load"]("duck-owed.json", None))

    ns, m, played = ducking()
    asked, real = [], m.sessions
    ns["audio_sessions"] = lambda *a: asked.append(a) or real(*a)

    def watched(wait=0.0):
        """watch_running comes by: how long that keeps it, and the game's volume `wait` seconds later."""
        began = time.time()
        if "duck_look" in ns:
            ns["duck_look"]()
        elif "duck_owed" in ns:  # (an older copy: watch_running did it itself, once nothing else was at the volume)
            old = threading.Thread(target=lambda: ns["DUCK_LOCK"].acquire() and (ns["duck_owed"](), ns["DUCK_LOCK"].release()), daemon=True)
            old.start()
            old.join(1)
        else:
            return 99, None
        took = time.time() - began
        time.sleep(wait)
        return took, m.sessions()[0]["volume"]
    m.start(10, r"C:\Games\Game.exe")
    check("while nothing is owed, a look at the running games doesn't ask Windows' sound", watched(0.2)[1] == 100 and not asked, asked)
    played(11)
    m.running.clear()
    ns["menu_duck"](False)  # ended under the open menu
    m.start(12, r"C:\Games\Game.exe")
    with ns["DUCK_LOCK"]:  # (Windows' sound isn't answering whatever is at the volume now)
        took, level = watched(0.2)
    check("the watch over the running games never waits on the volume", took < 0.1 and level == 35, (took, level))
    took, level = watched(0.5)
    check("  and it is put back at the next look", took < 0.1 and level == 100, (took, level))


@part("5b. Close game in the in-game menu")
def close_order():
    did = []
    note = lambda name: lambda *a, **k: did.append(name)
    ns = cut(["overlay_action"], OVERLAY={"proc": type("P", (), {"pid": 1})(), "game": "g", "pids": [2], "shown": True}, MEDIA_KEYS={}, ingame_menu=NOTHING, menu_duck=note("volume"),
             subprocess=type("S", (), {"run": note("menu gone")}), overlay_finish=NOTHING, open_frontend=NOTHING, close_programs=note("game closed"), session_end=note("session"),
             frontend_window=NOTHING, frontend_in_front=NOTHING, open_session=NOTHING, RUN_NOW={}, CLOSING=set())
    ns["overlay_action"]("close")
    check("the volume first, then the menu, then the game", did == ["volume", "menu gone", "game closed", "session"], did)
    del did[:]
    stuck = threading.Event()
    ns["menu_duck"], ns["CLOSING"], began = lambda *a: stuck.wait(30), set(), time.time()
    ns["overlay_action"]("close")
    stuck.set()
    check("Windows' sound doesn't answer: the game is closed all the same, a moment later", did == ["menu gone", "game closed", "session"] and time.time() - began < 10, (did, time.time() - began))


# ---------------------------------------------------------------- 6. Quick Resume and anti-cheat
@part("6. Quick Resume never pauses a game with anti-cheat")
def quick_resume():
    import ingame_loader
    games, dirs, frozen = {}, {}, []

    def add(name, *files, **more):
        folder = os.path.join(TMP, "quick", name)
        for f in files or ("game.exe",):
            write(os.path.join(folder, f), b"x")
        games[name] = {"id": name, "title": name, "source": "Steam", "launch": {"type": "uri", "uri": "steam://rungameid/1"}, **more}
        dirs[name] = folder
        return name

    ns = cut(["quick_set", "quick_pause", "RUN_NOW"], STATE={"byId": games}, game_dir=lambda g: dirs.get(g, ""), game_pids=lambda g: {99999999}, freeze=lambda p, on: frozen.append(p) or True,
             process_birth=lambda p: 1, session_end=NOTHING, frontend_window=NOTHING, raise_window=NOTHING)

    def tries(name):
        """(whether it could be switched on, whether it could be paused though it was on, what was said)"""
        said = []
        for fn in (lambda: ns["quick_set"](name, True), lambda: (ns["store"]("quickresume.json", [name]), ns["quick_pause"](name))):
            try:
                fn()
            except ValueError as e:
                said.append(str(e))
        ns["store"]("paused.json", {})
        return 2 - len(said), said
    plain = add("Plain", "game.exe", r"Data\Levels\one.pak")
    check("one without can be switched on and paused", tries(plain) == (2, []) and frozen == [99999999], (tries(plain), frozen))
    for f in (r"TslGame\Binaries\Win64\BattlEye\BEService_x64.exe", r"Game\Binaries\Win64\EasyAntiCheat\x.dll", r"EasyAntiCheat\x.dll", r"a\Install_EasyAntiCheat.bat"):
        got = tries(add("G" + str(len(games)), "game.exe", f))
        check(f"refused: {f}", got[0] == 0 and all("anti-cheat" in s for s in got[1]), got)
    check("a game Steam's own anti-cheat covers: refused", tries(add("CS2", appid="730"))[0] == 0)
    check("one whose folder isn't known: refused", tries(add("Lost"))[0] == 2 and bool(dirs.pop("Lost")) and tries("Lost")[0] == 0)
    rom = add("Rom", source="Emulators", launch={"type": "emu", "emu": "x.exe", "rom": "y"})
    dirs.pop(rom)
    check("an emulated game: as before", tries(rom) == (2, []), tries(rom))
    loose = add("Loose", launch={"type": "exe", "exe": os.path.join(TMP, "quick", "Loose", "game.exe"), "noFolder": True})
    dirs.pop(loose)
    check("a program with its own folder: looked for there", tries(loose) == (2, []), tries(loose))
    write(os.path.join(TMP, "quick", "Loose", "x", "BEClient_x64.dll"))
    ns.get("INGAME_SCANS", {}).clear()
    check("  and found there", tries(loose)[0] == 0)
    if "quick_block" in ns:
        beside, ingame_loader.companions = ingame_loader.companions, lambda pid, folder: ["explorer.exe", "EasyAntiCheat_EOS.exe"]
        try:
            check("anti-cheat running with it: not paused", tries(plain)[0] == 1, tries(plain))
            ingame_loader.companions = lambda pid, folder: None
            check("the running programs can't be listed: not paused", tries(plain)[0] == 1, tries(plain))
        finally:
            ingame_loader.companions = beside


# ---------------------------------------------------------------- 7. the in-game helper and Steam's own anti-cheat
@part("7. The in-game helper stays out of a game with Steam's own anti-cheat")
def helper_vac():
    import ingame_loader
    page = lambda *cats: {"success": True, "data": {"about_the_game": "x", "categories": [{"id": i, "description": d} for i, d in cats]}}
    many = [(100 + n, f"Feature {n}") for n in range(20)]
    asked, pages, loaded = [], {}, []

    def steam(url, **k):  # the shop's page of a game; None: no answer
        appid = url.split("appids=")[1].split("&")[0]
        asked.append(appid)
        if pages.get(appid) is None:
            raise OSError("offline")
        return {appid: pages[appid]}
    folder = os.path.join(TMP, "helper", "game")
    write(os.path.join(folder, "game.exe"))
    games = {}

    def app(**more):
        ns = cut(["launch_opts_save", "ingame_open", "store_game", "launch", "INGAME_LAUNCHED"], STATE={"byId": games}, http_json=steam, game_dir=lambda g: folder, hdr_state=NOTHING, nv_present=lambda: False, fps_exe=NOTHING,
                 ingame_release=NOTHING, ingame_release_locked=NOTHING, open_session=lambda: {"game": "g", "start": 1000.0}, process_image=lambda p: os.path.join(folder, "game.exe"), RUN_NOW={"g": (1, 2)}, SBS={}, RUNNING={}, **more)
        ns["INGAME_LAUNCHED"]["g"] = 999.0
        return ns

    def one(appid, *cats, known=None, **more):
        games.clear()
        games["g"] = {"id": "g", "title": "A game", "source": "Steam", "appid": appid, "launch": {"type": "uri", "uri": "steam://rungameid/" + appid}, **more}
        pages[appid] = page(*cats) if cats else None
        asked.clear()
        loaded.clear()
        return app()

    def switched(ns, value=True):
        try:
            return ns["launch_opts_save"]({"id": "g", "field": "ingame", "value": value})["ingame"]
        except ValueError as e:
            return str(e)

    kept = ingame_loader.load, ingame_loader.bundled_dll, ingame_loader.installed_dll
    ingame_loader.load, ingame_loader.bundled_dll, ingame_loader.installed_dll = lambda pid, *a: loaded.append(pid) or "helper", lambda: "dll", lambda data: ("dll", "")
    try:
        said = switched(one("111", *many, (8, "Valve Anti-Cheat enabled")))
        check("switched on for one that has it (named far down Steam's list): refused", said == "Not available: this game uses anti-cheat", said)
        said = switched(one("112"))
        check("Steam can't be asked: refused", "couldn" in str(said), said)
        said = switched(one("113", (2, "Single-player")))
        check("one without: switched on", said is True, said)
        ns = one("113", (2, "Single-player"))
        switched(ns)
        ns["STORE_GAMES"].clear()  # (the app started again, no internet)
        asked.clear()
        check("  and used from then on, with no more asking", ns["ingame_open"]("g", [2]) is True and loaded == [2] and not asked, (loaded, asked, ns["INGAME"]["problem"]))
        check("  a look at its launch options asks nothing either", ns["launch_opts_view"]("g")["ingame"] is True and not asked)

        ns = one("114", *many, (8, "Valve Anti-Cheat enabled"))
        name = ns["LAUNCH_OPTS"]
        ns["store"](name, {"g": {"ingame": True}})  # switched on with an older version
        check("one switched on before, not asked about yet: nothing is loaded", ns["ingame_open"]("g", [2]) is False and not loaded, loaded)
        ns = one("115", (2, "Single-player"))
        ns["store"](name, {"g": {"ingame": True}})
        ns["store"]("info-cache.json", {"g": {"t": 1, "d": {"features": ["Single-player"], "antiCheat": False}}})
        check("  one whose page here says it has none: used", ns["ingame_open"]("g", [2]) is True and loaded == [2], ns["INGAME"]["problem"])
        ns = one("116")
        ns["store"]("info-cache.json", {"g": {"t": 1, "d": {"features": ["Valve Anti-Cheat enabled"]}}})
        check("  one whose page here names it: not offered", "anti-cheat" in ns["launch_opts_view"]("g")["ingameBlock"])
        ns = one("", source="Epic")
        check("one that isn't on Steam: as before", switched(ns) is True and not asked)

        def started(appid, *cats, known=None):
            """A game whose helper an older version switched on, started from the library: (the app, what Steam was asked, what
            is kept for the game, whether the helper is then used with no internet after the app has started again)."""
            ns = one(appid, *cats)
            ns["store"](name, {"g": {"ingame": True, "fps": 60}})
            if known is not None:
                ns["store"]("info-cache.json", {"g": {"t": 1, "d": {"antiCheat": known}}})
            ns.update(paused_games=dict, session_start=NOTHING, record_play=NOTHING, run_before=NOTHING, start_game=NOTHING, RUN_NOW={},
                      POOL=type("P", (), {"submit": staticmethod(lambda fn, *a: fn(*a))}))
            ns["launch"](games["g"])
            was = list(asked)
            ns["STORE_GAMES"].clear()
            ns["store"]("info-cache.json", {})
            pages[appid] = None
            ns["RUN_NOW"], ns["INGAME_LAUNCHED"]["g"] = {"g": (1, 2)}, 999.0
            return ns, was, ns["load"](name, {}).get("g"), ns["ingame_open"]("g", [2]) is True and loaded == [2]
        ns, was, opts, used = started("117", (2, "Single-player"))
        check("one switched on before is asked about as it starts", was == ["117"], was)
        check("  the answer is kept with its other launch options", opts == {"ingame": "checked", "fps": 60}, opts)
        check("  so it's used the next time too, with no internet", used, ns["INGAME"]["problem"])
        ns, was, opts, used = started("118", *many, (8, "Valve Anti-Cheat enabled"))
        check("  one with anti-cheat: nothing changes for it, and nothing is loaded", was == ["118"] and opts == {"ingame": True, "fps": 60} and not used, (was, opts, used))
        ns, was, opts, used = started("119")
        check("  Steam can't be asked: the same, and it's asked again the next time", was == ["119"] and opts == {"ingame": True, "fps": 60} and not used, (was, opts, used))
        ns, was, opts, used = started("120", (2, "Single-player"), known=False)
        check("  one whose page here says it has none: kept without asking", not was and opts == {"ingame": "checked", "fps": 60} and used, (was, opts, used))
    finally:
        ingame_loader.load, ingame_loader.bundled_dll, ingame_loader.installed_dll = kept


# ---------------------------------------------------------------- 8. where the Y menu starts (needs node)
@part("8. Y then A on a running game")
def y_menu():
    node = shutil.which("node")
    if not node:
        return print("  (skipped: node isn't here)")
    with open(os.path.join(ROOT, "app", "app.js"), encoding="utf-8") as f:
        page = f.read()

    def fn(name):  # a function of the page, up to the line that ends it
        at = page.index(f"\nfunction {name}(") + 1
        line = page[at:page.index("\n", at)]
        return line if line.count("{") == line.count("}") else page[at:page.index("\n}", at) + 2]
    script = """
const el = () => ({ style: { setProperty() {} }, classList: { add() {}, remove() {}, toggle() {} } });
const $ = el, document = { body: el() }, T = s => s, esc = s => s, icon = () => '', ICON_PLAY = '', colorOf = () => '', fmtTime = () => '', qLabel = it => it.label, tick = () => {}, quickFocus = () => {};
const did = [], RUN = new Set(), QUICK = new Set(), PAUSED = new Set(), D = { open: false }, Q = { open: false, game: null, i: 0, items: [] };
const askClose = () => did.push('closed'), pauseGame = () => did.push('paused'), openFromPage = () => did.push('details'), gameItems = () => [{ label: 'Favourites', run: () => did.push('favourite') }];
const canPause = g => RUN.has(g.id) && QUICK.has(g.id) && !PAUSED.has(g.id), closeQuick = () => {}, g = { id: 'g', title: 'G' };
FUNCTIONS
const press = () => { openQuick(g); quickActivate(); };
press(); RUN.add('g'); press(); D.open = true; press(); QUICK.add('g'); press(); PAUSED.add('g'); press();
openQuick(g); quickMove(-1); quickActivate();
sysMenu('Choose', [{ label: 'one', run: () => did.push('one') }, { label: 'two', run: () => did.push('two') }]); quickActivate();
console.log(JSON.stringify(did));
""".replace("FUNCTIONS", "\n".join(fn(n) for n in ("quickItems", "openQuick", "quickMove", "quickActivate", "sysMenu", "clamp") if f"\nfunction {n}(" in page)
            + ("" if "\nfunction clamp(" in page else "\nconst clamp = (v, a, b) => Math.max(a, Math.min(b, v));"))
    path = os.path.join(TMP, "menu.js")
    with open(path, "w", encoding="utf-8") as f:
        f.write(script)
    r = subprocess.run([node, path], capture_output=True, text=True, encoding="utf-8", creationflags=0x08000000)
    did = json.loads(r.stdout) if r.returncode == 0 else r.stderr[-400:]
    check("it never closes the game; Close game is one press up from there", did == ["details", "details", "favourite", "paused", "favourite", "closed", "one"], did)


shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(FAILED)} failed" if FAILED else "\nAll passed")
sys.exit(bool(FAILED))
