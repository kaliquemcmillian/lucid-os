// Lucid Screen Capture — part of Lucid, like Windows' Snipping Tool bar and Game Bar recording.
//   Print Screen      capture bar (Screenshot / Record · Whole screen / Window / Area · sound)
//   Super+Shift+S     snip an area straight away (saved and copied)
//   Super+Alt+R       start / stop recording (uses the bar's last choices)
//   Super+G           capture bar, ready to record
const Main = imports.ui.main;
const St = imports.gi.St;
const GLib = imports.gi.GLib;
const Gio = imports.gi.Gio;
const Clutter = imports.gi.Clutter;
const Mainloop = imports.mainloop;
const ByteArray = imports.byteArray;

// Settings › Personalization › Animations: when off, everything happens instantly.
let _lucidIface = null;
function anim(ms) {
    try {
        if (!_lucidIface) _lucidIface = new imports.gi.Gio.Settings({schema_id: "org.cinnamon.desktop.interface"});
        return _lucidIface.get_boolean("enable-animations") ? ms : 0;
    } catch (e) { return ms; }
}


const CONF = GLib.build_filenamev([GLib.get_user_config_dir(), "lucid", "capture.json"]);
const DEFAULTS = {mode: "shot", target: "area", computer_sound: true, mic: false};
let bar = null, rec = null, vaapi = null;

function readConf() {
    let c = Object.assign({}, DEFAULTS);
    try { let [ok, d] = GLib.file_get_contents(CONF); if (ok) Object.assign(c, JSON.parse(ByteArray.toString(d))); } catch (e) {}
    return c;
}
function saveConf(c) {
    try { GLib.mkdir_with_parents(GLib.path_get_dirname(CONF), 0o755); GLib.file_set_contents(CONF, JSON.stringify(c, null, 2)); } catch (e) {}
}
function accent() {
    try {
        let read = p => { let [ok, d] = GLib.file_get_contents(p); return JSON.parse(ByteArray.toString(d)); };
        let look = read(GLib.build_filenamev([GLib.get_user_config_dir(), "lucid", "look.json"]));
        let styles = read("/usr/share/lucid/looks/styles.json");
        let sid = look.style || styles.default;
        if (look.accents && look.accents[sid]) return look.accents[sid];
        for (let s of styles.styles) if (s.id === sid) return s.accent;
    } catch (e) {}
    return "#8F7BFF";
}
function stamp() { return GLib.DateTime.new_now_local().format("%Y-%m-%d %H-%M-%S"); }
function dir(kind, sub) {
    let base = GLib.get_user_special_dir(kind) || GLib.get_home_dir();
    let d = GLib.build_filenamev([base, sub]);
    GLib.mkdir_with_parents(d, 0o755);
    return d;
}
function run(argv, cb) {     // cb(ok, stdout)
    try {
        let p = new Gio.Subprocess({argv, flags: Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE});
        p.init(null);
        p.communicate_utf8_async(null, null, (pr, res) => {
            let out = "";
            try { [, out] = pr.communicate_utf8_finish(res); } catch (e) {}
            cb(pr.get_successful(), out || "");
        });
    } catch (e) { cb(false, ""); }
}
function notify(title, body) { try { Main.notify(title, body); } catch (e) {} }

// where to capture: "screen" | "window" | "area"  ->  cb([x, y, w, h], windowId) or cb(null)
function choose(target, cb) {
    if (target === "window") {
        run(["xdotool", "selectwindow"], (ok, out) => {
            let id = out.trim();
            if (!ok || !/^\d+$/.test(id)) return cb(null);
            run(["xdotool", "getwindowgeometry", "--shell", id], (ok2, g) => {
                let v = {};
                g.split("\n").forEach(l => { let [k, x] = l.split("="); if (x !== undefined) v[k] = parseInt(x); });
                cb(isNaN(v.WIDTH) ? null : [v.X, v.Y, v.WIDTH, v.HEIGHT], id);
            });
        });
    } else if (target === "area") {
        run(["slop", "-f", "%x %y %w %h", "-b", "2", "-c", "0.56,0.48,1,1"], (ok, out) => {
            let p = out.trim().split(/\s+/).map(Number);
            cb(ok && p.length === 4 && p[2] > 4 && p[3] > 4 ? p : null);
        });
    } else {
        cb([0, 0, global.screen_width, global.screen_height]);
    }
}

