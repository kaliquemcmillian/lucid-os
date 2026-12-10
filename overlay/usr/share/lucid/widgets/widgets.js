// Lucid Widgets — shared by the desktop widgets (lucid-widget@lucid desklet)
// and the slide-out widget board (lucid-widgets@lucid extension, Super+W).
const St = imports.gi.St;
const GLib = imports.gi.GLib;
const Gio = imports.gi.Gio;
const Clutter = imports.gi.Clutter;
const Pango = imports.gi.Pango;
const Mainloop = imports.mainloop;
const ByteArray = imports.byteArray;

var KINDS = [
    ["clock", "Clock & weather"],
    ["calendar", "Calendar"],
    ["battery", "Battery"],
    ["notes", "Notes"],
    ["todo", "To-do"],
    ["music", "Music"],
    ["system", "System"],
];
var DEFAULT_BOARD = KINDS.map(k => k[0]);

const CONF_DIR = GLib.build_filenamev([GLib.get_user_config_dir(), "lucid"]);
const CONF = GLib.build_filenamev([CONF_DIR, "widgets.json"]);
const WEATHER = GLib.build_filenamev([GLib.get_user_cache_dir(), "lucid", "weather.json"]);

function readText(path) {
    try {
        let [ok, data] = GLib.file_get_contents(path);
        if (ok) return ByteArray.toString(data);
    } catch (e) {}
    return null;
}

function writeText(path, text) {
    try {
        GLib.mkdir_with_parents(GLib.path_get_dirname(path), 0o755);
        GLib.file_set_contents(path, text);
    } catch (e) { global.logError("lucid widgets: " + e); }
}

var Store = {
    load() {
        let c = {};
        try { c = JSON.parse(readText(CONF) || "{}"); } catch (e) {}
        if (!Array.isArray(c.board)) c.board = DEFAULT_BOARD.slice();
        if (!c.desktop || typeof c.desktop !== "object") c.desktop = {};
        if (typeof c.notes !== "string") c.notes = "";
        if (!Array.isArray(c.todo)) c.todo = [];
        return c;
    },
    save(c) { writeText(CONF, JSON.stringify(c, null, 2)); },
    update(fn) { let c = this.load(); fn(c); this.save(c); return c; },
    reset() {
        let c = this.load();          // notes and to-dos are your content: they stay
        c.board = DEFAULT_BOARD.slice();
        this.save(c);
        return c;
    },
};

function accent() {
    // widgets follow the color of your Lucid style
    try {
        let look = JSON.parse(readText(GLib.build_filenamev([CONF_DIR, "look.json"])) || "{}");
        let styles = JSON.parse(readText("/usr/share/lucid/looks/styles.json") || "{}");
        let sid = look.style || styles.default;
        if (look.accents && look.accents[sid]) return look.accents[sid];
        for (let s of styles.styles || []) if (s.id === sid) return s.accent;
    } catch (e) {}
    return "#8F7BFF";
}

function label(text, style, wrap) {
    let l = new St.Label({text: text || ""});
    if (style) l.set_style(style);
    l.clutter_text.set_ellipsize(wrap ? Pango.EllipsizeMode.NONE : Pango.EllipsizeMode.END);
    if (wrap) l.clutter_text.set_line_wrap(true);
    return l;
}

function button(text, cb, style) {
    let b = new St.Button({label: text, reactive: true, can_focus: true, track_hover: true});
    b.set_style("padding: 4px 10px; border-radius: 8px; background-color: rgba(255,255,255,0.08); color: #ECEAF6;" + (style || ""));
    b.connect("clicked", cb);
    return b;
}

function icon(name, size) {
    return new St.Icon({icon_name: name, icon_size: size || 16, icon_type: St.IconType.SYMBOLIC});
}

function card(title, acc) {
    let box = new St.BoxLayout({vertical: true, reactive: true});
    box.set_style("background-color: rgba(18,16,30,0.86); border: 1px solid rgba(255,255,255,0.07); border-radius: 14px; " +
        "padding: 12px 14px; spacing: 6px; min-width: 300px; color: #ECEAF6;");
    let head = new St.BoxLayout({vertical: false});
    let t = label(title.toUpperCase(), "font-size: 8.5pt; font-weight: bold; letter-spacing: 1px; color: " + acc + ";");
    t.x_expand = true;
    head.add_child(t);
    box.add_child(head);
    return {box, head};
}

