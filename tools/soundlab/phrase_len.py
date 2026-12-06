"""上モノの「形の長さ」を測る: 小節ごとのリズムの形（16分の枠16個の立ち上がりの強さ）が、n小節ずれでどれだけ似ているか。
1小節ずれが高い＝1小節の形の繰り返し。1小節ずれが低く4小節ずれが高い＝4小節でひとつのフレーズ。"""
import json, sys, numpy as np, soundfile as sf, librosa
from pathlib import Path
def bar_shapes(y, sr, bpm, first, nbars):
    hop = 256; env = librosa.onset.onset_strength(y=y.astype(np.float32), sr=sr, hop_length=hop)
    t = librosa.frames_to_time(np.arange(len(env)), sr=sr, hop_length=hop); bar = 240 / bpm; R, E = [], []
    for b in range(nbars):
        r = []
        for s in range(16):
            sel = (t >= first + b*bar + (s-.5)*bar/16) & (t < first + b*bar + (s+.5)*bar/16); r.append(env[sel].max() if sel.any() else 0.)
        a, e = int((first + b*bar)*sr), int((first + (b+1)*bar)*sr)
        R.append(np.array(r)); E.append(float(np.sqrt(np.mean(y[a:e]**2))) if e <= len(y) and e > a else 0.)
    R, E = np.array(R), np.array(E)
    active = E > np.percentile(E, 90) * 10 ** (-20 / 20)     # 鳴っていない小節（分離の漏れだけ）は外す
    return R, active
def lag(R, active, k):
    c = [np.corrcoef(R[i], R[i+k])[0, 1] for i in range(len(R)-k) if active[i] and active[i+k] and R[i].std() > 0 and R[i+k].std() > 0]
    return (float(np.mean(c)), len(c)) if c else (float("nan"), 0)
def measure(y, sr, bpm, first, nbars):
    R, act = bar_shapes(y, sr, bpm, first, nbars)
    out = {"bars": int(nbars), "active": int(act.sum())}
    for k in (1, 2, 4):
        out[f"lag{k}"], out[f"n{k}"] = lag(R, act, k)
    return out
if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "refs":
        for d in sorted((Path.home()/"Music/daw/references").glob("cbs-*")):
            card = json.load(open(d/"card.json")); bpm = card["global"]["bpm"]
            first = json.load(open(d/"analysis/basics.json"))["grid"]["first_downbeat_sec"]
            sd = d/"stems/htdemucs_6s/track"; y = None
            for n in ("piano", "guitar", "other"):
                x, sr = sf.read(str(sd/f"{n}.wav")); x = x.mean(1); y = x if y is None else y + x[:len(y)]
            nb = int((len(y)/sr - first) / (240/bpm))
            print(json.dumps({"name": d.name, **measure(y, sr, bpm, first, nb)}))
    else:
        L = Path.home()/"Music/daw/library"
        for e in json.load(open(L/"index.json"))["entries"]:
            if e["is_contrast"] or e["pack"] == "LaLa Upper" or not e.get("loop_bars_estimate") or not e.get("bpm"): continue
            y, sr = sf.read(str(L/e["path"]), always_2d=True); y = y.mean(1)
            print(json.dumps({"name": e["path"], "pack": e["pack"], **measure(y, sr, e["bpm"], 0.0, e["loop_bars_estimate"])}, ensure_ascii=False), flush=True)
