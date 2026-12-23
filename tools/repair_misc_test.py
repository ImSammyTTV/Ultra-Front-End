"""Proves seven repairs (album, recording, Quick Access, sleep, PIN, README, release checks), on functions cut out of server.py.

    python tools/repair_misc_test.py [SERVER.PY]   the one of this project, or another (an older one fails)

Nothing of the app is started: each part runs in a temp folder. ffmpeg (the app's recorder) is used for the recording parts when
this PC has it, and only on files of its own; the Windows power and window calls are replaced by stand-ins, so nothing sleeps.
Windows only, no network, under a minute.
"""
import ast
import builtins
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "server.py")
TREE = os.path.dirname(SERVER)  # (an older tree has its own app/, README.md and tools/)
TMP = tempfile.mkdtemp(prefix="ufe-repair-")
FAILED = []
NOTHING = lambda *a, **k: None
NOWIN = 0x08000000


def index(path):
    """Every top-level name of a file -> the statement that makes it."""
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


NAMES = index(SERVER)


def cut(want, source=NAMES, path=SERVER, **stubs):
    """The functions named, with whatever of the file they lean on, and `stubs` in place of the rest. DATA is a new folder."""
    data = tempfile.mkdtemp(dir=TMP)
    ns = {"__name__": "cut", "__file__": path, "DATA": data, "ROOT": data, "MAC": False, "T": lambda s, **k: s.format(**k) if k else s,
          "log_error": lambda: ns["errors"].append(repr(sys.exc_info()[1])), "errors": [], **stubs}
    nodes, todo = {}, list(want)
    while todo:
        name = todo.pop()
        if name in stubs or name in ns or name not in source or id(source[name]) in nodes:
            continue
        nodes[id(source[name])] = source[name]
        todo += [x.id for x in ast.walk(source[name]) if isinstance(x, ast.Name) and not hasattr(builtins, x.id)]
    for node in sorted(nodes.values(), key=lambda n: n.lineno):
        try:
            exec(compile(ast.Module(body=[node], type_ignores=[]), path, "exec"), ns)
        except (ImportError, NameError):
            pass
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
        except Exception as e:  # (an older tree may not get to the end of it)
            check("ran to the end", False, f"{type(e).__name__}: {e}")
        return fn
    return deco


def jstore(data):
    """load() and store() of server.py, kept as plain json files in `data`."""
    def load(name, default, folder=None):
        try:
            with open(os.path.join(data, name), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def store(name, obj, folder=None):
        with open(os.path.join(data, name), "w", encoding="utf-8") as f:
            json.dump(obj, f)
    return load, store


def node_run(code):
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30, creationflags=NOWIN)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[:300])
    return json.loads(r.stdout)


def js_function(path, name):
    """The text of one top-level function of a script (one line, or up to the next line that is just a brace), or ""."""
    text = open(path, encoding="utf-8").read().replace("\r\n", "\n")
    m = re.search(rf"^(?:async )?function {name}\(.*$", text, re.M)
    if not m:
        return ""
    line = m.group(0)
    if line.count("{") == line.count("}"):
        return line
    end = text.index("\n}\n", m.start())
    return text[m.start():end + 2]


