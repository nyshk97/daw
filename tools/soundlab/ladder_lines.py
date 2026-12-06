"""はしごの2段目: お手本のベースとギターが弾いている音符を、自分の音色で鳴らし直す（音色の差か、弾いている中身の差かを分ける）。
実験の形のまま（パスは決め打ち・cbs-yes の9〜16小節）。使い方: ladder_lines.py <作業フォルダ>
  2a = お手本のドラム＋上モノ ＋［お手本のベースの音符 × Warm Simple Bass］
  3a = お手本のドラム＋ベース ＋［お手本のギターの採譜（topline-6s-guitar.mid）× Jazz Guitar Fingers a］"""
import sys, json, numpy as np, soundfile as sf, librosa, pretty_midi
from pathlib import Path
from scipy.signal import resample, butter, sosfilt
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "drumlab"))
import upper_loops as ul
from kittarget import loudness_lufs
S = Path(sys.argv[1]); R = Path.home()/"Music/daw/references/cbs-yes"; SR = 48000
bar = 240/81.688; first = 0.8575; t0 = first + 8*bar; dur = 8*bar; PRE = 1.0
def ref(n):
    y, sr = sf.read(str(R/f"stems/htdemucs_6s/track/{n}.wav"), always_2d=True); seg = y[int(t0*sr):int((t0+dur)*sr)]
    return resample(seg, int(round(len(seg)*SR/sr)))
r = {n: ref(n) for n in ("drums", "bass", "guitar", "piano", "other")}; r["upper"] = r["guitar"] + r["piano"] + r["other"]; N = len(r["drums"])

# お手本のベースの音符（立ち上がり → その区間の基音。長さは音量が山の1/4に落ちるまで）
b = r["bass"].mean(1).astype(np.float32)
on = librosa.onset.onset_detect(y=b, sr=SR, hop_length=256, delta=0.08, units="time", backtrack=True); peak = np.abs(b).max()
def f0(x):
    spec = np.abs(np.fft.rfft(x*np.hanning(len(x)), 1 << 16)); f = np.fft.rfftfreq(1 << 16, 1/SR); best, bs = None, 0
    for midi in range(26, 58):
        h0 = librosa.midi_to_hz(midi); s = sum(spec[(f > h0*h*.97) & (f < h0*h*1.03)].max()/h**.5 for h in (1, 2, 3, 4))
        if s > bs: best, bs = midi, s
    return best
bass_notes = []
for i, t in enumerate(on):
    end = on[i+1] if i+1 < len(on) else dur
    x = b[int(t*SR):int(min(end, t+.5)*SR)]
    if len(x) < 2048 or np.sqrt(np.mean(x**2)) < .05*peak: continue
    env = np.abs(b[int(t*SR):int(end*SR)]); k = 512; e = np.array([env[j:j+k].max() for j in range(0, len(env)-k, k)])
    d = (np.argmax(e < e.max()*.25) if (e < e.max()*.25).any() else len(e))*k/SR
    db = 20*np.log10(np.sqrt(np.mean(x**2))/peak)
    bass_notes.append({"pitch": f0(x) + 24, "start": round(PRE + t, 4), "length": round(max(d, .09), 4), "velocity": int(np.clip(100 + (db + 10)*4, 60, 115))})
print("ベースの音符", len(bass_notes))

# お手本のギターの採譜
pm = pretty_midi.PrettyMIDI(str(R/"analysis/topline-6s-guitar.mid"))
gtr = [{"pitch": n.pitch, "start": round(PRE + n.start - t0, 4), "length": round(max(n.end - n.start, .08), 4), "velocity": int(np.clip(n.velocity, 30, 110))}
       for inst in pm.instruments for n in inst.notes if t0 <= n.start < t0 + dur]
print("ギターの音符", len(gtr), "高さ", min(n["pitch"] for n in gtr), "〜", max(n["pitch"] for n in gtr))

pal = ul.load_palette(); kits = json.loads((HERE/"kits.json").read_text())
bass_e = kits["kits"][0]["bass"] | {"transpose": 0}        # 上で+24済み
gtr_e = ul.entry_by_id(pal, "jazz-guitar")
def play(e, notes, name, tail):
    raw = S/f"{name}.raw.wav"; ul.render(pal, e, notes, raw, tail)
    y, sr = sf.read(str(raw), always_2d=True); assert sr == SR
    y = y[int(PRE*SR):int(PRE*SR)+N]; return np.vstack([y, np.zeros((N-len(y), 2))]) if len(y) < N else y
mb = sosfilt(butter(2, 30, "highpass", fs=SR, output="sos"), play(bass_e, bass_notes, "bass-refline", 2.0), axis=0)
mg = play(gtr_e, gtr, "gtr-refnotes", 3.0)
def match(x, target): return x * 10 ** ((loudness_lufs(target.mean(1), SR) - loudness_lufs(x.mean(1), SR)) / 20)
mb, mg = match(mb, r["bass"]), match(mg, r["upper"])
for name, parts in {"s2a-refline-my-bass": (r["drums"], mb, r["upper"]), "s3a-refnotes-my-gtr": (r["drums"], r["bass"], mg)}.items():
    y = sum(parts); y = y * 10 ** ((-25.0 - loudness_lufs(y.mean(1), SR)) / 20); assert np.abs(y).max() < 1
    n30 = int(.03*SR); ramp = np.linspace(0, 1, n30)[:, None]; y[:n30] *= ramp; y[-n30:] *= ramp[::-1]
    sf.write(str(S/"page"/f"{name}.wav"), y, SR, subtype="PCM_16"); print(name, f"peak {20*np.log10(np.abs(y).max()):.1f}")
json.dump({"bass": bass_notes, "guitar": gtr}, open(S/"notes.json", "w"))
