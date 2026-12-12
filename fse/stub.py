"""The home app Windows' full-screen gaming mode starts (experimental: see wiki/Full-screen-mode.md).

Built into UltraFrontEndHome.exe (Game Frontend.spec) and shipped inside the app with the package files beside it here.
Settings › General › Windows full-screen mode home app registers that package for the person's own Windows account, and
writes where the installed app is under HOME_KEY. When Windows opens the home app, this starts that UltraFrontEnd.exe and
exits; Ultra Front End itself brings an already open window to the front.

Kept small on purpose: it reads one value, starts one file, and passes nothing on. Its own command line is ignored, so
nothing that starts it can choose what it runs. Only an existing local file named UltraFrontEnd.exe is started, at the
rights it was started with (the package asks for no more).
"""
import os
import subprocess
import winreg

HOME_KEY = r"Software\Ultra Front End\Home app"  # (server.HOME_APP_KEY writes it; setup_ui removes it on uninstall)
APP_NAME = "ultrafrontend.exe"


def target():
    """The app's path from HOME_KEY's Path value, or None when it's missing or isn't an existing local UltraFrontEnd.exe."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, HOME_KEY) as k:
            path, kind = winreg.QueryValueEx(k, "Path")
    except OSError:
        return None
    if kind != winreg.REG_SZ or not isinstance(path, str):
        return None
    path = path.strip()
    if (not path or not os.path.isabs(path) or path.startswith(("\\\\", "//"))  # (no network or device paths)
            or os.path.basename(path).lower() != APP_NAME or not os.path.isfile(path)):
        return None
    return path


def main():
    path = target()
    if not path:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, "Ultra Front End wasn't found where it was when it was added as the home app. "
                                         "Open Ultra Front End from the Start menu and, in Settings › General › Windows "
                                         "full-screen mode home app, remove it and add it again.", "Ultra Front End", 0x10)
        return
    subprocess.Popen([path], executable=path, cwd=os.path.dirname(path), close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


if __name__ == "__main__":
    main()
