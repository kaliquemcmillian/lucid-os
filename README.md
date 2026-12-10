<p align="center"><img src="branding/icon.svg" width="120" alt="Lucid OS"></p>

# Lucid OS

A Linux for creating, gaming and everyday life — by **Kalique McMillian Productions**.
Built on Ubuntu 26.04 LTS with the Cinnamon desktop.

## What's inside
- **Create:** Kdenlive, Shotcut, OBS Studio, Blender, GIMP, Krita, Inkscape, Darktable, Audacity, Ardour, HandBrake — plus **DaVinci Resolve Setup** (one click; downloads Resolve from Blackmagic and sets it up for your graphics).
- **Play:** Steam, Lutris, GameMode, MangoHud, Wine. Secure Boot works out of the box and the system is configured for Easy Anti-Cheat for Linux v2 (Fortnite). **Game Ready Check** shows whether your PC passes each anti-cheat requirement.
- **Everyday:** Firefox (official Mozilla build), LibreOffice, VLC, Timeshift backups.
- **Windows:** the **Windows** app runs a full Windows 11 desktop, or puts Windows programs in the Lucid menu as their own windows (needs Windows 11 Pro for app windows).
- **AMD ready:** AMD's ROCm compute driver is built in, so DaVinci Resolve can see Radeon cards. **GPU Check** shows what your graphics support.
- **Private:** crash reporting, usage statistics and Ubuntu's news/ads are removed.

## Get it
Download **Get-Lucid-OS.exe** (Windows) or the ISO parts from [Releases](../../releases/latest), then flash the ISO to a USB drive (8 GB+) with Flash Point, Rufus or balenaEtcher.

## Build it yourself
```
sudo ./build.sh          # full build on Ubuntu 24.04+ (needs ~40 GB free)
```
GitHub Actions builds and publishes each release: **Actions → Build Lucid OS → Run workflow**.

## Good to know
- Anti-cheat games run on Linux only when the publisher allows it. Call of Duty (Ricochet), Valorant and a few others block Linux entirely; keep Windows installed alongside for those.
- DaVinci Resolve is Blackmagic's software and is downloaded from Blackmagic, never redistributed here.
- Lucid OS is an independent project, not affiliated with or endorsed by Canonical. Ubuntu is a trademark of Canonical Ltd. Source for every open-source package is available from the Ubuntu archive.

## Credits
- Game compatibility data: [ProtonDB](https://www.protondb.com) player reports (via bdefore/protondb-data), licensed under the Open Database License (ODbL). Lucid's Proton table (`overlay/usr/share/lucid/games/proton.json.gz`) is derived from it and shared under the same license.
