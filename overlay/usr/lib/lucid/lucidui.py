"""Shared look and helpers for Lucid OS apps (GTK 4 + libadwaita)."""
import json, os, subprocess, threading

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

HW = "/var/lib/lucid/hardware.json"

CSS = b"""
window, .background { background-color: #0F0D1F; color: #ECEAF6; }
headerbar { background-color: #0F0D1F; box-shadow: none; border-bottom: 1px solid rgba(143,123,255,0.14); }
.lucid-title { font-family: Inter; font-size: 16.5pt; font-weight: 700; letter-spacing: 0.2px; }
.lucid-sub { color: #A9A4C7; font-size: 9.75pt; }
.lucid-card { background-color: #17142E; border: 1px solid rgba(143,123,255,0.16); border-radius: 14px; padding: 12px 14px; }
.lucid-card:hover { border-color: rgba(143,123,255,0.36); }
.lucid-card.selected { border-color: #8F7BFF; background-color: #1E1A3D; }
.lucid-big { font-size: 11.25pt; font-weight: 600; }
.lucid-ok { color: #6EE7B7; }
.lucid-warn { color: #FBBF77; }
.lucid-bad { color: #F87171; }
.lucid-accent { color: #B3A6FF; }
button.lucid-primary { background: #8F7BFF; color: #0F0D1F; font-weight: 700; border-radius: 12px; padding: 8px 18px; }
button.lucid-primary:hover { background: #A493FF; }
button.lucid-ghost { background: rgba(143,123,255,0.10); color: #ECEAF6; border-radius: 12px; padding: 8px 16px; }
button.lucid-ghost:hover { background: rgba(143,123,255,0.20); }
.lucid-bubble-me { background-color: #8F7BFF; color: #0F0D1F; border-radius: 16px 16px 4px 16px; padding: 10px 14px; }
.lucid-bubble-ai { background-color: #1E1A3D; color: #ECEAF6; border-radius: 16px 16px 16px 4px; padding: 10px 14px; }
entry, textview { border-radius: 12px; }
progressbar trough { min-height: 6px; border-radius: 99px; background-color: rgba(143,123,255,0.14); }
progressbar progress { min-height: 6px; border-radius: 99px; background-color: #8F7BFF; }
"""


def _crash_hook(etype, value, tb):
    """A Lucid app hit an error: keep a note and offer a one-click report to Lucid support."""
    import sys, traceback
    text = "".join(traceback.format_exception(etype, value, tb))
    sys.stderr.write(text)
    app = os.path.basename(sys.argv[0])
    try:
        d = os.path.join(GLib.get_user_state_dir(), "lucid", "crashes")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s-%d.txt" % (app, int(GLib.get_real_time() / 1e6))), "w") as f:
            f.write(text)
    except Exception:
        pass
    try:
        import report
        dlg = Adw.AlertDialog(heading="%s hit a problem" % app.replace("lucid-", "Lucid ").replace("-", " ").title(),
                              body="Send a report to Lucid support so it can be fixed? You'll see the email before it's sent.")
        dlg.add_response("no", "Not now"); dlg.add_response("send", "Send report")
        dlg.set_response_appearance("send", Adw.ResponseAppearance.SUGGESTED)
        def resp(_d, r):
            if r == "send":
                s, b = report.build("%s crashed" % app, note="A Lucid app stopped with an error.", details=text[-1200:])
                report.send(s, b)
        dlg.connect("response", resp)
        app_obj = Gtk.Application.get_default()
        win = app_obj.get_active_window() if app_obj else None
        dlg.present(win)
    except Exception:
        pass


def accent():
    """The color of the Lucid style you picked, so every part of Lucid matches."""
    try:
        look = json.load(open(os.path.join(GLib.get_user_config_dir(), "lucid", "look.json")))
    except Exception:
        look = {}
    try:
        styles = json.load(open("/usr/share/lucid/looks/styles.json"))
        sid = look.get("style") or styles.get("default")
        if look.get("accents", {}).get(sid):
            return look["accents"][sid]
        for st in styles.get("styles", []):
            if st["id"] == sid:
                return st["accent"]
    except Exception:
        pass
    return "#8F7BFF"


def _rgb(hx):
    hx = hx.lstrip("#")
    return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))


def themed_css(css):
    """Swap Lucid's base violet for the color of your style."""
    if isinstance(css, bytes):
        css = css.decode()
    acc = accent()
    r, g, b = _rgb(acc)
    lr, lg, lb = (min(255, int(c + (255 - c) * 0.18)) for c in (r, g, b))
    css = css.replace("#8F7BFF", acc).replace("#8f7bff", acc).replace("143,123,255", "%d,%d,%d" % (r, g, b))
    css = css.replace("#A493FF", "#%02X%02X%02X" % (lr, lg, lb)).replace("#B3A6FF", "#%02X%02X%02X" % (lr, lg, lb))
    return css.encode()


def setup_style():
    import sys
    sys.excepthook = _crash_hook
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    prov = Gtk.CssProvider()
    prov.load_from_data(themed_css(CSS))
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov,
                                              Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)


def hardware():
    try:
        with open(HW) as f:
            return json.load(f)
    except Exception:
        try:
            out = subprocess.run(["/usr/local/sbin/lucid-hwprobe", "--print"], capture_output=True, text=True, timeout=30).stdout
            return json.loads(out)
        except Exception:
            return {"gpus": [], "plan": {}, "cpu": {}, "ram_gb": 0, "machine": {}}


def label(text, cls=None, wrap=True, xalign=0.0, markup=False):
    l = Gtk.Label(xalign=xalign)
    if markup:
        l.set_markup(text)
    else:
        l.set_text(text)
    l.set_wrap(wrap)
    if cls:
        for c in cls.split():
            l.add_css_class(c)
    return l


