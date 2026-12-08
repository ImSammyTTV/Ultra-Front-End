"""The built-in browser (Windows): one fullscreen page in WebView2, worked with a controller. A program of its own
(frontend.py --browser), so web pages are never inside the frontend's own window and get no way into the app.

Left stick moves the pointer, A clicks, right stick scrolls, B goes back, X the start page, Y the keyboard,
View adds or removes a bookmark, LB and RB zoom, Start closes. A bar at the bottom of every page shows these.
Xbox-style pads are read through XInput, a Steam Controller through its own reports."""
import ctypes
import ctypes.wintypes as W
import json
import os
import threading
import time

import webview

import server

TITLE = "Browser - UFE"  # not "Ultra Front End...": the helper would take it for the frontend and send it the menu presses
HOME = f"http://127.0.0.1:{server.PORT}/browser.html"
MARKS = "browser-bookmarks.json"

UP, DOWN, LEFT, RIGHT, START, VIEW, LB, RB, A, B, X, Y = 0x1, 0x2, 0x4, 0x8, 0x10, 0x20, 0x100, 0x200, 0x1000, 0x2000, 0x4000, 0x8000
KEYS = [  # the keyboard: two layers of rows; the words are keys of their own
    [list("1234567890"), list("qwertyuiop"), list("asdfghjkl") + ["@"], list("zxcvbnm,./"), ["#+=", "Space", "Delete", "Enter"]],
    [list("!\"#$%&'()*"), list("+-=_:;?<>^"), list("[]{}\\|`~@€"), list("QWERTYUIOP"), ["abc", "Space", "Delete", "Enter"]],
]


# A Steam Controller's report 0x42: (byte, bit) of each button, and where the sticks are (server.STEAM_PAD, PT_BITS in app.js)
STEAM_BITS = {A: (2, 0), B: (2, 1), X: (2, 2), Y: (2, 3), UP: (3, 5), DOWN: (3, 2), LEFT: (3, 4), RIGHT: (3, 3),
              LB: (4, 3), RB: (3, 1), VIEW: (3, 6), START: (2, 6)}


def steam_state(report):
    """(buttons as XInput's bits, [lx, ly, rx, ry]) from a Steam Controller report."""
    buttons = sum(bit for bit, (byte, n) in STEAM_BITS.items() if report[byte] >> n & 1)
    return buttons, [int.from_bytes(report[i:i + 2], "little", signed=True) for i in (10, 12, 14, 16)]


def steam_reader(path, active):
    """Keep the latest report in server.PAD_RAW (read alongside Steam and the helper, as the helper does)."""
    k32 = ctypes.WinDLL("kernel32")
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.CreateFileW.argtypes = [ctypes.c_wchar_p, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD, W.DWORD, ctypes.c_void_p]
    k32.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.c_void_p]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k32.CreateFileW(path, 0x80000000, 3, None, 3, 0, None)
    if h not in (None, ctypes.c_void_p(-1).value):
        buf, got = ctypes.create_string_buffer(256), W.DWORD()
        while k32.ReadFile(h, buf, 256, ctypes.byref(got), None):
            if got.value >= 30 and buf.raw[0] == 0x42:
                server.PAD_RAW[0], server.PAD_RAW[1] = buf.raw[:30], time.time()
        k32.CloseHandle(h)
    active.discard(path)


def watch_steam(closed):
    active = set()
    while True:
        for path in server.steam_hid_paths():
            if path not in active:
                active.add(path)
                threading.Thread(target=steam_reader, args=[path, active], daemon=True).start()
        if closed.wait(10):
            return


BUSY = {"stick": False, "face": False}  # what the controller is doing now, for mouse_guard


def mouse_guard():
    """Steam also turns a controller into a mouse (its Desktop Layout), which would scroll or click a second time. Faked
    mouse input that isn't ours is dropped while a stick or a button this browser uses is in play; the trackpads, triggers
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
    if user32.SetWindowsHookExW(14, callback, k32.GetModuleHandleW(None), 0):
        msg = W.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass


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


def keyboard_js(layer, row, col):
    """Draw (or, with layer None, remove) the keyboard over the page. It only shows what's picked: the controller does the
    typing from here, so nothing on the page has to answer, and the box being typed in keeps the focus. Made element by
    element with styles set as properties, which pages' security rules allow."""
    rows = "null" if layer is None else json.dumps(KEYS[layer])
    return """(() => {
  document.getElementById('ufe-kb')?.remove();
  const rows = %s; if (!rows) return;
  const el = (parent, css) => { const d = document.createElement('div'); Object.assign(d.style, css); parent.appendChild(d); return d; };
  const box = el(document.documentElement, { position: 'fixed', left: '50%%', bottom: '7vh', transform: 'translateX(-50%%)', zIndex: 2147483647,
    background: 'rgba(18,20,26,.96)', padding: '1.2vh', borderRadius: '1.5vh', font: '600 2.4vh system-ui, sans-serif', pointerEvents: 'none' });
  box.id = 'ufe-kb';
  rows.forEach((keys, r) => { const line = el(box, { display: 'flex', justifyContent: 'center', gap: '.6vh', margin: '.6vh 0' });
    keys.forEach((k, c) => { const on = r === %d && c === %d;
      el(line, { minWidth: '5vh', padding: '1.2vh 1vh', textAlign: 'center', borderRadius: '.8vh', color: on ? '#000' : '#fff',
        background: on ? '#fff' : '#343844' }).textContent = k; }); });
})()""" % (rows, row, col)


