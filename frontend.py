"""Game Frontend.exe: the helper (server.py) and the fullscreen window in one program.

Build:  python -m PyInstaller "Game Frontend.spec"   (the exe lands in dist/; copy it next to app/ and data/)
"""
import json
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.request

import webview  # noqa: E402

# macOS (a test build, Ultra Front End-mac.spec): the helper and one fullscreen window, nothing else. Every Windows-only step
# below (Setup, the tray, the in-game menu, single-copy and focus tricks, starting the helper as a program of its own) is
# skipped there; macOS itself keeps an app to one copy.
MAC = sys.platform == "darwin"

if __name__ == "__main__" and not MAC:  # Setup and Uninstall (Windows): their own window, before the helper is imported (it sets up a data folder)
    import setup_ui
    if setup_ui.is_setup() or "--uninstall" in sys.argv or setup_ui.first_start_of_download():
        setup_ui.main("uninstall" if "--uninstall" in sys.argv else "install")
        sys.exit()

import server  # noqa: E402
import winuser  # noqa: E402

URL = f"http://127.0.0.1:{server.PORT}"


WEBVIEW_ARGS = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"


def webview_args():
    """Trailers start with sound, like they do in Edge, and no pinch zoom on touch screens. For this process's WebView2 only
    (games started from here inherit the environment), added to any value of the user's own. Returns the undo, for once
    WebView2 has started."""
    var = WEBVIEW_ARGS
    own = os.environ.get(var)
    os.environ[var] = " ".join(filter(None, [own, "--autoplay-policy=no-user-gesture-required --disable-pinch"]))

    def undo():
        if own is None:
            os.environ.pop(var, None)
        else:
            os.environ[var] = own
    return undo


def helper_up():
    try:
        with urllib.request.urlopen(URL + "/api/ping", timeout=1):
            return True
    except OSError:
        return False


def helper_open(path, body=None, timeout=2):
    """A request to the helper (a POST with `body`), with the key it asks for: read each time, as each start of it has another."""
    headers = {"X-UFE-Key": server.read_key(), **({"Content-Type": "application/json", "X-Frontend": "1"} if body is not None else {})}
    return urllib.request.urlopen(urllib.request.Request(URL + path, data=None if body is None else json.dumps(body).encode(), headers=headers), timeout=timeout)


def helper_get(path):
    try:
        with helper_open(path) as r:
            return json.load(r)
    except (OSError, ValueError):
        return None


def helper_is_mine():
    """Whether what answers on the helper's port runs as this Windows account, going by Windows and not by what it says: the
    port is one for the whole PC, so it can be another person's copy, or a program of theirs that sends this window commands."""
    return MAC or winuser.same_account(winuser.tcp_pid(server.PORT) or port_owner(server.PORT))


def helper_is_theirs():
    """Whether something that isn't this account's answers on the helper's port. Asked again before saying so: a helper that
    is just leaving (Exit in the tray, an update) is nobody's for a moment."""
    for _ in range(3):
        if not helper_up() or helper_is_mine():
            return False
        time.sleep(0.3)
    return True


def page_url(path="/"):
    """A page's address for a window of the app, with the pass that lets it in (none from a helper of before there was a key)."""
    made = (helper_get("/api/page-pass") or {}).get("pass")
    return URL + path + (("&" if "?" in path else "?") + "k=" + made if made else "")


def replace_old_helper():
    """After an update the old build can still be running in the tray, and reusing it would keep its old library scan and
    launch code. A helper from another build (or one too old to say) is stopped so this one can take over: True once it's
    gone. Not while it has a game going (its playtime and in-game menu would go with it), and one run from source
    (pythonw server.py) is left alone."""
    if MAC or not getattr(sys, "frozen", False):
        return False
    ping = helper_get("/api/ping")
    if not ping or ping.get("build") in (server.BUILD, "source"):
        return False
    if (server.version_key(ping.get("version") or "0") > server.version_key(server.VERSION)
            and server.load("update.json", {}).get("installing") != server.full_version()):
        return False  # a newer version than this one: an old download opened by mistake uses it
    pid = winuser.tcp_pid(server.PORT) or ping.get("pid") or port_owner(server.PORT)  # (from Windows first, not from what it says)
    image = server.process_image(pid) if pid else ""
    older = server.version_key(ping.get("version") or "0") < server.version_key(server.VERSION)
    # a dev build and a release of the same version are different apps (a dev build asks for its key first): the one
    # opened replaces the other's helper wherever it is, as a newer version does
    older = older or (ping.get("dev") or "") != server.DEV_BUILD
    # nor does a download's helper stay once Setup has installed the app: the installed one takes over, and starts at sign-in from
    # then on. Not while it's scanning or installing something, which would be cut off (an update waits for those too)
    work = ping.get("work") or {}
    working = (ping.get("scan") or {}).get("active") or work.get("install") or any(
        i.get("own") and i.get("state") == "downloading" for i in (work.get("installs") or {}).values())  # (own: a Steam game the app downloads itself)
    older = older or server.installed_copy() and not working
    if not image or (os.path.normcase(os.path.dirname(image)) != os.path.normcase(server.ROOT) and not older):
        # a copy somewhere else of the same version (dist\, another download) keeps its own helper: this one uses it. An
        # older version's helper is replaced wherever it is: the installed app (Setup) next to an old download started
        # with Windows otherwise showed the old download's page under the new version's name
        return False
    running, menu = helper_get("/api/running"), helper_get("/api/overlay")
    if running is None or menu is None or running.get("games") or menu.get("open") or menu.get("recording"):
        if "--background" in sys.argv:
            server.note_start()  # it works, it just waits: an update that started this copy keeps it
        return False
    if pid and pid == os.getppid():  # it started this copy itself (no Steam), which then runs from its unpacked files: go round it
        if server.start_alone(sys.argv[1:]):
            if TRAY.get("mutex"):  # the new copy takes a few seconds to unpack before it looks for this
                import ctypes
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(TRAY["mutex"]))
            os._exit(0)
        return False
    try:
        own = os.path.samefile(server.process_image(os.getppid()), sys.executable)
    except OSError:
        own = False
    if not own:
        return False  # not unpacked by its own launcher but running from another copy's folder (handed on through Steam): that goes with the helper

    def gone(seconds):
        deadline = time.time() + seconds
        while helper_up() and time.time() < deadline:
            time.sleep(0.1)
        return not helper_up()
    if "build" in ping:  # builds from this one on leave when asked, tray icon and all
        try:
            helper_open("/api/quit", {})
        except OSError:
            pass
        if gone(3):
            return True
    if pid:  # not /T: anything it started keeps running
        subprocess.run([os.path.join(server.SYSTEM32, "taskkill.exe"), "/F", "/PID", str(pid)], capture_output=True, creationflags=0x08000000)
    return gone(5)


