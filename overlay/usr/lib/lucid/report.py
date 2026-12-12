"""Lucid problem reports — builds a short report and opens it as an email to Lucid support.

Nothing is sent by itself: the person sees the email and presses Send.
"""
import json, os, platform, shutil, subprocess, urllib.parse

SUPPORT = "support@kaliquemcmillianproductions.com"
HW = "/var/lib/lucid/hardware.json"
BUILD = "/etc/lucid/build"
MAX_URL_BODY = 1800   # email links get cut off past this in many apps


def _read(p):
    try:
        with open(p) as f:
            return f.read()
    except OSError:
        return ""


def computer_summary():
    lines = []
    b = dict(l.strip().split("=", 1) for l in _read(BUILD).splitlines() if "=" in l)
    lines.append("Lucid %s (build %s)" % (b.get("version", "1.0.0"), b.get("build", "unknown")))
    try:
        h = json.load(open(HW))
        m = h.get("machine", {})
        lines.append("Computer: %s %s%s" % (m.get("vendor", ""), m.get("model", ""), " (laptop)" if m.get("laptop") else ""))
        lines.append("Processor: %s" % h.get("cpu", {}).get("name", ""))
        lines.append("Memory: %s GB" % h.get("ram_gb", "?"))
        for g in h.get("gpus", []):
            kind = "eGPU" if g.get("external") else ("built-in" if g.get("integrated") else "card")
            lines.append("Graphics (%s): %s, driver %s" % (kind, g.get("name", ""), g.get("driver") or "none"))
    except Exception:
        pass
    lines.append("System: kernel %s" % platform.release())
    return "\n".join(l for l in lines if l.strip())


def build(title, problems=(), crashes=(), note="", details=""):
    """problems: dicts with title/detail; crashes: dicts with name/count."""
    subject = "Lucid problem report: " + title
    parts = []
    if note:
        parts.append(note)
    if problems:
        parts.append("Problems Lucid couldn't fix on its own:")
        for p in problems:
            parts.append("- %s%s" % (p.get("title", ""), (" — " + p["detail"]) if p.get("detail") else ""))
    if crashes:
        parts.append("Programs that crashed recently:")
        for c in crashes:
            parts.append("- %s (%s time%s)" % (c.get("name", "?"), c.get("count", 1), "" if c.get("count", 1) == 1 else "s"))
    parts.append("")
    parts.append(computer_summary())
    if details:
        parts.append("")
        parts.append("Details:")
        parts.append(details.strip())
    parts.append("")
    parts.append("(Feel free to add anything else about what happened above this line.)")
    return subject, "\n".join(parts)


def _mail_app():
    try:
        r = subprocess.run(["xdg-mime", "query", "default", "x-scheme-handler/mailto"], capture_output=True, text=True, timeout=5)
        return r.stdout.strip()
    except Exception:
        return ""


def send(subject, body):
    """Open the report as a ready-to-send email: the email app if one is set up, otherwise Gmail in the browser.
    Returns how it was opened ("app" or "web")."""
    short = body if len(body) <= MAX_URL_BODY else body[:MAX_URL_BODY] + "\n…(shortened)"
    if _mail_app():
        url = "mailto:%s?subject=%s&body=%s" % (SUPPORT, urllib.parse.quote(subject), urllib.parse.quote(short))
        how = "app"
    else:
        url = "https://mail.google.com/mail/?view=cm&fs=1&to=%s&su=%s&body=%s" % (
            SUPPORT, urllib.parse.quote(subject), urllib.parse.quote(short))
        how = "web"
    subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return how


def copy(body):
    for cmd in (["xclip", "-selection", "clipboard"], ["xsel", "-ib"], ["wl-copy"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=body, text=True, timeout=5)
                return True
            except Exception:
                pass
    return False