def hints_js(typing):
    """The bar along the bottom saying what each button does, drawn like the buttons. Clicks pass through it."""
    pad = [("A", "#3fae4e", "Type"), ("X", "#2f7fe0", "Delete"), ("☰", "", "Enter"), ("B", "#d9453d", "Close keyboard"), ("✛", "", "Choose")] if typing else [
        ("L", "", "Pointer"), ("A", "#3fae4e", "Click"), ("R", "", "Scroll"), ("B", "#d9453d", "Back"), ("X", "#2f7fe0", "Home"),
        ("Y", "#e0a71f", "Keyboard"), ("⧉", "", "Bookmark"), ("LB RB", "", "Zoom"), ("☰", "", "Close")]
    return """(() => {
  document.getElementById('ufe-hints')?.remove();
  const el = (parent, css, text) => { const d = document.createElement('div'); Object.assign(d.style, css); if (text) d.textContent = text; parent.appendChild(d); return d; };
  const bar = el(document.documentElement, { position: 'fixed', left: 0, right: 0, bottom: 0, zIndex: 2147483647, display: 'flex', flexWrap: 'wrap', justifyContent: 'center',
    gap: '2.4vh', padding: '1vh', background: 'rgba(10,12,18,.88)', color: '#fff', font: '600 1.8vh system-ui, sans-serif', pointerEvents: 'none' });
  bar.id = 'ufe-hints';
  for (const [key, colour, what] of %s) {
    const item = el(bar, { display: 'flex', alignItems: 'center', gap: '.8vh', whiteSpace: 'nowrap' });
    const stick = key === 'L' || key === 'R';
    el(item, { minWidth: '3vh', height: '3vh', padding: key.length > 1 ? '0 .8vh' : 0, display: 'flex', alignItems: 'center', justifyContent: 'center', boxSizing: 'border-box',
      borderRadius: '1.5vh', background: colour || '#2a2f3d', border: stick ? '.4vh solid #aeb6cc' : '0' }, key);
    el(item, {}, what);
  }
})()""" % json.dumps(pad)


class Browser:
    def __init__(self, window):
        self.window = window
        self.kb = None  # the keyboard's [layer, row, column] while it's up

    def js(self, code):
        try:
            return self.window.evaluate_js(code)
        except Exception:
            return None

    def draw(self):
        self.js(keyboard_js(*(self.kb or (None, 0, 0))))
        self.js(hints_js(bool(self.kb)))

    def clicked(self):
        """A click that landed in a text box brings the keyboard up by itself."""
        time.sleep(0.2)
        if not self.kb and self.js("""(() => { const e = document.activeElement; return !!e && (e.isContentEditable || e.tagName === 'TEXTAREA'
                || (e.tagName === 'INPUT' && /^(text|search|email|url|password|tel|number)$/.test(e.type))); })()"""):
            self.kb = [0, 1, 0]
            self.draw()

    def loaded(self):
        if (self.window.get_current_url() or "").split("?")[0] == HOME:
            self.js(f"show({json.dumps(server.load(MARKS, []))})")
        self.draw()

    def bookmark(self):
        url = self.window.get_current_url() or ""
        if not url.startswith(("http://", "https://")) or url.startswith(HOME):
            return
        marks = server.load(MARKS, [])
        kept = [m for m in marks if m.get("url") != url]
        added = len(kept) == len(marks)
        if added:
            kept = (kept + [{"url": url, "title": str(self.js("document.title") or url)[:80]}])[-30:]
        server.store(MARKS, kept)
        self.note("Bookmark added" if added else "Bookmark removed")

    def note(self, text):
        self.js("""(() => { const d = document.createElement('div'); d.textContent = %s;
  Object.assign(d.style, { position: 'fixed', top: '3vh', left: '50%%', transform: 'translateX(-50%%)', zIndex: 2147483647,
    background: '#12141a', color: '#fff', padding: '1.4vh 2.4vh', borderRadius: '1vh', font: '600 2.2vh system-ui, sans-serif' });
  document.documentElement.appendChild(d); setTimeout(() => d.remove(), 2000); })()""" % json.dumps(text))

    def keyboard_press(self, button):
        layer, row, col = self.kb
        rows = KEYS[layer]
        if button in (UP, DOWN):
            to = (row + (1 if button == DOWN else -1)) % len(rows)
            col = round(col * (len(rows[to]) - 1) / max(1, len(rows[row]) - 1))  # about the same place across
            row = to
        elif button in (LEFT, RIGHT):
            col = (col + (1 if button == RIGHT else -1)) % len(rows[row])
        elif button == A:
            k = rows[row][col]
            if k in ("#+=", "abc"):
                layer = 1 - layer
            elif k == "Delete":
                tap(0x08)
            elif k == "Enter":
                tap(0x0D)
            else:
                type_text(" " if k == "Space" else k)
            if k == "Enter":
                self.kb = None
                return self.draw()
        elif button == X:
            return tap(0x08)
        elif button == START:
            tap(0x0D)
            self.kb = None
            return self.draw()
        elif button in (B, Y):
            self.kb = None
            return self.draw()
        else:
            return
        self.kb = [layer, row, col]
        self.draw()

    def press(self, button):
        if self.kb:
            return self.keyboard_press(button)
        if button == B:
            self.js("history.back()")
        elif button == X:
            self.window.load_url(HOME)
        elif button == Y:
            self.kb = [0, 1, 0]
            self.draw()
        elif button == VIEW:
            self.bookmark()
        elif button in (LB, RB):  # Ctrl + wheel
            send(key(0x11), mouse(0x0800, 120 if button == RB else -120), key(0x11, flags=2))
        elif button == START:
            self.window.destroy()