def start_helper():
    """The helper runs as its own program in the background, like the one started at sign-in, never inside the window: Steam
    counts the window it launched as running for as long as that process lives, and then won't open the frontend again."""
    if MAC:  # (on macOS the helper runs inside the window's program)
        return False
    if not server.start_alone(["--background"] + (["--port", str(server.PORT)] if "--port" in sys.argv else [])):
        return False
    deadline = time.time() + 60  # a first start after an update can be slow; taking the helper in here would bring Steam's problem back
    while time.time() < deadline:
        if (helper_get("/api/ping") or {}).get("build") == server.BUILD:
            return True
        time.sleep(0.2)
    return False


def bring_forward():
    """The helper that asked Steam for this window would have brought it to the front, but this window replaced that helper."""
    for _ in range(150):
        time.sleep(0.2)
        hwnd = server.frontend_window()
        if hwnd:
            return server.raise_window(hwnd)


def open_at_sign_in():
    """Open the window once the helper is up. Through Steam when the frontend has a shortcut there (then a Steam Controller
    is a gamepad in it), so this gives Steam, which starts at sign-in too, a minute to come up. With no shortcut there it
    opens at once: waiting on Steam would only hold it up."""
    deadline = time.time() + 30
    while not helper_up() and time.time() < deadline:
        time.sleep(0.5)
    deadline = time.time() + 60
    while server.steam_shortcut_id(running=False) and not server.steam_shortcut_id() and time.time() < deadline:
        time.sleep(2)
    server.open_frontend()


def port_owner(port):
    """The process listening on the helper's port, for a helper too old to say its own."""
    try:
        out = subprocess.run([os.path.join(server.SYSTEM32, "netstat.exe"), "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace", timeout=10,
                             creationflags=0x08000000).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    for cols in (line.split() for line in out.splitlines()):
        if len(cols) == 5 and cols[1] == f"127.0.0.1:{port}" and cols[2] == "0.0.0.0:0" and cols[4].isdigit():
            return int(cols[4])
    return 0


class Api:
    """Called from the page: B on the home screen, then Exit."""
    def quit(self):
        for w in webview.windows:
            w.destroy()

    def slide(self, show):
        """The in-game overlay slides back out before it closes (or in again, if closing failed)."""
        OVL["closing"] = not show  # the focus is the game's again: take_focus stops claiming it
        OVL["gone"] = not show  # and the backdrop stops following the game
        overlay_slide(bool(show))

    def hide_pointer(self):
        """The page hid the mouse pointer (left still, a controller in use, the screen dimmed), but the window only redraws
        the pointer when the mouse moves: a one-pixel nudge and back makes it go now. Only over this window, in front."""
        if MAC:
            return
        import ctypes
        import ctypes.wintypes as W
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        hwnd = server.frontend_window()
        if not hwnd or user32.GetForegroundWindow() != hwnd:
            return
        pt, r = W.POINT(), W.RECT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
        if r.left <= pt.x < r.right and r.top <= pt.y < r.bottom:
            user32.SetCursorPos(pt.x + (1 if pt.x + 1 < r.right else -1), pt.y)
            user32.SetCursorPos(pt.x, pt.y)


OVL = {}  # the overlay window: hwnd and where it sits, for overlay_slide


def take_focus(overlay_hwnd, seconds=0.0, game_hwnd=None):
    """The overlay holds the focus while it's up, so the game behind stops answering the controller: Steam hands a Steam
    Controller to the window with the focus (and types arrow keys into the overlay: the page ignores those copies), and
    games read their pad only while they have it. Windows can refuse the first try, and a game can take the focus back as
    the overlay appears, so it keeps checking for `seconds`. Back to game gives the focus back.
    Many fullscreen games minimize themselves when they lose the focus: such a game is put straight back on screen, behind
    the overlay and still without the focus, where it keeps running (and drawing) as normal."""
    import ctypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    until = time.time() + seconds
    while not OVL.get("closing"):
        if game_hwnd and user32.IsIconic(ctypes.c_void_p(game_hwnd)):
            OVL["minimized"] = True
            user32.ShowWindow(ctypes.c_void_p(game_hwnd), 4)  # SW_SHOWNOACTIVATE
            OVL["restored_at"] = time.time()
            # on top of the other windows (the frontend's among them), under the overlay: topmost and back lifts it
            user32.SetWindowPos(ctypes.c_void_p(game_hwnd), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0013)  # TOPMOST; NOSIZE|NOMOVE|NOACTIVATE
            user32.SetWindowPos(ctypes.c_void_p(game_hwnd), ctypes.c_void_p(-2), 0, 0, 0, 0, 0x0013)  # NOTOPMOST
            user32.SetWindowPos(ctypes.c_void_p(overlay_hwnd), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0013)  # the overlay above it
        if user32.GetForegroundWindow() != overlay_hwnd and user32.IsWindowVisible(ctypes.c_void_p(overlay_hwnd)):
            server.take_foreground(overlay_hwnd)
        # often at first: a game that minimizes is back before it shows. After `seconds` it still watches, slowly, for as long
        # as the menu is up: a game (or its store's own overlay) that takes the focus back would answer the controller again
        time.sleep(0.02 if time.time() < until else 0.25)


def keep_game_focus(overlay_hwnd, game_hwnd, seconds=1.5):
    """The game keeps the focus as the menu appears (this program's own windows can take it as they're shown)."""
    import ctypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    until = time.time() + seconds
    while game_hwnd and time.time() < until and not OVL.get("closing"):
        if user32.GetForegroundWindow() == overlay_hwnd:
            server.take_foreground(game_hwnd)
        time.sleep(0.05)


def game_still(x, y, w, h):
    """The game's screen as it is now (a PIL image), for freeze_cover, or None."""
    try:
        from PIL import ImageGrab
        return ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).convert("RGB")
    except Exception:
        return None


