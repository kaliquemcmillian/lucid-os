"""Moving from another Linux into Lucid: reading a Linux home folder.

Shared by Lucid (an old Linux on another drive of this computer) and by Lucid Transfer for Linux
(the packer that runs on the old distro). Standard library only, plus `cryptography` for locking.

A manifest has the same shape as Windows and Mac packs, with Linux extras:
  folders       {"Documents": path, ...}             the usual folders (from user-dirs.dirs)
  extra         {"Projects": path, ...}              other folders in the home folder
  settings      [relative paths in the home]         app settings, browsers, Flatpak app data
  keys          [relative paths]                     SSH keys, GPG keys, login keyrings (only if chosen)
  games         [{appid, name, dir, size, lib}]      Steam games (+ Proton saves in compatdata)
  pkgs          [names]                              apps installed with the package manager (Debian family)
  flatpaks      [ids]                                Flatpak apps
  wallpaper     path
"""
import glob, hashlib, json, os, re, subprocess

FOLDERS = ["Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"]
XDG_KEYS = {"DESKTOP": "Desktop", "DOCUMENTS": "Documents", "DOWNLOAD": "Downloads", "PICTURES": "Pictures",
            "MUSIC": "Music", "VIDEOS": "Videos"}

# Settings that belong to the old desktop or old system, not to your apps: copying them would fight Lucid.
SKIP_CONFIG = {"dconf", "cinnamon", "cinnamon-session", "autostart", "pulse", "systemd", "ibus", "xfce4", "plasma-workspace",
               "kdeglobals", "kwinrc", "plasmarc", "plasmashellrc", "gnome-session", "monitors.xml", "monitors.xml~",
               "user-dirs.dirs", "user-dirs.locale", "mimeapps.list", "lucid", "Claude", "nemo", "caja", "mate", "lxsession",
               "lxpanel", "openbox", "budgie-desktop", "cosmic", "pop-shell", "gtk-2.0", "gtk-3.0", "gtk-4.0", "fontconfig",
               "menus", "update-notifier", "mintupdate", "mintwelcome", "hypnotix", "evolution", "goa-1.0", "Trolltech.conf",
               "QtProject.conf", "xsettingsd", "enchant", "procps", "htop"}
SKIP_SHARE = {"Trash", "recently-used.xbel", "flatpak", "Steam", "gvfs-metadata", "keyrings", "cinnamon", "nemo", "tracker3",
              "tracker", "gnome-shell", "applications", "sounds", "xorg", "lucid", "sddm", "zeitgeist", "baloo", "akonadi",
              "kactivitymanagerd", "pop-shop", "mintinstall", "ibus-typing-booster", "keyrings", "session_migration",
              "webkitgtk", "gstreamer-1.0", "Claude", "evolution"}
# Hidden folders in the home folder that hold app data worth bringing (browsers, mail, Flatpak app data, games...)
HOME_DOT = [".mozilla", ".thunderbird", ".var/app", ".minecraft", ".wine", ".local/share/lutris", ".config/heroic",
            ".vscode", ".obs-studio", ".audacity-data", ".blender", ".gimp-2.8", ".inkscape", ".darktable", ".kodi",
            ".java", ".m2", ".npm", ".cargo", ".rustup", ".bashrc", ".profile", ".bash_aliases", ".zshrc", ".gitconfig",
            ".vimrc", ".vim", ".tmux.conf", ".fonts", ".icons", ".themes", ".local/share/fonts", ".local/share/icons",
            ".local/share/themes", ".local/bin"]
KEYS = [".ssh", ".gnupg", ".local/share/keyrings", ".pki"]
BROWSERS = {".mozilla/firefox": "Firefox", ".config/google-chrome": "Chrome", ".config/chromium": "Chromium",
            ".config/BraveSoftware": "Brave", ".config/microsoft-edge": "Edge", ".config/vivaldi": "Vivaldi",
            ".config/opera": "Opera", "snap/firefox/common/.mozilla/firefox": "Firefox (snap)",
            ".var/app/org.mozilla.firefox/.mozilla/firefox": "Firefox (Flatpak)", ".var/app/com.google.Chrome": "Chrome (Flatpak)",
            ".var/app/com.brave.Browser": "Brave (Flatpak)"}
