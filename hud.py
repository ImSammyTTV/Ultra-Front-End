"""On-screen performance display: a see-through, click-through layer over the game, Off, Compact, Bar or Detailed.

CPU, memory and GPU come from Windows' own performance counters, the battery from Windows' power status. FPS and frame
times come from Windows' graphics events (ETW), read here as they happen: each present of the game in front is counted,
without touching the game. Reading them needs Windows' permission (Performance Log Users, or an administrator); without
it those lines show "--". Temperatures, fan speeds and the CPU's and GPU's power aren't shown, because Windows has no
standard way to read them. It won't draw over a game in true exclusive fullscreen.
"""
import ctypes
import ctypes.wintypes as W
import os
import re
import struct
import subprocess
import sys
import threading
import time
import uuid
from collections import deque

MODES = ["off", "compact", "bar", "detailed"]
ALIASES = {"full": "detailed"}  # the old name of the detailed panel, still in older hud.json files
STATS = {"cpu": 0.0, "cores": [], "mhz": [], "gpu": None, "vram": None, "ram": 0.0, "ram_total": 0.0, "battery": None}
MODE = ["off"]
LOOK = [lambda: {}]  # the helper's: {"size": the HUD's scale, "place": where it goes}
BATTERY = [lambda: None]  # the helper's: this PC's battery when it should be shown, or None
# The page's accent colour (Settings > General): the helper is told its name, and the panel's highlights use it. These are the
# same colours as --accent-rgb in app/styles.css; blue, the default, is also what an unknown or missing name gives.
ACCENTS = {"blue": (56, 189, 248), "violet": (167, 139, 250), "emerald": (52, 211, 153), "amber": (251, 191, 36), "rose": (251, 113, 133), "ice": (226, 236, 255), "graphite": (148, 160, 178)}
ACCENT = ["blue"]


def mode_of(name):
    name = ALIASES.get(name, name) if isinstance(name, str) else None
    return name if name in MODES else "off"


def accent_set(name):
    ACCENT[0] = name if isinstance(name, str) and name in ACCENTS else "blue"


def accent_rgba():
    return ACCENTS.get(ACCENT[0], ACCENTS["blue"]) + (255,)
# Words on the panel: the helper puts its own T here, so they follow the page's language (English when run alone)
T = lambda text, **values: re.sub(r"\{(\w+)\}", lambda m: str(values[m[1]]) if m[1] in values else m[0], text)


class _Value(ctypes.Structure):
    _fields_ = [("status", W.DWORD), ("value", ctypes.c_double)]


class _Item(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar_p), ("data", _Value)]


class _Memory(ctypes.Structure):
    _fields_ = [("length", W.DWORD), ("load", W.DWORD), ("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("page", ctypes.c_ulonglong),
                ("pagefree", ctypes.c_ulonglong), ("virtual", ctypes.c_ulonglong), ("virtualfree", ctypes.c_ulonglong), ("extended", ctypes.c_ulonglong)]


def _counters(pdh, query, handle):
    size, count = W.DWORD(0), W.DWORD(0)
    pdh.PdhGetFormattedCounterArrayW(handle, 0x200 | 0x8000, ctypes.byref(size), ctypes.byref(count), None)  # double, no cap at 100
    if not size.value:
        return {}
    buf = ctypes.create_string_buffer(size.value)
    if pdh.PdhGetFormattedCounterArrayW(handle, 0x200 | 0x8000, ctypes.byref(size), ctypes.byref(count), buf):
        return {}
    items = ctypes.cast(buf, ctypes.POINTER(_Item))
    return {items[i].name: items[i].data.value for i in range(count.value) if items[i].data.status in (0, 1)}


def _sample_loop(should_show):
    """Once a second while the display is over a game: one query for every counter. Each logical core's load is Windows'
    % Processor Utility (Task Manager's figure) and its clock is its rated frequency times its % Processor Performance,
    which is how Task Manager works out the speed it shows."""
    pdh = ctypes.WinDLL("pdh")
    pdh.PdhOpenQueryW.argtypes = [ctypes.c_wchar_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p)]
    pdh.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p)]
    pdh.PdhCollectQueryData.argtypes = pdh.PdhCloseQuery.argtypes = [ctypes.c_void_p]
    pdh.PdhGetFormattedCounterArrayW.argtypes = [ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.POINTER(W.DWORD), ctypes.c_void_p]
    query, handles, opened = None, {}, 0.0
    while True:
        if MODE[0] == "off" or not should_show():
            time.sleep(0.5)
            continue
        if not query or time.time() - opened > 20:  # games add new GPU counters as they start
            if query:
                pdh.PdhCloseQuery(query)
            q = ctypes.c_void_p()
            pdh.PdhOpenQueryW(None, 0, ctypes.byref(q))
            query, handles, opened = q, {}, time.time()
            for key, path in (("util", r"\Processor Information(*)\% Processor Utility"), ("freq", r"\Processor Information(*)\Processor Frequency"),
                              ("perf", r"\Processor Information(*)\% Processor Performance"), ("gpu", r"\GPU Engine(*engtype_3D)\Utilization Percentage"),
                              ("vram", r"\GPU Adapter Memory(*)\Dedicated Usage")):
                h = ctypes.c_void_p()
                if pdh.PdhAddEnglishCounterW(query, path, 0, ctypes.byref(h)) == 0:
                    handles[key] = h
            if "util" not in handles:  # an older Windows: plain processor time
                h = ctypes.c_void_p()
                if pdh.PdhAddEnglishCounterW(query, r"\Processor(*)\% Processor Time", 0, ctypes.byref(h)) == 0:
                    handles["util"] = h
            pdh.PdhCollectQueryData(query)
            time.sleep(0.5)
        pdh.PdhCollectQueryData(query)
        get = lambda key: _counters(pdh, query, handles[key]) if key in handles else {}
        cpu, freq, perf = get("util"), get("freq"), get("perf")
        cores = sorted((k for k in cpu if "_" not in k), key=lambda k: [int(n) for n in re.findall(r"\d+", k)])  # "0,7" (group, core), or "7"
        STATS["cpu"] = min(100.0, cpu.get("_Total", 0.0))
        STATS["cores"] = [min(100.0, cpu[k]) for k in cores]
        STATS["mhz"] = [freq[k] * perf[k] / 100 for k in cores] if all(k in freq and k in perf for k in cores) else []
        adapters = {}
        for name, value in get("gpu").items():
            m = re.search(r"luid_\w+?_phys", name)
            if m:
                adapters[m.group(0)] = adapters.get(m.group(0), 0.0) + value
        STATS["gpu"] = min(100.0, max(adapters.values(), default=0.0)) if "gpu" in handles else None  # None: "--"
        memory = get("vram")  # each graphics adapter's own memory in use, by every program: Task Manager's Dedicated GPU memory
        STATS["vram"] = max(memory.values()) / 2 ** 30 if memory else None
        m = _Memory()
        m.length = ctypes.sizeof(m)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        STATS["ram"], STATS["ram_total"] = (m.total - m.free) / 2 ** 30, m.total / 2 ** 30
        try:
            STATS["battery"] = BATTERY[0]()
        except Exception:
            STATS["battery"] = None
        time.sleep(1)


