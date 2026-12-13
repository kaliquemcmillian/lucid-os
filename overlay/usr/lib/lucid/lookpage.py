"""Your Look — pick a style, its color and your sounds. Used by Welcome and the Your Look app."""
import json, os, shutil, subprocess

from lucidui import Gdk, GLib, Gtk, run_bg, label, button, card

LOOK = "/usr/local/bin/lucid-look"
THUMBS = "/usr/share/lucid/looks/thumbs"
STYLES = "/usr/share/lucid/looks/styles.json"
# Kalique McMillian's art in Lucid is sold only on his own website
ART_SHOP = "https://kaliquemcmillianproductions.com/#art"
EVENT_NAMES = [
    ("desktop-login", "Startup"), ("desktop-logout", "Log out"), ("message-new-instant", "Notification"),
    ("dialog-warning", "Warning"), ("dialog-error", "Error"), ("audio-volume-change", "Volume"),
    ("device-added", "Plug in a device"), ("device-removed", "Remove a device"), ("power-plug", "Charger plugged in"),
    ("power-unplug", "Charger unplugged"), ("complete", "Task done"), ("screen-capture", "Screenshot"),
]

CSS = b"""
.look-card { background-color: #15122B; border: 1px solid rgba(143,123,255,0.16); border-radius: 12px; padding: 8px; }
.look-card:hover { border-color: rgba(143,123,255,0.45); }
.look-card.selected { border: 2px solid #8F7BFF; }
.look-thumb { border-radius: 8px; }
.look-tag { color: #8F7BFF; font-size: 7.5pt; font-weight: 700; letter-spacing: 1px; }
.swatch { min-width: 30px; min-height: 30px; border-radius: 99px; padding: 0; border: 2px solid transparent; }
.swatch.on { border-color: #FFFFFF; }
.look-busy { color: #A9A4C7; }
switch { background-color: rgba(255,255,255,0.14); border-radius: 99px; min-width: 44px; min-height: 24px; }
switch:checked { background-color: #8F7BFF; }
switch slider { background-color: #ECEAF6; border-radius: 99px; min-width: 20px; min-height: 20px; margin: 2px; }
"""


def status():
    r = subprocess.run([LOOK, "status"], capture_output=True, text=True)
    return json.loads(r.stdout)


def play(path):
    for cmd in (["pw-play", path], ["paplay", path], ["canberra-gtk-play", "-f", path]):
        if shutil.which(cmd[0]):
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return