def freeze_cover(img, x, y, w, h, overlay_hwnd):
    """A still of the game over the whole screen, just under the overlay, while the focus moves to the overlay. Games that
    minimize themselves when they lose the focus (Hades II) would show the frontend behind them for a frame or two; with
    this up, what shows is the game as it was. A layered window made from the finished picture: Windows composites it
    as it is, with no painting and no fade. Returns an Event that takes it away once set, or None."""
    shown, done = threading.Event(), threading.Event()
    threading.Thread(target=cover_window, args=[img, x, y, w, h, overlay_hwnd, shown, done], daemon=True).start()
    return done if shown.wait(0.5) else None


def cover_window(img, x, y, w, h, overlay_hwnd, shown, done):
    import ctypes
    import ctypes.wintypes as W
    user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD), ("biBitCount", W.WORD),
                    ("biCompression", W.DWORD), ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG),
                    ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]

    class Blend(ctypes.Structure):
        _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    user32.GetDC.restype = gdi32.CreateCompatibleDC.restype = gdi32.CreateDIBSection.restype = gdi32.SelectObject.restype = ctypes.c_void_p
    user32.GetDC.argtypes = [ctypes.c_void_p]
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.POINTER(BIH), W.UINT, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, W.DWORD]
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.DeleteObject.argtypes = gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    user32.UpdateLayeredWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(W.POINT), ctypes.POINTER(W.SIZE), ctypes.c_void_p,
                                           ctypes.POINTER(W.POINT), W.DWORD, ctypes.POINTER(Blend), W.DWORD]
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
    user32.DestroyWindow.argtypes = [ctypes.c_void_p]
    user32.PeekMessageW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, W.UINT, W.UINT, W.UINT]
    user32.TranslateMessage.argtypes = user32.DispatchMessageW.argtypes = [ctypes.c_void_p]
    hwnd = screen = mem = bmp = None
    try:
        # layered, a tool window (no taskbar button), never activated, topmost; a plain popup: no caption, no animation
        hwnd = user32.CreateWindowExW(0x80000 | 0x80 | 0x08000000 | 0x8, "Static", None, 0x80000000, x, y, w, h, None, None, None, None)
        if not hwnd:
            return
        off = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 3, ctypes.byref(off), 4)  # DWMWA_TRANSITIONS_FORCEDISABLED
        pic = img.resize((w, h)) if img.size != (w, h) else img
        r, g, b = pic.split()
        from PIL import Image
        data = Image.merge("RGBA", (b, g, r, Image.new("L", pic.size, 255))).tobytes()  # BGRA, opaque
        info = BIH(ctypes.sizeof(BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)  # top-down
        screen = user32.GetDC(None)
        mem = gdi32.CreateCompatibleDC(screen)
        bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(mem, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        ctypes.memmove(bits, data, len(data))
        old = gdi32.SelectObject(mem, bmp)
        user32.UpdateLayeredWindow(hwnd, screen, ctypes.byref(W.POINT(x, y)), ctypes.byref(W.SIZE(w, h)), mem, ctypes.byref(W.POINT(0, 0)),
                                   0, ctypes.byref(Blend(0, 0, 255, 1)), 2)  # AC_SRC_OVER, opaque, AC_SRC_ALPHA; ULW_ALPHA
        gdi32.SelectObject(mem, old)
        user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
        user32.SetWindowPos(ctypes.c_void_p(overlay_hwnd), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0013)  # the overlay stays above it
        shown.set()
        msg = W.MSG()
        while not done.wait(0.01):  # this thread owns the window: it answers Windows while the still is up
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
    except Exception:
        pass
    finally:
        if hwnd:
            user32.DestroyWindow(hwnd)
        if bmp:
            gdi32.DeleteObject(bmp)
        if mem:
            gdi32.DeleteDC(mem)
        if screen:
            user32.ReleaseDC(None, screen)


def lift_cover(done, game_hwnd, since=0.0, longest=2.0):
    """Take the still away as soon as the game is back on screen behind the overlay and has drawn a new frame since the
    focus moved (the live capture says when): a fraction of a second, at most two."""
    import ctypes
    user32 = ctypes.windll.user32
    start, steady = time.time(), 0
    time.sleep(0.06)
    while time.time() - start < longest:
        steady = steady + 1 if not (game_hwnd and user32.IsIconic(ctypes.c_void_p(game_hwnd))) else 0
        drawn = OVL.get("frame_at", 0) > max(since, OVL.get("restored_at", 0))
        if steady >= 3 and (drawn or time.time() - start > 0.35):  # back, and drawing (or no capture to tell: a moment)
            break
        time.sleep(0.015)
    done.set()


def overlay_slide(show, ms=190):
    """Slide the overlay in from (or out to) the right edge of the game's screen, as Quick Access does in the frontend. The
    window moves and a region clips it to that screen, so no part of it shows on a monitor beside this one. Moving a window
    doesn't redraw the page, so it's smooth."""
    import ctypes
    hwnd = OVL.get("hwnd")
    if not hwnd:
        return
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    x, y, w, h = OVL["rect"]
    t0 = time.perf_counter()
    while True:
        t = min(1.0, (time.perf_counter() - t0) / (ms / 1000))
        ease = 1 - (1 - t) ** 3 if show else t ** 2  # in: quick then settling; out: gathering speed
        part = int(round(w * (ease if show else 1 - ease)))  # how much of the panel is on screen
        if show:  # a sliver at least: Chromium stops drawing a window that is wholly off the screen
            part = max(part, 2)
        user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), x + (w - part), y, w, h, 0x0050)  # TOPMOST, SHOWWINDOW | NOACTIVATE
        user32.SetWindowRgn(ctypes.c_void_p(hwnd), gdi32.CreateRectRgn(0, 0, part, h), True)
        if t >= 1:
            break
        time.sleep(0.008)
    if show:
        user32.SetWindowRgn(ctypes.c_void_p(hwnd), None, True)  # whole again, as the page expects