function spawnRead(argv, cb) {
    try {
        let p = new Gio.Subprocess({argv, flags: Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE});
        p.init(null);
        p.communicate_utf8_async(null, null, (proc, res) => {
            try { let [, out] = proc.communicate_utf8_finish(res); cb(out || ""); } catch (e) { cb(""); }
        });
    } catch (e) { cb(""); }
}

// ------------------------------------------------------------------ widgets
class Widget {
    constructor(kind, acc) {
        this.kind = kind; this.acc = acc; this.timers = []; this.sigs = [];
        let name = (KINDS.find(k => k[0] === kind) || [kind, kind])[1];
        let c = card(name, acc);
        this.actor = c.box; this.head = c.head;
        this.build();
        this.update();
    }
    every(sec, fn) { this.timers.push(Mainloop.timeout_add_seconds(sec, () => { try { fn(); } catch (e) {} return true; })); }
    destroy() {
        this.timers.forEach(t => GLib.source_remove(t)); this.timers = [];
        this.sigs.forEach(([o, id]) => { try { o.disconnect(id); } catch (e) {} }); this.sigs = [];
        if (this.actor) this.actor.destroy();
        this.actor = null;
    }
    build() {}
    update() {}
}

class Clock extends Widget {
    build() {
        this.time = label("", "font-size: 30pt; font-weight: 300;");
        this.date = label("", "font-size: 10pt; color: #A9A4C7;");
        this.wrow = new St.BoxLayout({vertical: false, style: "spacing: 8px; padding-top: 4px;"});
        this.wicon = icon("weather-overcast-symbolic", 26);
        this.wtemp = label("…", "font-size: 16pt; font-weight: bold;");
        this.wtext = label("Getting the weather…", "font-size: 9pt; color: #A9A4C7;", true);
        let col = new St.BoxLayout({vertical: true});
        col.add_child(this.wtemp); col.add_child(this.wtext);
        this.wrow.add_child(this.wicon); this.wrow.add_child(col);
        this.actor.add_child(this.time); this.actor.add_child(this.date); this.actor.add_child(this.wrow);
        this.every(1, () => this.tick());
        this.every(60 * 30, () => this.weather(true));
        this.weather(false);
        this.pulse = 0;
    }
    tick() {
        let now = GLib.DateTime.new_now_local();
        this.time.set_text(now.format("%l:%M %p").trim());
        this.date.set_text(now.format("%A, %B %e").replace(/\s+/g, " "));
        if (this.loading) { this.pulse++; this.wicon.set_opacity(this.pulse % 2 ? 110 : 255); }
    }
    update() { this.tick(); }
    weather(force) {
        this.loading = true;
        spawnRead(["/usr/local/bin/lucid-weather"].concat(force ? ["--refresh"] : []), () => {
            this.loading = false; this.wicon.set_opacity(255);
            let w = null;
            try { w = JSON.parse(readText(WEATHER) || "null"); } catch (e) {}
            if (!w || !w.ok) {
                this.wtemp.set_text("—");
                this.wtext.set_text(w && w.error ? w.error : "Weather needs the internet.");
                return;
            }
            this.wicon.icon_name = w.icon || "weather-overcast-symbolic";
            this.wtemp.set_text(Math.round(w.temp) + "°" + w.unit);
            this.wtext.set_text(w.text + " · H " + Math.round(w.high) + "° L " + Math.round(w.low) + "°\n" + (w.place || ""));
        });
    }
}

