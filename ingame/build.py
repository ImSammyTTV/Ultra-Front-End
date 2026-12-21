"""Builds the in-game helper, ingame/build/UltraFrontEndInGame.dll (x64, no C runtime), with Visual Studio's C compiler.

    python ingame/build.py

Visual Studio 2022 (or its Build Tools) with the C++ x64 tools is found with vswhere.exe. "Game Frontend.spec" runs this and
bundles the DLL; without a compiler the exe is built without it and the game's row says the helper isn't there."""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT_DIR = os.path.join(HERE, "build")
NAME = "UltraFrontEndInGame"
DLL = os.path.join(OUT_DIR, NAME + ".dll")


def vcvars():
    """vcvars64.bat of the newest Visual Studio with the x64 C++ tools, or None."""
    vswhere = os.path.join(os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)", "Microsoft Visual Studio", "Installer", "vswhere.exe")
    if not os.path.isfile(vswhere):
        return None
    r = subprocess.run([vswhere, "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                        "-property", "installationPath"], capture_output=True, text=True)
    path = os.path.join(r.stdout.strip(), "VC", "Auxiliary", "Build", "vcvars64.bat") if r.returncode == 0 and r.stdout.strip() else ""
    return path if os.path.isfile(path) else None


def version():
    text = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
    v = re.search(r'^VERSION = "([^"]+)"', text, re.M).group(1)
    return v, ",".join((re.findall(r"\d+", v) + ["0"] * 4)[:4])


def resource(path):
    """The DLL's Details tab, as the exe's (Game Frontend.spec)."""
    v, nums = version()
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"""#include <winver.h>
VS_VERSION_INFO VERSIONINFO
FILEVERSION {nums}
PRODUCTVERSION {nums}
FILEOS VOS_NT_WINDOWS32
FILETYPE VFT_DLL
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "040904B0"
    BEGIN
      VALUE "CompanyName", "ImSammyTTV"
      VALUE "FileDescription", "Ultra Front End in-game helper"
      VALUE "FileVersion", "{v}"
      VALUE "InternalName", "{NAME}"
      VALUE "LegalCopyright", "Copyright (c) 2026 ImSammyTTV. GPL-3.0 License."
      VALUE "OriginalFilename", "{NAME}.dll"
      VALUE "ProductName", "Ultra Front End"
      VALUE "ProductVersion", "{v}"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x0409, 1200
  END
END
""")


def build():
    bat = vcvars()
    if not bat:
        sys.exit("No Visual Studio C++ x64 tools found (vswhere.exe): the in-game helper wasn't built.")
    os.makedirs(OUT_DIR, exist_ok=True)
    work = tempfile.mkdtemp(prefix="ingame-", dir=OUT_DIR)
    src, rc = os.path.join(HERE, "ingame.c"), os.path.join(work, NAME + ".rc")
    resource(rc)
    obj, res = os.path.join(work, NAME + ".obj"), os.path.join(work, NAME + ".res")
    # /GS- and /Zl with /NODEFAULTLIB: no C runtime at all (ingame.c uses only Windows itself); /CETCOMPAT so a game that
    # enforces hardware stack protection still loads it
    steps = [
        f'cl /nologo /c /O2 /GS- /Zl /W4 /WX /D_UNICODE /DUNICODE /Fo"{obj}" "{src}"',
        f'rc /nologo /fo "{res}" "{rc}"',
        f'link /nologo /DLL /NODEFAULTLIB /ENTRY:DllMain /MACHINE:X64 /DYNAMICBASE /HIGHENTROPYVA /NXCOMPAT /CETCOMPAT /RELEASE '
        f'/OUT:"{DLL}" "{obj}" "{res}" kernel32.lib user32.lib',
    ]
    script = os.path.join(work, "build.cmd")
    with open(script, "w", encoding="utf-8") as f:
        f.write("@echo off\r\n" f'call "{bat}" >nul || exit /b 1\r\n' + "".join(s + " || exit /b 1\r\n" for s in steps))
    r = subprocess.run(["cmd", "/d", "/c", script], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    for name in os.listdir(work):
        os.remove(os.path.join(work, name))
    os.rmdir(work)
    if r.returncode or not os.path.isfile(DLL):
        sys.exit("The in-game helper didn't build.")
    print(f"Built {DLL}")


if __name__ == "__main__":
    build()