# ---------- tray icon (Windows) ----------
# While the helper runs, Game Frontend sits in the notification area: double-click (or Open) brings the frontend up,
# Update library rescans, and the program only quits from Exit there. Closing the window leaves it in the tray.
TRAY = {"icon": None, "quit": threading.Event()}


def tray_icon():
    if MAC:  # no tray on macOS: closing the window quits
        return None
    try:
        import pystray
        from PIL import Image
    except ImportError:
        return None

    def open_(*_):
        server.open_frontend()

    def rescan():
        try:
            helper_open("/api/rescan", {}, 120)
            icon.notify("The library was rescanned.", "Ultra Front End")
        except urllib.error.HTTPError as e:  # 423: the profile in use is locked until its PIN is entered (the helper says so in its own words)
            try:
                said = json.loads(e.read() or b"{}").get("error") if e.code == 423 else ""
            except ValueError:
                said = ""
            icon.notify(said or "The helper didn't answer.", "Ultra Front End")
        except OSError:
            icon.notify("The helper didn't answer.", "Ultra Front End")

    def update(*_):  # a scan can take a while: not on the tray's own thread, which would stop answering
        threading.Thread(target=rescan, daemon=True).start()

    def autostart(*_):
        cfg = server.config()
        on = cfg.get("startup") != "off"
        mode = "off" if on else cfg.get("startupOn") or "background"  # turned back on: the choice it had before
        server.store("config.json", {**cfg, "startup": mode, **({"startupOn": cfg.get("startup")} if on else {})})
        server.set_autostart(mode)

    def quit_(*_):
        icon.stop()
        try:  # the closing animation first, when the window is open
            if webview.windows and webview.windows[0].evaluate_js("window.playOutro ? (playOutro(), true) : false"):
                time.sleep(1.8)
        except Exception:
            pass
        for w in webview.windows:
            w.destroy()
        import ctypes
        hwnd = server.frontend_window()  # the window, when it's a program of its own
        if hwnd:
            ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)  # WM_CLOSE
        stop_children()
        TRAY["quit"].set()
    menu = pystray.Menu(
        pystray.MenuItem("Open Ultra Front End", open_, default=True),
        pystray.MenuItem("Update library", update),
        pystray.MenuItem("Start with Windows", autostart, checked=lambda _: server.config().get("startup") != "off"),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Exit", quit_),
    )
    icon = pystray.Icon("Ultra Front End", Image.open(os.path.join(server.shipped("app"), "icon.png")), "Ultra Front End", menu)
    TRAY["icon"] = icon

    def leave():  # a newer build is taking over: no icon left behind in the tray
        icon.visible = False
        stop_children()
        os._exit(0)
    server.QUIT[0] = leave
    threading.Thread(target=icon.run, daemon=True).start()
    return icon


def stop_children():
    """The helper is leaving: nothing it started may outlive it. An in-game menu would stay on top with nothing to close it,
    a recording would never be saved, and Windows would keep the performance overlay's trace session going."""
    try:
        server.quick_wake_all()  # nothing is left frozen with no way to wake it
    except Exception:
        pass
    proc = server.OVERLAY.get("proc")
    if proc and proc.poll() is None:
        subprocess.run([os.path.join(server.SYSTEM32, "taskkill.exe"), "/T", "/F", "/PID", str(proc.pid)], capture_output=True, creationflags=0x08000000)
    try:
        server.stop_recording()  # finishes the file and adds it to the album
    except Exception:
        pass
    hud = sys.modules.get("hud")  # only there if the helper started it
    if hud:
        hud.stop()


def spawn_games():
    """Start the games the helper hands over. As the window Steam launched, this process passes Steam's controller on to them."""
    while True:
        try:
            with helper_open("/api/spawn/next", timeout=30) as r:
                job = json.load(r)
            if not job:
                continue
            if not helper_is_mine():  # not run, and no hurry to ask that program again
                time.sleep(2)
                continue
            pid, error = 0, ""
            try:
                pid = server.local_spawn(job["cmd"], job["cwd"], bool(job.get("console"))).pid
            except Exception as e:  # (the prompt cancelled, say): said as it is, so the helper doesn't try again itself
                error = str(e) or "The game didn't start"
            helper_open("/api/spawn/done", {"id": job["id"], "pid": pid, "error": error}, 5)
        except Exception:  # a bad reply as well: this thread must keep going for the rest of the session
            time.sleep(2)


def already_open():
    """One frontend window at a time: a second start brings the first to the front and leaves. The mutex lasts as long as this process."""
    if MAC:  # macOS does this itself for an app
        return False
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    TRAY["mutex"] = k32.CreateMutexW(None, False, "GameFrontendWindow" + ("" if server.PORT == 8137 else str(server.PORT)))  # a --port test copy has its own
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    user32 = ctypes.windll.user32
    if other_build_window():
        return False
    hwnd = server.frontend_window()
    if hwnd:
        if user32.IsIconic(ctypes.c_void_p(hwnd)):  # restoring a fullscreen window that isn't minimized would knock it out of fullscreen
            user32.ShowWindow(ctypes.c_void_p(hwnd), 9)  # SW_RESTORE
        user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    return True