# ---------- frames: Windows' graphics events, read by the app itself (ETW, real time) ----------
# Each present is counted once, from the first of these that reports it for the game's process: DXGI's Present start (42;
# 55 for multiplane overlay presents), for Direct3D 10, 11 and 12, or Direct3D 9's (1), the moment the game calls Present;
# or for a process that sends neither (OpenGL, Vulkan), the graphics kernel's Present (184), logged as the frame is handed
# to Windows. While a process sends DXGI or Direct3D 9 events its kernel events are ignored, so no frame counts twice; two
# seconds without them and its kernel events count again. DXGI's test presents (DXGI_PRESENT_TEST, which show nothing) aren't
# frames, so they're skipped. A pause (another window in front, a new session) never counts as one long frame.
SESSION = "UltraFrontEndHud"  # the app's own; one left behind by a crash is stopped and started afresh
PROVIDERS = (("ca11c036-0102-4a2d-a6ad-f03cfed5d3c9", 0x2, (42, 55)),  # Microsoft-Windows-DXGI, keyword Events
             ("783aca0a-790e-4d7f-8451-aa850511c6b9", 0x2, (1,)),  # Microsoft-Windows-D3D9, keyword Events
             ("802ec45a-1e99-4b83-9920-87c98277ba9d", 0x8000000, (184,)))  # Microsoft-Windows-DxgKrnl, keyword Present
KERNEL, DXGI = 0x802ec45a, 0xca11c036  # the first part of DxgKrnl's and DXGI's ids, which is all the callback compares
TIMES = deque(maxlen=20000)  # (when in seconds, milliseconds since the previous present) of the game in front
FRAMES = {"pid": 0, "state": "off", "errors": 0}  # pid: whose frames are wanted; state: off, on, denied or failed
_CUR = {"pid": 0, "runtime": 0.0, "last": 0.0, "count": 0}  # the process being counted (runtime: its last DXGI or D3D9 present)
_HEAD = struct.Struct("<4xH6xIqI")  # EVENT_RECORD's header: Flags, ProcessId, TimeStamp, the first part of ProviderId
_USER = struct.Struct("<H8xQ")  # from UserDataLength: it, then (past ExtendedData) the UserData pointer
_FREQ = [0]


class _Guid(ctypes.Structure):
    _fields_ = [("b", ctypes.c_ubyte * 16)]


class _Wnode(ctypes.Structure):
    _fields_ = [("BufferSize", W.ULONG), ("ProviderId", W.ULONG), ("HistoricalContext", ctypes.c_uint64), ("TimeStamp", ctypes.c_int64),
                ("Guid", _Guid), ("ClientContext", W.ULONG), ("Flags", W.ULONG)]


class _Props(ctypes.Structure):  # EVENT_TRACE_PROPERTIES, with room for the session's name after it
    _fields_ = [("Wnode", _Wnode), ("BufferSize", W.ULONG), ("MinimumBuffers", W.ULONG), ("MaximumBuffers", W.ULONG), ("MaximumFileSize", W.ULONG),
                ("LogFileMode", W.ULONG), ("FlushTimer", W.ULONG), ("EnableFlags", W.ULONG), ("AgeLimit", W.LONG), ("NumberOfBuffers", W.ULONG),
                ("FreeBuffers", W.ULONG), ("EventsLost", W.ULONG), ("BuffersWritten", W.ULONG), ("LogBuffersLost", W.ULONG), ("RealTimeBuffersLost", W.ULONG),
                ("LoggerThreadId", W.HANDLE), ("LogFileNameOffset", W.ULONG), ("LoggerNameOffset", W.ULONG), ("name", ctypes.c_wchar * 64)]


class _Filter(ctypes.Structure):  # EVENT_FILTER_DESCRIPTOR
    _fields_ = [("Ptr", ctypes.c_uint64), ("Size", W.ULONG), ("Type", W.ULONG)]


class _Params(ctypes.Structure):  # ENABLE_TRACE_PARAMETERS
    _fields_ = [("Version", W.ULONG), ("EnableProperty", W.ULONG), ("ControlFlags", W.ULONG), ("SourceId", _Guid),
                ("EnableFilterDesc", ctypes.POINTER(_Filter)), ("FilterDescCount", W.ULONG)]


class _Zone(ctypes.Structure):  # TIME_ZONE_INFORMATION
    _fields_ = [("Bias", W.LONG), ("StandardName", W.WCHAR * 32), ("StandardDate", W.WORD * 8), ("StandardBias", W.LONG),
                ("DaylightName", W.WCHAR * 32), ("DaylightDate", W.WORD * 8), ("DaylightBias", W.LONG)]


class _LogHeader(ctypes.Structure):  # TRACE_LOGFILE_HEADER
    _fields_ = [("BufferSize", W.ULONG), ("Version", W.ULONG), ("ProviderVersion", W.ULONG), ("NumberOfProcessors", W.ULONG), ("EndTime", ctypes.c_int64),
                ("TimerResolution", W.ULONG), ("MaximumFileSize", W.ULONG), ("LogFileMode", W.ULONG), ("BuffersWritten", W.ULONG), ("LogInstanceGuid", _Guid),
                ("LoggerName", ctypes.c_void_p), ("LogFileName", ctypes.c_void_p), ("TimeZone", _Zone), ("BootTime", ctypes.c_int64), ("PerfFreq", ctypes.c_int64),
                ("StartTime", ctypes.c_int64), ("ReservedFlags", W.ULONG), ("BuffersLost", W.ULONG)]


