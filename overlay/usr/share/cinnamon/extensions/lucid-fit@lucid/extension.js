// Lucid Window Fit — part of Lucid's desktop.
//  * New windows open at a size that fits the screen (centered), never filling or spilling off it.
//  * Windows always stay fully on screen, also when the screen or Size changes.
//  * Snap layouts like Windows 11: Super+Z, or drag a window to the top of the screen, shows the layouts.
//    Pick a spot and the window snaps there; then Snap Assist offers your other windows for the empty spots.
const Main = imports.ui.main;
const Meta = imports.gi.Meta;
const GLib = imports.gi.GLib;
const Mainloop = imports.mainloop;
const St = imports.gi.St;
const Clutter = imports.gi.Clutter;
const Cinnamon = imports.gi.Cinnamon;

const CFG = GLib.build_filenamev([GLib.get_user_config_dir(), "lucid", "look.json"]);
let sigs = [];
let FIT_W = 0.66, FIT_H = 0.80;

function settings() {
    let s = {fit: true, fit_w: 0.66, fit_h: 0.80};
    try {
        let [ok, data] = GLib.file_get_contents(CFG);
        if (ok) {
            let c = JSON.parse(imports.byteArray.toString(data));
            if (c.window_fit === false) s.fit = false;
            if (c.fit_w) s.fit_w = c.fit_w;
            if (c.fit_h) s.fit_h = c.fit_h;
        }
    } catch (e) {}
    return s;
}

function normal(w) {
    return w && w.get_window_type() === Meta.WindowType.NORMAL && !w.is_skip_taskbar() &&
        !w.is_fullscreen() && !w.minimized && w.allows_resize && w.allows_resize();
}

function isMax(w) {
    return w.get_maximized && w.get_maximized() === Meta.MaximizeFlags.BOTH;
}

function wa(w) { return w.get_work_area_current_monitor(); }

function fitNew(w) {
    let s = settings();
    if (!s.fit || !normal(w) || isMax(w)) return;
    let a = wa(w), r = w.get_frame_rect();
    let mw = Math.round(a.width * s.fit_w), mh = Math.round(a.height * s.fit_h);
    if (r.width <= mw && r.height <= mh && inside(r, a)) return;
    let nw = Math.min(r.width, mw), nh = Math.min(r.height, mh);
    w.move_resize_frame(true, a.x + Math.round((a.width - nw) / 2), a.y + Math.round((a.height - nh) / 2), nw, nh);
}

function inside(r, a) {
    return r.x >= a.x && r.y >= a.y && r.x + r.width <= a.x + a.width && r.y + r.height <= a.y + a.height;
}

function keepVisible(w) {
    if (!normal(w) || isMax(w)) return;
    let a = wa(w), r = w.get_frame_rect();
    if (inside(r, a)) return;
    let nw = Math.min(r.width, a.width), nh = Math.min(r.height, a.height);
    let x = Math.min(Math.max(r.x, a.x), a.x + a.width - nw);
    let y = Math.min(Math.max(r.y, a.y), a.y + a.height - nh);
    w.move_resize_frame(true, x, y, nw, nh);
}

function allWindows() {
    return global.get_window_actors().map(a => a.meta_window).filter(w => w);
}

// ------------------------------------------------------------------ snap layouts (like Windows 11)
const LAYOUTS = [
    [[0, 0, .5, 1], [.5, 0, .5, 1]],
    [[0, 0, 2 / 3, 1], [2 / 3, 0, 1 / 3, 1]],
    [[0, 0, 1 / 3, 1], [1 / 3, 0, 2 / 3, 1]],
    [[0, 0, .5, 1], [.5, 0, .5, .5], [.5, .5, .5, .5]],
    [[0, 0, .5, .5], [0, .5, .5, .5], [.5, 0, .5, 1]],
    [[0, 0, .5, .5], [.5, 0, .5, .5], [0, .5, .5, .5], [.5, .5, .5, .5]],
    [[0, 0, 1 / 3, 1], [1 / 3, 0, 1 / 3, 1], [2 / 3, 0, 1 / 3, 1]],
    [[0, 0, .25, 1], [.25, 0, .5, 1], [.75, 0, .25, 1]],
];
const TW = 88, TH = 56, GAP = 3;
let picker = null, assist = null, dragPoll = 0;