def other_build_window():
    """A dev build opened while a release's window is open, or the other way round: they're different apps (a dev build asks
    for its key first), so that window is closed and this one takes over (replace_old_helper then stops its helper). Not while
    a game is going or the in-game menu is open: then it's left alone, as for a second start."""
    if not getattr(sys, "frozen", False):
        return False
    ping = helper_get("/api/ping")
    if not ping or (ping.get("dev") or "") == server.DEV_BUILD:
        return False
    running, menu = helper_get("/api/running"), helper_get("/api/overlay")
    if running is None or menu is None or running.get("games") or menu.get("open") or menu.get("recording"):
        return False
    import ctypes
    user32 = ctypes.windll.user32
    # its window is found through its helper's folder: usually not this one (the installed app and a downloaded dev build)
    pid = ping.get("pid") or port_owner(server.PORT)
    folder = os.path.normcase(os.path.dirname(server.process_image(pid) or "")) if pid else ""
    user32.FindWindowExW.restype = ctypes.c_void_p
    user32.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    hwnd = None
    while folder:
        hwnd = user32.FindWindowExW(None, hwnd, None, "Ultra Front End")
        if not hwnd or os.path.normcase(os.path.dirname(server.process_image(window_pid(hwnd)) or "")) == folder:
            break
    if not folder or not hwnd:
        return False
    user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)  # WM_CLOSE: it closes as if its X was pressed
    deadline = time.time() + 10
    while user32.IsWindow(ctypes.c_void_p(hwnd)) and time.time() < deadline:
        time.sleep(0.2)
    window_log(f"closed the {'release' if server.DEV_BUILD else 'dev build'}'s window to take over")
    return not user32.IsWindow(ctypes.c_void_p(hwnd))


MINIMIZERS = "overlay-games.json"  # {game program: True if it minimizes when it loses the focus}, learned as the menu opens


def minimizes(game_hwnd):
    """Whether this game minimizes itself when the menu takes the focus: None if not seen yet."""
    exe = os.path.basename(server.process_image(window_pid(game_hwnd)) or "").lower() if game_hwnd else ""
    return server.load(MINIMIZERS, {}).get(exe) if exe else None, exe


def window_pid(hwnd):
    import ctypes
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    return pid.value


def overlay():
    """The in-game overlay: a topmost side panel, so the live game stays in full view beside it. (A transparent WebView2
    window shows its own backdrop, not what is behind it, so a full-screen page can't be see-through.)
    With --warm it's made ahead, hidden, while a game runs, and waits for the helper to ask for it: opening is then only
    the slide, with no program to start (which used to hold a still of the game on screen for a second)."""
    import ctypes
    webview_args()
    warm = "--warm" in sys.argv
    scale = ctypes.windll.user32.GetDpiForSystem() / 96 or 1
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    at = {}

    def place():
        """Where the panel goes: the right of the game's screen, Quick Access's width (62% of the height)."""
        sx, sy, sw, sh = game_screen()
        ow = min(int(sh * .62 * OVL.get("scale", 1)), sw)  # wider at a larger UI scale, as Quick Access; never wider than a portrait screen
        at.update(screen=(sx, sy, sw, sh), rect=(sx + sw - ow, sy, ow, sh), game=user32.GetForegroundWindow())
    place()
    cover, still = None, None
    if not warm:  # opened cold: a still goes up first, since this program's own windows can take the focus as they're made
        still, cover = cover_up(at)
    x, y, ow, h = at["rect"]
    window = webview.create_window("Ultra Front End Overlay", page_url("/overlay.html" + ("?warm" if warm else "")),
                                   x=int(x / scale), y=int(y / scale), width=int(ow / scale), height=int(h / scale),
                                   on_top=True, frameless=True, easy_drag=False, background_color="#1c1d1f", hidden=True, js_api=Api())

    def edge_to_edge():
        """Windows keeps a frameless window off the screen edges and rounds it: pin it to the full height, square."""
        window.events.loaded.wait(15)  # hidden until the page and its backdrop are ready, then it slides in
        try:
            raw = int(window.native.Handle.ToInt64())
        except Exception:
            raw = server.frontend_window("Ultra Front End Overlay")
        hwnd = ctypes.c_void_p(raw)
        square = ctypes.c_int(1)  # DWMWCP_DONOTROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(square), ctypes.sizeof(square))
        no_border = ctypes.c_uint(0xFFFFFFFE)  # DWMWA_COLOR_NONE: Windows 11 draws a light edge otherwise
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(no_border), ctypes.sizeof(no_border))
        nonlocal cover, still
        waiting = warm
        while True:  # one program for the whole game: shown when asked for, hidden after, until the game ends
            if waiting:
                window_log("overlay: ready, waiting")
                if not wait_for_wake("open"):
                    os._exit(0)  # the game ended: nothing to open over
                t0 = time.perf_counter()
                place()
                still, cover = cover_up(at)
                window.evaluate_js("wake()")
                window_log(f"overlay: woken, still {'up' if cover else 'not needed'} after {(time.perf_counter() - t0) * 1000:.0f} ms")
            reveal(window, raw, at, still, cover)
            if not wait_for_wake("hide"):
                os._exit(0)
            put_away(window, raw)
            waiting = True
    webview.start(edge_to_edge, private_mode=True, storage_path=os.path.join(server.DATA, "webview-overlay"))
    os._exit(0)


def hud():
    """The card over the game for add-ons: drawn by hudcard.py as a picture with see-through pixels (no browser), so its
    edges are smooth and its glass is see-through. It never takes the focus or the clicks."""
    import hudcard
    hudcard.run(helper_open, game_screen(), window_log)
    os._exit(0)


def wait_for_wake(want):
    """The overlay waits here for the helper: True when the menu is asked for ("open") or put away ("hide"), False when
    the game has ended (or the helper has gone)."""
    while True:
        try:
            with helper_open(f"/api/overlay/wake?want={want}", timeout=30) as r:
                answer = json.load(r)
        except (OSError, ValueError):
            if not helper_up():
                return False
            time.sleep(0.5)
            continue
        if answer.get(want):
            OVL["scale"] = answer.get("scale", OVL.get("scale", 1))  # the page's UI scale, for the panel's width (place)
            if want == "open":  # the game's in-game helper is in place: the menu takes the focus, the game still plays
                OVL["take"] = bool(answer.get("take"))
            return True
        if answer.get("quit"):
            return False


