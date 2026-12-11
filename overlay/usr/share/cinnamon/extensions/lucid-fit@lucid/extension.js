// Lucid Window Fit — part of Lucid's desktop.
//  * New windows open at a size that fits the screen (centered), never filling or spilling off it.
//  * Windows always stay fully on screen, also when the screen or Size changes.
//  * Snap layouts like Windows 11: Super+Z, or drag a window to the top of the screen, shows the layouts.
//    Pick a spot and the window snaps there; then Snap Assist offers your other windows for the empty spots.
//  * Mac-style edge tiling: drag a window to the left or right edge for half the screen, to a corner for a quarter
//    (Lucid's built-in edge tiling). Hold Alt (Mac's Option) while dragging to see every tile spot right away:
//    halves, quarters, top and bottom, and Fill. Drag a tiled window away and it goes back to its own size.
//    Double-click a title bar to fill the screen.
//  * Mac-style tiling keys: Super+Alt+F fill, Super+Alt+C center, Super+Alt+B back to the size it had before.
const Main = imports.ui.main;
const Meta = imports.gi.Meta;
const GLib = imports.gi.GLib;
const Mainloop = imports.mainloop;
const St = imports.gi.St;
const Clutter = imports.gi.Clutter;
const Cinnamon = imports.gi.Cinnamon;

// Settings › Personalization › Animations: when off, everything happens instantly.
let _lucidIface = null;
function anim(ms) {
    try {
        if (!_lucidIface) _lucidIface = new imports.gi.Gio.Settings({schema_id: "org.cinnamon.desktop.interface"});
        return _lucidIface.get_boolean("enable-animations") ? ms : 0;
    } catch (e) { return ms; }
}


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

// Remember each window's own size before it's tiled, so dragging it away brings that size back (like a Mac).
let ownSize = new Map();   // window id -> {own: [x,y,w,h], tiled: [x,y,w,h]}

function wid(w) { return w.get_stable_sequence(); }

function snapTo(w, r) {
    if (!w) return;
    let cur = w.get_frame_rect(), prev = ownSize.get(wid(w));
    let own = [cur.x, cur.y, cur.width, cur.height];
    if (prev && (sameRect(cur, prev.tiled) || w.get_maximized())) own = prev.own;   // already tiled: keep its own size
    ownSize.set(wid(w), {own: own, tiled: r});
    if (w.get_maximized()) w.unmaximize(Meta.MaximizeFlags.BOTH);
    if (w.is_fullscreen()) w.unmake_fullscreen();
    w.move_resize_frame(true, r[0], r[1], r[2], r[3]);
    w.activate(global.get_current_time());
}

function sameRect(a, r) {
    return r && Math.abs(a.x - r[0]) < 8 && Math.abs(a.y - r[1]) < 8 && Math.abs(a.width - r[2]) < 8 && Math.abs(a.height - r[3]) < 8;
}

// ------------------------------------------------------------------ Mac-style tile spots (hold Alt while dragging)
// 3 x 3: top-left quarter, top half, top-right quarter / left half, Fill, right half / bottom quarters and half.
const SPOTS = [
    [[0, 0, .5, .5], "Top left"], [[0, 0, 1, .5], "Top"], [[.5, 0, .5, .5], "Top right"],
    [[0, 0, .5, 1], "Left"], [[0, 0, 1, 1], "Fill"], [[.5, 0, .5, 1], "Right"],
    [[0, .5, .5, .5], "Bottom left"], [[0, .5, 1, .5], "Bottom"], [[.5, .5, .5, .5], "Bottom right"],
];
const SW = 96, SH = 64;
let grid = null;

