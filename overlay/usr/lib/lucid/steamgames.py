"""Find installed Steam games and switch Lucid Sharper Games on or off for each (Steam launch options)."""
import glob, os, subprocess

try:
    import vdf
except ImportError:  # pragma: no cover
    vdf = None

SHARP = "lucid-sharp %command%"
SKIP = ("Proton", "Steam Linux Runtime", "Steamworks Common", "SteamVR", "Steam Audio")


def roots():
    out = []
    for p in ("~/.steam/steam", "~/.local/share/Steam", "~/.steam/debian-installation",
              "~/.var/app/com.valvesoftware.Steam/.local/share/Steam"):
        r = os.path.realpath(os.path.expanduser(p))
        if os.path.isdir(os.path.join(r, "steamapps")) and r not in out:
            out.append(r)
    return out


def running():
    return subprocess.run(["pgrep", "-x", "steam"], capture_output=True).returncode == 0


def games():
    if vdf is None:
        return []
    libs = set()
    for r in roots():
        libs.add(r)
        lf = os.path.join(r, "steamapps", "libraryfolders.vdf")
        try:
            d = vdf.load(open(lf, encoding="utf-8"))
            for v in d.get("libraryfolders", {}).values():
                if isinstance(v, dict) and v.get("path"):
                    libs.add(v["path"])
        except Exception:
            pass
    found = {}
    for lib in libs:
        for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            try:
                a = vdf.load(open(acf, encoding="utf-8")).get("AppState", {})
            except Exception:
                continue
            name = a.get("name", "")
            if a.get("appid") and name and not name.startswith(SKIP):
                found[a["appid"]] = name
    opts = launch_options()
    return sorted(({"appid": k, "name": v, "sharp": "lucid-sharp" in opts.get(k, "")} for k, v in found.items()),
                  key=lambda g: g["name"].lower())


def localconfigs():
    out = []
    for r in roots():
        out += glob.glob(os.path.join(r, "userdata", "*", "config", "localconfig.vdf"))
    return sorted(out, key=os.path.getmtime, reverse=True)


def _apps(d):
    s = d.setdefault("UserLocalConfigStore", {}).setdefault("Software", {})
    s = s.get("Valve") or s.get("valve") or s.setdefault("Valve", {})
    s = s.get("Steam") or s.get("steam") or s.setdefault("Steam", {})
    return s.get("apps") or s.setdefault("apps", {})


def launch_options():
    for lc in localconfigs()[:1]:
        try:
            d = vdf.load(open(lc, encoding="utf-8"))
            return {k: v.get("LaunchOptions", "") for k, v in _apps(d).items() if isinstance(v, dict)}
        except Exception:
            pass
    return {}


def set_sharp(appid, on):
    """Steam must be closed: it rewrites this file when it exits."""
    if vdf is None:
        raise RuntimeError("Steam support isn't installed.")
    lcs = localconfigs()
    if not lcs:
        raise RuntimeError("Open Steam and sign in once first.")
    lc = lcs[0]
    d = vdf.load(open(lc, encoding="utf-8"))
    app = _apps(d).setdefault(str(appid), {})
    cur = app.get("LaunchOptions", "").replace(SHARP, "%command%").strip()
    if cur == "%command%":
        cur = ""
    if on:
        if "%command%" in cur:
            cur = cur.replace("%command%", SHARP, 1)       # keeps anything the person already had
        else:
            cur = (SHARP + " " + cur).strip()              # plain game arguments go after the game
    app["LaunchOptions"] = cur
    tmp = lc + ".lucid"
    with open(tmp, "w", encoding="utf-8") as f:
        vdf.dump(d, f, pretty=True)
    os.replace(tmp, lc)
