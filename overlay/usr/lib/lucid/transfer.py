"""Lucid Transfer — brings your stuff from Windows into Lucid.

Two places it can read from:
  * a Lucid Transfer pack (made by Get Lucid OS.exe on Windows) on a USB or external drive
  * a Windows drive still in this computer (read-only: nothing on it is changed)

Everything is copied, never moved. Files that already exist are skipped, and a different file with
the same name is kept beside yours as "name (from Windows).ext" — nothing gets overwritten.
"""
import glob, hashlib, json, os, re, shutil, stat, subprocess, tarfile, time, uuid

import linuxmove as lm

PACK = "Lucid Transfer"
STATE = os.path.expanduser("~/.local/share/lucid/transfer.json")
FOLDERS = ["Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"]
XDG = {"Desktop": "DESKTOP", "Documents": "DOCUMENTS", "Downloads": "DOWNLOAD", "Pictures": "PICTURES",
       "Music": "MUSIC", "Videos": "VIDEOS"}

# ------------------------------------------------------------------ Windows program -> Lucid
# kind: builtin (already in Lucid) | flatpak (one-click install) | web (use it in the browser)
#       windows (run the Windows version: get its installer, double-click it) | winbox (needs real Windows)
#       onetap (a Lucid one-tap install from /usr/share/lucid/apps.json: target is its id)
#       none (not needed on Lucid)
APPS = [
    (r"^google chrome", "flatpak", "com.google.Chrome", "Sign in to get your bookmarks and passwords back."),
    (r"^microsoft edge", "flatpak", "com.microsoft.Edge", "Sign in to get your favorites and passwords back."),
    (r"^mozilla firefox", "flatpak", "org.mozilla.firefox", "Sign in to get your bookmarks and passwords back."),
    (r"^brave", "flatpak", "com.brave.Browser", "Turn on Brave Sync to get your stuff back."),
    (r"^opera", "flatpak", "com.opera.Opera", "Sign in to get your stuff back."),
    (r"^vivaldi", "flatpak", "com.vivaldi.Vivaldi", "Sign in to get your stuff back."),
    (r"^discord", "flatpak", "com.discordapp.Discord", ""),
    (r"^spotify", "flatpak", "com.spotify.Client", ""),
    (r"^zoom", "flatpak", "us.zoom.Zoom", ""),
    (r"^slack", "flatpak", "com.slack.Slack", ""),
    (r"^telegram", "flatpak", "org.telegram.desktop", ""),
    (r"^signal", "flatpak", "org.signal.Signal", ""),
    (r"^whatsapp", "flatpak", "com.rtosta.zapzap", "Uses WhatsApp Web."),
    (r"^(microsoft )?visual studio code", "flatpak", "com.visualstudio.code", ""),
    (r"^obsidian", "flatpak", "md.obsidian.Obsidian", ""),
    (r"^dropbox", "flatpak", "com.dropbox.Client", ""),
    (r"^thunderbird", "flatpak", "org.mozilla.Thunderbird", ""),
    (r"^epic games launcher", "flatpak", "com.heroicgameslauncher.hgl", "Heroic runs your Epic, GOG and Amazon games."),
    (r"^(gog galaxy|amazon games)", "flatpak", "com.heroicgameslauncher.hgl", "Heroic runs your Epic, GOG and Amazon games."),
    (r"^(ea app|origin|ubisoft connect|uplay|battle\.net|rockstar games launcher)", "builtin", "Lutris", "Lutris installs this launcher and your games."),
    (r"^steam$", "builtin", "Steam", "Already in Lucid. Your games can come with you too."),
    (r"^minecraft", "flatpak", "org.prismlauncher.PrismLauncher", "Sign in with your Microsoft account."),
    (r"^roblox", "flatpak", "org.vinegarhq.Sober", ""),
    (r"^plex", "flatpak", "tv.plex.PlexDesktop", ""),
    (r"^kodi", "flatpak", "tv.kodi.Kodi", ""),
    (r"^(vlc|videolan)", "builtin", "VLC", ""),
    (r"^obs studio", "onetap", "obs", "Bring your OBS scenes over from its settings."),
    (r"^streamlabs", "onetap", "obs", "Streamlabs is built on OBS."),
    (r"^(elgato )?stream deck", "flatpak", "com.core447.StreamController", "Works with your Stream Deck."),
    (r"^audacity", "onetap", "audacity", ""),
    (r"^(gimp|gnu image)", "onetap", "photocraft", "PhotoCraft does what GIMP does."),
    (r"^inkscape", "onetap", "vectorcraft", "VectorCraft does what Inkscape does."),
    (r"^krita", "onetap", "krita", ""),
    (r"^blender", "onetap", "blender", ""),
    (r"^handbrake", "onetap", "handbrake", ""),
    (r"^kdenlive", "onetap", "filmcraft", "FilmCraft does what Kdenlive does."),
    (r"^shotcut", "onetap", "shotcut", ""),
    (r"^davinci resolve", "builtin", "DaVinci Resolve setup", "Lucid sets up the Linux version of Resolve."),
    (r"^reaper", "flatpak", "fm.reaper.Reaper", "Your licence works on Linux too."),
    (r"^bitwig", "flatpak", "com.bitwig.BitwigStudio", "Your licence works on Linux too."),
    (r"^(microsoft office|microsoft 365|office 16|microsoft word|microsoft excel|microsoft powerpoint)", "builtin", "LibreOffice",
     "LibreOffice opens your Office files. Or use Office in the browser at office.com."),
    (r"^(microsoft teams|teams)", "web", "https://teams.microsoft.com", "Use Teams in the browser."),
    (r"^(onedrive|microsoft onedrive)", "web", "https://onedrive.live.com", "Use OneDrive in the browser."),
    (r"^google drive", "web", "https://drive.google.com", "Use Google Drive in the browser."),
    (r"^(icloud)", "web", "https://www.icloud.com", "Use iCloud in the browser."),
    (r"^notion", "web", "https://www.notion.so", "Use Notion in the browser."),
    (r"^figma", "web", "https://www.figma.com", "Use Figma in the browser."),
    (r"^canva", "web", "https://www.canva.com", "Use Canva in the browser."),
    (r"^(adobe (photoshop|premiere|after effects|illustrator|indesign|lightroom|audition|animate|media encoder|acrobat(?! reader))|adobe creative cloud)",
     "winbox", "", "Adobe apps need real Windows. They run in Lucid's Windows, in their own window."),
    (r"^adobe acrobat reader", "builtin", "Document Viewer", "Lucid opens PDFs on its own."),
    (r"^(fl studio|image-line)", "windows", "https://www.image-line.com/fl-studio-download/", "Runs with Lucid's Windows program runner."),
    (r"^ableton", "windows", "https://www.ableton.com/en/account/", "Runs with Lucid's Windows program runner."),
    (r"^(notepad\+\+)", "windows", "https://notepad-plus-plus.org/downloads/", "Runs with Lucid's Windows program runner."),
    (r"^(7-zip|winrar|winzip)", "none", "", "Lucid opens zip, rar and 7z files on its own."),
    (r"^(logitech g hub|lghub)", "flatpak", "org.freedesktop.Piper", "Piper sets up Logitech mice."),
    (r"^(razer synapse)", "none", "", "Razer gear works on its own; lighting is in OpenRGB."),
    (r"^(corsair icue|icue|signalrgb|armoury crate)", "flatpak", "org.openrgb.OpenRGB", "OpenRGB controls your lighting."),
    (r"^(msi afterburner|rivatuner)", "builtin", "MangoHud and GOverlay", "Lucid shows FPS and stats in games on its own."),
    (r"^(nvidia|amd software|radeon software|intel.*(driver|graphics))", "none", "", "Lucid sets up your graphics on its own."),
    (r"^(malwarebytes|norton|mcafee|avast|avg|kaspersky|bitdefender|windows defender)", "none", "",
     "Not needed: Lucid has its own firewall and Windows viruses can't run on it."),
    (r"^(ccleaner|iobit|advanced systemcare)", "none", "", "Not needed on Lucid."),
    (r"^(itunes|apple music)", "web", "https://music.apple.com", "Use Apple Music in the browser."),
    (r"^(unity hub|unity )", "flatpak", "com.unity.UnityHub", ""),
    (r"^godot", "flatpak", "org.godotengine.Godot", ""),
    (r"^(git$|git version|github desktop)", "flatpak", "io.github.shiftey.Desktop", ""),
    (r"^(python \d|node\.js)", "none", "", "Already in Lucid."),
    # Mac apps
    (r"^safari$", "none", "", "Safari doesn't run on Linux. Export its passwords (Safari › File › Export › Passwords) and import them in Chrome or Firefox."),
    (r"^(final cut pro|logic pro|motion|compressor|mainstage)$", "macbox", "", "Runs in Lucid's Mac box (Intel Macs). On Lucid, DaVinci Resolve and Ardour are built in."),
    (r"^(garageband|imovie|photos|music|tv|podcasts|books|preview|textedit|quicktime player)$", "macbox", "",
     "Apple's own app. Runs in Lucid's Mac box on Intel Macs; Lucid has its own apps for this too."),
    (r"^(pages|numbers|keynote)$", "web", "https://www.icloud.com/iwork", "Use it at iCloud.com, or open the files in LibreOffice."),
    (r"^(messages|facetime|mail|calendar|contacts|reminders|notes|maps|app store|system settings|system preferences|"
     r"utilities|siri|launchpad|mission control|time machine|automator|shortcuts|freeform|home|stocks|weather|clock|"
     r"news|font book|image capture|chess|stickies|photo booth|dictionary|calculator|voice memos|find my|iphone mirroring|passwords)$",
     "none", "", "Part of macOS. Lucid has its own, or use it in the Mac box."),
    (r"^(flash point|candy paint|gold grille|mouth peace|copy cat|ibinotpins|read-allowed|the launchbox|semulation|foh)",
     "windows", "", "Runs with Lucid's Windows program runner: double-click its installer."),
]


