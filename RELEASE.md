**Lucid OS** — a Linux for creating, gaming and everyday life, built on Ubuntu 26.04 LTS. One build for every computer: it checks your hardware and sets itself up to fit.

### What's inside
- **Smart setup** — finds your graphics (AMD, NVIDIA, Intel, built-in or eGPU) and installs what it needs.
- **Graphics Center** — built-in AMD graphics can borrow up to 3/4 of memory for games and AI (16 GB+ machines), automatic power modes (Performance plugged in, Balanced on battery), Sharper games (AMD FSR) per Steam game, and eGPUs that work when plugged in.
- **Lucid Assistant** (Super+A) — a private AI that runs on your computer. Nothing you type leaves it.
- **Lucid Doctor** — finds problems and fixes them in one click. A restore point is made before every update and fix.
- **Windows programs** — double-click a .exe and it runs. If one won't, it opens in the built-in Windows app instead.
- **Gaming** — Steam, Lutris, GameMode, MangoHud, highest refresh rate and FreeSync set automatically.
- **Creating** — DaVinci Resolve one-click setup, Kdenlive, OBS, Blender, GIMP, Krita, Ardour.
- **Pro audio** — low-latency audio, WineASIO, yabridge for Windows plugins, Carla, qpwgraph and studio plugins.
- **Display Modes** (Super+P) — This screen only, Duplicate, Extend or Omni (one giant screen).
- **Private** — no crash reports, usage stats or ads.

### Easiest way to get it (Windows)
Run **Get-Lucid-OS.exe**. It downloads every part, checks it, and saves `Lucid OS.iso` to your desktop. Then flash it to a USB drive with Flash Point, Rufus or balenaEtcher.

### Doing it by hand
GitHub limits files to 2 GB, so the ISO is split into parts. Download every `Lucid-OS-amd64.iso.partNN` file, then join them:
- Windows: `copy /b Lucid-OS-amd64.iso.part00+Lucid-OS-amd64.iso.part01+Lucid-OS-amd64.iso.part02 "Lucid OS.iso"`
- Linux/macOS: `cat Lucid-OS-amd64.iso.part* > "Lucid OS.iso"`

The SHA-256 of the joined ISO is in `Lucid-OS-amd64.iso.sha256`.

## Your Look
- 12 styles: Command Deck (default), Dream Deck, Night Drive, Obsidian, Crimson Ops, Arctic, Overclock, Stealth, Emerald, Sage, Nebula, Lucid Mint.
- Change the color inside any style (10 presets or any custom color); each style remembers its own color; Reset brings back the original.
- 12 matching sound sets. Play the one that matches your style, any other set, your own sound files, or turn single sounds off.
- Pick it all from the Welcome screen or the Your Look app in the menu. Changes apply right away.

## Update Lucid
- One click gets the newest Lucid features and fixes; a restore point is made first.
- Lucid tells you when a new one is ready (checks after you log in, then once a day).

## Problem reports
- Lucid checks itself after startup and every 6 hours, and fixes what it safely can (a restore point is made first).
- If it can't fix something, or a program keeps crashing, you get a notice with a **Send report** button: the report opens as an email to support@kaliquemcmillianproductions.com, ready to send. Nothing is sent without you pressing Send.
- Lucid Doctor has a Send report button too, and Lucid's own apps offer a report if they ever hit an error.

## Games: the right Proton, automatically
- Every Steam game gets the Proton version players say works (from ProtonDB player reports), including the exact Proton-GE version when a game needs one. Proton-GE is downloaded for you.
- If a game won't start, Lucid switches it to the next best Proton by itself and tells you to try again; once a game runs, Lucid keeps that choice.
- Native Linux games are left alone. Pick a Proton yourself any time in Graphics Center → Games.
- Player reports: ProtonDB (protondb.com), data licensed under ODbL.

## Game Mode
- Steam full screen, made for a controller and a TV. Open it from the menu, or pick "Lucid Game Mode" at the sign-in screen for Steam alone with nothing else running.
- "Switch to Desktop" in Steam's menu brings you back to the desktop.
- Optional: start in Game Mode when the computer turns on (Graphics Center) — great for a mini PC under the TV.

**Moving from Windows or a Mac?** Get-Lucid-OS.exe has **Lucid Transfer** built in: it packs your files, Wi-Fi, wallpaper, Steam games and (if you want) a slim clone of your Windows onto a USB or external drive. On a Mac, use **Lucid-Transfer-for-Mac.zip**. After installing Lucid, plug the drive in and Lucid brings everything in.
