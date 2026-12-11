<p align="center">
  <img src="assets/logo/banner.png" alt="Ultra Front End" width="100%">
</p>

<p align="center">
  <a href="https://github.com/ImSammyTTV/Ultra-Front-End/releases/latest"><img src="https://img.shields.io/github/v/release/ImSammyTTV/Ultra-Front-End?style=for-the-badge&color=3aa0ff&label=Download" alt="Latest release"></a>
  <a href="https://github.com/ImSammyTTV/Ultra-Front-End/releases"><img src="https://img.shields.io/github/downloads/ImSammyTTV/Ultra-Front-End/total?style=for-the-badge&color=f5b400&label=Downloads" alt="Downloads"></a>
  <img src="assets/badges/windows.svg" alt="Windows 10 and 11">
  <a href="LICENSE"><img src="assets/badges/license.svg" alt="MIT license"></a>
  <a href="https://ko-fi.com/imsammy"><img src="https://img.shields.io/badge/Buy_me_a-drink-ff5e5b?style=for-the-badge&logo=kofi&logoColor=white" alt="Buy me a drink on Ko-fi"></a>
</p>

<p align="center">
  <b>Ultra Front End</b> is a fullscreen, controller-first game launcher for Windows.<br>
  Your PC games, emulators and ROMs on one console-style home screen, with a menu you can open over any game.
</p>

<p align="center">
  <a href="https://github.com/ImSammyTTV/Ultra-Front-End/releases/latest"><b>Download</b></a> ·
  <a href="#quick-start"><b>Quick start</b></a> ·
  <a href="#controls"><b>Controls</b></a> ·
  <a href="#roms-and-bios"><b>ROMs and BIOS</b></a> ·
  <a href="#help"><b>Help</b></a> ·
  <a href="wiki/Home.md"><b>Wiki</b></a> ·
  <a href="https://github.com/ImSammyTTV/Ultra-Front-End/issues/new"><b>Report a bug</b></a>
</p>

---

## Features

<table>
<tr>
<td width="50%" valign="top">

### Every game in one place
**Steam, Epic Games, EA app, Ubisoft Connect, GOG, Rockstar Games and Battle.net**, plus your own games folders and
ROMs. Store games start through their own launcher, so sign-in, updates and cloud saves still work.

</td>
<td width="50%" valign="top">

### Emulators set up for you
Pick the consoles you play and their emulators are set up for you. You can add new ones any time in
**Settings › Systems**.

</td>
</tr>
<tr>
<td valign="top">

### In-game menu
Open it over any game for **volume, music, screenshots, recording** and **Close game**. While it's open, your
controller works the menu, not the game.

</td>
<td valign="top">

### Artwork
Covers come from Steam and libretro automatically. Connect **SteamGridDB** (free, optional) to pick any game's cover,
background and logo, **animated ones too**.

</td>
</tr>
<tr>
<td valign="top">

### Extras
A **performance overlay**, a **controller tester**, achievements, game news and an **album** of your screenshots and
videos.

</td>
<td valign="top">

### Keeps itself up to date
Updates install by themselves when you're **not playing**. **Settings › About** checks for one now.
It can start with Windows, ready for the Xbox button.

</td>
</tr>
</table>

---

## Quick start