class TileGrid {
    constructor(win) {
        this.win = win; this.hot = null;
        this.mon = win.get_monitor();
        this.wa = global.workspace_manager.get_active_workspace().get_work_area_for_monitor(this.mon);
        this.acc = accent();
        // where the window will go
        this.preview = new St.Widget({style: "border-radius: 12px; border: 2px solid " + this.acc + "; background-color: rgba(255,255,255,0.06);", visible: false});
        Main.layoutManager.addChrome(this.preview, {affectsStruts: false});
        this.actor = new St.Widget({layout_manager: new Clutter.GridLayout(), reactive: false,
            style: "background-color: rgba(18,16,34,0.94); border: 1px solid rgba(255,255,255,0.10); border-radius: 16px; padding: 12px;"});
        let gl = this.actor.layout_manager;
        gl.set_row_spacing(10); gl.set_column_spacing(10);
        this.spots = [];
        SPOTS.forEach((sp, i) => {
            let box = new St.BoxLayout({vertical: true, style: "spacing: 4px;"});
            let tile = new St.Widget({layout_manager: new Clutter.FixedLayout(), width: SW, height: SH,
                style: "border-radius: 8px; background-color: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.12);"});
            let z = sp[0];
            let fillPart = new St.Widget({x: Math.round(z[0] * SW) + 3, y: Math.round(z[1] * SH) + 3,
                                          width: Math.round(z[2] * SW) - 6, height: Math.round(z[3] * SH) - 6});
            tile.add_child(fillPart);
            let label = new St.Label({text: sp[1], style: "font-size: 8.5pt; color: rgba(236,234,246,0.75); text-align: center;"});
            box.add_child(tile); box.add_child(label);
            gl.attach(box, i % 3, Math.floor(i / 3), 1, 1);
            this.spots.push([tile, fillPart, i]);
            this.paint(fillPart, false);
        });
        Main.layoutManager.addChrome(this.actor, {affectsStruts: false});
        let m = Main.layoutManager.monitors[this.mon];
        let [, natW] = this.actor.get_preferred_width(-1), [, natH] = this.actor.get_preferred_height(-1);
        this.actor.set_position(m.x + Math.round((m.width - natW) / 2), m.y + Math.round((m.height - natH) / 2));
        this.actor.set_opacity(0);
        this.actor.ease({opacity: 255, duration: anim(120), mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }
    paint(part, on) {
        part.set_style("border-radius: 5px; background-color: " + (on ? this.acc : "rgba(255,255,255,0.22)") + ";");
    }
    track(x, y) {
        let hit = null;
        for (let sp of this.spots) {
            let [bx, by] = sp[0].get_transformed_position(), [bw, bh] = sp[0].get_transformed_size();
            if (x >= bx - 4 && x <= bx + bw + 4 && y >= by - 4 && y <= by + bh + 22) { hit = sp; break; }
        }
        if (hit === this.hot) return;
        if (this.hot) this.paint(this.hot[1], false);
        this.hot = hit;
        if (hit) {
            this.paint(hit[1], true);
            let r = zoneRect(this.wa, SPOTS[hit[2]][0]);
            this.preview.set_position(r[0] + 6, r[1] + 6);
            this.preview.set_size(r[2] - 12, r[3] - 12);
            this.preview.show();
        } else {
            this.preview.hide();
        }
    }
    target() { return this.hot ? zoneRect(this.wa, SPOTS[this.hot[2]][0]) : null; }
    close() {
        if (this.closed) return;
        this.closed = true;
        Main.layoutManager.removeChrome(this.actor); this.actor.destroy();
        Main.layoutManager.removeChrome(this.preview); this.preview.destroy();
        if (grid === this) grid = null;
    }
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
        this.actor.ease({opacity: 255, duration: anim(140), mode: Clutter.AnimationMode.EASE_OUT_QUAD});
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
        box.ease({opacity: 255, duration: anim(140)});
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

// ------------------------------------------------------------------ Mac-style tiling keys
let before = new Map();     // window id -> where it was before the last Fill / Center

function keyWin() {
    let w = global.display.focus_window;
    return w && w.get_window_type() === Meta.WindowType.NORMAL && !w.is_fullscreen() ? w : null;
}

function remember(w) {
    let r = w.get_frame_rect();
    before.set(wid(w), [r.x, r.y, r.width, r.height]);
}

function fillWin() {
    let w = keyWin(); if (!w) return;
    remember(w);
    let a = wa(w);
    snapTo(w, [a.x, a.y, a.width, a.height]);
}

function centerWin() {
    let w = keyWin(); if (!w) return;
    remember(w);
    if (w.get_maximized()) w.unmaximize(Meta.MaximizeFlags.BOTH);
    let a = wa(w), r = w.get_frame_rect();
    let nw = Math.min(r.width, a.width), nh = Math.min(r.height, a.height);
    w.move_resize_frame(true, a.x + Math.round((a.width - nw) / 2), a.y + Math.round((a.height - nh) / 2), nw, nh);
}

function backWin() {
    let w = keyWin(); if (!w) return;
    let r = before.get(wid(w));
    let t = ownSize.get(wid(w));
    if (!r && t && sameRect(w.get_frame_rect(), t.tiled)) r = t.own;
    if (!r) return;
    if (w.get_maximized()) w.unmaximize(Meta.MaximizeFlags.BOTH);
    w.move_resize_frame(true, r[0], r[1], r[2], r[3]);
    before.delete(wid(w));
    ownSize.delete(wid(w));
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
    // Dragging a tiled window away: it goes back to its own size, staying under the pointer (like a Mac).
    let saved = ownSize.get(wid(win));
    if (saved && op === Meta.GrabOp.MOVING && sameRect(win.get_frame_rect(), saved.tiled)) {
        let [px, py] = global.get_pointer(), r = win.get_frame_rect();
        let ow = saved.own[2], oh = saved.own[3];
        let rel = Math.min(Math.max((px - r.x) / Math.max(r.width, 1), 0.1), 0.9);
        win.move_resize_frame(true, Math.round(px - ow * rel), r.y, ow, oh);
        ownSize.delete(wid(win));
    }
    dragPoll = Mainloop.timeout_add(40, () => {
        let [x, y, mods] = global.get_pointer();
        let m = Main.layoutManager.monitors[win.get_monitor()] || Main.layoutManager.primaryMonitor;
        let alt = (mods & Clutter.ModifierType.MOD1_MASK) !== 0;
        // Hold Alt: every tile spot, right away
        if (alt && !grid && !picker) grid = new TileGrid(win);
        if (grid) {
            if (!alt) grid.close();
            else { grid.track(x, y); return true; }
        }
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
    if (grid) {
        let r = grid.target(), w = grid.win;
        grid.close();
        if (r) Mainloop.timeout_add(60, () => { snapTo(w, r); return false; });
        return;
    }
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
    Main.keybindingManager.addHotKey("lucid-fill", "<Super><Alt>f", fillWin);
    Main.keybindingManager.addHotKey("lucid-center", "<Super><Alt>c", centerWin);
    Main.keybindingManager.addHotKey("lucid-back", "<Super><Alt>b", backWin);
    sigs.push([global.display, global.display.connect("grab-op-begin", onGrabBegin)]);
    sigs.push([global.display, global.display.connect("grab-op-end", onGrabEnd)]);
}

function disable() {
    sigs.forEach(([o, id]) => o.disconnect(id));
    sigs = [];
    Main.keybindingManager.removeHotKey("lucid-snap");
    ["lucid-fill", "lucid-center", "lucid-back"].forEach(k => Main.keybindingManager.removeHotKey(k));
    stopPoll();
    if (picker) picker.close();
    if (assist) assist.close();
    if (grid) grid.close();
}