def put_away(window, raw):
    """Hidden again (it has slid out already), its capture stopped, ready for the next time."""
    import ctypes
    OVL["closing"], OVL["gone"] = True, True
    try:
        window.evaluate_js("hidden()")
    except Exception:
        pass
    try:
        from System import Func, Type
        window.native.Invoke(Func[Type](lambda: window.native.Hide()))
    except Exception:
        ctypes.windll.user32.ShowWindow(ctypes.c_void_p(raw), 0)


def cover_up(at):
    """A still of the game over its screen, under the menu, for the moment the focus moves to the menu, if this game
    minimizes itself then (it would flash the desktop otherwise). Games known not to get none: they never stop moving.
    Returns (the still, the Event that lifts it) or (still or None, None)."""
    import ctypes
    known, _ = minimizes(at["game"])
    still = game_still(*at["screen"])
    if known is False or still is None:
        return still, None
    t0 = time.perf_counter()
    cover = freeze_cover(still, *at["screen"], 0)
    window_log(f"overlay: still {'up' if cover else 'too slow'} after {(time.perf_counter() - t0) * 1000:.0f} ms; "
               f"game {'minimized' if at['game'] and ctypes.windll.user32.IsIconic(ctypes.c_void_p(at['game'])) else 'on screen'}")
    return still, cover


def reveal(window, raw, at, still, cover):
    """Show the menu and slide it in over the game, with the game's frosted frame behind it from the first moment."""
    import ctypes
    user32 = ctypes.windll.user32
    hwnd = ctypes.c_void_p(raw)
    x, y, ow, h = at["rect"]
    game = at["game"]
    if True:
        sx, sy = at["screen"][:2]
        if still is not None:  # the first frame from the still just taken; the live capture takes over within a frame or two
            try:
                window.evaluate_js(f"frost('{frost_url(still.crop((x - sx, y - sy, x - sx + ow, y - sy + h)), scale=3)}')")
            except Exception:
                pass
        OVL.update(hwnd=raw, rect=(x, y, ow, h), closing=False, gone=False, minimized=False, frame_at=0.0)
        threading.Thread(target=live_backdrop, args=[window, game, x, y, ow, h], daemon=True).start()  # frames from now on
        # at the screen's right edge with only a sliver in its region: showing it (below) can't put a dark, still empty
        # panel in view; the slide brings it in once the page has drawn (a window wholly off screen wouldn't draw at all)
        user32.SetWindowRgn(hwnd, ctypes.windll.gdi32.CreateRectRgn(0, 0, 2, h), False)
        user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), x + ow - 2, y, ow, h, 0x0010)  # HWND_TOPMOST, SWP_NOACTIVATE, still hidden
        try:  # shown through WinForms, so the page inside starts drawing (a window shown by Windows alone stays blank);
            from System import Func, Type  # not window.show(), which would take the focus from the game
            window.native.Invoke(Func[Type](lambda: window.native.Show()))
        except Exception:
            window.show()
        # from now: the game stops taking the controls, and if it minimized it goes straight back behind the still
        focus_at = time.time()
        if server.config().get("menuSound", True) and not OVL.get("take"):  # the game keeps the focus, so one that goes silent without it plays on (more
            threading.Thread(target=keep_game_focus, args=[raw, game], daemon=True).start()  # quietly: menu_duck); it also still reads the controller
        else:
            threading.Thread(target=take_focus, args=[raw, 3, game], daemon=True).start()
        window.evaluate_js("document.body.classList.add('on')")
        deadline = time.time() + 0.8  # drawn, frosted and faded in before any of it comes into view (else a dark block shows)
        while time.time() < deadline:
            try:
                if window.evaluate_js("(!document.body.style.backgroundImage || document.body.classList.contains('glass')) && getComputedStyle(document.body).opacity === '1'"):
                    break
            except Exception:
                break
            time.sleep(0.03)
        time.sleep(0.05)  # that frame on screen
        if cover:  # away as soon as the game is back on screen and drawing behind the menu
            threading.Thread(target=lift_cover, args=[cover, game, focus_at], daemon=True).start()
        try:
            overlay_slide(True)
        except Exception:
            user32.SetWindowRgn(hwnd, None, True)
            user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), x, y, ow, h, 0x0050)  # HWND_TOPMOST, SWP_SHOWWINDOW | SWP_NOACTIVATE
        time.sleep(0.2)  # a game that minimized itself is back on screen by now
        try:  # the keys go to the page, not just its window: a keyboard works the menu too
            from System import Func, Type
            window.native.Invoke(Func[Type](lambda: window.native.browser.webview.Focus()))
        except Exception:
            pass
        if not OVL.get("take"):  # (with the helper a game doesn't minimize: nothing to learn for the times without it)
            threading.Thread(target=note_minimizes, args=[game], daemon=True).start()


def note_minimizes(game):
    """Remember whether this game minimized itself when the menu took the focus: one that doesn't needs no still next time."""
    time.sleep(3.2)  # take_focus has watched for 3 seconds by then
    known, exe = minimizes(game)
    seen = bool(OVL.get("minimized"))
    if exe and known is not seen:
        try:
            server.store(MINIMIZERS, {**server.load(MINIMIZERS, {}), exe: seen})
        except OSError:
            pass
        window_log(f"overlay: {exe} {'minimizes' if seen else 'stays on screen'} when the menu opens")


FROST_SCALE = 6  # the frost is worked on at a sixth of the size: blurred anyway, and quick


FROST_BLUR = 24  # the blur's reach in screen pixels, whatever size the frost is worked on at


