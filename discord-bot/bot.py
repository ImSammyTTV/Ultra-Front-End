"""The Ultra Front End bot for the Discord server: /download, /version, /wiki, /faq and /devkey.

Runs on the Pi as a user service (see README.md). The token is read from ~/.config/ufe-bot/token (or UFE_BOT_TOKEN) and
is never in this repository. /devkey signs dev-build access keys (devkey.py in the app checks them) with the private key
in ~/.config/ufe-bot/devkey.pem, which never leaves the Pi either. The FAQ and the list of wiki pages are read from the repository on GitHub, so changing
discord-bot/faq.json or the wiki needs no restart (they are re-read every 30 minutes).
"""
import asyncio
import base64
import json
import os
import re
import time
import urllib.request
from pathlib import Path

import discord
from discord import app_commands

REPO = "ImSammyTTV/Ultra-Front-End"
RAW = f"https://raw.githubusercontent.com/{REPO}/main"
SITE = "https://ultrafrontend.app"
WIKI = f"https://github.com/{REPO}/wiki"
SETUP = f"https://github.com/{REPO}/releases/latest/download/UltraFrontEnd-Setup.exe"
LOGO = f"{RAW}/site/img/logo.png"
AMBER = 0xF5A524
GUILD = int(os.environ.get("UFE_GUILD", "1581647151035850762"))  # the Ultra Front End server: commands show at once
HERE = Path(__file__).resolve().parent
DEV_ROLES = {"Supporter", "Tester", "Moderator", "Developer"}  # who /devkey gives a key to
DEV_DAYS = 35  # how long a key works: a lapsed supporter's runs out, an active one types /devkey again
DEV_DOWNLOAD = f"https://github.com/{REPO}/releases/download/dev/UltraFrontEnd-Dev.exe"
DEV_SIGNING = Path.home() / ".config" / "ufe-bot" / "devkey.pem"
DEV_ISSUED = Path.home() / ".config" / "ufe-bot" / "devkeys.json"  # which PCs each person has had keys for, and when
DEV_MAX_PCS = 3  # different PCs one person can have keys for within DEV_DAYS (stops keys being made for friends)

_cache = {}


def fetch(url, ttl, parse=json.loads):
    """GET a URL (cached for ttl seconds; on failure the last good copy is kept)."""
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "UltraFrontEnd-bot", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            value = parse(r.read().decode("utf-8"))
        _cache[url] = (time.time(), value)
        return value
    except Exception as e:
        print(f"fetch {url}: {e}", flush=True)
        return hit[1] if hit else None


def faq():
    items = fetch(f"{RAW}/discord-bot/faq.json", 1800)
    if not items:
        items = json.loads((HERE / "faq.json").read_text(encoding="utf-8"))
    return items


def wiki_pages():
    """[(title, page)] from the wiki's sidebar, in its order."""
    side = fetch(f"{RAW}/wiki/_Sidebar.md", 1800, parse=lambda s: s) or ""
    pages = re.findall(r"\[([^\]]+)\]\(([^)]+)\.md\)", side)
    return pages or [("Home", "Home"), ("Installing", "Installing"), ("Troubleshooting", "Troubleshooting")]


def latest():
    return fetch(f"https://api.github.com/repos/{REPO}/releases/latest", 600)


def release_embed(rel):
    body = (rel.get("body") or "").replace("\r\n", "\n")
    picture = re.search(r"!\[[^\]]*\]\((https://[^)\s]+)\)", body)
    body = re.sub(r"!\[[^\]]*\]\([^)]*\)\s*", "", body)
    body = re.sub(r"^## What's new in [^\n]*\n+", "", body.strip())
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
    if len(body) > 3500:
        body = body[:3490].rsplit("\n", 1)[0] + "\n…"
    version = rel["tag_name"].lstrip("v")
    e = discord.Embed(title=f"Ultra Front End {version}", url=rel["html_url"], description=body, color=AMBER)
    if picture:
        e.set_image(url=picture[1])
    e.set_footer(text="The app updates itself. /download for the installer")
    return e


