#!/usr/bin/python3 -I
"""Lucid Sign-in face check (runs as root, started by lucid-signin-helper or lucid-signin-admin).

  face.py cameras              list cameras as JSON (which ones are infrared)
  face.py enroll USER CAMERA   learn your face (CAMERA = /dev/videoN or "auto")
  face.py check USER [PLACE]   0 = it's you (PLACE: signin | lock | admin)
  face.py test USER            like check, prints how close the match is
  face.py emitter CAMERA       find the switch that turns on the infrared light (Windows Hello cameras)

Security: the infrared camera is required for the strongest sign-in, like Windows Hello: photos and
phone screens don't show up in infrared. On a normal camera Lucid matches more strictly, asks you to
turn your head (a photo can't), and never lets the face approve admin prompts.

Face finding: YuNet (MIT license). Face matching: SFace (Apache 2.0). Both from the OpenCV model zoo.
"""
import glob, json, os, sys, time

DIR = "/var/lib/lucid/signin"
MODELS = "/usr/share/lucid/face"
DETECT = os.path.join(MODELS, "face_detection_yunet_2023mar.onnx")
MATCH = os.path.join(MODELS, "face_recognition_sface_2021dec.onnx")
THRESHOLD = 0.42      # cosine similarity with the infrared camera; OpenCV suggests 0.363, Lucid is stricter
THRESHOLD_COLOR = 0.52  # the normal camera has to match much more closely
EMITTER = os.path.join(DIR, "ir-emitter.json")
SAMPLES = 6


def say(**kw):
    print(json.dumps(kw), flush=True)


def cv():
    import cv2  # noqa
    return cv2


def open_cam(path):
    cv2 = cv()
    cap = cv2.VideoCapture(path, cv2.CAP_V4L2)
    if not cap.isOpened():
        return None
    return cap


def frame_info(fr):
    import numpy as np
    if fr is None:
        return None
    gray = fr.ndim == 2 or (fr.ndim == 3 and np.abs(fr[..., 0].astype(int) - fr[..., 2].astype(int)).mean() < 2.5)
    return {"ir": bool(gray), "bright": float(fr.mean()), "w": fr.shape[1], "h": fr.shape[0]}


def cameras():
    out = []
    for dev in sorted(glob.glob("/dev/video*"), key=lambda p: int(p[10:]) if p[10:].isdigit() else 99):
        cap = open_cam(dev)
        if cap is None:
            continue
        fr = None
        for _ in range(8):
            ok, f = cap.read()
            if ok:
                fr = f
        cap.release()
        info = frame_info(fr)
        if info:
            info["path"] = dev
            out.append(info)
    return out


def best_camera():
    cams = cameras()
    ir = [c for c in cams if c["ir"]]
    return (ir or cams or [None])[0], cams


class Face:
    def __init__(self):
        cv2 = cv()
        self.cv2 = cv2
        self.det = cv2.FaceDetectorYN.create(DETECT, "", (320, 320), 0.8, 0.3, 5000)
        self.rec = cv2.FaceRecognizerSF.create(MATCH, "")

    def embed(self, fr):
        cv2 = self.cv2
        if fr.ndim == 2:
            fr = cv2.cvtColor(fr, cv2.COLOR_GRAY2BGR)
        h, w = fr.shape[:2]
        self.det.setInputSize((w, h))
        _, faces = self.det.detect(fr)
        if faces is None or len(faces) == 0:
            return None, 0
        f = max(faces, key=lambda r: r[2] * r[3])          # the closest face
        if f[2] < w * 0.12:                                   # too far away
            return None, 1
        crop = self.rec.alignCrop(fr, f)
        return self.rec.feature(crop).flatten(), 1

    def score(self, a, b):
        import numpy as np
        return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


# ------------------------------------------------------------------ the infrared light
# Many Windows Hello cameras only switch their infrared light on when Windows sends a vendor command
# (a "UVC extension unit" control). Lucid finds that command by itself: it tries the camera's extension
# controls one at a time and watches whether the infrared picture lights up. The one that works is saved
# and sent every time face sign-in starts. Anything it tries that doesn't help is put back the way it was.
UVCIOC_CTRL_QUERY = 0xC0107521
SET_CUR, GET_CUR, GET_MIN, GET_MAX, GET_RES, GET_LEN, GET_INFO, GET_DEF = 0x01, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87


def xu_query(fd, unit, sel, query, size, data=None):
    import ctypes, fcntl, struct
    buf = ctypes.create_string_buffer(bytes(data) if data is not None else size, size)
    arg = struct.pack("BBBxHxxQ", unit, sel, query, size, ctypes.addressof(buf))
    fcntl.ioctl(fd, UVCIOC_CTRL_QUERY, bytearray(arg))
    return list(buf.raw[:size])