def frost_url(img, scale=None):
    """A frosted version of the game behind the overlay, as a small data URL the page stretches over its background:
    blurred, and darkened only a little, so the game shows through while white text stays readable. Shrunk by averaging
    (no blocks), blurred to the same reach at any size, and saved well enough that the blur shows no JPEG banding."""
    import base64
    import io
    from PIL import ImageFilter
    scale = scale or FROST_SCALE
    small = img.convert("RGB").reduce(scale)
    small = small.filter(ImageFilter.GaussianBlur(FROST_BLUR / scale)).point(lambda v: int(v * .72 + 6))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def frosted_backdrop(x, y, w, h):
    """The screen where the overlay opens, frosted, taken before the overlay covers it. None when the capture is blank."""
    try:
        from PIL import ImageGrab, ImageStat
        shot = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).convert("RGB")
        return None if max(ImageStat.Stat(shot).stddev) < 4 else frost_url(shot)  # one flat colour: nothing worth frosting
    except Exception:
        return None


def game_frame(hwnd, x, y, w, h):
    """The part of the game's window under the overlay, drawn by the game itself (PrintWindow), so the overlay on top
    isn't in it. None if the game can't be drawn this way (exclusive fullscreen, minimized: black or flat)."""
    import ctypes
    import ctypes.wintypes as W
    from PIL import Image, ImageStat
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    r = W.RECT()
    if user32.IsIconic(ctypes.c_void_p(hwnd)) or not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
        return None
    ox, oy = max(0, x - r.left), max(0, y - r.top)  # where the overlay's area starts inside the game's window
    bw, bh = ox + w, oy + h
    screen = user32.GetDC(None)
    dc, bmp = gdi32.CreateCompatibleDC(screen), gdi32.CreateCompatibleBitmap(screen, bw, bh)
    try:
        gdi32.SelectObject(dc, bmp)
        if not user32.PrintWindow(ctypes.c_void_p(hwnd), dc, 2):  # PW_RENDERFULLCONTENT: DirectX games too
            return None

        class Header(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint32), ("w", ctypes.c_int32), ("h", ctypes.c_int32), ("planes", ctypes.c_uint16),
                        ("bits", ctypes.c_uint16), ("compression", ctypes.c_uint32), ("rest", ctypes.c_uint32 * 5)]
        buf = ctypes.create_string_buffer(bw * bh * 4)
        gdi32.GetDIBits(dc, bmp, 0, bh, buf, ctypes.byref(Header(40, bw, -bh, 1, 32, 0)), 0)
        img = Image.frombuffer("RGBX", (bw, bh), buf, "raw", "BGRX").crop((ox, oy, bw, bh))
        return None if max(ImageStat.Stat(img.resize((32, 64))).stddev) < 3 else img
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, screen)


def wgc_module():
    """Windows Graphics Capture (the windows-capture project's native module, loaded on its own: its Python wrapper would
    pull in OpenCV). None if it isn't there or won't load."""
    import importlib.machinery
    import importlib.util
    try:
        if getattr(sys, "frozen", False):
            pyd = os.path.join(sys._MEIPASS, "windows_capture.pyd")
        else:
            spec = importlib.util.find_spec("windows_capture")
            pyd = os.path.join(list(spec.submodule_search_locations)[0], "windows_capture.pyd") if spec else ""
        if not os.path.isfile(pyd):
            return None
        loader = importlib.machinery.ExtensionFileLoader("windows_capture", pyd)
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("windows_capture", loader))
        loader.exec_module(module)
        return module
    except Exception:
        return None


LIVE_FPS = 30  # backdrop frames a second: smooth behind a blur, and light (about 5 ms of work each)


def live_backdrop(window, game, x, y, w, h):
    """The overlay's backdrop, live: the game's own frames from Windows Graphics Capture (as OBS and the Xbox Game Bar get
    them, from the graphics card, without touching the game), cut to the panel, blurred small and sent to the page about
    30 times a second. Games it can't capture (exclusive fullscreen) keep the older way: a frame drawn a few times a second."""
    import ctypes
    import ctypes.wintypes as W
    from PIL import Image
    wc = wgc_module() if game else None
    if not wc:
        return live_frost(window, game, x, y, w, h)
    r = W.RECT()
    ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(game), ctypes.byref(r))
    latest, ready, frames = [None], threading.Event(), [0]

    def on_frame(frame, buf_len, width, height, stop_list, _timespan):
        if OVL.get("gone"):
            stop_list.append(True)
            return
        try:
            k = width / max(1, r.right - r.left)  # the frame's pixels per screen pixel (DPI, a window bigger than its frame)
            fx, fy = max(0, int((x - r.left) * k)), max(0, int((y - r.top) * k))
            fw, fh = min(width - fx, int(w * k)), min(height - fy, int(h * k))
            if fw < 8 or fh < 8:
                return
            pitch = int(frame.bytes_per_row)
            view = memoryview(frame.buffer_view())[fy * pitch + fx * 4:]  # only the panel's strip is read
            strip = Image.frombuffer("RGB", (fw, fh), view, "raw", "BGRX", pitch, 1)
            latest[0] = frost_url(strip, scale=3)
            frames[0] += 1
            OVL["frame_at"] = time.time()
            ready.set()
        except Exception:
            pass

    try:
        cap = wc.NativeWindowsCapture(on_frame, lambda: None, False, False, None, 1000 // LIVE_FPS, None, None, None, int(game))
        control = cap.start_free_threaded()
    except Exception:
        return live_frost(window, game, x, y, w, h)
    if not ready.wait(1.5):  # nothing comes from a game in exclusive fullscreen
        try:
            control.stop()
        except Exception:
            pass
        window_log("overlay: live capture gave no frames, using drawn frames")
        return live_frost(window, game, x, y, w, h)
    window_log("overlay: live capture")
    try:
        while not OVL.get("gone"):  # the newest frame only: a slow page skips frames rather than falling behind
            if ready.wait(1):
                ready.clear()
                window.evaluate_js(f"frost('{latest[0]}')")
    except Exception:
        pass
    finally:
        try:
            control.stop()
        except Exception:
            pass


def live_frost(window, game, x, y, w, h):
    """Keep the overlay's backdrop following the game: a fresh frosted frame several times a second while it's open. Stops
    (keeping the last frame) if the game can't be drawn, so a game it doesn't work with keeps the opening snapshot."""
    misses = 0
    while not OVL.get("gone"):
        started = time.perf_counter()
        try:
            img = game_frame(game, x, y, w, h) if game else None
        except Exception:
            img = None
        if img is None:
            misses += 1
            if misses >= 3:
                return
        else:
            misses = 0
            window.evaluate_js(f"frost('{frost_url(img)}')")
        time.sleep(max(0.08, (time.perf_counter() - started) * 2))  # about 8 a second, less if the machine is slow


def game_screen():
    """The screen the game is on (the window in front, as the overlay opens), in pixels: x, y, width, height."""
    import ctypes
    import ctypes.wintypes as W

    class Info(ctypes.Structure):
        _fields_ = [("size", W.DWORD), ("monitor", W.RECT), ("work", W.RECT), ("flags", W.DWORD)]
    user32 = ctypes.WinDLL("user32")
    user32.SetProcessDPIAware()  # as pywebview does when it starts: real pixels
    user32.GetForegroundWindow.restype = user32.MonitorFromWindow.restype = ctypes.c_void_p
    user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, W.DWORD]
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    info = Info(ctypes.sizeof(Info))
    if user32.GetMonitorInfoW(user32.MonitorFromWindow(user32.GetForegroundWindow(), 1), ctypes.byref(info)):  # MONITOR_DEFAULTTOPRIMARY
        r = info.monitor
        if r.right > r.left and r.bottom > r.top:
            return r.left, r.top, r.right - r.left, r.bottom - r.top
    return (0, 0) + tuple(server.screen_size())