function screenshot(target) {
    choose(target, (g, wid) => {
        if (!g) return;
        let path = GLib.build_filenamev([dir(GLib.UserDirectory.DIRECTORY_PICTURES, "Screenshots"), "Lucid Screenshot " + stamp() + ".png"]);
        let argv = target === "window" && wid ? ["maim", "-u", "-i", wid, path]
                 : target === "area" ? ["maim", "-u", "-g", g[2] + "x" + g[3] + "+" + g[0] + "+" + g[1], path]
                 : ["maim", "-u", path];
        // a short wait so the bar and the selection box are gone from the picture
        Mainloop.timeout_add(150, () => {
            run(argv, ok => {
                if (!ok) { notify("Screenshot didn't work", "Try again, or report it in Settings › Help."); return; }
                run(["sh", "-c", "xclip -selection clipboard -t image/png -i \"$1\" &", "sh", path], () => {});
                flash();
                notify("Screenshot saved and copied", "Pictures › Screenshots");
            });
            return false;
        });
    });
}

function flash() {
    let f = new St.Bin({style: "background-color: rgba(255,255,255,0.35);", reactive: false});
    f.set_size(global.screen_width, global.screen_height);
    Main.uiGroup.add_child(f);
    f.ease({opacity: 0, duration: anim(260), mode: Clutter.AnimationMode.EASE_OUT_QUAD, onComplete: () => f.destroy()});
}

// ------------------------------------------------------------------ recording
class Recording {
    constructor(conf, g, quiet) {
        this.conf = conf; this.g = g; this.quiet = !!quiet;
        let [x, y, w, h] = g;
        w -= w % 2; h -= h % 2;
        this.file = GLib.build_filenamev([dir(GLib.UserDirectory.DIRECTORY_VIDEOS, "Lucid Recordings"), "Lucid Recording " + stamp() + ".mp4"]);
        let argv = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"];
        if (vaapi) argv.push("-vaapi_device", "/dev/dri/renderD128");
        argv.push("-thread_queue_size", "1024", "-f", "x11grab", "-framerate", "60", "-draw_mouse", "1",
                  "-video_size", w + "x" + h, "-i", (GLib.getenv("DISPLAY") || ":0") + "+" + x + "," + y);
        let audio = [];
        if (!this.quiet && conf.computer_sound) audio.push(this.monitor());
        if (!this.quiet && conf.mic) audio.push("default");
        this.hasAudio = audio.length > 0;
        audio.forEach(a => argv.push("-thread_queue_size", "1024", "-f", "pulse", "-i", a));
        if (audio.length === 2) argv.push("-filter_complex", "[1:a][2:a]amix=inputs=2:duration=longest:normalize=0[a]", "-map", "0:v", "-map", "[a]");
        else if (audio.length === 1) argv.push("-map", "0:v", "-map", "1:a");
        if (vaapi) argv.push("-vf", "format=nv12,hwupload", "-c:v", "h264_vaapi", "-qp", "20");
        else argv.push("-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p");
        if (audio.length) argv.push("-c:a", "aac", "-b:a", "192k");
        argv.push("-movflags", "+faststart", this.file);
        this.proc = new Gio.Subprocess({argv, flags: Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDERR_SILENCE});
        this.proc.init(null);
        this.start = GLib.get_monotonic_time();
        this.pill();
        this.proc.wait_async(null, () => this.done());
    }
    monitor() {
        try {
            let [ok, out] = GLib.spawn_command_line_sync("pactl get-default-sink");
            let s = ByteArray.toString(out).trim();
            if (ok && s) return s + ".monitor";
        } catch (e) {}
        return "@DEFAULT_MONITOR@";
    }
    pill() {
        let acc = accent();
        this.actor = new St.BoxLayout({vertical: false, reactive: true,
            style: "background-color: rgba(12,10,25,0.92); border: 1px solid rgba(255,255,255,0.10); border-radius: 99px; padding: 6px 8px 6px 14px; spacing: 10px;"});
        this.dot = new St.Label({text: "●", style: "color: #F87171; font-size: 12pt;"});
        this.time = new St.Label({text: "00:00", style: "color: #ECEAF6; font-weight: bold; font-size: 10.5pt;"});
        this.dot.y_align = this.time.y_align = Clutter.ActorAlign.CENTER;
        let stop = new St.Button({label: "Stop", reactive: true, track_hover: true,
            style: "background-color: " + acc + "; color: #0F0D1F; font-weight: bold; border-radius: 99px; padding: 3px 14px;"});
        stop.connect("clicked", () => this.stop());
        this.actor.add_child(this.dot); this.actor.add_child(this.time); this.actor.add_child(stop);
        Main.layoutManager.addChrome(this.actor, {affectsStruts: false});
        let m = Main.layoutManager.primaryMonitor;
        this.actor.set_position(m.x + m.width - 210, m.y + 12);
        this.blink = true;
        this.timer = Mainloop.timeout_add(500, () => {
            let s = Math.floor((GLib.get_monotonic_time() - this.start) / 1e6);
            let t = (s >= 3600 ? Math.floor(s / 3600) + ":" : "") + String(Math.floor(s / 60) % 60).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
            this.time.set_text(t);
            this.blink = !this.blink; this.dot.set_opacity(this.blink ? 255 : 70);
            // after a few seconds the pill fades back so it's barely in the way
            if (s === 4) this.actor.ease({opacity: 120, duration: anim(400)});
            return true;
        });
        this.actor.connect("enter-event", () => this.actor.ease({opacity: 255, duration: anim(150)}));
        this.actor.connect("leave-event", () => this.actor.ease({opacity: 120, duration: anim(300)}));
    }
    stop() {
        if (this.stopping) return;
        this.stopping = true;
        this.time.set_text("Saving…");
        try { let s = this.proc.get_stdin_pipe(); s.write_bytes(new GLib.Bytes([113]), null); s.flush(null); s.close(null); } catch (e) {}
        Mainloop.timeout_add_seconds(20, () => { try { this.proc.force_exit(); } catch (e) {} return false; });
    }
    done() {
        if (this.timer) { GLib.source_remove(this.timer); this.timer = 0; }
        if (this.actor) { Main.layoutManager.removeChrome(this.actor); this.actor.destroy(); this.actor = null; }
        let quick = (GLib.get_monotonic_time() - this.start) < 3e6;
        if (quick && !this.stopping && this.hasAudio) {
            // the sound couldn't be opened: keep going without it rather than losing the recording
            notify("Recording without sound", "Lucid couldn't open the sound. The video is still recording.");
            rec = new Recording(this.conf, this.g, true);
            return;
        }
        let ok = GLib.file_test(this.file, GLib.FileTest.EXISTS);
        notify(ok ? "Recording saved" : "The recording didn't save", ok ? "Videos › Lucid Recordings" : "Report it in Settings › Help.");
        rec = null;
    }
}

