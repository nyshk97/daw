"""同じ進行（前回の案2: B♭maj9 → Am7 → Gm9 → C9sus・89BPM）を、楽器だけ変えて7本書き出す。
楽器ごとに弾き方は変える（ギターは分散・パッドは伸ばす）。そうしないと楽器の良し悪しでなく
「その楽器に合わない弾き方」を聴くことになるため。

使い方: make2.py <出力フォルダ> [volumes.json]
  volumes.json があれば、楽器ごとのフェーダー値をそこから読む（2回目の書き出しで音量を揃える用）。
"""
import json
import random
import sys
from pathlib import Path

BAR, BEAT, N_BARS, BPM = 3840, 960, 8, 89
OUT = Path(sys.argv[1])
VOLS = json.loads(Path(sys.argv[2]).read_text()) if len(sys.argv) > 2 else {}

FX = {
    "eq": {"enabled": True, "bands": [
        {"enabled": False, "freq": 80.0, "gain": 0.0, "q": 0.7071067811865476},
        {"enabled": True, "freq": 250.0, "gain": 0.0, "q": 1.0},
        {"enabled": True, "freq": 3500.0, "gain": 0.0, "q": 1.0},
        {"enabled": True, "freq": 10000.0, "gain": 0.0, "q": 0.7071067811865476}]},
    "comp": {"enabled": False, "threshold": 0.0, "ratio": 4.0, "attack": 10.0,
             "release": 100.0, "makeup": 0.0, "detectorHpf": False},
    "sat": {"enabled": True, "drive": 0.0, "mix": 1.0},
    "lofi": {"enabled": True, "wow": 0.0, "tone": 0.0, "noise": 0.0, "crush": 0.0},
}
BUSES = [
    {"gain": 1.0, "mute": False, "reverb": {"size": 0.35, "damp": 0.55, "width": 1.0, "predelay": 20.0, "lowcut": 100.0}},
    {"gain": 1.0, "mute": False, "reverb": {"size": 0.85, "damp": 0.35, "width": 1.0, "predelay": 50.0, "lowcut": 100.0}},
    {"gain": 1.0, "mute": False, "delay": {"time": 2, "feedback": 0.35, "tone": 0.5, "pingpong": False}},
]
# (左手のルート, 右手の4音)。1小節に1コード
PROG = [(46, [57, 60, 62, 65]), (45, [55, 57, 60, 64]), (43, [53, 57, 58, 62]), (36, [53, 58, 62, 67])]

INSTS = [
    dict(id="A", name="エレピ", gm=4, style="block", note="前回の案2と同じ音。比べる基準"),
    dict(id="B", name="ヴィブラフォン", gm=11, style="block", note="鉄琴の仲間。丸くて余韻が長い"),
    dict(id="C", name="ナイロンギター", gm=24, style="arp", note="1音ずつ分けて弾く形"),
    dict(id="D", name="ジャズギター", gm=26, style="comp", note="短く刻む形"),
    dict(id="E", name="オルガン", gm=16, style="sustain", note="伸ばしっぱなし"),
    dict(id="F", name="パッド", gm=89, style="sustain", note="柔らかいシンセの持続音"),
    dict(id="G", name="オルゴール", gm=10, style="arp_hi", note="1オクターブ上で1音ずつ"),
]


def note(pitch, start, length, vel):
    return {"id": 0, "pitch": int(pitch), "startPpq": int(start), "lengthPpq": max(1, int(length)),
            "velocity": max(1, min(127, int(vel)))}


def track(name, notes, *, program=0, drums=False, drum_pitch=-1, volume=0.7, sends=(0.0, 0.0, 0.0)):
    return {"id": 0, "type": "midi", "name": name, "mute": False, "solo": False, "volume": volume,
            "pan": 0.0, "sends": list(sends), "fx": json.loads(json.dumps(FX)),
            "instrument": "gm", "gmProgram": program, "drums": drums, "drumPitch": drum_pitch,
            "regions": [{"id": 0, "startPpq": 0, "lengthPpq": N_BARS * BAR, "muted": False, "notes": notes}]}