def match_app(name):
    n = name.strip().lower()
    for rx, kind, target, note in APPS:
        if re.search(rx, n):
            return {"kind": kind, "target": target, "note": note}
    return {"kind": "windows", "target": "", "note": "Try the Windows version: download its installer and double-click it. "
            "Lucid keeps trying fixes until it runs."}


def flatpak_installed():
    out = set()
    try:
        r = subprocess.run(["flatpak", "list", "--app", "--columns=application"], capture_output=True, text=True, timeout=30)
        out = set(r.stdout.split())
    except Exception:
        pass
    return out


def flatpak_install(app_id, log=None):
    subprocess.run(["flatpak", "remote-add", "--user", "--if-not-exists", "flathub",
                    "https://dl.flathub.org/repo/flathub.flatpakrepo"], capture_output=True, timeout=120)
    r = subprocess.run(["flatpak", "install", "--user", "-y", "--noninteractive", "flathub", app_id],
                       capture_output=True, text=True, timeout=3600)
    return r.returncode == 0


# ------------------------------------------------------------------ finding sources

def mounts():
    out = []
    try:
        for l in open("/proc/self/mounts"):
            p = l.split()
            mp = p[1].replace("\\040", " ")
            if mp.startswith(("/media/", "/run/media/", "/mnt/")):
                out.append((p[0], mp, p[2]))
    except OSError:
        pass
    return out