JUNK_TOP = {"snap", "Steam", "lost+found", "Templates", "Public", ".cache"}


def read(p, default=""):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return default


def os_name(root):
    for p in ("etc/os-release", "usr/lib/os-release", "root/etc/os-release", "@/etc/os-release"):
        t = read(os.path.join(root, p))
        m = re.search(r'^PRETTY_NAME="?([^"\n]+)"?', t, re.M)
        if m:
            return m.group(1)
    return ""


def homes(root):
    """User home folders on a Linux drive (handles a separate /home and Fedora-style btrfs @home / home)."""
    out = []
    for base in ("home", "@home", ""):
        d = os.path.join(root, base) if base else root
        if base == "" and os.path.isdir(os.path.join(root, "etc")):
            continue  # a system drive's top level isn't a home folder
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            h = os.path.join(d, n)
            if n.startswith(".") or n in ("lost+found",) or not os.path.isdir(h) or os.path.islink(h):
                continue
            if os.path.isdir(os.path.join(h, ".config")) or os.path.isdir(os.path.join(h, ".local")):
                out.append(h)
        if out:
            break
    return out


def user_dirs(home):
    """The person's own folder names (they may have renamed Documents, or use another language)."""
    out = {}
    t = read(os.path.join(home, ".config", "user-dirs.dirs"))
    for k, v in re.findall(r'^XDG_(\w+)_DIR="([^"]*)"', t, re.M):
        if k in XDG_KEYS:
            p = v.replace("$HOME", home)
            if os.path.isdir(p) and os.path.realpath(p) != os.path.realpath(home):
                out[XDG_KEYS[k]] = p
    for f in FOLDERS:
        if f not in out and os.path.isdir(os.path.join(home, f)):
            out[f] = os.path.join(home, f)
    return out


def extra_folders(home, known):
    kn = {os.path.realpath(p) for p in known.values()}
    out = {}
    try:
        for n in sorted(os.listdir(home), key=str.lower):
            p = os.path.join(home, n)
            if n.startswith(".") or n in JUNK_TOP or not os.path.isdir(p) or os.path.islink(p) or os.path.realpath(p) in kn:
                continue
            out[n] = p
    except OSError:
        pass
    return out


def settings_items(home):
    items = []
    for base, skip in ((".config", SKIP_CONFIG), (".local/share", SKIP_SHARE)):
        d = os.path.join(home, base)
        try:
            for n in sorted(os.listdir(d)):
                if n in skip or n.startswith(".") or os.path.islink(os.path.join(d, n)):
                    continue
                items.append(os.path.join(base, n))
        except OSError:
            pass
    for rel in HOME_DOT + ["snap/firefox/common/.mozilla", "snap/chromium/common/chromium"]:
        if os.path.exists(os.path.join(home, rel)) and rel not in items:
            items.append(rel)
    return items


def browsers(home):
    return sorted({name for rel, name in BROWSERS.items() if os.path.isdir(os.path.join(home, rel))})


def key_items(home):
    return [k for k in KEYS if os.path.exists(os.path.join(home, k))]


def steam_libraries(home, root="/"):
    libs = []
    for base in (".local/share/Steam", ".steam/steam", ".steam/debian-installation", ".var/app/com.valvesoftware.Steam/.local/share/Steam"):
        sa = os.path.join(home, base, "steamapps")
        if os.path.isdir(sa) and os.path.realpath(sa) not in [os.path.realpath(x) for x in libs]:
            libs.append(sa)
            for path in re.findall(r'"path"\s+"([^"]+)"', read(os.path.join(sa, "libraryfolders.vdf"))):
                cand = os.path.join(root, path.lstrip("/"), "steamapps")
                if os.path.isdir(cand) and os.path.realpath(cand) not in [os.path.realpath(x) for x in libs]:
                    libs.append(cand)
    return libs


