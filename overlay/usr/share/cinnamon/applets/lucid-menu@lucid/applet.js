// Lucid's menus. Lucid Spaces (below) for every look, and each art look's own start menu (ArtSheet).
// Lucid Spaces — Lucid's own menu. A wide sheet rises from the panel with Lucid's three sides
// side by side: Create, Play and Everyday. Search and your recent work sit on the left; Lucid's
// quick actions and power on the right. Super (or Super+S) opens it; typing searches right away.
const Applet = imports.ui.applet;
const Main = imports.ui.main;
const St = imports.gi.St;
const Clutter = imports.gi.Clutter;
const Cinnamon = imports.gi.Cinnamon;
const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const Util = imports.misc.util;
const Mainloop = imports.mainloop;
const AppFavorites = imports.ui.appFavorites;
const DocInfo = imports.misc.docInfo;

const appsys = Cinnamon.AppSystem.get_default();
const CFG = GLib.build_filenamev([GLib.get_user_config_dir(), "lucid", "look.json"]);
const KEY = "Super_L::Super_R::<Super>s";

// Which space an app belongs to, from the categories it says it has.
const CREATE = ["AudioVideo", "Audio", "Video", "Graphics", "2DGraphics", "3DGraphics", "Photography", "Recorder",
                "AudioVideoEditing", "Music", "Midi", "Mixer", "Sequencer", "Publishing", "RasterGraphics", "VectorGraphics", "Development"];
const PLAY = ["Game", "Emulator"];
const PLAYERS = ["vlc", "mpv", "totem", "rhythmbox", "celluloid", "spotify", "kodi", "plex", "steam", "lutris", "heroic", "lucid-games", "lucid-gamemode"];

function readJSON(p) {
    try { return JSON.parse(imports.byteArray.toString(GLib.file_get_contents(p)[1])); } catch (e) { return null; }
}

// Everything in Lucid you can search for (built every Lucid build by tools/make-search-index.py).
let _lucidIndex = null;
function lucidIndex() {
    if (_lucidIndex === null) {
        let d = readJSON("/usr/share/lucid/search.json");
        _lucidIndex = (d && d.items) ? d.items.filter(it => /^(lucid-[a-z-]+|gnome-software|steam|timeshift-launcher|nemo)( |$)/.test(it.cmd || "")) : [];
    }
    return _lucidIndex;
}

// Notification history, newest first (written by lucid-notify-log; re-read only when it changes).
let _notes = [], _notesStamp = -1;
function notifications() {
    let f = Gio.File.new_for_path(GLib.build_filenamev([GLib.get_user_data_dir(), "lucid", "notifications.json"]));
    try {
        let stamp = f.query_info("time::modified", 0, null).get_attribute_uint64("time::modified");
        if (stamp !== _notesStamp) { _notesStamp = stamp; _notes = readJSON(f.get_path()) || []; }
    } catch (e) { _notes = []; _notesStamp = -1; }
    return _notes;
}

function ago(t) {
    let d = Date.now() / 1000 - (t || 0);
    if (d < 60) return "just now";
    if (d < 3600) return Math.floor(d / 60) + " min ago";
    if (d < 86400) return Math.floor(d / 3600) + " h ago";
    return Math.floor(d / 86400) + " d ago";
}

// Settings › Personalization › See-through menu: glass with a soft shadow (default), or solid.
function sheetStyle() {
    let solid = (readJSON(CFG) || {}).menu_solid === true;
    return solid
        ? "background-color: rgb(20,17,40); border: 1px solid rgba(255,255,255,0.12); border-radius: 22px; padding: 20px; spacing: 22px;"
        : "background-color: rgba(20,17,40,0.95); border: 1px solid rgba(255,255,255,0.10); border-radius: 22px; " +
          "padding: 20px; spacing: 22px; box-shadow: 0 20px 60px rgba(0,0,0,0.55);";
}

function accent() {
    let look = readJSON(CFG) || {}, styles = readJSON("/usr/share/lucid/looks/styles.json");
    let sid = look.style || (styles && styles.default);
    if (look.accents && look.accents[sid]) return look.accents[sid];
    if (styles) for (let s of styles.styles) if (s.id === sid) return s.accent;
    return "#8F7BFF";
}

function spaceOf(app) {
    let info = app.get_app_info();
    let id = (app.get_id() || "").toLowerCase();
    if (id.startsWith("lucid-")) return "lucid";
    let cats = (info && info.get_categories ? info.get_categories() || "" : "").split(";");
    if (/resolve|kdenlive|obs|craft|krita|blender|shotcut|audacity|handbrake|gimp|inkscape|darktable/.test(id)) return "create";
    if (PLAYERS.some(p => id.includes(p))) return "play";
    if (cats.some(c => c === "Viewer" || c === "Office" || c === "Scanning" || c === "DiscBurning" || c === "Settings" || c === "System")) return "everyday";
    if (cats.some(c => PLAY.includes(c))) return "play";
    if (cats.some(c => CREATE.includes(c))) return "create";
    return "everyday";
}

