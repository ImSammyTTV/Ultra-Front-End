# Installing

## Windows 10 and 11

### With winget (recommended)

1. Open **Terminal** (right-click the Start button › **Terminal**), paste this and press Enter:

   ```powershell
   winget install ImSammyTTV.UltraFrontEnd
   ```

   It installs in a few seconds, with no administrator prompt and no "Windows protected your PC" warning: winget checks
   the download before it runs it.
2. Open **Ultra Front End** from the Start menu and follow the **setup guide**: your name and icon, your time zone, your
   accounts, the consoles you play and whether it starts with Windows.
3. Play. Installed games are found by themselves.

winget comes with Windows 11 and recent Windows 10. On a brand-new PC it can take a few minutes after you first sign in
before it works; if Terminal says `winget` isn't recognised, update **App Installer** from the Microsoft Store.

### With the download

1. Download **`UltraFrontEnd-Setup.exe`** from the [latest release](https://github.com/ImSammyTTV/Ultra-Front-End/releases/latest) and run it.
   No administrator prompt is needed.
2. Follow the **setup guide**, as above.

> **Windows says it "protected your PC"?** The app isn't signed yet. Choose **More info › Run anyway**, or install with
> winget instead.

Either way, the app [updates itself](Updates.md) from then on. winget can be a few versions behind the download, and
catches up that way.

### Where everything goes

```
C:\Ultra-Front-End
├── App          ← the app, and its data folder (settings, art, logs)
├── ROMs         ← a folder for each console you play
└── Emulators    ← the emulators it installs for you
```

Your settings are in `C:\Ultra-Front-End\App\data`. Updating never removes them, and a fresh download picks them up again.
If you ran the plain download first, its settings come along when it is on the same drive; on another drive they stay beside
it, and Setup's last page says where.

## Starting with Windows

**Settings › General › Start with Windows** has three choices: open the frontend, start in the background (ready for the
Xbox button), or don't start.

## Removing it

Use **Settings › Apps › Installed apps › Ultra Front End › Uninstall** (or `winget uninstall ImSammyTTV.UltraFrontEnd`). It removes
the app, its shortcuts and its start-up entry, and asks whether to keep your settings.

Your ROMs and emulators are not touched: they stay in `C:\Ultra-Front-End\ROMs` and `C:\Ultra-Front-End\Emulators`.
Don't delete the whole `C:\Ultra-Front-End` folder unless you want those gone too. If you do, copy your ROMs and any
emulator saves somewhere else first.
