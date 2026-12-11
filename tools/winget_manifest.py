"""Writes the winget listing for the version in server.py, ready to submit to microsoft/winget-pkgs.

    python tools/winget_manifest.py                 the Setup from that version's GitHub release (it must be published)
    python tools/winget_manifest.py path\\to\\UltraFrontEnd-Setup.exe   a local copy of it instead

-> dist/winget/manifests/i/ImSammyTTV/UltraFrontEnd/<VERSION>/ (three files: version, installer, en-US). The folder
under dist/winget is laid out as it is in winget-pkgs, so it can be copied straight into a fork of it, or checked with
`winget validate` and tried with `winget install --manifest <folder>`.

winget runs the Setup as `UltraFrontEnd-Setup.exe --setup --silent` (setup_ui.py: no window) and finds the install by
its Settings › Apps entry, UltraFrontEnd. Installs from winget skip SmartScreen: winget checks the download against the
SHA-256 written here.
"""
import hashlib
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ID = "ImSammyTTV.UltraFrontEnd"
SCHEMA = "1.28.0"


def main():
    server = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
    version = re.search(r'^VERSION = "([^"]+)"', server, re.M)[1]
    repo = re.search(r'^UPDATE_REPO = "([^"]+)"', server, re.M)[1]
    url = f"https://github.com/{repo}/releases/download/v{version}/UltraFrontEnd-Setup.exe"
    if len(sys.argv) > 1:
        data = open(sys.argv[1], "rb").read()
    else:
        print(f"Downloading {url}…")
        data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "UltraFrontEnd-release"}), timeout=120).read()
    sha = hashlib.sha256(data).hexdigest().upper()
    head = f"# yaml-language-server: $schema=https://aka.ms/winget-manifest.{{}}.{SCHEMA}.schema.json\n\n"
    files = {
        f"{ID}.yaml": head.format("version") + f"""PackageIdentifier: {ID}
PackageVersion: {version}
DefaultLocale: en-US
ManifestType: version
ManifestVersion: {SCHEMA}
""",
        f"{ID}.installer.yaml": head.format("installer") + f"""PackageIdentifier: {ID}
PackageVersion: {version}
InstallerType: exe
Scope: user
InstallModes:
- silent
- silentWithProgress
InstallerSwitches:
  Silent: --setup --silent
  SilentWithProgress: --setup --silent
UpgradeBehavior: install
ProductCode: UltraFrontEnd
ReleaseDate: {__import__('time').strftime('%Y-%m-%d')}
Installers:
- Architecture: x64
  InstallerUrl: {url}
  InstallerSha256: {sha}
ManifestType: installer
ManifestVersion: {SCHEMA}
""",
        f"{ID}.locale.en-US.yaml": head.format("defaultLocale") + f"""PackageIdentifier: {ID}
PackageVersion: {version}
PackageLocale: en-US
Publisher: ImSammyTTV
PublisherUrl: https://github.com/ImSammyTTV
PublisherSupportUrl: https://github.com/{repo}/issues
PackageName: Ultra Front End
PackageUrl: https://github.com/{repo}
License: MIT
LicenseUrl: https://github.com/{repo}/blob/main/LICENSE
ShortDescription: A fullscreen, controller-first launcher for all your PC and emulated games.
Tags:
- games
- launcher
- controller
- emulation
- frontend
ReleaseNotesUrl: https://github.com/{repo}/releases/tag/v{version}
ManifestType: defaultLocale
ManifestVersion: {SCHEMA}
""",
    }
    out = os.path.join(ROOT, "dist", "winget", "manifests", "i", "ImSammyTTV", "UltraFrontEnd", version)
    os.makedirs(out, exist_ok=True)
    for name, text in files.items():
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    print(f"{out} (SHA-256 {sha})")


if __name__ == "__main__":
    main()