def read_games(lib):
    games = []
    for f in glob.glob(os.path.join(lib, "appmanifest_*.acf")):
        kv = {}
        for k, v in re.findall(r'"(\w+)"\s+"([^"]*)"', read(f)):
            kv.setdefault(k, v)
        if not kv.get("appid") or not kv.get("installdir") or kv["appid"] in ("228980", "1070560", "1391110", "1628350"):
            continue  # skip Steam's own runtimes
        if kv.get("name", "").startswith(("Proton", "Steam Linux Runtime")):
            continue
        if not os.path.isdir(os.path.join(lib, "common", kv["installdir"])):
            continue
        games.append({"appid": kv["appid"], "name": kv.get("name", kv["installdir"]), "dir": kv["installdir"],
                      "size": int(kv.get("SizeOnDisk") or 0), "lib": lib,
                      "compat": os.path.isdir(os.path.join(lib, "compatdata", kv["appid"]))})
    return games


def packages(root):
    """Apps installed on purpose with apt (Debian, Ubuntu, Mint, Pop!_OS...), without the ones the system came with."""
    status = read(os.path.join(root, "var/lib/dpkg/status"))
    if not status:
        return []
    installed = set()
    for block in status.split("\n\n"):
        m = re.search(r"^Package: (\S+)", block, re.M)
        if m and re.search(r"^Status: install ok installed", block, re.M) \
                and not re.search(r"^(Essential: yes|Priority: (required|important))", block, re.M):
            installed.add(m.group(1))
    auto = set()
    for block in read(os.path.join(root, "var/lib/apt/extended_states")).split("\n\n"):
        m = re.search(r"^Package: (\S+)", block, re.M)
        if m and re.search(r"^Auto-Installed: 1", block, re.M):
            auto.add(m.group(1))
    # Packages the system was installed with (the installer's list) aren't "your" apps
    base = set()
    for f in ("var/log/installer/initial-status.gz",):
        p = os.path.join(root, f)
        if os.path.exists(p):
            import gzip
            try:
                for block in gzip.open(p, "rt", errors="replace").read().split("\n\n"):
                    m = re.search(r"^Package: (\S+)", block, re.M)
                    if m:
                        base.add(m.group(1))
            except OSError:
                pass
    mine = sorted(p for p in installed - auto - base
                  if not re.match(r"^(lib|linux-|firmware|gir1\.2|fonts-|language-|python3-|xserver|grub|shim|mint|ubuntu-|pop-)", p))
    return mine


def flatpaks(root, home):
    ids = set()
    for d in (os.path.join(root, "var/lib/flatpak/app"), os.path.join(home, ".local/share/flatpak/app")):
        try:
            ids.update(n for n in os.listdir(d) if "." in n)
        except OSError:
            pass
    return sorted(ids)


def wallpaper(home, root="/", live=False):
    """The desktop picture: asked from the desktop when running there, otherwise found in its saved settings."""
    if live:
        for schema, key in (("org.cinnamon.desktop.background", "picture-uri"), ("org.gnome.desktop.background", "picture-uri"),
                            ("org.mate.background", "picture-filename")):
            try:
                out = subprocess.run(["gsettings", "get", schema, key], capture_output=True, text=True, timeout=5).stdout.strip().strip("'")
                p = out.replace("file://", "")
                if p and os.path.isfile(p):
                    return p
            except Exception:
                pass
        return ""
    user = os.path.basename(home.rstrip("/"))
    try:
        blob = open(os.path.join(home, ".config", "dconf", "user"), "rb").read()
    except OSError:
        return ""
    for m in re.finditer(rb"(?:file://)?(/[^\x00'\"]+?\.(?:jpe?g|png|webp|JPE?G|PNG|WEBP))", blob):
        p = m.group(1).decode(errors="replace")
        # The old system's paths: its home folder is `home` here, everything else is under its drive.
        m2 = re.match(r"^/home/[^/]+/(.*)$", p)
        cands = [os.path.join(home, m2.group(1))] if m2 else []
        cands.append(os.path.join(root, p.lstrip("/")))
        for c in cands:
            if os.path.isfile(c):
                return c
    return ""