def find_packs():
    packs = []
    for dev, mp, fs in mounts():
        man = os.path.join(mp, PACK, "transfer.json")
        if os.path.isfile(man):
            try:
                m = json.load(open(man, encoding="utf-8-sig"))
            except Exception:
                continue
            packs.append({"type": "pack", "root": os.path.join(mp, PACK), "drive": os.path.basename(mp), "man": m,
                          "id": "pack:" + hashlib.sha1((m.get("made", "") + m.get("computer", "")).encode()).hexdigest()[:12]})
    return packs


def windows_partitions():
    """NTFS partitions that aren't mounted yet (they might hold Windows)."""
    try:
        r = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,FSTYPE,LABEL,MOUNTPOINT,SIZE,TYPE,RM"],
                           capture_output=True, text=True, timeout=20)
        tree = json.loads(r.stdout).get("blockdevices", [])
    except Exception:
        return []
    out = []

    def walk(nodes):
        for n in nodes:
            if n.get("fstype") == "ntfs" and not n.get("mountpoint") and int(n.get("size") or 0) > 20e9:
                out.append({"path": n["path"], "label": n.get("label") or "", "size": int(n["size"])})
            walk(n.get("children") or [])
    walk(tree)
    return out


def mount_ro(dev):
    r = subprocess.run(["udisksctl", "mount", "-b", dev, "-o", "ro", "--no-user-interaction"],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        r = subprocess.run(["udisksctl", "mount", "-b", dev, "-o", "ro"], capture_output=True, text=True, timeout=120)
    m = re.search(r" at (/\S.*?)\.?$", r.stdout.strip())
    return m.group(1) if m else None


def find_windows():
    """Windows drives that are mounted: one source per Windows user with files."""
    found = []
    for dev, mp, fs in mounts():
        if not os.path.isdir(os.path.join(mp, "Windows", "System32")):
            continue
        for u in sorted(glob.glob(os.path.join(mp, "Users", "*"))):
            name = os.path.basename(u)
            if name.lower() in ("public", "default", "default user", "all users", "defaultapppool") or not os.path.isdir(u):
                continue
            if not any(os.path.isdir(os.path.join(u, f)) for f in FOLDERS):
                continue
            found.append({"type": "windows", "root": mp, "user": name, "home": u, "drive": os.path.basename(mp),
                          "man": windows_manifest(mp, u), "id": "win:" + hashlib.sha1(u.encode()).hexdigest()[:12]})
    return found


def windows_manifest(mp, home):
    """What a Windows drive holds, in the same shape as a pack."""
    folders = {}
    for f in FOLDERS:
        p = os.path.join(home, f)
        od = os.path.join(home, "OneDrive", f)
        if os.path.isdir(od) and dir_nonempty(od):
            folders[f] = od          # OneDrive-backed folder
        elif os.path.isdir(p):
            folders[f] = p
    wall = os.path.join(home, "AppData", "Roaming", "Microsoft", "Windows", "Themes", "TranscodedWallpaper")
    apps = set()
    for pf in ("Program Files", "Program Files (x86)"):
        for d in glob.glob(os.path.join(mp, pf, "*")):
            apps.add(os.path.basename(d))
    for sm in (os.path.join(mp, "ProgramData", "Microsoft", "Windows", "Start Menu", "Programs"),
               os.path.join(home, "AppData", "Roaming", "Microsoft", "Windows", "Start Menu", "Programs")):
        for l in glob.glob(os.path.join(sm, "**", "*.lnk"), recursive=True):
            apps.add(os.path.basename(l)[:-4])
    junk = re.compile(r"(?i)^(common files|windows|microsoft\.net|internet explorer|windowsapps|modifiablewindowsapps|"
                      r"reference assemblies|msbuild|uninstall|readme|desktop\.ini|windows (media player|nt|mail|photo|portable|defender|kits|sidebar|security)|"
                      r"microsoft (update health|visual c\+\+|edge update|edgewebview)|dotnet|package cache|installshield|"
                      r"administrative tools|accessibility|accessories|maintenance|startup|system tools|windows powershell)")
    names = sorted({a for a in apps if not junk.search(a)}, key=str.lower)
    games = []
    for steam in (os.path.join(mp, "Program Files (x86)", "Steam"), os.path.join(mp, "Program Files", "Steam")):
        for lib in steam_libraries(os.path.join(steam, "steamapps"), mp):
            games += read_games(lib)
    return {"version": 1, "computer": os.path.basename(mp), "user": os.path.basename(home), "folders": folders,
            "wallpaper": wall if os.path.isfile(wall) else "", "apps": [{"name": n} for n in names],
            "browsers": [], "games": games, "windows_drive": True}


def dir_nonempty(p):
    try:
        return any(True for _ in os.scandir(p))
    except OSError:
        return False


def steam_libraries(steamapps, mp=None):
    libs = []
    if os.path.isdir(steamapps):
        libs.append(steamapps)
    try:
        txt = open(os.path.join(steamapps, "libraryfolders.vdf"), encoding="utf-8", errors="ignore").read()
        for path in re.findall(r'"path"\s+"([^"]+)"', txt):
            path = path.replace("\\\\", "\\")
            if mp and re.match(r"^[A-Za-z]:", path):
                # Same drive letter as Windows itself: it's on this drive.
                rest = path[2:].lstrip("\\").replace("\\", "/")
                cand = os.path.join(mp, rest, "steamapps")
                if os.path.isdir(cand) and os.path.realpath(cand) != os.path.realpath(steamapps):
                    libs.append(cand)
    except OSError:
        pass
    return libs


def read_games(lib):
    games = []
    for f in glob.glob(os.path.join(lib, "appmanifest_*.acf")):
        try:
            txt = open(f, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        kv = {}
        for k, v in re.findall(r'"(\w+)"\s+"([^"]*)"', txt):
            kv.setdefault(k, v)
        if not kv.get("appid") or not kv.get("installdir") or kv["appid"] == "228980":
            continue
        if not os.path.isdir(os.path.join(lib, "common", kv["installdir"])):
            continue
        games.append({"appid": kv["appid"], "name": kv.get("name", kv["installdir"]), "dir": kv["installdir"],
                      "size": int(kv.get("SizeOnDisk") or 0), "lib": lib})
    return sorted(games, key=lambda g: g["name"].lower())


LINUX_FS = ("ext4", "ext3", "btrfs", "xfs", "f2fs", "jfs")


def linux_partitions():
    """Linux partitions that aren't mounted yet (an old Mint, Ubuntu, Fedora... or its separate home partition)."""
    try:
        r = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,FSTYPE,LABEL,MOUNTPOINT,MOUNTPOINTS,SIZE,TYPE,RM"],
                           capture_output=True, text=True, timeout=20)
        tree = json.loads(r.stdout).get("blockdevices", [])
    except Exception:
        return []
    out = []

    def walk(nodes):
        for n in nodes:
            mps = [m for m in (n.get("mountpoints") or [n.get("mountpoint")]) if m]
            if n.get("fstype") in LINUX_FS and not mps and int(n.get("size") or 0) > 8e9:
                out.append({"path": n["path"], "label": n.get("label") or "", "size": int(n["size"]), "fs": n["fstype"]})
            walk(n.get("children") or [])
    walk(tree)
    return out


def find_linux():
    """Old Linux systems on mounted drives: one source per person with a home folder."""
    found = []
    for dev, mp, fs in mounts():
        if fs not in LINUX_FS or os.path.isfile(os.path.join(mp, PACK, "transfer.json")):
            continue
        for h in lm.homes(mp):
            try:
                man = lm.manifest(h, mp)
            except Exception:
                continue
            if not man["folders"] and not man["settings"]:
                continue
            man["computer"] = man["distro"]
            found.append({"type": "linux", "root": mp, "user": os.path.basename(h), "home": h, "drive": os.path.basename(mp),
                          "man": man, "id": "linux:" + hashlib.sha1(h.encode()).hexdigest()[:12]})
    return found


def sources():
    return find_packs() + find_windows() + find_linux()


def from_name(src):
    """'Windows', 'Mac' or 'Linux': used to name copies that would clash."""
    if src["type"] == "linux":
        return "Linux"
    return src["man"].get("from") or ("Windows" if src["type"] in ("windows", "pack") else "old computer")


# ------------------------------------------------------------------ resolving a source's paths

def folder_path(src, fid):
    p = src["man"].get("folders", {}).get(fid)
    if not p:
        return None
    if src["type"] == "pack":
        return os.path.join(src["root"], p)
    return p


def extra_path(src, name):
    p = src["man"].get("extra", {}).get(name)
    if not p:
        return None
    return os.path.join(src["root"], p) if src["type"] == "pack" else p


def home_path(src, rel):
    """Where an app-settings item lives on the source."""
    if src["type"] == "pack":
        return os.path.join(src["root"], "home", rel)
    return os.path.join(src["home"], rel)


def game_paths(src, g):
    """(game folder, manifest file) for one game."""
    if src["type"] == "pack":
        base = os.path.join(src["root"], "steam")
        return os.path.join(base, "common", g["dir"]), os.path.join(base, "appmanifest_%s.acf" % g["appid"])
    return os.path.join(g["lib"], "common", g["dir"]), os.path.join(g["lib"], "appmanifest_%s.acf" % g["appid"])


def wallpaper_path(src):
    w = src["man"].get("wallpaper")
    if not w:
        return None
    return os.path.join(src["root"], w) if src["type"] == "pack" else w


def tree_size(p):
    total = n = 0
    for root, dirs, files in os.walk(p):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
        for f in files:
            fp = os.path.join(root, f)
            try:
                if not os.path.islink(fp):
                    total += os.path.getsize(fp)
                    n += 1
            except OSError:
                pass
    return total, n


# ------------------------------------------------------------------ copying (never overwrites)

def user_dir(fid):
    try:
        r = subprocess.run(["xdg-user-dir", XDG[fid]], capture_output=True, text=True, timeout=5)
        p = r.stdout.strip()
        if p and p != os.path.expanduser("~"):
            return p
    except Exception:
        pass
    return os.path.expanduser("~/" + fid)


SKIP_FILES = re.compile(r"(?i)^(desktop\.ini|thumbs\.db|\$recycle\.bin|.*\.lucidpart|ntuser\..*)$")


def copy_tree(src, dst, progress, cancel, skipped, mode="both", tag="Windows", keep_mode=False, skip_dirs=()):
    """Copy src into dst. Nothing is ever lost:
    both     same file already there: skipped; different file, same name: kept beside it as "name (from X)"
    replace  for app settings: the old app's file wins, and Lucid's file is kept as "name.lucid-before"
    missing  only files that aren't there yet (Steam's own files)"""
    if os.path.isfile(src):
        return copy_file_into(src, dst, progress, cancel, skipped, mode, tag, keep_mode)
    buf = bytearray(4 << 20)
    for root, dirs, files in os.walk(src):
        if cancel():
            return False
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d)) and not SKIP_FILES.match(d) and d not in skip_dirs]
        rel = os.path.relpath(root, src)
        out_dir = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(out_dir, exist_ok=True)
        for f in files:
            if cancel():
                return False
            sp = os.path.join(root, f)
            if os.path.islink(sp) or SKIP_FILES.match(f):
                continue
            try:
                st = os.stat(sp)
            except OSError:
                skipped.append(sp)
                continue
            out = os.path.join(out_dir, f)
            if os.path.lexists(out):
                if mode == "missing" or (os.path.isfile(out) and os.path.getsize(out) == st.st_size
                                         and (mode == "both" or same_file(sp, out, st))):
                    progress(st.st_size, None)
                    continue
                if mode == "replace":
                    before = out + ".lucid-before"
                    if not os.path.lexists(before):
                        try:
                            os.replace(out, before)
                        except OSError:
                            skipped.append(sp)
                            continue
                else:
                    stem, ext = os.path.splitext(f)
                    out = os.path.join(out_dir, "%s (from %s)%s" % (stem, tag, ext))
                    if os.path.exists(out) and os.path.getsize(out) == st.st_size:
                        progress(st.st_size, None)
                        continue
            progress(0, os.path.join(rel, f) if rel != "." else f)
            tmp = out + ".lucidpart"
            try:
                with open(sp, "rb") as i, open(tmp, "wb") as o:
                    while True:
                        if cancel():
                            raise InterruptedError
                        n = i.readinto(buf)
                        if not n:
                            break
                        o.write(memoryview(buf)[:n])
                        progress(n, None)
                if keep_mode:
                    os.chmod(tmp, stat.S_IMODE(st.st_mode))
                os.replace(tmp, out)
                os.utime(out, (st.st_atime, st.st_mtime))
            except InterruptedError:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                return False
            except OSError:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                skipped.append(sp)
    return True


