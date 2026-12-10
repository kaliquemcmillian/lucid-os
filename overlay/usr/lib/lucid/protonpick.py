"""Lucid Proton picker — gives every Steam game the Proton version players say works,
installs Proton-GE versions as needed, and switches to the next one when a game won't start.

State lives in ~/.local/share/lucid/games.json. Steam must be closed while its settings are written."""
import glob, gzip, json, os, re, shutil, subprocess, tarfile, tempfile, time, urllib.request

import steamgames
from steamgames import vdf

TABLE = "/usr/share/lucid/games/proton.json.gz"
STATE = os.path.expanduser("~/.local/share/lucid/games.json")
LOGS = os.path.expanduser("~/.local/state/lucid/games")
GE_API = "https://api.github.com/repos/GloriousEggroll/proton-ge-custom/releases/latest"
GE_URL = "https://github.com/GloriousEggroll/proton-ge-custom/releases/download/{t}/{t}.tar.gz"
FALLBACK = ["ge-latest", "proton_experimental", "default", "proton_9", "proton_8", "proton_7"]
KEEP_GE = 4                 # Proton-GE versions kept on disk (each is about 1 GB unpacked)
SHORT_RUN = 45              # a game that closes within this many seconds didn't really start
GOOD_RUN = 300              # five minutes of play means this Proton works for the game
PLAY = "lucid-play %command%"

NAMES = {"default": "Steam's recommended Proton", "proton_experimental": "Proton Experimental",
         "ge-latest": "Proton-GE (newest)", "proton_513": "Proton 5.13", "proton_63": "Proton 6.3", "proton_5": "Proton 5.0"}


def nice(tool):
    if tool in NAMES:
        return NAMES[tool]
    m = re.match(r"proton_(\d+)$", tool or "")
    if m:
        return "Proton %s" % m.group(1)
    return tool or "Steam's recommended Proton"


# ---------------------------------------------------------------- data
_table = None


def table():
    global _table
    if _table is None:
        try:
            _table = json.load(gzip.open(TABLE, "rt")).get("games", {})
        except Exception:
            _table = {}
    return _table


def info(appid):
    return table().get(str(appid))


def candidates(appid):
    t = info(appid)
    out = list(t["t"]) if t else []
    for f in FALLBACK:
        if f not in out:
            out.append(f)
    return out


def is_native(appid):
    t = info(appid)
    return bool(t and t.get("nat", 0) >= 0.5)


def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {"games": {}}


def save_state(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f, indent=1)
    os.replace(tmp, STATE)


# ---------------------------------------------------------------- Steam settings
def root():
    r = steamgames.roots()
    return r[0] if r else None


def config_path():
    r = root()
    return os.path.join(r, "config", "config.vdf") if r else None


def _steam_section(d):
    s = d.setdefault("InstallConfigStore", {}).setdefault("Software", {})
    s = s.get("Valve") or s.get("valve") or s.setdefault("Valve", {})
    return s.get("Steam") or s.get("steam") or s.setdefault("Steam", {})


def read_mappings():
    p = config_path()
    try:
        d = vdf.load(open(p, encoding="utf-8"))
        return {k: v.get("name", "") for k, v in _steam_section(d).get("CompatToolMapping", {}).items() if isinstance(v, dict)}
    except Exception:
        return {}


def write_mappings(changes):
    """changes: {appid: tool or None (None = Steam decides)}"""
    p = config_path()
    if not p or not os.path.exists(p) or not changes:
        return
    d = vdf.load(open(p, encoding="utf-8"))
    m = _steam_section(d).setdefault("CompatToolMapping", {})
    for app, tool in changes.items():
        if tool in (None, "default"):
            m.pop(str(app), None)
        else:
            m[str(app)] = {"name": tool, "config": "", "priority": "250"}
    tmp = p + ".lucid"
    with open(tmp, "w", encoding="utf-8") as f:
        vdf.dump(d, f, pretty=True)
    os.replace(tmp, p)