# ---------------------------------------------------------------- 21. deleting a video that is still open
@part("21. Deleting a recording that the player still has open")
def album_delete():
    def run(hold, meanwhile=False):
        """delete_capture on a file another reader holds for `hold` seconds. Recycling is replaced by a move, which Windows
        refuses on a file that is open (the same as the real thing does). meanwhile: a recording is finished during the wait."""
        folder = os.path.join(TMP, f"album{hold}{meanwhile}")
        os.makedirs(folder)
        path = os.path.join(folder, "own-1.mp4")
        with open(path, "wb") as f:
            f.write(b"x" * 1000)
        calls, saved = [], []
        load, store = jstore(folder)
        store("captures.json", [{"id": "own-1", "file": "own-1.mp4"}])

        def recycle(p):
            calls.append(p)
            try:
                os.replace(p, p + ".gone")
                return True
            except OSError:
                return False
        ns = cut(["delete_capture", "in_use"], CAPTURES=folder, load=load, store=store, recycle=recycle, STILL_LIB=folder, ALBUM_THUMBS=folder,
                 still_library=lambda: [])
        reader = open(path, "rb")  # (what the server keeps open while it answers the player)
        threading.Timer(hold, reader.close).start()
        if meanwhile:
            threading.Timer(hold / 2, lambda: store("captures.json", load("captures.json", []) + [{"id": "own-2", "file": "own-2.mp4"}])).start()
        try:
            ns["delete_capture"]("own-1")
            result = "deleted"
        except ValueError as e:
            result = str(e)
        reader.close()
        return result, len(calls), os.path.exists(path), load("captures.json", [])
    result, calls, still, listed = run(0.8)
    check("a file the player lets go of a moment later is deleted", result == "deleted" and not still and not listed, f"{result}")
    check("  and the Recycle Bin was asked once", calls == 1, f"{calls}")
    result, calls, still, listed = run(0.8, True)
    check("a recording that is finished during the wait stays in the Album", result == "deleted" and [e["id"] for e in listed] == ["own-2"], f"{result} {listed}")
    result, calls, still, listed = run(5)
    check("a file that stays open is refused, with the Album entry kept", result == "That couldn't be moved to the Recycle Bin" and still and len(listed) == 1, f"{result}")
    check("  and the Recycle Bin was asked once, not in a loop", calls == 1, f"{calls}")


@part("21. The page lets go of the video before it deletes it")
def album_page():
    app = os.path.join(TREE, "app", "app.js")
    funcs = js_function(app, "albumDelete") + "\n" + js_function(app, "trimRelease")

    def go(fails, moved="", kind="video"):
        code = funcs + """
const log = []; let menu;
const sysMenu = (t, items) => { menu = items; }, T = s => s, icon = () => '', albumItems = () => [c], clamp = (v, a, b) => Math.min(Math.max(v, a), b);
const AL = { i: 0, all: [c = { id: 'a', kind: '%s' }], open: false }, V = { open: true, items: [{ capture: 'a' }, { capture: 'b' }], i: 0 };
function stopVideo() { log.push('stop'); } function showMedia(i) { log.push('show' + i); } function renderAlbum() {} function toast(m) { log.push('toast'); }
function $(s) { return s === '#trimmer video' ? { pause() {}, removeAttribute() { log.push('trim'); }, load() {} } : null; }
async function api() { log.push('api'); %s if (%s) throw new Error('boom'); }
if (typeof trimRelease === 'undefined') globalThis.trimRelease = () => {};
albumDelete(c);
menu[1].run().then(() => console.log(JSON.stringify(log)));
""" % (kind, moved, "true" if fails else "false")
        code = code.replace("const log = []; let menu;", "var c; const log = []; let menu;")
        return node_run(code)
    log = go(False)
    check("the viewer's video is stopped, then the file asked for", log[:1] == ["stop"] and "api" in log and log.index("stop") < log.index("api"), f"{log}")
    check("  the trimmer's video lets go of the file too", "trim" in log and log.index("trim") < log.index("api"), f"{log}")
    log = go(True)
    check("a refused delete shows the video again", "show0" in log and log.index("show0") > log.index("api"), f"{log}")
    log = go(True, "V.i = 1;")
    check("  but not when another one is on screen by then (it would start that one again)", not any(x.startswith("show") for x in log), f"{log}")
    log = go(True, "", "screenshot")
    check("a screenshot stops and shows nothing", "stop" not in log and not any(x.startswith("show") for x in log) and "api" in log, f"{log}")


# ---------------------------------------------------------------- 37. a recording the PC stopped in the middle of
FFMPEG = shutil.which("ffmpeg") or next(iter(glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "*", "bin", "ffmpeg.exe"))), None)
CAPTURED = {}


def ffmpeg_ok(path, frames=10):
    """ffmpeg reads it to the end and gets at least this many pictures (what is cut off at the end only gives a warning)."""
    r = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-f", "null", "-"], capture_output=True, creationflags=NOWIN)
    count = subprocess.run([FFMPEG, "-hide_banner", "-i", path, "-f", "null", "-"], capture_output=True, text=True, creationflags=NOWIN).stderr
    got = re.findall(r"frame=\s*(\d+)", count)
    return r.returncode == 0 and bool(got) and int(got[-1]) >= frames


