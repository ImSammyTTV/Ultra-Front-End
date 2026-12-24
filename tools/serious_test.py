"""Proves the repairs of five faults that lost a person's saves or their work, on functions cut out of server.py.

    python tools/serious_test.py [SERVER.PY]   the one of this project, or another (an older one fails)

Nothing of the app is started: each part runs in a temp folder, against harmless child processes of its own. Their windows
sit off the screen and never take the focus. Windows only, no network, under a minute.
"""
import ast
import builtins
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "server.py")
sys.path.insert(0, ROOT)  # (ingame_loader.py)
TMP = tempfile.mkdtemp(prefix="ufe-serious-")
CHILDREN, FAILED = [], []
NOTHING = lambda *a, **k: None
DAY = 86400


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
        except Exception as e:  # (an older server.py may not get to the end of it)
            check("ran to the end", False, f"{type(e).__name__}: {e}")
        return fn
    return deco


def write(path, data=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def child(code, *args):
    p = subprocess.Popen([sys.executable, "-I", "-c", code, *map(str, args)], stdout=subprocess.PIPE, text=True, creationflags=0x08000000)  # no console
    CHILDREN.append(p)
    p.stdout.readline()  # it says when it's ready
    return p


# ---------------------------------------------------------------- 1. saves beside an unpacked game
SEVEN_LIST = r"""
7-Zip 23.01 (x64) : Copyright (c) 1999-2023 Igor Pavlov : 2023-06-20

Scanning the drive for archives:
1 file, 2 bytes (1 KiB)

Listing archive: seven.7z

--
Path = seven.7z
Type = 7z
Physical Size = 2
Headers Size = 122
Method = LZMA2:12
Solid = +
Blocks = 1

----------
Path = Disc
Size = 0
Packed Size = 0
Modified = 2024-01-01 12:00:00
Attributes = D
CRC =
Encrypted = -
Method =
Block =

Path = Disc\Game.iso
Size = 5000
Packed Size = 60
Modified = 2024-01-01 12:00:00
Attributes = A
CRC = %08X
Encrypted = -
Method = LZMA2:12
Block = 0

Path = Readme.txt
Size = 7
Packed Size =
Modified = 2024-01-01 12:00:00
Attributes = A
CRC = %08X
Encrypted = -
Method = LZMA2:12
Block = 0
""".replace("\n", "\r\n") % (zlib.crc32(b"i" * 5000), zlib.crc32(b"read me"))


def zipped(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)


@part("1. A zipped game's saves beside its unpacked files")
def unpacked():
    class SevenZip:  # 7-Zip isn't run here: its list, as "7z l -slt" prints it, and what "7z x" leaves (it keeps "read-only")
        code = 2

        @staticmethod
        def run(cmd, **k):
            if cmd[1] == "x":
                out = next(a[2:] for a in cmd if a.startswith("-o"))
                write(os.path.join(out, "Disc", "Game.iso"), b"i" * 5000)
                write(os.path.join(out, "Readme.txt"), b"read me")
                for path in (os.path.join(out, "Disc", "Game.iso"), os.path.join(out, "Readme.txt"), os.path.join(out, "Disc")):
                    os.chmod(path, stat.S_IREAD)
                return subprocess.CompletedProcess(cmd, 0, b"", b"")
            return subprocess.CompletedProcess(cmd, SevenZip.code, SEVEN_LIST.encode(), b"")
    ns = cut(["clean_unpacked", "unpacked_rom"], RUN_NOW={}, LAUNCHING=set(), subprocess=SevenZip, seven_zip=lambda: "7z")
    roms, un = os.path.join(TMP, "roms"), os.path.join(ns["DATA"], "unpacked")
    os.makedirs(roms)

    def game(gid, files, ext):
        rom = os.path.join(roms, gid + ".zip")
        zipped(rom, files)
        g = {"id": gid, "launch": {"rom": rom, "exts": [ext]}}
        ns["STATE"]["games"].append(g)
        return g

    play = lambda g: ns["unpacked_rom"](g, g["launch"])
    age = lambda gid, days: os.utime(os.path.join(un, gid + ".done"), (time.time() - days * DAY,) * 2)
    there = lambda *p: os.path.exists(os.path.join(un, *p))
    ds, c64, gone = game("ds", {"Game.nds": b"n" * 5000}, ".nds"), game("c64", {"Disk.d64": b"d" * 5000}, ".d64"), game("gone", {"G.nds": b"g" * 5000}, ".nds")
    for g in (ds, c64, gone):
        play(g)
    write(os.path.join(un, "ds", "Game.sav"), b"my save")
    write(os.path.join(un, "gone", "G.sav"), b"my save")
    disk = os.path.join(un, "c64", "Disk.d64")
    write(disk, b"d" * 4990 + b"highscores")  # (the same size: only its time says so)
    os.utime(disk, (time.time() + 60,) * 2)
    ns["STATE"]["games"].remove(gone)  # its drive is unplugged: not in the scan
    age("ds", 31)
    age("c64", 31)
    ns["clean_unpacked"]()
    check("a month without playing: the save stays", there("ds", "Game.sav"))
    check("  and the game's own file, which can be unpacked again, goes", not there("ds", "Game.nds"))
    check("a disk image the game wrote into stays", there("c64", "Disk.d64"))
    check("a game missing from the scan: its save stays", there("gone", "G.sav"))
    check("  and its own file goes", not there("gone", "G.nds"))
    check("played again: unpacked again, beside the save", os.path.basename(play(ds)) == "Game.nds" and there("ds", "Game.sav") and there("ds", "Game.nds"))
    with open(play(c64), "rb") as f:
        check("  the disk image is the person's, not the archive's", f.read().endswith(b"highscores"))
    zipped(ds["launch"]["rom"], {"Game v2.nds": b"2" * 6000})
    check("another version of the archive: the new one is played, the save stays",
          os.path.basename(play(ds)) == "Game v2.nds" and there("ds", "Game.sav") and not there("ds", "Game.nds"))
    # a copy from before the note listed files: told by the archive's own checksums
    old = game("old", {"Old.nds": b"o" * 5000, "Tune.bin": b"t" * 100}, ".nds")
    write(os.path.join(un, "old", "Old.nds"), b"o" * 5000)
    write(os.path.join(un, "old", "Tune.bin"), b"T" * 100)
    write(os.path.join(un, "old", "Old.sav"), b"my save")
    st = os.stat(old["launch"]["rom"])
    write(os.path.join(un, "old.done"), f"{st.st_size}:{int(st.st_mtime)}".encode())
    check("a copy made by an earlier version is still used", os.path.basename(play(old)) == "Old.nds")
    age("old", 31)
    ns["clean_unpacked"]()
    check("  and cleaned the same: its save and its changed file stay, the rest goes", there("old", "Old.sav") and there("old", "Tune.bin") and not there("old", "Old.nds"))
    with open(play(old), "rb") as f:
        check("  played again: the changed file is still the person's", f.name.endswith("Old.nds") and there("old", "Old.sav") and
              open(os.path.join(un, "old", "Tune.bin"), "rb").read() == b"T" * 100)
    # the same for a .7z, by 7-Zip's list of it
    rom7 = os.path.join(roms, "seven.7z")
    write(rom7, b"7z")
    ns["STATE"]["games"].append({"id": "seven", "launch": {"rom": rom7, "exts": [".iso"]}})
    write(os.path.join(un, "seven", "Disc", "Game.iso"), b"i" * 5000)
    write(os.path.join(un, "seven", "Disc", "Game.sav"), b"my save")
    write(os.path.join(un, "seven", "Readme.txt"), b"changed")
    write(os.path.join(un, "seven.done"), f"{os.path.getsize(rom7)}:{int(os.path.getmtime(rom7))}".encode())
    age("seven", 31)
    ns["clean_unpacked"]()
    check("a .7z copy made by an earlier version, when 7-Zip can't list it: left alone", there("seven", "Disc", "Game.iso") and b"{" not in open(os.path.join(un, "seven.done"), "rb").read())
    SevenZip.code = 0
    ns["clean_unpacked"]()
    check("  and when it can, cleaned too: its save stays, its own file goes",
          there("seven", "Disc", "Game.sav") and there("seven", "Readme.txt") and not there("seven", "Disc", "Game.iso"))
    # what 7-Zip unpacks is "read-only", folders too: Windows deletes none of it as it is
    seven = ns["STATE"]["games"][-1]
    os.utime(rom7, (time.time() + 5,) * 2)  # (another version of the archive)
    first = os.path.relpath(play(seven), un)
    write(os.path.join(un, "seven", "Disc", "Mine.sav"), b"my save")
    age("seven", 31)
    ns["clean_unpacked"]()
    cleaned = not there("seven", "Disc", "Game.iso") and there("seven", "Disc", "Mine.sav") and not there("seven.part")
    try:
        again = os.path.relpath(play(seven), un)
    except OSError as e:
        again = repr(e)
    os.remove(os.path.join(un, "seven.done"))  # (as an earlier version's copy: its files are there already, and the new ones are left over)
    try:
        third = os.path.relpath(play(seven), un)
    except OSError as e:
        third = repr(e)
    want = os.path.join("seven", "Disc", "Game.iso")
    check("a .7z whose files are read-only: unpacked, cleaned and unpacked again", (first, cleaned, again, third) == (want, True, want, want) and not there("seven.part"),
          f"{first}, {cleaned}, {again}, {third}, {os.listdir(un)}")
    # an earlier version unpacked into the folder itself: stopped half way, the files there are not whole
    whole = bytes(range(256)) * 40
    for gid, note in (("half", None), ("half2", b"1:1")):
        g = game(gid, {"Big.iso": whole, "Small.bin": b"s" * 10}, ".iso")
        write(os.path.join(un, gid, "Big.iso"), whole[:3000])
        write(os.path.join(un, gid, "Mine.sav"), b"my save")
        if note:
            write(os.path.join(un, gid + ".done"), note)
        with open(play(g), "rb") as f:
            check(f"an unpack an earlier version left half done{' (over an older copy)' if note else ''}: the whole game is played",
                  f.read() == whole and there(gid, "Mine.sav") and sorted(os.listdir(os.path.join(un, gid))) == ["Big.iso", "Mine.sav", "Small.bin"])
    # an earlier version's copy of another archive: a file that differs is put aside, never deleted
    g = game("was", {"Disk.d64": b"n" * 5000}, ".d64")
    write(os.path.join(un, "was", "Disk.d64"), b"d" * 4990 + b"highscores")
    write(os.path.join(un, "was.done"), b"1:1")
    with open(play(g), "rb") as f:
        aside = [n for n in os.listdir(os.path.join(un, "was")) if ".old-" in n]
        check("an earlier version's copy of another archive: the new game is played, the old file is put aside",
              f.read() == b"n" * 5000 and len(aside) == 1 and open(os.path.join(un, "was", aside[0]), "rb").read().endswith(b"highscores"))
    # the archive is replaced by one that can't be read, then by a good one: the changed disk image is still the person's
    write(c64["launch"]["rom"], b"not an archive")
    try:
        play(c64)
        broke = False
    except Exception:
        broke = True
    zipped(c64["launch"]["rom"], {"Disk.d64": b"e" * 5000, "Side B.d64": b"b" * 5000})
    with open(play(c64), "rb") as f:
        check("an archive that can't be read, then a good one: the disk image is still the person's", broke and f.read().endswith(b"highscores") and there("c64", "Side B.d64"))
    # a clean-up that was stopped goes on: the note it left says what is still the archive's
    g = game("cut", {"A.bin": b"a" * 100, "B.iso": b"b" * 5000}, ".iso")
    play(g)
    write(os.path.join(un, "cut", "B.sav"), b"my save")
    drop, removed = ns["os"].remove, []

    def stopped(p):
        if not p.endswith(".done"):
            if removed:
                raise KeyboardInterrupt  # (as if the helper was closed here)
            removed.append(p)
        drop(p)
    age("cut", 31)
    ns["os"].remove = stopped
    try:
        ns["clean_unpacked"]()
    except KeyboardInterrupt:
        pass
    finally:
        ns["os"].remove = drop
    half = sum(there("cut", n) for n in ("A.bin", "B.iso"))
    with open(play(g), "rb") as f:
        check("a clean-up that was stopped: played again, the game is whole", half == 1 and f.read() == b"b" * 5000 and there("cut", "A.bin") and there("cut", "B.sav"))
    ns["STATE"]["games"].remove(g)
    ns["clean_unpacked"]()
    check("  and it is cleaned the next time", there("cut", "B.sav") and not there("cut", "A.bin") and not there("cut", "B.iso"))
    # a file outside the folder is never touched, whatever an archive calls its files
    mine = os.path.join(TMP, "mine.txt")
    write(mine, b"mine")
    rom = os.path.join(roms, "out.zip")
    zipped(rom, {"Game.nds": b"g" * 100, "../../../mine.txt": b"mine", mine.replace("\\", "/"): b"mine"})
    ns["STATE"]["games"].append({"id": "out", "launch": {"rom": rom, "exts": [".nds"]}})
    write(os.path.join(un, "out", "Game.nds"), b"g" * 100)
    write(os.path.join(un, "out.done"), f"{os.path.getsize(rom)}:{int(os.path.getmtime(rom))}".encode())
    age("out", 31)
    ns["clean_unpacked"]()
    check("a file outside the folder is never touched", os.path.exists(mine) and not there("out", "Game.nds"))
    check("no errors", not ns["errors"], ns["errors"])


@part("1b. Hidden with B while it unpacks, then Play again")
def unpack_twice():
    started = []
    ns = cut(["launch", "UNPACKING", "UNPACK_ERRORS", "LAUNCH_CANCEL"], RUNNING={}, RUN_NOW={}, SBS={}, paused_games=dict, config=lambda: {"keepOnScreen": False},
             run_before=NOTHING, launch_opts=lambda g: {}, session_start=NOTHING, session_end=NOTHING, record_play=NOTHING, apply_bios=NOTHING,
             run_emulator=lambda g, L, rom: started.append(os.path.basename(rom)))
    rom, emu = os.path.join(TMP, "roms", "disc.zip"), os.path.join(TMP, "emu.exe")
    write(emu)
    tracks = {"Game.cue": b"cue", **{f"Track {n}.bin": bytes([n]) * 1000 for n in range(1, 7)}}
    zipped(rom, tracks)
    g = {"id": "disc", "system": "PlayStation", "launch": {"type": "emu", "emu": emu, "rom": rom, "exts": [".cue"]}}
    whole, threads = zipfile.ZipFile.extractall, threading.active_count()

    def slow(self, path=None, members=None, pwd=None):
        for m in self.infolist():
            with open(os.path.join(path, m.filename), "wb") as f:
                f.write(self.read(m))
                time.sleep(0.1)
    zipfile.ZipFile.extractall = slow
    try:
        first = ns["launch"](g)
        time.sleep(0.35)
        ns["LAUNCH_CANCEL"].add("disc")  # as /api/launching/cancel does
        ns["LAUNCHING"].discard("disc")
        try:
            second = ns["launch"](g)
        except OSError as e:
            second = str(e)
        deadline = time.time() + 10
        while threading.active_count() > threads and time.time() < deadline:
            time.sleep(0.05)
    finally:
        zipfile.ZipFile.extractall = whole
    check("both presses are the one unpack", (first, second) == ("unpacking", "unpacking"), f"{first}, {second}")
    have = [n for _, _, ns_ in os.walk(os.path.join(ns["DATA"], "unpacked", "disc")) for n in ns_]
    check("every file of it is there", set(tracks) <= set(have), have)
    check("the game started once, from its .cue", started == ["Game.cue"], f"{started} {ns['UNPACK_ERRORS']}")


# ---------------------------------------------------------------- 2. what the in-game menu takes for the game
@part("2. The in-game menu over something that isn't the game")
def menu():
    screen, shown = {"pid": 0, "image": "", "title": "", "tree": set()}, []
    session = {"game": "steam-1", "start": time.time() - 600}
    births = {}
    ns = cut(["toggle_overlay", "playing"], RUNNING={}, RUN_NOW={}, SBS={}, overlay_open=lambda: False, profile_locked=lambda: False, adopt_game=NOTHING,
             open_session=lambda: session, fullscreen_process=lambda: screen["pid"], foreground_pid=lambda: 1, process_image=lambda p: screen["image"],
             process_tree=lambda p: {p} | screen["tree"], process_birth=lambda p: births.get(p, 0), foreground_title=lambda: screen["title"], ingame_open=NOTHING,
             overlay_process=NOTHING, overlay_show=NOTHING, open_frontend=lambda: shown.append("frontend"),
             game_folders=lambda: {r"d:\steam\steamapps\common\game" + "\\": "steam-1"})
    ns["STATE"]["byId"].update({
        "steam-1": {"appid": 1, "title": "Game", "launch": {"type": "uri", "uri": "steam://rungameid/1"}},
        "rom-1": {"title": "Rom", "launch": {"type": "emu", "emu": r"D:\Emus\mesen\Mesen.exe", "rom": "x"}},
        "xbox-1": {"title": "Forza", "launch": {"type": "uri", "uri": r"shell:AppsFolder\Microsoft.Forza_8wekyb3d8bbwe!App"}},
        "link-1": {"title": "Linked", "launch": {"type": "uri", "uri": "com.some.launcher://play/1"}},
        "cloud-xbox": {"title": "Game Pass", "source": "Cloud", "launch": {"type": "uri", "uri": "https://www.xbox.com/play"}},  # (the tile was renamed)
        "cloud-psremoteplay": {"title": "PS Remote Play", "source": "Cloud", "launch": {"type": "uri", "uri": "https://remoteplay.dl.playstation.net/remoteplay/"}}})

    def over(game, image, title="", born=0):
        """What the menu opens over: the game, or nothing (the app comes forward)."""
        session["game"] = game
        screen.update(pid=4321, image=image, title=title)
        births[4321] = int((session["start"] + 11644473600 + born) * 10 ** 7)
        shown.clear()
        ns["OVERLAY"].update(pids=[])
        ns["toggle_overlay"]()
        took = bool(ns["OVERLAY"]["pids"]) and not shown
        assert took == ns["playing"](), "toggle_overlay and playing() disagree"
        return took

    windows = os.environ.get("SystemRoot") or r"C:\Windows"
    chrome, vlc = r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files\VideoLAN\VLC\vlc.exe"
    check("a Steam game that has quit, the desktop in front: not the game", not over("steam-1", windows + r"\explorer.exe"))
    check("  nor a browser", not over("steam-1", chrome, born=60))
    check("  nor a video player", not over("steam-1", vlc, born=60))
    check("a game nothing is known of: the desktop isn't it", not over("link-1", windows + r"\explorer.exe", born=60))
    check("  nor a browser opened since", not over("link-1", chrome, born=60))
    check("  nor a program that was there before it", not over("link-1", r"C:\Tools\Editor.exe", born=-3600))
    check("  but a program started since is", over("link-1", r"C:\Other\Linked.exe", born=60))
    screen["tree"] = {os.getpid()}
    check("  nor a program this app itself was started from", not over("link-1", r"C:\Other\Linked.exe", born=60))
    screen["tree"] = set()
    check("a Steam game in its folder is the game", over("steam-1", r"D:\Steam\steamapps\common\Game\bin\game.exe"))
    check("  one started from another folder isn't", not over("steam-1", r"D:\Other\game.exe", born=60))
    ns["RUN_NOW"]["steam-1"] = (None, 4321)  # its window is known, but Close game is at it
    ns.get("CLOSING", set()).add("steam-1")
    shown.clear()
    ns["toggle_overlay"]()
    check("  while Close game is closing it the menu doesn't open over it: the app does", shown == ["frontend"], shown)
    ns.get("CLOSING", set()).clear()
    ns["RUN_NOW"].clear()
    check("an emulator the helper lost sight of is the game", over("rom-1", r"D:\Emus\Mesen\Mesen.exe"))
    check("  the desktop in front of it isn't", not over("rom-1", windows + r"\explorer.exe"))
    check("a Store game in its package is the game", over("xbox-1", r"C:\Program Files\WindowsApps\Microsoft.Forza_1.2.3.0_x64__8wekyb3d8bbwe\forza.exe"))
    check("cloud gaming in the browser is the game", over("cloud-xbox", chrome, "Halo | Xbox Cloud Gaming - Google Chrome", born=-60))
    check("  a film in that browser isn't", not over("cloud-xbox", chrome, "A film - Google Chrome", born=-60))
    check("  nor a page that only has the service's name inside a word", not over("cloud-psremoteplay", chrome, "Tips for laptops - Google Chrome", born=-60))


# ---------------------------------------------------------------- 3. a profile put aside by a restore
@part("3. A profile that a restore put aside")
def restore():
    ns = cut(["make_backup", "restore_backup", "restore_undo", "backup_undo_folders"], busy_with=lambda: "", scan=NOTHING, pin_check=NOTHING, forget_profile=NOTHING,
             full_version=lambda: "1", backup_missing=lambda cfg: [])
    data, out, kid = ns["DATA"], os.path.join(TMP, "backups"), "aabbccdd"
    os.makedirs(out)
    put = lambda rel, obj: write(os.path.join(data, rel), json.dumps(obj).encode())
    put("config.json", {"romRoot": ""})
    put("profiles.json", {"active": "", "profiles": []})
    ns["make_backup"](out)
    backup = os.path.join(out, os.listdir(out)[0])
    put("profiles.json", {"active": "", "profiles": [kid]})
    put(f"profiles/{kid}/profile.json", {"name": "Kid"})
    write(os.path.join(data, "profiles", kid, "saves", "card.mcr"), b"my save")

    def card():
        return [d for d, _, names in os.walk(data) if "card.mcr" in names]
    for n in range(1, 5):
        ns["restore_backup"](backup)
        time.sleep(0.02)  # (each restore its own moment)
        check(f"its saves are there after restore {n}", bool(card()))
    kept = len(ns["backup_undo_folders"]())
    while ns["backup_undo_folders"]():
        ns["restore_undo"]()
    check("undoing step by step brings the profile and its saves back", card() == [os.path.join(data, "profiles", kid, "saves")], f"{card()}, {kept} kept")
    os.remove(os.path.join(data, "profiles", kid, "saves", "card.mcr"))
    shutil.rmtree(os.path.join(data, "profiles", kid))
    put("profiles.json", {"active": "", "profiles": []})
    for n in range(5):
        ns["restore_backup"](backup)
        time.sleep(0.02)
    check("without a profile in them the last two are kept, as before", len(ns["backup_undo_folders"]()) == 2, len(ns["backup_undo_folders"]()))
    # a restore that fails half way, and whose putting back fails too (a file is held): the profile is still in its undo folder
    put("profiles.json", {"active": "", "profiles": [kid]})
    put(f"profiles/{kid}/profile.json", {"name": "Kid"})
    write(os.path.join(data, "profiles", kid, "saves", "card.mcr"), b"my save")
    write_over, move, held = ns["replace_retry"], shutil.move, [True]

    def refused(src, dst):
        if "restore-stage" in src or "restore-undo" in src and held[0]:
            raise PermissionError("held")
        write_over(src, dst)

    def stuck(src, dst, *a, **k):
        if "restore-undo" in src and held[0]:
            raise PermissionError("held")
        return move(src, dst, *a, **k)
    ns["replace_retry"], shutil.move = refused, stuck
    try:
        ns["restore_backup"](backup)
        failed = False
    except ValueError:
        failed = True
    finally:
        ns["replace_retry"] = write_over
    check("a restore that fails, and can't put the profile back: its saves are kept", failed and bool(card()), card())
    held[0] = False
    try:
        ns["restore_undo"]()
    finally:
        shutil.move = move
    check("  Undo the last restore then brings it back", card() == [os.path.join(data, "profiles", kid, "saves")], card())


# ---------------------------------------------------------------- 4. Pause pressed twice
COUNTER = r"""
import sys, time
print("ready", flush=True)
n = 0
while True:
    n += 1
    open(sys.argv[1], "w").write(str(n))
    time.sleep(0.02)
"""


@part("4. Pause pressed twice, then Resume")
def pause():
    folder = os.path.join(TMP, "counter")  # (a game whose folder isn't known is never paused)
    os.makedirs(folder)
    path = os.path.join(folder, "count.txt")
    p = child(COUNTER, path)
    ns = cut(["quick_pause", "quick_wake", "paused_games", "process_tree"], RUN_NOW={}, session_end=NOTHING, frontend_window=lambda: 0, game_dir=lambda g: folder,
             game_pids=lambda g: ns["process_tree"](p.pid))

    def runs():
        def now():
            for _ in range(50):
                try:
                    with open(path) as f:
                        return f.read()
                except OSError:
                    time.sleep(0.01)
        time.sleep(0.2)
        a = now()
        time.sleep(0.4)
        return now() != a
    ns["store"]("quickresume.json", ["g"])
    check("it runs", runs())
    ns["quick_pause"]("g")
    check("paused: it stands still", not runs())
    ns["quick_pause"]("g")
    check("paused again: still paused, and known as such", not runs() and "g" in ns["paused_games"]())
    ns["quick_wake"]("g")
    check("one Resume wakes it", runs())
    p.kill()


@part("4b. The page: a second press while the pause is on its way")
def pause_page():
    node = shutil.which("node")
    if not node:
        return print("  (no node here: left out)")
    with open(os.path.join(ROOT, "app", "app.js"), encoding="utf-8") as f:
        src = f.read()
    code = src[src.index("// Quick Resume: freeze this game"):src.index("async function setQuick(")]
    code += """
let asked = 0; const T = s => s, toast = () => {}, watchRunning = async () => {};
const api = async () => { asked++; await new Promise(r => setTimeout(r, 50)); };
(async () => { const g = { id: 'g', title: 'G' }; await Promise.all([pauseGame(g), pauseGame(g), pauseGame(g)]); const once = asked; await pauseGame(g); console.log(once, asked); })();"""
    r = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=20, creationflags=0x08000000)
    check("three presses ask once; a later one asks again", r.stdout.split() == ["1", "2"], r.stdout + r.stderr[-300:])


