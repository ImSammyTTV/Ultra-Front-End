"""Finding installed emulators on a Mac.

find_emulators() returns the same thing as server.find_emulators() does on Windows: {platform: program path}, and with
keep_retroarch=True also RetroArch's program as "_retroarch". The path is the program inside the .app bundle
(Foo.app/Contents/MacOS/foo), so the command-line options in server.py's tables are given to it directly.
"""
import fnmatch
import os
import plistlib
import re
import shutil
import sys

HOME = os.path.expanduser("~")

# Where .app bundles are looked for (a few folders deep, never inside a bundle). Homebrew casks put apps in
# /Applications; the Caskroom folders hold the few that stay there.
SEARCH_ROOTS = [
    "/Applications",
    os.path.join(HOME, "Applications"),
    os.path.join(HOME, "Emulators"),
    os.path.join(HOME, "Ultra-Front-End", "Emulators"),  # where the app installs them
    os.path.join(HOME, "Desktop"),
    os.path.join(HOME, "Downloads"),
    "/opt/homebrew/Caskroom",
    "/usr/local/Caskroom",
]
# Where command-line emulators (Homebrew formulas) are looked for, before the PATH.
BIN_DIRS = ["/opt/homebrew/bin", "/usr/local/bin"]
# RetroArch's cores: its own folder in Application Support, then any it carries inside its bundle.
CORE_DIRS = [os.path.join(HOME, "Library", "Application Support", "RetroArch", "cores")]
SEARCH_DEPTH = 3

# emulator: (.app names to match, lower case; its program inside Contents/MacOS; command-line names in BIN_DIRS)
# The bundle's Info.plist names its program; the name here is used when it can't be read. A name with a "/" is a
# path inside the bundle, used as it is.
APPS = {
    "eden": (["eden*.app"], "eden", []),
    "citron": (["citron*.app"], "citron", []),
    "sudachi": (["sudachi*.app"], "sudachi", []),
    "ryujinx": (["ryujinx*.app", "ryubing*.app"], "Ryujinx", []),
    "duckstation": (["duckstation*.app"], "DuckStation", []),
    "pcsx2": (["pcsx2*.app"], "PCSX2", []),
    "rpcs3": (["rpcs3*.app"], "rpcs3", []),
    "shadps4": (["shadps4*.app"], "shadps4", []),
    "ppsspp": (["ppsspp*.app"], "PPSSPPSDL", []),
    "vita3k": (["vita3k*.app"], "Vita3K", []),
    "dolphin": (["dolphin*.app"], "Dolphin", []),
    "cemu": (["cemu*.app"], "Cemu", []),
    "azahar": (["azahar*.app"], "azahar", []),
    "lime3ds": (["lime3ds*.app"], "lime3ds", []),
    "citra": (["citra*.app"], "citra-qt", []),
    "melonds": (["melonds*.app"], "melonDS", []),
    "desmume": (["desmume*.app"], "DeSmuME", []),
    "mgba": (["mgba*.app"], "mGBA", []),
    "snes9x": (["snes9x*.app"], "Snes9x", []),
    "bsnes": (["bsnes*.app"], "bsnes", []),
    "mesen": (["mesen*.app"], "Mesen", []),
    "xemu": (["xemu*.app"], "xemu", []),
    "mednafen": ([], None, ["mednafen"]),
    "ares": (["ares.app"], "ares", []),
    "ymir": (["ymir*.app"], "ymir-sdl3", []),
    "flycast": (["flycast*.app"], "Flycast", []),
    "redream": (["redream*.app"], "redream", []),
    "stella": (["stella*.app"], "Stella", []),
    "mame": (["mame*.app"], "mame", ["mame"]),
    "openmsx": (["openmsx*.app"], "openmsx", ["openmsx"]),
    "atari800": ([], None, ["atari800"]),
    "hatari": (["hatari*.app"], "Hatari", ["hatari"]),
    "eka2l1": (["eka2l1*.app"], "EKA2L1", []),
    "x64sc": (["x64sc.app"], "x64sc", ["x64sc"]),
    "xvic": (["xvic.app"], "xvic", ["xvic"]),
    "amiberry": (["amiberry*.app"], "Amiberry", []),
    "zesarux": (["zesarux*.app"], "zesarux", []),
    "dosbox": (["dosbox*.app"], "dosbox", ["dosbox"]),
    "scummvm": (["scummvm*.app"], "scummvm", ["scummvm"]),
    "ruffle": (["ruffle*.app"], "ruffle", ["ruffle"]),
    "retroarch": (["retroarch*.app"], "RetroArch", []),
}