class Calendar extends Widget {
    build() {
        this.offset = 0;
        let nav = new St.BoxLayout({vertical: false, style: "spacing: 6px;"});
        this.title = label("", "font-size: 11pt; font-weight: bold;");
        this.title.x_expand = true;
        nav.add_child(this.title);
        nav.add_child(button("‹", () => { this.offset--; this.update(); }));
        nav.add_child(button("Today", () => { this.offset = 0; this.update(); }));
        nav.add_child(button("›", () => { this.offset++; this.update(); }));
        this.grid = new St.BoxLayout({vertical: true, style: "spacing: 2px;"});
        this.actor.add_child(nav); this.actor.add_child(this.grid);
        this.every(60, () => { if (this.offset === 0) this.update(); });
    }
    update() {
        this.grid.destroy_all_children();
        let now = GLib.DateTime.new_now_local();
        let first = GLib.DateTime.new_local(now.get_year(), now.get_month(), 1, 0, 0, 0).add_months(this.offset);
        this.title.set_text(first.format("%B %Y"));
        let row = new St.BoxLayout({vertical: false});
        for (let d of ["S", "M", "T", "W", "T", "F", "S"])
            row.add_child(label(d, "min-width: 38px; text-align: center; font-size: 8.5pt; color: #8C86AE;"));
        this.grid.add_child(row);
        let start = first.get_day_of_week() % 7;          // Sunday first
        let days = GLib.Date.get_days_in_month(first.get_month(), first.get_year());
        let n = 0;
        row = new St.BoxLayout({vertical: false});
        for (let i = 0; i < start; i++, n++) row.add_child(label("", "min-width: 38px;"));
        for (let d = 1; d <= days; d++, n++) {
            if (n && n % 7 === 0) { this.grid.add_child(row); row = new St.BoxLayout({vertical: false}); }
            let today = this.offset === 0 && d === now.get_day_of_month();
            row.add_child(label(String(d), "min-width: 38px; text-align: center; padding: 3px 0; border-radius: 8px; font-size: 9.5pt;" +
                (today ? "background-color: " + this.acc + "; color: #0F0D1F; font-weight: bold;" : "")));
        }
        this.grid.add_child(row);
    }
}

class Battery extends Widget {
    build() {
        this.big = label("", "font-size: 22pt; font-weight: bold;");
        this.sub = label("", "font-size: 9pt; color: #A9A4C7;", true);
        this.bar = new St.Bin({style: "height: 8px; border-radius: 4px; background-color: rgba(255,255,255,0.10);", x_expand: true});
        this.fill = new St.Bin({style: "height: 8px; border-radius: 4px;"});
        this.bar.set_child(this.fill); this.fill.x_align = Clutter.ActorAlign.START;
        this.actor.add_child(this.big); this.actor.add_child(this.bar); this.actor.add_child(this.sub);
        this.every(20, () => this.update());
    }
    update() {
        let bat = null;
        try {
            let dir = Gio.File.new_for_path("/sys/class/power_supply");
            let en = dir.enumerate_children("standard::name", 0, null), info;
            while ((info = en.next_file(null)) !== null) {
                let p = "/sys/class/power_supply/" + info.get_name();
                if ((readText(p + "/type") || "").trim() === "Battery") { bat = p; break; }
            }
        } catch (e) {}
        if (!bat) {
            this.big.set_text("Plugged in"); this.sub.set_text("This computer has no battery."); this.bar.hide(); return;
        }
        this.bar.show();
        let pct = parseInt(readText(bat + "/capacity") || "0");
        let st = (readText(bat + "/status") || "").trim();
        let nowE = parseFloat(readText(bat + "/energy_now") || readText(bat + "/charge_now") || "0");
        let fullE = parseFloat(readText(bat + "/energy_full") || readText(bat + "/charge_full") || "0");
        let rate = parseFloat(readText(bat + "/power_now") || readText(bat + "/current_now") || "0");
        this.big.set_text(pct + "%");
        let col = pct <= 15 ? "#F87171" : pct <= 30 ? "#FBBF77" : this.acc;
        let w = Math.max(6, Math.round(272 * pct / 100));
        this.fill.set_style("height: 8px; border-radius: 4px; width: " + w + "px; background-color: " + col + ";");
        let left = "";
        if (rate > 0) {
            let h = st === "Charging" ? (fullE - nowE) / rate : nowE / rate;
            if (isFinite(h) && h > 0 && h < 48) left = Math.floor(h) + " h " + Math.round((h % 1) * 60) + " min";
        }
        this.sub.set_text(st === "Charging" ? "Charging" + (left ? " · full in " + left : "") :
            st === "Full" ? "Full · plugged in" : st === "Not charging" ? "Plugged in, not charging" :
            (left ? left + " left" : "On battery"));
    }
}

