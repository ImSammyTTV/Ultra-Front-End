"""Which Windows account a file, a program or a connection belongs to.

Several people can have an account on one PC, and all of them reach C:\\ and the helper's port. The helper (server.py), the
window (frontend.py) and Setup (setup_ui.py) ask here whose something is. Nothing here changes anything but keep_private and
keep_home. Every question that Windows won't answer gets "", 0 or False.
"""
import ctypes
import os
import subprocess

ADMINS, SYSTEM, USERS, SIGNED_IN = "S-1-5-32-544", "S-1-5-18", "S-1-5-32-545", "S-1-5-11"


def _dll(name):
    """A copy of the DLL of this file's own: the argument types set here stay here."""
    return ctypes.WinDLL(name, use_last_error=True)


def _sid_text(sid):
    text = ctypes.c_wchar_p()
    if not _dll("advapi32").ConvertSidToStringSidW(ctypes.c_void_p(sid), ctypes.byref(text)):
        return ""
    found = text.value or ""
    _dll("kernel32").LocalFree(ctypes.cast(text, ctypes.c_void_p))
    return found


def process_account(pid):
    """The account (its SID) a process runs as. Read from Windows, so a program can't claim another one."""
    k32, adv = _dll("kernel32"), _dll("advapi32")
    k32.OpenProcess.restype = ctypes.c_void_p
    process = k32.OpenProcess(0x1000, False, int(pid)) if pid else None  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return ""
    token = ctypes.c_void_p()
    try:
        if not adv.OpenProcessToken(ctypes.c_void_p(process), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
            return ""
        buf, size = ctypes.create_string_buffer(512), ctypes.c_ulong()
        if not adv.GetTokenInformation(token, 1, buf, len(buf), ctypes.byref(size)):  # TokenUser
            return ""
        return _sid_text(ctypes.c_void_p.from_buffer(buf).value)
    finally:
        if token:
            k32.CloseHandle(token)
        k32.CloseHandle(ctypes.c_void_p(process))


def same_account(pid):
    """Whether a process runs as the account this program runs as (as administrator or not)."""
    theirs = process_account(pid)
    return bool(theirs) and theirs == process_account(os.getpid())


def tcp_pid(port, peer=0):
    """The process that has this port of 127.0.0.1: listening on it, or with `peer`, connected from it to that port."""
    get, size = _dll("iphlpapi").GetExtendedTcpTable, ctypes.c_ulong(0)
    table = None
    for _ in range(5):  # (the table can grow between asking its size and reading it)
        answer = get(table, ctypes.byref(size), False, 2, 5, 0)  # AF_INET, TCP_TABLE_OWNER_PID_ALL
        if table is not None and not answer:
            break
        table = ctypes.create_string_buffer(size.value + 4096)
        size.value = len(table)
    else:
        return 0
    rows = ctypes.cast(table, ctypes.POINTER(ctypes.c_uint32))
    swap = lambda v: (v & 0xFF) << 8 | v >> 8 & 0xFF  # ports are kept in network order
    home = 0x0100007F
    for i in range(rows[0]):
        state, addr, own, _, far, pid = rows[1 + i * 6:7 + i * 6]
        if swap(own) == port and addr == home and (swap(far) == peer and state != 2 if peer else state == 2):  # 2: listening
            return pid
    return 0


def owner(path):
    """The account (its SID) that owns a file or folder: the one that made it."""
    adv, sid, held = _dll("advapi32"), ctypes.c_void_p(), ctypes.c_void_p()
    if adv.GetNamedSecurityInfoW(ctypes.c_wchar_p(path), 1, 1, ctypes.byref(sid), None, None, None, ctypes.byref(held)):  # SE_FILE_OBJECT, OWNER
        return ""
    try:
        return _sid_text(sid.value) if sid.value else ""
    finally:
        _dll("kernel32").LocalFree(held)


def is_person(sid):
    """Whether a SID is a user account that exists: not a group like Administrators, nor an account from a Windows since reinstalled."""
    adv, raw = _dll("advapi32"), ctypes.c_void_p()
    if not sid or not adv.ConvertStringSidToSidW(ctypes.c_wchar_p(sid), ctypes.byref(raw)):
        return False
    try:
        name, domain, use = ctypes.create_unicode_buffer(300), ctypes.create_unicode_buffer(300), ctypes.c_int()
        ok = adv.LookupAccountSidW(None, raw, name, ctypes.byref(ctypes.c_ulong(300)), domain, ctypes.byref(ctypes.c_ulong(300)), ctypes.byref(use))
        return bool(ok) and use.value == 1  # SidTypeUser
    finally:
        _dll("kernel32").LocalFree(raw)


def someone_elses(path):
    """Whether another person's account on this PC owns a file or folder. False when there's nothing there, or no telling."""
    sid = owner(path)
    return bool(sid) and sid != process_account(os.getpid()) and is_person(sid)


def _permissions(folder, *grants):
    exe = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "icacls.exe")
    run = lambda *args: subprocess.run([exe, folder, *args], capture_output=True, timeout=60, creationflags=0x08000000).returncode == 0
    me = process_account(os.getpid())
    if not me:
        return False
    try:
        done = run("/inheritance:r", "/grant:r", *(f"*{sid}:(OI)(CI)F" for sid in (SYSTEM, ADMINS, me)), *grants)
        if done:
            probe = os.path.join(folder, f".setup-{os.getpid()}")  # still this account's to write in, or it goes back as it was
            open(probe, "w").close()
            os.remove(probe)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        run("/reset")
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def keep_private(folder):
    """A folder only this account, Windows and administrators can open (a new folder on C: is open to every account)."""
    return _permissions(folder)


def keep_home(folder):
    """The folder around it: other accounts can still look, and add and change what's in the other folders (ROMs), as in any
    new folder on C:, but not rename the folder itself and put another in its place."""
    return _permissions(folder, f"*{USERS}:(OI)(CI)RX", f"*{SIGNED_IN}:(RX,WD,AD)", f"*{SIGNED_IN}:(OI)(CI)(IO)M")
