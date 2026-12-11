# PyInstaller build for UltraFrontEnd-Service.exe (the lighter build, no window):  python -m PyInstaller "Service.spec"
import importlib.util
import os
import re

from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

# The exe's Details tab (product name and version), read from server.py like the Mac spec. Code signing (SignPath)
# requires the product name to be the project's name and the version to be set on every build.
VERSION = re.search(r'^VERSION = "([^"]+)"', open("server.py", encoding="utf-8").read(), re.M).group(1)
_nums = tuple((list(map(int, re.findall(r"\d+", VERSION)))[:4] + [0, 0, 0, 0])[:4])
VERSION_INFO = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_nums, prodvers=_nums),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "ImSammyTTV"),
            StringStruct("FileDescription", "Ultra Front End Service"),
            StringStruct("FileVersion", VERSION),
            StringStruct("InternalName", "UltraFrontEnd-Service"),
            StringStruct("LegalCopyright", "Copyright (c) 2026 ImSammyTTV. MIT License."),
            StringStruct("OriginalFilename", "UltraFrontEnd-Service.exe"),
            StringStruct("ProductName", "Ultra Front End"),
            StringStruct("ProductVersion", VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

a = Analysis(
    ["service.py"],
    binaries=[],
    datas=[("app", "app"), ("metadata", "metadata"), ("THIRD_PARTY_NOTICES.md", "."), ("licenses", "licenses")],
    hiddenimports=["server", "browser", "hud", "hudcard", "PIL.ImageFilter", "PIL.ImageChops", "PIL.Image", "PIL.ImageDraw", "PIL.ImageFont", "PIL.ImageGrab"],
    # Optional imports the app never uses: PIL -> numpy/defusedxml/olefile, bottle -> jinja2/mako, pywebview's ssl mode ->
    # cryptography, cffi's compiler -> setuptools. Without these the exe holds only what THIRD_PARTY_NOTICES.md lists.
    excludes=[
        "numpy", "cv2", "windows_capture", "threadpoolctl", "psutil", "yaml", "charset_normalizer",
        "cryptography", "bcrypt",
        "jinja2", "markupsafe", "mako", "pygments", "chardet",
        "defusedxml", "olefile",
        "pywintypes", "pythoncom", "win32api", "win32con", "win32pdh", "win32com",
        "setuptools", "pkg_resources", "_distutils_hack", "importlib_resources",
        # the desktop window and tray: not in the service
        "webview", "pystray", "clr", "clr_loader", "pythonnet", "bottle", "proxy_tools", "setup_ui",
    ],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="UltraFrontEnd-Service",
    icon="app/icon.ico",
    version=VERSION_INFO,
    console=False,
    upx=False,
)