def streams(path):
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", path], capture_output=True, text=True, creationflags=NOWIN).stderr
    return {"video": "Video:" in r, "audio": "Audio:" in r}


@part("37. A recording is written so it plays up to a crash, and its notes are kept")
def recording_start():
    data = tempfile.mkdtemp(dir=TMP)
    load, store = jstore(data)

    class Proc:
        stdin, stdout = None, iter([b"progress=continue\n", b"out_time_us=500000\n"])

        def __init__(self, args, **kw):
            CAPTURED["args"] = args
    audio = {}

    def speaker(path, stop, info, sink=None):
        info.update(rate=48000, channels=2, align=4, format="s16le", start=time.time())
        stop.wait(5)
    fake = types.SimpleNamespace(Popen=Proc, PIPE=-1, DEVNULL=-3, CREATE_NO_WINDOW=NOWIN)
    ns = cut(["start_recording", "record_note", "RECORD"], CAPTURES=os.path.join(data, "captures"), ffmpeg_path=lambda: "ffmpeg.exe",
             video_encoder=lambda f: ("libx264", ["-preset", "ultrafast", "-g", "30"]), speaker_audio=speaker, subprocess=fake, load=load, store=store,
             queue_extra=NOTHING, end_with_helper=lambda proc: CAPTURED.update(tied=proc))
    ns["start_recording"]("game1")
    args = CAPTURED["args"]
    flags = args[args.index("-movflags") + 1] if "-movflags" in args else ""
    check("the video is written in pieces (fragmented mp4)", "frag_keyframe" in flags and "empty_moov" in flags and args.index("-movflags") < len(args) - 2, f"{flags}")
    check("  no piece is longer than 10 s, whatever the encoder's keyframes", "-frag_duration" in args and args[args.index("-frag_duration") + 1] == "10000000", f"{args}")
    check("  and each piece is on disk at once (not kept back until 256 KB have come)", "-flush_packets" in args and args[args.index("-flush_packets") + 1] == "1", f"{args}")
    check("the recorder is tied to the helper, so it never goes on recording alone", CAPTURED.get("tied") is ns["RECORD"]["proc"] and CAPTURED.get("tied") is not None)
    deadline = time.time() + 3
    while time.time() < deadline and not (load("recording.json", {}).get("video_start")):
        time.sleep(0.05)
    note = load("recording.json", {})
    check("recording.json names the video, the sound file and the sound's format", note.get("entry", {}).get("file", "").endswith(".mp4") and note.get("raw", "").endswith(".raw")
          and note.get("info", {}).get("rate") == 48000 and note["info"].get("format") == "s16le", f"{note}")
    check("  and when the first picture came, which lines the sound up", bool(note.get("video_start")), f"{note}")
    ns["RECORD"]["entry"] = None
    ns["record_note"]({"id": "x"}, {"file": "x.raw", "info": {}, "video_start": 0})
    check("a recording already stopped writes no note", load("recording.json", {}).get("entry", {}).get("id") != "x")
    ns["RECORD"]["audio"]["stop"].set()


def crash_file(path, seconds=2.0):
    """A recording of the app's own kind (the arguments start_recording gave ffmpeg, with a test picture for the screen) that
    the PC dies in: the process is killed in the middle."""
    args = list(CAPTURED["args"])
    args[0] = FFMPEG
    args[args.index("-i") + 1] = "testsrc=size=320x240:rate=30"
    args[-1] = path
    i = args.index("-progress")
    del args[i:i + 2]
    p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
    time.sleep(seconds)
    p.kill()
    p.wait()


def recover(ns, load, ffmpeg):
    """record_recover as the helper's start calls it: with the note as it is now, and now as the start of the run. (The one
    before took no note: it read the file itself, 20 s later.)"""
    note = load("recording.json", None)
    try:
        ns["record_recover"](ffmpeg, note, time.time() + 1)
    except TypeError:
        ns["record_recover"](ffmpeg)


