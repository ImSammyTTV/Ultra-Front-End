"""Posts a new dev build to #dev-previews (run by .github/workflows/dev-build.yml).

    python tools/discord_dev.py NUMBER CHANGES_FILE   with the channel's webhook in DISCORD_DEV_WEBHOOK
    python tools/discord_dev.py NUMBER CHANGES_FILE --dry-run   prints what it would post
"""
import json
import os
import sys
import urllib.request

REPO = "ImSammyTTV/Ultra-Front-End"
DOWNLOAD = f"https://github.com/{REPO}/releases/download/dev/UltraFrontEnd-Dev.exe"
AMBER = 0xF5A524


def message(number, changes):
    lines = [l.strip() for l in changes.splitlines() if l.strip()]
    shown = "\n".join(f"• {l}" for l in lines[:15]) + (f"\n…and {len(lines) - 15} more" if len(lines) > 15 else "")
    text = (f"{shown or 'Small fixes.'}\n\n**[Download the dev build]({DOWNLOAD})** · type **/devkey** for your access key.\n"
            f"Dev builds are unfinished: keep backups, and tell us what breaks here.")
    embed = {"title": f"Dev build {number} is ready", "url": f"https://github.com/{REPO}/releases/tag/dev",
             "description": text[:4000], "color": AMBER}
    return {"username": "Ultra Front End", "avatar_url": f"https://raw.githubusercontent.com/{REPO}/main/site/img/logo.png",
            "embeds": [embed], "allowed_mentions": {"parse": []}}


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    number, path = sys.argv[1], sys.argv[2]
    payload = message(number, open(path, encoding="utf-8").read())
    if "--dry-run" in sys.argv:
        print(json.dumps(payload, indent=2))
        return
    hook = os.environ.get("DISCORD_DEV_WEBHOOK", "")
    if not hook:
        print("No DISCORD_DEV_WEBHOOK: not posting.")
        return
    req = urllib.request.Request(hook, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "UltraFrontEnd-dev"})
    urllib.request.urlopen(req, timeout=30).read()
    print("Posted to #dev-previews.")


if __name__ == "__main__":
    main()