function startRecording(conf) {
    if (rec) return;
    choose(conf.target, g => {
        if (!g) return;
        countdown(() => { rec = new Recording(conf, g); });
    });
}

function countdown(then) {
    let n = 3, acc = accent();
    let l = new St.Label({text: "3", style: "font-size: 64pt; font-weight: 800; color: " + acc + "; " +
        "background-color: rgba(12,10,25,0.80); border-radius: 24px; padding: 10px 40px;"});
    Main.uiGroup.add_child(l);
    let m = Main.layoutManager.primaryMonitor;
    l.set_position(m.x + m.width / 2 - 70, m.y + m.height / 2 - 70);
    Mainloop.timeout_add(1000, () => {
        n--;
        if (n > 0) { l.set_text(String(n)); return true; }
        l.destroy();
        Mainloop.timeout_add(120, () => { then(); return false; });
        return false;
    });
}

// ------------------------------------------------------------------ the capture bar
class Bar {
    constructor(mode) {
        this.conf = readConf();
        if (mode) this.conf.mode = mode;
        this.acc = accent();
        this.actor = new St.BoxLayout({vertical: false, reactive: true,
            style: "background-color: rgba(12,10,25,0.95); border: 1px solid rgba(255,255,255,0.10); border-radius: 14px; padding: 8px; spacing: 6px;"});
        Main.layoutManager.addChrome(this.actor, {affectsStruts: false});
        this.build();
        let m = Main.layoutManager.primaryMonitor;
        this.actor.set_opacity(0);
        this.actor.ease({opacity: 255, duration: anim(160)});
        Mainloop.idle_add(() => {
            let [w] = this.actor.get_size();
            this.actor.set_position(m.x + Math.round((m.width - w) / 2), m.y + 18);
            return false;
        });
        this.modal = Main.pushModal(this.actor);
        global.stage.set_key_focus(this.actor);
        this.actor.connect("key-press-event", (a, e) => {
            let k = e.get_key_symbol();
            if (k === Clutter.KEY_Escape) { this.close(); return Clutter.EVENT_STOP; }
            if (k === Clutter.KEY_Return || k === Clutter.KEY_KP_Enter) { this.go(); return Clutter.EVENT_STOP; }
            return Clutter.EVENT_PROPAGATE;
        });
    }
    chip(text, on, cb) {
        let b = new St.Button({label: text, reactive: true, can_focus: true, track_hover: true,
            style: "border-radius: 9px; padding: 6px 12px; font-size: 9.5pt; color: " + (on ? "#0F0D1F" : "#ECEAF6") + "; " +
                   "background-color: " + (on ? this.acc : "rgba(255,255,255,0.07)") + "; font-weight: " + (on ? "bold" : "normal") + ";"});
        b.connect("clicked", cb);
        return b;
    }
    sep() { return new St.Bin({style: "width: 1px; background-color: rgba(255,255,255,0.12); margin: 4px 4px;"}); }
    build() {
        this.actor.destroy_all_children();
        let c = this.conf, set = (k, v) => { c[k] = v; saveConf(c); this.build(); };
        this.actor.add_child(this.chip("Screenshot", c.mode === "shot", () => set("mode", "shot")));
        this.actor.add_child(this.chip("Record", c.mode === "rec", () => set("mode", "rec")));
        this.actor.add_child(this.sep());
        for (let [k, t] of [["screen", "Whole screen"], ["window", "Window"], ["area", "Area"]])
            this.actor.add_child(this.chip(t, c.target === k, () => set("target", k)));
        if (c.mode === "rec") {
            this.actor.add_child(this.sep());
            this.actor.add_child(this.chip((c.computer_sound ? "✓ " : "") + "Computer sound", c.computer_sound, () => set("computer_sound", !c.computer_sound)));
            this.actor.add_child(this.chip((c.mic ? "✓ " : "") + "Microphone", c.mic, () => set("mic", !c.mic)));
        }
        this.actor.add_child(this.sep());
        let go = new St.Button({label: c.mode === "rec" ? "Start recording" : "Capture", reactive: true, can_focus: true, track_hover: true,
            style: "border-radius: 9px; padding: 6px 16px; font-weight: bold; color: #0F0D1F; background-color: " + (c.mode === "rec" ? "#F87171" : this.acc) + ";"});
        go.connect("clicked", () => this.go());
        this.actor.add_child(go);
        this.actor.add_child(this.chip("✕", false, () => this.close()));
    }
    go() {
        let c = this.conf;
        this.close();
        Mainloop.timeout_add(180, () => {
            if (c.mode === "rec") startRecording(c); else screenshot(c.target);
            return false;
        });
    }
    close() {
        if (this.closed) return;
        this.closed = true;
        if (this.modal) Main.popModal(this.actor);
        Main.layoutManager.removeChrome(this.actor);
        this.actor.destroy();
        bar = null;
    }
}

