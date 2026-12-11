// Lucid Widgets board — Super+W (or Lucid Widgets in the menu) slides it in from the left.
const Main = imports.ui.main;
const St = imports.gi.St;
const GLib = imports.gi.GLib;
const Gio = imports.gi.Gio;
const Clutter = imports.gi.Clutter;
const Util = imports.misc.util;

imports.searchPath.unshift("/usr/share/lucid/widgets");
const W = imports.widgets;

// Settings › Personalization › Animations: when off, everything happens instantly.
let _lucidIface = null;
function anim(ms) {
    try {
        if (!_lucidIface) _lucidIface = new imports.gi.Gio.Settings({schema_id: "org.cinnamon.desktop.interface"});
        return _lucidIface.get_boolean("enable-animations") ? ms : 0;
    } catch (e) { return ms; }
}


const WIDTH = 360;
const TOGGLE = GLib.build_filenamev([GLib.get_user_cache_dir(), "lucid", "widgets-toggle"]);
let board = null, mon = null, stageId = 0;

class Board {
    constructor() {
        this.open = false;
        this.widgets = [];
        this.actor = new St.BoxLayout({vertical: true, reactive: true});
        this.actor.set_style("background-color: rgba(10,9,20,0.94); border-right: 1px solid rgba(255,255,255,0.08); padding: 14px; spacing: 10px;");
        let head = new St.BoxLayout({vertical: false, style: "spacing: 6px;"});
        let t = new St.Label({text: "Widgets", style: "font-size: 15pt; font-weight: bold; color: #ECEAF6;"});
        t.x_expand = true; t.y_align = Clutter.ActorAlign.CENTER;
        head.add_child(t);
        head.add_child(this.headButton("+ Add", "Add a widget", () => this.addMenu()));
        head.add_child(this.headButton("Reset", "Reset to defaults", () => { W.Store.reset(); this.fill(); }));
        head.add_child(this.headButton("Report", "Report a problem", () => {
            this.hide(); Util.spawn(["/usr/local/bin/lucid-report-problem", "Lucid Widgets"]);
        }));
        head.add_child(this.headButton("✕", "Close", () => this.hide()));
        this.actor.add_child(head);
        this.extra = new St.BoxLayout({vertical: true, style: "spacing: 6px;"});
        this.actor.add_child(this.extra);
        this.scroll = new St.ScrollView({x_expand: true, y_expand: true, style_class: "vfade"});
        this.scroll.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);
        this.list = new St.BoxLayout({vertical: true, style: "spacing: 10px;"});
        this.scroll.add_actor ? this.scroll.add_actor(this.list) : this.scroll.set_child(this.list);
        this.actor.add_child(this.scroll);
        Main.layoutManager.addChrome(this.actor, {affectsStruts: false, visibleInFullscreen: false});
        this.actor.hide();
        this.actor.connect("key-press-event", (a, e) => {
            let k = e.get_key_symbol(), mods = e.get_state();
            let superKey = (mods & Clutter.ModifierType.MOD4_MASK) || (mods & Clutter.ModifierType.SUPER_MASK);
            if (k === Clutter.KEY_Escape) { this.hide(); return Clutter.EVENT_STOP; }
            return Clutter.EVENT_PROPAGATE;
        });

    }
    headButton(text, tip, cb) {
        let b = new St.Button({label: text, reactive: true, can_focus: true, track_hover: true,
                               style: "padding: 3px 9px; border-radius: 8px; font-size: 9pt; color: #ECEAF6; background-color: rgba(255,255,255,0.08);"});
        b.connect("clicked", cb);
        if (b.set_accessible_name) b.set_accessible_name(tip);
        return b;
    }
    clear() {
        this.widgets.forEach(w => w.destroy());
        this.widgets = [];
        this.list.destroy_all_children();
        this.extra.destroy_all_children();
    }
    fill() {
        this.clear();
        let c = W.Store.load(), acc = W.accent();
        if (!c.board.length)
            this.list.add_child(new St.Label({text: "No widgets here. Press + to add one.", style: "color: #A9A4C7; padding: 10px;"}));
        for (let kind of c.board) {
            let w = W.make(kind, acc);
            if (!w) continue;
            let pin = this.headButton("Pin", "Pin to desktop", () => this.pin(kind));
            let rm = this.headButton("Hide", "Remove from board", () => {
                W.Store.update(s => s.board = s.board.filter(k => k !== kind)); this.fill();
            });
            w.head.add_child(pin); w.head.add_child(rm);
            w.actor.set_opacity(0);
            this.list.add_child(w.actor);
            this.widgets.push(w);
        }
        // cards fade in one after another
        this.widgets.forEach((w, i) => w.actor.ease({opacity: 255, duration: anim(220), delay: anim(40 * i), mode: Clutter.AnimationMode.EASE_OUT_QUAD}));
    }
    addMenu() {
        this.extra.destroy_all_children();
        let c = W.Store.load();
        let missing = W.KINDS.filter(k => c.board.indexOf(k[0]) < 0);
        if (!missing.length) {
            this.extra.add_child(new St.Label({text: "Every widget is already on the board.", style: "color: #A9A4C7;"}));
            return;
        }
        let row = new St.BoxLayout({vertical: false, style: "spacing: 6px;"});
        for (let [k, name] of missing) {
            let b = new St.Button({label: name, reactive: true, track_hover: true,
                                   style: "padding: 5px 10px; border-radius: 8px; background-color: rgba(255,255,255,0.08); color: #ECEAF6;"});
            b.connect("clicked", () => { W.Store.update(s => s.board.push(k)); this.fill(); });
            row.add_child(b);
        }
        this.extra.add_child(row);
    }
    pin(kind) {
        let s = new Gio.Settings({schema_id: "org.cinnamon"});
        let id = Math.max(s.get_int("next-desklet-id"), 1000);
        s.set_int("next-desklet-id", id + 1);
        let m = Main.layoutManager.primaryMonitor;
        let n = Object.keys(W.Store.load().desktop).length;
        let x = m.x + 60 + (n % 3) * 330, y = m.y + 80 + Math.floor(n / 3) * 250;
        W.Store.update(c => { c.desktop[String(id)] = kind; c.board = c.board.filter(k => k !== kind); });
        let list = s.get_strv("enabled-desklets");
        list.push("lucid-widget@lucid:" + id + ":" + Math.max(m.x, x) + ":" + y);
        s.set_strv("enabled-desklets", list);
        this.fill();
    }
    show() {
        if (this.open) return;
        let m = Main.layoutManager.primaryMonitor;
        let panelTop = 0, panelBottom = 0;
        try {
            let wa = global.workspace_manager.get_active_workspace().get_work_area_for_monitor(Main.layoutManager.primaryIndex);
            panelTop = wa.y - m.y; panelBottom = m.y + m.height - (wa.y + wa.height);
        } catch (e) {}
        this.actor.set_size(WIDTH, m.height - panelTop - panelBottom);
        this.actor.set_position(m.x - WIDTH, m.y + panelTop);
        this.fill();
        this.actor.show();
        this.open = true;
        this.actor.ease({x: m.x, duration: anim(220), mode: Clutter.AnimationMode.EASE_OUT_CUBIC});
        this.holdMenuKey();
        if (Main.pushModal(this.actor)) this.modal = true;
        global.stage.set_key_focus(this.actor);
        stageId = global.stage.connect("button-press-event", (a, e) => {
            let [x, y] = e.get_coords();
            let [ax, ay] = this.actor.get_transformed_position();
            let [w, h] = this.actor.get_transformed_size();
            if (x < ax || x > ax + w || y < ay || y > ay + h) { this.hide(); return Clutter.EVENT_STOP; }
            return Clutter.EVENT_PROPAGATE;
        });
    }
    hide() {
        if (!this.open) return;
        this.open = false;
        if (stageId) { global.stage.disconnect(stageId); stageId = 0; }
        if (this.modal) { Main.popModal(this.actor); this.modal = false; }
        this.releaseMenuKey();
        let m = Main.layoutManager.primaryMonitor;
        this.actor.ease({x: m.x - WIDTH, duration: anim(180), mode: Clutter.AnimationMode.EASE_IN_CUBIC,
                         onComplete: () => { this.actor.hide(); this.clear(); }});
    }
    // While the board is open the Super key alone mustn't pop the Lucid menu over it.
    holdMenuKey() {
        this.held = [];
        for (const [id, entry] of Main.keybindingManager.bindings) {
            if (entry && entry.name && entry.name.startsWith("overlay-key-")) {
                this.held.push([entry, entry.callback]);
                entry.callback = () => {};
            }
        }
    }
    releaseMenuKey() {
        // give the Super key's release a moment to pass first
        let held = this.held || [];
        this.held = [];
        imports.mainloop.timeout_add(350, () => { held.forEach(([e, cb]) => e.callback = cb); return false; });
    }
    toggle() { this.open ? this.hide() : this.show(); }
    destroy() {
        this.hide();
        this.clear();
        Main.layoutManager.removeChrome(this.actor);
        this.actor.destroy();
    }
}

function init() {}

function enable() {
    board = new Board();
    Main.keybindingManager.addHotKey("lucid-widgets", "<Super>w", () => board.toggle());
    // "Lucid Widgets" in the menu touches this file to open the board
    try {
        GLib.mkdir_with_parents(GLib.path_get_dirname(TOGGLE), 0o755);
        if (!GLib.file_test(TOGGLE, GLib.FileTest.EXISTS)) GLib.file_set_contents(TOGGLE, "");
        mon = Gio.File.new_for_path(TOGGLE).monitor_file(Gio.FileMonitorFlags.NONE, null);
        mon.connect("changed", (m, f, o, ev) => {
            if (ev === Gio.FileMonitorEvent.CHANGES_DONE_HINT || ev === Gio.FileMonitorEvent.ATTRIBUTE_CHANGED) board.show();
        });
    } catch (e) { global.logError(e); }
}

function disable() {
    Main.keybindingManager.removeHotKey("lucid-widgets");
    if (mon) { mon.cancel(); mon = null; }
    if (board) { board.destroy(); board = null; }
}
