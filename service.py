"""UltraFrontEnd-Service.exe: the lighter Ultra Front End. Only the helper (server.py), with no window of its own: the screen
is the browser, at ultrafrontend.app, whose Launch button shows the app from this PC full screen. The Xbox button opens
that page in a full-screen browser window. What needs a window of its own (the in-game menu over a game and the
performance overlay) stays with the desktop app.

Build:  python -m PyInstaller "Service.spec"
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["UFE_SERVICE"] = "1"  # read by server.py as it's imported

import server  # noqa: E402

URL = f"http://127.0.0.1:{server.PORT}"


def helper_get(path):
    try:
        with urllib.request.urlopen(URL + path, timeout=2) as r:
            return json.load(r)
    except (OSError, ValueError):
        return None


def helper_up():
    return helper_get("/api/ping") is not None


def gone(seconds):
    deadline = time.time() + seconds
    while helper_up() and time.time() < deadline:
        time.sleep(0.1)
    return not helper_up()


def take_over():
    """Another copy already has the port. After an update that's the old build: it's asked to leave (not while it has a
    game going, or its playtime would go with it), and this one takes over. A copy run from source, or a newer version,
    is left alone. True once the port is free."""
    ping = helper_get("/api/ping") or {}
    if not getattr(sys, "frozen", False) or ping.get("build") in (server.BUILD, "source"):
        return False
    if (server.version_key(ping.get("version") or "0") > server.version_key(server.VERSION)
            and server.load("update.json", {}).get("installing") != server.VERSION):
        return False
    running = helper_get("/api/running")
    if running is None or running.get("games"):
        server.note_start()  # it works, it just waits: an update that started this copy keeps it
        return False
    try:
        req = urllib.request.Request(URL + "/api/quit", data=b"{}", headers={"Content-Type": "application/json", "X-Frontend": "1"})
        urllib.request.urlopen(req, timeout=2)
    except OSError:
        pass
    if gone(3):
        return True
    pid = ping.get("pid")
    if pid:  # not /T: anything it started keeps running
        subprocess.run([os.path.join(server.SYSTEM32, "taskkill.exe"), "/F", "/PID", str(pid)], capture_output=True, creationflags=0x08000000)
    return gone(5)


def main():
    if "--install-broker" in sys.argv:  # the elevated install helper (one administrator prompt for emulators and launchers)
        i = sys.argv.index("--install-broker")
        return server.install_broker(sys.argv[i + 1], sys.argv[i + 2])
    if helper_up() and not take_over():
        if "--open" in sys.argv or "--background" not in sys.argv:  # started by hand: show it
            server.open_frontend()
        return
    import threading
    helper = threading.Thread(target=server.main, daemon=True)
    helper.start()
    deadline = time.time() + 15
    while not helper_up() and helper.is_alive() and time.time() < deadline:
        time.sleep(0.1)
    if not helper_up():
        return  # the port is taken by something else
    server.note_start()
    if "--open" in sys.argv or "--background" not in sys.argv:  # opened from the Start menu, not at sign-in
        server.open_frontend()
    helper.join()


if __name__ == "__main__":
    main()