def keys_notes(style, rng):
    out = []
    for bar in range(N_BARS):
        root, rh = PROG[bar % 4]
        b = bar * BAR
        last = bar % 4 == 3
        if style == "block":
            hits = [(0, 3.6)] if last else [(0, 2.4), (2.5, 1.4)]
            for beat, length in hits:
                base = 80 if beat == 0 else 66
                s = b + int(beat * BEAT)
                out.append(note(root + 12, s, length * BEAT, base - 8 + rng.randint(-3, 3)))
                for k, p in enumerate(rh):
                    out.append(note(p, s + 12 * (k + 1), length * BEAT - 12 * (k + 1), base + rng.randint(-5, 5)))
        elif style == "sustain":
            out.append(note(root + 12, b, 3.9 * BEAT, 66))
            for p in rh:
                out.append(note(p, b, 3.9 * BEAT, 70 + rng.randint(-3, 3)))
        elif style in ("arp", "arp_hi"):
            up = 12 if style == "arp_hi" else 0
            seq = [root + 12, rh[0], rh[1], rh[3], rh[2], rh[1], rh[3], rh[2]]
            for e, p in enumerate(seq):
                # 8分音符で1音ずつ。音は次の音に重ねて1拍半伸ばす（爪弾いた弦が鳴り続ける感じ）
                vel = (84 if e in (0, 4) else 70) + rng.randint(-5, 5)
                out.append(note(p + up, b + e * 480, 1.5 * BEAT, vel))
        elif style == "comp":
            for beat, length, vel in [(0, 0.9, 82), (1.5, 0.35, 64), (2.5, 1.0, 76)]:
                s = b + int(beat * BEAT)
                for k, p in enumerate(rh):
                    out.append(note(p, s + 18 * k, length * BEAT, vel + rng.randint(-4, 4)))
    return out


def bass_notes():
    out = []
    for bar in range(N_BARS):
        root = PROG[bar % 4][0]
        pc = root % 12
        p = 24 + pc if 24 + pc >= 31 else 36 + pc
        out.append(note(p, bar * BAR, 1.5 * BEAT, 92))
        if bar % 4 != 3:
            out.append(note(p, bar * BAR + int(2.5 * BEAT), 1.4 * BEAT, 80))
    return out


def drum_tracks():
    kick, snare, hat = [], [], []
    for bar in range(N_BARS):
        b = bar * BAR
        kick += [note(36, b, 240, 110), note(36, b + 2 * BEAT, 240, 104)]
        if bar % 2 == 1:
            kick.append(note(36, b + int(2.5 * BEAT), 240, 88))
        snare += [note(38, b + BEAT, 240, 104), note(38, b + 3 * BEAT, 240, 108)]
        hat += [note(42, b + e * 480, 200, 88 if e % 2 == 0 else 58) for e in range(8)]
    return [track("Kick", kick, drums=True, drum_pitch=36, volume=0.8),
            track("Snare", snare, drums=True, drum_pitch=38, volume=0.6),
            track("Hat", hat, drums=True, drum_pitch=42, volume=0.5)]


meta = []
for inst in INSTS:
    rng = random.Random(ord(inst["id"]))
    vol = float(VOLS.get(inst["id"], 0.5))
    proj = {
        "version": 21, "nextId": 100000, "bpm": float(BPM), "sampleRate": 48000.0, "memo": "",
        "tracks": [track("Keys", keys_notes(inst["style"], rng), program=inst["gm"], volume=vol, sends=(0.18, 0.0, 0.0)),
                   track("Bass", bass_notes(), program=33, volume=0.7)] + drum_tracks(),
        "markers": [{"bar": 1, "beat": 0, "type": "hook"}],
        "cycle": {"start": 0, "end": 0, "enabled": False},
        "fadeOut": {"start": 0, "end": 0},
        "buses": BUSES,
        "master": {"gain": 1.0, "limiter": {"gain": 7.0, "ceiling": -1.0, "release": 60.0}},
    }
    d = OUT / f"inst-{inst['id']}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "project.json").write_text(json.dumps(proj, ensure_ascii=False, indent=1))
    meta.append({**inst, "volume": vol})
(OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
print("wrote", len(INSTS), "to", OUT)