class Notes extends Widget {
    build() {
        this.entry = new St.Entry({hint_text: "Write a note…", can_focus: true, x_expand: true});
        this.entry.set_style("min-height: 120px; border-radius: 10px; padding: 8px; background-color: rgba(255,255,255,0.06); color: #ECEAF6;");
        let ct = this.entry.clutter_text;
        ct.set_single_line_mode(false); ct.set_activatable(false); ct.set_line_wrap(true);
        ct.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR);
        this.entry.set_text(Store.load().notes);
        this.saveId = 0;
        this.sigs.push([ct, ct.connect("text-changed", () => {
            if (this.saveId) GLib.source_remove(this.saveId);
            this.saveId = Mainloop.timeout_add(600, () => { this.saveId = 0; let t = this.entry.get_text(); Store.update(c => c.notes = t); return false; });
        })]);
        this.actor.add_child(this.entry);
        this.actor.add_child(label("Saved as you type.", "font-size: 8pt; color: #8C86AE;"));
    }
    destroy() { if (this.saveId) { GLib.source_remove(this.saveId); let t = this.entry.get_text(); Store.update(c => c.notes = t); } super.destroy(); }
}

class Todo extends Widget {
    build() {
        this.list = new St.BoxLayout({vertical: true, style: "spacing: 4px;"});
        let add = new St.BoxLayout({vertical: false, style: "spacing: 6px;"});
        this.entry = new St.Entry({hint_text: "Add a task and press Enter", can_focus: true, x_expand: true});
        this.entry.set_style("border-radius: 8px; padding: 5px 8px; background-color: rgba(255,255,255,0.06); color: #ECEAF6;");
        this.sigs.push([this.entry.clutter_text, this.entry.clutter_text.connect("activate", () => this.add())]);
        add.add_child(this.entry); add.add_child(button("Add", () => this.add()));
        this.actor.add_child(this.list); this.actor.add_child(add);
    }
    add() {
        let t = this.entry.get_text().trim();
        if (!t) return;
        Store.update(c => c.todo.push({text: t, done: false}));
        this.entry.set_text(""); this.update();
    }
    update() {
        this.list.destroy_all_children();
        let items = Store.load().todo;
        if (!items.length) this.list.add_child(label("Nothing to do yet.", "font-size: 9pt; color: #8C86AE;"));
        items.forEach((it, i) => {
            let row = new St.BoxLayout({vertical: false, style: "spacing: 8px;", reactive: true});
            let box = button(it.done ? "✓" : " ", () => { Store.update(c => c.todo[i].done = !c.todo[i].done); this.update(); },
                "min-width: 18px; padding: 0 4px;" + (it.done ? "background-color: " + this.acc + "; color: #0F0D1F;" : ""));
            let l = label(it.text, "font-size: 10pt;" + (it.done ? "color: #6E6890; text-decoration: line-through;" : ""), true);
            l.x_expand = true; l.y_align = Clutter.ActorAlign.CENTER;
            let del = button("×", () => { Store.update(c => c.todo.splice(i, 1)); this.update(); }, "padding: 0 8px;");
            row.add_child(box); row.add_child(l); row.add_child(del);
            this.list.add_child(row);
        });
    }
}

class Music extends Widget {
    build() {
        this.title = label("Nothing playing", "font-size: 11pt; font-weight: bold;");
        this.artist = label("Play music in any app and it shows here.", "font-size: 9pt; color: #A9A4C7;", true);
        let ctr = new St.BoxLayout({vertical: false, style: "spacing: 8px; padding-top: 4px;"});
        this.prev = button("⏮", () => this.call("Previous"));
        this.play = button("▶", () => this.call("PlayPause"), "min-width: 40px;");
        this.next = button("⏭", () => this.call("Next"));
        ctr.add_child(this.prev); ctr.add_child(this.play); ctr.add_child(this.next);
        this.actor.add_child(this.title); this.actor.add_child(this.artist); this.actor.add_child(ctr);
        this.player = null;
        this.every(2, () => this.update());
    }
    players() {
        try {
            let r = Gio.DBus.session.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                null, null, Gio.DBusCallFlags.NONE, 500, null);
            return r.deep_unpack()[0].filter(n => n.startsWith("org.mpris.MediaPlayer2."));
        } catch (e) { return []; }
    }
    prop(name, p) {
        try {
            let r = Gio.DBus.session.call_sync(name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "Get",
                new GLib.Variant("(ss)", ["org.mpris.MediaPlayer2.Player", p]), null, Gio.DBusCallFlags.NONE, 500, null);
            return r.recursiveUnpack()[0];
        } catch (e) { return null; }
    }
    call(m) {
        if (!this.player) return;
        Gio.DBus.session.call(this.player, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", m, null, null,
            Gio.DBusCallFlags.NONE, 1000, null, () => Mainloop.timeout_add(300, () => { this.update(); return false; }));
    }
    update() {
        let names = this.players();
        let pick = null, playing = null;
        for (let n of names) {
            let st = this.prop(n, "PlaybackStatus");
            if (st === "Playing") { playing = n; break; }
            if (!pick) pick = n;
        }
        this.player = playing || pick;
        if (!this.player) {
            this.title.set_text("Nothing playing"); this.artist.set_text("Play music in any app and it shows here.");
            this.play.label = "▶"; return;
        }
        let md = this.prop(this.player, "Metadata") || {};
        let st = this.prop(this.player, "PlaybackStatus");
        let artist = md["xesam:artist"];
        if (Array.isArray(artist)) artist = artist.join(", ");
        this.title.set_text(md["xesam:title"] || "Unknown song");
        this.artist.set_text(artist || this.player.replace("org.mpris.MediaPlayer2.", "").split(".")[0]);
        this.play.label = st === "Playing" ? "⏸" : "▶";
    }
}