# ---------------------------------------------------------------- 5. Close game
# A program with a window off the screen that never takes the focus. What WM_CLOSE does: "save" writes its save and quits,
# "slow" closes the window and writes for 6 seconds more, "ask" does nothing (a game asking whether to quit), "stay" closes
# the window and runs on (into the tray)
WINDOW = r"""
import ctypes, ctypes.wintypes as W, sys, time
how, path = sys.argv[1:]
u, H = ctypes.WinDLL("user32"), ctypes.c_void_p
PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, H, W.UINT, W.WPARAM, W.LPARAM)
u.DefWindowProcW.argtypes, u.DefWindowProcW.restype = [H, W.UINT, W.WPARAM, W.LPARAM], ctypes.c_ssize_t
u.DestroyWindow.argtypes = [H]
def proc(h, m, w, l):
    if m == 0x10:
        if how == "stay":
            u.DestroyWindow(h)
        elif how != "ask":
            u.DestroyWindow(h)
            time.sleep(6 if how == "slow" else 0.3)
            open(path, "w").write("saved")
            u.PostQuitMessage(0)
        return 0
    return u.DefWindowProcW(h, m, w, l)
keep = PROC(proc)
class Kind(ctypes.Structure):
    _fields_ = [("style", W.UINT), ("proc", PROC), ("a", ctypes.c_int), ("b", ctypes.c_int), ("module", H), ("icon", H), ("cursor", H), ("brush", H), ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]
u.RegisterClassW(ctypes.byref(Kind(0, keep, 0, 0, None, None, None, None, None, "UfeSeriousTest")))
u.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD] + [ctypes.c_int] * 4 + [H] * 4
u.CreateWindowExW.restype = H
h = u.CreateWindowExW(0x08000000, "UfeSeriousTest", "test", 0x80000000, -3000, -3000, 400, 300, None, None, None, None)  # WS_EX_NOACTIVATE; WS_POPUP
u.ShowWindow.argtypes = [H, ctypes.c_int]
u.ShowWindow(h, 4)  # SW_SHOWNOACTIVATE
print("ready", flush=True)
msg = W.MSG()
while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
    u.DispatchMessageW(ctypes.byref(msg))
"""