SILENCE = bytes(48000 * 4 * 2)  # two seconds, as s16le stereo


@part("37. A recording that was cut off is found at the next start, with its sound")
def recording_recover():
    if not FFMPEG or "args" not in CAPTURED:
        print("  (no ffmpeg on this PC, or the part before it didn't run: skipped)")
        return
    data = tempfile.mkdtemp(dir=TMP)
    caps = os.path.join(data, "captures")
    os.makedirs(caps)
    load, store = jstore(data)
    video = os.path.join(caps, "own-5.mp4")
    crash_file(video)
    plain = open(video, "rb").read()
    check("what a cut-off recording leaves on disk plays", ffmpeg_ok(video), "")
    check("  and is in pieces, no whole mp4 yet", b"moof" in plain)
    start = time.time() - 2
    raw = os.path.join(caps, "own-5.raw")
    with open(raw, "wb") as f:
        f.write(bytes(48000 * 4 * 2))  # two seconds of silence
    leftover = os.path.join(caps, "own-4.raw"), os.path.join(caps, "own-4.mp4.joined.mp4")
    for p in leftover:
        open(p, "wb").write(b"x")
    store("recording.json", {"entry": {"id": "own-5", "kind": "video", "file": "own-5.mp4", "created": start, "game": "game1", "duration": 0}, "raw": "own-5.raw",
                             "info": {"rate": 48000, "channels": 2, "align": 4, "format": "s16le", "start": start}, "video_start": start + 0.1})
    ns = cut(["record_recover", "add_sound", "add_capture", "RECORD"], DATA=data, CAPTURES=caps, load=load, store=store)
    recover(ns, load, FFMPEG)
    listed = load("captures.json", [])
    check("it is in the Album", [e["id"] for e in listed] == ["own-5"] and listed[0]["duration"] > 0, f"{listed}")
    done = open(video, "rb").read()
    check("  as an ordinary mp4 that plays", ffmpeg_ok(video) and b"moof" not in done and b"mvex" not in done)
    check("  with its sound", streams(video)["audio"] and streams(video)["video"], f"{streams(video)}")
    check("  and the notes, the sound file and the other left-over files are gone", not os.path.exists(os.path.join(data, "recording.json")) and not os.path.exists(raw)
          and not any(os.path.exists(p) for p in leftover), f"{os.listdir(caps)}")
    recover(ns, load, FFMPEG)
    check("a second start adds nothing again", len(load("captures.json", [])) == 1)
    # a note whose video is in the Album already (the stop got as far as add_capture, and only the note stayed)
    store("recording.json", {"entry": {"id": "own-5", "file": "own-5.mp4", "created": start}, "raw": "own-5.raw", "info": {}, "video_start": 0})
    before = open(video, "rb").read()
    recover(ns, load, FFMPEG)
    check("a video already in the Album is not added twice", len(load("captures.json", [])) == 1)
    check("  and keeps its sound: it is not put through the recorder again", streams(video)["audio"] and open(video, "rb").read() == before, f"{streams(video)}")
    check("  its note is gone", not os.path.exists(os.path.join(data, "recording.json")))
    # the stop got as far as the sound, but not into the Album: finished again, and the sound it has stays
    store("captures.json", [])
    store("recording.json", {"entry": {"id": "own-5", "kind": "video", "file": "own-5.mp4", "created": start}, "raw": "own-5.raw", "info": {}, "video_start": 0})
    recover(ns, load, FFMPEG)
    check("a video that has its sound but isn't in the Album goes in with the sound", [e["id"] for e in load("captures.json", [])] == ["own-5"] and streams(video)["audio"], f"{streams(video)}")
    # no recorder yet: the note stays for the next start
    store("recording.json", {"entry": {"id": "own-6", "file": "own-6.mp4", "created": start}, "raw": "own-6.raw", "info": {}, "video_start": 0})
    recover(ns, load, None)
    check("without ffmpeg the note is kept for the next start", os.path.exists(os.path.join(data, "recording.json")))
    # a note that is not what the app writes: nothing breaks, and it is cleared away
    store("recording.json", {"entry": {"id": "own-9", "file": 5, "created": "x"}, "raw": 7, "info": [1], "video_start": "soon"})
    recover(ns, load, FFMPEG)
    check("a note that makes no sense is cleared away", not os.path.exists(os.path.join(data, "recording.json")) and len(load("captures.json", [])) == 1)
    # cut off before the first piece was written: the file is there, with no picture in it
    empty = os.path.join(caps, "own-3.mp4")
    crash_file(empty)
    whole = open(empty, "rb").read()
    open(empty, "wb").write(whole[:whole.index(b"moof") - 4])
    store("recording.json", {"entry": {"id": "own-3", "kind": "video", "file": "own-3.mp4", "created": start}, "raw": "own-3.raw", "info": {}, "video_start": 0})
    recover(ns, load, FFMPEG)
    check("a recording cut off before its first piece is not put in the Album as a video of nothing", [e["id"] for e in load("captures.json", [])] == ["own-5"]
          and not os.path.exists(empty) and not os.path.exists(os.path.join(data, "recording.json")), f"{load('captures.json', [])} {os.listdir(caps)}")


