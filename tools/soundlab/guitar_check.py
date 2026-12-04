"""書き出したギターが、型どおりの位置で鳴っているか・和音の構成音が合っているかを測る。
使い方: check.py <wav> [lead秒]"""
import sys, numpy as np, librosa
y, sr = librosa.load(sys.argv[1], sr=None, mono=True)
lead = float(sys.argv[2]) if len(sys.argv) > 2 else 0.25
BEAT = 60 / 89
on = librosa.onset.onset_detect(y=y, sr=sr, units="time", backtrack=False, delta=0.12)
beats = (on - lead) / BEAT
print("onsets(拍, 最初の2小節):", [round(float(b), 2) for b in beats if b < 8])
names = ["C","C#","D","E♭","E","F","F#","G","A♭","A","B♭","B"]
want = [{10,2,5,9,0}, {9,0,4,7}, {7,10,2,5,9}, {0,5,7,10,2}]
C = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=512)
for bar in range(8):
    a = int((lead + bar*4*BEAT) * sr / 512); b = int((lead + (bar+1)*4*BEAT) * sr / 512)
    c = C[:, a:b].mean(axis=1); top = np.argsort(c)[::-1][:5]
    inside = c[list(want[bar % 4])].sum() / c.sum()
    print(f"bar{bar+1}: 強い音 {[names[i] for i in top]}  和音の構成音が占める割合 {inside:.2f}")
x = np.abs(y); print("peak", x.max(), "張り付き", int((x > 0.999).sum()))
