"""Builds Lucid's voice pack: 3 men, 3 women.
  Malik   - deep, raspy, heavy (new voice, blend of LibriTTS-R speakers)
  John    - hearty, heavy, country cadence (new voice, blend of LibriTTS-R speakers)
  Joe     - Piper "joe" (CC0)
  Simone  - smooth, mild (new voice, blend of LibriTTS-R speakers)
  Norma   - North Indian accent (Piper "aegis_female", MIT)
  Kristin - Piper "kristin" (public domain)
The three new voices share one file (one model, three voice prints)."""
import json, os, shutil, sys
import numpy as np, onnx
from onnx import numpy_helper

V, OUT, SPK, PICK, JOHN = sys.argv[1:6]
os.makedirs(OUT, exist_ok=True)
base = os.path.join(V, "en_US-libritts_r-medium.onnx")
cfg = json.load(open(base + ".json")); N = cfg["num_speakers"]
picked, john = json.load(open(PICK)), json.load(open(JOHN))
m = onnx.load(base)
emb = next(i for i in m.graph.initializer if len(i.dims) == 2 and i.dims[0] == N)
t = numpy_helper.to_array(emb)
rows = [t[picked["men"][:4]].mean(0), t[picked["women"][:4]].mean(0), t[john["john"][:4]].mean(0)]
emb.CopyFrom(numpy_helper.from_array(np.vstack(rows).astype(t.dtype), emb.name))
onnx.save(m, os.path.join(OUT, "lucid-blend.onnx"))
cfg["num_speakers"] = 3; cfg["speaker_id_map"] = {"malik": 0, "simone": 1, "john": 2}
json.dump(cfg, open(os.path.join(OUT, "lucid-blend.onnx.json"), "w"))
for src, dst in (("en_US-joe-medium", "joe"), ("en_US-kristin-medium", "kristin"), ("ur_PK-aegis_female-medium", "norma")):
    shutil.copy(os.path.join(V, src + ".onnx"), os.path.join(OUT, dst + ".onnx"))
    shutil.copy(os.path.join(V, src + ".onnx.json"), os.path.join(OUT, dst + ".onnx.json"))
voices = [
    {"id": "malik", "name": "Malik", "gender": "man", "about": "Deep, raspy and heavy", "model": "lucid-blend.onnx", "speaker": 0, "style": "plain"},
    {"id": "john", "name": "John", "gender": "man", "about": "Hearty, heavy, easy country pace", "model": "lucid-blend.onnx", "speaker": 2, "style": "country"},
    {"id": "joe", "name": "Joe", "gender": "man", "about": "Clear and friendly", "model": "joe.onnx", "speaker": 0, "style": "plain"},
    {"id": "simone", "name": "Simone", "gender": "woman", "about": "Smooth, mild and light", "model": "lucid-blend.onnx", "speaker": 1, "style": "plain"},
    {"id": "norma", "name": "Norma", "gender": "woman", "about": "Warm, with a North Indian accent", "model": "norma.onnx", "speaker": 0, "style": "north-indian"},
    {"id": "kristin", "name": "Kristin", "gender": "woman", "about": "Calm and clear", "model": "kristin.onnx", "speaker": 0, "style": "plain"},
]
json.dump({"version": 1, "voices": voices}, open(os.path.join(OUT, "voices.json"), "w"), indent=1)
open(os.path.join(OUT, "CREDITS.txt"), "w").write(
    "Lucid's voices run on Piper (https://github.com/OHF-Voice/piper1-gpl).\n\n"
    "Malik, Simone and John are new voices made for Lucid by blending speakers of the LibriTTS-R corpus\n"
    "(Koizumi et al., 2023, https://www.openslr.org/141/), licensed CC BY 4.0, using the Piper libritts_r model.\n"
    "Joe: Piper voice 'joe' (CC0). Kristin: Piper voice 'kristin' (LibriVox, public domain).\n"
    "Norma: Piper voice 'aegis_female' (MIT), speaking English.\n")
