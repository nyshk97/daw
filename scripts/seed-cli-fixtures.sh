#!/usr/bin/env bash
# 画面なしの書き出し・測定（daw_cli）の確認用テストプロジェクトのseeder（冪等・再実行可）。
# plan: docs/plans/2026-11-16-0907-headless-render-measure.md
#
#   scripts/seed-cli-fixtures.sh [親フォルダ]   → <親>/0-0-cli-full・0-0-cli-solo・0-0-cli-plain を作り直す
#                                                （親の既定は ~/Music/daw）
#
# 中身（90BPM・48kHz・8小節。WAVは決まった値で生成するので、何度作っても同じバイト列になる）:
#   1 Vox    : モノのクリップ×2（同じWAVを共有。1つ目はgain+3.5dB、2つ目はフェード付き）
#              EQ（ベル2 +3dB）・Comp ON・Reverb Aと Delay へセンド
#   2 Pad    : ステレオのクリップ（ループ1回）・パン左・Reverb Bへセンド・Sat
#   3 Loop   : モノのクリップを +2半音・1.25倍（移調・伸縮の再計算が要る）・Lo-fi
#   4 Keys   : GM音源のピアノ（和音）・ハイパス
#   5 Kick   : GMの固定ピッチのドラム（Kick=36）
#   6 808    : サンプル音源（One Shot・Mono）
#   Master   : Limiterが潰す量のgain（+6dB）・曲末フェード（8小節目）
#   マーカー : verse(1) / hook(3) / verse(5) / hook(7)
#   0-0-cli-solo  は同じ中身で Vox を solo・Pad を mute にしたもの
#   0-0-cli-plain は同じ中身で Loop の移調・伸縮を外したもの（再計算が要らない＝アプリの
#                 --bounce が再計算を待たない版でも書き出しが一意に決まる。リファクタ前後の比較用）
#
# ピッチ補正は入れない（解析のサイドカーが要るため）。
set -euo pipefail
cd "$(dirname "$0")/.."

ROOT="${1:-$HOME/Music/daw}"
mkdir -p "$ROOT"

python3 - "$ROOT" <<'PYEOF'
import json
import math
import os
import shutil
import struct
import sys

root = sys.argv[1]
SR = 48000
BPM = 90.0
BEAT = int(SR * 60 / BPM)  # 32000
BAR = BEAT * 4             # 128000
TPQ = 960                  # ティック/拍
TBAR = TPQ * 4


def write_wav24(path, channels):
    n = len(channels[0])
    nch = len(channels)
    frames = bytearray()
    for i in range(n):
        for c in range(nch):
            v = max(-1.0, min(1.0, channels[c][i]))
            frames += struct.pack("<i", int(round(v * 8388607)))[0:3]
    header = (b"RIFF" + struct.pack("<I", 36 + len(frames)) + b"WAVEfmt "
              + struct.pack("<IHHIIHH", 16, 1, nch, SR, SR * 3 * nch, 3 * nch, 24)
              + b"data" + struct.pack("<I", len(frames)))
    with open(path, "wb") as f:
        f.write(header + bytes(frames))


class Lcg:  # 決まった値のノイズ（Pythonの random はバージョン差を避けて使わない）
    def __init__(self, seed):
        self.s = seed

    def next(self):
        self.s = (self.s * 1103515245 + 12345) & 0x7FFFFFFF
        return self.s / 0x3FFFFFFF - 1.0


def vox():  # 2秒・220Hzの倍音つき＋息っぽいノイズ・ゆるい音量の揺れ
    rng = Lcg(1)
    n = SR * 2
    out = []
    for i in range(n):
        t = i / SR
        env = min(1.0, t / 0.05) * min(1.0, (2.0 - t) / 0.2) * (0.7 + 0.3 * math.sin(2 * math.pi * 3 * t))
        s = 0.35 * math.sin(2 * math.pi * 220 * t) + 0.12 * math.sin(2 * math.pi * 440 * t) \
            + 0.06 * math.sin(2 * math.pi * 660 * t) + 0.03 * rng.next()
        out.append(env * s)
    return [out]