1. **Download** `UltraFrontEnd-Setup.exe` from the [latest release](https://github.com/ImSammyTTV/Ultra-Front-End/releases/latest)
   and run it. Everything goes in `C:\Ultra-Front-End`: the app in `App`, with your `ROMs` and `Emulators` beside it.
   No administrator prompt is needed.
2. **Follow the setup guide.** Pick your consoles and whether it starts with Windows.
3. **Play.** Installed games are found by themselves. Connect store accounts in **Settings › Accounts** for the rest.

**Linux and Steam Deck** (x86-64)

1. **Download** `UltraFrontEnd-linux-x86_64.AppImage` from the [latest release](https://github.com/ImSammyTTV/Ultra-Front-End/releases/latest).
   On a Steam Deck, do this in **Desktop Mode**. Put it in a folder of your own (`~/Applications` is a good place), then right-click it → **Properties → Permissions → Is executable**.
2. **Steam Deck Game Mode:** in Desktop Mode, right-click the AppImage → **Add to Steam**. It then shows in your Steam library under Non-Steam, and Steam gives it the Deck's controls.
3. **Follow the setup guide** as above. Your ROMs go in `~/ROMs` unless you choose another folder (an SD card works). Emulators install from Flathub for your account, no password needed;
   emulators you already have from Flathub, EmuDeck (`~/Applications`) or your distribution are found too. The in-game menu, screenshots and recording are Windows-only for now.

> [!TIP]
> **Windows says it "protected your PC"?** The app isn't signed yet. Click **More info › Run anyway**.

> [!NOTE]
> Windows is the only platform for now.

---

## Controls

| Button | Home screen | In a game |
|---|---|---|
| **A** / **B** | Select / Back | |
| **Y** or **Start** | Game menu | |
| **View** | Quick Access | |
| **LB** / **RB** | Change tab | |
| **Xbox**, **Steam** or **View + Start** | Open the frontend | In-game menu |
| **View + RB** | | Screenshot |
| **View + LB** | | Start or stop recording |

A keyboard (arrow keys, **Enter**, **Esc**), a mouse and touch screens work too.

---

## ROMs and BIOS

Setup makes a folder for each console. Drop your games into the right one:

```
C:\Ultra-Front-End\ROMs
├── PS2
│   ├── BIOS          ← the console's BIOS files (see the README.txt inside)
│   └── My Game.iso
├── GameCube
│   └── …
└── PS1
    ├── BIOS          ← scph5501.bin and the other PS1 BIOS files
    └── …
```

Each `BIOS` folder's `README.txt` lists the files that console needs, and they're copied to the emulator for you.
Zipped games are unpacked when you play them.

> [!IMPORTANT]
> **Ultra Front End doesn't come with any games, ROMs, BIOS files or console keys, and never downloads them.** Use
> only games and system files you've copied from your own consoles and discs. Downloading them from elsewhere is
> against the law in most countries. The emulators it installs are separate projects, each with its own license.

---

## Help

<details>
<summary><b>A game is missing</b></summary>

Installed games from the supported stores are found by themselves. For Steam games you haven't installed, and for
Epic, connect the account in **Settings › Accounts**. For anything else, add its folder (or a single game) in
**Settings › Libraries**.
</details>

<details>
<summary><b>An emulated game won't start</b></summary>

Open **Settings › Systems** and choose the console. Its page says whether the emulator is installed and which BIOS files
are missing. Some consoles (PS1, PS2, Saturn and others) can't start any game without them.
</details>

<details>
<summary><b>The in-game menu doesn't open</b></summary>

It opens over games started from the frontend. Check that **Settings › General › Open with the Xbox button** is on.
With a Steam Controller, press the Steam button once in the game.
</details>

<details>
<summary><b>Custom artwork</b></summary>

Go to **Settings › Accounts › SteamGridDB**, choose **Open SteamGridDB**, sign in (or make a free account), choose
**Generate API Key** and paste it into the frontend. Then press **Y** on any game and choose **Artwork**.
</details>

<details>
<summary><b>Where are my settings and logs?</b></summary>

In `C:\Ultra-Front-End\App\data`. `errors.log` holds any errors and `emulator-install.log` any emulator install that
failed. Updating never removes them.
</details>

More help, and a page for each part of the app, is in the **[wiki](wiki/Home.md)**.

**Found a bug or have an idea?** [Open an issue](https://github.com/ImSammyTTV/Ultra-Front-End/issues/new). Say what
you expected and what happened, and attach `errors.log` if there is one.

---

## Code signing policy

<details>
<summary>How Windows downloads are signed</summary>

Windows releases will be signed once the project's application to SignPath Foundation is approved.
When they are:

- Free code signing is provided by [SignPath.io](https://about.signpath.io), with the certificate by [SignPath Foundation](https://signpath.org).
- Only builds made by this repository's [GitHub Actions release workflow](.github/workflows/release.yml) from its public source code are signed.
- **Committers and reviewers:** [ImSammyTTV](https://github.com/ImSammyTTV)
- **Approver:** [ImSammyTTV](https://github.com/ImSammyTTV). Every signing request is approved manually.
- **Privacy:** there is no account, analytics or tracking, and your library stays on your PC. To show artwork and
  details, the frontend looks up your games' names on Steam, libretro, Wikipedia, Wikidata and Metacritic, and plays trailers from
  YouTube (fetching a trailer once to cut screenshots when a game has none) (turn off **Find artwork & info online** in Settings to skip the artwork and description lookups). It downloads emulators and
  RetroArch cores from their official sources (winget, libretro, Dolphin, GitHub) only when you install one, connects to SteamGridDB
  and RetroAchievements only if you add your own API key, to Epic Games only if you sign in to your Epic account
  (for your library, its artwork and friends), and checks GitHub for updates. The **Store** page asks Steam for games, prices and release dates, using your Windows country; with Steam connected it reads your wishlist, and it asks about your recently played Steam games to suggest others. **Store › Prices** is optional: with your own [IsThereAnyDeal](https://isthereanydeal.com/) API key it sends IsThereAnyDeal your Windows country, the Steam IDs of the listed games and what you search for, and shows its prices and shop links unchanged (the links can carry its affiliate tags). Ultra Front End isn't affiliated with IsThereAnyDeal. The built-in **Browser** goes only where you take it (searches use DuckDuckGo). The setup guide shows this
  when you first open the app, with **Find artwork & info online** as a choice.
- **Changes to your PC:** Setup installs for your Windows account only (no administrator prompt) and adds Start menu
  shortcuts and an entry in Settings › Apps. The setup guide then asks about starting with Windows and about
  **Keep games on screen**, which adds `SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS=0` to your account's environment; nothing is
  changed before you've seen those choices. When you install emulators or game launchers, Windows asks once for
  administrator permission and a helper runs `winget install` for those packages only, then closes. Uninstall (Settings ›
  Apps) removes the app, its shortcuts, its start-up entry and the Keep games on screen variable; emulators stay in `C:\Ultra-Front-End\Emulators` and
  installed launchers stay in Settings › Apps, where each can be removed on its own.
</details>

---

## License

[MIT](LICENSE) © ImSammyTTV. Third-party software and artwork: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