class LookPage(Gtk.Box):
    def __init__(self, window_getter, sections=("look", "sizes", "sounds")):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        only_sizes = tuple(sections) == ("sizes",)
        self.win = window_getter
        prov = Gtk.CssProvider()
        prov.load_from_data(__import__('lucidui').themed_css(CSS))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2)
        self.st = status()
        self.cards, self.swatches = {}, []
        self.busy = False
        self.refreshing = False

        head = Gtk.Box(spacing=12)
        head.append(label("Sizes" if only_sizes else "Your Look", "lucid-title", wrap=False))
        self.spin = Gtk.Spinner()
        head.append(self.spin)
        self.msg = label("", "look-busy")
        head.append(self.msg)
        self.append(head)
        self.append(label("Make Lucid fit you: how big Lucid itself is, and how much fits on your screen. Change them anytime in Settings."
                          if only_sizes else
                          "Pick a style and a color. You can change both anytime in Settings › Personalization, "
                          "and Lucid remembers your choice.", "lucid-sub"))

        # styles
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, min_children_per_line=2,
                           column_spacing=12, row_spacing=12, homogeneous=True)
        for s in self.st["styles"]:
            b = Gtk.Button()
            b.add_css_class("flat")
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            col.add_css_class("look-card")
            pic = Gtk.Picture.new_for_filename(os.path.join(THUMBS, s["id"] + ".jpg"))
            pic.set_can_shrink(True)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_size_request(200, 112)
            pic.add_css_class("look-thumb")
            col.append(pic)
            row = Gtk.Box(spacing=6)
            row.append(label(s["name"], "lucid-big", wrap=False))
            if s["id"] == self.st.get("default"):
                row.append(label("DEFAULT", "look-tag", wrap=False))
            col.append(row)
            b.set_child(col)
            b.connect("clicked", lambda w, sid=s["id"]: self.pick_style(sid))
            flow.append(b)
            self.cards[s["id"]] = col
        if "look" in sections:
            self.append(flow)

        # colors
        self.color_title = label("", "lucid-big")
        crow = Gtk.Box(spacing=10)
        for hx in self.st["presets"]:
            sw = Gtk.Button()
            sw.add_css_class("swatch")
            p = Gtk.CssProvider()
            p.load_from_data(("button { background: %s; }" % hx).encode())
            sw.get_style_context().add_provider(p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 3)
            sw.connect("clicked", lambda w, h=hx: self.set_color(h))
            sw.hex = hx
            crow.append(sw)
            self.swatches.append(sw)
        crow.append(button("Custom color…", cb=self.custom_color))
        crow.append(Gtk.Box(hexpand=True))
        crow.append(button("Reset", cb=lambda: self.run([LOOK, "color-reset"])))
        colors = card(self.color_title, label("Each style keeps its own color.", "lucid-sub"), crow)
        if "look" in sections:
            self.append(colors)

        # the art behind the look: who made it, and where to get it
        try:
            self.abouts = {x["id"]: (x.get("about", ""), x.get("art_look", False)) for x in json.load(open(STYLES))["styles"]}
        except Exception:
            self.abouts = {}
        self.art_title = label("", "lucid-big")
        self.art_sub = label("", "lucid-sub")
        arow = Gtk.Box(spacing=10)
        arow.append(label("Art by Kalique McMillian. Every piece in Lucid carries his signature.", "lucid-sub"))
        arow.append(Gtk.Box(hexpand=True))
        get = button("Get this art", primary=True, cb=self.open_shop)
        get.set_tooltip_text("Prints and downloads of Lucid's art are sold only on Kalique McMillian's website")
        arow.append(get)
        self.art_card = card(self.art_title, self.art_sub, arow)
        if "look" in sections:
            self.append(self.art_card)

        # size
        ls, ss = self.lucid_size_card(), self.size_card()
        if "sizes" in sections:
            self.append(ls)
            self.append(ss)

        # sounds
        snd = self.sound_card()
        if "sounds" in sections:
            self.append(snd)
        self.refresh()

    # ---------- size
    def lucid_size_card(self):
        st = self.st
        cur = st.get("lucid_size", 100)
        self.lsize_val = label("%d%%" % cur, "lucid-big", wrap=False)
        top = Gtk.Box(spacing=8)
        top.append(label("Lucid size", "lucid-big", wrap=False))
        top.append(Gtk.Box(hexpand=True))
        top.append(self.lsize_val)
        adj = Gtk.Adjustment(value=cur, lower=st.get("lucid_size_min", 80), upper=st.get("lucid_size_max", 130),
                             step_increment=5, page_increment=5)
        self.lsize_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj, draw_value=False, hexpand=True)
        for v, t in ((80, "Smaller"), (100, "Normal"), (130, "Bigger")):
            self.lsize_scale.add_mark(v, Gtk.PositionType.BOTTOM, t)
        for v in (90, 110, 120):
            self.lsize_scale.add_mark(v, Gtk.PositionType.BOTTOM, None)
        self.lsize_timer = None
        self.lsize_scale.connect("value-changed", self.on_lsize)
        row = Gtk.Box(spacing=10)
        row.append(self.lsize_scale)
        row.append(button("Reset", cb=self.lsize_reset))
        return card(top, label("The size of Lucid itself: text, title bars, the top panel and buttons. Stays sharp.", "lucid-sub"), row)

    def on_lsize(self, sc):
        v = int(round(sc.get_value() / 5.0) * 5)
        if abs(sc.get_value() - v) > 0.01:
            sc.set_value(v)
            return
        self.lsize_val.set_text("%d%%" % v)
        if self.refreshing:
            return
        if self.lsize_timer:
            GLib.source_remove(self.lsize_timer)
        self.lsize_timer = GLib.timeout_add(500, self.lsize_apply, v)

    def lsize_apply(self, v):
        self.lsize_timer = None
        if self.busy:
            self.lsize_timer = GLib.timeout_add(400, self.lsize_apply, v)
            return False
        self.run([LOOK, "lucid-size", str(v)])
        return False

    def lsize_reset(self):
        self.refreshing = True
        self.lsize_scale.set_value(100)
        self.lsize_val.set_text("100%")
        self.refreshing = False
        self.run([LOOK, "lucid-size-reset"])

    def size_card(self):
        st = self.st
        self.size_val = label("%d%%" % st.get("size", 100), "lucid-big", wrap=False)
        top = Gtk.Box(spacing=8)
        top.append(label("Screen size", "lucid-big", wrap=False))
        top.append(Gtk.Box(hexpand=True))
        top.append(self.size_val)
        adj = Gtk.Adjustment(value=st.get("size", 100), lower=st.get("size_min", 70), upper=st.get("size_max", 125),
                             step_increment=5, page_increment=5)
        self.size_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj, draw_value=False, hexpand=True)
        for v, t in ((70, "Smaller"), (100, "Normal"), (125, "Bigger")):
            self.size_scale.add_mark(v, Gtk.PositionType.BOTTOM, t)
        for v in (80, 90, 110):
            self.size_scale.add_mark(v, Gtk.PositionType.BOTTOM, None)
        self.size_timer = None
        self.size_scale.connect("value-changed", self.on_size)
        row = Gtk.Box(spacing=10)
        row.append(self.size_scale)
        row.append(button("Reset", cb=self.size_reset))
        return card(top, label("Makes everything on the screen smaller or bigger, like Windows' scale setting. "
                               "Smaller fits more windows side by side.", "lucid-sub"), row)

    def on_size(self, sc):
        v = int(round(sc.get_value() / 5.0) * 5)
        if abs(sc.get_value() - v) > 0.01:
            sc.set_value(v)
            return
        self.size_val.set_text("%d%%" % v)
        if self.refreshing:
            return
        if self.size_timer:
            GLib.source_remove(self.size_timer)
        self.size_timer = GLib.timeout_add(500, self.size_apply, v)

    def size_apply(self, v):
        self.size_timer = None
        if self.busy:
            self.size_timer = GLib.timeout_add(400, self.size_apply, v)
            return False
        self.size_try(v)
        return False

    def size_try(self, v):
        """Show the new size, then ask to keep it. If nobody answers in 15 seconds it goes back."""
        old = self.st.get("size", 100)
        if v == old:
            return
        self.busy = True
        self.spin.start(); self.msg.set_text("Changing the size…")

        def work():
            return subprocess.run([LOOK, "size", str(v), "--try"], capture_output=True, text=True, timeout=30)

        def done(r):
            self.busy = False
            self.spin.stop(); self.msg.set_text("")
            if isinstance(r, Exception) or r.returncode != 0:
                self.msg.set_text("That size didn't work on this screen.")
                self.size_set_ui(old)
                return
            self.size_confirm(v, old)
        run_bg(work, done)

    def size_confirm(self, v, old):
        from lucidui import Adw
        left = [15]
        dlg = Adw.AlertDialog(heading="Keep this size?", body="Going back in 15 seconds.")
        dlg.add_response("back", "Go back"); dlg.add_response("keep", "Keep it")
        dlg.set_response_appearance("keep", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("keep"); dlg.set_close_response("back")
        state = {"t": None, "done": False}

        def tick():
            left[0] -= 1
            if left[0] <= 0:
                state["t"] = None
                dlg.close()
                return False
            dlg.set_body("Going back in %d seconds." % left[0])
            return True

        def resp(_d, r):
            if state["done"]:
                return
            state["done"] = True
            if state["t"]:
                GLib.source_remove(state["t"]); state["t"] = None
            self.run([LOOK, "size", str(v if r == "keep" else old)])
            if r != "keep":
                self.size_set_ui(old)
        dlg.connect("response", resp)
        state["t"] = GLib.timeout_add(1000, tick)
        dlg.present(self.win())

    def size_set_ui(self, v):
        self.refreshing = True
        self.size_scale.set_value(v)
        self.size_val.set_text("%d%%" % v)
        self.refreshing = False

    def size_reset(self):
        self.size_set_ui(self.st.get("size_default", 100))
        self.run([LOOK, "size-reset"])

    # ---------- sounds
    def sound_card(self):
        names = [("match", "Match my style")] + [(s["id"], s["name"]) for s in self.st["styles"]] + [("off", "Off")]
        self.sound_ids = [n[0] for n in names]
        dd = Gtk.DropDown.new_from_strings([n[1] for n in names])
        cur = self.st["sounds"]["set"]
        dd.set_selected(self.sound_ids.index(cur) if cur in self.sound_ids else 0)
        dd.connect("notify::selected", lambda w, *_: None if self.refreshing else self.run([LOOK, "sounds", self.sound_ids[w.get_selected()]]))
        top = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        col.append(label("Sounds", "lucid-big"))
        col.append(label("Each style has its own sound set. Play any of them with any style, use your own sounds, or turn them off.", "lucid-sub"))
        top.append(col)
        dd.set_valign(Gtk.Align.CENTER)
        top.append(dd)
        grid = Gtk.Grid(column_spacing=10, row_spacing=6)
        self.sw_rows = {}
        for i, (ev, nm) in enumerate(EVENT_NAMES):
            grid.attach(label(nm, wrap=False), 0, i, 1, 1)
            p = Gtk.Button(icon_name="media-playback-start-symbolic")
            p.add_css_class("flat")
            p.set_tooltip_text("Play")
            p.connect("clicked", lambda w, e=ev: play(os.path.expanduser("~/.local/share/sounds/lucid-user/stereo/") +
                                                       next((f for f in os.listdir(os.path.expanduser("~/.local/share/sounds/lucid-user/stereo"))
                                                             if f.startswith(e + ".")), e + ".oga")))
            grid.attach(p, 1, i, 1, 1)
            sw = Gtk.Switch(valign=Gtk.Align.CENTER)
            sw.connect("state-set", lambda w, on, e=ev: (None if self.refreshing else self.run([LOOK, "sound", e, "on" if on else "off"]), False)[1])
            grid.attach(sw, 2, i, 1, 1)
            own = button("Use my own…", cb=lambda e=ev: self.own_sound(e))
            grid.attach(own, 3, i, 1, 1)
            rs = button("Reset", cb=lambda e=ev: self.run([LOOK, "sound", e, "reset"]))
            grid.attach(rs, 4, i, 1, 1)
            mine = label("", "lucid-sub", wrap=False)
            grid.attach(mine, 5, i, 1, 1)
            self.sw_rows[ev] = (sw, mine)
        exp = Gtk.Expander(label="Each sound")
        exp.set_child(grid)
        return card(top, exp)

    def own_sound(self, ev):
        dlg = Gtk.FileDialog(title="Pick a sound")
        f = Gtk.FileFilter()
        f.set_name("Sounds")
        for pat in ("*.wav", "*.ogg", "*.oga", "*.mp3", "*.flac", "*.m4a", "*.aac", "*.opus"):
            f.add_pattern(pat)
        filters = Gio_list(f)
        dlg.set_filters(filters)

        def done(d, res):
            try:
                file = d.open_finish(res)
            except GLib.Error:
                return
            if file:
                self.run([LOOK, "sound", ev, file.get_path()])
        dlg.open(self.win(), None, done)

    # ---------- styles + colors
    def pick_style(self, sid):
        self.run([LOOK, "apply", sid])

    def set_color(self, hx):
        self.run([LOOK, "color", hx])

    def custom_color(self):
        dlg = Gtk.ColorDialog(title="Pick any color", with_alpha=False)
        rgba = Gdk.RGBA()
        rgba.parse(self.current_accent())

        def done(d, res):
            try:
                c = d.choose_rgba_finish(res)
            except GLib.Error:
                return
            self.set_color("#%02X%02X%02X" % (round(c.red * 255), round(c.green * 255), round(c.blue * 255)))
        dlg.choose_rgba(self.win(), rgba, None, done)

    def current_accent(self):
        return self.st["accent"]

    def run(self, args):
        if self.busy:
            return
        self.busy = True
        self.spin.start()
        self.msg.set_text("Changing your look…" if args[1] in ("apply", "color", "color-reset") else
                          "Changing the size…" if "size" in args[1] else "Updating sounds…")

        def work():
            r = subprocess.run(args, capture_output=True, text=True, timeout=120)
            return r

        def done(r):
            self.busy = False
            self.spin.stop()
            if isinstance(r, Exception) or r.returncode != 0:
                self.msg.set_text("That didn't work: " + (str(r) if isinstance(r, Exception) else (r.stderr.strip().splitlines() or ["unknown error"])[-1]))
            else:
                self.msg.set_text("")
            self.st = status()
            self.refresh()
        run_bg(work, done)

    def open_shop(self):
        from gi.repository import Gio
        try:
            Gio.AppInfo.launch_default_for_uri(ART_SHOP, None)
        except Exception:
            subprocess.Popen(["xdg-open", ART_SHOP], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def refresh(self):
        sid = self.st["style"]
        about, is_art = getattr(self, "abouts", {}).get(sid, ("", False))
        if hasattr(self, "art_card"):
            self.art_card.set_visible(bool(is_art))
            self.art_title.set_text(self.st["name"])
            self.art_sub.set_text(about)
        for k, c in self.cards.items():
            (c.add_css_class if k == sid else c.remove_css_class)("selected")
        self.color_title.set_text("Color for " + self.st["name"])
        acc = self.st["accent"].upper()
        for sw in self.swatches:
            (sw.add_css_class if sw.hex.upper() == acc else sw.remove_css_class)("on")
        snd = self.st["sounds"]
        self.refreshing = True
        if hasattr(self, "lsize_scale") and self.lsize_timer is None:
            self.lsize_scale.set_value(self.st.get("lucid_size", 100))
            self.lsize_val.set_text("%d%%" % self.st.get("lucid_size", 100))
        if hasattr(self, "size_scale") and self.size_timer is None:
            self.size_scale.set_value(self.st.get("size", 100))
            self.size_val.set_text("%d%%" % self.st.get("size", 100))
        for ev, (sw, mine) in self.sw_rows.items():
            on = snd["set"] != "off" and ev not in snd["off"]
            sw.set_active(on)
            sw.set_state(on)
            mine.set_text("Your sound" if ev in snd.get("custom", {}) else "")
        self.refreshing = False


def Gio_list(f):
    from gi.repository import Gio
    store = Gio.ListStore.new(Gtk.FileFilter)
    store.append(f)
    return store
