// Lucid Window Fit — part of Lucid's desktop.
//  * New windows open at a size that fits the screen (centered), never filling or spilling off it.
//  * Windows always stay fully on screen, also when the screen or Size changes.
//  * Super+Z lays out the open windows: 2 = halves, 3 = one big + two small, 4 = corners, more = grid.
const Main = imports.ui.main;
const Meta = imports.gi.Meta;
const GLib = imports.gi.GLib;
const Mainloop = imports.mainloop;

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

function arrange() {
    let ws = global.workspace_manager.get_active_workspace();
    let focus = global.display.focus_window;
    let mon = focus ? focus.get_monitor() : global.display.get_current_monitor();
    let wins = global.display.sort_windows_by_stacking(
        allWindows().filter(w => w.get_workspace() === ws && w.get_monitor() === mon &&
            w.get_window_type() === Meta.WindowType.NORMAL && !w.minimized && !w.is_skip_taskbar())).reverse();
    if (!wins.length) return;
    let a = ws.get_work_area_for_monitor(mon);
    let n = wins.length, slots = [];
    let H = (x, y, w, h) => slots.push([a.x + Math.round(x * a.width), a.y + Math.round(y * a.height),
                                        Math.round(w * a.width), Math.round(h * a.height)]);
    if (n === 1) H(0, 0, 1, 1);
    else if (n === 2) { H(0, 0, .5, 1); H(.5, 0, .5, 1); }
    else if (n === 3) { H(0, 0, .5, 1); H(.5, 0, .5, .5); H(.5, .5, .5, .5); }
    else {
        let cols = Math.ceil(Math.sqrt(n)), rows = Math.ceil(n / cols);
        for (let i = 0; i < n; i++) {
            let r = Math.floor(i / cols), c = i % cols;
            let inRow = (r === rows - 1) ? n - r * cols : cols;      // last row fills the width
            H(c / inRow, r / rows, 1 / inRow, 1 / rows);
        }
    }
    wins.forEach((w, i) => {
        if (w.get_maximized()) w.unmaximize(Meta.MaximizeFlags.BOTH);
        if (w.is_fullscreen()) w.unmake_fullscreen();
        let [x, y, ww, hh] = slots[i];
        w.move_resize_frame(true, x, y, ww, hh);
    });
}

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
    Main.keybindingManager.addHotKey("lucid-arrange", "<Super>z", arrange);
}

function disable() {
    sigs.forEach(([o, id]) => o.disconnect(id));
    sigs = [];
    Main.keybindingManager.removeHotKey("lucid-arrange");
}
