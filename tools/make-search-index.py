#!/usr/bin/env python3
"""Builds overlay/usr/share/lucid/search.json: everything in Lucid you can search for.

Read straight from Lucid's own files, so new pages, settings, looks and features become
searchable on their own (build.sh runs this every build):
  - every Settings page and sub-page, and every setting on it (row titles)
  - every Welcome page and every First Steps / Your Apps card
  - every Lucid look (choosing one applies it)
  - "Everything Lucid has" from What's New
  - every Lucid hotkey
"""
import ast, json, os, re, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
O = os.path.join(HERE, "overlay")
SETTINGS = os.path.join(O, "usr/local/bin/lucid-settings")
WELCOME = os.path.join(O, "usr/local/bin/lucid-welcome")
STYLES = os.path.join(O, "usr/share/lucid/looks/styles.json")
WHATS = os.path.join(O, "usr/share/lucid/whats-new.json")
OUT = os.path.join(O, "usr/share/lucid/search.json")


def lit(node):
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def settings_entries():
    tree = ast.parse(open(SETTINGS).read())
    pages, sub, names = [], {}, {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            if n.targets[0].id == "PAGES":
                pages = lit(n.value) or []
            elif n.targets[0].id == "SUB":
                sub = lit(n.value) or {}
            elif n.targets[0].id == "names" and isinstance(n.value, ast.Dict):
                names = lit(n.value) or {}
    title = {k: t for k, t, _i, _kw in pages}
    title.update(names)
    icon = {k: i for k, _t, i, _kw in pages}
    kw = {k: w for k, _t, _i, w in pages}
    out = []
    for key, t in title.items():
        top = sub.get(key)
        where = ("Settings › %s › %s" % (title.get(top, top), t)) if top else ("Settings › " + t)
        out.append({"name": t, "sub": where, "kw": kw.get(key, ""), "icon": icon.get(top or key, "lucid-settings"),
                    "cmd": "lucid-settings --page " + key, "kind": "settings"})
    # every setting on every page: the titles of row(...), switch_row(...) and group(...)
    for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
        for fn in [f for f in cls.body if isinstance(f, ast.FunctionDef)]:
            key = fn.name[5:] if fn.name.startswith("page_") else None
            if not key:
                # helper methods named after a page (tunnel_*, vpn_*, display_*) belong to it
                for pfx, k in (("tunnel_", "vpn"), ("vpn_", "vpn"), ("display_", "display")):
                    if fn.name.startswith(pfx):
                        key = k
            if not key or key not in title:
                continue
            seen = set()
            for c in ast.walk(fn):
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id in ("row", "switch_row") and c.args:
                    t = lit(c.args[0])
                    if isinstance(t, str) and len(t) < 60 and t not in seen and t != title[key]:
                        seen.add(t)
                        s = lit(c.args[1]) if len(c.args) > 1 else None
                        top = sub.get(key)
                        where = "Settings › " + ((title.get(top, top) + " › ") if top else "") + title[key]
                        out.append({"name": t, "sub": where, "kw": s if isinstance(s, str) else "",
                                    "icon": icon.get(top or key, "lucid-settings"), "cmd": "lucid-settings --page " + key, "kind": "setting"})
    return out


def welcome_entries():
    src = open(WELCOME).read()
    tree = ast.parse(src)
    out = []
    m = re.search(r"pages = \[(.*?)\]\n", src, re.S)
    for key, t in re.findall(r'\("([a-z]+)", "([^"]+)", self\.', m.group(1) if m else ""):
        out.append({"name": t, "sub": "Welcome to Lucid › " + t, "kw": "welcome", "icon": "lucid-os",
                    "cmd": "lucid-welcome --page " + key, "kind": "welcome"})
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in ("FIRST_STEPS", "APPS"):
            for item in lit(n.value) or []:
                if len(item) == 5:
                    icon, name, desc, _btn, cmd = item
                    out.append({"name": name, "sub": desc, "kw": "", "icon": icon, "cmd": " ".join(cmd), "kind": "welcome"})
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "SHORTCUTS":
            for keys, what in lit(n.value) or []:
                out.append({"name": what, "sub": "Hotkey: " + keys, "kw": "shortcut hotkey keys " + keys, "icon": "input-keyboard-symbolic",
                            "cmd": "lucid-settings --page hotkeys", "kind": "hotkey"})
    return out


def look_entries():
    d = json.load(open(STYLES))
    return [{"name": s["name"], "sub": "Lucid look · choose to use it", "kw": "look style theme " + s["id"].replace("-", " "),
             "icon": "lucid-look", "cmd": "lucid-look apply " + s["id"], "kind": "look"} for s in d["styles"]]


def feature_entries():
    d = json.load(open(WHATS))
    out = []
    for g in d.get("features", []):
        for name, text, cmd in g.get("items", []):
            if cmd == "help":
                cmd = "lucid-welcome --page help"
            if cmd:
                out.append({"name": name, "sub": text, "kw": g.get("group", ""), "icon": "lucid-os", "cmd": cmd, "kind": "feature"})
    return out


def place_entries():
    """Places people look for by name."""
    return [
        {"name": "Trash", "sub": "Deleted files · restore or empty them", "kw": "recycle bin recyclebin bin deleted garbage",
         "icon": "user-trash", "cmd": "nemo trash:///", "kind": "place"},
        {"name": "Computer", "sub": "All your drives and places", "kw": "this pc my computer drives disks",
         "icon": "computer", "cmd": "nemo computer:///", "kind": "place"},
    ]


def onetap_entries():
    d = json.load(open(os.path.join(O, "usr/share/lucid/apps.json")))
    return [{"name": a["name"], "sub": "One tap to get it · " + a["desc"], "kw": a.get("kw", "") + " app install get",
             "icon": a.get("icon", "system-software-install"), "cmd": "lucid-get --open " + a["id"], "kind": "app"} for a in d["apps"]]


def main():
    items = place_entries() + onetap_entries() + settings_entries() + welcome_entries() + look_entries() + feature_entries()
    seen, uniq = set(), []
    for it in items:
        k = (it["name"].lower(), it["cmd"])
        if k not in seen:
            seen.add(k)
            uniq.append(it)
    for it in uniq:
        if "'" in it["name"] or "’" in it["name"]:
            it["kw"] = (it["kw"] + " " + it["name"].replace("'", "").replace("’", "")).strip()
    json.dump({"items": uniq}, open(OUT, "w"), indent=1, ensure_ascii=False)
    print("search.json: %d things you can search for" % len(uniq))


if __name__ == "__main__":
    sys.exit(main())
