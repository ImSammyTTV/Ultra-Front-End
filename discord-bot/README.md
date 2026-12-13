# Ultra Front End Discord bot

Slash commands for the Discord server: `/download`, `/version` (the newest release and what's new), `/wiki [page]` and
`/faq [question]`. Release posts in #announcements come from `.github/workflows/discord.yml`, not from this bot.

- The FAQ is `faq.json` here; the bot re-reads it (and the wiki's `_Sidebar.md`) from GitHub every 30 minutes, so an edit
  pushed to main shows up without a restart.
- It runs on the Pi as a user service, from `~/ufe-bot` (bot.py, faq.json, a `.venv` with `requirements.txt`).
  Update: copy `bot.py` there and `systemctl --user restart ufe-bot`. Logs: `journalctl --user -u ufe-bot -f`.
- The token lives only on the Pi, in `~/.config/ufe-bot/token` (mode 600). Never commit it or paste it anywhere.
  If it ever leaks: Discord Developer Portal › the app › Bot › Reset Token, and put the new one in that file.