def in_front(user32):
    pid = W.DWORD()
    user32.GetWindowThreadProcessId(ctypes.c_void_p(user32.GetForegroundWindow()), ctypes.byref(pid))
    return pid.value == os.getpid()


def controller(closed, active, engage, press, typing=lambda: False, clicked=None):
    """Read the controllers about 100 times a second, acting only while active() (the browser, or a launcher, is in front).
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
        if pressed & A and not typing():
            send(mouse(0x0002))  # down now, up on release: dragging and holding work
            held_click = True
            pressed &= ~A
        if released & A and held_click:
            send(mouse(0x0004))
            held_click = False
            if clicked:
                threading.Thread(target=clicked, daemon=True).start()
        for bit in (UP, DOWN, LEFT, RIGHT, A, B, X, Y, VIEW, LB, RB, START):
            if pressed & bit:
                if bit in (UP, DOWN, LEFT, RIGHT) and not typing():  # the d-pad is the arrow keys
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


# ---------- the same pointer for game launchers' own windows (Quick Access › Controller mouse) ----------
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


def launcher_mouse():
    """Runs in the helper for as long as it does; reads nothing while the setting is off."""
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    seen = {"at": 0.0, "on": False}

    def active():
        if time.time() - seen["at"] > 0.3:
            pid = W.DWORD()
            user32.GetWindowThreadProcessId(ctypes.c_void_p(user32.GetForegroundWindow()), ctypes.byref(pid))
            seen.update(at=time.time(), on=bool(pid.value) and not server.overlay_open()
                        and launcher_window(server.process_image(pid.value) or "", server.foreground_title()))
        return seen["on"]

    def engage(on):
        server.PAD_MOUSE["active"] = on  # watch_key_guard keeps Steam's desktop keys out meanwhile
    guard = None
    while True:
        if server.config().get("padMouse"):
            if not guard:  # a hook on the whole PC's mouse: only once the setting has been on
                guard = threading.Thread(target=mouse_guard, daemon=True)
                guard.start()
            off = threading.Event()

            def watch():
                while server.config().get("padMouse"):
                    time.sleep(1)
                off.set()
            threading.Thread(target=watch, daemon=True).start()
            controller(off, active, engage, launcher_press)
            engage(False)
        time.sleep(1)


def main():
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False  # links for a new tab open here: there's one page
    window = webview.create_window(TITLE, HOME, fullscreen=True, zoomable=True, text_select=True, background_color="#070c1a")  # no js_api
    browser, closed = Browser(window), threading.Event()
    window.events.loaded += browser.loaded
    window.events.closed += closed.set

    def run():
        window.events.shown.wait(15)
        user32 = ctypes.windll.user32
        hwnd = server.frontend_window(TITLE)
        if hwnd:
            server.take_foreground(hwnd)
        user32.SetCursorPos(user32.GetSystemMetrics(0) // 2, user32.GetSystemMetrics(1) // 2)
        threading.Thread(target=watch_steam, args=[closed], daemon=True).start()
        threading.Thread(target=server.key_guard_hook, daemon=True).start()
        threading.Thread(target=mouse_guard, daemon=True).start()
        shutting = threading.Event()

        def engage(front):
            server.KEY_GUARD["on"] = front
            if front and not shutting.is_set():  # Steam puts its own keyboard on X
                shutting.set()
                threading.Thread(target=lambda: (server.keep_steam_keyboard_shut(), shutting.clear()), daemon=True).start()
        controller(closed, lambda: in_front(user32), engage, browser.press, lambda: bool(browser.kb), browser.clicked)

    # its own profile, kept between starts, so sign-ins stay here and apart from the frontend and other browsers
    webview.start(run, private_mode=False, storage_path=os.path.join(server.DATA, "webview-browser"))
    back = server.frontend_window()
    if back:
        server.raise_window(back, 2)
    os._exit(0)