def same_file(a, b, st):
    """Same size and same time: treat as the same file (don't read both for a hash)."""
    try:
        return int(os.stat(b).st_mtime) == int(st.st_mtime)
    except OSError:
        return False


def copy_file_into(sp, out, progress, cancel, skipped, mode, tag, keep_mode):
    d = os.path.dirname(out)
    os.makedirs(d, exist_ok=True)
    tmpdir = out + ".lucid-one"
    os.makedirs(tmpdir, exist_ok=True)
    try:
        shutil.copy2(sp, os.path.join(tmpdir, os.path.basename(out)))
        return copy_tree(tmpdir, d, progress, cancel, skipped, mode, tag, keep_mode)
    except OSError:
        skipped.append(sp)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ------------------------------------------------------------------ from Linux: app settings, keys, apps

# Where an old app's data goes on Lucid when the app came in a different way there (snap / Flatpak Firefox -> Lucid's Firefox).
REMAP = {"snap/firefox/common/.mozilla": ".mozilla", ".var/app/org.mozilla.firefox/.mozilla": ".mozilla",
         "snap/chromium/common/chromium": ".config/chromium"}


def bring_settings(src, items, progress, cancel, skipped):
    """App settings, browsers and Flatpak app data. The old app's settings win; Lucid's own copy is kept beside them."""
    done = []
    for rel in items:
        if cancel():
            break
        sp = home_path(src, rel)
        if not os.path.lexists(sp):
            continue
        dst = os.path.join(os.path.expanduser("~"), REMAP.get(rel, rel))
        # Straight from the old drive the file permissions are real; a USB drive's aren't, so the pack lists which files run.
        if copy_tree(sp, dst, progress, cancel, skipped, mode="replace", tag=from_name(src),
                     keep_mode=src["type"] == "linux", skip_dirs=lm.CACHE_DIRS):
            done.append(rel)
    if src["type"] == "pack":
        for e in src["man"].get("exec") or []:
            if e.startswith("/") or ".." in e.split("/"):
                continue
            for old, new in REMAP.items():
                if e == old or e.startswith(old + "/"):
                    e = new + e[len(old):]
            p = os.path.join(os.path.expanduser("~"), e)
            if os.path.isfile(p) and not os.path.islink(p):
                os.chmod(p, os.stat(p).st_mode | 0o111)
    return done


