"""The in-game helper (ingame/ingame.c), as the app uses it: the anti-cheat check, loading it into one game's process, and
the menu-open signal. server.py words what this finds for the person (Refused codes); nothing here is shown as it is.

Loading is Windows' standard same-user way: the game's process is opened with only the rights the steps need, the DLL's
path is written into it and LoadLibraryW runs on a thread there. Never as administrator, never into a 32-bit, elevated or
other program than the one asked for, whose program file must lie inside the game's install folder, and never where any
known anti-cheat is found in that folder, in the game's loaded modules or among its companion processes (or where that
couldn't be checked). The DLL itself waits on two events named after the game's process id, which this module owns."""
import ctypes
import ctypes.wintypes as W
import hashlib
import os
import re
import struct
import sys
import threading

DLL_NAME = "UltraFrontEndInGame.dll"
EVENT = "Local\\UltraFrontEnd.InGame.{pid}"  # set: Quick Access is open. Closed: the helper puts everything back for good
READY = "Local\\UltraFrontEnd.InGameReady.{pid}"  # set by the helper once it's in place, reset if it goes inert
SCAN_DEPTH, SCAN_MAX = 6, 60000  # how far into a game's folder the anti-cheat scan looks; more entries than this: couldn't check
LOAD_WAIT, READY_WAIT = 5.0, 2.0  # seconds for LoadLibraryW to return in the game, then for the helper to say it's ready

# Known anti-cheat, by file, folder, module or process name (whole names, case ignored). A false match only ever means the
# helper (or Quick Resume, which goes by the same check) isn't offered.
ANTI_CHEAT = re.compile(r"""^(
    .*easyanticheat.* | start_protected_game\.exe | eaanticheat.* |                 # EasyAntiCheat, EA's own
    beservice.* | beclient.* | .*battleye.* |                                        # BattlEye
    vg[ck](\.(exe|sys|dll))? | vgtray\.exe | riot\ vanguard |                       # Riot Vanguard
    gameguard.* | npggnt.* | npgg.*\.des | gamemon.*\.des | nprotect.* |            # nProtect GameGuard
    xhunter.* | .*\.xem | xigncode.* |                                               # XIGNCODE
    pb\w*\.dll | pnkbstr.* | punkbuster.* |                                          # PunkBuster
    denuvo-anti-cheat.* |                                                            # Denuvo Anti-Cheat
    randgrid\.sys | ricochet.* |                                                     # Ricochet (Call of Duty)
    faceit.* | esea.* |                                                              # FACEIT, ESEA clients
    mhyprot.* | anticheatexpert.* | ace-.* | sguard\w*\.exe                          # mhyprot, ACE
)$""", re.I | re.X)
# Call of Duty's programs (all blocked, whatever is found in their folder), and Riot's games and client
COD_EXE = re.compile(r"^(cod\d*(-\w+)?|iw\d\w*|t[4-9](mp|sp|zm)\w*|s[12]_(mp|sp)64_ship|blackops\w*|modernwarfare\w*|vanguard)\.exe$", re.I)
RIOT = re.compile(r"^(riot\ games|riotclient\w*\.exe|valorant\w*\.exe|leagueclient\w*\.exe|league\ of\ legends)$", re.I | re.X)


class Refused(Exception):
    """Why the helper can't be used here: code (server.py words it) and, for anti-cheat, the name found."""
    def __init__(self, code, found=""):
        super().__init__(code, found)
        self.code, self.found = code, found


def blocked_name(name):
    """The anti-cheat (or blocked game) a file, folder, module or process name stands for, or ''."""
    base = os.path.basename(name.rstrip("\\/"))
    return base if ANTI_CHEAT.match(base) or COD_EXE.match(base) or RIOT.match(base) else ""


def scan_folder(folder, depth=SCAN_DEPTH, most=SCAN_MAX):
    """("ok", ""), ("found", the name) or ("unknown", why): anti-cheat in a game's install folder, looked for in its first
    `depth` levels. More than `most` entries, or a folder that can't be read, is "unknown" (the helper stays off)."""
    if not folder or not os.path.isdir(folder):
        return "unknown", "no folder"
    top = os.path.normpath(folder)
    hit = blocked_name(top)
    if hit:
        return "found", hit
    seen, problem = 0, []

    def failed(e):
        problem.append(str(e))
    for root, dirs, files in os.walk(top, onerror=failed):
        seen += len(dirs) + len(files)
        if seen > most:
            return "unknown", "too many files"
        hit = next((blocked_name(n) for n in dirs + files if blocked_name(n)), "")
        if hit:
            return "found", hit
        if root[len(top):].count(os.sep) >= depth - 1:
            dirs[:] = []
    return ("unknown", problem[0]) if problem else ("ok", "")