def button(text, primary=False, cb=None):
    b = Gtk.Button(label=text)
    b.add_css_class("lucid-primary" if primary else "lucid-ghost")
    if cb:
        b.connect("clicked", lambda *_: cb())
    return b


def card(*children, spacing=8):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    box.add_css_class("lucid-card")
    for c in children:
        box.append(c)
    return box


def run_bg(fn, done=None):
    """Run fn() in a thread; call done(result) back on the UI thread."""
    def work():
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001
            r = e
        if done:
            GLib.idle_add(lambda: (done(r), False)[1])
    threading.Thread(target=work, daemon=True).start()


def root_run(args, timeout=1800):
    """Run a Lucid helper as admin (one password prompt from the system)."""
    p = subprocess.run(["pkexec"] + args, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()


def settings_path(app):
    d = os.path.join(GLib.get_user_config_dir(), "lucid")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, app + ".json")


def load_settings(app, defaults):
    """User's own settings first; defaults fill anything missing (and are kept for Reset)."""
    s = dict(defaults)
    try:
        with open(settings_path(app)) as f:
            s.update(json.load(f))
    except Exception:
        pass
    return s


def save_settings(app, s):
    with open(settings_path(app), "w") as f:
        json.dump(s, f, indent=2)


def reset_settings(app):
    try:
        os.remove(settings_path(app))
    except FileNotFoundError:
        pass


def window(app, title, w=760, h=620):
    win = Adw.ApplicationWindow(application=app, title=title)
    win.set_default_size(w, h)
    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    tv.add_top_bar(hb)
    win.set_content(tv)
    return win, tv, hb


# ---------------------------------------------------------------- display screens: style + wallpaper
DISPLAY_STYLES = [("cinema", "Cinema"), ("console", "Console"), ("gallery", "Gallery")]


def display_style():
    """Which look the Display screens use (Super+P and Settings > Display). Cinema unless you picked another."""
    try:
        with open(os.path.join(GLib.get_user_config_dir(), "lucid", "look.json")) as f:
            v = json.load(f).get("display_style", "cinema")
        return v if v in [k for k, _ in DISPLAY_STYLES] else "cinema"
    except Exception:
        return "cinema"


def set_display_style(v):
    p = os.path.join(GLib.get_user_config_dir(), "lucid", "look.json")
    try:
        with open(p) as f:
            d = json.load(f)
    except Exception:
        d = {}
    d["display_style"] = v
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        json.dump(d, f, indent=2)


def wallpaper_path():
    """The current desktop picture (a file path), or Lucid's default."""
    try:
        r = subprocess.run(["gsettings", "get", "org.cinnamon.desktop.background", "picture-uri"],
                           capture_output=True, text=True, timeout=5)
        uri = r.stdout.strip().strip("'")
        if uri.startswith("file://"):
            from urllib.parse import unquote
            path = unquote(uri[7:])
            if os.path.isfile(path):
                return path
    except Exception:
        pass
    return "/usr/share/backgrounds/lucid/lucid-default.jpg"


def wallpaper_picture(width=None, height=None):
    """A Gtk.Picture of the wallpaper that fills its box (cropped, never stretched)."""
    pic = Gtk.Picture.new_for_filename(wallpaper_path())
    try:
        pic.set_content_fit(Gtk.ContentFit.COVER)
    except Exception:
        pic.set_keep_aspect_ratio(False)
    pic.set_can_shrink(True)
    if width or height:
        pic.set_size_request(width or -1, height or -1)
    return pic


def look_get(key, default=None):
    try:
        with open(os.path.join(GLib.get_user_config_dir(), "lucid", "look.json")) as f:
            return json.load(f).get(key, default)
    except Exception:
        return default


def look_set(key, value):
    p = os.path.join(GLib.get_user_config_dir(), "lucid", "look.json")
    try:
        with open(p) as f:
            d = json.load(f)
    except Exception:
        d = {}
    d[key] = value
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".new", "w") as f:
        json.dump(d, f, indent=1)
    os.replace(p + ".new", p)


# ---- Speed choices kept per person (Settings › System › Speed)
def ram_gb():
    try:
        with open("/proc/meminfo") as f:
            return int(f.readline().split()[1]) / 1048576
    except Exception:
        return 8


def speed_get(key, default=None):
    try:
        with open(os.path.join(GLib.get_user_config_dir(), "lucid", "speed.json")) as f:
            v = json.load(f).get(key)
            if v is not None:
                return v
    except Exception:
        pass
    if key == "keep_ready":
        return ram_gb() >= 12  # keep Settings and Welcome ready on computers with plenty of memory
    return default


def speed_set(key, value):
    p = os.path.join(GLib.get_user_config_dir(), "lucid", "speed.json")
    try:
        with open(p) as f:
            d = json.load(f)
    except Exception:
        d = {}
    d[key] = value
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".new", "w") as f:
        json.dump(d, f, indent=1)
    os.replace(p + ".new", p)


# ----------------------------------------------------------------- privacy choices (Setup › Privacy, Settings › Privacy & security)
PRIVACY = os.path.join(os.path.expanduser("~"), ".config", "lucid", "privacy.json")


def privacy_get():
    try:
        with open(PRIVACY) as f:
            return json.load(f)
    except Exception:
        return {}


def privacy_set(key, value):
    d = privacy_get()
    d[key] = value
    os.makedirs(os.path.dirname(PRIVACY), exist_ok=True)
    with open(PRIVACY + ".tmp", "w") as f:
        json.dump(d, f, indent=1)
    os.replace(PRIVACY + ".tmp", PRIVACY)
