"""Country cadence for a voice: the rhythm of a Texas good ol' boy, not a costume accent.
  - easy, unhurried pace, with the stressed vowel of each word stretched out
  - relaxed pauses at commas, longer ones between sentences
  - "I" -> "Ah" (the one Southern sound used everywhere), kept as-is before p/t/k/s ("right", "nice")
mode: ah  (cadence + "Ah")  |  plain  (cadence only)"""
import os, re, sys, wave
import numpy as np
from piper import PiperVoice, SynthesisConfig

MODEL, SID, OUT, NAME, MODE = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
LINE = ("Hi. I'm here to help you install Lucid. I see you're on a Ryzen 7 with 32 gigabytes of memory, and Windows 11 "
        "on a 2 terabyte drive. You have about 840 gigabytes of files. I can pack them up and bring everything over, move "
        "your Windows into Lucid, or we can start fresh. Nothing gets erased until your stuff is safe.")
VOWELS = set("aeiouæɑɐɒɔəɛɜɪʊʌ")
VOICELESS = set("ptkfsθʃ")
v = PiperVoice.load(MODEL)
idmap = v.config.phoneme_id_map
rate = v.config.sample_rate


def shape(ph):
    out, i, stressed = [], 0, False
    while i < len(ph):
        p = ph[i]
        nxt = ph[i + 1] if i + 1 < len(ph) else ""
        nxt2 = ph[i + 2] if i + 2 < len(ph) else ""
        if p == "ˈ":
            stressed = True
        if MODE == "ah" and p == "a" and nxt == "ɪ" and nxt2 not in VOICELESS:
            out += ["a", "ː"]; i += 2; stressed = False; continue
        out.append(p)
        if stressed and p in VOWELS:
            # stretch the stressed vowel (after a two-part vowel like "eɪ", stretch its first half)
            if nxt not in VOWELS and nxt != "ː":
                out.append("ː")
            stressed = False
        i += 1
    return [c for c in out if c in idmap]


cfg = SynthesisConfig(speaker_id=SID, length_scale=1.13, noise_scale=0.7, noise_w_scale=1.0)
audio = []
for sent in re.split(r"(?<=[.!?])\s+", LINE):
    parts = [p.strip() for p in sent.split(",") if p.strip()]
    for j, part in enumerate(parts):
        for ph in v.phonemize(part):
            audio.append(np.asarray(v.phoneme_ids_to_audio(v.phonemes_to_ids(shape(ph)), cfg), dtype=np.float32))
        audio.append(np.zeros(int(rate * (0.32 if j < len(parts) - 1 else 0.6)), dtype=np.float32))
x = np.concatenate(audio)
x = (x / max(1e-6, np.abs(x).max()) * 0.9 * 32767).astype(np.int16)
with wave.open(os.path.join(OUT, NAME + ".wav"), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(x.tobytes())
print("made", NAME)