@part("37. A recording begun right after the start, and a recorder that is still running")
def recording_meanwhile():
    if not FFMPEG or "args" not in CAPTURED:
        print("  (no ffmpeg on this PC, or the part before it didn't run: skipped)")
        return
    data = tempfile.mkdtemp(dir=TMP)
    caps = os.path.join(data, "captures")
    os.makedirs(caps)
    load, store = jstore(data)
    old_video, old_raw = os.path.join(caps, "own-5.mp4"), os.path.join(caps, "own-5.raw")
    crash_file(old_video)
    open(old_raw, "wb").write(SILENCE)
    start = time.time() - 2
    old_note = {"entry": {"id": "own-5", "kind": "video", "file": "own-5.mp4", "created": start, "game": "game1", "duration": 0}, "raw": "own-5.raw",
                "info": {"rate": 48000, "channels": 2, "align": 4, "format": "s16le", "start": start}, "video_start": start + 0.1}
    store("recording.json", old_note)
    ns = cut(["record_recover", "add_sound", "add_capture", "RECORD"], DATA=data, CAPTURES=caps, load=load, store=store)
    # the helper starts (it reads the note), and inside its first 20 s a new recording begins: its note replaces the old one
    since = time.time()
    time.sleep(0.05)
    new_note = {"entry": {"id": "own-8", "kind": "video", "file": "own-8.mp4", "created": time.time()}, "raw": "own-8.raw", "info": {}, "video_start": 0}
    store("recording.json", new_note)
    mine = os.path.join(caps, "own-8.raw"), os.path.join(caps, "own-8.mp4.joined.mp4")  # (closed for a moment between two steps of its stop)
    for p in mine:
        open(p, "wb").write(b"x")
    try:
        ns["record_recover"](FFMPEG, old_note, since)
    except TypeError:
        ns["record_recover"](FFMPEG)  # (the one before: it reads the file 20 s on, and finds the new recording's note)
    check("the video of the run before is still found, with its sound", [e["id"] for e in load("captures.json", [])] == ["own-5"] and streams(old_video)["audio"], f"{load('captures.json', [])}")
    check("the new recording keeps its note", load("recording.json", {}).get("entry", {}).get("id") == "own-8", f"{load('recording.json', None)}")
    check("  and its sound and joined files", all(os.path.exists(p) for p in mine), f"{os.listdir(caps)}")
    check("  while the old sound file is gone", not os.path.exists(old_raw))

    # a recorder of the run before that is still writing the video (it was not tied to the helper then)
    data = tempfile.mkdtemp(dir=TMP)
    caps = os.path.join(data, "captures")
    os.makedirs(caps)
    load, store = jstore(data)
    video, raw = os.path.join(caps, "own-5.mp4"), os.path.join(caps, "own-5.raw")
    args = list(CAPTURED["args"])
    args[0] = FFMPEG
    args[args.index("-i") + 1] = "testsrc=size=320x240:rate=30"
    args[args.index("-i"):args.index("-i")] = ["-re"]
    args[-1] = video
    del args[args.index("-progress"):args.index("-progress") + 2]
    writer = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
    try:
        time.sleep(2.5)
        open(raw, "wb").write(SILENCE)
        store("recording.json", old_note)
        ns = cut(["record_recover", "add_sound", "add_capture", "RECORD"], DATA=data, CAPTURES=caps, load=load, store=store)
        recover(ns, load, FFMPEG)
        check("a video its recorder is still writing is left for the next start: not in the Album half done", load("captures.json", []) == [], f"{load('captures.json', [])}")
        check("  with its note and its sound kept", os.path.exists(os.path.join(data, "recording.json")) and os.path.exists(raw), f"{os.listdir(caps)}")
    finally:
        writer.kill()
        writer.wait()
    recover(ns, load, FFMPEG)
    check("once the recorder is gone it goes in, with its sound", [e["id"] for e in load("captures.json", [])] == ["own-5"] and streams(video)["audio"] and ffmpeg_ok(video), f"{load('captures.json', [])}")