function greeting() {
    let h = new Date().getHours();
    return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

let _iface = null;
function animations() {
    // Settings › Personalization › Animations
    try {
        if (!_iface) _iface = new Gio.Settings({schema_id: "org.cinnamon.desktop.interface"});
        return _iface.get_boolean("enable-animations");
    } catch (e) { return true; }
}

class Sheet {
    constructor(applet) {
        this.applet = applet;
        this.open = false;
        this.built = false;
    }

    build() {
        let acc = this.acc = accent();
        this.actor = new St.BoxLayout({vertical: false, reactive: true, can_focus: true,
            style: sheetStyle()});

        // left: search, you, continue
        let left = new St.BoxLayout({vertical: true, x_expand: false, style: "spacing: 14px; width: 220px; min-width: 220px;"});
        this.search = new St.Entry({hint_text: "Search", can_focus: true, track_hover: true,
            style: "border-radius: 12px; padding: 9px 12px; background-color: rgba(255,255,255,0.06); " +
                   "border: 1px solid " + acc + "; color: #ECEAF6; caret-color: " + acc + ";"});
        this.search.clutter_text.connect("text-changed", () => this.filter());
        this.search.clutter_text.connect("activate", () => {
            if (this.results && this.results[0]) this.launch(this.results[0]);
            else if (this.lucidHits && this.lucidHits[0]) this.openLucid(this.lucidHits[0]);
        });
        left.add_child(this.search);
        let me = new St.BoxLayout({vertical: false, style: "spacing: 10px;"});
        let name = GLib.get_real_name() && GLib.get_real_name() !== "Unknown" ? GLib.get_real_name() : GLib.get_user_name();
        let initial = new St.Label({text: name.charAt(0).toUpperCase(), y_align: Clutter.ActorAlign.CENTER,
            style: "background-color: " + acc + "; color: #0F0D1F; font-weight: 800; border-radius: 99px; width: 34px; height: 34px; text-align: center; padding-top: 7px;"});
        let face = GLib.build_filenamev([GLib.get_home_dir(), ".face"]);
        if (GLib.file_test(face, GLib.FileTest.EXISTS))
            initial = new St.Bin({style: "border-radius: 99px; width: 34px; height: 34px; background-size: cover; background-image: url('" + face + "');"});
        let who = new St.BoxLayout({vertical: true});
        who.add_child(new St.Label({text: name, style: "font-weight: 600; color: #ECEAF6;"}));
        who.add_child(new St.Label({text: greeting(), style: "font-size: 8.5pt; color: #A9A4C7;"}));
        me.add_child(initial); me.add_child(who);
        left.add_child(me);
        left.add_child(this.secLabel("CONTINUE"));
        this.recent = new St.BoxLayout({vertical: true, style: "spacing: 2px;"});
        left.add_child(this.recent);

        // middle: the three spaces (or search results)
        this.spacesBox = new St.BoxLayout({vertical: false, x_expand: true, style: "spacing: 22px;"});
        this.cols = {};
        for (let [key, title] of [["create", "CREATE"], ["play", "PLAY"], ["everyday", "EVERYDAY"]]) {
            let col = new St.BoxLayout({vertical: true, x_expand: false, style: "spacing: 8px;"});
            this.colBoxes = (this.colBoxes || []).concat([col]);
            col.add_child(this.secLabel(title));
            let scroll = new St.ScrollView({x_expand: true, y_expand: true, style_class: "vfade",
                hscrollbar_policy: St.PolicyType.NEVER, vscrollbar_policy: St.PolicyType.AUTOMATIC});
            let grid = new St.Widget({layout_manager: new Clutter.GridLayout({column_spacing: 2, row_spacing: 2}), x_expand: true});
            let holder = new St.BoxLayout({vertical: true, x_expand: true});   // scroll views need a box inside
            holder.add_child(grid);
            scroll.add_actor(holder);
            col.add_child(scroll);
            this.cols[key] = grid;
            this.spacesBox.add_child(col);
        }
        this.resultsBox = new St.BoxLayout({vertical: true, x_expand: true, visible: false, style: "spacing: 8px;"});
        this.resultsLabel = this.secLabel("RESULTS");
        this.resultsBox.add_child(this.resultsLabel);
        this.resultsGrid = new St.Widget({layout_manager: new Clutter.GridLayout({column_spacing: 2, row_spacing: 2}), x_expand: true});
        let rscroll = new St.ScrollView({x_expand: true, y_expand: true, hscrollbar_policy: St.PolicyType.NEVER, vscrollbar_policy: St.PolicyType.AUTOMATIC});
        let rholder = new St.BoxLayout({vertical: true, x_expand: true});
        rholder.add_child(this.resultsGrid);
        // Lucid results: settings, looks, Welcome pages, features and hotkeys (from /usr/share/lucid/search.json)
        this.lucidLabel = this.secLabel("IN LUCID");
        this.lucidLabel.style = (this.lucidLabel.style || "") + " padding-top: 10px;";
        this.lucidList = new St.BoxLayout({vertical: true, x_expand: true, style: "spacing: 2px;"});
        rholder.add_child(this.lucidLabel);
        rholder.add_child(this.lucidList);
        this.noteLabel = this.secLabel("NOTIFICATIONS");
        this.noteLabel.style = (this.noteLabel.style || "") + " padding-top: 10px;";
        this.noteList = new St.BoxLayout({vertical: true, x_expand: true, style: "spacing: 2px;"});
        rholder.add_child(this.noteLabel);
        rholder.add_child(this.noteList);
        rscroll.add_actor(rholder);
        this.resultsBox.add_child(rscroll);
        this.empty = new St.Label({text: "Nothing found. Try another word.", visible: false, style: "color: #A9A4C7;"});
        this.resultsBox.add_child(this.empty);
        let middle = new St.BoxLayout({vertical: false, x_expand: true});
        middle.add_child(this.spacesBox);
        middle.add_child(this.resultsBox);

        // right: Lucid and power
        let right = new St.BoxLayout({vertical: true, x_expand: false, style: "spacing: 8px; width: 170px; min-width: 170px;"});
        right.add_child(this.secLabel("LUCID"));
        right.add_child(this.chip("Settings", "lucid-settings", () => this.run("lucid-settings")));
        right.add_child(this.chip("Lucid Transfer", "lucid-transfer", () => this.run("lucid-settings --page transfer")));
        right.add_child(this.chip("Task Manager", "lucid-task-manager", () => this.run("lucid-task-manager")));
        right.add_child(this.chip("Assistant", "lucid-assistant", () => this.run("lucid-assistant")));
        right.add_child(new St.Widget({y_expand: true}));
        right.add_child(this.chip("Lock", "system-lock-screen-symbolic", () => this.run("cinnamon-screensaver-command --lock")));
        right.add_child(this.chip("Sign out", "system-log-out-symbolic", () => this.run("cinnamon-session-quit --logout")));
        right.add_child(this.chip("Power", "system-shutdown-symbolic", () => this.run("cinnamon-session-quit --power-off"), true));

        this.actor.add_child(left);
        this.actor.add_child(middle);
        this.actor.add_child(right);
        this.actor.connect("key-press-event", (a, e) => this.onKey(e));
        Main.layoutManager.addChrome(this.actor, {affectsStruts: false, visibleInFullscreen: false});
        this.actor.hide();

        this.apps = [];
        this.docs = DocInfo.getDocManager();
        appsys.connect("installed-changed", () => { this.loadApps(); });
        AppFavorites.getAppFavorites().connect("changed", () => { this.loadApps(); });
        this.loadApps();
        this.built = true;
    }

    secLabel(t) {
        return new St.Label({text: t, style: "color: " + this.acc + "; font-size: 7.5pt; font-weight: 800; letter-spacing: 3px;"});
    }

    chip(text, icon, cb, danger) {
        let b = new St.Button({reactive: true, track_hover: true, can_focus: true, x_expand: true,
            style: "border-radius: 99px; padding: 7px 12px; border: 1px solid " + (danger ? "rgba(255,107,122,0.55)" : "rgba(255,255,255,0.12)") + ";"});
        let row = new St.BoxLayout({style: "spacing: 8px;"});
        let ic = new St.Icon({icon_name: icon, icon_size: 16});
        row.add_child(ic);
        row.add_child(new St.Label({text: text, y_align: Clutter.ActorAlign.CENTER, style: "color: #ECEAF6;"}));
        b.set_child(row);
        b.connect("notify::hover", () => b.set_style(b.get_style().replace(/background-color:[^;]*;/, "") +
            (b.hover ? "background-color: rgba(143,123,255,0.16);" : "")));
        b.connect("clicked", () => { this.hide(); cb(); });
        return b;
    }

    tile(app) {
        let b = new St.Button({reactive: true, track_hover: true, can_focus: true,
            style: "border-radius: 12px; padding: 8px 2px; width: 76px;"});
        let box = new St.BoxLayout({vertical: true, style: "spacing: 6px;"});
        let ic = app.create_icon_texture(40);
        ic.x_align = Clutter.ActorAlign.CENTER;
        box.add_child(ic);
        let lab = new St.Label({text: app.get_name(), x_align: Clutter.ActorAlign.CENTER,
            style: "font-size: 8.5pt; color: #D9D5F2; text-align: center; max-width: 72px;"});
        lab.clutter_text.ellipsize = 3;
        box.add_child(lab);
        b.set_child(box);
        let paint = () => b.set_style("border-radius: 12px; padding: 8px 2px; width: 76px;" +
            (b.hover || b.has_key_focus() ? "background-color: rgba(143,123,255,0.16);" : ""));
        b.connect("notify::hover", paint);
        b.connect("key-focus-in", paint);
        b.connect("key-focus-out", paint);
        b.connect("clicked", () => this.launch(app));
        return b;
    }

    loadApps() {
        let seen = new Set(), list = [];
        for (let info of Gio.AppInfo.get_all()) {
            if (!info.should_show()) continue;
            let app = appsys.lookup_app(info.get_id());
            if (!app || seen.has(app.get_id())) continue;
            seen.add(app.get_id());
            list.push(app);
        }
        let favs = AppFavorites.getAppFavorites().getFavoriteMap ? AppFavorites.getAppFavorites().getFavoriteMap() : {};
        list.sort((a, b) => {
            let fa = favs[a.get_id()] ? 0 : 1, fb = favs[b.get_id()] ? 0 : 1;
            return fa - fb || a.get_name().localeCompare(b.get_name(), undefined, {sensitivity: "base"});
        });
        this.apps = list;
        for (let k in this.cols) this.cols[k].destroy_all_children();
        let n = {create: 0, play: 0, everyday: 0};
        for (let app of list) {
            let s = spaceOf(app);
            if (s === "lucid") s = "everyday";
            let i = n[s]++, per = this.perRow || 3;
            this.cols[s].layout_manager.attach(this.tile(app), i % per, Math.floor(i / per), 1, 1);
        }
    }

    loadRecent() {
        this.recent.destroy_all_children();
        let docs = (this.docs._infosByTimestamp || []).slice(0, 6);
        if (!docs.length) {
            this.recent.add_child(new St.Label({text: "Files you open show up here.", style: "font-size: 8.5pt; color: #A9A4C7;"}));
            return;
        }
        for (let d of docs) {
            let b = new St.Button({reactive: true, track_hover: true, x_expand: true, style: "border-radius: 8px; padding: 5px 6px;"});
            let row = new St.BoxLayout({style: "spacing: 8px;"});
            row.add_child(d.createIcon(16));
            let l = new St.Label({text: d.name, style: "font-size: 9pt; color: #ECEAF6; max-width: 180px;"});
            l.clutter_text.ellipsize = 3;
            row.add_child(l);
            b.set_child(row);
            b.connect("notify::hover", () => b.set_style("border-radius: 8px; padding: 5px 6px;" + (b.hover ? "background-color: rgba(143,123,255,0.14);" : "")));
            b.connect("clicked", () => { this.hide(); try { Gio.app_info_launch_default_for_uri(d.uri, global.create_app_launch_context()); } catch (e) {} });
            this.recent.add_child(b);
        }
    }

    filter() {
        let q = this.search.get_text().trim().toLowerCase();
        if (!q) {
            this.resultsBox.hide(); this.spacesBox.show(); this.results = null;
            return;
        }
        let words = q.split(/\s+/);
        let score = app => {
            let info = app.get_app_info();
            let name = app.get_name().toLowerCase();
            let kw = ((info.get_keywords ? info.get_keywords() : []) || []).join(" ").toLowerCase();
            let desc = (info.get_description() || "").toLowerCase();
            let s = 0;
            for (let w of words) {
                if (name.startsWith(w)) s += 100;
                else if (name.includes(w)) s += 60;
                else if (kw.includes(w)) s += 30;
                else if (desc.includes(w)) s += 10;
                else return 0;
            }
            return s;
        };
        this.results = this.apps.map(a => [score(a), a]).filter(x => x[0] > 0).sort((a, b) => b[0] - a[0]).map(x => x[1]).slice(0, 36);
        this.resultsGrid.destroy_all_children();
        let rp = this.resultsPer || 9;
        this.results.forEach((app, i) => this.resultsGrid.layout_manager.attach(this.tile(app), i % rp, Math.floor(i / rp), 1, 1));
        this.resultsGrid.visible = this.results.length > 0;
        this.resultsLabel.visible = this.results.length > 0;
        // everything else in Lucid
        let norm = t => (t || "").toLowerCase().replace(/[’']/g, "");
        let nwords = words.map(norm);
        let lscore = it => {
            let name = norm(it.name), rest = norm(it.kw + " " + it.sub), s = 0;
            for (let w of nwords) {
                if (name.startsWith(w)) s += 90;
                else if (name.includes(w)) s += 55;
                else if (rest.includes(w)) s += 15;
                else return 0;
            }
            if (it.kind === "settings" || it.kind === "look" || it.kind === "welcome") s += 5;
            return s;
        };
        this.lucidHits = lucidIndex().map(it => [lscore(it), it]).filter(x => x[0] > 0).sort((a, b) => b[0] - a[0]).map(x => x[1]).slice(0, 10);
        this.lucidList.destroy_all_children();
        this.lucidHits.forEach(it => this.lucidList.add_child(this.lucidRow(it)));
        this.lucidLabel.visible = this.lucidHits.length > 0;
        // your notifications (Settings › System › Notifications keeps the history)
        let noteHits = notifications().filter(n => {
            let hay = norm((n.app || "") + " " + (n.title || "") + " " + (n.body || ""));
            return nwords.every(w => hay.includes(w));
        }).slice(0, 5);
        this.noteList.destroy_all_children();
        noteHits.forEach(n => this.noteList.add_child(this.lucidRow({
            name: (n.title || n.app || "Notification").replace(/<[^>]+>/g, ""),
            sub: (n.app ? n.app + " · " : "") + ago(n.t) + (n.body ? " · " + n.body.replace(/<[^>]+>/g, "").replace(/\s+/g, " ") : ""),
            icon: (n.icon && n.icon.indexOf("/") < 0) ? n.icon : "preferences-system-notifications-symbolic",
            argv: ["lucid-settings", "--page", "notifications", "--find", this.search.get_text().trim()]})));
        this.noteLabel.visible = noteHits.length > 0;
        this.empty.visible = this.results.length === 0 && this.lucidHits.length === 0 && noteHits.length === 0;
        this.spacesBox.hide(); this.resultsBox.show();
    }

    lucidRow(it) {
        let b = new St.Button({reactive: true, track_hover: true, can_focus: true, x_expand: true, x_align: Clutter.ActorAlign.FILL,
            style: "border-radius: 10px; padding: 6px 10px;"});
        let box = new St.BoxLayout({vertical: false, style: "spacing: 12px;"});
        let ic = new St.Icon({icon_name: it.icon || "lucid-os", icon_size: 22, y_align: Clutter.ActorAlign.CENTER});
        box.add_child(ic);
        let col = new St.BoxLayout({vertical: true, x_expand: true});
        col.add_child(new St.Label({text: it.name, style: "color: #ECEAF6; font-weight: 600;"}));
        let sub = new St.Label({text: it.sub || "", style: "font-size: 8.5pt; color: #A9A4C7;"});
        sub.clutter_text.ellipsize = 3;
        col.add_child(sub);
        box.add_child(col);
        b.set_child(box);
        let paint = () => b.set_style("border-radius: 10px; padding: 6px 10px;" +
            (b.hover || b.has_key_focus() ? "background-color: rgba(143,123,255,0.16);" : ""));
        b.connect("notify::hover", paint);
        b.connect("key-focus-in", paint);
        b.connect("key-focus-out", paint);
        b.connect("clicked", () => this.openLucid(it));
        return b;
    }

    openLucid(it) {
        this.hide();
        if (it.argv) Util.spawn(it.argv);
        else Util.spawnCommandLine(it.cmd);
    }

    launch(app) {
        this.hide();
        app.open_new_window(-1);
    }

    run(cmd) { Util.spawnCommandLine(cmd); }

    onKey(e) {
        let sym = e.get_key_symbol();
        if (sym === Clutter.KEY_Escape) {
            if (this.search.get_text()) { this.search.set_text(""); return Clutter.EVENT_STOP; }
            this.hide(); return Clutter.EVENT_STOP;
        }
        return Clutter.EVENT_PROPAGATE;
    }

    place() {
        let m = Main.layoutManager.primaryMonitor;
        let panel = this.applet.panel, bottom = !panel || panel.panelPosition !== 0;   // 0 = top
        let ph = panel ? panel.height : 40;
        let h = Math.min(Math.round(m.height * 0.56), 430);
        let w = m.width - 48;
        this.actor.set_size(w, h);
        // as many app tiles per row as fit each space (each tile is 88 px wide)
        let colW = Math.floor((w - 40 - 220 - 170 - 4 * 22 - 2 * 22) / 3);
        let per = Math.max(2, Math.floor(colW / 80));
        this.colBoxes.forEach(c => c.set_width(colW));
        this.resultsBox.set_width(colW * 3 + 2 * 22);
        if (per !== this.perRow) { this.perRow = per; this.loadApps(); }
        this.resultsPer = Math.max(3, Math.floor((colW * 3 + 44) / 80));
        this.fromY = bottom ? m.y + m.height - ph - h - 12 : m.y + ph + 12;
        this.actor.set_position(m.x + 24, this.fromY);
        this.slide = bottom ? 24 : -24;
    }

    show() {
        if (!this.built) this.build();
        if (this.open) return;
        this.open = true;
        this.acc = accent();
        this.search.set_text("");
        this.actor.set_style(sheetStyle());
        this.place();
        this.actor.remove_all_transitions();
        if (animations()) {
            // Draw the menu once into a picture and animate that picture, instead of redrawing
            // every icon, the glass and the shadow on every frame. Smooth on built-in graphics.
            this.actor.set_offscreen_redirect(Clutter.OffscreenRedirect.ALWAYS);
            // Slide with a translation, not the position: moving the position makes Cinnamon
            // recompute the screen's click areas on every frame, which is what made it stutter.
            this.actor.opacity = 0;
            this.actor.translation_y = this.slide;
            this.actor.show();
            this.actor.ease({translation_y: 0, opacity: 255, duration: 180, mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                             onComplete: () => this.actor.set_offscreen_redirect(Clutter.OffscreenRedirect.AUTOMATIC_FOR_OPACITY)});
        } else {
            this.actor.translation_y = 0;
            this.actor.opacity = 255;
            this.actor.show();
        }
        // recent files load after the menu is already on screen
        Mainloop.idle_add(() => { if (this.open) this.loadRecent(); return false; });
        if (Main.pushModal(this.actor)) this.modal = true;
        global.stage.set_key_focus(this.search.clutter_text);
        this.stageId = global.stage.connect("button-press-event", (a, e) => {
            let [x, y] = e.get_coords(), [ax, ay] = this.actor.get_transformed_position(), [w, h] = this.actor.get_transformed_size();
            if (x < ax || x > ax + w || y < ay || y > ay + h) { this.hide(); return Clutter.EVENT_STOP; }
            return Clutter.EVENT_PROPAGATE;
        });
        this.applet.set_applet_tooltip("");
    }

    hide() {
        if (!this.open) return;
        this.open = false;
        if (this.stageId) { global.stage.disconnect(this.stageId); this.stageId = 0; }
        if (this.modal) { Main.popModal(this.actor); this.modal = false; }
        this.actor.remove_all_transitions();
        if (animations())
        {
            this.actor.set_offscreen_redirect(Clutter.OffscreenRedirect.ALWAYS);
            this.actor.ease({opacity: 0, duration: 120, mode: Clutter.AnimationMode.EASE_OUT_QUAD, onComplete: () => {
                this.actor.hide();
                this.actor.set_offscreen_redirect(Clutter.OffscreenRedirect.AUTOMATIC_FOR_OPACITY);
            }});
        }
        else
            this.actor.hide();
    }

    toggle() { this.open ? this.hide() : this.show(); }

    destroy() {
        this.hide();
        if (this.actor) { Main.layoutManager.removeChrome(this.actor); this.actor.destroy(); }
    }
}

// ---------------------------------------------------------------------------------------------
// The look's own menu. Every art look has its own start menu, drawn from its artwork: the art and
// shapes are a picture (looks/menus/<look>/shell.png) and Lucid puts the real apps, search, your
// picture and power exactly where the design says (spec.json). Settings › Personalization ›
// Start menu switches between this and Lucid Spaces.
const MENUS = "/usr/share/lucid/looks/menus";

function currentLook() {
    let look = readJSON(CFG) || {}, styles = readJSON("/usr/share/lucid/looks/styles.json");
    return look.style || (styles && styles.default) || "";
}
function artMenuWanted() {
    let look = readJSON(CFG) || {};
    if (look.menu === "spaces") return null;
    let id = currentLook();
    if (!id || !GLib.file_test(MENUS + "/" + id + "/spec.json", GLib.FileTest.EXISTS)) return null;
    return id;
}
function firstName() {
    let n = GLib.get_real_name();
    if (!n || n === "Unknown") n = GLib.get_user_name();
    return n.split(" ")[0];
}
function cssText(st, extra) {
    // the design's own lettering: font, size, color, spacing
    let fam = (st.family || "DM Sans").replace(/"/g, "");
    let c = st.color && st.color.indexOf("0, 0, 0, 0") < 0 ? st.color : "rgb(242,240,236)";
    let ls = st.ls && st.ls !== "normal" ? " letter-spacing: " + st.ls + ";" : "";
    return "font-family: \"" + fam + "\"; font-size: " + Math.round(st.size) + "px; color: " + c + ";" + ls +
           (st.italic ? " font-style: italic;" : "") + (parseInt(st.weight) >= 600 ? " font-weight: bold;" : "") + (extra || "");
}

class ArtSheet {
    constructor(applet, lookId) {
        this.applet = applet;
        this.look = lookId;
        this.open = false;
        this.built = false;
    }

    build() {
        let dir = MENUS + "/" + this.look;
        let spec = this.spec = readJSON(dir + "/spec.json");
        let [W, H] = spec.size;
        this.acc = spec.accent || accent();
        this.actor = new St.Widget({reactive: true, can_focus: true, width: W, height: H,
            style: "background-image: url('" + dir + "/shell.png'); background-size: " + W + "px " + H + "px;"});
        this.layer = new St.Widget({width: W, height: H});
        this.actor.add_child(this.layer);

        // the apps, each in its spot
        this.slots = [];
        let used = new Set();
        for (let s of spec.apps) {
            let app = appsys.lookup_app(s["default"]);
            if (app) used.add(app.get_id());
            this.slots.push([s, app]);
        }
        // an app the design names that isn't installed: its spot goes to one of your favorites
        let spare = [];
        try {
            spare = (AppFavorites.getAppFavorites().getFavorites() || []).map(f => (f && f.get_id) ? f : (f && f.app) ? f.app : appsys.lookup_app(f && f.id || f))
                .filter(a => a && !used.has(a.get_id()));
        } catch (e) { spare = []; }
        for (let pair of this.slots) if (!pair[1] && spare.length) { pair[1] = spare.shift(); used.add(pair[1].get_id()); }
        for (let [s, app] of this.slots) if (app) this.layer.add_child(this.appSpot(s, app));

        // search
        if (spec.search) {
            let r = spec.search.text, box = spec.search.rect;
            this.search = new St.Entry({hint_text: "Search", can_focus: true, x: r[0] - 2, y: box[1], width: Math.max(80, box[0] + box[2] - r[0] - 6), height: box[3],
                style: cssText(spec.search.style, " background-color: transparent; border: none; padding: 0 2px; caret-color: " + this.acc + ";")});
            this.search.clutter_text.y_align = Clutter.ActorAlign.CENTER;
            this.search.clutter_text.connect("text-changed", () => this.filter());
            this.search.clutter_text.connect("activate", () => { if (this.hits && this.hits[0]) this.pick(this.hits[0]); });
            this.layer.add_child(this.search);
        }
        // greeting (some looks greet you by name)
        if (spec.greet) {
            let r = spec.greet.rect;
            let g = new St.Label({text: greeting() + ", " + firstName(), x: r[0], y: r[1], width: r[2],
                style: cssText(spec.greet.style, " text-align: center;")});
            this.layer.add_child(g);
        }
        // you: your picture and name (opens Settings › Accounts)
        if (spec.user) {
            let u = spec.user, r = u.rect;
            let f = u.face || [r[0], r[1] + (r[3] - 34) / 2, 34, 34];
            let pic = GLib.build_filenamev([GLib.get_home_dir(), ".face"]);
            let face = new St.Button({x: f[0], y: f[1], width: f[2], height: f[3], reactive: true,
                style: GLib.file_test(pic, GLib.FileTest.EXISTS) ? "background-image: url('" + pic + "'); background-size: " + f[2] + "px " + f[3] + "px;"
                                                                 : "background-color: " + this.acc + ";"});
            face.connect("clicked", () => { this.hide(); Util.spawn(["lucid-settings", "--page", "accounts"]); });
            this.layer.add_child(face);
            let t = u.text;
            this.layer.add_child(new St.Label({text: firstName(), x: t[0], y: t[1], style: cssText(u.style)}));
        }
        // lock, restart, power, where the design puts them (or at the bottom right)
        let p = spec.power ? spec.power.text : null;
        let pst = spec.power ? spec.power.style : spec.search ? Object.assign({}, spec.search.style, {size: 12}) : {family: "DM Sans", size: 12, color: "rgb(160,160,160)"};
        let prow = new St.BoxLayout({style: "spacing: 10px;"});
        for (let [t, cmd] of [["Lock", "cinnamon-screensaver-command --lock"], ["Restart", "cinnamon-session-quit --reboot"], ["Power", "cinnamon-session-quit --power-off"]]) {
            let b = new St.Button({reactive: true, track_hover: true, can_focus: true, label: t, style: cssText(pst)});
            b.connect("notify::hover", () => b.set_style(cssText(pst, b.hover ? " color: " + this.acc + ";" : "")));
            b.connect("clicked", () => { this.hide(); Util.spawnCommandLine(cmd); });
            prow.add_child(b);
        }
        // every app, in Lucid Spaces
        let all = new St.Button({reactive: true, track_hover: true, can_focus: true, label: "All apps",
            style: cssText(pst, " color: " + this.acc + ";")});
        all.connect("clicked", () => { this.hide(); this.applet.showSpaces(); });
        prow.add_child(all);
        this.layer.add_child(prow);
        this.placePower = () => {
            let [, pw] = prow.get_preferred_width(-1), [, ph] = prow.get_preferred_height(-1);
            if (p) prow.set_position(Math.max(4, Math.min(p[0], W - pw - 10)), p[1] + (spec.power.text[3] - ph) / 2);
            else if (spec.user && spec.user.rect[0] > W / 2) prow.set_position(14, H - ph - 10);
            else prow.set_position(W - pw - 14, H - ph - 10);
        };
        this.placePower();

        // search results sit over the apps while you type
        let top = spec.search ? spec.search.rect[1] + spec.search.rect[3] + 6 : 60;
        let bottom = spec.user ? spec.user.rect[1] - 6 : H - 40;
        this.results = new St.BoxLayout({vertical: true, visible: false, x: 10, y: top, width: W - 20, height: Math.max(120, bottom - top),
            style: "background-color: " + (spec.bg || "#111") + "; border: 1px solid " + this.acc + "; padding: 8px; spacing: 2px;"});
        this.layer.add_child(this.results);

        this.actor.connect("key-press-event", (a, e) => this.onKey(e));
        Main.layoutManager.addChrome(this.actor, {affectsStruts: false, visibleInFullscreen: false});
        this.actor.hide();
        this.apps = [];
        this.loadApps();
        appsys.connect("installed-changed", () => this.loadApps());
        this.built = true;
    }

    appSpot(s, app) {
        let r = s.slot;
        let b = new St.Button({reactive: true, track_hover: true, can_focus: true, x: r[0], y: r[1], width: r[2], height: r[3], style: ""});
        let inner = new St.Widget({width: r[2], height: r[3]});
        if (s.icon) {
            let ir = s.icon, size = Math.round(Math.min(ir[2], ir[3]));
            let ic = app.create_icon_texture(size);
            ic.set_position(ir[0] - r[0] + (ir[2] - size) / 2, ir[1] - r[1] + (ir[3] - size) / 2);
            inner.add_child(ic);
        }
        if (s.label) {
            let lr = s.label.rect, name = app.get_name();
            if (s.svg) name = name.split(" ")[0].toLowerCase();
            else if (s.label.upper) name = name.toUpperCase();
            let st = s.label;
            let lab = new St.Label({text: name, style: cssText(st, st.svg ? "" : "")});
            lab.clutter_text.ellipsize = 3;
            if (st.vertical) {
                // the design's sideways names (tall buildings, grass): turned to read bottom to top
                lab.set_width(lr[3]);
                lab.set_pivot_point(0, 0);
                lab.rotation_angle_z = -90;
                lab.set_position(lr[0] - r[0], lr[1] - r[1] + lr[3]);
            } else {
                let wide = Math.max(lr[2], 40);
                if (s.icon === null && !s.svg) wide = Math.max(wide, r[0] + r[2] - lr[0] - 4);
                lab.set_width(Math.min(wide + 24, r[0] + r[2] - lr[0] + 8));
                lab.set_position(lr[0] - r[0], lr[1] - r[1]);
                if (lr[3] > Math.round(st.size) * 1.8) { lab.clutter_text.line_wrap = true; lab.clutter_text.ellipsize = 0; lab.set_width(lr[2] + 2); }
            }
            inner.add_child(lab);
        }
        b.set_child(inner);
        let paint = () => b.set_style(b.hover || b.has_key_focus()
            ? "background-color: " + this.acc + "26; border: 1px solid " + this.acc + ";" : "");
        b.connect("notify::hover", paint);
        b.connect("key-focus-in", paint);
        b.connect("key-focus-out", paint);
        b.connect("clicked", () => { this.hide(); app.open_new_window(-1); });
        return b;
    }

    loadApps() {
        let seen = new Set(), list = [];
        for (let info of Gio.AppInfo.get_all()) {
            if (!info.should_show()) continue;
            let app = appsys.lookup_app(info.get_id());
            if (!app || seen.has(app.get_id())) continue;
            seen.add(app.get_id());
            list.push(app);
        }
        this.apps = list;
    }

    filter() {
        let q = this.search.get_text().trim().toLowerCase();
        this.results.destroy_all_children();
        if (!q) { this.results.hide(); this.hits = []; return; }
        let words = q.split(/\s+/);
        let score = (name, rest) => {
            let s = 0;
            for (let w of words) {
                if (name.startsWith(w)) s += 100; else if (name.includes(w)) s += 60; else if (rest.includes(w)) s += 15; else return 0;
            }
            return s;
        };
        let hits = [];
        for (let app of this.apps) {
            let info = app.get_app_info();
            let sc = score(app.get_name().toLowerCase(), (((info.get_keywords ? info.get_keywords() : []) || []).join(" ") + " " + (info.get_description() || "")).toLowerCase());
            if (sc) hits.push([sc + 5, {app: app}]);
        }
        for (let it of lucidIndex()) {
            let sc = score((it.name || "").toLowerCase(), ((it.kw || "") + " " + (it.sub || "")).toLowerCase());
            if (sc) hits.push([sc, {lucid: it}]);
        }
        hits.sort((a, b) => b[0] - a[0]);
        this.hits = hits.slice(0, 9).map(h => h[1]);
        let st = this.spec.search ? this.spec.search.style : {family: "DM Sans", size: 13};
        for (let h of this.hits) {
            let b = new St.Button({reactive: true, track_hover: true, can_focus: true, x_expand: true, x_align: Clutter.ActorAlign.FILL, style: "padding: 6px 8px;"});
            let row = new St.BoxLayout({style: "spacing: 10px;"});
            row.add_child(h.app ? h.app.create_icon_texture(22) : new St.Icon({icon_name: h.lucid.icon || "lucid-os", icon_size: 22}));
            let col = new St.BoxLayout({vertical: true});
            col.add_child(new St.Label({text: h.app ? h.app.get_name() : h.lucid.name, style: cssText({family: st.family, size: 14, color: "rgb(242,240,236)"})}));
            if (h.lucid && h.lucid.sub) col.add_child(new St.Label({text: h.lucid.sub, style: cssText({family: st.family, size: 11, color: "rgb(160,160,160)"})}));
            row.add_child(col);
            b.set_child(row);
            b.connect("notify::hover", () => b.set_style("padding: 6px 8px;" + (b.hover ? " background-color: " + this.acc + "26;" : "")));
            b.connect("clicked", () => this.pick(h));
            this.results.add_child(b);
        }
        if (!this.hits.length) this.results.add_child(new St.Label({text: "Nothing found. Try another word.", style: cssText({family: st.family, size: 13, color: "rgb(160,160,160)"})}));
        this.results.show();
    }

    pick(h) {
        this.hide();
        if (h.app) h.app.open_new_window(-1);
        else if (h.lucid.argv) Util.spawn(h.lucid.argv);
        else Util.spawnCommandLine(h.lucid.cmd);
    }

    onKey(e) {
        let sym = e.get_key_symbol();
        if (sym === Clutter.KEY_Escape) {
            if (this.search && this.search.get_text()) { this.search.set_text(""); return Clutter.EVENT_STOP; }
            this.hide(); return Clutter.EVENT_STOP;
        }
        return Clutter.EVENT_PROPAGATE;
    }

    place() {
        // beside its own taskbar, next to the Lucid button
        let m = Main.layoutManager.primaryMonitor;
        let panel = this.applet.panel, pos = panel ? panel.panelPosition : 1;   // 0 top, 1 bottom, 2 left, 3 right
        let ph = panel ? panel.height : 40;
        let [W, H] = this.spec.size;
        let scale = Math.min(1, (m.height - ph - 24) / H, (m.width - 24) / W);
        this.actor.set_scale(scale, scale);
        let w = W * scale, h = H * scale;
        let [bx, by] = this.applet.actor.get_transformed_position();
        let x, y;
        if (pos === 2) { x = m.x + ph + 10; y = Math.min(by, m.y + m.height - h - 10); }
        else if (pos === 3) { x = m.x + m.width - ph - w - 10; y = Math.min(by, m.y + m.height - h - 10); }
        else {
            x = Math.max(m.x + 10, Math.min(bx, m.x + m.width - w - 10));
            y = pos === 0 ? m.y + ph + 10 : m.y + m.height - ph - h - 10;
        }
        this.actor.set_position(Math.round(x), Math.round(y));
        this.slide = pos === 0 ? -24 : pos === 2 ? 0 : 24;
    }

    show() {
        if (!this.built) this.build();
        if (this.open) return;
        this.open = true;
        if (this.search) this.search.set_text("");
        this.results.hide();
        this.place();
        this.actor.remove_all_transitions();
        if (animations()) {
            this.actor.set_offscreen_redirect(Clutter.OffscreenRedirect.ALWAYS);
            this.actor.opacity = 0;
            this.actor.translation_y = this.slide;
            this.actor.show();
            this.actor.ease({translation_y: 0, opacity: 255, duration: 180, mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                             onComplete: () => this.actor.set_offscreen_redirect(Clutter.OffscreenRedirect.AUTOMATIC_FOR_OPACITY)});
        } else {
            this.actor.translation_y = 0; this.actor.opacity = 255; this.actor.show();
        }
        if (Main.pushModal(this.actor)) this.modal = true;
        if (this.search) global.stage.set_key_focus(this.search.clutter_text);
        this.stageId = global.stage.connect("button-press-event", (a, e) => {
            let [x, y] = e.get_coords(), [ax, ay] = this.actor.get_transformed_position(), [w, h] = this.actor.get_transformed_size();
            if (x < ax || x > ax + w || y < ay || y > ay + h) { this.hide(); return Clutter.EVENT_STOP; }
            return Clutter.EVENT_PROPAGATE;
        });
    }

    hide() {
        if (!this.open) return;
        this.open = false;
        if (this.stageId) { global.stage.disconnect(this.stageId); this.stageId = 0; }
        if (this.modal) { Main.popModal(this.actor); this.modal = false; }
        this.actor.remove_all_transitions();
        if (animations()) {
            this.actor.set_offscreen_redirect(Clutter.OffscreenRedirect.ALWAYS);
            this.actor.ease({opacity: 0, duration: 120, mode: Clutter.AnimationMode.EASE_OUT_QUAD, onComplete: () => {
                this.actor.hide(); this.actor.set_offscreen_redirect(Clutter.OffscreenRedirect.AUTOMATIC_FOR_OPACITY); }});
        } else this.actor.hide();
    }

    toggle() { this.open ? this.hide() : this.show(); }

    destroy() {
        this.hide();
        if (this.actor) { Main.layoutManager.removeChrome(this.actor); this.actor.destroy(); }
    }
}

class LucidMenu extends Applet.TextIconApplet {
    constructor(metadata, orientation, panelHeight, instanceId) {
        super(orientation, panelHeight, instanceId);
        // the Lucid L, with your look's own art inside it ("the L is the doorway into the dream")
        this.updateLogo();
        this.set_applet_tooltip("Lucid Spaces (Super)");
        this.updateLabel();
        this.sheet = new Sheet(this);
        // build it ahead of time so the first open is instant
        Mainloop.timeout_add_seconds(4, () => { try { if (!this.sheet.built) { this.sheet.acc = accent(); this.sheet.build(); } } catch (e) { global.logError(e); } return false; });
        Main.keybindingManager.addHotKey("overlay-key-" + instanceId, KEY, () => this.current().toggle());
        this.labelWatch = Gio.File.new_for_path(CFG).monitor_file(Gio.FileMonitorFlags.NONE, null);
        this.labelWatch.connect("changed", () => { this.updateLabel(); this.updateLogo(); this.pickMenu(); });
        this.art = null;
        this.pickMenu();
    }

    // which menu opens: this look's own (art looks) or Lucid Spaces
    pickMenu() {
        let want = artMenuWanted();
        if (this.art && (!want || this.art.look !== want)) { this.art.destroy(); this.art = null; }
        if (want && !this.art) this.art = new ArtSheet(this, want);
    }

    current() { return this.art || this.sheet; }

    showSpaces() { this.sheet.show(); }

    updateLogo() {
        // each look has its own L, rendered at every size from the full-resolution art: use the one that fits the panel
        let look = readJSON(CFG) || {}, styles = readJSON("/usr/share/lucid/looks/styles.json");
        let sid = look.style || (styles && styles.default), size = 24;
        try { size = this.getPanelIconSize(St.IconType.FULLCOLOR); } catch (e) {}
        let path = null;
        for (let n of [16, 22, 24, 32, 48, 64, 128, 256]) {
            let f = "/usr/share/lucid/looks/logo/" + sid + "/lucid-os-" + n + ".png";
            if (n >= size * global.ui_scale && GLib.file_test(f, GLib.FileTest.EXISTS)) { path = f; break; }
        }
        if (path && path !== this.logoPath) { this.logoPath = path; this.set_applet_icon_path(path); }
        else if (!path && this.logoPath !== "symbolic") {
            this.logoPath = "symbolic";
            this.set_applet_icon_symbolic_path("/usr/share/icons/hicolor/scalable/apps/lucid-os-symbolic.svg");
        }
    }

    on_panel_icon_size_changed() { this.logoPath = null; this.updateLogo(); }

    updateLabel() {
        // the menu button's text comes from your Lucid style
        let look = readJSON(CFG) || {}, styles = readJSON("/usr/share/lucid/looks/styles.json");
        let sid = look.style || (styles && styles.default), label = "";
        if (styles) for (let s of styles.styles) if (s.id === sid) label = s.menu_label || "";
        this.set_applet_label(label);
    }

    on_applet_clicked() { this.current().toggle(); }

    on_applet_removed_from_panel() {
        Main.keybindingManager.removeHotKey("overlay-key-" + this.instance_id);
        if (this.labelWatch) this.labelWatch.cancel();
        this.sheet.destroy();
        if (this.art) this.art.destroy();
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new LucidMenu(metadata, orientation, panelHeight, instanceId);
}