def pad():  # 4秒のステレオ（左右で少しずらした和音）
    n = SR * 4
    left, right = [], []
    for i in range(n):
        t = i / SR
        env = min(1.0, t / 0.3) * min(1.0, (4.0 - t) / 0.3)
        l = sum(math.sin(2 * math.pi * f * t) for f in (261.63, 329.63, 392.0))
        r = sum(math.sin(2 * math.pi * f * 1.003 * t) for f in (261.63, 329.63, 392.0))
        left.append(0.12 * env * l)
        right.append(0.12 * env * r)
    return [left, right]


def loop():  # 2秒・440Hz（移調・伸縮の対象）
    n = SR * 2
    return [[0.3 * min(1.0, (i / SR) / 0.02) * math.sin(2 * math.pi * 440 * i / SR) for i in range(n)]]


def sub808():  # 1秒・55Hzの減衰（サンプル音源）
    n = SR
    return [[0.8 * math.exp(-3.0 * i / SR) * math.sin(2 * math.pi * 55 * i / SR) for i in range(n)]]


def fx(eq_bands=None, eq_enabled=True, comp=None, sat=None, lofi=None):
    bands = eq_bands or [
        {"enabled": False, "freq": 80.0, "gain": 0.0, "q": 0.7071067811865476},
        {"enabled": True, "freq": 250.0, "gain": 0.0, "q": 1.0},
        {"enabled": True, "freq": 3500.0, "gain": 0.0, "q": 1.0},
        {"enabled": True, "freq": 10000.0, "gain": 0.0, "q": 0.7071067811865476},
    ]
    c = {"enabled": False, "threshold": 0.0, "ratio": 4.0, "attack": 10.0, "release": 100.0,
         "makeup": 0.0, "detectorHpf": False}
    c.update(comp or {})
    s = {"enabled": True, "drive": 0.0, "mix": 1.0}
    s.update(sat or {})
    lf = {"enabled": True, "wow": 0.0, "tone": 0.0, "noise": 0.0, "crush": 0.0}
    lf.update(lofi or {})
    return {"eq": {"enabled": eq_enabled, "bands": bands}, "comp": c, "sat": s, "lofi": lf}


def default_bands(**changes):
    bands = fx()["eq"]["bands"]
    for index, values in changes.items():
        bands[int(index[1:])].update(values)
    return bands


ids = iter(range(1, 100000))


def track(name, ttype, **kw):
    t = {"id": next(ids), "type": ttype, "name": name, "mute": False, "solo": False,
         "volume": kw.pop("volume", 0.8), "pan": kw.pop("pan", 0.0),
         "sends": kw.pop("sends", [0.0, 0.0, 0.0]), "fx": kw.pop("fx", fx())}
    t.update(kw)
    return t


def notes(spec):  # spec: [(pitch, startPpq, lengthPpq, velocity)]
    return [{"id": next(ids), "pitch": p, "startPpq": s, "lengthPpq": l, "velocity": v}
            for (p, s, l, v) in spec]