# ---------- Windows ----------
_API = []


def api():
    if _API:
        return _API[0]
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    H, D = ctypes.c_void_p, W.DWORD
    for name, res, args in (
            ("OpenProcess", H, [D, W.BOOL, D]), ("CloseHandle", W.BOOL, [H]), ("GetCurrentProcess", H, []),
            ("QueryFullProcessImageNameW", W.BOOL, [H, D, ctypes.c_wchar_p, ctypes.POINTER(D)]),
            ("IsWow64Process2", W.BOOL, [H, ctypes.POINTER(W.USHORT), ctypes.POINTER(W.USHORT)]),
            ("GetExitCodeProcess", W.BOOL, [H, ctypes.POINTER(D)]),
            ("CreateEventW", H, [H, W.BOOL, W.BOOL, ctypes.c_wchar_p]), ("SetEvent", W.BOOL, [H]), ("ResetEvent", W.BOOL, [H]),
            ("WaitForSingleObject", D, [H, D]),
            ("VirtualAllocEx", H, [H, H, ctypes.c_size_t, D, D]), ("VirtualFreeEx", W.BOOL, [H, H, ctypes.c_size_t, D]),
            ("WriteProcessMemory", W.BOOL, [H, H, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]),
            ("CreateRemoteThread", H, [H, H, ctypes.c_size_t, H, H, D, ctypes.POINTER(D)]),
            ("GetExitCodeThread", W.BOOL, [H, ctypes.POINTER(D)]),
            ("GetModuleHandleW", H, [ctypes.c_wchar_p]), ("GetProcAddress", H, [H, ctypes.c_char_p]),
            ("CreateToolhelp32Snapshot", H, [D, D])):
        f = getattr(k32, name)
        f.restype, f.argtypes = res, args
    adv.OpenProcessToken.restype, adv.OpenProcessToken.argtypes = W.BOOL, [H, D, ctypes.POINTER(H)]
    adv.GetTokenInformation.restype = W.BOOL
    adv.GetTokenInformation.argtypes = [H, ctypes.c_int, ctypes.c_void_p, D, ctypes.POINTER(D)]
    psapi.EnumProcessModulesEx.restype, psapi.EnumProcessModulesEx.argtypes = W.BOOL, [H, ctypes.POINTER(H), D, ctypes.POINTER(D), D]
    psapi.GetModuleBaseNameW.restype, psapi.GetModuleBaseNameW.argtypes = D, [H, H, ctypes.c_wchar_p, D]
    _API.append((k32, adv, psapi))
    return _API[0]


QUERY_LIMITED = 0x1000
# CreateRemoteThread's documented rights (create thread, query, VM operation, write and read), and nothing more
INJECT_RIGHTS = 0x0002 | 0x0400 | 0x0008 | 0x0020 | 0x0010


def elevated(handle):
    """True if the process runs elevated (as administrator); None if that can't be told."""
    k32, adv, _ = api()
    tok = ctypes.c_void_p()
    if not adv.OpenProcessToken(handle, 0x0008, ctypes.byref(tok)):  # TOKEN_QUERY
        return None
    try:
        val, n = W.DWORD(), W.DWORD()
        if not adv.GetTokenInformation(tok, 20, ctypes.byref(val), 4, ctypes.byref(n)):  # TokenElevation
            return None
        return bool(val.value)
    finally:
        k32.CloseHandle(tok)


def image_path(handle):
    k32 = api()[0]
    buf, n = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
    return buf.value if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(n)) else ""


def inside(path, folder):
    """The file lies inside the folder (not the folder itself), compared as Windows does (case ignored)."""
    if not path or not folder:
        return False
    p, f = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(folder)).rstrip("\\/")
    return len(f) > 3 and p.startswith(f + os.sep)


