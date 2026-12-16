# PyInstaller build for Game Frontend.exe:  python -m PyInstaller "Game Frontend.spec"
import importlib.util
import os
import re
import subprocess
import sys

from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

# The exe's Details tab (product name and version), read from server.py. Code signing (SignPath)
# requires the product name to be the project's name and the version to be set on every build.
VERSION = re.search(r'^VERSION = "([^"]+)"', open("server.py", encoding="utf-8").read(), re.M).group(1)
_nums = tuple((list(map(int, re.findall(r"\d+", VERSION)))[:4] + [0, 0, 0, 0])[:4])


def version_info(description, name):
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=_nums, prodvers=_nums),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "ImSammyTTV"),
                StringStruct("FileDescription", description),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", name),
                StringStruct("LegalCopyright", "Copyright (c) 2026 ImSammyTTV. MIT License."),
                StringStruct("OriginalFilename", name + ".exe"),
                StringStruct("ProductName", "Ultra Front End"),
                StringStruct("ProductVersion", VERSION),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
        ],
    )


VERSION_INFO = version_info("Ultra Front End", "Game Frontend")

# The home app for Windows' full-screen gaming mode (experimental, Settings › General): a small exe of its own (fse/stub.py,
# standard library only) built first, so it ships inside this one beside the package files. Nothing is installed or
# registered unless the person adds it from that page.
_stub = Analysis(["fse/stub.py"])
EXE(PYZ(_stub.pure), _stub.scripts, _stub.binaries, _stub.datas, name="UltraFrontEndHome", icon="app/icon.ico",
    version=version_info("Ultra Front End home app", "UltraFrontEndHome"), console=False, upx=False)
HOME_APP = [(os.path.join(DISTPATH, "UltraFrontEndHome.exe"), "fse"), ("fse/AppxManifest.xml", "fse"),
            ("fse/CustomCapability.SCCD", "fse"), ("fse/Assets", "fse/Assets")]

# The in-game helper (a game's launch options, experimental): ingame/ingame.c built with Visual Studio's compiler into
# ingame/build, bundled beside the package files; the app copies it into the user's data folder when a game needs it.
# Without a compiler the exe is built without it (tools/release.py refuses to publish such a build).
if subprocess.run([sys.executable, os.path.join("ingame", "build.py")]).returncode:
    print("WARNING: the in-game helper wasn't built, so this exe won't have it")
_ingame = os.path.join("ingame", "build", "UltraFrontEndInGame.dll")
INGAME = [(_ingame, "ingame")] if os.path.isfile(_ingame) else []

# Windows Graphics Capture for the in-game menu's live backdrop (frontend.py wgc_module): the windows-capture project's
# native module on its own, so its Python wrapper's OpenCV and numpy stay out of the exe.
_wgc = importlib.util.find_spec("windows_capture")
WGC = [(os.path.join(list(_wgc.submodule_search_locations)[0], "windows_capture.pyd"), ".")] if _wgc else []

a = Analysis(
    ["frontend.py"],
    binaries=WGC,
    datas=[("app", "app"), ("metadata", "metadata"), ("THIRD_PARTY_NOTICES.md", "."), ("licenses", "licenses")] + HOME_APP + INGAME,
    hiddenimports=["tzdata", "server", "browser", "hud", "hudcard", "ingame_loader", "steam_download", "zstandard", "PIL.ImageFilter", "PIL.ImageChops", "pystray._win32", "PIL.Image", "PIL.ImageDraw", "PIL.ImageFont", "PIL.ImageGrab"],
    # Optional imports the app never uses: PIL -> numpy/defusedxml/olefile, bottle -> jinja2/mako, pywebview's ssl mode ->
    # cryptography, cffi's compiler -> setuptools. Without these the exe holds only what THIRD_PARTY_NOTICES.md lists.
    excludes=[
        "numpy", "cv2", "windows_capture", "threadpoolctl", "psutil", "yaml", "charset_normalizer",
        "cryptography", "bcrypt",
        "jinja2", "markupsafe", "mako", "pygments", "chardet",
        "defusedxml", "olefile",
        "pywintypes", "pythoncom", "win32api", "win32con", "win32pdh", "win32com",
        "setuptools", "pkg_resources", "_distutils_hack", "importlib_resources",
    ],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="Game Frontend",
    icon="app/icon.ico",
    version=VERSION_INFO,
    console=False,
    upx=False,
)
