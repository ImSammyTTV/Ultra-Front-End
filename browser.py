"""The controller as a mouse (Windows), for windows that don't take a controller themselves: game launchers (Quick
Access › Controller mouse) and the PC's own web browser when it's opened with the Browser button.

Left stick moves the pointer, A clicks, right stick scrolls, the d-pad is the arrow keys.
Xbox-style pads are read through XInput, a Steam Controller, PlayStation or Switch pad through its own reports."""
import ctypes
import ctypes.wintypes as W
import os
import sys
import threading
import time

import server

MAC = sys.platform == "darwin"  # macOS test build: none of this there (no XInput, no Windows input or registry)

UP, DOWN, LEFT, RIGHT, START, VIEW, LB, RB, A, B, X, Y = 0x1, 0x2, 0x4, 0x8, 0x10, 0x20, 0x100, 0x200, 0x1000, 0x2000, 0x4000, 0x8000


# A Steam Controller's report 0x42: (byte, bit) of each button, and where the sticks are (server.STEAM_PAD, PT_BITS in app.js)
STEAM_BITS = {A: (2, 0), B: (2, 1), X: (2, 2), Y: (2, 3), UP: (3, 5), DOWN: (3, 2), LEFT: (3, 4), RIGHT: (3, 3),
              LB: (4, 3), RB: (3, 1), VIEW: (3, 6), START: (2, 6)}


def steam_state(report):
    """(buttons as XInput's bits, [lx, ly, rx, ry]) from a Steam Controller report."""
    buttons = sum(bit for bit, (byte, n) in STEAM_BITS.items() if report[byte] >> n & 1)
    return buttons, [int.from_bytes(report[i:i + 2], "little", signed=True) for i in (10, 12, 14, 16)]


BUSY = {"stick": False, "face": False}  # what the controller is doing now, for mouse_guard
GUARD = {"thread": 0}  # mouse_guard's Windows thread while its hook is in, so it can be told to take it out