def running(pid):
    import ctypes
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = ctypes.c_void_p
    h = k32.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not h:
        return False
    try:
        return k32.WaitForSingleObject(ctypes.c_void_p(h), 0) == 258  # WAIT_TIMEOUT: not ended
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


@part("37. A helper that dies takes its recorder with it")
def recorder_tied():
    if not FFMPEG or "args" not in CAPTURED:
        print("  (no ffmpeg on this PC, or the part before it didn't run: skipped)")
        return
    source = open(SERVER, encoding="utf-8").read()
    tied = "end_with_helper(" in ast.get_source_segment(source, NAMES["start_recording"])
    video = os.path.join(tempfile.mkdtemp(dir=TMP), "own-2.mp4")
    args = list(CAPTURED["args"])
    args[0] = FFMPEG
    args[args.index("-i") + 1] = "testsrc=size=320x240:rate=30"
    args[args.index("-i"):args.index("-i")] = ["-re"]
    args[-1] = video
    del args[args.index("-progress"):args.index("-progress") + 2]
    # a stand-in for the helper: it starts the recorder the way start_recording does, and is then killed (a crash, End task)
    code = "import os, subprocess, sys, time\n" + "\n".join(ast.get_source_segment(source, NAMES[n]) for n in ("_REPLAY_JOB", "end_with_helper")) + f"""
p = subprocess.Popen({args!r}, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags={NOWIN})
if {tied!r}:
    end_with_helper(p)
print(p.pid, flush=True)
time.sleep(60)
"""
    helper = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, creationflags=NOWIN)
    pid = int(helper.stdout.readline())
    try:
        time.sleep(2.5)
        alive = running(pid)
        helper.kill()
        helper.wait()
        deadline = time.time() + 5
        while running(pid) and time.time() < deadline:
            time.sleep(0.1)
        check("the recorder was recording, and stopped when the helper was killed", alive and not running(pid))
        check("  what it had written plays", os.path.isfile(video) and ffmpeg_ok(video))
    finally:
        helper.kill()
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=NOWIN)


