"""Posts a release's notes to the Discord server's #announcements, through a webhook made in that channel.

    python tools/discord_release.py [TAG] [--dry-run]

TAG defaults to the latest release. The webhook's address comes from the DISCORD_WEBHOOK environment variable (a
repository secret in Actions; never commit it). --dry-run prints what would be sent instead. Needs the GitHub CLI (gh).
Run by .github/workflows/discord.yml after every release.
"""
import json
import os
import re
import subprocess
import sys
import urllib.request

REPO = os.environ.get("GITHUB_REPOSITORY", "ImSammyTTV/Ultra-Front-End")
AMBER = 0xF5A524


def release(tag):
    args = ["gh", "release", "view", "--repo", REPO, "--json", "tagName,name,body,url,isDraft,isPrerelease"]
    if tag:
        args.insert(3, tag)
    return json.loads(subprocess.check_output(args, encoding="utf-8"))


def message(rel):
    body = (rel["body"] or "").replace("\r\n", "\n")
    picture = re.search(r"!\[[^\]]*\]\((https://[^)\s]+)\)", body)
    body = re.sub(r"!\[[^\]]*\]\([^)]*\)\s*", "", body)  # the picture goes in the embed instead
    body = re.sub(r"^## What's new in [^\n]*\n+", "", body.strip())  # the embed's title says it
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
    if len(body) > 4000:  # an embed's description holds 4096
        body = body[:3990].rsplit("\n", 1)[0] + "\n…"
    version = rel["tagName"].lstrip("v")
    embed = {"title": f"What's new in Ultra Front End {version}", "url": rel["url"], "description": body,
             "color": AMBER, "footer": {"text": "The app updates itself, or download it at ultrafrontend.app"}}
    if picture:
        embed["image"] = {"url": picture[1]}
    return {"username": "Ultra Front End", "avatar_url": f"https://raw.githubusercontent.com/{REPO}/main/site/img/logo.png",
            "embeds": [embed], "allowed_mentions": {"parse": []}}


def main():
    argv = [a for a in sys.argv[1:] if a != "--dry-run"]
    rel = release(argv[0] if argv else None)
    if rel["isDraft"] or rel["isPrerelease"]:
        print(f"{rel['tagName']} is a draft or pre-release; nothing posted.")
        return
    payload = message(rel)
    if "--dry-run" in sys.argv:
        print(json.dumps(payload, indent=1, ensure_ascii=False))
        return
    hook = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if not hook:
        sys.exit("DISCORD_WEBHOOK isn't set: add the webhook's address as a repository secret.")
    req = urllib.request.Request(hook, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "UltraFrontEnd-release"})
    with urllib.request.urlopen(req, timeout=30) as r:
        print(f"Posted {rel['tagName']} to Discord ({r.status}).")


if __name__ == "__main__":
    main()
