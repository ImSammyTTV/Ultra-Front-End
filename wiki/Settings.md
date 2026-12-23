# Settings

Open **Settings** from the home screen's round buttons.

| Page | What's there |
|---|---|
| **Profile** | Your name, profile icon (or a picture of your own), time zone, **Profile PIN** and which emulators keep each profile's saves apart (both below). The clock follows the time zone. |
| **Accounts** | Steam, Epic Games, SteamGridDB and RetroAchievements; the store launchers found on this PC. See [Your games](Your-games.md). |
| **Libraries** | Your ROMs folder, and your own folders of PC games, ROMs, single games and folders. See [Your games](Your-games.md). |
| **Systems** | The consoles you play: their emulators and BIOS files. See [Emulators and ROMs](Emulators-and-ROMs.md). |
| **Artwork & info** | Where artwork and game info come from, and SteamGridDB. See [Artwork and game info](Artwork-and-game-info.md). |
| **General** | How the frontend starts and looks (below). |
| **Controllers** | The quick-menu button, the Xbox button, the **Controller tester**. |
| **Hidden games** | Games you've hidden: unhide them here. |
| **Add-ons** | Install and set up add-ons. See [Add-ons](Add-ons.md). |
| **About** | Your version, updates and the update channel, emulator updates, licences, and **Run the setup guide again**. See [Updates](Updates.md). |

## General

- **Intro** and **Outro:** the opening and closing animations
- **Full-screen game art:** the selected game's background behind the home screen
- **Find artwork & info online**
- **Start with Windows:** open the frontend, start in the background, or not at all
- **Do not disturb while playing:** Windows' notifications stay hidden during a game
- **Keep games on screen:** asks games not to minimise when the in-game menu opens
- **Open with the Xbox button**
- **Installed Steam games** and **Show games that aren't installed**
- **UI scale**, **Platform icons**, **Sounds** and **UI sounds volume**
- **Fullscreen**
- **Rescan everything**
- **Windows full-screen mode home app** (*Experimental*): offer Ultra Front End as the home app of Windows' full-screen gaming mode. Not supported by Microsoft, and needs Developer Mode. See [Full-screen mode home app](Full-screen-mode.md).

## Profile PIN

A PIN set in **Settings › Profile** keeps other people in your home out of that profile inside the app; it doesn't encrypt anything, and anyone who can open the PC's files can still read them. If you forget it, there's no way round it in the app: delete `pin.json` in the profile's folder (the data folder itself for the first profile, `profiles\<id>` inside it for the others) and the PIN is gone. **Open this profile's folder**, under the PIN in Settings, shows where that is while you're in the profile.

## Each profile's emulator saves

The first profile keeps every emulator's saves exactly where they always were: its games start just as before. Every other profile gets its own saves and save states in `profiles\<id>\saves` inside the data folder (**Open this profile's saves folder** in Settings › Profile), for the emulators below. Each launch points the emulator there through an option the emulator itself documents, for that launch only; the emulator's own settings files are never changed, and nothing is copied, moved or deleted from the first profile's saves. A profile that already played these games before it had its own saves starts with empty ones: the earlier saves are still the first profile's.

| Emulator | How |
|---|---|
| RetroArch | a config added for the launch (save and save state folders) |
| Dolphin | `-u` (its whole user folder: its settings are copied in once, never its saves) |
| PCSX2 | `-datapath` (settings copied in once; not when PCSX2 is set up as portable) |
| mGBA | `-C savegamePath=… -C savestatePath=…` |
| MAME | `-nvram_directory`, `-state_directory`, `-diff_directory` |
| ScummVM | `--savepath` |
| PPSSPP 2.0 or newer | `--memstick` (a whole memory stick of its own: its settings, the `.ini` files in `PSP\SYSTEM`, are copied in once). An older PPSSPP can't, so a profile's PSP games are refused until it's updated |
| Mednafen | `-ovconfig`, an override file Mednafen only reads, naming the save, backup and save state folders. Refused when one of Mednafen's own per-system or per-game override files names a save folder |
| ares v148 or newer | `--settings-file` (a settings file of the profile's own, copied once from the first profile's) and `--setting Paths/Saves=…`. An older ares is refused |
| Ruffle | `--save-directory` |

Every other emulator keeps one set of saves that all profiles share, and the app says so the first time a profile other than the first plays in it: DuckStation, RPCS3, shadPS4, KytyPS5, Vita3K, the Switch emulators, Cemu, Project64, Mesen, Azahar, melonDS, Xenia, xemu, Flycast, Ymir, Supermodel, Stella, BigPEmu, openMSX, Atari800, EKA2L1, VICE, Amiberry, ZEsarUX, Hatari, DOSBox Staging and AppleWin. Of those whose documentation and source have been checked so far, none has a documented way to do this safely for one launch: either there's no such option, or it would also move the emulator's installed games, firmware or settings, or the emulator would still read the first profile's saves. A launch whose own options already choose a save folder is refused for a profile other than the first, so it can't end up in the first profile's.

Removing a profile deletes its folder, its emulator saves included. The first profile's saves are never touched.
