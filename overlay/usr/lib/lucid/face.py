#!/usr/bin/python3 -I
"""Lucid Sign-in face check (runs as root, started by lucid-signin-helper or lucid-signin-admin).

  face.py cameras              list cameras as JSON (which ones are infrared)
  face.py enroll USER CAMERA   learn your face (CAMERA = /dev/videoN or "auto")
  face.py check USER           0 = it's you
  face.py test USER            like check, prints how close the match is

Face finding: YuNet (MIT license). Face matching: SFace (Apache 2.0). Both from the OpenCV model zoo.
"""
import glob, json, os, sys, time

DIR = "/var/lib/lucid/signin"
MODELS = "/usr/share/lucid/face"
DETECT = os.path.join(MODELS, "face_detection_yunet_2023mar.onnx")
MATCH = os.path.join(MODELS, "face_recognition_sface_2021dec.onnx")
THRESHOLD = 0.42      # cosine similarity; OpenCV suggests 0.363, Lucid is stricter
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


def check(user, verbose=False):
    import numpy as np
    d = os.path.join(DIR, user)
    try:
        saved = np.load(os.path.join(d, "face.npy"))
        cam = json.load(open(os.path.join(d, "face.json")))["camera"]
    except Exception:
        return 2
    cap = open_cam(cam)
    if cap is None:
        c, _ = best_camera()
        cap = open_cam(c["path"]) if c else None
        if cap is None:
            return 3
    fc = Face()
    best, start = 0.0, time.monotonic()
    try:
        while time.monotonic() - start < 3.0:
            ok, fr = cap.read()
            if not ok or fr.mean() < 12:
                continue
            e, _ = fc.embed(fr)
            if e is None:
                continue
            s = max(fc.score(e, x) for x in saved)
            best = max(best, s)
            if s >= THRESHOLD:
                if verbose:
                    say(match=True, score=round(s, 3))
                return 0
    finally:
        cap.release()
    if verbose:
        say(match=False, score=round(best, 3))
    return 1


def main(a):
    if not a:
        print(__doc__); return 3
    if a[0] == "cameras":
        best, cams = best_camera()
        say(cameras=cams, best=best["path"] if best else None)
        return 0
    if len(a) < 2 or not a[1].replace("_", "").replace("-", "").replace(".", "").isalnum():
        return 3
    if a[0] == "enroll":
        return enroll(a[1], a[2] if len(a) > 2 else "auto")
    if a[0] == "check":
        return check(a[1])
    if a[0] == "test":
        return check(a[1], True)
    return 3


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:  # noqa: BLE001
        say(error=str(e))
        sys.exit(3)