class _Trace(ctypes.Structure):  # EVENT_TRACE
    _fields_ = [("Header", ctypes.c_ubyte * 48), ("InstanceId", W.ULONG), ("ParentInstanceId", W.ULONG), ("ParentGuid", _Guid),
                ("MofData", ctypes.c_void_p), ("MofLength", W.ULONG), ("ClientContext", W.ULONG)]


_EVENT = ctypes.WINFUNCTYPE(None, ctypes.c_void_p)


class _Logfile(ctypes.Structure):  # EVENT_TRACE_LOGFILEW
    _fields_ = [("LogFileName", ctypes.c_wchar_p), ("LoggerName", ctypes.c_wchar_p), ("CurrentTime", ctypes.c_int64), ("BuffersRead", W.ULONG),
                ("ProcessTraceMode", W.ULONG), ("CurrentEvent", _Trace), ("LogfileHeader", _LogHeader), ("BufferCallback", ctypes.c_void_p),
                ("BufferSize", W.ULONG), ("Filled", W.ULONG), ("EventsLost", W.ULONG), ("EventRecordCallback", _EVENT), ("IsKernelTrace", W.ULONG),
                ("Context", ctypes.c_void_p)]


def _afresh(pid):
    _CUR.update(pid=pid, runtime=0.0, last=0.0, count=0)
    TIMES.clear()


def _test_present(rec, flags):
    """A DXGI Present start's Flags (after the swap chain pointer: 4 bytes from a 32-bit process, else 8) has DXGI_PRESENT_TEST."""
    size, data = _USER.unpack(ctypes.string_at(rec + 86, 18))
    ptr = 4 if flags & 0x20 else 8  # EVENT_HEADER_FLAG_32_BIT_HEADER
    return size >= ptr + 4 and bool(struct.unpack("<I", ctypes.string_at(data + ptr, 4))[0] & 1)


def _on_event(rec):
    """Windows calls this for each event, on ProcessTrace's thread: other processes' events go at once, and no error gets out."""
    try:
        flags, pid, ts, provider = _HEAD.unpack(ctypes.string_at(rec, 28))
        if pid != FRAMES["pid"] or not pid:
            return
        cur, t = _CUR, ts / _FREQ[0]
        if cur["pid"] != pid:  # another game in front, or the same one back after a pause: counted afresh
            _afresh(pid)
        if provider == KERNEL:
            if cur["runtime"]:
                if t - cur["runtime"] < 2:
                    return
                _afresh(pid)  # its DXGI or D3D9 presents stopped: its kernel ones count again
        else:
            if provider == DXGI and _test_present(rec, flags):
                return
            if not cur["runtime"]:  # its DXGI or Direct3D 9 events from now on: what its kernel events gave so far goes
                _afresh(pid)
            cur["runtime"] = max(cur["runtime"], t)
        if cur["last"] and t - cur["last"] >= 1:  # a second or more without a frame is a pause: started afresh
            TIMES.clear()
        elif cur["last"] and t > cur["last"]:
            TIMES.append((t, (t - cur["last"]) * 1000))
        cur["last"] = max(cur["last"], t)
        cur["count"] += 1
    except Exception:
        FRAMES["errors"] += 1


_CALLBACK = _EVENT(_on_event)
_ADV = []


def _adv():
    if not _ADV:
        adv = ctypes.WinDLL("advapi32")  # its own copy: the call types set here must not reach other code
        adv.StartTraceW.argtypes = [ctypes.POINTER(ctypes.c_uint64), W.LPCWSTR, ctypes.POINTER(_Props)]
        adv.ControlTraceW.argtypes = [ctypes.c_uint64, W.LPCWSTR, ctypes.POINTER(_Props), W.ULONG]
        adv.EnableTraceEx2.argtypes = [ctypes.c_uint64, ctypes.POINTER(_Guid), W.ULONG, ctypes.c_ubyte, ctypes.c_uint64, ctypes.c_uint64, W.ULONG, ctypes.POINTER(_Params)]
        adv.OpenTraceW.argtypes = [ctypes.POINTER(_Logfile)]
        adv.OpenTraceW.restype = ctypes.c_uint64
        adv.ProcessTrace.argtypes = [ctypes.POINTER(ctypes.c_uint64), W.ULONG, ctypes.c_void_p, ctypes.c_void_p]
        adv.CloseTrace.argtypes = [ctypes.c_uint64]
        freq = ctypes.c_int64()
        ctypes.windll.kernel32.QueryPerformanceFrequency(ctypes.byref(freq))
        _FREQ[0] = freq.value
        _ADV.append(adv)
    return _ADV[0]


def _props():
    p = _Props()
    p.Wnode.BufferSize, p.Wnode.Flags, p.Wnode.ClientContext = ctypes.sizeof(p), 0x20000, 1  # a traced GUID; times from QueryPerformanceCounter
    p.BufferSize, p.MinimumBuffers, p.MaximumBuffers, p.LogFileMode, p.FlushTimer = 16, 2, 8, 0x100, 1  # 16 KB buffers, real time
    p.LoggerNameOffset = _Props.name.offset
    return p


def stop():
    """Ends the session if this process has one: Windows keeps a session going after the program that started it is gone."""
    if FRAMES["state"] == "on":
        _adv().ControlTraceW(0, SESSION, ctypes.byref(_props()), 1)  # EVENT_TRACE_CONTROL_STOP