class Bot(discord.Client):
    def __init__(self):
        # guilds: so a member's roles can be read (for /devkey); no privileged intents
        super().__init__(intents=discord.Intents(guilds=True), activity=discord.Game("ultrafrontend.app"))
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        guild = discord.Object(id=GUILD)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)

    async def on_ready(self):
        print(f"Signed in as {self.user} ({self.user.id})", flush=True)
        # The logo and the banner (discord-bot/art), once: only while the bot has none
        want = {}
        if self.user.avatar is None:
            want["avatar"] = LOGO
        if getattr(self.user, "banner", None) is None:
            want["banner"] = f"{RAW}/discord-bot/art/banner.png"
        for field, url in want.items():
            try:
                data = await asyncio.to_thread(lambda u=url: urllib.request.urlopen(u, timeout=15).read())
                await self.user.edit(**{field: data})
                print(f"set {field}", flush=True)
            except Exception as e:
                print(f"{field}: {e}", flush=True)

bot = Bot()


@bot.tree.command(description="Where to download Ultra Front End")
async def download(inter: discord.Interaction):
    rel = await asyncio.to_thread(latest)
    version = f" {rel['tag_name'].lstrip('v')}" if rel else ""
    e = discord.Embed(title=f"Download Ultra Front End{version}", url=SITE, color=AMBER,
                      description=f"**[Download the installer]({SETUP})** for Windows 10 and 11 "
                                  f"or see everything at **[ultrafrontend.app]({SITE})**.\n\n"
                                  f"It's free. Once it's installed, it updates itself.")
    e.set_thumbnail(url=LOGO)
    await inter.response.send_message(embed=e)


@bot.tree.command(description="The newest version and what's new in it")
async def version(inter: discord.Interaction):
    rel = await asyncio.to_thread(latest)
    if not rel:
        await inter.response.send_message(f"Couldn't reach GitHub just now. The releases are at https://github.com/{REPO}/releases", ephemeral=True)
        return
    await inter.response.send_message(embed=release_embed(rel))


@bot.tree.command(description="A page of the wiki")
@app_commands.describe(page="Which page (leave empty for the wiki's front page)")
async def wiki(inter: discord.Interaction, page: str = ""):
    pages = await asyncio.to_thread(wiki_pages)
    match = next((p for p in pages if page and page.lower() in (p[0].lower(), p[1].lower())), None)
    if not match and page:
        match = next((p for p in pages if page.lower() in p[0].lower()), None)
    title, slug = match or ("Wiki", "")
    url = f"{WIKI}/{slug}" if slug and slug != "Home" else WIKI
    e = discord.Embed(title=f"{title} · Ultra Front End wiki", url=url, color=AMBER,
                      description="\n".join(f"[{t}]({WIKI}/{s if s != 'Home' else ''})" for t, s in pages) if not match else None)
    await inter.response.send_message(embed=e)


@wiki.autocomplete("page")
async def wiki_complete(inter: discord.Interaction, current: str):
    pages = await asyncio.to_thread(wiki_pages)
    return [app_commands.Choice(name=t, value=s) for t, s in pages if current.lower() in t.lower()][:25]


@bot.tree.command(name="faq", description="Answers to common questions")
@app_commands.describe(question="Start typing to pick a question")
async def faq_command(inter: discord.Interaction, question: str = ""):
    items = await asyncio.to_thread(faq)
    hit = next((i for i in items if question and question.lower() == i["q"].lower()), None)
    if not hit and question:
        hit = next((i for i in items if question.lower() in i["q"].lower()), None)
    if hit:
        e = discord.Embed(title=hit["q"], description=hit["a"], color=AMBER)
    else:
        e = discord.Embed(title="Common questions", color=AMBER,
                          description="\n".join(f"• {i['q']}" for i in items) + "\n\nUse `/faq` and pick one, or ask in #help.")
    await inter.response.send_message(embed=e)



@faq_command.autocomplete("question")
async def faq_complete(inter: discord.Interaction, current: str):
    items = await asyncio.to_thread(faq)
    return [app_commands.Choice(name=i["q"][:100], value=i["q"][:100]) for i in items if current.lower() in i["q"].lower()][:25]


