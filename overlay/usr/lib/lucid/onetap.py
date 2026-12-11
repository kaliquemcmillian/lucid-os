"""Lucid one-tap apps: what's in the list, whether each is installed, and installing or opening it.

ArtCraft apps: the official .deb from the app's GitHub release, checked against the publisher's SHA-256,
then installed with your password (lucid-get-admin). Flatpak apps: from Flathub, just for you, no password.
"""
import hashlib, json, os, platform, re, shutil, subprocess, urllib.request

CAT = "/usr/share/lucid/apps.json"
STATE = "/var/lib/lucid/onetap.json"
ADMIN = "/usr/local/sbin/lucid-get-admin"
FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"
UA = {"User-Agent": "Lucid-OS-one-tap", "Accept": "application/vnd.github+json"}


class Failed(Exception):
    pass


def catalog():
    try:
        return json.load(open(CAT))
    except Exception:
        return {"groups": [], "apps": []}


def app(app_id):
    return next((a for a in catalog()["apps"] if a["id"] == app_id), None)


def _state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def _dpkg_ok(pkg):
    p = subprocess.run(["dpkg-query", "-W", "-f=${Status}", pkg], capture_output=True, text=True)
    return p.returncode == 0 and "install ok installed" in p.stdout


def _flatpaks():
    p = subprocess.run(["flatpak", "list", "--app", "--columns=application"], capture_output=True, text=True)
    return set(p.stdout.split()) if p.returncode == 0 else set()


def _desktop_dirs():
    d = [os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "applications")]
    d += [os.path.join(x, "applications") for x in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]
    d += [os.path.expanduser("~/.local/share/flatpak/exports/share/applications"), "/var/lib/flatpak/exports/share/applications"]
    return d


def installed(a, flats=None):
    """True when the app (or the app it already was before, like a system copy) is on this computer."""
    if a["source"] == "artcraft":
        pkg = _state().get(a["id"]) or a["id"]
        return _dpkg_ok(pkg)
    flats = _flatpaks() if flats is None else flats
    if a.get("flatpak") in flats:
        return True
    return any(os.path.exists(os.path.join(d, n)) for n in a.get("native", []) for d in _desktop_dirs())


def statuses():
    flats = _flatpaks()
    return {a["id"]: installed(a, flats) for a in catalog()["apps"]}


def desktop_id(a):
    if a["source"] == "artcraft":
        pkg = _state().get(a["id"]) or a["id"]
        p = subprocess.run(["dpkg", "-L", pkg], capture_output=True, text=True)
        for line in p.stdout.splitlines():
            if line.startswith("/usr/share/applications/") and line.endswith(".desktop"):
                return os.path.basename(line)
        return None
    if a.get("flatpak") in _flatpaks():
        return a["flatpak"] + ".desktop"
    for n in a.get("native", []):
        if any(os.path.exists(os.path.join(d, n)) for d in _desktop_dirs()):
            return n
    return None


def open_app(a):
    did = desktop_id(a)
    if did:
        subprocess.Popen(["gtk-launch", did[:-8]], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    if a["source"] == "flatpak":
        subprocess.Popen(["flatpak", "run", a["flatpak"]], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    return False


# ------------------------------------------------------------------ installing
def _arch():
    m = platform.machine().lower()
    return {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}.get(m, m)


def _get_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return json.load(r)


def _download(url, dest, progress):
    req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest + ".part", "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            got += len(b)
            if total:
                progress("download", got / total)
    os.replace(dest + ".part", dest)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def install_artcraft(a, progress):
    progress("step", "Finding the newest %s" % a["name"])
    rel = _get_json("https://api.github.com/repos/%s/releases/latest" % a["repo"])
    arch = _arch()
    assets = rel.get("assets", [])
    deb = next((x for x in assets if re.search(r"-linux-%s\.deb$" % arch, x["name"])), None)
    if not deb:
        raise Failed("%s has no Linux package for this computer yet." % a["name"])
    want = (deb.get("digest") or "").replace("sha256:", "").lower()
    sums = next((x for x in assets if x["name"].upper().startswith("SHA256SUMS")), None)
    if sums:
        req = urllib.request.Request(sums["browser_download_url"], headers={"User-Agent": UA["User-Agent"]})
        with urllib.request.urlopen(req, timeout=30) as r:
            for line in r.read().decode(errors="replace").splitlines():
                p = line.split()
                if len(p) >= 2 and p[-1].lstrip("*") == deb["name"] and re.fullmatch(r"[0-9a-fA-F]{64}", p[0]):
                    want = p[0].lower()
    if not want:
        raise Failed("Lucid couldn't find %s's checksum, so it didn't install an unchecked file." % a["name"])
    cache = os.path.join(os.path.expanduser("~"), ".cache", "lucid-get")
    os.makedirs(cache, mode=0o700, exist_ok=True)
    dest = os.path.join(cache, os.path.basename(deb["name"]))
    progress("step", "Downloading %s %s (%.0f MB)" % (a["name"], rel.get("tag_name", ""), deb.get("size", 0) / 1e6))
    _download(deb["browser_download_url"], dest, progress)
    progress("step", "Checking the download")
    if _sha256(dest) != want:
        os.remove(dest)
        raise Failed("The download didn't match %s's checksum, so Lucid deleted it. Try again." % a["name"])
    progress("step", "Installing (confirm it's you)")
    p = subprocess.run(["pkexec", ADMIN, "install-deb", a["id"], dest], capture_output=True, text=True)
    try:
        os.remove(dest)
    except OSError:
        pass
    if p.returncode in (126, 127):
        raise Failed("cancelled")
    if p.returncode != 0:
        msg = [l[6:] for l in (p.stdout + p.stderr).splitlines() if l.startswith("ERROR ")]
        raise Failed(msg[-1] if msg else "The install didn't finish.")
    if a.get("pdf"):
        did = desktop_id(a)
        if did:
            subprocess.run(["xdg-mime", "default", did, "application/pdf"], capture_output=True)


def install_flatpak(a, progress):
    progress("step", "Getting %s from Flathub" % a["name"])
    subprocess.run(["flatpak", "remote-add", "--user", "--if-not-exists", "flathub", FLATHUB], capture_output=True)
    p = subprocess.Popen(["flatpak", "install", "--user", "-y", "--noninteractive", "flathub", a["flatpak"]],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in p.stdout:
        m = re.search(r"(\d{1,3})%", line)
        if m:
            progress("download", int(m.group(1)) / 100)
    if p.wait() != 0:
        raise Failed("Flathub didn't finish installing %s. Check that you're online and try again." % a["name"])


def install(app_id, progress=lambda kind, v: None):
    a = app(app_id)
    if not a:
        raise Failed("Lucid doesn't have an app called %s." % app_id)
    if installed(a):
        return a
    (install_artcraft if a["source"] == "artcraft" else install_flatpak)(a, progress)
    if not installed(a):
        raise Failed("%s didn't finish installing." % a["name"])
    return a
