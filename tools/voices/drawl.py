"""A Southern / country drawl for an English voice: the same voice, saying words the way a Texas good ol' boy does.
  - "I" and "time" become "Ah" and "tahm" (but "right" and "nice" keep their I, like real Southern speech)
  - "pen" sounds like "pin", "get" leans toward "git"
  - "a" in "that" and "can" stretches out ("thay-at")
  - a slower, easy pace
strength: full | light"""
import os, sys, wave
import numpy as np
from piper import PiperVoice, SynthesisConfig

MODEL, OUT, NAME, STRENGTH = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
LINE = ("Hi. I'm here to help you install Lucid. I see you're on a Ryzen 7 with 32 gigabytes of memory, and Windows 11 "
        "on a 2 terabyte drive. You have about 840 gigabytes of files. I can pack them up and bring everything over, move "
        "your Windows into Lucid, or we can start fresh. Nothing gets erased until your stuff is safe.")
VOICELESS = set("ptkfsθʃ") | {"tʃ"}
voice = PiperVoice.load(MODEL)
idmap = voice.config.phoneme_id_map


def drawl(ph):
    out, i = [], 0
    while i < len(ph):
        p = ph[i]
        nxt = ph[i + 1] if i + 1 < len(ph) else ""
        nxt2 = ph[i + 2] if i + 2 < len(ph) else ""
        if p == "a" and nxt == "ɪ" and nxt2 not in VOICELESS:          # I -> Ah
            out += ["a", "ː"]; i += 2; continue
        if STRENGTH == "full":
            if p == "ɛ" and nxt in ("n", "m"):                          # pen -> pin
                out.append("ɪ"); i += 1; continue
            if p == "æ":                                                # that -> thay-at
                out += ["ɛ", "ə"]; i += 1; continue
            if p == "e" and nxt == "ɪ":                                 # day -> deh-ee
                out += ["ɛ", "ɪ"]; i += 2; continue
        out.append(p); i += 1
    return [c for c in out if c in idmap]


audio = []
for s in voice.phonemize(LINE):
    a = voice.phoneme_ids_to_audio(voice.phonemes_to_ids(drawl(s)),
                                   SynthesisConfig(length_scale=1.14 if STRENGTH == "full" else 1.08, noise_w_scale=0.9))
    audio += [np.asarray(a, dtype=np.float32), np.zeros(int(voice.config.sample_rate * 0.3), dtype=np.float32)]
x = np.concatenate(audio)
x = (x / max(1e-6, np.abs(x).max()) * 0.9 * 32767).astype(np.int16)
with wave.open(os.path.join(OUT, NAME + ".wav"), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(voice.config.sample_rate); w.writeframes(x.tobytes())
print("made", NAME)
