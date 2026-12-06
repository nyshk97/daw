import sys, numpy as np, soundfile as sf, librosa
from pathlib import Path
from scipy.signal import resample, correlate
sys.path.insert(0, "tools/drumlab")
from kittarget import loudness_lufs
S = Path(sys.argv[1]); R = Path.home()/"Music/daw/references/cbs-yes"; SR = 48000
bar = 240/81.688; first = 0.8575; a, b = first + 8*bar, first + 16*bar
def ref(name):
    y, sr = sf.read(str(R/f"stems/htdemucs_6s/track/{name}.wav"), always_2d=True)
    seg = y[int(a*sr):int(b*sr)]
    return resample(seg, int(round(len(seg) * SR / sr)))
r = {n: ref(n) for n in ("drums", "bass", "guitar", "piano", "other")}
N = len(r["drums"]); r["upper"] = r["guitar"] + r["piano"] + r["other"]
def mine(name):
    y, sr = sf.read(str(S/f"stems/{name}.wav"), always_2d=True); L = int(round(8*240/82*sr))
    return resample(y[:L], N)        # 82BPMの8小節を、お手本の8小節（81.688BPM）の長さに合わせる（0.4%・高さは7セント下がる）
m = {"drums": mine("track-03-Kick") + mine("track-04-Snare") + mine("track-05-Hat"), "bass": mine("track-02-Bass"), "upper": mine("track-01-Upper")}
# ぶつかりの確かめ: 8分音符ごとに、自分のベースの音名が、お手本の上モノの強い音（上位3つ）の半音隣で、かつ上位5つに入っていない所を数える。
# 1回目は、ベースのステムの「鳴っていない所の残り音」から進行を読み、3小節目の前半で G#7 の下に F を置いていた（本人の耳で「キー合ってる?」）
N12 = ["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"]
def pcs_by_eighth(y, top):
    ch = librosa.feature.chroma_cqt(y=y.mean(1).astype(np.float32), sr=SR, hop_length=1024, fmin=librosa.note_to_hz("C1"), n_octaves=6)
    t = librosa.frames_to_time(np.arange(ch.shape[1]), sr=SR, hop_length=1024); e = bar/8
    return [list(np.argsort(ch[:, (t >= i*e) & (t < (i+1)*e)].mean(1))[::-1][:top]) for i in range(64)]
mb = [p[0] for p in pcs_by_eighth(m["bass"], 1)]; ru = pcs_by_eighth(r["upper"], 5)
clash = [(i, N12[mb[i]], [N12[x] for x in ru[i][:3]]) for i in range(64)
         if mb[i] not in ru[i] and any((mb[i] - x) % 12 in (1, 11) for x in ru[i][:3])]
print(f"自分のベース × お手本の上モノ: 半音でぶつかる8分音符 {len(clash)}/64", clash[:6])
# 拍の位置合わせ: 自分のドラムとお手本のドラムの立ち上がりの形を、±60msの範囲で重ねて一番合うずれ
def env(y): return librosa.onset.onset_strength(y=y.mean(1).astype(np.float32), sr=SR, hop_length=64)
e1, e2 = env(m["drums"]), env(r["drums"]); n = min(len(e1), len(e2)); c = correlate(e2[:n] - e2[:n].mean(), e1[:n] - e1[:n].mean(), mode="full")
lags = np.arange(-n+1, n); sel = np.abs(lags) <= int(0.06*SR/64); lag = lags[sel][c[sel].argmax()]
print(f"自分のドラムはお手本より {lag*64/SR*1000:+.1f}ms（＋なら自分を遅らせると合う）")
np.save(S/"lag.npy", np.array([lag*64]))
def shift(y, k): return np.concatenate([np.zeros((k, y.shape[1])), y[:len(y)-k]]) if k > 0 else np.concatenate([y[-k:], np.zeros((-k, y.shape[1]))]) if k < 0 else y
k = int(lag*64)
for p in m: m[p] = shift(m[p], k)
def match(x, target): return x * 10 ** ((loudness_lufs(target.mean(1), SR) - loudness_lufs(x.mean(1), SR)) / 20)
for p in m: m[p] = match(m[p], r[p]); print(f"  {p}: お手本 {loudness_lufs(r[p].mean(1), SR):.1f} LUFS に合わせた")
steps = {"s0-ref": (r, r, r), "s1-my-drums": (m, r, r), "s2-my-bass": (r, m, r), "s3-my-upper": (r, r, m), "s4-all-mine": (m, m, m)}
out = S/"page"; out.mkdir(exist_ok=True)
for name, (d, bs, u) in steps.items():
    y = d["drums"] + bs["bass"] + u["upper"]; y = y * 10 ** ((-25.0 - loudness_lufs(y.mean(1), SR)) / 20)
    assert np.abs(y).max() < 1, name
    n30 = int(0.03*SR); ramp = np.linspace(0, 1, n30)[:, None]; y[:n30] *= ramp; y[-n30:] *= ramp[::-1]
    sf.write(str(out/f"{name}.wav"), y, SR, subtype="PCM_16"); print(name, f"peak {20*np.log10(np.abs(y).max()):.1f}")