# Emulators to look for per platform, first found wins (the same platforms and order as server.EMU_FIND, less those
# with no Mac build: Project64, simple64, Xenia, KytyPS5, Eglantine, Supermodel, BigPEmu, AppleWin)
MESEN, MEDNAFEN, ARES, MAME = ["mesen"], ["mednafen"], ["ares"], ["mame"]
PLATFORMS = {
    "Switch": ["eden", "citron", "sudachi", "ryujinx"],
    "PS1": ["duckstation"], "PS2": ["pcsx2"], "PS3": ["rpcs3"], "PS4": ["shadps4"],
    "PSP": ["ppsspp"], "PS Vita": ["vita3k"], "GameCube": ["dolphin"], "Wii": ["dolphin"], "Wii U": ["cemu"],
    "3DS": ["azahar", "lime3ds", "citra"], "DS": ["melonds", "desmume"], "GBA": ["mgba"], "GBC": ["mgba"],
    "Game Boy": ["mgba"], "SNES": ["snes9x", "bsnes", "mesen"], "Xbox": ["xemu"],
    "NES": MESEN, "FDS": MESEN, "PC Engine": MESEN, "PC Engine CD": MESEN, "WonderSwan": MESEN, "SG-1000": MESEN,
    "Virtual Boy": MEDNAFEN, "Neo Geo Pocket": MEDNAFEN, "Atari Lynx": MEDNAFEN, "PC-FX": MEDNAFEN,
    "Genesis": ARES, "Sega CD": ARES, "32X": ARES, "Master System": ARES, "Game Gear": ARES, "64DD": ARES,
    "Saturn": ["ymir"], "Dreamcast": ["flycast", "redream"], "NAOMI": ["flycast"], "NAOMI 2": ["flycast"],
    "Atomiswave": ["flycast"], "Atari 2600": ["stella"],
    "Atari 7800": MAME, "Arcade": MAME, "Neo Geo": MAME, "Neo Geo CD": MAME, "CD-i": MAME, "Intellivision": MAME,
    "Vectrex": MAME, "Odyssey 2": MAME, "Game & Watch": MAME,
    "ColecoVision": ["openmsx"], "MSX": ["openmsx"], "Atari 5200": ["atari800"], "Atari 8-bit": ["atari800"],
    "Atari ST": ["hatari"], "N-Gage": ["eka2l1"], "C64": ["x64sc"], "VIC-20": ["xvic"], "Amiga": ["amiberry"],
    "ZX Spectrum": ["zesarux"], "DOS": ["dosbox"], "ScummVM": ["scummvm"], "Flash": ["ruffle"],
}

# RetroArch cores per platform, used only when server.py isn't loaded (it has the real list in SYSTEMS)
RA_CORES = {
    "Wii": ["dolphin"], "GameCube": ["dolphin"], "3DS": ["citra"], "DS": ["melonds", "desmume"],
    "N64": ["mupen64plus_next", "parallel_n64"], "SNES": ["snes9x", "bsnes"], "NES": ["mesen", "nestopia", "fceumm"],
    "GBA": ["mgba", "vba_next"], "GBC": ["gambatte", "sameboy"], "Game Boy": ["gambatte", "sameboy"],
    "Pokemon Mini": ["pokemini"], "PS2": ["pcsx2"], "PSP": ["ppsspp"],
    "PS1": ["swanstation", "mednafen_psx_hw", "pcsx_rearmed"], "Dreamcast": ["flycast"],
    "Saturn": ["mednafen_saturn", "yabasanshiro"], "Genesis": ["genesis_plus_gx", "picodrive"], "3DO": ["opera"],
    "Amstrad CPC": ["cap32", "crocods"],
}

# Bundles that are never the emulator itself
SKIP = re.compile(r"unins|updat|helper|server|room|crash|report", re.I)


def bundle_program(app, fallback):
    """The program inside an .app bundle: the one its Info.plist names, else fallback, else the only one there."""
    if fallback and "/" in fallback:
        p = os.path.join(app, fallback)
        return p if os.path.isfile(p) else None
    macos = os.path.join(app, "Contents", "MacOS")
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            name = plistlib.load(f).get("CFBundleExecutable")
        if isinstance(name, str) and os.path.isfile(os.path.join(macos, name)):
            return os.path.join(macos, name)
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    try:
        files = [n for n in os.listdir(macos) if os.path.isfile(os.path.join(macos, n))]
    except OSError:
        return None
    if fallback:
        match = next((n for n in files if n.lower() == fallback.lower()), None)
        if match:
            return os.path.join(macos, match)
    return os.path.join(macos, files[0]) if len(files) == 1 else None