def build_project():
    global ids
    ids = iter(range(1, 100000))  # 変種どうしでIDを揃える
    vox_len = SR * 2
    tracks = [
        track("Vox", "audio", volume=0.9, sends=[0.3, 0.0, 0.2],
              fx=fx(eq_bands=default_bands(b2={"gain": 3.0}),
                    comp={"enabled": True, "threshold": -20.0, "ratio": 4.0}),
              clips=[
                  {"file": "clip-001.wav", "startSample": 0, "offsetSamples": 0,
                   "lengthSamples": vox_len, "muted": False, "gain": 1.5, "id": next(ids)},
                  {"file": "clip-001.wav", "startSample": 4 * BAR, "offsetSamples": 0,
                   "lengthSamples": vox_len, "muted": False, "fadeInSamples": 4800,
                   "fadeOutSamples": 9600, "id": next(ids)},
              ]),
        track("Pad", "audio", volume=0.7, pan=-0.3, sends=[0.0, 0.25, 0.0],
              fx=fx(sat={"drive": 0.4}),
              clips=[{"file": "clip-002.wav", "name": "pad", "startSample": 0, "offsetSamples": 0,
                      "lengthSamples": SR * 4, "muted": False, "loopCount": 1, "id": next(ids)}]),
        track("Loop", "audio", volume=0.6, pan=0.4,
              fx=fx(lofi={"wow": 0.3, "tone": 0.4}),
              clips=[{"file": "clip-003.wav", "startSample": 2 * BAR, "offsetSamples": 0,
                      "lengthSamples": SR * 2, "muted": False, "transposeSemitones": 2,
                      "stretchRatio": 1.25, "id": next(ids)}]),
    ]
    chord = []
    for bar in range(8):
        for p in (60, 64, 67):
            chord.append((p, bar * TBAR, TBAR - TPQ // 2, 80))
    tracks.append(track("Keys", "midi", volume=0.6,
                        fx=fx(eq_bands=default_bands(b0={"enabled": True, "freq": 120.0})),
                        instrument="gm", gmProgram=0, drums=False, drumPitch=-1,
                        regions=[{"id": next(ids), "startPpq": 0, "lengthPpq": 8 * TBAR,
                                  "muted": False, "notes": notes(chord)}]))
    kicks = [(36, b * TPQ, TPQ // 4, 110) for b in range(32)]
    tracks.append(track("Kick", "midi", volume=0.8, instrument="gm", gmProgram=0, drums=True,
                        drumPitch=36,
                        regions=[{"id": next(ids), "startPpq": 0, "lengthPpq": 8 * TBAR,
                                  "muted": False, "notes": notes(kicks)}]))
    subs = []
    for bar in range(8):
        subs.append((36, bar * TBAR, TPQ, 100))
        subs.append((36, bar * TBAR + 2 * TPQ + TPQ // 2, TPQ, 90))
    tracks.append(track("808", "midi", volume=0.7, instrument="sample", gmProgram=0, drums=False,
                        drumPitch=-1, sampleFile="instr-001.wav", sampleName="sub",
                        samplePitchFollow=False, sampleMono=True, sampleRootNote=60,
                        sampleGain=1.0, sampleStartOffset=0, sampleSourceRate=float(SR),
                        regions=[{"id": next(ids), "startPpq": 0, "lengthPpq": 8 * TBAR,
                                  "muted": False, "notes": notes(subs)}]))
    return {
        "version": 21, "nextId": 100000, "bpm": BPM, "sampleRate": float(SR), "memo": "",
        "key": {"root": 0, "mode": "major"},
        "tracks": tracks,
        "markers": [{"bar": 1, "beat": 0, "type": "verse"}, {"bar": 3, "beat": 0, "type": "hook"},
                    {"bar": 5, "beat": 0, "type": "verse"}, {"bar": 7, "beat": 0, "type": "hook"}],
        "cycle": {"start": 0, "end": 0, "enabled": False},
        "fadeOut": {"start": 7 * 16, "end": 8 * 16},
        "buses": [
            {"gain": 1.0, "mute": False,
             "reverb": {"size": 0.35, "damp": 0.55, "width": 1.0, "predelay": 20.0, "lowcut": 100.0}},
            {"gain": 1.0, "mute": False,
             "reverb": {"size": 0.85, "damp": 0.35, "width": 1.0, "predelay": 50.0, "lowcut": 100.0}},
            {"gain": 1.0, "mute": False,
             "delay": {"time": 2, "feedback": 0.35, "tone": 0.5, "pingpong": False}},
        ],
        "master": {"gain": 1.0, "limiter": {"gain": 6.0, "ceiling": -1.0, "release": 60.0}},
    }


wavs = {"clip-001.wav": vox(), "clip-002.wav": pad(), "clip-003.wav": loop(), "instr-001.wav": sub808()}

for name, variant in (("0-0-cli-full", None), ("0-0-cli-solo", "solo"), ("0-0-cli-plain", "plain")):
    dest = os.path.join(root, name)
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(dest)
    for fname, chans in wavs.items():
        write_wav24(os.path.join(dest, fname), chans)
    project = build_project()
    if variant == "solo":
        project["tracks"][0]["solo"] = True
        project["tracks"][1]["mute"] = True
    if variant == "plain":
        loop_clip = project["tracks"][2]["clips"][0]
        del loop_clip["transposeSemitones"]
        del loop_clip["stretchRatio"]
    with open(os.path.join(dest, "project.json"), "w") as f:
        json.dump(project, f, indent=2)
    print(f"wrote {dest}")
PYEOF