def ensure_play_option(appid):
    """Adds Lucid's launch helper (it notices when a game won't start) to the game's launch options."""
    cur = steamgames.launch_options().get(str(appid), "")
    if "lucid-play" in cur:
        return
    steamgames.set_options(appid, steamgames.add_wrapper(cur, "lucid-play"))


# ---------------------------------------------------------------- Proton-GE
def ge_dir():
    r = root()
    d = os.path.join(r or os.path.expanduser("~/.steam/root"), "compatibilitytools.d")
    os.makedirs(d, exist_ok=True)
    return d


def installed_ge():
    return sorted(os.path.basename(p) for p in glob.glob(os.path.join(ge_dir(), "GE-Proton*")) if os.path.isdir(p))


def latest_ge():
    try:
        req = urllib.request.Request(GE_API, headers={"User-Agent": "Lucid-OS", "Accept": "application/vnd.github+json"})
        return json.loads(urllib.request.urlopen(req, timeout=20).read().decode())["tag_name"]
    except Exception:
        have = installed_ge()
        return have[-1] if have else None


def install_ge(tag, progress=None):
    if not tag:
        return False
    dest = os.path.join(ge_dir(), tag)
    if os.path.isdir(dest):
        return True
    if shutil.disk_usage(ge_dir()).free < 4 * 1024 ** 3:
        return False
    work = tempfile.mkdtemp(prefix="lucid-ge-", dir=ge_dir())
    try:
        tgz = os.path.join(work, tag + ".tar.gz")
        req = urllib.request.Request(GE_URL.format(t=tag), headers={"User-Agent": "Lucid-OS"})
        with urllib.request.urlopen(req, timeout=60) as r, open(tgz, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
                got += len(b)
                if progress and total:
                    progress(got / total)
        with tarfile.open(tgz) as t:
            t.extractall(work, filter="tar")
        src = os.path.join(work, tag)
        if not os.path.isdir(src):
            return False
        os.replace(src, dest)
        return True
    except Exception:
        return False
    finally:
        shutil.rmtree(work, ignore_errors=True)


def prune_ge(state, in_use):
    """Keep the newest few Proton-GE versions plus any a game is using; remove older ones Lucid installed."""
    mine = state.setdefault("ge_installed", [])
    have = installed_ge()
    keep = set(in_use) | set(sorted(have, key=_ge_key)[-KEEP_GE:])
    for tag in have:
        if tag in mine and tag not in keep:
            shutil.rmtree(os.path.join(ge_dir(), tag), ignore_errors=True)
            mine.remove(tag)


def _ge_key(tag):
    nums = [int(x) for x in re.findall(r"\d+", tag)]
    return nums or [0]


def resolve(tool, state):
    """Turn a table entry into a tool Steam knows. Installs Proton-GE when needed. None means 'can't right now'."""
    if tool == "ge-latest":
        tag = state.get("ge_latest") or latest_ge()
        state["ge_latest"] = tag
        tool = tag
    if tool and tool.startswith("GE-Proton"):
        if not os.path.isdir(os.path.join(ge_dir(), tool)):
            if not install_ge(tool):
                return None
            state.setdefault("ge_installed", []).append(tool)
    return tool


# ---------------------------------------------------------------- what happened when games ran
def read_runs(appid, since):
    out = []
    try:
        for line in open(os.path.join(LOGS, "%s.log" % appid)):
            p = line.split()
            if len(p) >= 3 and int(p[0]) > since:
                out.append({"start": int(p[0]), "dur": int(p[1]), "rc": int(p[2]), "tool": p[3] if len(p) > 3 else ""})
    except (OSError, ValueError):
        pass
    return out


# ---------------------------------------------------------------- the picker
def plan(notify=None):
    """Work out and apply Proton choices. Call only while Steam is closed. Returns a list of messages."""
    if steamgames.running() or vdf is None or not config_path():
        return []
    state = load_state()
    gs = state.setdefault("games", {})
    maps = read_mappings()
    changes, msgs = {}, []
    for g in steamgames.games():
        app, name = g["appid"], g["name"]
        st = gs.get(app)
        if st is None:
            st = gs[app] = {"name": name, "auto": app not in maps, "tool": maps.get(app) or None,
                            "tried": [], "locked": False, "seen": int(time.time()), "checked": 0}
            if is_native(app):
                st["auto"] = False
                st["native"] = True
        st["name"] = name
        if not st.get("auto"):
            continue
        ensure_play_option(app)
        runs = read_runs(app, st.get("checked", 0))
        if runs:
            st["checked"] = max(r["start"] for r in runs)
        if any(r["dur"] >= GOOD_RUN for r in runs):
            if not st.get("locked"):
                st["locked"] = True
                msgs.append("%s works with %s. Lucid will keep it." % (name, nice(st.get("tool"))))
        failed = [r for r in runs if r["dur"] < SHORT_RUN]
        need_new = st.get("tool") is None and info(app) and not st.get("first_done")
        if failed and not st.get("locked") and len(failed) >= (1 if failed[-1]["dur"] < 15 else 2):
            if st.get("tool") and st["tool"] not in st["tried"]:
                st["tried"].append(st["tool"])
            elif not st.get("tool"):
                st["tried"].append("default")
            need_new = True
        if not need_new:
            continue
        st["first_done"] = True
        picked = None
        for c in candidates(app):
            if c in st["tried"] or (c == "default" and "default" in st["tried"]):
                continue
            real = resolve(c, state)
            if real and real not in st["tried"]:
                picked = real
                break
        if picked is None:
            msgs.append("!%s: Lucid tried every Proton it knows and the game still won't start." % name)
            st["auto"] = False
            st["gave_up"] = True
            continue
        old = st.get("tool")
        st["tool"] = None if picked == "default" else picked
        changes[app] = st["tool"]
        if failed:
            msgs.append("%s didn't start with %s. Lucid switched it to %s — try it again." % (name, nice(old), nice(picked)))
    write_mappings(changes)
    prune_ge(state, [s.get("tool") for s in gs.values() if s.get("tool")])
    save_state(state)
    return msgs


def set_choice(appid, tool):
    """The person picks a Proton in Graphics Center. tool='auto' gives control back to Lucid."""
    state = load_state()
    st = state.setdefault("games", {}).setdefault(str(appid), {"tried": []})
    if tool == "auto":
        st.update({"auto": True, "locked": False, "tried": [], "first_done": False, "gave_up": False})
        save_state(state)
        return plan()
    real = resolve(tool, state)
    if real is None:
        raise RuntimeError("Couldn't download %s. Check your internet and try again." % nice(tool))
    st.update({"auto": False, "tool": None if real == "default" else real})
    write_mappings({str(appid): st["tool"]})
    save_state(state)
    return []


def summary():
    """For Graphics Center: each game's Proton and why."""
    state = load_state()
    maps = read_mappings()
    out = []
    for g in steamgames.games():
        st = state.get("games", {}).get(g["appid"], {})
        t = info(g["appid"])
        tool = maps.get(g["appid"]) or st.get("tool") or "default"
        if st.get("native"):
            why = "Runs natively on Linux, no Proton needed."
        elif not st.get("auto", True):
            why = "Your choice." if not st.get("gave_up") else "Lucid couldn't find one that works. Pick one yourself, or send a report."
        elif st.get("locked"):
            why = "Works on this computer."
        elif t:
            why = "%d players report it working." % t.get("n", 0)
        else:
            why = "No player reports yet. If it won't start, Lucid tries the next one."
        native = st.get("native") or (not st and is_native(g["appid"]))
        if native:
            why = "Runs natively on Linux, no Proton needed."
        out.append(dict(g, tool=tool, tool_name="Native Linux" if native else nice(tool), why=why, auto=st.get("auto", True),
                        native=native, choices=[] if native else ["auto"] + candidates(g["appid"])))
    return out