@part("37. Stopping a recording always leaves an ordinary mp4")
def recording_stop():
    if not FFMPEG or "args" not in CAPTURED:
        print("  (no ffmpeg on this PC, or the part before it didn't run: skipped)")
        return
    data = tempfile.mkdtemp(dir=TMP)
    caps = os.path.join(data, "captures")
    os.makedirs(caps)
    load, store = jstore(data)
    video = os.path.join(caps, "own-7.mp4")
    crash_file(video)  # (as ffmpeg leaves it when it is told to stop: in pieces)
    store("recording.json", {"entry": {"id": "own-7"}})

    class Proc:
        stdin = types.SimpleNamespace(write=NOTHING, close=NOTHING)
        wait = NOTHING
        kill = NOTHING
    audio = {"stop": threading.Event(), "thread": threading.Thread(target=NOTHING), "file": os.path.join(caps, "own-7.raw"), "info": {}, "video_start": 0.0}
    audio["thread"].start()  # (no sound came: the speakers were silent, or there was no way to listen)
    seen = []
    real = types.SimpleNamespace(**{k: getattr(subprocess, k) for k in ("PIPE", "DEVNULL", "TimeoutExpired", "SubprocessError")}, CREATE_NO_WINDOW=NOWIN,
                                 run=lambda args, **kw: (seen.append((args, kw)), subprocess.run(args, **kw))[1])
    ns = cut(["stop_recording", "add_sound", "add_capture", "RECORD"], DATA=data, CAPTURES=caps, load=load, store=store, ffmpeg_path=lambda: FFMPEG, subprocess=real)
    ns["RECORD"].update(proc=Proc(), entry={"id": "own-7", "kind": "video", "file": "own-7.mp4", "created": time.time() - 2, "duration": 0}, audio=audio)
    ns["stop_recording"]()
    done = open(video, "rb").read()
    check("a recording without sound is written as an ordinary mp4 too", ffmpeg_ok(video) and b"moof" not in done and b"mvex" not in done)
    check("  in one pass over the file (the index is not moved to the front: a second pass over several GB)", len(seen) == 1 and "+faststart" not in seen[0][0], f"{[a for a, k in seen]}")
    check("  it is in the Album", [e["id"] for e in load("captures.json", [])] == ["own-7"])
    check("  and the note of it is gone", not os.path.exists(os.path.join(data, "recording.json")))


# ---------------------------------------------------------------- 32. Bluetooth off
@part("32. Quick Access: Bluetooth off asks twice")
def bluetooth_off():
    text = open(os.path.join(TREE, "app", "quickaccess.js"), encoding="utf-8").read().replace("\r\n", "\n")
    start = text.index("{ ic: 'bluetooth', label: T('Bluetooth is on')")
    row = text[start:text.index(", ...(SP.qa?.bt || [])", start)]
    code = """const calls = [], SP = { confirm: null }, T = (s, o) => s.replace(/\\{(\\w+)\\}/g, (m, k) => o[k]), btn = b => b.toUpperCase();
const btRadio = on => calls.push('radio ' + on), renderSys = () => calls.push('render');
const make = () => (%s);
const out = []; make().run(); out.push([...calls], make().sub);
make().run(); out.push([...calls]);
console.log(JSON.stringify(out));""" % row
    first, sub, second = (lambda o: (o[0], o[1], o[2]))(node_run(code))
    check("the first press turns nothing off", "radio false" not in first, f"{first}")
    check("  and says to press again", "again" in sub and "Bluetooth controllers" in sub, f"{sub}")
    check("the second press turns Bluetooth off", second.count("radio false") == 1, f"{second}")


# ---------------------------------------------------------------- 43. sleep on a PC that only has Modern Standby
@part("43. Sleep: the screen goes off when Windows refuses to sleep")
def sleep_press():
    def run(answer, standby=1):
        seen = []

        class Fn:
            def __init__(self, name):
                self.name = name

            def __call__(self, *a):
                seen.append((self.name, a))
                if self.name == "GetPwrCapabilities":  # (old trees never ask)
                    a[0].raw = bytes(20) + bytes([standby]) + bytes(55)
                return answer if self.name == "SetSuspendState" else 1

        class Dll:
            def __getattr__(self, name):
                fn = Fn(name)
                object.__setattr__(self, name, fn)
                return fn
        fake = types.SimpleNamespace(WinDLL=lambda name: Dll(), c_ubyte=int, c_void_p=int, c_uint=int, c_size_t=int, c_ssize_t=int,
                                     create_string_buffer=lambda n: types.SimpleNamespace(raw=bytes(n)))
        timer = types.SimpleNamespace(Timer=lambda t, fn: types.SimpleNamespace(start=fn))
        ns = cut(["system_power"], threading=timer, frontend_window=lambda: 777, SYSTEM32="C:/Windows/System32")
        real = sys.modules.get("ctypes")
        sys.modules["ctypes"] = fake  # (system_power imports it inside: this PC must not really sleep)
        try:
            ns["system_power"]("sleep")
        finally:
            sys.modules["ctypes"] = real
        return seen
    seen = run(1)
    check("a PC that sleeps is only asked to sleep", [s[0] for s in seen] == ["SetSuspendState"] and seen[0][1] == (False, False, False), f"{seen}")
    seen = run(0)
    check("a Modern Standby PC that refuses has its screen turned off (SC_MONITORPOWER, off) on the app's window", ("PostMessageW", (777, 0x0112, 0xF170, 2)) in seen, f"{seen}")
    seen = run(0, standby=0)
    check("any other PC that refuses keeps its screen on (a controller couldn't wake a dark one)", "PostMessageW" not in [s[0] for s in seen] and seen[0][0] == "SetSuspendState", f"{seen}")


