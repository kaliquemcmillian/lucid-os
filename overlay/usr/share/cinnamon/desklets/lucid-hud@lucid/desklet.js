// Lucid HUD — the clocks, readouts and launchers that make each Lucid style.
// Which widget this instance shows comes from ~/.config/lucid/hud.json (written by lucid-look).
const St = imports.gi.St;
const GLib = imports.gi.GLib;
const Gio = imports.gi.Gio;
const Cinnamon = imports.gi.Cinnamon;
const Clutter = imports.gi.Clutter;
const Desklet = imports.ui.desklet;
const Main = imports.ui.main;
const Pango = imports.gi.Pango;

function noEllipsize(a) {
    if (a instanceof St.Label) { a.clutter_text.set_ellipsize(Pango.EllipsizeMode.NONE); a.clutter_text.set_line_wrap(false); }
    for (let c of a.get_children()) noEllipsize(c);
}

function readText(path) {
    try {
        let [ok, data] = GLib.file_get_contents(path);
        if (ok) return imports.byteArray.toString(data);
    } catch (e) {}
    return null;
}

function readInt(path) {
    let t = readText(path);
    let n = t === null ? NaN : parseInt(t.trim());
    return isNaN(n) ? null : n;
}

function hwmonTemp(names) {
    try {
        let dir = Gio.File.new_for_path("/sys/class/hwmon");
        let en = dir.enumerate_children("standard::name", 0, null);
        let info;
        while ((info = en.next_file(null)) !== null) {
            let p = "/sys/class/hwmon/" + info.get_name();
            let n = readText(p + "/name");
            if (n && names.indexOf(n.trim()) >= 0) {
                let v = readInt(p + "/temp1_input");
                if (v !== null) return Math.round(v / 1000);
            }
        }
    } catch (e) {}
    return null;
}

function gpuBusy() {
    for (let i = 0; i < 6; i++) {
        let v = readInt("/sys/class/drm/card" + i + "/device/gpu_busy_percent");
        if (v !== null) return v;
    }
    return null;
}

function memory() {
    let t = readText("/proc/meminfo");
    if (!t) return null;
    let tot = parseInt((t.match(/MemTotal:\s+(\d+)/) || [0, 0])[1]);
    let av = parseInt((t.match(/MemAvailable:\s+(\d+)/) || [0, 0])[1]);
    return {used: (tot - av) / 1048576, total: tot / 1048576};
}

function online() {
    try {
        let dir = Gio.File.new_for_path("/sys/class/net");
        let en = dir.enumerate_children("standard::name", 0, null);
        let info;
        while ((info = en.next_file(null)) !== null) {
            let n = info.get_name();
            if (n === "lo") continue;
            if (n.startsWith("virbr") || n.startsWith("docker") || n.startsWith("veth")) continue;
            let s = readText("/sys/class/net/" + n + "/operstate");
            let c = readText("/sys/class/net/" + n + "/carrier");
            if (s && s.trim() === "up") return true;
            if (s && s.trim() === "unknown" && c && c.trim() === "1") return true;
        }
    } catch (e) {}
    return false;
}

