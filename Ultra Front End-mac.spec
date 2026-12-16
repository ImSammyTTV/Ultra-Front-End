# PyInstaller build for the macOS test app (Apple Silicon):  python -m PyInstaller --noconfirm "Ultra Front End-mac.spec"
# Makes dist/Ultra Front End.app: the helper (server.py) and one fullscreen window (frontend.py, pywebview on WebKit).
# Unsigned, for testing only (.github/workflows/mac-build.yml builds it). The Windows exe is "Game Frontend.spec".
import os
import re

VERSION = re.search(r'^VERSION = "([^"]+)"', open("server.py", encoding="utf-8").read(), re.M).group(1)
_numeric = ".".join(re.findall(r"\d+", VERSION)[:3]) or "0.0.0"  # macOS wants plain numbers here

# The app's icon: an .icns made by the workflow (sips and iconutil, from app/icon.png) when there is one, else the PNG
# itself (PyInstaller turns it into an .icns with Pillow).
ICNS = os.path.join("build", "mac-icon", "UltraFrontEnd.icns")
ICON = ICNS if os.path.isfile(ICNS) else os.path.join("app", "icon.png")

# What the app reads at run time. Left out compared with Windows: the in-game helper (a Windows DLL), the home app for
# Windows' full-screen mode (fse/) and the live-capture module (windows_capture).
DATAS = [("app", "app"), ("metadata", "metadata"), ("lang", "lang"), ("THIRD_PARTY_NOTICES.md", "."), ("licenses", "licenses")]

a = Analysis(
    ["frontend.py"],
    datas=DATAS,
    # mac_emulators: the emulator list for macOS, imported by server.py on a Mac only
    hiddenimports=["tzdata", "certifi", "mac_build", "server", "devkey", "mac_emulators", "steam_download", "win_layer", "zstandard", "PIL.ImageFilter", "PIL.ImageChops", "PIL.Image", "PIL.ImageDraw",
                   "PIL.ImageFont", "PIL.ImageGrab", "PIL.ImageStat"],
    # Optional imports the app never uses (as in the Windows build), and the Windows-only modules: on a Mac they would
    # only add dead weight or fail to load.
    excludes=[
        "numpy", "cv2", "windows_capture", "threadpoolctl", "psutil", "yaml", "charset_normalizer",
        "cryptography", "bcrypt",
        "jinja2", "markupsafe", "mako", "pygments", "chardet",
        "defusedxml", "olefile",
        "pywintypes", "pythoncom", "win32api", "win32con", "win32pdh", "win32com", "winrt", "pystray",
        "setuptools", "pkg_resources", "_distutils_hack", "importlib_resources",
        "tkinter",
    ],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Ultra Front End",
    console=False,
    upx=False,
    argv_emulation=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Ultra Front End", upx=False)
app = BUNDLE(
    coll,
    name="Ultra Front End.app",
    icon=ICON,
    bundle_identifier="io.github.imsammyttv.ultrafrontend",
    version=_numeric,
    info_plist={
        "CFBundleName": "Ultra Front End",
        "CFBundleDisplayName": "Ultra Front End",
        "CFBundleShortVersionString": _numeric,
        "CFBundleVersion": _numeric,
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.games",
        "NSHumanReadableCopyright": "Copyright (c) 2026 ImSammyTTV. MIT License.",
        # macOS shows Wi-Fi network names only to apps with Location access (Quick Access › Wi-Fi lists them)
        "NSLocationUsageDescription": "Ultra Front End uses this to show the names of Wi-Fi networks near you.",
        "NSLocationWhenInUseUsageDescription": "Ultra Front End uses this to show the names of Wi-Fi networks near you.",
        # the window shows the helper's page at http://127.0.0.1, and pictures from the web inside it
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True, "NSAllowsArbitraryLoadsInWebContent": True},
    },
)
