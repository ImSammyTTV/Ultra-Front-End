<p align="center">
  <img src="assets/logo/banner.png" alt="Ultra Front End" width="100%">
</p>

<p align="center">
  Ultra Front End is a free game launcher for Windows that works like a console's home screen.<br>
  It fills the screen and puts your PC games, emulators and ROMs in one place.<br>
  It's made for playing with a controller, on a TV, at your desk or on a Windows handheld.
</p>

<p align="center">
  <a href="https://github.com/ImSammyTTV/Ultra-Front-End/releases/latest"><img src="https://img.shields.io/github/v/release/ImSammyTTV/Ultra-Front-End?style=for-the-badge&color=3aa0ff&label=Download" alt="Latest release"></a>
  <a href="https://github.com/ImSammyTTV/Ultra-Front-End/releases"><img src="https://img.shields.io/github/downloads/ImSammyTTV/Ultra-Front-End/total?style=for-the-badge&color=f5b400&label=Downloads" alt="Downloads"></a>
  <img src="assets/badges/windows.svg" alt="Windows 10 and 11">
  <a href="LICENSE"><img src="assets/badges/license-gpl.svg" alt="GPL-3.0 license"></a>
  <a href="https://discord.gg/9aNNBU8Sbq"><img src="https://img.shields.io/badge/Join_us_on-Discord-5865f2?style=for-the-badge&logo=discord&logoColor=white" alt="Join us on Discord"></a>
  <a href="https://ko-fi.com/imsammy"><img src="https://img.shields.io/badge/Buy_me_a-drink-ff5e5b?style=for-the-badge&logo=kofi&logoColor=white" alt="Buy me a drink on Ko-fi"></a>
</p>

<p align="center">
  <b>Free and open source · Windows 10 and 11 · No account needed</b><br>
  It doesn't come with any games, ROMs or BIOS files.
</p>

<p align="center">
  <a href="https://ultrafrontend.app"><b>Website</b></a> ·
  <a href="#install"><b>Install</b></a> ·
  <a href="wiki/Home.md"><b>Wiki</b></a> ·
  <a href="https://discord.gg/9aNNBU8Sbq"><b>Discord</b></a> ·
  <a href="https://github.com/ImSammyTTV/Ultra-Front-End/issues/new"><b>Report a bug</b></a>
</p>

<p align="center">
  <img src="assets/readme/tour.webp" alt="A tour of Ultra Front End: the home screen and its platform tabs, a game's page, the game menu, Quick Access, the Library, Settings and the languages to download" width="100%">
</p>

---

## What it does

<table>
<tr>
<td width="50%" valign="top"><img src="site/img/fe-home.jpg" alt="The home screen: a row of game covers over the selected game's artwork, with round buttons below"><br><b>One home screen</b> for every game, with a tab for PC and each emulated system.</td>
<td width="50%" valign="top"><img src="site/img/fe-details.jpg" alt="A game's page: its logo, description, playtime and screenshots"><br><b>A page for each game</b> with its trailer, screenshots, playtime and achievements.</td>
</tr>
<tr>
<td width="50%" valign="top"><img src="site/img/fe-quickaccess.jpg" alt="Quick Access open beside the home screen"><br><b>Quick Access</b> for sound, Wi-Fi, Bluetooth, batteries and power, on Home and over your game.</td>
<td width="50%" valign="top"><img src="site/img/fe-library.jpg" alt="The Library page: game covers in a grid, with category filters above"><br><b>Your whole library</b> in a grid you can filter, sort and search.</td>
</tr>
</table>