def mouse_guard():
    """Steam also turns a controller into a mouse (its Desktop Layout), which would scroll or click a second time. Faked
    mouse input that isn't ours is dropped while a stick or a button used here is in play; the trackpads, triggers
    and a real mouse still work. (Its keys are dropped by server.key_guard_hook, as in games.)"""
    user32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")

    class Info(ctypes.Structure):
        _fields_ = [("pt", W.POINT), ("data", W.DWORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", ctypes.c_size_t)]
    proto = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, W.WPARAM, W.LPARAM)
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, W.WPARAM, W.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, proto, ctypes.c_void_p, W.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    k32.GetModuleHandleW.restype = ctypes.c_void_p

    def on_mouse(code, wparam, lparam):
        if code == 0 and server.KEY_GUARD["on"]:
            m = ctypes.cast(lparam, ctypes.POINTER(Info)).contents
            if m.flags & 1 and m.extra != server.OWN_KEYS:
                # moves and wheel while a stick is pushed; clicks while a face or shoulder button is held
                if BUSY["stick"] if wparam in (0x200, 0x20A, 0x20E) else BUSY["face"]:
                    return 1
        return user32.CallNextHookEx(None, code, wparam, lparam)
    callback = proto(on_mouse)
    hook = user32.SetWindowsHookExW(14, callback, k32.GetModuleHandleW(None), 0)
    if hook:
        msg = W.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # gives this thread its message queue, so the quit below can arrive
        GUARD["thread"] = k32.GetCurrentThreadId()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:  # (ends on the quit message from stop_mouse_guard)
            pass
        GUARD["thread"] = 0
        user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        user32.UnhookWindowsHookEx(hook)


def stop_mouse_guard(thread):
    """Takes the hook out again: every mouse event on the PC, in games too, waits on it while it's in."""
    for _ in range(30):
        if not thread.is_alive():
            return
        if GUARD["thread"]:
            ctypes.WinDLL("user32").PostThreadMessageW(GUARD["thread"], 0x0012, 0, 0)  # WM_QUIT
        time.sleep(.1)


class Gamepad(ctypes.Structure):
    _fields_ = [("buttons", W.WORD), ("lt", ctypes.c_ubyte), ("rt", ctypes.c_ubyte), ("lx", ctypes.c_short),
                ("ly", ctypes.c_short), ("rx", ctypes.c_short), ("ry", ctypes.c_short)]


class State(ctypes.Structure):
    _fields_ = [("packet", W.DWORD), ("pad", Gamepad)]


class MouseInput(ctypes.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("data", W.DWORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", ctypes.c_size_t)]


class KeyInput(ctypes.Structure):
    _fields_ = [("vk", W.WORD), ("scan", W.WORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", ctypes.c_size_t)]


class InputUnion(ctypes.Union):
    _fields_ = [("mouse", MouseInput), ("key", KeyInput)]


class Input(ctypes.Structure):
    _fields_ = [("type", W.DWORD), ("u", InputUnion)]


def send(*inputs):
    arr = (Input * len(inputs))(*inputs)
    ctypes.windll.user32.SendInput(len(inputs), arr, ctypes.sizeof(Input))


def mouse(flags, data=0):
    return Input(0, InputUnion(mouse=MouseInput(0, 0, data & 0xFFFFFFFF, flags, 0, server.OWN_KEYS)))


def key(vk=0, scan=0, flags=0):
    return Input(1, InputUnion(key=KeyInput(vk, scan, flags, 0, server.OWN_KEYS)))


def tap(vk):
    send(key(vk), key(vk, flags=2))


def type_text(ch):
    units = ch.encode("utf-16-le")
    for i in range(0, len(units), 2):
        code = int.from_bytes(units[i:i + 2], "little")
        send(key(scan=code, flags=4), key(scan=code, flags=4 | 2))  # KEYEVENTF_UNICODE


def stick(v, dead=7800):
    """A stick axis as -1..1, nothing inside the dead zone, finer near the middle."""
    if abs(v) <= dead:
        return 0.0
    part = min(1.0, (abs(v) - dead) / (32767 - dead))
    return (part ** 2) * (1 if v > 0 else -1)


def controller(closed, active, engage, press):
    """Read the controllers about 100 times a second, acting only while active() (a launcher, or the web browser, is in front).
    engage(on) guards against Steam's copies, press(button) takes everything but the pointer, scrolling and A's click."""
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    for name in ("xinput1_4", "xinput9_1_0"):
        try:
            xinput = ctypes.WinDLL(name)
            break
        except OSError:
            continue
    else:
        xinput = None
    state, point = State(), W.POINT()
    own = -9.0  # when a PlayStation or Switch pad was last in use
    prev, repeat, held_click, carry, last = None, {}, False, [0.0, 0.0, 0.0, 0.0], time.perf_counter()
    while not closed.wait(0.01):
        now = time.perf_counter()
        dt, last = min(0.05, now - last), now
        buttons, axes = 0, [0.0, 0.0, 0.0, 0.0]
        pads = []
        for i in range(4 if xinput else 0):
            if xinput.XInputGetState(i, ctypes.byref(state)) == 0:
                p = state.pad
                pads.append((p.buttons, (p.lx, p.ly, p.rx, p.ry)))
        if server.PAD_RAW[0] and time.time() - server.PAD_RAW[1] < 0.5:
            pads.append(steam_state(server.PAD_RAW[0]))
        others = list(server.OTHER_PADS.values())
        if any(server.other_pad_busy(p) for p in others):
            own = now
        if now - own < 0.5:  # Steam can show the same pad as an Xbox one too, its buttons in other places
            pads = []
        pads += [(p[0], p[3:]) for p in others]
        for held, values in pads:
            buttons |= held
            for n, v in enumerate(values):
                s = stick(v)
                if abs(s) > abs(axes[n]):
                    axes[n] = s
        front = active()
        engage(front)
        BUSY["stick"], BUSY["face"] = front and any(axes), front and bool(buttons)
        if prev is None or not front:  # what's already held (the A that opened this) doesn't count
            if held_click:
                send(mouse(0x0004))
                held_click = False
            prev = buttons
            if not front:
                closed.wait(0.1)  # nothing to do: look less often
            continue
        pressed, released, prev = buttons & ~prev, prev & ~buttons, buttons
        for d in (UP, DOWN, LEFT, RIGHT):  # held directions repeat
            if pressed & d:
                repeat[d] = now + 0.35
            elif buttons & d and now >= repeat.get(d, now + 1):
                repeat[d] = now + 0.09
                pressed |= d
        if pressed & A:
            send(mouse(0x0002))  # down now, up on release: dragging and holding work
            held_click = True
            pressed &= ~A
        if released & A and held_click:
            send(mouse(0x0004))
            held_click = False
        for bit in (UP, DOWN, LEFT, RIGHT, A, B, X, Y, VIEW, LB, RB, START):
            if pressed & bit:
                if bit in (UP, DOWN, LEFT, RIGHT) :  # the d-pad is the arrow keys
                    tap({UP: 0x26, DOWN: 0x28, LEFT: 0x25, RIGHT: 0x27}[bit])
                else:
                    press(bit)
        speed = user32.GetSystemMetrics(1) * 1.1  # a screen's height in about a second, flat out
        carry[0] += axes[0] * speed * dt
        carry[1] -= axes[1] * speed * dt
        if int(carry[0]) or int(carry[1]):
            user32.GetCursorPos(ctypes.byref(point))
            user32.SetCursorPos(point.x + int(carry[0]), point.y + int(carry[1]))
            carry[0] -= int(carry[0])
            carry[1] -= int(carry[1])
        carry[2] += axes[2] * 1600 * dt
        carry[3] += axes[3] * 1600 * dt
        for n, flag in ((2, 0x01000), (3, 0x0800)):  # sideways wheel, wheel
            if abs(carry[n]) >= 30:
                send(mouse(flag, int(carry[n])))
                carry[n] -= int(carry[n])


# ---------- the same pointer for game launchers' own windows (Quick Access › Controller mouse), and the web browser ----------
LAUNCHERS = {"steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe", "epicwebhelper.exe", "eadesktop.exe", "upc.exe",
             "ubisoftconnect.exe", "uplaywebcore.exe", "galaxyclient.exe", "galaxyclient helper.exe", "battle.net.exe",
             "launcher.exe", "socialclubhelper.exe", "rockstarservice.exe",
             "amazon games.exe", "amazon games ui.exe", "xboxpcapp.exe"}
LAUNCHER_KEYS = {B: [0x1B], START: [0x0D], RB: [0x09], LB: [0x10, 0x09]}  # Escape, Enter, Tab, Shift+Tab


def launcher_window(image, title):
    """Whether a window in front is a launcher's. Not Steam's Big Picture, which takes the controller itself, and
    "launcher.exe" (a name many programs use) only when it's Rockstar's."""
    name = os.path.basename(image).lower()
    if name not in LAUNCHERS or "big picture" in title.lower():
        return False
    return name != "launcher.exe" or "rockstar" in image.lower()


def launcher_press(button):
    keys = LAUNCHER_KEYS.get(button)
    if keys:
        send(*[key(k) for k in keys], *[key(k, flags=2) for k in reversed(keys)])


# Opened with the Browser button: the PC's default browser, worked with the controller until Ultra Front End is back
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe", "zen.exe",
            "librewolf.exe", "waterfox.exe", "chromium.exe", "thorium.exe", "floorp.exe", "osk.exe"}
CTRL, SHIFT, ALT, WIN_KEY = 0x11, 0x10, 0x12, 0x5B
# B back, X the address bar, Y the on-screen keyboard (point and A to type), LB and RB zoom, Start closes the tab
BROWSER_KEYS = {B: [ALT, 0x25], X: [CTRL, 0x4C], Y: [WIN_KEY, CTRL, 0x4F], LB: [CTRL, 0xBD], RB: [CTRL, 0xBB], START: [CTRL, 0x57]}


def default_browser():
    """The program Windows opens web links with, e.g. "chrome.exe", or ""."""
    if MAC:
        return ""
    import winreg
    chosen, prog = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https", ""
    for key_path in (chosen + r"\UserChoiceLatest\ProgId", chosen + r"\UserChoice"):  # newer Windows keeps the first
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
                prog = winreg.QueryValueEx(k, "ProgId")[0]
            break
        except OSError:
            pass
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog + r"\shell\open\command") as k:
            command = winreg.QueryValueEx(k, "")[0]
    except OSError:
        return ""
    path = command.split('"')[1] if command.startswith('"') else command.split(" ")[0]
    return os.path.basename(path).lower()


def browser_press(button):
    if button == VIEW:  # back to Ultra Front End
        back = server.frontend_window()
        if back:
            server.raise_window(back, 2)
        return
    keys = BROWSER_KEYS.get(button)
    if keys:
        send(*[key(k) for k in keys], *[key(k, flags=2) for k in reversed(keys)])


def launcher_mouse():
    """Runs in the helper for as long as it does; reads nothing while the setting is off and no browser was opened."""
    if MAC:
        return
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    seen = {"at": 0.0, "on": False, "web": False}
    mine = default_browser()

    def active():
        if time.time() - seen["at"] > 0.3:
            pid = W.DWORD()
            user32.GetWindowThreadProcessId(ctypes.c_void_p(user32.GetForegroundWindow()), ctypes.byref(pid))
            image, title = (server.process_image(pid.value) or "") if pid.value else "", server.foreground_title()
            name = os.path.basename(image).lower()
            # back in Ultra Front End (after a moment for the browser to appear), or a game started: the browsing is over
            if server.BROWSE["on"] and time.time() - server.BROWSE["at"] > 8 and (title.startswith("Ultra Front End") or server.open_session()):
                server.BROWSE["on"] = False
            web = server.BROWSE["on"] and bool(name) and (name in BROWSERS or name == mine or server.BROWSE.get("dialog"))  # (a file picker of the helper's)
            seen.update(at=time.time(), web=web, on=bool(pid.value) and not server.overlay_open()
                        and (web or (bool(server.config().get("padMouse")) and launcher_window(image, title))))
        return seen["on"]

    def engage(on):
        server.PAD_MOUSE["active"] = on  # watch_key_guard keeps Steam's desktop keys out meanwhile
    guard = None
    while True:
        wanted = lambda: server.config().get("padMouse") or server.BROWSE["on"]
        if wanted():
            if not guard:  # a hook on the whole PC's mouse: only while the setting is on or a web page or file picker is open
                guard = threading.Thread(target=mouse_guard, daemon=True)
                guard.start()
            off = threading.Event()

            def watch():
                while wanted():
                    time.sleep(1)
                off.set()
            threading.Thread(target=watch, daemon=True).start()
            controller(off, active, engage, lambda b: browser_press(b) if seen["web"] else launcher_press(b))
            engage(False)
            if not wanted():
                stop_mouse_guard(guard)
                guard = None
        time.sleep(1)
