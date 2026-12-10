// A Lucid widget pinned to the desktop. Which one it shows is kept in ~/.config/lucid/widgets.json.
const Desklet = imports.ui.desklet;
const PopupMenu = imports.ui.popupMenu;
const Settings = imports.ui.settings;
const GLib = imports.gi.GLib;
const Gio = imports.gi.Gio;

imports.searchPath.unshift("/usr/share/lucid/widgets");
const W = imports.widgets;

class LucidWidget extends Desklet.Desklet {
    constructor(metadata, id) {
        super(metadata, id);
        this.id = id;
        let c = W.Store.load();
        this.kind = c.desktop[String(id)] || "clock";
        this.w = W.make(this.kind);
        if (this.w) this.setContent(this.w.actor);
        let item = new PopupMenu.PopupMenuItem("Move to the widget board");
        item.connect("activate", () => this.toBoard());
        this._menu.addMenuItem(item);
    }
    toBoard() {
        W.Store.update(c => {
            delete c.desktop[String(this.id)];
            if (c.board.indexOf(this.kind) < 0) c.board.push(this.kind);
        });
        let s = new Gio.Settings({schema_id: "org.cinnamon"});
        let list = s.get_strv("enabled-desklets").filter(e => e.split(":")[1] !== String(this.id) || e.split(":")[0] !== "lucid-widget@lucid");
        s.set_strv("enabled-desklets", list);
    }
    on_desklet_removed() {
        if (this.w) this.w.destroy();
        this.w = null;
    }
}

function main(metadata, id) {
    return new LucidWidget(metadata, id);
}