def _session(should_show, user32):
    """One session: read while the display is on over a game. Returns how it ended: done, denied or failed."""
    adv, handle = _adv(), ctypes.c_uint64()
    code = adv.StartTraceW(ctypes.byref(handle), SESSION, ctypes.byref(_props()))
    if code == 183:  # already there: left by a crash, so stopped and started again
        adv.ControlTraceW(0, SESSION, ctypes.byref(_props()), 1)
        code = adv.StartTraceW(ctypes.byref(handle), SESSION, ctypes.byref(_props()))
    if code:
        return "denied" if code == 5 else "failed"
    trace, thread = None, None
    try:
        for guid, keywords, ids in PROVIDERS:
            ask = struct.pack(f"<?BH{len(ids)}H", True, 0, len(ids), *ids)  # EVENT_FILTER_EVENT_ID: just these events (its exact size)
            only = ctypes.create_string_buffer(ask, len(ask))
            desc = _Filter(ctypes.addressof(only), len(ask), 0x80000200)
            params, provider = _Params(Version=2, EnableFilterDesc=ctypes.pointer(desc), FilterDescCount=1), _Guid()
            ctypes.memmove(ctypes.byref(provider), uuid.UUID(guid).bytes_le, 16)
            code = adv.EnableTraceEx2(handle, ctypes.byref(provider), 1, 4, keywords, 0, 0, ctypes.byref(params))  # enable, up to Information
            if code:
                return "denied" if code == 5 else "failed"
        log = _Logfile(LoggerName=SESSION, ProcessTraceMode=0x10001100, EventRecordCallback=_CALLBACK)  # real time, event records, raw times
        trace = adv.OpenTraceW(ctypes.byref(log))
        if trace == 0xFFFFFFFFFFFFFFFF:
            trace = None
            return "failed"
        handles = (ctypes.c_uint64 * 1)(trace)
        thread = threading.Thread(target=adv.ProcessTrace, args=(handles, 1, None, None), daemon=True)
        FRAMES.update(state="on", errors=0)
        thread.start()
        hidden = 0.0
        while thread.is_alive():
            time.sleep(0.25)
            p = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(p))
            p.value = _own_drawer(p.value) or p.value  # the app itself in front: its pictures are drawn by its web view's own process
            if p.value != FRAMES["pid"]:  # another window in front: whoever presents next is counted afresh
                FRAMES["pid"], _CUR["pid"] = p.value, 0
            adv.ControlTraceW(handle, None, ctypes.byref(_props()), 3)  # flush: what's buffered comes now rather than once a second
            hidden = 0.0 if should_show() else hidden or time.time()
            if MODE[0] == "off" or (hidden and time.time() - hidden > 30):  # off, or no game for a while (not just the in-game menu)
                return "done"
            if FRAMES["errors"] > 20:
                return "failed"
        return "failed"
    finally:
        adv.ControlTraceW(handle, None, ctypes.byref(_props()), 1)
        if trace is not None:
            adv.CloseTrace(trace)
        if thread:
            thread.join(2)
        FRAMES.update(pid=0, state="off" if FRAMES["state"] == "on" else FRAMES["state"])
        _afresh(0)


_DRAWER = [0, 0.0, 0]  # the process that draws the app's own window, when it was looked up, and for which window's process


def _program(pid):
    """The full path of a running program, or "" when Windows won't say."""
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_void_p]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        name, size = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
        return name.value if k32.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size)) else ""
    finally:
        k32.CloseHandle(h)


def _own_drawer(front):
    """When the window in front is the app's own (the same program as this one): the process that presents its pictures
    (its web view's graphics process, a grandchild of the window's), so the display has frames to count over the app
    itself. Looked up once a minute; 0 for any other window, or when it can't be found."""
    if front != _DRAWER[2]:
        _DRAWER[1:] = [0.0, front]
        _DRAWER[0] = -1 if os.path.normcase(_program(front)) != os.path.normcase(sys.executable) else 0
    if _DRAWER[0] < 0:
        return 0
    if time.time() - _DRAWER[1] > 60:
        _DRAWER[1] = time.time()
        try:
            script = ("Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe'\" | ForEach-Object { '{0} {1} {2}' -f "
                      "$_.ProcessId, $_.ParentProcessId, [int]($_.CommandLine -like '*--type=gpu-process*') }")
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=20,
                                 creationflags=0x08000000).stdout
            rows = [tuple(int(x) for x in line.split()) for line in out.splitlines() if len(line.split()) == 3]
            mine = {pid for pid, parent, gpu in rows if parent == front}
            _DRAWER[0] = next((pid for pid, parent, gpu in rows if gpu and parent in mine), 0)
        except Exception:
            _DRAWER[0] = 0
    return _DRAWER[0]


def _frames_loop(should_show):
    """Keep a session going while the display is on over a game. One Windows refuses (no permission yet) or that fails is
    tried less and less often, and the display shows "--" meanwhile."""
    user32 = ctypes.WinDLL("user32")  # its own copy, as in _window_loop
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    wait = 1
    while True:
        try:
            if MODE[0] == "off" or not should_show():
                time.sleep(1)
                continue
            how = _session(should_show, user32)
            FRAMES["state"] = "off" if how == "done" else how
            wait = 1 if how == "done" else min(wait * 2, 300)
            time.sleep(wait)
        except Exception:
            time.sleep(5)