def steam_userdata(src):
    """Steam's per-account folder (local saves, screenshots, controller layouts) on the old Linux."""
    if src["type"] == "pack":
        p = os.path.join(src["root"], "steam", "userdata")
        return p if os.path.isdir(p) else None
    if src["type"] != "linux":
        return None
    for base in (".local/share/Steam", ".steam/steam", ".steam/debian-installation", ".var/app/com.valvesoftware.Steam/.local/share/Steam"):
        p = os.path.join(src["home"], base, "userdata")
        if os.path.isdir(p):
            return p
    return None


def bring_steam_userdata(src, progress, cancel, skipped):
    p = steam_userdata(src)
    if not p:
        return False
    return copy_tree(p, os.path.join(steam_root(), "userdata"), progress, cancel, skipped, mode="missing", keep_mode=True)


def settings_size(src, items):
    return lm.size_of([home_path(src, r) for r in items])


def bring_keys(src, code, progress, cancel, skipped):
    """SSH keys, GPG keys and saved passwords (login keyrings). Private: only you can read them afterwards."""
    home = os.path.expanduser("~")
    if src["type"] == "pack":
        blob = open(os.path.join(src["root"], src["man"]["keys_file"]), "rb").read()
        try:
            data = lm.unseal(blob, code, b"LUCIDKEYS1")
        except Exception:
            raise WrongCode()
        import io
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            members = []
            for m in t.getmembers():
                n = m.name
                if n.startswith("/") or ".." in n.split("/") or not (m.isfile() or m.isdir()) \
                        or not any(n == k or n.startswith(k + "/") for k in lm.KEYS):
                    continue
                out = os.path.join(home, n)
                if m.isfile() and os.path.exists(out):
                    m.name = n + " (from %s)" % from_name(src)
                members.append(m)
            t.extractall(home, members=members, filter="data")
        items = list(lm.KEYS)
    else:
        items = src["man"].get("keys") or []
        for rel in items:
            copy_tree(os.path.join(src["home"], rel), os.path.join(home, rel), progress, cancel, skipped,
                      mode="both", tag=from_name(src), keep_mode=True)
    for rel in (".ssh", ".gnupg", ".local/share/keyrings", ".pki"):
        p = os.path.join(home, rel)
        if os.path.isdir(p):
            for r, ds, fs in os.walk(p):
                os.chmod(r, 0o700)
                for f in fs:
                    fp = os.path.join(r, f)
                    if not os.path.islink(fp):
                        os.chmod(fp, 0o600 if not f.endswith(".pub") else 0o644)
    return True