function openBar(mode) {
    if (rec) { rec.stop(); return; }          // the bar's key while recording = stop
    if (bar) { bar.close(); return; }
    bar = new Bar(mode);
}

function init() {}

function enable() {
    run(["ffmpeg", "-v", "error", "-vaapi_device", "/dev/dri/renderD128", "-f", "lavfi", "-i", "testsrc=s=256x144:d=0.2",
         "-vf", "format=nv12,hwupload", "-c:v", "h264_vaapi", "-f", "null", "-"], ok => { vaapi = ok; });
    Main.keybindingManager.addHotKey("lucid-capture-bar", "Print", () => openBar(null));
    Main.keybindingManager.addHotKey("lucid-capture-snip", "<Super><Shift>s", () => { if (!bar && !rec) screenshot("area"); });
    Main.keybindingManager.addHotKey("lucid-capture-record", "<Super><Alt>r", () => { if (rec) rec.stop(); else startRecording(readConf()); });
    Main.keybindingManager.addHotKey("lucid-capture-game", "<Super>g", () => openBar("rec"));
}

function disable() {
    for (let k of ["lucid-capture-bar", "lucid-capture-snip", "lucid-capture-record", "lucid-capture-game"])
        Main.keybindingManager.removeHotKey(k);
    if (bar) bar.close();
    if (rec) rec.stop();
}
