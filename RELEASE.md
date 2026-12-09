**Lucid OS** — a Linux for creating, gaming and everyday life, built on Ubuntu 26.04 LTS. One build for every computer: it checks your hardware and sets itself up to fit.

### What's inside
- **Smart setup** — finds your graphics (AMD, NVIDIA, Intel, built-in or eGPU) and installs what it needs.
- **eGPU Center** — eGPUs work when plugged in. Games and DaVinci Resolve use them automatically.
- **Lucid Assistant** (Super+A) — a private AI that runs on your computer. Nothing you type leaves it.
- **Lucid Doctor** — finds problems and fixes them in one click. A restore point is made before every update and fix.
- **Windows programs** — double-click a .exe and it runs. If one won't, it opens in the built-in Windows app instead.
- **Gaming** — Steam, Lutris, GameMode, MangoHud, highest refresh rate and FreeSync set automatically.
- **Creating** — DaVinci Resolve one-click setup, Kdenlive, OBS, Blender, GIMP, Krita, Ardour.
- **Pro audio** — low-latency audio, WineASIO, yabridge for Windows plugins, Carla, qpwgraph and studio plugins.
- **Display Modes** (Super+P) — This screen only, Duplicate, Extend or Omni (one giant screen).
- **Private** — no crash reports, usage stats or ads.

### Easiest way to get it (Windows)
Run **Get Lucid OS.exe**. It downloads every part, checks it, and saves `Lucid OS.iso` to your desktop. Then flash it to a USB drive with Flash Point, Rufus or balenaEtcher.

### Doing it by hand
GitHub limits files to 2 GB, so the ISO is split into parts. Download every `Lucid-OS-amd64.iso.partNN` file, then join them:
- Windows: `copy /b Lucid-OS-amd64.iso.part00+Lucid-OS-amd64.iso.part01+Lucid-OS-amd64.iso.part02 "Lucid OS.iso"`
- Linux/macOS: `cat Lucid-OS-amd64.iso.part* > "Lucid OS.iso"`

The SHA-256 of the joined ISO is in `Lucid-OS-amd64.iso.sha256`.
