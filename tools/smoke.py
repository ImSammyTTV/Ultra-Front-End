"""Checks a built exe starts before it's published (run by tools/release.py).

    python tools/smoke.py EXE   starts it as a test copy (port 8141) and waits for its helper to answer with the version
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "server.py")


def smoke(exe):
    version = re.search(r'^VERSION = "([^"]+)"', open(SERVER, encoding="utf-8").read(), re.M)[1]
    proc = subprocess.Popen([exe, "--background", "--port", "8141"], cwd=os.path.dirname(os.path.abspath(exe)))
    try:
        deadline = time.time() + 120
        while time.time() < deadline:
            if proc.poll() is not None:
                sys.exit(f"The exe quit on its own (code {proc.returncode})")
            try:
                with urllib.request.urlopen("http://127.0.0.1:8141/api/ping", timeout=3) as r:
                    ping = json.load(r)
                if ping.get("version") != version:
                    sys.exit(f"The exe says it is {ping.get('version')}, not {version}")
                with urllib.request.urlopen("http://127.0.0.1:8141/", timeout=5) as r:
                    if b"<html" not in r.read(4000).lower():
                        sys.exit("The exe's page didn't load")
                print(f"Started and answered as {version}")
                return
            except OSError:
                time.sleep(1)
        sys.exit("The exe's helper never answered")
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        smoke(sys.argv[1])
    else:
        sys.exit(__doc__)
