"""逆向きのはしご: お手本と同じ音符を全部自分の音色で鳴らしたもの（X0）から、1パートずつお手本の音に戻す（X1〜X3）。
音符が同じなので、違いは音だけ。「lo-fi感がどのパートの音から来るか」を分ける。実験の形のまま（cbs-yes の9〜16小節・パスは決め打ち）。
使い方: ladder_back.py <scratchpad>   （ladder2 のドラムのステム・ladder3 のベース・ladder4 のギターの書き出しを使う）"""
import sys, numpy as np, soundfile as sf
from pathlib import Path
from scipy.signal import resample, butter, sosfilt
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "drumlab"))
from kittarget import loudness_lufs
S = Path(sys.argv[1]); R = Path.home()/"Music/daw/references/cbs-yes"; SR = 48000
bar = 240/81.688; first = 0.8575; t0 = first + 8*bar; dur = 8*bar; PRE = 1.0
def ref(n):
    y, sr = sf.read(str(R/f"stems/htdemucs_6s/track/{n}.wav"), always_2d=True); seg = y[int(t0*sr):int((t0+dur)*sr)]; return resample(seg, int(round(len(seg)*SR/sr)))
r = {n: ref(n) for n in ("drums", "bass", "guitar", "piano", "other")}; r["upper"] = r["guitar"] + r["piano"] + r["other"]; N = len(r["drums"])
def stem(n):
    y, sr = sf.read(str(S/f"ladder2/stems/{n}.wav"), always_2d=True); return resample(y[:int(round(8*240/82*sr))], N)
def raw(p):
    y, sr = sf.read(str(S/p), always_2d=True); y = y[int(PRE*SR):int(PRE*SR)+N]; return np.vstack([y, np.zeros((N-len(y), 2))]) if len(y) < N else y
k = int(np.load(S/"ladder2/lag.npy")[0]); d = stem("track-03-Kick") + stem("track-04-Snare") + stem("track-05-Hat")
m = {"drums": np.concatenate([np.zeros((k, 2)), d[:len(d)-k]]) if k > 0 else d,
     "bass": sosfilt(butter(2, 30, "highpass", fs=SR, output="sos"), raw("ladder3/bass-refline.raw.wav"), axis=0),
     "upper": raw("ladder4/s3b2-strat.raw.wav")}
for p in m: m[p] = m[p] * 10 ** ((loudness_lufs(r[p].mean(1), SR) - loudness_lufs(m[p].mean(1), SR)) / 20)
steps = {"x0-all-my-sound": (m, m, m), "x1-ref-drums": (r, m, m), "x2-ref-bass": (m, r, m), "x3-ref-upper": (m, m, r), "x9-ref": (r, r, r)}
for name, (dd, bb, uu) in steps.items():
    y = dd["drums"] + bb["bass"] + uu["upper"]; y = y * 10 ** ((-25.0 - loudness_lufs(y.mean(1), SR)) / 20); assert np.abs(y).max() < 1, name
    n30 = int(.03*SR); ramp = np.linspace(0, 1, n30)[:, None]; y[:n30] *= ramp; y[-n30:] *= ramp[::-1]
    sf.write(str(S/"ladder6/page"/f"{name}.wav"), y, SR, subtype="PCM_16"); print(name, f"peak {20*np.log10(np.abs(y).max()):.1f}")
