"""逆向きのはしごを、miniにある別のリファレンスで作る（ladder_back.py の一般形。実験の形のまま）。
使い方: ladder_ref.py <出力フォルダ> <リファレンス名> <始まりの小節> <上モノのステム名> <目録の楽器id>...
  X0-<楽器> = 自分のドラム（キット1・基準の打ち方）＋お手本のベースの音符×Warm Simple Bass＋お手本の上モノの採譜×その楽器
  X3 = 自分のドラム＋自分のベース＋お手本の上モノのステム / 0 = お手本（声抜き）
自分のドラムは、たたき台のステム（82BPM）をお手本の8小節の長さに伸び縮みさせ、立ち上がりの形を重ねて位置を合わせる"""
import sys, json, numpy as np, soundfile as sf, librosa, pretty_midi
from pathlib import Path
from scipy.signal import resample, butter, sosfilt, correlate
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "drumlab"))
import upper_loops as ul
from kittarget import loudness_lufs
out, refname, start_bar, ustem, insts = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5:]
DRUM_STEMS = Path(sys.argv[1]).parent / "ladder2" / "stems"      # 同じ scratchpad の ladder2（キット1の基準の打ち方）
R = Path.home()/"Music/daw/references"/refname; SR = 48000; PRE = 1.0
bpm = json.load(open(R/"card.json"))["global"]["bpm"]; first = json.load(open(R/"analysis/groove.json"))["first_downbeat_sec"]
bar = 240/bpm; t0 = first + (start_bar - 1)*bar; dur = 8*bar
def ref(n):
    y, sr = sf.read(str(R/f"stems/htdemucs_6s/track/{n}.wav"), always_2d=True); seg = y[int(t0*sr):int((t0+dur)*sr)]; return resample(seg, int(round(len(seg)*SR/sr)))
r = {n: ref(n) for n in ("drums", "bass", "guitar", "piano", "other")}; r["upper"] = r["guitar"] + r["piano"] + r["other"]; N = len(r["drums"])
# 自分のドラム
def stem(n):
    y, sr = sf.read(str(DRUM_STEMS/f"{n}.wav"), always_2d=True); return resample(y[:int(round(8*240/82*sr))], N)
d = stem("track-03-Kick") + stem("track-04-Snare") + stem("track-05-Hat")
env = lambda y: librosa.onset.onset_strength(y=y.mean(1).astype(np.float32), sr=SR, hop_length=64)
e1, e2 = env(d), env(r["drums"]); n = min(len(e1), len(e2)); c = correlate(e2[:n]-e2[:n].mean(), e1[:n]-e1[:n].mean(), mode="full"); lags = np.arange(-n+1, n)
sel = np.abs(lags) <= int(.06*SR/64); k = int(lags[sel][c[sel].argmax()]*64); print(f"ドラムの位置合わせ {k/SR*1000:+.1f}ms")
d = np.concatenate([np.zeros((k, 2)), d[:len(d)-k]]) if k > 0 else np.concatenate([d[-k:], np.zeros((-k, 2))]) if k < 0 else d
# お手本のベースの音符
b = r["bass"].mean(1).astype(np.float32); on = librosa.onset.onset_detect(y=b, sr=SR, hop_length=256, delta=0.08, units="time", backtrack=True); peak = np.abs(b).max()
def f0(x):
    spec = np.abs(np.fft.rfft(x*np.hanning(len(x)), 1 << 16)); f = np.fft.rfftfreq(1 << 16, 1/SR); best, bs = None, 0
    for midi in range(26, 58):
        h0 = librosa.midi_to_hz(midi); s = sum(spec[(f > h0*h*.97) & (f < h0*h*1.03)].max()/h**.5 for h in (1, 2, 3, 4))
        if s > bs: best, bs = midi, s
    return best
