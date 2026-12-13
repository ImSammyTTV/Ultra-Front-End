# Ultra Front End Discord bot

Slash commands for the Discord server: `/download`, `/version` (the newest release and what's new), `/wiki [page]` and
`/faq [question]`. Release posts in #announcements come from `.github/workflows/discord.yml`, not from this bot.

- The FAQ is `faq.json` here; the bot re-reads it (and the wiki's `_Sidebar.md`) from GitHub every 30 minutes, so an edit
  pushed to main shows up without a restart.
- It runs on the Pi as a user service, from `~/ufe-bot` (bot.py, faq.json, a `.venv` with `requirements.txt`).
  Update: copy `bot.py` there and `systemctl --user restart ufe-bot`. Logs: `journalctl --user -u ufe-bot -f`.
- The token lives only on the Pi, in `~/.config/ufe-bot/token` (mode 600). Never commit it or paste it anywhere.
  If it ever leaks: Discord Developer Portal › the app › Bot › Reset Token, and put the new one in that file.

## Dev build keys (/devkey)

`/devkey code:<PC code>` gives anyone with the Supporter, Tester, Moderator or Developer role a 35-day access key for dev
builds, shown only to them. The key works only on the PC whose code they gave (the dev build's key screen shows it), and
one person can have keys for at most 3 PCs in 35 days (recorded in `~/.config/ufe-bot/devkeys.json`; delete their entry
there if someone genuinely changed PC). Keys are signed with the private key in `~/.config/ufe-bot/devkey.pem` on the Pi (mode 600, made there,
never copied anywhere); the app checks them with the public half, `DEV_PUBLIC_KEY` in `server.py` (see `devkey.py`).
If that private key is ever lost or leaked, make a new pair, put the new public key in `server.py`, and build again: old
keys then stop working in new dev builds.

Dev builds come from Actions › Dev build › Run workflow (`.github/workflows/dev-build.yml`), which posts in #dev-previews
through the `DISCORD_DEV_WEBHOOK` secret.