def frame_stats():
    """FPS over the last second, the 1% low over the last ten, and the last six seconds' frame times for the graph with
    their shortest, longest and average, all up to the newest frame (Windows hands events over in batches)."""
    frames = list(TIMES)
    if len(frames) < 2 or time.perf_counter() - frames[-1][0] > 2:
        return None
    end = frames[-1][0]
    recent = [ms for t, ms in frames if end - t < 1]
    if len(recent) < 2:
        return None
    wide = sorted((ms for t, ms in frames if end - t < 10), reverse=True)
    low = wide[max(0, len(wide) // 100 - 1)]
    graph = [ms for t, ms in frames if end - t < 6]
    return {"fps": 1000 * len(recent) / sum(recent), "ms": sum(recent) / len(recent), "low": 1000 / low, "graph": graph,
            "min": min(graph), "max": max(graph), "avg": sum(graph) / len(graph), "count": _CUR["count"]}


FONTS = {}


def font(size, bold=False):
    key = (size, bold)
    if key not in FONTS:
        from PIL import ImageFont
        try:
            FONTS[key] = ImageFont.truetype(r"C:\Windows\Fonts\seguisb.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf", size)
        except OSError:  # not on this Windows: Pillow's own
            FONTS[key] = ImageFont.load_default(size)
    return FONTS[key]


def unit(screen_h, screen_w=None):
    """1% of the screen height, like the rest of the frontend; a portrait screen's width limits it, and small screens keep
    the text readable."""
    return max(min(screen_h, (screen_w or 2 * screen_h) * 1.16) / 100, 7.2)


def _graph(d, box, points, colour, width):
    """Frame times as a line, at most one point per pixel (the longest of each run, so a stutter still shows)."""
    x0, y0, x1, y1 = box
    n = max(2, int(x1 - x0))
    if len(points) > n:
        step = len(points) / n
        points = [max(points[int(i * step):int((i + 1) * step)] or [0]) for i in range(n)]
    if len(points) > 1:
        top = max(max(points), 16.7) * 1.15
        dx = (x1 - x0) / (len(points) - 1)
        d.line([(x0 + i * dx, y1 - min(p, top) / top * (y1 - y0)) for i, p in enumerate(points)], fill=colour, width=width)


def _tabw(text, f):
    zero = f.getlength("0")
    return sum(zero if c.isdigit() else f.getlength(c) for c in text)


def _tab(d, x, y, text, f, fill, right=True):
    """Figures with every digit as wide as a 0, so they don't shift as they change (Segoe UI's bold digits differ). x is
    the right end when right, y the baseline. Returns the left end (or the right one when drawn from the left)."""
    zero = f.getlength("0")
    x -= _tabw(text, f) if right else 0
    start = x
    for c in text:
        w = zero if c.isdigit() else f.getlength(c)
        d.text((x + (w - f.getlength(c)) / 2, y), c, font=f, fill=fill, anchor="ls")
        x += w
    return start if right else x


def _labelw(text, f):
    return sum(f.getlength(c) for c in text) + f.size * .14 * max(0, len(text) - 1)


def _label(d, x, y, text, f, fill, right=False):
    """A quiet label in spaced capitals, like Quick Access's headings. y is the baseline. Returns its width."""
    gap, w = f.size * .14, _labelw(text, f)
    x -= w if right else 0
    for c in text:
        d.text((x, y), c, font=f, fill=fill, anchor="ls")
        x += f.getlength(c) + gap
    return w


GLASS = {}  # the glass behind the figures, by size: its soft shadow is too slow to blur again four times a second


def _glass(w, h, radius, rem):
    """A panel of dark frosted glass with a soft shadow, a light along its top and a fine edge, as the add-ons' card has;
    (picture, room left round it for the shadow)."""
    key = (w, h, radius, round(rem, 2), ACCENT[0])
    if key not in GLASS:
        from PIL import Image, ImageDraw, ImageFilter
        if len(GLASS) > 8:
            GLASS.clear()
        S, pad = 2, int(1.6 * rem)
        size = ((w + 2 * pad) * S, (h + 2 * pad) * S)
        x0, y0, x1, y1, r = pad * S, pad * S, (pad + w) * S, (pad + h) * S, radius * S
        shadow = Image.new("L", size, 0)
        ImageDraw.Draw(shadow).rounded_rectangle((x0, y0 + int(.5 * rem * S), x1, y1 + int(.5 * rem * S)), radius=r, fill=140)
        base = Image.new("RGBA", size, (0, 0, 0, 0))
        base.putalpha(shadow.filter(ImageFilter.GaussianBlur(rem * S * .9)))
        mask = Image.new("L", size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((x0, y0, x1, y1), radius=r, fill=255)
        glass = Image.new("RGBA", size, (24, 25, 28, 212))
        glow = Image.new("RGBA", size, (0, 0, 0, 0))  # a faint wash of the accent colour from the left
        ImageDraw.Draw(glow).ellipse((x0 - 4 * rem * S, y0 - 3 * rem * S, x0 + 12 * rem * S, y1 + 3 * rem * S), fill=accent_rgba()[:3] + (34,))
        glass.alpha_composite(glow.filter(ImageFilter.GaussianBlur(4 * rem * S)))
        shine = Image.new("RGBA", size, (0, 0, 0, 0))  # light along the top, fading out
        half = int(min(y1 - y0, 6 * rem * S) // 2)
        for i in range(half):
            ImageDraw.Draw(shine).line((x0, y0 + i, x1, y0 + i), fill=(255, 255, 255, int(22 * (1 - i / half))))
        glass.alpha_composite(shine)
        base.paste(glass, (0, 0), mask)
        edge = ImageDraw.Draw(base)
        edge.rounded_rectangle((x0, y0, x1, y1), radius=r, outline=(255, 255, 255, 46), width=S)
        edge.line((x0 + r, y0, x1 - r, y0), fill=(255, 255, 255, 90), width=S)
        GLASS[key] = (base.resize((w + 2 * pad, h + 2 * pad), Image.LANCZOS), pad)
    im, pad = GLASS[key]
    return im.copy(), pad


def _clock_text(minutes):
    return f"{minutes // 60}:{minutes % 60:02d}"


def _battery_parts(b):
    """The battery's figures: level, then the rate in watts and the time left (until full while charging) where Windows
    gives them."""
    parts = [(f"{b['level']:.0f}", "%")]
    if b.get("watts") is not None:
        parts.append((("+" if b["watts"] > 0 else "\u2212") + f"{abs(b['watts']):.1f}", " W"))
    left = b.get("toFull") if b.get("charging") else b.get("minutes")
    if left is not None:
        parts.append((_clock_text(int(left)), ""))
    return parts


def _battery_icon(d, x, mid, h, b, colour):
    """The app's battery icon (app/quickaccess.js): its outline, the level as a bar inside and, while charging, the bar
    faint with a bolt on it. h: its height; returns its width."""
    s = h / 12  # the icon's 24-unit box, from y 6 to 18
    at = lambda px, py: (x + (px - 2) * s, mid + (py - 12) * s)
    line = max(1, round(1.6 * s))
    d.rounded_rectangle((*at(2.8, 7.8), *at(18.2, 16.2)), radius=2.2 * s, outline=colour, width=line)
    d.line((*at(21, 10.5), *at(21, 13.5)), fill=colour, width=line)
    level = max(0, min(100, b.get("level") or 0))
    if level:
        d.rounded_rectangle((*at(4.5, 9.5), *at(4.5 + 12 * level / 100, 14.5)), radius=.8 * s, fill=colour[:3] + (77,) if b.get("charging") else colour)
    if b.get("charging"):
        d.polygon([at(11.7, 8.2), at(8.1, 12.6), at(11, 12.6), at(10, 15.8), at(13.7, 11.3), at(10.7, 11.3)], fill=colour)
    return 20.5 * s


def draw_bar(stats, frames, screen_h, size=1.0):
    """One slim row of glass: FPS with a small frame-time graph, CPU, GPU, RAM, VRAM and the battery, thin lines between.
    Every figure has a fixed width, so the row keeps its size as the numbers change; sections without data are left out."""
    from PIL import Image, ImageDraw
    rem = max(screen_h / 118, 8) * size  # the add-ons' card's unit, kept readable on a small screen
    white, quiet, line = (246, 247, 250, 255), (255, 255, 255, 150), (255, 255, 255, 40)
    value, unit_f, label_f = font(round(2.1 * rem), True), font(round(1.5 * rem)), font(round(1.2 * rem), True)
    h, side, gap, space = round(4.4 * rem), round(2.2 * rem), round(1.5 * rem), .7 * rem
    num = lambda v, fmt: fmt.format(v) if v is not None else "--"
    sections = [("FPS", [(num(frames and frames["fps"], "{:.0f}"), "", "0000")], "graph"),
                ("CPU", [(num(stats["cpu"], "{:.0f}"), "%", "100")], None),
                ("GPU", [(num(stats["gpu"], "{:.0f}"), "%", "100")], None),
                ("RAM", [(num(stats["ram"], "{:.1f}"), " GB", "00.0")], None)]
    if stats.get("vram") is not None:
        sections.append(("VRAM", [(num(stats["vram"], "{:.1f}"), " GB", "00.0")], None))
    if stats.get("battery"):
        widths = {"%": "100", " W": "+00.0", "": "00:00"}
        sections.append(("BATT", [(text, u, widths[u]) for text, u in _battery_parts(stats["battery"])], "battery"))
    graph_w = round(7 * rem)
    plan, x = [], side
    for i, (name, figures, extra) in enumerate(sections):
        if i:
            plan.append(("line", x + gap))
            x += 2 * gap
        lw = _labelw(name, label_f)
        plan.append(("label", x, name))
        x += lw + space
        if extra == "battery":
            plan.append(("battery", x))
            x += 1.7 * rem * 20.5 / 12 + space
        for j, (text, u, widest) in enumerate(figures):
            x += (space if j else 0) + max(_tabw(widest, value), _tabw(text, value))  # its usual widest, or more for a rare longer value
            u = u if text != "--" else ""  # no data: no unit either
            plan.append(("figure", x, text, u))
            x += unit_f.getlength(u)
        if extra == "graph":
            x += space
            plan.append(("graph", x))
            x += graph_w
    w = round(x + side)
    im, pad = _glass(w, h, h // 2, rem)
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))  # drawn apart, then laid on the glass: drawing on it would replace its see-through pixels
    d = ImageDraw.Draw(layer)
    base = pad + h / 2 + .72 * rem
    for item in plan:
        if item[0] == "line":
            d.line((pad + item[1], pad + h * .3, pad + item[1], pad + h * .7), fill=line, width=max(1, round(.1 * rem)))
        elif item[0] == "label":
            _label(d, pad + item[1], base, item[2], label_f, quiet)
        elif item[0] == "figure":
            _tab(d, pad + item[1], base, item[2], value, white)
            d.text((pad + item[1], base), item[3], font=unit_f, fill=quiet, anchor="ls")
        elif item[0] == "battery":
            _battery_icon(d, pad + item[1], pad + h / 2, 1.7 * rem, stats["battery"], white)
        else:
            box = (pad + item[1], pad + h * .28, pad + item[1] + graph_w, pad + h * .72)
            d.rounded_rectangle(box, radius=round(.4 * rem), fill=(255, 255, 255, 16))
            _graph(d, (box[0] + .3 * rem, box[1] + .3 * rem, box[2] - .3 * rem, box[3] - .3 * rem), (frames or {}).get("graph") or [], accent_rgba(), max(1, round(.15 * rem)))
    im.alpha_composite(layer)
    return im


def draw_detailed(stats, frames, screen_h, clock="", size=1.0, max_cores=16):
    """A narrow column: the time, GPU, CPU and each logical core (load and clock), memory, the battery, then FPS with a
    frame-time graph and its shortest, average and longest. More than 16 cores: the 16 busiest, and how many more. It goes
    in the top right corner unless the HUD's place says otherwise."""
    from PIL import Image, ImageDraw
    rem = max(screen_h / 118, 8) * size  # the add-ons' card's unit, kept readable on a small screen
    white, quiet, faint, accent = (246, 247, 250, 255), (255, 255, 255, 150), (255, 255, 255, 34), accent_rgba()
    w, pad_x, row = round(25 * rem), round(1.9 * rem), round(2.9 * rem)
    label_f, value_f, unit_f, small_f, tiny_f = font(round(1.2 * rem), True), font(round(1.75 * rem), True), font(round(1.4 * rem)), font(round(1.35 * rem), True), font(round(1.15 * rem))
    cores, mhz = stats.get("cores") or [], stats.get("mhz") or []
    shown = sorted(sorted(range(len(cores)), key=lambda i: -cores[i])[:max_cores]) if len(cores) > max_cores else list(range(len(cores)))
    cols = 1 if len(shown) <= 8 else 2
    core_rows = (len(shown) + cols - 1) // cols
    cell = round(2.3 * rem)
    more = round(2.2 * rem) if len(cores) > len(shown) else 0
    rows = 2 + bool(stats.get("battery")) - (stats.get("vram") is None)  # VRAM, RAM and the battery
    h = round(1.4 * rem) + 3 * round(3.6 * rem) + round(2.2 * rem) + core_rows * cell + more + round(.8 * rem) + rows * row + round(.6 * rem)
    h += round(6.2 * rem) + round(6 * rem) + round(.8 * rem) + round(4.6 * rem)
    im, pad = _glass(w, h, round(1.6 * rem), rem)
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))  # drawn apart, then laid on the glass: drawing on it would replace its see-through pixels
    d = ImageDraw.Draw(layer)
    x0, x1, y = pad + pad_x, pad + w - pad_x, pad + round(1.4 * rem)

    def head(y_):
        d.text((x0, y_ + 1.7 * rem), T("Performance"), font=font(round(1.75 * rem), True), fill=white, anchor="ls")
        if clock:
            _tab(d, x1, y_ + 1.7 * rem, clock, font(round(1.6 * rem)), quiet)

    def metric(y_, name, text, u="", bar=None):
        u = u if text != "--" else ""
        _label(d, x0, y_ + 1.75 * rem, name, label_f, quiet)
        right = x1 - unit_f.getlength(u)
        _tab(d, right, y_ + 1.75 * rem, text, value_f, white)
        if u:
            d.text((right, y_ + 1.75 * rem), u, font=unit_f, fill=quiet, anchor="ls")
        if bar is not None:
            by = y_ + 2.5 * rem
            d.rounded_rectangle((x0, by, x1, by + round(.36 * rem)), radius=round(.18 * rem), fill=faint)
            if bar > 0:
                d.rounded_rectangle((x0, by, x0 + (x1 - x0) * min(bar, 100) / 100, by + round(.36 * rem)), radius=round(.18 * rem), fill=white)

    num = lambda v, fmt: fmt.format(v) if v is not None else "--"
    head(y)
    y += round(3.6 * rem)
    metric(y, "GPU", num(stats["gpu"], "{:.0f}"), "%", stats["gpu"] or 0)
    y += round(3.6 * rem)
    metric(y, "CPU", num(stats["cpu"], "{:.0f}"), "%", stats["cpu"])
    y += round(3.6 * rem)
    _label(d, x0, y + 1.2 * rem, T("CORES"), label_f, quiet)
    _label(d, x1, y + 1.2 * rem, "% \u00b7 MHz", label_f, quiet, right=True)
    y += round(2.2 * rem)
    gap = round(1.2 * rem)
    cw = ((x1 - x0) - gap * (cols - 1)) / cols
    for n, i in enumerate(shown):
        cx, cy = x0 + (n // core_rows) * (cw + gap), y + (n % core_rows) * cell
        d.text((cx, cy + 1.45 * rem), str(i), font=tiny_f, fill=quiet, anchor="ls")
        load_x = cx + cw * (.55 if cols == 2 else .5)
        _tab(d, load_x, cy + 1.45 * rem, f"{cores[i]:.0f}%", small_f, white)
        if i < len(mhz) and mhz[i]:
            _tab(d, cx + cw, cy + 1.45 * rem, f"{mhz[i]:.0f}", tiny_f, quiet)
        d.rectangle((cx, cy + 1.8 * rem, cx + cw, cy + 1.8 * rem + max(1, round(.18 * rem))), fill=faint)
        d.rectangle((cx, cy + 1.8 * rem, cx + cw * min(cores[i], 100) / 100, cy + 1.8 * rem + max(1, round(.18 * rem))), fill=accent)
    y += core_rows * cell
    if len(cores) > len(shown):
        d.text((x0, y + 1.45 * rem), T("+{n} more", n=len(cores) - len(shown)), font=tiny_f, fill=quiet, anchor="ls")
        y += round(2.2 * rem)
    y += round(.8 * rem)
    if stats.get("vram") is not None:
        metric(y, "VRAM", num(stats["vram"], "{:.1f}"), " GB")
        y += row
    metric(y, "RAM", f"{stats['ram']:.1f}", " GB")
    y += row
    if stats.get("battery"):
        left = x0 + _label(d, x0, y + 1.75 * rem, "BATT", label_f, quiet) + .6 * rem
        right, parts = x1, _battery_parts(stats["battery"])
        for k, (text, u) in reversed(list(enumerate(parts))):  # the level as large as the other rows, the rate and time smaller
            if u:
                right -= tiny_f.getlength(u)
                d.text((right, y + 1.75 * rem), u, font=tiny_f, fill=quiet, anchor="ls")
            right = _tab(d, right, y + 1.75 * rem, text, small_f if k else value_f, white) - .7 * rem
        if left + 1.4 * rem * 20.5 / 12 < right:
            _battery_icon(d, left, y + 1.2 * rem, 1.4 * rem, stats["battery"], white)
        y += row
    y += round(.6 * rem)
    fps = f"{frames['fps']:.0f}" if frames else "--"
    big = font(round(4.6 * rem), True)
    end = _tab(d, x0, y + 4.4 * rem, fps, big, white, right=False)
    _label(d, end + .7 * rem, y + 4.4 * rem, "FPS", label_f, quiet)
    _label(d, x1, y + 2.2 * rem, T("1% LOW"), label_f, quiet, right=True)
    _tab(d, x1, y + 4.4 * rem, f"{frames['low']:.0f}" if frames else "--", value_f, white)
    y += round(6.2 * rem)
    gh = round(6 * rem)
    d.rounded_rectangle((x0, y, x1, y + gh), radius=round(.5 * rem), fill=(255, 255, 255, 14))
    _graph(d, (x0 + .4 * rem, y + .4 * rem, x1 - .4 * rem, y + gh - .4 * rem), (frames or {}).get("graph") or [], accent, max(1, round(.16 * rem)))
    d.text((x1 - .5 * rem, y + .4 * rem), "ms", font=tiny_f, fill=quiet, anchor="rt")  # the graph's unit, and that of the figures under it
    y += gh + round(.8 * rem)
    fourth = (x1 - x0) / 4  # under the graph: its shortest, average and longest frame in ms, and the frames counted
    for k, (name, key) in enumerate(((T("MIN"), "min"), (T("AVG"), "avg"), (T("MAX"), "max"))):
        _label(d, x0 + k * fourth, y + 1.2 * rem, name, label_f, quiet)
        _tab(d, x0 + k * fourth, y + 2.9 * rem, f"{frames[key]:.1f}" if frames else "--", small_f, white, right=False)
    _label(d, x1, y + 1.2 * rem, T("FRAMES"), label_f, quiet, right=True)
    _tab(d, x1, y + 2.9 * rem, f"{frames['count']:,}" if frames else "--", small_f, white)
    im.alpha_composite(layer)
    return im


def draw(mode, stats, frames, screen_h, clock="", screen_w=None, size=1.0):
    """The panel as a picture with transparency: Windows blends it over the game. Compact keeps the screen's own unit; the
    bar and the detailed column follow the HUD's size, as the add-ons' card does."""
    if mode == "bar":
        return draw_bar(stats, frames, screen_h, size)
    if mode != "compact":
        return draw_detailed(stats, frames, screen_h, clock, size)
    from PIL import Image, ImageDraw
    u = unit(screen_h, screen_w)
    white, quiet = (255, 255, 255, 255), (255, 255, 255, 165)
    pad, width = round(1.6 * u), round(24 * u)
    fps = f"{frames['fps']:.0f}" if frames else "--"
    ms = f"{frames['ms']:.1f} ms" if frames else "-- ms"
    height = round(9.4 * u)
    im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(im, "RGBA")
    d.rounded_rectangle((0, 0, width - 1, height - 1), radius=round(1.2 * u), fill=(12, 13, 15, 178))
    big = round(4.4 * u)
    while big > 2 * u and pad + d.textlength(fps, font=font(big, True)) + .8 * u + d.textlength("FPS", font=font(round(1.7 * u))) > 12.8 * u:
        big -= 1  # 1000+ in uncapped menus: smaller, clear of the CPU and GPU labels
    d.text((pad, round(.7 * u)), fps, font=font(big, True), fill=white)
    left = pad + d.textlength(fps, font=font(big, True)) + .8 * u
    d.text((left, round(2.7 * u)), "FPS", font=font(round(1.7 * u)), fill=quiet)
    d.text((pad, round(6.2 * u)), ms, font=font(round(1.8 * u)), fill=quiet)
    for i, (label, value) in enumerate((("CPU", stats["cpu"]), ("GPU", stats["gpu"]))):
        y = round((1.5 + i * 3.4) * u)
        d.text((round(13 * u), y), label, font=font(round(1.9 * u)), fill=quiet)
        text = f"{value:.0f}%" if value is not None else "--"
        d.text((width - pad - d.textlength(text, font=font(round(2.2 * u), True)), y - round(.1 * u)), text, font=font(round(2.2 * u), True), fill=white)
    return im


def place(mode, im, sw, sh, look):
    """Where the panel goes: Compact in the top right corner as always; the bar along the top edge and the detailed column
    in the top right corner (clear of the add-ons' card, top left by default), unless the HUD's place says otherwise; the
    add-ons' card's margins, and never off the screen."""
    if mode == "compact":
        margin = int(2 * unit(sh, sw))
        return sw - im.width - margin, margin
    where = look.get("place") or ("top" if mode == "bar" else "top-right")
    m = int(sh * .025)
    x = m if "left" in where else sw - im.width - m if "right" in where else (sw - im.width) // 2
    return max(0, x), max(0, sh - im.height - m * 2 if where.startswith("bottom") else m)


def picture(mode, stats, frames, sw, sh, clock, size):
    """The panel for this screen: the bar or the detailed column drawn smaller when at the HUD's size it wouldn't fit."""
    im = draw(mode, stats, frames, sh, clock, sw, size)
    for _ in range(3):
        room_w, room_h = sw - int(sh * .05), sh - int(sh * .075)
        if mode == "compact" or (im.width <= room_w and im.height <= room_h):
            break
        size *= min(room_w / im.width, room_h / im.height) * .98
        im = draw(mode, stats, frames, sh, clock, sw, size)
    return im


def _window_loop(should_show):
    from PIL import Image  # noqa: F401
    user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")  # its own copies: the call types set here must not reach other code
    user32.SetProcessDPIAware()
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.CreateWindowExW.argtypes = [W.DWORD, ctypes.c_wchar_p, ctypes.c_wchar_p, W.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
    user32.PeekMessageW.argtypes = [ctypes.POINTER(W.MSG), ctypes.c_void_p, W.UINT, W.UINT, W.UINT]
    user32.GetDC.restype = ctypes.c_void_p
    user32.GetDC.argtypes = [ctypes.c_void_p]
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.UpdateLayeredWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, W.DWORD, ctypes.c_void_p, W.DWORD]
    gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateDIBSection.restype = ctypes.c_void_p
    gdi32.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, W.UINT, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, W.DWORD]
    gdi32.SelectObject.restype = ctypes.c_void_p
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.DeleteObject.argtypes = gdi32.DeleteDC.argtypes = [ctypes.c_void_p]

    class Info(ctypes.Structure):
        _fields_ = [("size", W.DWORD), ("width", W.LONG), ("height", W.LONG), ("planes", W.WORD), ("bits", W.WORD), ("compression", W.DWORD),
                    ("image", W.DWORD), ("xppm", W.LONG), ("yppm", W.LONG), ("used", W.DWORD), ("important", W.DWORD)]

    class Blend(ctypes.Structure):
        _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]

    # WS_EX_LAYERED | TRANSPARENT (clicks pass through) | TOPMOST | TOOLWINDOW | NOACTIVATE (never takes focus)
    hwnd = user32.CreateWindowExW(0x080800A8, "Static", "Ultra Front End Stats", 0x80000000, 0, 0, 10, 10, None, None, None, None)
    if not hwnd:
        return
    msg, shown, look, looked = W.MSG(), False, {}, 0.0
    while True:
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            user32.DispatchMessageW(ctypes.byref(msg))
        try:
            mode = MODE[0]  # once per pass: it can change meanwhile
            show = mode != "off" and should_show()
            if show != shown:
                user32.ShowWindow(hwnd, 4 if show else 0)  # SW_SHOWNOACTIVATE
                shown = show
            if not show:
                time.sleep(0.25)
                continue
            if time.time() - looked > 2:  # the HUD's size and place, which can be changed while it's up
                look, looked = LOOK[0]() or {}, time.time()
            sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
            im = picture(mode, STATS, frame_stats(), sw, sh, time.strftime("%H:%M"), look.get("size") or 1.0)
            x, y = place(mode, im, sw, sh, look)
        except Exception:  # skip this frame rather than lose the display until a restart
            time.sleep(1)
            continue
        w, h = im.size
        raw = im.convert("RGBa").tobytes("raw", "BGRa")
        screen = user32.GetDC(None)
        mem = gdi32.CreateCompatibleDC(screen)
        info = Info(ctypes.sizeof(Info), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(mem, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        old = gdi32.SelectObject(mem, bitmap)
        ctypes.memmove(bits, raw, len(raw))
        spot = W.POINT(x, y)
        size, origin, blend = W.SIZE(w, h), W.POINT(0, 0), Blend(0, 0, 255, 1)
        user32.UpdateLayeredWindow(hwnd, screen, ctypes.byref(spot), ctypes.byref(size), mem, ctypes.byref(origin), 0, ctypes.byref(blend), 2)
        user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0013)  # stays above the game, without taking focus
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
        time.sleep(0.25)


def start(should_show, mode, look=None, battery=None):
    """should_show: whether a game is in front; look: the HUD's size and place; battery: this PC's battery when it should
    be shown, or None."""
    MODE[0] = mode_of(mode)
    LOOK[0], BATTERY[0] = look or LOOK[0], battery or BATTERY[0]
    for target in (_sample_loop, _frames_loop, _window_loop):
        threading.Thread(target=target, args=[should_show], daemon=True).start()