def app_bundles():
    """Every .app found under SEARCH_ROOTS, in search order."""
    apps = []
    for root in SEARCH_ROOTS:
        if not root or not os.path.isdir(root):
            continue
        base = root.rstrip("/").count(os.sep)
        for dirpath, dirs, _ in os.walk(root):
            keep = []
            for d in sorted(dirs, key=str.lower):
                if d.lower().endswith(".app"):
                    apps.append(os.path.join(dirpath, d))
                elif not d.startswith("."):
                    keep.append(d)
            dirs[:] = keep if dirpath.count(os.sep) - base < SEARCH_DEPTH - 1 else []
    return apps


def command_line(names):
    """A command-line emulator in BIN_DIRS or on the PATH."""
    for name in names:
        for d in BIN_DIRS:
            p = os.path.join(d, name)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
        p = shutil.which(name)
        if p:
            return p
    return None


def find_programs():
    """{emulator: program path} for every emulator in APPS that is installed."""
    apps = app_bundles()
    found = {}
    for emu, (patterns, program, commands) in APPS.items():
        for app in apps:
            name = os.path.basename(app).lower()
            if SKIP.search(name) or not any(fnmatch.fnmatch(name, p) for p in patterns):
                continue
            exe = bundle_program(app, program)
            if exe:
                found[emu] = exe
                break
        if emu not in found and commands:
            exe = command_line(commands)
            if exe:
                found[emu] = exe
    return found


def core_dirs(retroarch):
    """RetroArch's cores folders, its bundle's own last."""
    dirs = list(CORE_DIRS)
    app = os.path.dirname(os.path.dirname(os.path.dirname(retroarch)))  # Foo.app/Contents/MacOS/foo
    if app.lower().endswith(".app"):
        dirs.append(os.path.join(app, "Contents", "Resources", "cores"))
    return dirs


def core_path(retroarch, cores):
    """The first of these cores RetroArch has (its .dylib), else None."""
    for core in cores:
        for d in core_dirs(retroarch):
            p = os.path.join(d, f"{core}_libretro.dylib")
            if os.path.isfile(p):
                return p
    return None


def system_cores():
    """[(platform, cores)] in the order server.py lists platforms, from server.py when it's loaded."""
    for mod in (sys.modules.get("server"), sys.modules.get("__main__")):
        if mod is not None and hasattr(mod, "SYSTEMS") and hasattr(mod, "ROM_FOLDERS"):
            cores = {s[1]: s[4] for s in mod.SYSTEMS}
            return [(name, cores_for(name, cores.get(name))) for name in mod.ROM_FOLDERS]
    return list(RA_CORES.items())


def find_emulators(keep_retroarch=False):
    """Look in the usual install places for known emulators. Returns {platform: program path} (and RetroArch as "_retroarch")."""
    programs = find_programs()
    found = {}
    for platform, emus in PLATFORMS.items():
        exe = next((programs[e] for e in emus if e in programs), None)
        if exe:
            found[platform] = exe
    ra = programs.get("retroarch")
    if ra:  # RetroArch fills any retro platform that has a matching core installed
        for name, cores in system_cores():
            if name not in found and cores and core_path(ra, cores):
                found[name] = ra
    if ra and keep_retroarch:
        found["_retroarch"] = ra
    return found


