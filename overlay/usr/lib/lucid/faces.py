"""Account pictures: Lucid's 16 pictures, your own photo, or one from the camera.

Used by Lucid Setup (pick your picture during install) and Settings › Accounts › Change your picture.
A picture is saved to ~/.face and handed to the sign-in screen through AccountsService (your own account only).
"""
import json, os, shutil, subprocess

FACES_JSON = "/usr/share/lucid/faces/faces.json"


def lucid_faces():
    try:
        return [f for f in json.load(open(FACES_JSON)) if os.path.exists(f["file"])]
    except Exception:
        return []


def square(src, out, size=512):
    """Crop to a centered square and save as JPEG (keeps the whole face, cuts only the sides)."""
    from PIL import Image
    im = Image.open(src).convert("RGB")
    w, h = im.size
    s = min(w, h)
    im = im.crop(((w - s) // 2, max(0, (h - s) // 3), (w - s) // 2 + s, max(0, (h - s) // 3) + s)).resize((size, size))
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    im.save(out, quality=92)
    return out


def camera_shot(out, device=0):
    """Take one picture with the camera. Returns the path, or None if there's no camera."""
    try:
        import cv2
    except Exception:
        return None
    cam = cv2.VideoCapture(device)
    if not cam.isOpened():
        return None
    frame = None
    for _ in range(20):            # let the camera settle its exposure
        ok, f = cam.read()
        if ok:
            frame = f
    cam.release()
    if frame is None:
        return None
    tmp = out + ".raw.jpg"
    cv2.imwrite(tmp, frame)
    try:
        return square(tmp, out)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def set_face(src):
    """Use this picture for your account: ~/.face plus the sign-in screen."""
    home = os.path.expanduser("~")
    dst = os.path.join(home, ".face")
    square(src, dst)
    try:
        uid = os.getuid()
        subprocess.run(["gdbus", "call", "--system", "--dest", "org.freedesktop.Accounts",
                        "--object-path", "/org/freedesktop/Accounts/User%d" % uid,
                        "--method", "org.freedesktop.Accounts.User.SetIconFile", dst],
                       capture_output=True, timeout=10)
    except Exception:
        pass
    return dst


def picker(on_pick, parent_getter, size=88):
    """A grid of Lucid's 16 pictures plus "Your own photo" and "Use the camera".
    on_pick(path) runs with the picture's file. Sharp corners; the picked one gets an outline."""
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gdk, GLib, Gtk
    css = b""".face-cell { padding: 4px; border: 1px solid rgba(255,255,255,0.12); border-radius: 0; }
.face-cell:hover { border-color: rgba(143,123,255,0.6); }
.face-cell.face-on { border: 2px solid #8F7BFF; }
.face-name { font-size: 9pt; opacity: 0.8; }"""
    try:
        import lucidui
        css = lucidui.themed_css(css)
    except Exception:
        pass
    prov = Gtk.CssProvider(); prov.load_from_data(css)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 4)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=8, min_children_per_line=4,
                       column_spacing=10, row_spacing=10, homogeneous=True)
    cells = []

    def mark(cell):
        for c in cells:
            c.remove_css_class("face-on")
        if cell:
            cell.add_css_class("face-on")

    for f in lucid_faces():
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        col.add_css_class("face-cell")
        pic = Gtk.Picture.new_for_filename(f["file"])
        pic.set_size_request(size, size)
        pic.set_content_fit(Gtk.ContentFit.COVER)
        col.append(pic)
        col.append(Gtk.Label(label=f["name"], css_classes=["face-name"]))
        g = Gtk.GestureClick()
        g.connect("released", lambda *_a, f=f, col=col: (mark(col), on_pick(f["file"])))
        col.add_controller(g)
        col.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        cells.append(col)
        grid.append(col)
    box.append(grid)
    row = Gtk.Box(spacing=10)
    own = Gtk.Button(label="Your own photo")
    cam = Gtk.Button(label="Use the camera")
    note = Gtk.Label(label="", xalign=0, css_classes=["face-name"])

    def chose_file(dlg, res):
        try:
            fl = dlg.open_finish(res)
        except GLib.Error:
            return
        mark(None)
        on_pick(fl.get_path())
        note.set_text("Your photo: " + os.path.basename(fl.get_path()))

    def open_file(_b):
        d = Gtk.FileDialog(title="Choose a picture")
        flt = Gtk.FileFilter(); flt.set_name("Pictures"); flt.add_mime_type("image/*")
        store = Gio_list(flt)
        if store is not None:
            d.set_filters(store)
        d.open(parent_getter(), None, chose_file)

    def shoot(_b):
        note.set_text("Look at the camera…")
        out = os.path.join(GLib.get_user_cache_dir(), "lucid-camera-face.jpg")

        def run():
            r = camera_shot(out)
            GLib.idle_add(lambda: (done(r), False)[1])

        def done(r):
            if r:
                mark(None)
                on_pick(r)
                note.set_text("Picture taken. Press again to retake it.")
            else:
                note.set_text("No camera found. Pick one of Lucid's pictures or your own photo.")
        import threading
        threading.Thread(target=run, daemon=True).start()

    own.connect("clicked", open_file)
    cam.connect("clicked", shoot)
    row.append(own); row.append(cam); row.append(note)
    box.append(row)
    return box


def Gio_list(flt):
    try:
        from gi.repository import Gio, Gtk
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(flt)
        return store
    except Exception:
        return None


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "set":
        print(set_face(sys.argv[2]))
    elif len(sys.argv) > 2 and sys.argv[1] == "camera":
        print(camera_shot(sys.argv[2]) or "no camera")
    else:
        print(json.dumps(lucid_faces(), indent=1))