def pe_machine(path):
    """The machine a program file is built for (0x8664 for x64), from its PE header; 0 if it can't be read."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
        if head[:2] != b"MZ":
            return 0
        at = struct.unpack_from("<I", head, 0x3C)[0]
        if at + 6 > len(head) or head[at:at + 4] != b"PE\0\0":
            return 0
        return struct.unpack_from("<H", head, at + 4)[0]
    except (OSError, struct.error):
        return 0


def module_names(handle):
    """The base names of the modules loaded in the process, or None if they can't be listed."""
    _, _, psapi = api()
    mods, need = (ctypes.c_void_p * 2048)(), W.DWORD()
    if not psapi.EnumProcessModulesEx(handle, mods, ctypes.sizeof(mods), ctypes.byref(need), 3):  # LIST_MODULES_ALL
        return None
    names = []
    for m in mods[:min(need.value // ctypes.sizeof(ctypes.c_void_p), 2048)]:
        buf = ctypes.create_unicode_buffer(260)
        if psapi.GetModuleBaseNameW(handle, m, buf, 260):
            names.append(buf.value)
    return names


def processes():
    """{pid: (parent pid, program name)} for every process, from a Toolhelp snapshot (names only, nothing is opened)."""
    k32 = api()[0]

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD), ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", W.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    out, e = {}, Entry()
    e.dwSize = ctypes.sizeof(Entry)
    try:
        ok = ctypes.windll.kernel32.Process32FirstW(ctypes.c_void_p(snap), ctypes.byref(e))
        while ok:
            out[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile)
            ok = ctypes.windll.kernel32.Process32NextW(ctypes.c_void_p(snap), ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return out


def companions(pid, folder):
    """The names of the game's companion processes: its parent, its descendants and anything running from its folder."""
    procs = processes()
    if procs is None:
        return None
    k32 = api()[0]
    tree = {pid}
    while True:
        more = {p for p, (pp, _) in procs.items() if pp in tree and p not in tree}
        if not more:
            break
        tree |= more
    names = [procs[p][1] for p in tree if p in procs]
    if pid in procs and procs[pid][0] in procs:
        names.append(procs[procs[pid][0]][1])
    for p in procs:
        if p in tree:
            continue
        h = k32.OpenProcess(QUERY_LIMITED, False, p)
        if h:
            try:
                if inside(image_path(h), folder):
                    names.append(procs[p][1])
            finally:
                k32.CloseHandle(h)
    return names


def running_check(handle, pid, folder):
    """Anti-cheat among the game's loaded modules and companion processes: raises Refused; returns the module names."""
    mods = module_names(handle)
    others = companions(pid, folder)
    if mods is None or others is None:
        raise Refused("unknown")
    hit = next((blocked_name(n) for n in mods + others if blocked_name(n)), "")
    if hit:
        raise Refused("anticheat", hit)
    return mods


def file_digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def bundled_dll():
    """The helper as built with this copy of the app (inside the exe, or ingame/build in a checkout), or ''."""
    here = getattr(sys, "_MEIPASS", None)
    path = os.path.join(here, "ingame", DLL_NAME) if here else os.path.join(os.path.dirname(os.path.abspath(__file__)), "ingame", "build", DLL_NAME)
    return path if os.path.isfile(path) else ""


def installed_dll(data):
    """(path, sha-256) of the helper copied into this user's data folder (data/ingame/<first digits of its hash>), where it
    stays put while a game has it loaded (the exe's own unpacked files go when it exits). Raises Refused("nodll")."""
    src = bundled_dll()
    if not src:
        raise Refused("nodll")
    digest = file_digest(src)
    folder = os.path.join(data, "ingame", digest[:16])
    dest = os.path.join(folder, DLL_NAME)
    try:
        if not (os.path.isfile(dest) and file_digest(dest) == digest):
            os.makedirs(folder, exist_ok=True)
            tmp = dest + f".{os.getpid()}.tmp"
            with open(src, "rb") as f, open(tmp, "wb") as out:
                out.write(f.read())
            os.replace(tmp, dest)
        if file_digest(dest) != digest:
            raise Refused("nodll")
    except OSError:
        raise Refused("nodll")
    return dest, digest


class Helper:
    """The helper loaded in one game process, with the two events it watches. menu() opens and closes; release() closes the
    events, after which the helper puts everything back and stays inert for the rest of that process' life."""
    def __init__(self, pid, event, ready):
        self.pid, self.event, self.ready, self.lock = pid, event, ready, threading.Lock()

    def active(self):
        with self.lock:
            return bool(self.ready) and api()[0].WaitForSingleObject(self.ready, 0) == 0

    def menu(self, open_):
        with self.lock:
            if self.event:
                (api()[0].SetEvent if open_ else api()[0].ResetEvent)(self.event)

    def release(self):
        with self.lock:
            k32 = api()[0]
            if self.event:
                k32.ResetEvent(self.event)
                k32.CloseHandle(self.event)
            if self.ready:
                k32.CloseHandle(self.ready)
            self.event = self.ready = None


def make_events(pid):
    """The two events for this process, new: if either already exists, something else made it, and nothing is loaded."""
    k32 = api()[0]
    made = []
    for name in (EVENT.format(pid=pid), READY.format(pid=pid)):
        h = k32.CreateEventW(None, True, False, name)
        err = ctypes.get_last_error()
        if not h or err == 183:  # ERROR_ALREADY_EXISTS
            for x in made + ([h] if h else []):
                k32.CloseHandle(x)
            raise Refused("busy")
        made.append(h)
    return made


def load(pid, folder, dll, digest, wait_ready=READY_WAIT):
    """Loads the helper into the game process pid, whose program must lie inside folder. Returns a Helper whose active()
    is True, or raises Refused. Nothing is changed in the game unless every check passes."""
    if struct.calcsize("P") != 8:
        raise Refused("32bit")
    k32 = api()[0]
    if elevated(k32.GetCurrentProcess()):  # this app is never meant to run as administrator: it doesn't load anything then
        raise Refused("selfadmin")
    q = k32.OpenProcess(QUERY_LIMITED, False, pid)
    if not q:
        raise Refused("denied" if ctypes.get_last_error() == 5 else "gone")
    try:
        exe = image_path(q)
        if not inside(exe, folder) or not exe.lower().endswith(".exe"):
            raise Refused("outside")
        machine, native = W.USHORT(), W.USHORT()
        if not k32.IsWow64Process2(q, ctypes.byref(machine), ctypes.byref(native)):
            raise Refused("unknown")
        if machine.value != 0 or native.value != 0x8664:  # a 32-bit (WOW64) game, or Windows on Arm
            raise Refused("32bit" if machine.value else "arch")
        if pe_machine(exe) != 0x8664:
            raise Refused("32bit")
        admin = elevated(q)
        if admin is None:
            raise Refused("denied")
        if admin:
            raise Refused("admin")
    finally:
        k32.CloseHandle(q)
    status, found = scan_folder(folder)
    if status != "ok":
        raise Refused("anticheat" if status == "found" else "unknown", found if status == "found" else "")
    h = k32.OpenProcess(INJECT_RIGHTS, False, pid)
    if not h:
        raise Refused("denied" if ctypes.get_last_error() == 5 else "gone")
    events = []
    try:
        if not inside(image_path(h), folder):  # (the same program still: a process id can be reused)
            raise Refused("outside")
        mods = running_check(h, pid, folder)
        loaded = any(m.lower() == DLL_NAME.lower() for m in mods)
        events = make_events(pid)
        helper = Helper(pid, *events)
        if not loaded:
            if file_digest(dll) != digest:
                raise Refused("nodll")
            inject(h, dll)
        k32.WaitForSingleObject(helper.ready, int(wait_ready * 1000))
        if not helper.active():
            helper.release()
            events = []
            raise Refused("off" if loaded else "noanswer")  # (loaded before and put back since: inert until the game restarts)
        events = []
        return helper
    finally:
        for x in events:
            k32.CloseHandle(x)
        k32.CloseHandle(h)


def inject(h, dll):
    """LoadLibraryW(dll) on a new thread in the process (h has INJECT_RIGHTS). kernel32 sits at the same address in every
    process of this boot, so LoadLibraryW's address here is its address there too."""
    k32 = api()[0]
    path = ctypes.create_unicode_buffer(os.path.abspath(dll))
    size = ctypes.sizeof(path)
    start = k32.GetProcAddress(k32.GetModuleHandleW("kernel32.dll"), b"LoadLibraryW")
    if not start:
        raise Refused("failed")
    mem = k32.VirtualAllocEx(h, None, size, 0x3000, 0x04)  # MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE
    if not mem:
        raise Refused("failed")
    in_use = False
    try:
        wrote = ctypes.c_size_t()
        if not k32.WriteProcessMemory(h, mem, path, size, ctypes.byref(wrote)) or wrote.value != size:
            raise Refused("failed")
        t = k32.CreateRemoteThread(h, None, 0, start, mem, 0, None)
        if not t:
            raise Refused("denied" if ctypes.get_last_error() == 5 else "failed")
        try:
            if k32.WaitForSingleObject(t, int(LOAD_WAIT * 1000)) != 0:
                in_use = True  # still loading: its path stays where it is (freed under it, it would crash)
                raise Refused("noanswer")
            code = W.DWORD()
            if not k32.GetExitCodeThread(t, ctypes.byref(code)) or not code.value:  # (the low half of the module's address)
                raise Refused("failed")
        finally:
            k32.CloseHandle(t)
    finally:
        if not in_use:
            k32.VirtualFreeEx(h, mem, 0, 0x8000)  # MEM_RELEASE