# ---------- installing on a Mac ----------
# Each emulator's own Mac download on its GitHub releases: (project, file name). Apple-chip or universal builds first.
MAC_GITHUB = {
    "DuckStation": ("stenzek/duckstation", r"^duckstation-mac-release\.zip$"),
    "PCSX2": ("PCSX2/pcsx2", r"^pcsx2-v[0-9.]+-macos-Qt\.tar\.xz$"),
    "shadPS4": ("shadps4-emu/shadPS4", r"^shadps4-macos-sdl-[0-9.]+\.zip$"),
    "PPSSPP": ("hrydgard/ppsspp", r"^PPSSPPSDL-macOS-v[0-9.]+\.zip$"),
    "Vita3K": ("Vita3K/Vita3K", r"^macos-arm64-latest\.dmg$"),
    "Cemu": ("cemu-project/Cemu", r"^cemu-[0-9.]+-macos-12-x64\.dmg$"),  # (an Intel build: Rosetta runs it)
    "Azahar": ("azahar-emu/azahar", r"^azahar-macos-universal-[0-9.]+\.zip$"),
    "melonDS": ("melonDS-emu/melonDS", r"macOS-universal\.zip$"),
    "mGBA": ("mgba-emu/mgba", r"^mGBA-[0-9.]+-macos\.dmg$"),
    "xemu": ("xemu-project/xemu", r"^xemu-[0-9.]+-macos-universal\.zip$"),
    "Mesen": ("nesdev-org/MesenCE", r"^Mesen_[0-9.]+_macOS_ARM64_AppleSilicon\.zip$"),
    "Flycast": ("flyinghead/flycast", r"^flycast-macOS-[0-9.]+\.zip$"),
    "ares": ("ares-emulator/ares", r"^ares-macos-universal\.zip$"),
    "Ymir": ("ymir-emu/Ymir", r"^ymir-macos-arm64-v[0-9.]+\.zip$"),
    "Stella": ("stella-emu/stella", r"^Stella-[0-9.]+[a-z]?-macos\.dmg$"),
    "openMSX": ("openMSX/openMSX", r"^openmsx-[0-9.]+-mac-aarch64-bin\.dmg$"),
    "DOSBox Staging": ("dosbox-staging/dosbox-staging", r"^dosbox-staging-macOS-v[0-9.]+\.dmg$"),
    "Ruffle": ("ruffle-rs/ruffle", r"-macos-universal\.tar\.gz$"),
    "EKA2L1": ("EKA2L1/EKA2L1", r"^EKA2L1-MacOS-arm64\.dmg$"),
    "Amiberry": ("BlitterStudio/amiberry", r"^Amiberry-[0-9.]+-macOS-universal\.dmg$"),
    "ZEsarUX": ("chernandezba/zesarux", r"^ZEsarUX_macos-silicon-[0-9.]+\.dmg$"),
    "Atari800": ("atari800/atari800", r"^Atari800-[0-9.]+-macos-universal\.dmg$"),
}
# Ones published on their own sites (the server works out each download): Dolphin, RetroArch, ScummVM, Hatari
MAC_OWN_SITE = {"Dolphin", "RetroArch", "ScummVM", "Hatari"}
# Releases of these projects are held to one line of tags (ares also makes nightly builds)
MAC_TAGS = {"ares": r"^v\d+$"}


# RetroArch cores for the consoles whose Windows emulator has no Mac version (all on libretro's Mac build server)
MAC_CORES = {
    "Virtual Boy": ["mednafen_vb"], "Neo Geo Pocket": ["mednafen_ngp"], "Atari Lynx": ["handy"], "PC-FX": ["mednafen_pcfx"],
    "Arcade": ["fbneo", "mame2003_plus"], "Neo Geo": ["fbneo"], "Neo Geo CD": ["neocd"], "Atari 7800": ["prosystem"],
    "C64": ["vice_x64sc"], "VIC-20": ["vice_xvic"], "Vectrex": ["vecx"], "Intellivision": ["freeintv"], "Odyssey 2": ["o2em"],
    "Game & Watch": ["gw"], "N64": ["mupen64plus_next"],
}


def cores_for(console, cores):
    """A console's RetroArch cores: its own list, else the Mac's stand-in above."""
    return list(cores or []) or MAC_CORES.get(console, [])


def can_install(name):
    return name in MAC_GITHUB or name in MAC_OWN_SITE


def install_table(emu_install, cores_of):
    """{console: (emulator, source)} for a Mac: "mac" when its emulator has a Mac download, else a RetroArch core for
    that console when there is one, else "manual" (its project page). cores_of(console) gives the console's cores."""
    table = {}
    for console, (name, source) in emu_install.items():
        if source.startswith("retroarch:") or can_install(name):
            table[console] = (name, source if source.startswith("retroarch:") else "mac")
            continue
        cores = cores_for(console, cores_of(console))
        table[console] = ("RetroArch", "retroarch:" + cores[0]) if cores else (name, "manual")
    return table


def find_app(folder):
    """The top .app in an unpacked download (the shortest path; never one inside another)."""
    apps = []
    for dirpath, dirs, _ in os.walk(folder):
        for d in list(dirs):
            if d.lower().endswith(".app"):
                apps.append(os.path.join(dirpath, d))
                dirs.remove(d)  # (not inside it)
    apps = [a for a in apps if not SKIP.search(os.path.basename(a))] or apps
    return min(apps, key=lambda a: (a.count(os.sep), len(a))) if apps else None