# ---------------------------------------------------------------- 46. PIN after Exit
@part("46. The profile PIN is asked again once the window has been closed")
def pin_lock():
    state = {"busy": ""}
    ping = [time.time()]
    ns = cut(["pin_relock", "PIN_GONE"], PROFILE={"id": "p1"}, PIN_OPEN={"p1"}, LAST_PING=ping, has_pin=lambda pid: pid == "p1", busy_with=lambda: state["busy"])
    relock, opened = ns["pin_relock"], ns["PIN_OPEN"]
    relock(0)
    check("one look without a window is not enough", "p1" in opened)
    relock(12345)
    relock(0)
    check("a window seen in between starts the count again", "p1" in opened)
    ping[0] = time.time() - 60
    relock(0)
    relock(0)
    check("two looks in a row, with no page asking for a while, lock it", "p1" not in opened)
    opened.add("p1")
    ping[0] = time.time()
    for _ in range(4):
        relock(0)
    check("a page that still asks (a browser tab, no window) keeps it open", "p1" in opened)
    ping[0] = time.time() - 60
    state["busy"] = "game"
    for _ in range(4):
        relock(0)
    check("a game running keeps it open", "p1" in opened)
    state["busy"] = ""
    ns["PROFILE"]["id"] = "p2"
    opened.add("p2")
    for _ in range(4):
        relock(0)
    check("a profile without a PIN is left alone", "p2" in opened)


# ---------------------------------------------------------------- 39. README
@part("39. README names the automatic Windows sign-in")
def readme():
    text = open(os.path.join(TREE, "README.md"), encoding="utf-8").read()
    box = text[text.index("What it changes on your PC"):]
    box = box[:box.index("</details>")]
    check("it lists the option, off unless turned on, with the password and administrator permission", "automatically" in box and "password" in box and "administrator" in box and "off unless" in box)
    check("  and says Uninstall doesn't turn it off", "does not turn automatic sign-in off" in box)


# ---------------------------------------------------------------- 19. release checks
@part("19. The release stops while a list doesn't match its files")
def release_lists():
    path = os.path.join(TREE, "tools", "release.py")
    ns = cut(["check_lists", "run"], source=index(path), path=path, ROOT=os.path.join(TMP, "copy"))
    check("release.py checks the language list and the add-on list", "check_lists" in ns and "check_lists()" in open(path, encoding="utf-8").read().split("def main")[1])
    copy = os.path.join(TMP, "copy")
    os.makedirs(os.path.join(copy, "tools"))
    for name in ("lang_packs.py", "addon_store.py"):
        shutil.copy(os.path.join(TREE, "tools", name), os.path.join(copy, "tools"))
    for folder in ("lang-packs", "lang", "addon-store", os.path.join("app", "addons")):
        shutil.copytree(os.path.join(TREE, folder), os.path.join(copy, folder))
    ns["check_lists"]()
    check("lists that match their files pass", True)
    pack = sorted(glob.glob(os.path.join(copy, "lang-packs", "*.json")))
    pack = [p for p in pack if not p.endswith("languages.json")][0]
    with open(pack, "ab") as f:
        f.write(b"        ")  # (8 bytes more than the list says: what the licence commit did)
    try:
        ns["check_lists"]()
        stopped = ""
    except SystemExit as e:
        stopped = str(e.code)
    check("a language file that is 8 bytes off the list stops it", "lang_packs.py" in stopped, f"{stopped[:100]}")


shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(FAILED)} failed" if FAILED else "\nAll passed")
sys.exit(bool(FAILED))
