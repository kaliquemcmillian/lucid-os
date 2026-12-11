"""Lucid's voices: Malik, John, Joe, Simone, Norma and Kristin. Runs offline on this computer (Piper).

  voice.py list                         the voices, as JSON
  voice.py say [--voice ID] [--out F.wav] TEXT     speak (or save) text
Runs with Lucid's voice engine: /usr/lib/lucid/voice-env/bin/python3. `lucid-say` is the easy way in.
"""
import json, os, re, subprocess, sys, tempfile, wave

DIR = "/usr/share/lucid/voices"
PREF = os.path.expanduser("~/.config/lucid/voice.json")
DEFAULT = "malik"
VOWELS = set("aeiouæɑɐɒɔəɛɜɪʊʌ")
VOICELESS = set("ptkfsθʃ")
# English sounds a Hindi/Urdu speaker says differently (how Norma's North Indian accent works)
NORTH_INDIAN = {"ɹ": "ɾ", "ɚ": "əɾ", "ɝ": "əɾ", "æ": "ɛ", "ʌ": "ə", "ɐ": "ə", "ɑ": "aː", "ɒ": "ɔ", "ɜ": "ə", "ᵻ": "ɪ",
                "θ": "t̪ʰ", "ð": "d̪", "w": "ʋ", "v": "ʋ", "t": "ʈ", "d": "ɖ", "ɫ": "l", "ʔ": ""}


def voices():
    try:
        return json.load(open(os.path.join(DIR, "voices.json")))["voices"]
    except Exception:
        return []


def chosen():
    try:
        v = json.load(open(PREF)).get("voice")
    except Exception:
        v = None
    ids = [x["id"] for x in voices()]
    return v if v in ids else (DEFAULT if DEFAULT in ids else (ids[0] if ids else None))


def _country(ph, idmap):
    out, i, stressed = [], 0, False
    while i < len(ph):
        p = ph[i]
        nxt = ph[i + 1] if i + 1 < len(ph) else ""
        nxt2 = ph[i + 2] if i + 2 < len(ph) else ""
        if p == "ˈ":
            stressed = True
        if p == "a" and nxt == "ɪ" and nxt2 not in VOICELESS:      # "I" -> "Ah"
            out += ["a", "ː"]; i += 2; stressed = False; continue
        out.append(p)
        if stressed and p in VOWELS:                                 # stretch the stressed vowel
            if nxt not in VOWELS and nxt != "ː":
                out.append("ː")
            stressed = False
        i += 1
    return [c for c in out if c in idmap]


def _north_indian(ph, idmap):
    out = []
    for p in ph:
        cand = NORTH_INDIAN.get(p, p) if (p not in idmap or p in ("t", "d", "w", "v")) else p
        for c in ([cand] if cand in idmap else list(cand)):
            if c in idmap:
                out.append(c)
    return out


def synth(text, vid=None):
    """Returns (sample_rate, int16 numpy array)."""
    import numpy as np
    from piper import PiperVoice, SynthesisConfig
    vs = {x["id"]: x for x in voices()}
    v = vs.get(vid or chosen())
    if not v:
        raise SystemExit("Lucid's voices aren't installed yet.")
    pv = PiperVoice.load(os.path.join(DIR, v["model"]))
    idmap, rate = pv.config.phoneme_id_map, pv.config.sample_rate
    style = v.get("style", "plain")
    if style == "north-indian":
        pv.config.espeak_voice = "en-us"
    spk = v.get("speaker", 0) if pv.config.num_speakers > 1 else None
    cfg = SynthesisConfig(speaker_id=spk, length_scale=1.13 if style == "country" else (1.05 if style == "north-indian" else 1.0),
                          noise_w_scale=1.0 if style == "country" else None)
    shape = {"country": _country, "north-indian": _north_indian}.get(style, lambda ph, m: [c for c in ph if c in m])
    chunks = []
    for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
        parts = [p.strip() for p in (sent.split(",") if style == "country" else [sent]) if p.strip()]
        for j, part in enumerate(parts):
            for ph in pv.phonemize(part):
                chunks.append(np.asarray(pv.phoneme_ids_to_audio(pv.phonemes_to_ids(shape(ph, idmap)), cfg), dtype=np.float32))
            pause = (0.32 if j < len(parts) - 1 else 0.6) if style == "country" else 0.3
            chunks.append(np.zeros(int(rate * pause), dtype=np.float32))
    x = np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.float32)
    return rate, (x / max(1e-6, float(np.abs(x).max())) * 0.9 * 32767).astype(np.int16)


def save(path, rate, x):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(x.tobytes())


def main(a):
    if a[:1] == ["list"]:
        print(json.dumps({"chosen": chosen(), "voices": voices()}))
        return
    if a[:1] != ["say"]:
        print(__doc__); sys.exit(2)
    a, vid, out = a[1:], None, None
    while a and a[0].startswith("--"):
        if a[0] == "--voice" and len(a) > 1:
            vid, a = a[1], a[2:]
        elif a[0] == "--out" and len(a) > 1:
            out, a = a[1], a[2:]
        else:
            break
    text = " ".join(a) or sys.stdin.read()
    rate, x = synth(text, vid)
    if out:
        save(out, rate, x)
        return
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        path = f.name
    try:
        save(path, rate, x)
        for player in (["pw-play", path], ["paplay", path], ["aplay", "-q", path]):
            try:
                if subprocess.run(player).returncode == 0:
                    break
            except FileNotFoundError:
                continue
    finally:
        os.remove(path)


if __name__ == "__main__":
    main(sys.argv[1:])