def tidy_code(code):
    """A PC's code as the key screen shows it (7KQ2-M9XD-4TZA), or "" if it isn't one."""
    raw = "".join(ch for ch in (code or "").upper() if ch.isalnum())
    if len(raw) != 12 or not all(ch in "ABCDEFGHJKLMNPQRSTUVWXYZ2345678" + "9" for ch in raw):
        return ""
    return "-".join(raw[i:i + 4] for i in range(0, 12, 4))


def allow_pc(user_id, code):
    """Notes that this person had a key for this PC: False when it would be more than DEV_MAX_PCS recent PCs."""
    try:
        issued = json.loads(DEV_ISSUED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        issued = {}
    now, uid = int(time.time()), str(user_id)
    pcs = {c: t for c, t in issued.get(uid, {}).items() if now - t < DEV_DAYS * 86400}
    if code not in pcs and len(pcs) >= DEV_MAX_PCS:
        return False
    pcs[code] = now
    issued[uid] = pcs
    DEV_ISSUED.write_text(json.dumps(issued), encoding="utf-8")
    return True


def dev_key(user_id, code):
    """An access key for dev builds on one PC: UFE1.<payload>.<Ed25519 signature>, base64url (devkey.py checks it)."""
    from cryptography.hazmat.primitives import serialization
    signer = serialization.load_pem_private_key(DEV_SIGNING.read_bytes(), None)
    expiry = int(time.time()) + DEV_DAYS * 86400
    payload = json.dumps({"u": str(user_id), "m": code, "e": expiry}, separators=(",", ":")).encode()
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    return f"UFE1.{b64(payload)}.{b64(signer.sign(payload))}", expiry


@bot.tree.command(description="Your access key for dev builds (supporters and testers)")
@app_commands.describe(code="The code the dev build shows for your PC, like 7KQ2-M9XD-4TZA")
async def devkey(inter: discord.Interaction, code: str):
    roles = {r.name for r in getattr(inter.user, "roles", [])}
    if not roles & DEV_ROLES:
        await inter.response.send_message(
            "Dev builds are for supporters and testers. Become a supporter at https://ko-fi.com/imsammy/tiers "
            "(link your Discord when you join and the role arrives by itself), then type /devkey again.", ephemeral=True)
        return
    pc = tidy_code(code)
    if not pc:
        await inter.response.send_message(
            "That isn't a PC code. In Ultra Front End, Settings › About › Dev builds shows your PC's code, like "
            "7KQ2-M9XD-4TZA (so does the dev build's key screen). Then type /devkey with that code.", ephemeral=True)
        return
    if not await asyncio.to_thread(allow_pc, inter.user.id, pc):
        await inter.response.send_message(
            f"You've had keys for {DEV_MAX_PCS} different PCs in the last {DEV_DAYS} days, the most there can be. "
            "Ask a moderator if you've changed PC.", ephemeral=True)
        return
    try:
        key, expiry = dev_key(inter.user.id, pc)
    except Exception as e:
        print(f"devkey: {e}", flush=True)
        await inter.response.send_message("Couldn't make a key just now. Tell a moderator.", ephemeral=True)
        return
    print(f"devkey for {inter.user.id} on {pc}", flush=True)
    e = discord.Embed(title="Your dev build access key", color=AMBER, description=(
        f"```\n{key}\n```\n"
        f"Copy it, then in Ultra Front End choose **Settings › About › Use the key I copied** and **Switch to dev builds**. "
        f"It updates itself to each new dev build from then on. (Opened the dev build download instead? Paste it there.)\n\n"
        f"It works on the PC with the code **{pc}** only, until <t:{expiry}:D>. "
        f"Type /devkey with the same code any time for a fresh one. Dev builds are unfinished, so keep backups.\n"
        f"Or **[download the dev build]({DEV_DOWNLOAD})** and paste it on its key screen."))
    await inter.response.send_message(embed=e, ephemeral=True)


def token():
    t = os.environ.get("UFE_BOT_TOKEN", "").strip()
    path = Path.home() / ".config" / "ufe-bot" / "token"
    if not t and path.exists():
        t = path.read_text(encoding="utf-8").strip()
    if not t:
        raise SystemExit(f"No token: put the bot's token in {path}")
    return t


if __name__ == "__main__":
    bot.run(token())