N12 = ["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"]; bn = []
for i, t in enumerate(on):
    end = on[i+1] if i+1 < len(on) else dur; x = b[int(t*SR):int(min(end, t+.5)*SR)]
    if len(x) < 2048 or np.sqrt(np.mean(x**2)) < .05*peak: continue
    ev = np.abs(b[int(t*SR):int(end*SR)]); q = 512; e = np.array([ev[j:j+q].max() for j in range(0, len(ev)-q, q)])
    ln = (np.argmax(e < e.max()*.25) if (e < e.max()*.25).any() else len(e))*q/SR; db = 20*np.log10(np.sqrt(np.mean(x**2))/peak); m = f0(x)
    bn.append({"pitch": m + 24, "start": round(PRE + t, 4), "length": round(max(ln, .09), 4), "velocity": int(np.clip(100 + (db + 10)*4, 60, 115)), "_n": f"{t/(bar/16):.1f}:{N12[m % 12]}{m//12-1}"})
print("ベースの音符", len(bn), " ".join(x["_n"] for x in bn[:16]))
# お手本の上モノの採譜（割れをつなぎ、次の和音の頭まで伸ばす）
pm = pretty_midi.PrettyMIDI(str(R/f"analysis/topline-6s-{ustem}.mid"))
un = sorted(({"pitch": x.pitch, "start": round(PRE + x.start - t0, 4), "length": round(max(x.end - x.start, .08), 4), "velocity": int(np.clip(x.velocity, 30, 110))}
             for inst in pm.instruments for x in inst.notes if t0 <= x.start < t0 + dur), key=lambda x: (x["pitch"], x["start"]))
uo = librosa.onset.onset_detect(y=r[ustem].mean(1).astype(np.float32), sr=SR, delta=0.12, units="time") + PRE; mg = []
for x in un:
    p = mg[-1] if mg else None
    if p and p["pitch"] == x["pitch"] and x["start"] - (p["start"] + p["length"]) <= .05 and not np.any(np.abs(uo - x["start"]) <= .04):
        p["length"] = round(x["start"] + x["length"] - p["start"], 4); continue
    mg.append(dict(x))
mg.sort(key=lambda x: x["start"]); ev = [mg[0]["start"]]
for x in mg[1:]:
    if x["start"] - ev[-1] > .06: ev.append(x["start"])
ev.append(PRE + dur)
ring = [{**x, "length": round(min(max(x["length"], min(e for e in ev if e > x["start"] + .06) - x["start"] - .02), 1.5), 4)} for x in mg]
print(f"上モノの音符 {len(un)} → {len(ring)}（{(len(ev)-1)/8:.1f}回/小節）")
pal = ul.load_palette(); kits = json.loads((HERE/"kits.json").read_text()); out.mkdir(parents=True, exist_ok=True); (out/"page").mkdir(exist_ok=True)
def play(e, notes, name, tail):
    raw = out/f"{name}.raw.wav"; ul.render(pal, e, [{k_: v for k_, v in x.items() if not k_.startswith("_")} for x in notes], raw, tail)
    y, sr = sf.read(str(raw), always_2d=True); y = y[int(PRE*SR):int(PRE*SR)+N]; return np.vstack([y, np.zeros((N-len(y), 2))]) if len(y) < N else y
match = lambda x, t: x * 10 ** ((loudness_lufs(t.mean(1), SR) - loudness_lufs(x.mean(1), SR)) / 20)
mb = match(sosfilt(butter(2, 30, "highpass", fs=SR, output="sos"), play(kits["kits"][0]["bass"] | {"transpose": 0}, bn, "bass", 2.0), axis=0), r["bass"]); md = match(d, r["drums"])
def write(name, parts):
    y = sum(parts); y = y * 10 ** ((-25.0 - loudness_lufs(y.mean(1), SR)) / 20); assert np.abs(y).max() < 1, name
    n30 = int(.03*SR); ramp = np.linspace(0, 1, n30)[:, None]; y[:n30] *= ramp; y[-n30:] *= ramp[::-1]; sf.write(str(out/"page"/f"{name}.wav"), y, SR, subtype="PCM_16"); print(name, "ok")
for iid in insts:
    e = ul.entry_by_id(pal, iid); sh = e.get("attack_ms", 0)/1000
    write(f"x0-{iid}", (md, mb, match(play(e, [{**x, "start": round(x["start"] - sh, 4)} for x in ring], f"upper-{iid}", 3.0), r["upper"])))
write("x3-ref-upper", (md, mb, r["upper"])); write("x9-ref", (r["drums"], r["bass"], r["upper"]))