def manifest(home, root="/", live=False):
    folders = user_dirs(home)
    return {"version": 1, "from": "Linux", "distro": os_name(root) or "Linux", "user": os.path.basename(home.rstrip("/")),
            "computer": os.uname().nodename if live else os.path.basename(root.rstrip("/")) or "this computer",
            "folders": folders, "extra": extra_folders(home, folders), "settings": settings_items(home),
            "browsers": browsers(home), "keys": key_items(home),
            "games": sorted([g for lib in steam_libraries(home, root) for g in read_games(lib)], key=lambda g: g["name"].lower()),
            "pkgs": packages(root), "flatpaks": flatpaks(root, home), "wallpaper": wallpaper(home, root, live), "home": home}


def size_of(paths):
    total = n = 0
    for p in paths:
        if os.path.isfile(p) and not os.path.islink(p):
            total += os.path.getsize(p); n += 1
            continue
        for r, dirs, files in os.walk(p):
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(r, d)) and d not in ("Cache", "cache", "Code Cache", "GPUCache",
                                                                                                    "ShaderCache", "cache2", "CacheStorage")]
            for f in files:
                fp = os.path.join(r, f)
                if not os.path.islink(fp):
                    try:
                        total += os.path.getsize(fp); n += 1
                    except OSError:
                        pass
    return total, n


CACHE_DIRS = {"Cache", "cache", "Code Cache", "GPUCache", "ShaderCache", "cache2", "CacheStorage", "GrShaderCache", "DawnCache"}


# ------------------------------------------------------------------ locking secrets with a code (same lock as Wi-Fi)
def seal(blob, code, magic):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = os.urandom(16), os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", re.sub(r"[^A-Z0-9]", "", code.upper()).encode(), salt, 300000, 32)
    return magic + salt + nonce + AESGCM(key).encrypt(nonce, blob, magic)


def unseal(data, code, magic):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not data.startswith(magic):
        raise ValueError("not a Lucid lock")
    n = len(magic)
    salt, nonce, ct = data[n:n + 16], data[n + 16:n + 28], data[n + 28:]
    key = hashlib.pbkdf2_hmac("sha256", re.sub(r"[^A-Z0-9]", "", code.upper()).encode(), salt, 300000, 32)
    return AESGCM(key).decrypt(nonce, ct, magic)


def new_code():
    import secrets
    chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    c = "".join(secrets.choice(chars) for _ in range(8))
    return c[:4] + "-" + c[4:]


def nm_wifi_from_files(paths):
    """Saved Wi-Fi networks from NetworkManager's files (needs admin to read them)."""
    nets = []
    for p in paths:
        t = read(p)
        if not re.search(r"^type=wifi", t, re.M):
            continue
        ssid = re.search(r"^ssid=(.*)$", t, re.M)
        psk = re.search(r"^psk=(.*)$", t, re.M)
        km = re.search(r"^key-mgmt=(.*)$", t, re.M)
        if ssid:
            nets.append({"ssid": ssid.group(1).strip(), "key": psk.group(1).strip() if psk else "",
                         "auth": "open" if not km else ("WPA3SAE" if "sae" in km.group(1) else "WPA2PSK")})
    return nets


def nm_wifi_live():
    """Saved Wi-Fi networks on the running computer (the desktop may ask for your password)."""
    nets = []
    try:
        out = subprocess.run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], capture_output=True, text=True, timeout=20).stdout
        for line in out.splitlines():
            if not line.endswith(":802-11-wireless"):
                continue
            name = line.rsplit(":", 1)[0].replace("\\:", ":")
            r = subprocess.run(["nmcli", "-s", "-g", "802-11-wireless.ssid,802-11-wireless-security.psk,802-11-wireless-security.key-mgmt",
                                "connection", "show", name], capture_output=True, text=True, timeout=20)
            vals = r.stdout.strip().split("\n")
            if r.returncode == 0 and vals:
                ssid = vals[0] if vals else name
                key = vals[1] if len(vals) > 1 else ""
                km = vals[2] if len(vals) > 2 else ""
                nets.append({"ssid": ssid or name, "key": key, "auth": "open" if not km else ("WPA3SAE" if "sae" in km else "WPA2PSK")})
    except Exception:
        pass
    return nets
