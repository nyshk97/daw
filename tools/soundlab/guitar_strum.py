"""ギターのストロークを打ち込みで作る。同じ型（自分で書いたもの）を、2通りのnotes.jsonにする。
  - omni: 1音ずつの録音しか持たない音源（Omnisphere等）向け。弦ごとの音に展開する
  - realstrat: MusicLab RealStrat向け。和音＋Stroke Mapの鍵（17/18/19/20）で渡し、展開は音源に任せる

使い方: strum.py <型の名前> <omni|realstrat> <out.json> [--bars 8] [--full-ch 1] [--mute-ch 0] [--seed 1]

型は (拍, 種類, 強さ) の並び。種類: D=下ろす / U=上げる / d=弦を止めて下ろす / u=弦を止めて上げる。
"""
import json, random, sys

BPM = 89.0
BEAT = 60.0 / BPM
LEAD = 0.25            # 和音を先に押さえるための前置き（書き出したあとで切る）
ATTACK = 0.020         # Omnisphereのストラトは、鍵を押してから音が立つまで約22ms（測った値）。その分だけ前へ寄せる

PATTERNS = {
    # ゆるいストローク: 1小節に6打。2拍目と4拍目の頭を空けて、裏で引っかける
    "yurui": (4, [(0.0, "D", 100), (0.75, "U", 72), (1.5, "D", 86), (2.5, "U", 76), (3.0, "D", 92), (3.5, "U", 68)]),
    # 止めた音入り: 2拍目と4拍目に「チャッ」を置き、その前後を裏の上げで埋める
    "kizami": (4, [(0.0, "D", 100), (0.5, "d", 56), (0.75, "U", 74), (1.0, "d", 84), (1.75, "U", 70),
                   (2.0, "D", 90), (2.5, "d", 56), (2.75, "U", 72), (3.0, "d", 84), (3.5, "D", 78), (3.75, "U", 64)]),
}
# 鍵盤で押さえる和音（RealStratに渡す用）と、ギターの押さえ方（低い弦→高い弦。omni用）
KEYS = [[46, 50, 53, 57, 60], [45, 48, 52, 55], [43, 46, 50, 53, 57], [48, 53, 55, 58, 62]]   # B♭maj9 / Am7 / Gm9 / C9sus
SHAPES = [[46, 53, 57, 62, 65],      # B♭maj7: x13231 の形（5弦ルート）
          [45, 52, 55, 60, 64],      # Am7:   x02010
          [43, 53, 58, 62, 69],      # Gm9:   3x333(5)
          [48, 55, 58, 62, 65]]      # C9sus: x3x333 寄り
STROKE_KEY = {"D": 17, "U": 18, "d": 19, "u": 20}

a = sys.argv[1:]
name, mode, out = a[0], a[1], a[2]
opt = dict(zip(a[3::2], a[4::2]))
bars = int(opt.get("--bars", 8)); full_ch = int(opt.get("--full-ch", 1)); mute_ch = int(opt.get("--mute-ch", 0))
rng = random.Random(int(opt.get("--seed", 1)))
plen, pat = PATTERNS[name]
strokes = []   # (拍, 種類, 強さ)  曲全体
b = 0
while b < bars * 4:
    strokes += [(b + s, k, v) for s, k, v in pat if b + s < bars * 4]
    b += plen
notes = []

if mode == "realstrat":
    for s, k, v in strokes:
        notes.append({"pitch": STROKE_KEY[k], "start": LEAD + s * BEAT, "length": 0.08, "velocity": v})
    for bar in range(bars):
        for p in KEYS[bar % 4]:
            notes.append({"pitch": p, "start": LEAD + bar * 4 * BEAT - 0.03, "length": 4 * BEAT - 0.04, "velocity": 90})
else:
    # 弦ごとに「今鳴っている音」を持ち、次にその弦に触るストローク・弦を止めるストローク・和音の変わり目で切る
    ringing = {}   # 弦の番号 -> noteの辞書
    def stop(string, t):
        n = ringing.pop(string, None)
        if n: n["length"] = max(0.03, t - n["start"])
    for i, (s, k, v) in enumerate(strokes):
        bar = int(s // 4); shape = SHAPES[bar % 4]
        t = LEAD + s * BEAT + rng.uniform(-0.004, 0.006) - ATTACK
        if i and int(strokes[i - 1][0] // 4) != bar:          # 和音が変わる: 押さえ替えで全部の弦が一瞬止まる
            for st in list(ringing): stop(st, t - 0.045)
        n_str = len(shape)
        if k in "Dd":
            order = list(range(n_str))                          # 低い弦から
        else:
            order = list(range(n_str - 1, max(-1, n_str - 4), -1))   # 上げは高い弦3本だけ
        gap = rng.uniform(0.006, 0.010) if k in "DU" else rng.uniform(0.004, 0.006)   # 弦1本ごとのずれ（全体で30〜45ms）
        if k in "du":
            for st in list(ringing): stop(st, t)                # 止めた音は、鳴っている弦も全部止める
        for j, st in enumerate(order):
            tt = t + j * gap
            vel = v + rng.randint(-6, 6) + (4 if j == 0 else 0) - (0 if k in "Dd" else 0)
            vel = max(20, min(127, vel))
            if k in "DU":
                stop(st, tt - 0.004)
                n = {"pitch": shape[st], "start": tt, "length": 0.5, "velocity": vel, "channel": full_ch}
                ringing[st] = n
            else:
                n = {"pitch": shape[st], "start": tt, "length": 0.05, "velocity": vel, "channel": mute_ch}
            notes.append(n)
    end = LEAD + bars * 4 * BEAT
    for st in list(ringing): stop(st, end - 0.02)

notes.sort(key=lambda n: n["start"])
json.dump(notes, open(out, "w"))
print(f"{name}/{mode}: {len(strokes)} strokes -> {len(notes)} notes")