LOG_CAP = 512 * 1024


def trim_log(path, cap=LOG_CAP):
    """Past the cap, keep the newer half (from a line start)."""
    try:
        if os.path.getsize(path) <= cap:
            return
        with open(path, "rb") as f:
            f.seek(-(cap // 2), 2)
            keep = f.read().split(b"\n", 1)[-1]
        with open(path, "wb") as f:
            f.write(keep)
    except OSError:
        pass


def window_log(line):
    """data/window.log: how each start went, and anything the WebView2 window reports."""
    path = os.path.join(server.DATA, "window.log")
    trim_log(path)
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%m-%d %H:%M:%S')} [{os.getpid()}] {line}\n")
    except OSError:
        pass


class WindowLogHandler(logging.Handler):
    def emit(self, record):
        window_log(f"pywebview {record.levelname.lower()}: {self.format(record)}")


def serving(helper):
    """Wait until the helper thread answers on the port: False if it gave up because the port was taken."""
    deadline = time.time() + 30
    while helper.is_alive() and time.time() < deadline:
        if (helper_get("/api/ping") or {}).get("pid") == os.getpid():
            return True
        time.sleep(0.2)
    return helper.is_alive()


def other_account():
    window_log("the helper's port is another Windows account's: not opening")
    server.other_account_box()
    os._exit(0)


def main():
    logging.getLogger("pywebview").addHandler(WindowLogHandler(logging.WARNING))
    window_log(f"start {' '.join(sys.argv[1:]) or '(window)'} from parent {os.getppid()}")
    if "--overlay" in sys.argv:
        return overlay()
    if "--hud" in sys.argv:
        return hud()
    if "--install-broker" in sys.argv:  # the elevated install helper for setup (one administrator prompt): no window, no tray
        i = sys.argv.index("--install-broker")
        return server.install_broker(sys.argv[i + 1], sys.argv[i + 2])
    if "--background" in sys.argv:  # started at sign-in: the helper only, so the Xbox button or the tray can open the window
        if helper_is_theirs():
            return window_log("helper: the port is another Windows account's, leaving")
        if not helper_up() or replace_old_helper():
            helper = threading.Thread(target=server.main, daemon=True)
            helper.start()
            if not serving(helper):
                return window_log("helper: the port is taken, leaving")
            server.note_start()
            if "--open" in sys.argv:  # started at sign-in to open the frontend too
                threading.Thread(target=open_at_sign_in, daemon=True).start()
            if tray_icon():
                TRAY["quit"].wait()
            else:
                threading.Event().wait()
        return
    if already_open():
        return
    if helper_is_theirs():
        return other_account()
    took_over = helper_up() and replace_old_helper()
    own = not helper_up()  # one already running (in the background, or pythonw server.py) is reused, unless it was an older build
    if own and getattr(sys, "frozen", False) and (start_helper() or helper_up()):
        own = False
    window_log(f"helper: {'took over from an older build, ' if took_over else ''}{'in this process' if own else 'its own program'}; opening the window")
    if own:  # the helper lives in this process (from source, or if it couldn't start on its own)
        threading.Thread(target=server.main, daemon=True).start()
        deadline = time.time() + 15
        while not helper_up() and time.time() < deadline:
            time.sleep(0.1)
        tray_icon()
    if helper_is_theirs():  # (taken meanwhile)
        return other_account()
    if not MAC:  # (on macOS the helper is in this program and starts games itself)
        threading.Thread(target=spawn_games, daemon=True).start()
    if took_over:
        threading.Thread(target=bring_forward, daemon=True).start()
    undo_args = webview_args()
    full = "--windowed" not in sys.argv
    window = webview.create_window("Ultra Front End", page_url(), fullscreen=full, background_color="#070c1a", js_api=Api())
    window.events.loaded += lambda: (undo_args(), window_log("page loaded"))
    webview.start(private_mode=False, storage_path=os.path.join(server.DATA, "webview"))
    window_log("window closed")
    if TRAY.get("mutex"):  # window closed: if this stays in the tray, the next start must be free to open one
        import ctypes
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(TRAY["mutex"]))
    if own and TRAY["icon"] and not TRAY["quit"].is_set():  # window closed: stay in the tray until Exit there
        TRAY["quit"].wait()
    elif own and not MAC and server.config().get("guideOpens"):  # keep listening for the Xbox button after the window closes
        threading.Event().wait()
    os._exit(0)  # window closed: stop the helper threads too


if __name__ == "__main__":
    main()
