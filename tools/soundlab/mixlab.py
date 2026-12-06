"""たたき台のミックス全体を、お手本の「まとめ方」に寄せる実験（lo-fi感の原因を分ける用。実験の形のまま）。
使い方: mixlab.py <自分のミックス.wav> <お手本.wav> <出力フォルダ>
  eq    = 帯域の配分だけお手本に合わせる（1/3オクターブごとの差を±9dBまで・45Hzより下は持ち上げない）
  wide  = 2.5kHzより上だけ左右に広げる（7msと13ms遅らせた音を左右逆の向きで足す。モノにすると消えるので音量は変わらない）
  dense = 山を抑えて、山と平均の差をお手本に寄せる（先読みのリミッター）
  all   = 3つとも
2026-12-05の実測: 自分のたたき台はお手本より 1kHz が8dB少なく・125Hzが6dB多く・高い帯域がほぼモノ（-44dB。お手本-5dB）・山と平均の差が18.0dB（お手本13.3dB）"""
import sys, numpy as np, soundfile as sf
from pathlib import Path
from scipy.signal import welch, firwin2, fftconvolve, butter, sosfilt
from scipy.ndimage import maximum_filter1d, minimum_filter1d, uniform_filter1d
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "drumlab"))
from kittarget import loudness_lufs
me, sr = sf.read(sys.argv[1], always_2d=True); ref, sr2 = sf.read(sys.argv[2], always_2d=True); out = Path(sys.argv[3])
def bands(y, fs):
    f, p = welch(y.mean(1), fs, nperseg=16384); cs = 1000 * 2 ** (np.arange(-17, 13) / 3); v = {}
    for c in cs:
        sel = (f >= c / 2 ** (1/6)) & (f < c * 2 ** (1/6))
        if sel.any() and c < min(fs, sr)/2: v[c] = 10*np.log10(p[sel].sum() + 1e-20)
    return v
def eq(y):
    a, b = bands(ref, sr2), bands(y, sr); cs = [c for c in a if c in b]
    ta = 10*np.log10(sum(10**(a[c]/10) for c in cs)); tb = 10*np.log10(sum(10**(b[c]/10) for c in cs))
    g = np.array([(a[c]-ta) - (b[c]-tb) for c in cs]); g = np.convolve(np.pad(g, 1, mode="edge"), [0.25, 0.5, 0.25], "valid")
    g = np.clip(g, -9, 9); g[np.array(cs) < 45] = np.minimum(g[np.array(cs) < 45], 0)
    freqs = np.concatenate([[0], cs, [sr/2]]); gains = 10 ** (np.concatenate([[g[0]], g, [g[-1]]]) / 20)
    h = firwin2(4097, freqs, gains, fs=sr); return np.stack([fftconvolve(y[:, i], h, "same") for i in range(2)], 1)
def wide(y):
    hi = sosfilt(butter(2, 2500, "highpass", fs=sr, output="sos"), y.mean(1))
    d = lambda x, ms: np.concatenate([np.zeros(int(ms*sr/1000)), x])[:len(x)]
    side = 0.55*d(hi, 7) + 0.45*d(hi, 13); z = y.copy(); z[:, 0] += side; z[:, 1] -= side; return z
def dense(y, drive_db=5.0):
    thr = np.abs(y).max() * 10 ** (-drive_db / 20); env = maximum_filter1d(np.abs(y).max(1), int(0.003*sr))
    # 抑える量は「最小をW幅で保つ → 同じW幅でならす」。ならす幅の方が広いと、山の瞬間の抑えが足りず、山がすり抜ける
    # （最初 4ms / 30ms にしていて、強く掛けるほど山と平均の差が逆に広がった）
    w = int(0.02*sr); g = np.minimum(1.0, thr / np.maximum(env, 1e-9)); g = uniform_filter1d(minimum_filter1d(g, w), w)
    return y * g[:, None]
def crest(y): m = y.mean(1); return 20*np.log10(np.abs(m).max()/np.sqrt(np.mean(m**2)))
def dense_to(y, target=14.0):
    """山と平均の差が target 以下になるまで、抑える量を1dBずつ増やす（お手本は13.3dB）"""
    for drive in range(3, 26):
        z = dense(y, float(drive))
        if crest(z) <= target:
            break
    return z
for name, f in (("eq", eq), ("wide", wide), ("dense", dense_to), ("all", lambda y: wide(dense_to(eq(y))))):
    z = f(me); z = z * 10 ** ((-25.0 - loudness_lufs(z.mean(1), sr)) / 20); pk = np.abs(z).max()
    if pk > 0.98: z *= 0.98/pk
    sf.write(str(out/f"m-{name}.wav"), z, sr, subtype="PCM_16")
    b = bands(z, sr); a = bands(ref, sr2); cs = [c for c in a if c in b]; ta = 10*np.log10(sum(10**(a[c]/10) for c in cs)); tb = 10*np.log10(sum(10**(b[c]/10) for c in cs))
    k = min(cs, key=lambda c: abs(c-1000)); k2 = min(cs, key=lambda c: abs(c-125))
    s = (z[:, 0]-z[:, 1])/2; fs_, ps = welch(s, sr, nperseg=16384); fm, pm = welch(z.mean(1), sr, nperseg=16384)
    w = 10*np.log10(ps[(fs_>=2000)&(fs_<16000)].sum()/pm[(fm>=2000)&(fm<16000)].sum() + 1e-20)
    print(f"{name:<6} 1kHz {(b[k]-tb)-(a[k]-ta):+.1f}dB / 125Hz {(b[k2]-tb)-(a[k2]-ta):+.1f}dB（お手本比）  高い帯域の広がり {w:.0f}dB  山と平均の差 {crest(z):.1f}dB")