class System extends Widget {
    build() {
        this.rows = {};
        for (let [k, t] of [["cpu", "Processor"], ["mem", "Memory"], ["disk", "Storage"], ["net", "Internet"]]) {
            let r = new St.BoxLayout({vertical: false});
            let a = label(t, "font-size: 9.5pt; color: #A9A4C7;"); a.x_expand = true;
            let b = label("—", "font-size: 10pt; font-weight: bold;");
            r.add_child(a); r.add_child(b); this.actor.add_child(r); this.rows[k] = b;
        }
        this.prevCpu = null; this.prevNet = null;
        this.every(2, () => this.update());
    }
    update() {
        let st = (readText("/proc/stat") || "").split("\n")[0].trim().split(/\s+/).slice(1).map(Number);
        if (st.length > 4) {
            let tot = st.slice(0, 8).reduce((a, b) => a + b, 0), idle = st[3] + st[4];
            if (this.prevCpu) {
                let dt = tot - this.prevCpu[0];
                this.rows.cpu.set_text(dt > 0 ? Math.round(100 * (1 - (idle - this.prevCpu[1]) / dt)) + "%" : "—");
            }
            this.prevCpu = [tot, idle];
        }
        let m = readText("/proc/meminfo") || "";
        let tot = parseInt((m.match(/MemTotal:\s+(\d+)/) || [0, 0])[1]), av = parseInt((m.match(/MemAvailable:\s+(\d+)/) || [0, 0])[1]);
        if (tot) this.rows.mem.set_text(((tot - av) / 1048576).toFixed(1) + " / " + (tot / 1048576).toFixed(1) + " GB");
        try {
            let info = Gio.File.new_for_path("/").query_filesystem_info("filesystem::size,filesystem::free", null);
            let size = info.get_attribute_uint64("filesystem::size"), free = info.get_attribute_uint64("filesystem::free");
            this.rows.disk.set_text(Math.round(free / 1e9) + " GB free of " + Math.round(size / 1e9));
        } catch (e) {}
        let rx = 0, tx = 0;
        for (let line of (readText("/proc/net/dev") || "").split("\n").slice(2)) {
            let [n, rest] = line.split(":");
            if (!rest || n.trim() === "lo") continue;
            let f = rest.trim().split(/\s+/).map(Number);
            rx += f[0]; tx += f[8];
        }
        let now = GLib.get_monotonic_time() / 1e6;
        if (this.prevNet) {
            let dt = Math.max(now - this.prevNet[2], 0.1);
            let down = (rx - this.prevNet[0]) * 8 / dt / 1e6, up = (tx - this.prevNet[1]) * 8 / dt / 1e6;
            this.rows.net.set_text("↓ " + down.toFixed(1) + "  ↑ " + up.toFixed(1) + " Mbps");
        }
        this.prevNet = [rx, tx, now];
    }
}

var CLASSES = {clock: Clock, calendar: Calendar, battery: Battery, notes: Notes, todo: Todo, music: Music, system: System};

function make(kind, acc) {
    let C = CLASSES[kind];
    return C ? new C(kind, acc || accent()) : null;
}