function accent() {
    try {
        let read = p => JSON.parse(imports.byteArray.toString(GLib.file_get_contents(p)[1]));
        let look = read(CFG), styles = read("/usr/share/lucid/looks/styles.json");
        let sid = look.style || styles.default;
        if (look.accents && look.accents[sid]) return look.accents[sid];
        for (let st of styles.styles) if (st.id === sid) return st.accent;
    } catch (e) {}
    return "#8F7BFF";
}

function zoneRect(a, z) {
    return [a.x + Math.round(z[0] * a.width), a.y + Math.round(z[1] * a.height), Math.round(z[2] * a.width), Math.round(z[3] * a.height)];
}

function snapTo(w, r) {
    if (!w) return;
    if (w.get_maximized()) w.unmaximize(Meta.MaximizeFlags.BOTH);
    if (w.is_fullscreen()) w.unmake_fullscreen();
    w.move_resize_frame(true, r[0], r[1], r[2], r[3]);
    w.activate(global.get_current_time());
}

class Picker {
    // drag = true: shown while a window is being dragged; the pointer position picks the spot
    constructor(win, drag) {
        this.win = win; this.drag = drag; this.hot = null;
        this.mon = win.get_monitor();
        this.wa = global.workspace_manager.get_active_workspace().get_work_area_for_monitor(this.mon);
        this.acc = accent();
        this.actor = new St.BoxLayout({vertical: false, reactive: true,
            style: "background-color: rgba(18,16,34,0.94); border: 1px solid rgba(255,255,255,0.10); border-radius: 14px; padding: 10px; spacing: 10px;"});
        this.zones = [];       // [button, layoutIndex, zoneIndex]
        LAYOUTS.forEach((L, li) => {
            let tile = new St.Widget({layout_manager: new Clutter.FixedLayout(), width: TW, height: TH, reactive: true});
            L.forEach((z, zi) => {
                let b = new St.Button({reactive: !drag, track_hover: !drag, can_focus: !drag});
                b.set_position(Math.round(z[0] * TW) + (z[0] > 0 ? GAP / 2 : 0), Math.round(z[1] * TH) + (z[1] > 0 ? GAP / 2 : 0));
                b.set_size(Math.round(z[2] * TW) - (z[0] > 0 ? GAP / 2 : 0) - (z[0] + z[2] < 0.999 ? GAP / 2 : 0),
                           Math.round(z[3] * TH) - (z[1] > 0 ? GAP / 2 : 0) - (z[1] + z[3] < 0.999 ? GAP / 2 : 0));
                this.paint(b, false);
                if (!drag) {
                    b.connect("notify::hover", () => this.paint(b, b.hover));
                    b.connect("clicked", () => this.choose(li, zi));
                }
                tile.add_child(b);
                this.zones.push([b, li, zi]);
            });
            this.actor.add_child(tile);
        });
        Main.layoutManager.addChrome(this.actor, {affectsStruts: false});
        let m = Main.layoutManager.monitors[this.mon];
        let width = LAYOUTS.length * (TW + 10) + 10;
        this.actor.set_position(m.x + Math.round((m.width - width) / 2), m.y + 8);
        this.actor.set_opacity(0);
        this.actor.ease({opacity: 255, duration: 140, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        if (!drag) {
            this.modal = Main.pushModal(this.actor);
            global.stage.set_key_focus(this.actor);
            this.actor.connect("key-press-event", (a, e) => {
                if (e.get_key_symbol() === Clutter.KEY_Escape) { this.close(); return Clutter.EVENT_STOP; }
                return Clutter.EVENT_PROPAGATE;
            });
            this.stageId = global.stage.connect("button-press-event", (a, e) => {
                let [x, y] = e.get_coords(), [ax, ay] = this.actor.get_transformed_position(), [w, h] = this.actor.get_transformed_size();
                if (x < ax || y < ay || x > ax + w || y > ay + h) { this.close(); return Clutter.EVENT_STOP; }
                return Clutter.EVENT_PROPAGATE;
            });
        }
    }
    paint(b, on) {
        b.set_style("border-radius: 6px; border: 1px solid rgba(255,255,255,0.18); background-color: " +
                    (on ? this.acc : "rgba(255,255,255,0.08)") + ";");
    }
    // while dragging: light up the spot under the pointer
    track(x, y) {
        let hit = null;
        for (let z of this.zones) {
            let [bx, by] = z[0].get_transformed_position(), [bw, bh] = z[0].get_transformed_size();
            if (x >= bx - 1 && x <= bx + bw + 1 && y >= by - 1 && y <= by + bh + 1) { hit = z; break; }
        }
        if (hit !== this.hot) {
            if (this.hot) this.paint(this.hot[0], false);
            if (hit) this.paint(hit[0], true);
            this.hot = hit;
        }
    }
    near(x, y) {
        let [ax, ay] = this.actor.get_transformed_position(), [w, h] = this.actor.get_transformed_size();
        return x >= ax - 40 && x <= ax + w + 40 && y <= ay + h + 60;
    }
    choose(li, zi) {
        let w = this.win, wa = this.wa;
        this.close();
        snapTo(w, zoneRect(wa, LAYOUTS[li][zi]));
        startAssist(w, wa, li, [zi]);
    }
    close() {
        if (this.closed) return;
        this.closed = true;
        if (this.stageId) global.stage.disconnect(this.stageId);
        if (this.modal) Main.popModal(this.actor);
        Main.layoutManager.removeChrome(this.actor);
        this.actor.destroy();
        if (picker === this) picker = null;
    }
}

// Snap Assist: offer the other windows for the empty spots of the layout
function startAssist(first, wa, li, filled) {
    let L = LAYOUTS[li];
    let empty = L.map((z, i) => i).filter(i => filled.indexOf(i) < 0);
    if (!empty.length) return;
    let ws = global.workspace_manager.get_active_workspace();
    let placed = [first];
    let others = global.display.sort_windows_by_stacking(allWindows().filter(w => w.get_workspace() === ws &&
        w.get_window_type() === Meta.WindowType.NORMAL && !w.is_skip_taskbar() && w !== first)).reverse();
    if (!others.length) return;
    if (assist) assist.close();
    assist = new Assist(wa, L, empty, others, placed);
}

class Assist {
    constructor(wa, L, empty, wins, placed) {
        this.wa = wa; this.L = L; this.empty = empty.slice(); this.wins = wins; this.placed = placed;
        this.acc = accent();
        this.layer = new St.Widget({layout_manager: new Clutter.FixedLayout(), reactive: true});
        Main.layoutManager.addChrome(this.layer, {affectsStruts: false});
        let m = Main.layoutManager.primaryMonitor;
        this.layer.set_position(0, 0);
        this.layer.set_size(global.screen_width, global.screen_height);
        this.modal = Main.pushModal(this.layer);
        global.stage.set_key_focus(this.layer);
        this.layer.connect("key-press-event", (a, e) => {
            if (e.get_key_symbol() === Clutter.KEY_Escape) { this.close(); return Clutter.EVENT_STOP; }
            return Clutter.EVENT_PROPAGATE;
        });
        this.layer.connect("button-press-event", (a, e) => {
            if (e.get_source() === this.layer) { this.close(); return Clutter.EVENT_STOP; }
            return Clutter.EVENT_PROPAGATE;
        });
        this.draw();
    }
    draw() {
        this.layer.destroy_all_children();
        let left = this.wins.filter(w => this.placed.indexOf(w) < 0);
        if (!this.empty.length || !left.length) { this.close(); return; }
        let zi = this.empty[0];
        let r = zoneRect(this.wa, this.L[zi]);
        let box = new St.BoxLayout({vertical: true, reactive: true,
            style: "background-color: rgba(18,16,34,0.88); border: 2px solid " + this.acc + "; border-radius: 12px; padding: 14px; spacing: 8px;"});
        box.set_position(r[0] + 6, r[1] + 6);
        box.set_size(r[2] - 12, r[3] - 12);
        box.add_child(new St.Label({text: "Pick a window for this spot", style: "color: #ECEAF6; font-weight: bold; font-size: 10.5pt;"}));
        let scroll = new St.ScrollView({x_expand: true, y_expand: true});
        scroll.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);
        let list = new St.BoxLayout({vertical: true, style: "spacing: 6px;"});
        let tracker = Cinnamon.WindowTracker.get_default();
        for (let w of left) {
            let row = new St.BoxLayout({vertical: false, style: "spacing: 10px;"});
            let app = tracker.get_window_app(w);
            if (app) row.add_child(app.create_icon_texture(24));
            let t = new St.Label({text: w.get_title() || (app ? app.get_name() : "Window"), style: "color: #ECEAF6;"});
            t.y_align = Clutter.ActorAlign.CENTER;
            row.add_child(t);
            let b = new St.Button({reactive: true, track_hover: true, x_expand: true,
                style: "border-radius: 8px; padding: 8px 10px; background-color: rgba(255,255,255,0.06);"});
            b.set_child(row);
            b.connect("notify::hover", () => b.set_style("border-radius: 8px; padding: 8px 10px; background-color: " + (b.hover ? "rgba(255,255,255,0.16)" : "rgba(255,255,255,0.06)") + ";"));
            b.connect("clicked", () => {
                if (w.minimized) w.unminimize();
                snapTo(w, r);
                this.placed.push(w);
                this.empty.shift();
                this.draw();
            });
            list.add_child(b);
        }
        if (scroll.add_actor) scroll.add_actor(list); else scroll.set_child(list);
        box.add_child(scroll);
        box.set_opacity(0);
        this.layer.add_child(box);
        box.ease({opacity: 255, duration: 140});
    }
    close() {
        if (this.closed) return;
        this.closed = true;
        if (this.modal) Main.popModal(this.layer);
        Main.layoutManager.removeChrome(this.layer);
        this.layer.destroy();
        if (assist === this) assist = null;
    }
}

function showPicker() {
    let w = global.display.focus_window;
    if (!w || w.get_window_type() !== Meta.WindowType.NORMAL) return;
    if (picker) { picker.close(); return; }
    picker = new Picker(w, false);
}

// dragging a window to the top of the screen shows the layouts, like Windows
function onGrabBegin(...args) {
    let win = args.find(a => a instanceof Meta.Window), op = args[args.length - 1];
    if (op !== Meta.GrabOp.MOVING && op !== Meta.GrabOp.KEYBOARD_MOVING) return;
    if (!win || win.get_window_type() !== Meta.WindowType.NORMAL) return;
    stopPoll();
    dragPoll = Mainloop.timeout_add(40, () => {
        let [x, y] = global.get_pointer();
        let m = Main.layoutManager.monitors[win.get_monitor()] || Main.layoutManager.primaryMonitor;
        if (!picker && y <= m.y + 6) picker = new Picker(win, true);
        if (picker && picker.drag) {
            if (picker.near(x, y)) picker.track(x, y);
            else if (y > m.y + 160) { picker.close(); }
        }
        return true;
    });
}

function onGrabEnd(...args) {
    if (!dragPoll) return;
    stopPoll();
    if (picker && picker.drag) {
        let hot = picker.hot, w = picker.win, wa = picker.wa;
        picker.close();
        if (hot) {
            // let the move finish first, then snap (also undoes the top-edge maximize)
            Mainloop.timeout_add(60, () => { snapTo(w, zoneRect(wa, LAYOUTS[hot[1]][hot[2]])); startAssist(w, wa, hot[1], [hot[2]]); return false; });
        }
    }
}

function stopPoll() { if (dragPoll) { GLib.source_remove(dragPoll); dragPoll = 0; } }

function init() {}

function enable() {
    sigs.push([global.display, global.display.connect("window-created", (d, w) => {
        // let the app finish sizing itself, then fit it
        let act = w.get_compositor_private();
        let done = false;
        let run = () => { if (!done) { done = true; try { fitNew(w); } catch (e) { global.logError(e); } } };
        if (act) {
            let id = act.connect("first-frame", () => { act.disconnect(id); run(); });
        }
        Mainloop.timeout_add(400, () => { run(); return false; });
    })]);
    sigs.push([global.display, global.display.connect("workareas-changed", () => {
        Mainloop.timeout_add(300, () => { allWindows().forEach(w => { try { keepVisible(w); } catch (e) {} }); return false; });
    })]);
    Main.keybindingManager.addHotKey("lucid-snap", "<Super>z", showPicker);
    sigs.push([global.display, global.display.connect("grab-op-begin", onGrabBegin)]);
    sigs.push([global.display, global.display.connect("grab-op-end", onGrabEnd)]);
}

function disable() {
    sigs.forEach(([o, id]) => o.disconnect(id));
    sigs = [];
    Main.keybindingManager.removeHotKey("lucid-snap");
    stopPoll();
    if (picker) picker.close();
    if (assist) assist.close();
}
