"""John: a brand-new hearty, heavy man's voice, blended from LibriTTS-R speakers (CC BY 4.0).
Hearty and heavy = low and full (lots of chest), clear rather than gravelly, steady pace.
Keeps clear of the speakers already used for Lucid's deep, raspy new man."""
import json, os, sys, wave
import numpy as np, onnx
from onnx import numpy_helper
from piper import PiperVoice, SynthesisConfig

MODEL, STATS, PICKED, OUT = sys.argv[1:5]
os.makedirs(OUT, exist_ok=True)
stats = {int(k): v for k, v in json.load(open(STATS)).items()}
used = set(json.load(open(PICKED))["men"][:4])
LINE = ("Hi. I'm here to help you install Lucid. I see you're on a Ryzen 7 with 32 gigabytes of memory, and Windows 11 "
        "on a 2 terabyte drive. You have about 840 gigabytes of files. I can pack them up and bring everything over, move "
        "your Windows into Lucid, or we can start fresh. Nothing gets erased until your stuff is safe.")
men = {s: m for s, m in stats.items() if 98 <= m["f0"] <= 125 and s not in used}
arr = lambda k: np.array([men[s][k] for s in men])
mu = {k: arr(k).mean() for k in ("f0", "hnr", "low")}; sd = {k: arr(k).std() or 1 for k in mu}
z = lambda s, k: (men[s][k] - mu[k]) / sd[k]
score = {s: 1.2 * z(s, "low") + 0.6 * z(s, "hnr") - 0.4 * z(s, "f0") for s in men}   # heavy, full, clear, lowish
top = sorted(score, key=score.get, reverse=True)[:6]
print("john picks", [(s, men[s]) for s in top])

cfg = json.load(open(MODEL + ".json")); N = cfg["num_speakers"]
m = onnx.load(MODEL)
emb = next(i for i in m.graph.initializer if len(i.dims) == 2 and i.dims[0] == N)
t = numpy_helper.to_array(emb)
new = [np.mean(t[top[:4]], axis=0), np.mean(t[top[:2]], axis=0)]
emb.CopyFrom(numpy_helper.from_array(np.vstack([t] + [v[None] for v in new]).astype(t.dtype), emb.name))
path = os.path.join(OUT, "john.onnx"); onnx.save(m, path)
cfg["num_speakers"] = N + 2; json.dump(cfg, open(path + ".json", "w"))
v = PiperVoice.load(path)


def say(sid, name, ls):
    with wave.open(os.path.join(OUT, name + ".wav"), "wb") as w:
        v.synthesize_wav(LINE, w, syn_config=SynthesisConfig(speaker_id=sid, length_scale=ls))


say(N, "John A - hearty and heavy", 1.08)
say(N + 1, "John B - heavier", 1.08)
say(top[0], "John C - closest single voice", 1.08)
json.dump({"john": top}, open(os.path.join(OUT, "john-picked.json"), "w"))