def linux_wifi(src, code=None):
    """Saved Wi-Fi from the old Linux: from the pack (locked with a code) or straight off the old drive (asks for your password)."""
    if src["type"] == "pack":
        return open_wifi(src, code)
    r = subprocess.run(["pkexec", "/usr/local/sbin/lucid-transfer-admin", "wifi", src["root"]], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise PermissionError(r.stderr.strip() or "not allowed")
    return json.loads(r.stdout or "[]")


def missing_packages(names):
    """The old system's apps that Lucid doesn't have yet but can get (from Lucid's own app sources)."""
    names = [n for n in names if re.match(r"^[a-z0-9][a-z0-9+.-]+$", n)]
    if not names:
        return [], []
    have = set()
    r = subprocess.run(["dpkg-query", "-W", "-f", "${Package} ${db:Status-Abbrev}\n"] + names, capture_output=True, text=True)
    for l in r.stdout.splitlines():
        p = l.split()
        if len(p) >= 2 and p[1].startswith("ii"):
            have.add(p[0])
    want = [n for n in names if n not in have]
    can, cant = [], []
    if want:
        r = subprocess.run(["apt-cache", "policy"] + want, capture_output=True, text=True)
        cand = dict(re.findall(r"^(\S+):\n\s+Installed: .*\n\s+Candidate: (\S+)", r.stdout, re.M))
        for n in want:
            (can if cand.get(n, "(none)") != "(none)" else cant).append(n)
    return can, cant


def install_packages(names):
    r = subprocess.run(["pkexec", "/usr/local/sbin/lucid-transfer-admin", "install"] + names, capture_output=True, text=True, timeout=3600)
    return r.returncode == 0


# ------------------------------------------------------------------ Wi-Fi

class WrongCode(Exception):
    pass


def open_wifi(src, code):
    """Unlock the pack's Wi-Fi list with the code shown on Windows."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    blob = open(os.path.join(src["root"], src["man"]["wifi"]), "rb").read()
    magic = b"LUCIDWIFI1"
    if not blob.startswith(magic):
        raise WrongCode()
    salt, nonce, ct = blob[10:26], blob[26:38], blob[38:]
    clean = re.sub(r"[^A-Z0-9]", "", code.upper())
    key = hashlib.pbkdf2_hmac("sha256", clean.encode(), salt, 300000, 32)
    try:
        return json.loads(AESGCM(key).decrypt(nonce, ct, magic))
    except Exception:
        raise WrongCode()


def known_ssids():
    out = set()
    try:
        r = subprocess.run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], capture_output=True, text=True, timeout=15)
        for l in r.stdout.splitlines():
            if l.endswith(":802-11-wireless"):
                out.add(l.rsplit(":", 1)[0].replace("\\:", ":"))
    except Exception:
        pass
    return out


def add_wifi(nets):
    """Saves the networks in NetworkManager over D-Bus, so passwords never show up in a command line."""
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    have = known_ssids()
    added = skipped = 0
    for n in nets:
        ssid, key, auth = n.get("ssid", ""), n.get("key", ""), (n.get("auth") or "").upper()
        if not ssid or ssid in have:
            skipped += 1
            continue
        sec = None
        if auth in ("WPA2PSK", "WPAPSK") and key:
            sec = {"key-mgmt": GLib.Variant("s", "wpa-psk"), "psk": GLib.Variant("s", key)}
        elif auth.startswith("WPA3SAE") or auth == "WPA3":
            sec = {"key-mgmt": GLib.Variant("s", "sae"), "psk": GLib.Variant("s", key)}
        elif auth in ("OPEN", ""):
            sec = None
        else:
            skipped += 1      # work/school (enterprise) Wi-Fi: sign in once by hand
            continue
        conn = {
            "connection": {"id": GLib.Variant("s", ssid), "type": GLib.Variant("s", "802-11-wireless"),
                           "uuid": GLib.Variant("s", str(uuid.uuid4()))},
            "802-11-wireless": {"ssid": GLib.Variant("ay", ssid.encode()), "mode": GLib.Variant("s", "infrastructure")},
            "ipv4": {"method": GLib.Variant("s", "auto")},
            "ipv6": {"method": GLib.Variant("s", "auto")},
        }
        if sec:
            conn["802-11-wireless-security"] = sec
        try:
            bus.call_sync("org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager/Settings",
                          "org.freedesktop.NetworkManager.Settings", "AddConnection",
                          GLib.Variant("(a{sa{sv}})", (conn,)), None, Gio.DBusCallFlags.NONE, 30000, None)
            added += 1
        except Exception:
            skipped += 1
    return added, skipped


# ------------------------------------------------------------------ wallpaper and Steam

def bring_wallpaper(src, use_it):
    p = wallpaper_path(src)
    if not p or not os.path.isfile(p):
        return None
    d = os.path.join(user_dir("Pictures"), "Wallpapers")
    os.makedirs(d, exist_ok=True)
    ext = os.path.splitext(p)[1].lower() if src["type"] == "linux" or src["man"].get("from") == "Linux" else ".jpg"
    out = os.path.join(d, "%s wallpaper%s" % (from_name(src), ext or ".jpg"))
    shutil.copyfile(p, out)
    if use_it:
        subprocess.run(["gsettings", "set", "org.cinnamon.desktop.background", "picture-uri", "file://" + out], timeout=10)
    return out


def steam_root():
    for p in ("~/.local/share/Steam", "~/.steam/debian-installation", "~/.steam/steam"):
        p = os.path.expanduser(p)
        if os.path.isdir(os.path.join(p, "steamapps")) or os.path.isdir(p):
            return os.path.realpath(p)
    return os.path.expanduser("~/.local/share/Steam")


def steam_running():
    return subprocess.run(["pgrep", "-x", "steam"], capture_output=True).returncode == 0


def bring_game(src, g, progress, cancel, skipped):
    folder, manifest = game_paths(src, g)
    apps = os.path.join(steam_root(), "steamapps")
    os.makedirs(os.path.join(apps, "common"), exist_ok=True)
    linux = src["type"] == "linux" or src["man"].get("from") == "Linux"
    ok = copy_tree(folder, os.path.join(apps, "common", g["dir"]), progress, cancel, skipped,
                   tag=from_name(src), keep_mode=linux)
    if ok and g.get("compat"):
        # Proton's copy of Windows for this game: saves and settings live here.
        cd = os.path.join(src["root"], "steam", "compatdata", g["appid"]) if src["type"] == "pack" else \
            os.path.join(g["lib"], "compatdata", g["appid"])
        if os.path.isdir(cd):
            ok = copy_tree(cd, os.path.join(apps, "compatdata", g["appid"]), progress, cancel, skipped,
                           mode="missing", keep_mode=True)
    if ok and os.path.isfile(manifest):
        dst = os.path.join(apps, os.path.basename(manifest))
        if not os.path.exists(dst):
            shutil.copyfile(manifest, dst)
    return ok


# ------------------------------------------------------------------ your Windows (slim clone)

WINBOX = os.path.expanduser("~/.local/share/lucid-windows")


def clone_info(src):
    """The Windows clone in a pack, if there is one: (vhdx path, info dict)."""
    if src["type"] != "pack" or not src["man"].get("clone"):
        return None, None
    vhdx = os.path.join(src["root"], src["man"]["clone"])
    info_f = os.path.join(src["root"], "windows-clone.json")
    if not os.path.isfile(vhdx):
        return None, None
    try:
        info = json.load(open(info_f, encoding="utf-8-sig"))
    except Exception:
        info = {}
    info.setdefault("bytes", os.path.getsize(vhdx))
    return vhdx, info


def winbox_exists():
    return os.path.isfile(os.path.join(WINBOX, "windows-11.conf"))


def bring_windows(src, progress, cancel):
    """Turn the clone into Lucid's Windows box. Returns None if it worked, or what went wrong."""
    vhdx, info = clone_info(src)
    if not vhdx:
        return "The clone isn't on this drive."
    os.makedirs(WINBOX, exist_ok=True)
    out = os.path.join(WINBOX, "clone-incoming.qcow2")
    total = info.get("bytes") or os.path.getsize(vhdx)
    p = subprocess.Popen(["qemu-img", "convert", "-p", "-O", "qcow2", vhdx, out],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    done_pct = 0.0
    buf = b""
    while True:
        ch = p.stdout.read(64)
        if not ch:
            break
        buf += ch
        for m in re.finditer(rb"\((\d+(?:\.\d+)?)/100%\)", buf):
            pct = float(m.group(1))
            if pct > done_pct:
                progress(int((pct - done_pct) / 100 * total), None)
                done_pct = pct
        buf = buf[-64:]
        if cancel():
            p.kill()
            p.wait()
            try:
                os.remove(out)
            except OSError:
                pass
            return "Stopped."
    if p.wait() != 0:
        try:
            os.remove(out)
        except OSError:
            pass
        return "The clone couldn't be read. It may not have finished on Windows."
    info_f = os.path.join(src["root"], "windows-clone.json")
    r = subprocess.run(["lucid-windows", "adopt", out, info_f], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return "Couldn't set up the Windows box (is Windows running? Shut it down first)."
    mark_done(src["id"], "windows")
    return None


def remove_clone(src):
    """Delete the clone from the drive once it's safely in Lucid."""
    vhdx, _ = clone_info(src)
    for f in (vhdx, os.path.join(src["root"], "windows-clone.json")):
        try:
            if f:
                os.remove(f)
        except OSError:
            pass
    try:
        man_f = os.path.join(src["root"], "transfer.json")
        m = json.load(open(man_f, encoding="utf-8-sig"))
        m.pop("clone", None)
        json.dump(m, open(man_f, "w"), indent=2)
        src["man"].pop("clone", None)
    except Exception:
        pass


# ------------------------------------------------------------------ remembering what was brought

def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def save_state(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(s, open(STATE, "w"), indent=2)


def mark_done(src_id, what):
    s = load_state()
    d = s.setdefault(src_id, {})
    d[what] = time.strftime("%F %T")
    save_state(s)
