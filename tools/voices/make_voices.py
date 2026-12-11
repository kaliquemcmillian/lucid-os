"""Makes Lucid's two new installer voices from the LibriTTS-R voice collection (CC BY 4.0, free to use with credit).

1. Every speaker in the collection says a test line.
2. Each one is measured: how deep (pitch), how raspy or smooth (harmonics-to-noise), how heavy (low-end energy).
3. The deepest, raspiest, heaviest men and the lightest, smoothest women are picked.
4. Each group is blended into ONE new voice (an average of their voice prints), so it isn't any single real person.
Out: samples of the finalists and the two blends, plus lucid-voices.onnx with the new voices added at the end.
"""
import json, os, sys, wave
import numpy as np, onnx, parselmouth
from onnx import numpy_helper
from piper import PiperVoice, SynthesisConfig

MODEL, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
cfg = json.load(open(MODEL + ".json"))
N = cfg["num_speakers"]
TEST = "Hi. I'm here to help you install Lucid. Nothing gets erased until your stuff is safe."
LINE = ("Hi. I'm here to help you install Lucid. I see you're on a Ryzen 7 with 32 gigabytes of memory, and Windows 11 "
        "on a 2 terabyte drive. You have about 840 gigabytes of files. I can pack them up and bring everything over, move "
        "your Windows into Lucid, or we can start fresh. Nothing gets erased until your stuff is safe.")


def say(voice, sid, text, path, **kw):
    with wave.open(path, "wb") as w:
        voice.synthesize_wav(text, w, syn_config=SynthesisConfig(speaker_id=sid, **kw))


def measure(path):
    snd = parselmouth.Sound(path)
    pitch = snd.to_pitch()
    f0 = pitch.selected_array["frequency"]; f0 = f0[f0 > 0]
    if len(f0) < 20:
        return None
    hnr = snd.to_harmonicity()
    h = hnr.values[hnr.values > -200]
    x = snd.values[0]
    spec = np.abs(np.fft.rfft(x)); fr = np.fft.rfftfreq(len(x), 1 / snd.sampling_frequency)
    low = spec[(fr > 60) & (fr < 300)].sum() / max(spec[(fr > 60) & (fr < 4000)].sum(), 1e-9)
    return {"f0": float(np.median(f0)), "hnr": float(np.mean(h)) if len(h) else 0.0, "low": float(low)}


voice = PiperVoice.load(MODEL)
stats = {}
tmp = os.path.join(OUT, "_t.wav")
for sid in range(N):
    say(voice, sid, TEST, tmp)
    m = measure(tmp)
    if m:
        stats[sid] = m
os.remove(tmp)
json.dump(stats, open(os.path.join(OUT, "speakers.json"), "w"))

men = {s: m for s, m in stats.items() if m["f0"] < 145}
women = {s: m for s, m in stats.items() if 165 < m["f0"] < 260}
z = lambda d, k: (lambda a: {s: (d[s][k] - a.mean()) / (a.std() or 1) for s in d})(np.array([d[s][k] for s in d]))
zf, zh, zl = z(men, "f0"), z(men, "hnr"), z(men, "low")
man_score = {s: -zf[s] - 0.8 * zh[s] + 0.8 * zl[s] for s in men}          # deep, raspy, heavy
wf, wh, wl = z(women, "f0"), z(women, "hnr"), z(women, "low")
woman_score = {s: 0.6 * wf[s] + wh[s] - 0.4 * wl[s] for s in women}       # light, smooth, lustrous (clean)
top_m = sorted(man_score, key=man_score.get, reverse=True)[:8]
top_w = sorted(woman_score, key=woman_score.get, reverse=True)[:8]
print("men", [(s, men[s]) for s in top_m]); print("women", [(s, women[s]) for s in top_w])

# ---- blend voice prints into new voices
m = onnx.load(MODEL)
emb = None
for init in m.graph.initializer:
    if len(init.dims) == 2 and init.dims[0] == N:
        emb = init
        break
assert emb is not None, "no speaker table"
table = numpy_helper.to_array(emb)
new = {"Lucid Man": np.mean(table[top_m[:4]], axis=0), "Lucid Woman": np.mean(table[top_w[:4]], axis=0),
       "Lucid Man (deeper)": np.mean(table[top_m[:2]], axis=0), "Lucid Woman (lighter)": np.mean(table[top_w[:2]], axis=0)}
names = list(new)
table2 = np.vstack([table] + [new[n][None, :] for n in names]).astype(table.dtype)
emb.CopyFrom(numpy_helper.from_array(table2, emb.name))
outm = os.path.join(OUT, "lucid-voices.onnx")
onnx.save(m, outm)
cfg2 = dict(cfg); cfg2["num_speakers"] = N + len(names)
cfg2["speaker_id_map"] = dict(cfg.get("speaker_id_map", {}), **{n: N + i for i, n in enumerate(names)})
json.dump(cfg2, open(outm + ".json", "w"), indent=1)

v2 = PiperVoice.load(outm)
for i, n in enumerate(names):
    for tag, kw in (("", {}), (" slower", {"length_scale": 1.12})):
        say(v2, N + i, LINE, os.path.join(OUT, f"{n}{tag}.wav"), **kw)
for rank, s in enumerate(top_m[:3]):
    say(v2, s, LINE, os.path.join(OUT, f"finalist man {rank+1} (speaker {s}).wav"))
for rank, s in enumerate(top_w[:3]):
    say(v2, s, LINE, os.path.join(OUT, f"finalist woman {rank+1} (speaker {s}).wav"))
json.dump({"men": top_m, "women": top_w, "new": {n: N + i for i, n in enumerate(names)}}, open(os.path.join(OUT, "picked.json"), "w"))
