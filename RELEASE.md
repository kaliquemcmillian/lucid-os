**Lucid OS** — a Linux for creating, gaming and everyday life, built on Ubuntu 26.04 LTS.

### Easiest way to get it (Windows)
Run **Get Lucid OS.exe**. It downloads every part, checks it, and saves `Lucid OS.iso` to your desktop. Then flash it to a USB drive with Flash Point, Rufus or balenaEtcher.

### Doing it by hand
GitHub limits files to 2 GB, so the ISO is split into parts. Download every `Lucid-OS-amd64.iso.partNN` file, then join them:
- Windows: `copy /b Lucid-OS-amd64.iso.part00+Lucid-OS-amd64.iso.part01+Lucid-OS-amd64.iso.part02 "Lucid OS.iso"`
- Linux/macOS: `cat Lucid-OS-amd64.iso.part* > "Lucid OS.iso"`

The SHA-256 of the joined ISO is in `Lucid-OS-amd64.iso.sha256`.