- **Every game in one place.** Steam, Epic Games, EA app, Ubisoft Connect, GOG, Rockstar Games, Battle.net, Amazon Games, Xbox, your own folders and your ROMs. Each game still starts through its own launcher.
- **Emulators installed for you.** Pick from about 70 systems, put your games in that system's folder, and they join your home screen.
- **Artwork that fills itself in,** or choose your own with a free SteamGridDB key.
- **A Store to find what to play next,** with prices, release dates and your Steam wishlist. It doesn't sell anything.
- **Profiles** for each person, an **add-on store**, and **33 languages**.
- **Starts with Windows** and opens with the **Xbox** button. Every screen works with a controller; see [the controls](wiki/Getting-around.md#controls).

---

## Install

**Three steps to your home screen.** For Windows 10 and 11. Setup installs for your Windows account only, so there's
no administrator prompt.

1. **Install it.** Download `UltraFrontEnd-Setup.exe` from the
   [latest release](https://github.com/ImSammyTTV/Ultra-Front-End/releases/latest) and run it. Everything goes in
   `C:\Ultra-Front-End`, with folders for your ROMs and emulators beside the app.
2. **Follow the setup guide.** Choose a name, the systems you play and whether it starts with Windows. If it installs
   emulators, Windows may ask for permission once.
3. **Play.** Your installed games are found by themselves. Connect Steam or Epic in **Settings › Accounts** to see the
   rest of what you own.

> [!NOTE]
> **Windows may say it "protected your PC".** The app isn't code-signed. Choose **More info › Run anyway**, or
> install with winget instead.

**Or install with winget.** Open **Terminal** from the Start menu and run:

```powershell
winget install ImSammyTTV.UltraFrontEnd
```

There's no "protected your PC" message this way. winget can be a few versions behind the download; the app then updates
itself to the latest one while you're not playing. Carry on from step 2.

---

## ROMs and BIOS

The setup guide makes a folder for each system you choose in `C:\Ultra-Front-End\ROMs`. Put your games in it, and the
console's BIOS files in its `BIOS` folder (its `README.txt` lists them). [More about emulators and ROMs](wiki/Emulators-and-ROMs.md).

> [!IMPORTANT]
> **Bring your own games.** Ultra Front End doesn't come with any games, ROMs, BIOS files or console keys, and never
> downloads them. Use only games and system files you've copied from your own consoles and discs. Downloading them
> from elsewhere is against the law in most countries. The emulators it installs are separate projects, each with its
> own license.

---

## Help

Something not working? See [Troubleshooting](wiki/Troubleshooting.md), ask in #help on [Discord](https://discord.gg/9aNNBU8Sbq), or [open an issue](https://github.com/ImSammyTTV/Ultra-Front-End/issues/new)
with what you expected, what happened and `errors.log` from `C:\Ultra-Front-End\App\data` if there is one.

---

## Privacy and your PC

Free and open source (GPL-3.0), made by one developer, ImSammyTTV. No account, ads or tracking, and your library
stays on your PC. The only count is one you choose: **Count me as a user** (off unless you turn it on). If you'd like to say thanks, you can [buy me a drink on Ko-fi](https://ko-fi.com/imsammy).
The app stays free for everyone; [Ko-fi supporters](https://ko-fi.com/imsammy/tiers) (A$5 a month) also get the Supporter role on [Discord](https://discord.gg/9aNNBU8Sbq)
and early access to development builds in a private channel.

<details>
<summary><b>What it connects to</b></summary>

There is no account, ads or tracking, and your library stays on your PC.

- **Count me as a user** (off unless you tick it in Setup or turn it on in Settings › General). Once a day it sends a random number made on your PC, the app's version, your Windows version and the app's language to app-data.imsammy.com, so I can see how many people use the app. Nothing about your games, accounts or name, and the server keeps no addresses. Turn it off and your count is deleted from the server.

- **Artwork and details.** The frontend looks up your games' names on Steam, libretro, Wikipedia, Wikidata and
  Metacritic. Only the name is sent: to Steam's store search, for instance, which also finds the cover of a game from
  another shop that has none. Turn off **Find artwork & info online** in Settings to skip the artwork and description lookups.
- **Spotify.** Only if you connect it, with a Spotify app of your own: it asks Spotify whether the song playing is in
  your Liked Songs, and saves it there when you select +.
- **Trailers.** It plays trailers from YouTube, and fetches a trailer once to cut screenshots when a game has none.
- **Emulators.** It downloads emulators and RetroArch cores from their official sources (winget, libretro, Dolphin,
  GitHub), only when you install one.
- **Your accounts.** It connects to SteamGridDB and RetroAchievements only if you add your own API key, and to Steam or Epic
  Games only if you sign in to that account (for your library, its artwork and friends).
- **Updates and languages.** It checks GitHub for updates, and downloads a language other than English from this
  project's GitHub page when you choose it, or when Windows is set to it.
- **The Store.** The Store page asks Steam for games, prices and release dates, using your Windows country. With Steam
  connected it reads your wishlist, and it asks about your recently played Steam games to suggest others.
- **Store › Prices** is optional. With your own [IsThereAnyDeal](https://isthereanydeal.com/) API key it sends
  IsThereAnyDeal your Windows country, the Steam IDs of the listed games and what you search for, and shows its prices
  and shop links unchanged (the links can carry its affiliate tags). Ultra Front End isn't affiliated with
  IsThereAnyDeal.

The setup guide shows this when you first open the app, with **Find artwork & info online** as a choice.

</details>

<details>
<summary><b>What it changes on your PC</b></summary>

- **Setup** installs for your Windows account only (no administrator prompt). It adds a Start menu shortcut, a desktop
  shortcut unless you untick it, and an entry in Settings › Apps.
- **The setup guide** then asks about starting with Windows and about **Keep games on screen**, which adds
  `SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS=0` to your account's environment. Nothing is changed before you've seen those
  choices.
- **Emulators and game launchers.** When you install them, Windows asks once for administrator permission and a helper
  runs `winget install` for those packages only, then closes.
- **Signing in to Windows automatically** is optional and off unless you turn it on, in the setup guide or in
  Settings › General. It asks for your Windows password once and for administrator permission. Windows then keeps the
  password the way its own User Accounts window does, stops asking for the sign-in when the PC wakes up, and switches off
  "only allow Windows Hello sign-in" if that was on. Turning it off in Settings › General undoes all of this.
- **Uninstall** (Settings › Apps) removes the app, its shortcuts, its start-up entry and the Keep games on screen
  variable. Emulators stay in `C:\Ultra-Front-End\Emulators` and installed launchers stay in Settings › Apps, where
  each can be removed on its own. It does not turn automatic sign-in off: do that in Settings › General first.

</details>

---

## License

[GPL-3.0](LICENSE) © ImSammyTTV. Versions up to 1.3.4 were released under MIT. Third-party software and artwork: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
Game artwork and names in the screenshots belong to their owners. Ultra Front End isn't affiliated with the stores or
services it works with.

### Name and logo

The GPL-3.0 license covers the code, not the name or the logo. You're welcome to fork Ultra Front End and share your own
version (under GPL-3.0 too, with its source), but please give it a different name and don't use the Ultra Front End logo, so nobody mistakes it for this
project or its releases. Saying your version is "based on Ultra Front End" is fine. See [TRADEMARKS.md](TRADEMARKS.md).