class LucidHud extends Desklet.Desklet {
    constructor(metadata, desklet_id) {
        super(metadata, desklet_id);
        this.id = String(desklet_id);
        let cfg = {};
        let raw = readText(GLib.get_home_dir() + "/.config/lucid/hud.json");
        try { cfg = JSON.parse(raw).items[this.id] || {}; } catch (e) {}
        this.mode = cfg.mode || "stats";
        this.anchor = cfg.anchor || "top-right";
        this.cfg = cfg;
        this.lastCpu = null;
        this.labels = {};
        this.ifc = new Gio.Settings({schema_id: "org.cinnamon.desktop.interface"});
        this.root = new St.BoxLayout({vertical: true, style_class: "lucid-hud", reactive: true});
        this.setContent(this.root);
        this.build();
        noEllipsize(this.root);
        this.tick();
        this.timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 2, () => { this.tick(); return true; });
        this.posTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 400, () => { this.place(); this.posTimer = 0; return false; });
        this.wsId = global.display.connect("workareas-changed", () => this.place());
    }

    // ---- building blocks
    kv(box, key, id, vertical) {
        let row = new St.BoxLayout({vertical: !!vertical, style: vertical ? "spacing: 2px;" : "spacing: 18px;"});
        let k = new St.Label({text: key, style_class: "lucid-hud-k"});
        let v = new St.Label({text: "—", style_class: "lucid-hud-v"});
        if (!vertical) { k.set_x_expand(true); }
        row.add_child(k); row.add_child(v);
        box.add_child(row);
        this.labels[id] = v;
        return row;
    }

    bar(box, id) {
        let track = new St.Bin({style_class: "lucid-hud-bar", style: "width: 160px; height: 3px;", x_align: St.Align.START});
        let fill = new St.Bin({style_class: "lucid-hud-fill", style: "width: 0px; height: 3px;"});
        track.set_child(fill);
        box.add_child(track);
        this.labels[id] = fill;
    }

    launchers(limit) {
        let favs = new Gio.Settings({schema_id: "org.cinnamon"}).get_strv("favorite-apps");
        let sys = Cinnamon.AppSystem.get_default();
        let out = [];
        for (let id of favs) {
            let app = sys.lookup_app(id);
            if (app) out.push(app);
            if (out.length >= limit) break;
        }
        return out;
    }

    appButton(app, size, cls) {
        let b = new St.Button({style_class: cls, reactive: true, can_focus: true});
        b.set_child(app.create_icon_texture(size));
        b.connect("clicked", () => app.activate());
        return b;
    }

    openMenu() {
        try {
            let am = imports.ui.appletManager;
            let spaces = am.getRunningInstancesForUuid("lucid-menu@lucid");
            if (spaces && spaces.length) { spaces[0].sheet.toggle(); return; }
            let menus = am.getRunningInstancesForUuid("menu@cinnamon.org");
            if (menus && menus.length) { menus[0].menu.toggle(); return; }
        } catch (e) {}
        Util.spawnCommandLine("lucid-settings");
    }

    fontStyle(pt) {
        let f = (this.cfg && this.cfg.font) ? "font-family: '" + this.cfg.font.replace(/'/g, "") + "'; " : "";
        return f + "font-size: " + pt + "pt;";
    }

    build() {
        let m = this.mode, r = this.root;
        if (m === "stats" || m === "stats-mini") {
            let card = new St.BoxLayout({vertical: true, style_class: "lucid-hud-card", style: "spacing: 8px; min-width: 230px;"});
            card.add_child(new St.Label({text: m === "stats" ? "PERFORMANCE" : "SYSTEM", style_class: "lucid-hud-k lucid-hud-acc"}));
            this.kv(card, "GPU", "gpu"); this.bar(card, "gpubar");
            this.kv(card, "CPU", "cpu"); this.bar(card, "cpubar");
            this.kv(card, "MEMORY", "mem");
            if (m === "stats") this.kv(card, "NETWORK", "net");
            r.add_child(card);
        } else if (m === "stats-line") {
            let line = new St.BoxLayout({style: "spacing: 26px;"});
            for (let [k, id] of [["GPU", "gpu"], ["CPU", "cpu"], ["RAM", "mem"], ["NET", "net"]]) this.kv(line, k, id);
            this.labels.clock = new St.Label({text: "", style_class: "lucid-hud-v", style: "font-size: 13pt;"});
            line.add_child(this.labels.clock);
            r.add_child(line);
        } else if (m === "clock") {
            this.labels.clock = new St.Label({text: "", style_class: "lucid-hud-big", style: "font-size: 42pt;"});
            this.labels.date = new St.Label({text: "", style_class: "lucid-hud-k lucid-hud-acc"});
            this.labels.clock.set_x_align(Clutter.ActorAlign.END);
            this.labels.date.set_x_align(Clutter.ActorAlign.END);
            r.add_child(this.labels.clock); r.add_child(this.labels.date);
        } else if (m === "clockstats") {
            let card = new St.BoxLayout({vertical: true, style_class: "lucid-hud-card", style: "spacing: 6px; min-width: 200px;"});
            this.labels.clock = new St.Label({text: "", style_class: "lucid-hud-big"});
            card.add_child(this.labels.clock);
            for (let [k, id] of [["GPU", "gpu"], ["CPU", "cpu"], ["NET", "net"], ["MEMORY", "mem"]]) this.kv(card, k, id);
            r.add_child(card);
        } else if (m === "vclock") {
            let col = new St.BoxLayout({vertical: true, style: "spacing: 14px;"});
            this.kv(col, "GPU", "gpu", true); this.kv(col, "CPU", "cpu", true);
            this.labels.clock = new St.Label({text: "", style_class: "lucid-hud-big", style: "font-size: 36pt; text-align: center;"});
            col.add_child(this.labels.clock);
            this.kv(col, "NET", "net", true);
            r.add_child(col);
        } else if (m === "ticker") {
            let line = new St.BoxLayout({style_class: "lucid-hud-ticker", style: "spacing: 30px;"});
            let live = new St.Label({text: "● LIVE", style_class: "lucid-hud-k lucid-hud-acc"});
            line.add_child(live);
            for (let [k, id] of [["GPU", "gpu"], ["CPU", "cpu"], ["MEMORY", "mem"], ["NET", "net"]]) this.kv(line, k, id);
            this.labels.date = new St.Label({text: "", style_class: "lucid-hud-k"});
            line.add_child(this.labels.date);
            r.add_child(line);
        } else if (m === "gpu") {
            this.labels.big = new St.Label({text: "—", style_class: "lucid-hud-huge"});
            this.labels.big.set_x_align(Clutter.ActorAlign.END);
            let sub = new St.BoxLayout({style: "spacing: 18px;", x_align: Clutter.ActorAlign.END});
            this.labels.bigk = new St.Label({text: "GPU LOAD", style_class: "lucid-hud-k"});
            sub.add_child(this.labels.bigk);
            this.kv(sub, "TEMP", "gpu");
            this.kv(sub, "CPU", "cpu");
            r.add_child(this.labels.big); r.add_child(sub);
        } else if (m === "grid") {
            let grid = new St.BoxLayout({vertical: true, style: "spacing: 4px;"});
            let apps = this.launchers(5);
            let row = new St.BoxLayout({style: "spacing: 4px;"});
            let home = new St.Button({style_class: "lucid-hud-btn", style: "width: 52px; height: 52px;"});
            home.set_child(new St.Icon({icon_name: "lucid-os", icon_size: 26}));
            home.connect("clicked", () => this.openMenu());
            row.add_child(home);
            let n = 1;
            for (let app of apps) {
                if (n % 3 === 0) { grid.add_child(row); row = new St.BoxLayout({style: "spacing: 4px;"}); }
                let b = this.appButton(app, 26, "lucid-hud-btn");
                b.set_style("width: 52px; height: 52px;");
                row.add_child(b); n++;
            }
            grid.add_child(row);
            r.add_child(grid);
        } else if (m === "artboard") {
            // The look's own art, shown whole in a tall spot (sharp corners). Click it to change your look.
            let W = 240, H = 360;
            try {
                let [fmt, iw, ih] = imports.gi.GdkPixbuf.Pixbuf.get_file_info(this.cfg.art || "");
                if (iw && ih) H = Math.round(W * ih / iw);
            } catch (e) {}
            let card = new St.BoxLayout({vertical: true, style: "spacing: 10px;"});
            let art = new St.Button({reactive: true, style: "width: " + W + "px; height: " + H + "px; border: 1px solid rgba(255,255,255,0.14); " +
                "background-image: url(\"" + (this.cfg.art || "") + "\"); background-size: " + W + "px " + H + "px; border-radius: 0;"});
            art.connect("clicked", () => Util.spawnCommandLine("lucid-your-look"));
            card.add_child(art);
            if (this.cfg.clock) {
                this.labels.clock = new St.Label({text: "", style_class: "lucid-hud-big", style: this.fontStyle(34)});
                this.labels.date = new St.Label({text: "", style_class: "lucid-hud-k lucid-hud-acc"});
                card.add_child(this.labels.clock); card.add_child(this.labels.date);
            }
            r.add_child(card);
        } else if (m === "bigclock") {
            this.labels.clock = new St.Label({text: "", style_class: "lucid-hud-big", style: this.fontStyle(96) + " text-align: center;"});
            this.labels.date = new St.Label({text: "", style_class: "lucid-hud-k lucid-hud-acc", style: "text-align: center;"});
            this.labels.clock.set_x_align(Clutter.ActorAlign.CENTER);
            this.labels.date.set_x_align(Clutter.ActorAlign.CENTER);
            r.add_child(this.labels.clock); r.add_child(this.labels.date);
        } else if (m === "arc") {
            let W = 300;
            let area = new St.Widget({style: "width: " + W + "px; height: " + W + "px;"});
            let apps = this.launchers(6);
            let R = 205;
            apps.forEach((app, i) => {
                let ang = (10 + i * (70 / Math.max(1, apps.length - 1))) * Math.PI / 180;
                let b = this.appButton(app, 22, "lucid-hud-orb");
                b.set_style("width: 46px; height: 46px;");
                b.set_position(Math.round(R * Math.cos(ang)) - 23 + 10, W - Math.round(R * Math.sin(ang)) - 23 - 10);
                area.add_child(b);
            });
            let core = new St.Button({style_class: "lucid-hud-orb", style: "width: 96px; height: 96px;"});
            core.set_child(new St.Icon({icon_name: "lucid-os", icon_size: 40}));
            core.connect("clicked", () => this.openMenu());
            core.set_position(14, W - 110);
            area.add_child(core);
            r.add_child(area);
        }
    }

    // ---- live values
    cpuPercent() {
        let t = readText("/proc/stat");
        if (!t) return null;
        let f = t.split("\n")[0].trim().split(/\s+/).slice(1).map(Number);
        let idle = f[3] + (f[4] || 0), total = f.reduce((a, b) => a + b, 0);
        let pct = null;
        if (this.lastCpu) {
            let dt = total - this.lastCpu[1], di = idle - this.lastCpu[0];
            if (dt > 0) pct = Math.round(100 * (1 - di / dt));
        }
        this.lastCpu = [idle, total];
        return pct;
    }

    tick() {
        let L = this.labels;
        let gT = hwmonTemp(["amdgpu", "nouveau", "radeon", "i915", "xe"]);
        let cT = hwmonTemp(["k10temp", "coretemp", "zenpower", "cpu_thermal", "acpitz"]);
        let gB = gpuBusy(), cP = this.cpuPercent(), mem = memory();
        let fmt = (temp, pct) => (temp !== null ? temp + "°" : "") + (temp !== null && pct !== null ? " · " : "") + (pct !== null ? pct + "%" : "") || "—";
        if (L.gpu) L.gpu.set_text(fmt(gT, gB) || "—");
        if (L.cpu) L.cpu.set_text(fmt(cT, cP) || "—");
        if (L.mem && mem) L.mem.set_text(mem.used.toFixed(1) + " / " + Math.round(mem.total) + " GB");
        if (L.net) L.net.set_text(online() ? "ONLINE" : "OFFLINE");
        if (L.gpubar) L.gpubar.set_style("width: " + Math.round(1.6 * (gB || 0)) + "px; height: 3px;");
        if (L.cpubar) L.cpubar.set_style("width: " + Math.round(1.6 * (cP || 0)) + "px; height: 3px;");
        if (L.big) L.big.set_text(gB !== null ? gB + "%" : (cP !== null ? cP + "%" : "—"));
        if (L.bigk) L.bigk.set_text(gB !== null ? "GPU LOAD" : "CPU LOAD");
        let now = GLib.DateTime.new_now_local();
        let h24 = this.ifc.get_boolean("clock-use-24h");
        if (L.clock) L.clock.set_text(this.mode === "vclock" ? now.format(h24 ? "%H\n%M" : "%I\n%M").replace(/^0/, "") : now.format(h24 ? "%H:%M" : "%-I:%M"));
        if (L.date) L.date.set_text(now.format("%A · %d %b").toUpperCase());
    }

    place() {
        try {
            let ws = global.workspace_manager.get_active_workspace();
            let mon = Main.layoutManager.primaryIndex;
            let wa = ws.get_work_area_for_monitor(mon);
            let [w, h] = this.actor.get_size();
            let M = 24, x = wa.x + M, y = wa.y + M;
            let a = this.anchor;
            if (a.indexOf("right") >= 0) x = wa.x + wa.width - w - M;
            if (a.indexOf("bottom") >= 0) y = wa.y + wa.height - h - M;
            if (a === "center-right") y = wa.y + Math.round((wa.height - h) / 2);
            if (a === "center") { x = wa.x + Math.round((wa.width - w) / 2); y = wa.y + Math.round((wa.height - h) / 2); }
            if (this.mode === "arc") { x = wa.x; y = wa.y + wa.height - h; }
            if (this.mode === "ticker") { x = wa.x; y = wa.y + wa.height - h; this.root.get_children()[0].set_width(wa.width); }
            this.actor.set_position(Math.round(x), Math.round(y));
        } catch (e) { global.logError("lucid-hud: " + e); }
    }

    on_desklet_removed() {
        if (this.timer) GLib.source_remove(this.timer);
        if (this.posTimer) GLib.source_remove(this.posTimer);
        if (this.wsId) global.display.disconnect(this.wsId);
    }
}

const Util = imports.misc.util;

function main(metadata, desklet_id) {
    return new LucidHud(metadata, desklet_id);
}