@part("5. Close game: what a game saves on its way out")
def close():
    events, ended = [], []
    ns = cut(["running_close", "sbs_close", "overlay_action", "SBS", "RUN_NOW", "process_tree", "game_tree", "launch"], session_end=ended.append, quick_wake=NOTHING,
             ingame_menu=NOTHING, overlay_finish=NOTHING, overlay_show=NOTHING, bring_back_game=NOTHING, frontend_window=lambda *a: 0,
             open_frontend=lambda: events.append(time.time()), open_session=NOTHING)
    count = iter(range(99))

    def window(how):
        path = os.path.join(TMP, f"save-{next(count)}.txt")
        return child(WINDOW, how, path), path

    def timed(fn, *a):
        t = time.time()
        fn(*a)
        return time.time() - t
    gone = lambda p: p.poll() is not None or (time.sleep(0.5) or p.poll() is not None)

    p, path = window("save")
    ns["RUN_NOW"]["g"] = (None, p.pid)
    took = timed(ns["running_close"], "g")
    check("from the page: it saved, and is gone within 3 seconds", os.path.exists(path) and gone(p) and took < 3, f"{took:.1f} s")
    check("  its session ended, and it no longer counts as running", ended == ["g"] and "g" not in ns["RUN_NOW"])

    (p, path), other = window("save"), child("print('ready', flush=True); import time; time.sleep(60)")
    ns["OVERLAY"].update(proc=other, game="g", pids=[p.pid])
    t = time.time()
    ns["overlay_action"]("close")
    check("from the in-game menu: it saved, and is gone", os.path.exists(path) and gone(p) and gone(other))
    check("  the app came forward at once", bool(events) and events[0] - t < 1.5 and events[0] < os.path.getmtime(path) if os.path.exists(path) else False)

    pair = [window("save"), window("save")]
    ns["SBS"]["g"] = {"procs": [p for p, _ in pair], "step": ""}
    ns["sbs_close"]("g")
    check("side by side: both saved, and are gone", all(os.path.exists(path) and gone(p) for p, path in pair))
    ns["SBS"].clear()

    jobs = []  # these take their time: side by side
    (ask, _), (slow, slow_path), quiet = window("ask"), window("slow"), child("print('ready', flush=True); import time; time.sleep(60)")
    stay, _ = window("stay")
    for name, p in (("ask", ask), ("slow", slow), ("quiet", quiet), ("stay", stay)):
        ns["RUN_NOW"][name] = (None, p.pid)
        job = {"name": name, "t": time.time()}
        job["thread"] = threading.Thread(target=lambda j=job, n=name: j.update(took=timed(ns["running_close"], n)))
        job["thread"].start()
        jobs.append(job)
    time.sleep(1)
    check("while one is closing it is known, so Play waits", "ask" in ns.get("CLOSING", ()))
    try:  # Play on it now: looked at only once it has gone (then this one's program isn't there, which is all it says)
        took_play = timed(ns["launch"], {"id": "ask", "launch": {"type": "exe", "exe": os.path.join(TMP, "none.exe")}})
    except ValueError:
        took_play = time.time() - jobs[0]["t"]
    check("  Play pressed meanwhile waits until it has gone", ask.poll() is not None and took_play > 3, f"{took_play:.1f} s")
    for job in jobs:
        job["thread"].join(30)
    took = {j["name"]: j["took"] for j in jobs}
    check("one that shows a question is ended all the same, after about 5 seconds", gone(ask) and 4.5 < took["ask"] < 8, f"{took['ask']:.1f} s")
    check("one still writing after its window has gone gets to finish", os.path.exists(slow_path) and gone(slow), f"{took['slow']:.1f} s")
    check("one without a window is ended at once", gone(quiet) and took["quiet"] < 3, f"{took['quiet']:.1f} s")
    check("one that closes its window and runs on is ended after about 10 seconds", gone(stay) and 9 < took["stay"] < 14, f"{took['stay']:.1f} s")
    check("no errors", not ns["errors"], ns["errors"])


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