def xu_len(fd, unit, sel):
    try:
        b = xu_query(fd, unit, sel, GET_LEN, 2)
        n = b[0] | (b[1] << 8)
        return n if 0 < n <= 64 else 0
    except OSError:
        return 0


def cam_name(dev):
    try:
        return open("/sys/class/video4linux/%s/name" % os.path.basename(dev)).read().strip()
    except OSError:
        return ""


def emitter_apply(dev):
    """Send the saved 'infrared light on' command to this camera. True if one was sent."""
    try:
        e = json.load(open(EMITTER))
    except Exception:
        return False
    if e.get("name") and cam_name(dev) and e["name"] != cam_name(dev):
        return False
    try:
        fd = os.open(dev, os.O_RDWR)
        try:
            xu_query(fd, e["unit"], e["selector"], SET_CUR, len(e["data"]), e["data"])
        finally:
            os.close(fd)
        return True
    except OSError:
        return False


def lit(cap, frames=12):
    """Average brightness of the next frames (the infrared light makes it jump)."""
    vals = []
    for _ in range(frames):
        ok, fr = cap.read()
        if ok:
            vals.append(float(fr.mean()))
    vals.sort()
    return vals[len(vals) // 2] if vals else 0.0


def emitter_find(dev):
    cap = open_cam(dev)
    if cap is None:
        say(error="The infrared camera couldn't be opened."); return 3
    base = lit(cap, 20)
    say(msg="Looking for the switch that turns on the infrared light…", base=round(base, 1))
    if base >= 30:
        cap.release()
        say(done=True, already=True, msg="The infrared light is already on.")
        return 0
    fd = os.open(dev, os.O_RDWR)
    found = None
    tried = 0
    try:
        controls = [(u, sel, n) for u in range(1, 32) for sel in range(1, 32) for n in [xu_len(fd, u, sel)] if n]
        say(controls=len(controls))
        for i, (u, sel, n) in enumerate(controls):
            try:
                cur = xu_query(fd, u, sel, GET_CUR, n)
            except OSError:
                continue
            cands = []
            try:
                mx = xu_query(fd, u, sel, GET_MAX, n)
                cands.append(mx)
            except OSError:
                mx = None
            # common patterns: turn a flag byte on, or raise one byte to its highest value
            for b in range(min(n, 8)):
                for v in (1, 2, 3, mx[b] if mx else 255):
                    c = cur[:]; c[b] = v
                    if c != cur and c not in cands:
                        cands.append(c)
            for c in cands[:10]:
                tried += 1
                try:
                    xu_query(fd, u, sel, SET_CUR, n, c)
                except OSError:
                    continue
                level = lit(cap, 10)
                if level >= max(30.0, base * 3 + 10):
                    found = {"unit": u, "selector": sel, "data": c, "name": cam_name(dev), "level": round(level, 1)}
                    break
                try:
                    xu_query(fd, u, sel, SET_CUR, n, cur)        # put it back
                except OSError:
                    pass
            say(progress=i + 1, total=len(controls))
            if found:
                break
    finally:
        os.close(fd)
        cap.release()
    if not found:
        say(error="Lucid couldn't find this camera's infrared light switch. Face sign-in can use the normal camera instead, with extra checks.")
        return 1
    os.makedirs(DIR, mode=0o711, exist_ok=True)
    with open(EMITTER, "w") as f:
        json.dump(found, f)
    os.chmod(EMITTER, 0o600)
    say(done=True, msg="The infrared light works now.")
    return 0


def user_dir(user):
    d = os.path.join(DIR, user)
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def enroll(user, cam):
    import numpy as np
    if cam == "auto":
        c, _ = best_camera()
        if not c:
            say(error="No camera found."); return 3
        cam = c["path"]
    cap = open_cam(cam)
    if cap is None:
        say(error="That camera couldn't be opened."); return 3
    emitter_apply(cam)
    first = lit(cap, 15)
    info0 = None
    ok0, fr0 = cap.read()
    if ok0:
        info0 = frame_info(fr0)
    if info0 and info0["ir"] and first < 12:
        cap.release()
        say(msg="Turning on the infrared light…", finding=True)
        if emitter_find(cam) != 0:
            say(dark=True)
            return 1
        cap = open_cam(cam)
        emitter_apply(cam)
    fc = Face()
    feats, start, dark, ir = [], time.monotonic(), 0, None
    say(progress=0, total=SAMPLES, msg="Look at the camera")
    while len(feats) < SAMPLES and time.monotonic() - start < 25:
        ok, fr = cap.read()
        if not ok:
            continue
        info = frame_info(fr)
        ir = info["ir"] if ir is None else ir
        if info["bright"] < 12:
            dark += 1
            if dark == 30:
                say(dark=True, msg="The picture is dark. The infrared light may not be turning on.")
            continue
        e, seen = fc.embed(fr)
        if e is None:
            if not seen:
                say(progress=len(feats), total=SAMPLES, msg="Move into view")
            continue
        if feats and max(fc.score(e, x) for x in feats) > 0.97:
            continue                                   # same shot again; wait for a little movement
        feats.append(e)
        say(progress=len(feats), total=SAMPLES, msg="Hold still… turn your head a little")
        time.sleep(0.25)
    cap.release()
    if len(feats) < SAMPLES:
        say(error="Couldn't see your face clearly. Try again with your face in the middle and good light."
            if not dark else "The camera picture stayed dark, so your face couldn't be seen.")
        return 1
    d = user_dir(user)
    np.save(os.path.join(d, "face.npy"), np.array(feats, dtype=np.float32))
    with open(os.path.join(d, "face.json"), "w") as f:
        json.dump({"camera": cam, "ir": bool(ir), "when": int(time.time())}, f)
    say(done=True, ir=bool(ir), msg="Your face is set up")
    return 0


def landmarks_yaw(face_row):
    """How far the head is turned, from the face's eye and nose points (0 = straight on)."""
    rx, ry, lx, ly, nx, ny = face_row[4], face_row[5], face_row[6], face_row[7], face_row[8], face_row[9]
    eye = ((lx - rx) ** 2 + (ly - ry) ** 2) ** 0.5 or 1.0
    return (nx - (rx + lx) / 2.0) / eye


def check(user, verbose=False, place="signin"):
    import numpy as np
    d = os.path.join(DIR, user)
    try:
        saved = np.load(os.path.join(d, "face.npy"))
        meta = json.load(open(os.path.join(d, "face.json")))
    except Exception:
        return 2
    cam, enrolled_ir = meta["camera"], bool(meta.get("ir"))
    if not enrolled_ir and place == "admin":
        return 2                                   # the normal camera never approves admin prompts
    cap = open_cam(cam)
    if cap is None:
        return 3
    if enrolled_ir:
        emitter_apply(cam)
    fc = Face()
    best, start, hits, frontal, turned = 0.0, time.monotonic(), 0, False, False
    limit = 3.0 if enrolled_ir else 6.0
    try:
        while time.monotonic() - start < limit:
            ok, fr = cap.read()
            if not ok or fr.mean() < 12:
                continue
            info = frame_info(fr)
            if enrolled_ir and not info["ir"]:
                return 1                           # set up with infrared: only an infrared picture counts
            if fr.ndim == 2:
                fr = fc.cv2.cvtColor(fr, fc.cv2.COLOR_GRAY2BGR)
            h, w = fr.shape[:2]
            fc.det.setInputSize((w, h))
            _, faces = fc.det.detect(fr)
            if faces is None or len(faces) == 0:
                continue
            if len(faces) > 1 and not enrolled_ir:
                continue                           # someone holding a photo next to you
            f = max(faces, key=lambda r: r[2] * r[3])
            if f[2] < w * 0.12:
                continue
            e = fc.rec.feature(fc.rec.alignCrop(fr, f)).flatten()
            sc = max(fc.score(e, x) for x in saved)
            best = max(best, sc)
            if enrolled_ir:
                hits = hits + 1 if sc >= THRESHOLD else 0
                if hits >= 2:                      # two matching pictures in a row
                    if verbose:
                        say(match=True, score=round(sc, 3))
                    return 0
                continue
            # normal camera: match closely face-on, then the head has to turn (a photo can't)
            yaw = landmarks_yaw(f)
            if sc >= THRESHOLD_COLOR and abs(yaw) < 0.12:
                frontal = True
            elif frontal and abs(yaw) > 0.28 and sc >= THRESHOLD_COLOR - 0.12:
                turned = True
            if frontal and turned:
                if verbose:
                    say(match=True, score=round(best, 3), turned=True)
                return 0
    finally:
        cap.release()
    if verbose:
        say(match=False, score=round(best, 3))
    return 1


def main(a):
    if not a:
        print(__doc__); return 3
    if a[0] == "emitter":
        return emitter_find(a[1]) if len(a) > 1 and a[1].startswith("/dev/video") else 3
    if a[0] == "cameras":
        best, cams = best_camera()
        say(cameras=cams, best=best["path"] if best else None)
        return 0
    if len(a) < 2 or not a[1].replace("_", "").replace("-", "").replace(".", "").isalnum():
        return 3
    if a[0] == "enroll":
        return enroll(a[1], a[2] if len(a) > 2 else "auto")
    if a[0] == "check":
        place = a[2] if len(a) > 2 and a[2] in ("signin", "lock", "admin") else "signin"
        return check(a[1], place=place)
    if a[0] == "test":
        return check(a[1], True)
    return 3


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:  # noqa: BLE001
        say(error=str(e))
        sys.exit(3)
