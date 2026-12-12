# Windows full-screen mode home app (experimental)

Some Windows 11 PCs have a full-screen gaming mode (called Xbox mode or full screen experience) with a **Choose home app** setting: the app chosen there opens when the mode starts. **Settings › General › Windows full-screen mode home app** (under *Experimental*) can make Ultra Front End one of the choices.

**Read this first.**

- It's experimental, and **not supported by Microsoft**. Microsoft doesn't document a way for apps like this one to become a home app (PC makers set up which apps are offered). This works through a part of Windows that isn't documented for this, so a Windows update can stop it working at any time.
- It only works on PCs where Windows offers the full-screen gaming mode **with a "Choose home app" setting** (Windows 11 24H2, build 26100, or newer, and only on some PCs and in some markets).
- It needs **Developer Mode**, a Windows security setting. With Developer Mode on, any app package can be installed on the PC without the Microsoft Store's checks. Windows needs it on to add the home app, and, because the home app's permission file isn't signed by Microsoft, Windows may stop opening the home app if Developer Mode is turned off again. Only turn it on if you accept that.
- Ultra Front End never turns Developer Mode on, never asks for administrator rights, and never installs a certificate. It adds a small app package for your own Windows account, and only when you press **Add**.

## What it adds

A small app package called Ultra Front End, registered for your Windows account from a folder in Ultra Front End's data folder (`windows-home-app`). The only program in it starts the installed Ultra Front End and closes. Ultra Front End notes where it is installed under `HKEY_CURRENT_USER\Software\Ultra Front End\Home app`, which is how that program finds it. Windows may also list it in the Start menu; opening it there just opens Ultra Front End.

## Try it

1. In Ultra Front End, open **Settings › General › Windows full-screen mode home app**. The checklist reads your PC without changing anything: your Windows build, whether Developer Mode is on, whether Windows keeps a home app choice for your account, and whether the home app is added.
2. If Developer Mode is off and you accept what it allows, choose **Open Windows developer settings** and turn on **Developer Mode** yourself. Back in Ultra Front End, choose **Check again**.
3. Choose **Add Ultra Front End as a home app**, and press the button again to confirm.
4. Choose **Open full-screen settings** and pick **Ultra Front End** under **Choose home app**.

If Windows says no, its own message shows on the page. Nothing is tried again by itself.

## Remove it

- In **Settings › General › Windows full-screen mode home app**, choose **Remove the home app** and press the button again. The package is removed from Windows and its files and the note in the registry are deleted. Do this from Ultra Front End opened from the Start menu or desktop, not from inside the full-screen mode.
- Uninstalling Ultra Front End (Settings › Apps) removes it too.
- Developer Mode stays as you set it. If you turned it on only for this, turn it off in Windows' settings (**System › For developers**) after removing the home app.
- In Windows' full-screen settings, choose another home app (such as Xbox) if Ultra Front End was chosen.

## If Windows stops offering it

A Windows update may take Ultra Front End out of **Choose home app**, or stop it opening. Then:

1. Remove the home app (above) and add it again: the checklist shows whether your PC still qualifies.
2. If it still doesn't show up, this way no longer works on your PC. Remove the home app, choose another home app in Windows' settings, and turn off Developer Mode if you turned it on for this. Ultra Front End itself keeps working as before: open it from the Start menu, the desktop, or with **Start with Windows**.
