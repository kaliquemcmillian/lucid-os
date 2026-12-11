"""Norma: a woman's voice with a North Indian accent, speaking English.
A Hindi voice is given English words spelled in sounds (the way Lucid's other voices read), with the few English
sounds Hindi doesn't have swapped for the closest Hindi ones, the way a North Indian English speaker says them."""
import json, os, sys, wave
import numpy as np
from piper import PiperVoice, SynthesisConfig

MODEL, OUT, NAME = sys.argv[1], sys.argv[2], sys.argv[3]
LINE = ("Hi. I'm here to help you install Lucid. I see you're on a Ryzen 7 with 32 gigabytes of memory, and Windows 11 "
        "on a 2 terabyte drive. You have about 840 gigabytes of files. I can pack them up and bring everything over, move "
        "your Windows into Lucid, or we can start fresh. Nothing gets erased until your stuff is safe.")
SWAP = {"ɹ": "ɾ", "ɚ": "əɾ", "ɝ": "əɾ", "æ": "ɛ", "ʌ": "ə", "ɐ": "ə", "ɑ": "aː", "ɒ": "ɔ", "ɜ": "ə", "ɪ": "ɪ", "ᵻ": "ɪ",
        "ʊ": "ʊ", "θ": "t̪ʰ", "ð": "d̪", "w": "ʋ", "v": "ʋ", "t": "ʈ", "d": "ɖ", "ɾ": "ɾ", "ɫ": "l", "ʔ": "", "ɡ": "ɡ",
        "oʊ": "oː", "eɪ": "eː", "ː": "ː"}

voice = PiperVoice.load(MODEL)
idmap = voice.config.phoneme_id_map
voice.config.espeak_voice = "en-us"
sents = voice.phonemize(LINE)
missing = set()


def fix(ph):
    out = []
    for p in ph:
        if p in ("t", "d") and p in idmap and NAME.endswith("soft"):
            out.append(p); continue
        cand = SWAP.get(p, p) if (p not in idmap or p in ("t", "d", "w", "v")) else p
        for c in [cand] if cand in idmap else list(cand):
            if c in idmap:
                out.append(c)
            elif c:
                missing.add(c)
    return out


audio = []
for s in sents:
    ids = voice.phonemes_to_ids(fix(s))
    a = voice.phoneme_ids_to_audio(ids, SynthesisConfig(length_scale=1.05))
    audio.append(np.asarray(a, dtype=np.float32))
    audio.append(np.zeros(int(voice.config.sample_rate * 0.25), dtype=np.float32))
x = np.concatenate(audio)
x = (x / max(1e-6, np.abs(x).max()) * 0.9 * 32767).astype(np.int16)
with wave.open(os.path.join(OUT, NAME + ".wav"), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(voice.config.sample_rate); w.writeframes(x.tobytes())
print(NAME, "sounds Hindi doesn't have (left out):", sorted(missing))
