"""ギターの音が、1小節に何回弾いているか・弾いた瞬間のアタックがどれだけ目立つかを測る。
使い方: density.py <bpm> <wav>...   （曲から切り出したステムにも、書き出した音にも使う）"""
import sys, warnings, numpy as np, librosa
warnings.filterwarnings("ignore")
bpm = float(sys.argv[1])
for path in sys.argv[2:]:
    y, sr = librosa.load(path, sr=22050, mono=True)
    bar = 4 * 60 / bpm; n = int(len(y) / sr / bar)
    on = librosa.onset.onset_detect(y=y, sr=sr, units="time", backtrack=False, delta=0.12)
    rms = [np.sqrt((y[int(i*bar*sr):int((i+1)*bar*sr)]**2).mean()) for i in range(n)]
    act = [i for i in range(n) if rms[i] >= np.median(rms) * 0.5]          # 鳴っている小節だけ数える
    cnt = [((on >= i*bar) & (on < (i+1)*bar)).sum() for i in act]
    H, P = librosa.effects.hpss(y); perc = float((P**2).sum() / ((H**2).sum() + (P**2).sum()))
    cent = float(np.median(librosa.feature.spectral_centroid(y=y, sr=sr)[0][librosa.feature.rms(y=y)[0] > 0.01]))
    print(f"{path.split('/')[-1]:26s} 回数/小節 {np.median(cnt):4.1f}  アタックの割合 {perc:.2f}  明るさ {cent:.0f}Hz  peak {np.abs(y).max():.2f}")
