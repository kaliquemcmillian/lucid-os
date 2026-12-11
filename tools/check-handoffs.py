#!/usr/bin/env python3
"""Lucid handoff check: every place that hands a job to another part of Lucid must land somewhere real.

  check-handoffs.py ROOT     ROOT = the built system (the chroot), after Lucid's files and packages are in

Checks:
  - every menu entry and sign-in helper (.desktop Exec) runs a program that exists
  - every systemd service Lucid ships starts a program that exists
  - every admin permission (polkit exec.path) points at a program that exists and can run
  - every "lucid-settings --page X" anywhere in Lucid (search, What's New, Welcome, apps, wrappers, MCP) is a real page
  - every "lucid-welcome --page X" is a real Welcome page
  - every one-tap app in apps.json is complete
  - every search result opens with a command that exists
Prints each broken handoff and exits 1, so the build stops instead of shipping it.
"""
import ast, glob, json, os, re, shlex, sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "/"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
O = os.path.join(HERE, "overlay")
bad = []


def exists_cmd(prog):
    if prog.startswith("/"):
        p = os.path.join(ROOT, prog.lstrip("/"))
        return os.path.exists(p) and os.access(p, os.X_OK)
    for d in ("usr/local/sbin", "usr/local/bin", "usr/sbin", "usr/bin", "sbin", "bin", "usr/games"):
        p = os.path.join(ROOT, d, prog)
        if os.path.exists(p) and os.access(p, os.X_OK):
            return True
    return False


def first_prog(cmdline):
    try:
        parts = shlex.split(cmdline)
    except ValueError:
        parts = cmdline.split()
    parts = [p for p in parts if not re.match(r"^\w+=", p)]  # skip VAR=value
    if parts and parts[0] in ("env", "sh", "bash") and len(parts) > 1 and parts[0] == "env":
        parts = parts[1:]
    return parts[0] if parts else ""


# ---- pages that really exist
S = open(os.path.join(O, "usr/local/bin/lucid-settings")).read()
tree = ast.parse(S)
pages = set()
for n in ast.walk(tree):
    if isinstance(n, ast.FunctionDef) and n.name.startswith("page_"):
        pages.add(n.name[5:])
W = open(os.path.join(O, "usr/local/bin/lucid-welcome")).read()
wpages = set(re.findall(r'\("([a-z]+)", "[^"]+", self\.', W))


def check_page_refs(text, where):
    sep = r"""(?:["']\s*,\s*["']|\s+)"""
    for p in re.findall(r"lucid-settings" + sep + r"--page" + sep + r"([a-z]+)", text):
        if p not in pages:
            bad.append("%s: Settings page '%s' doesn't exist" % (where, p))
    for p in re.findall(r"lucid-welcome" + sep + r"--page" + sep + r"([a-z]+)", text):
        if p not in wpages:
            bad.append("%s: Welcome page '%s' doesn't exist" % (where, p))
    for p in re.findall(r'self\.show\("([a-z]+)"\)', text):
        if p not in pages:
            bad.append("%s: self.show('%s') has no page" % (where, p))


# ---- .desktop files (menu entries and sign-in helpers)
for f in glob.glob(os.path.join(O, "usr/share/applications/*.desktop")) + glob.glob(os.path.join(O, "etc/xdg/autostart/*.desktop")):
    t = open(f).read()
    m = re.search(r"^Exec=(.+)$", t, re.M)
    if m:
        prog = first_prog(m.group(1).replace("%U", "").replace("%u", "").replace("%F", "").replace("%f", ""))
        if prog and not exists_cmd(prog):
            bad.append("%s: Exec runs '%s', which isn't there" % (os.path.relpath(f, O), prog))
    check_page_refs(t, os.path.relpath(f, O))

# ---- systemd services Lucid ships
for f in glob.glob(os.path.join(O, "etc/systemd/system/*.service")):
    for m in re.finditer(r"^Exec(?:Start|Stop)=-?(.+)$", open(f).read(), re.M):
        prog = first_prog(m.group(1))
        if prog and not exists_cmd(prog):
            bad.append("%s: starts '%s', which isn't there" % (os.path.relpath(f, O), prog))

# ---- admin permissions
for f in glob.glob(os.path.join(O, "usr/share/polkit-1/actions/*.policy")):
    for p in re.findall(r'exec\.path">([^<]+)<', open(f).read()):
        if not exists_cmd(p):
            bad.append("%s: allows '%s', which isn't there" % (os.path.relpath(f, O), p))

# ---- page links everywhere in Lucid's own programs
for f in glob.glob(os.path.join(O, "usr/local/bin/*")) + glob.glob(os.path.join(O, "usr/local/sbin/*")) + \
        glob.glob(os.path.join(O, "usr/lib/lucid/**/*"), recursive=True):
    if os.path.isfile(f):
        try:
            check_page_refs(open(f, errors="ignore").read(), os.path.relpath(f, O))
        except Exception:
            pass

# ---- one-tap apps
apps = json.load(open(os.path.join(O, "usr/share/lucid/apps.json")))
groups = {g["id"] for g in apps["groups"]}
for a in apps["apps"]:
    need = ["id", "name", "desc", "group", "source"] + (["repo"] if a.get("source") == "artcraft" else ["flatpak"])
    for k in need:
        if not a.get(k):
            bad.append("apps.json: %s is missing '%s'" % (a.get("id", "?"), k))
    if a.get("group") not in groups:
        bad.append("apps.json: %s is in unknown group '%s'" % (a.get("id"), a.get("group")))
tr = open(os.path.join(O, "usr/lib/lucid/transfer.py")).read()
ids = {a["id"] for a in apps["apps"]}
for t in re.findall(r'"onetap", "([^"]+)"', tr):
    if t not in ids:
        bad.append("transfer.py: one-tap app '%s' isn't in apps.json" % t)

# ---- search results and What's New "Open" buttons
for f, items in (("search.json", json.load(open(os.path.join(O, "usr/share/lucid/search.json")))["items"]),):
    for it in items:
        prog = first_prog(it.get("cmd", ""))
        if prog and not exists_cmd(prog):
            bad.append("%s: '%s' opens with '%s', which isn't there" % (f, it["name"], prog))
        check_page_refs(it.get("cmd", ""), f + " › " + it["name"])
wn = json.load(open(os.path.join(O, "usr/share/lucid/whats-new.json")))
for g in wn.get("features", []):
    for name, _t, cmd in g.get("items", []):
        if cmd and cmd != "help":
            prog = first_prog(cmd)
            if prog and not exists_cmd(prog):
                bad.append("whats-new.json: '%s' opens with '%s', which isn't there" % (name, prog))
            check_page_refs(cmd, "whats-new.json › " + name)

if bad:
    print("Broken handoffs (%d):" % len(bad))
    for b in sorted(set(bad)):
        print("  ✗ " + b)
    sys.exit(1)
print("Handoff check: every handoff lands somewhere real.")
