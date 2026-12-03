"""CBSの6曲から借りた性格（楽器1本・9thのコード・メジャーキー寄り・2〜8小節ループ）で、
上モノの候補を5つ、LaLaのプロジェクト（project.json）とMIDIファイルとして書き出す。

進行そのものは写さない（借りるのは性格だけ。docs/design/reference-beat.md）。
ドラムは基準パターン（1・3キック / 2・4スネア / 8分ハット）、ベースはルートだけ。
"""
import json
import random
import struct
import sys
from pathlib import Path

BAR = 3840
BEAT = 960
OUT = Path(sys.argv[1])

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

# コード: (名前, 左手のルート, 右手の4音)。MIDIノート番号（60＝LaLa/LogicのC3）
CH = {
    # 候補1（Dメジャー）
    "Dmaj9": (38, [54, 57, 61, 64]), "Gmaj9": (43, [54, 57, 59, 62]),
    # 候補2（Fメジャー）
    "Bbmaj9": (46, [57, 60, 62, 65]), "Am7": (45, [55, 57, 60, 64]),
    "Gm9": (43, [53, 57, 58, 62]), "C9sus": (36, [53, 58, 62, 67]),
    # 候補3（B♭メジャー）
    "Cm9": (48, [58, 62, 63, 67]), "F9sus": (41, [58, 60, 63, 67]),
    "Bbmaj9b": (46, [57, 60, 62, 65]), "Gm9b": (43, [53, 57, 58, 62]),
    # 候補4（Gメジャー）
    "Cmaj9": (48, [59, 62, 64, 67]), "B7": (47, [57, 59, 63, 66]),
    "Em9": (40, [55, 59, 62, 66]), "Dm9": (50, [53, 57, 60, 64]), "G13": (43, [53, 57, 59, 64]),
    # 候補5（Aメジャー）
    "Amaj9": (45, [56, 59, 61, 64]), "C#m7": (49, [59, 61, 64, 68]),
    "Dmaj9b": (50, [54, 57, 61, 64]), "E9sus": (40, [57, 59, 62, 66]),
}

# 各候補: 名前・BPM・キー・音色・1小節ごとの [(コード, 開始拍, 長さ拍), ...]（ループ単位）
CANDS = [
    dict(id="1", title="2コードの往復", bpm=82, key="Dメジャー", prog=0, tone="Piano",
         like="greenの型（2小節・コード2つ）",
         loop=[[("Dmaj9", 0, 2.4), ("Dmaj9", 2.5, 1.4)],
               [("Gmaj9", 0, 2.4), ("Gmaj9", 2.5, 1.4)]],
         label="Dmaj9 → Gmaj9"),
    dict(id="2", title="1小節ずつ下がる", bpm=89, key="Fメジャー", prog=4, tone="Electric Piano",
         like="Good Timesの型（IVから下がっていく）",
         loop=[[("Bbmaj9", 0, 2.4), ("Bbmaj9", 2.5, 1.4)],
               [("Am7", 0, 2.4), ("Am7", 2.5, 1.4)],
               [("Gm9", 0, 2.4), ("Gm9", 2.5, 1.4)],
               [("C9sus", 0, 3.6)]],
         label="B♭maj9 → Am7 → Gm9 → C9sus"),
    dict(id="3", title="半小節ごとに動く", bpm=89, key="B♭メジャー", prog=4, tone="Electric Piano",
         like="sudoriの型（ジャズ寄り・よく動く）",
         loop=[[("Cm9", 0, 1.8), ("F9sus", 2, 1.8)],
               [("Bbmaj9b", 0, 1.8), ("Gm9b", 2, 1.8)],
               [("Cm9", 0, 1.4), ("F9sus", 1.5, 2.3)],
               [("Bbmaj9b", 0, 3.6)]],
         label="Cm9 → F9sus → B♭maj9 → Gm9"),
    dict(id="4", title="丸サ進行", bpm=86, key="Gメジャー", prog=4, tone="Electric Piano",
         like="日本のchill系で定番の進行（CBSの6曲には無い型）",
         loop=[[("Cmaj9", 0, 2.4), ("Cmaj9", 2.5, 1.4)],
               [("B7", 0, 2.4), ("B7", 2.5, 1.4)],
               [("Em9", 0, 2.4), ("Em9", 2.5, 1.4)],
               [("Dm9", 0, 1.8), ("G13", 2, 1.8)]],
         label="Cmaj9 → B7 → Em9 → Dm9 G13"),
    dict(id="5", title="明るく上がる", bpm=84, key="Aメジャー", prog=4, tone="Electric Piano",
         like="yes?の型（メジャーの素直な進行）",
         loop=[[("Amaj9", 0, 2.4), ("Amaj9", 2.5, 1.4)],
               [("C#m7", 0, 2.4), ("C#m7", 2.5, 1.4)],
               [("Dmaj9b", 0, 2.4), ("Dmaj9b", 2.5, 1.4)],
               [("E9sus", 0, 3.6)]],
         label="Amaj9 → C♯m7 → Dmaj9 → E9sus"),
]
N_BARS = 8


def note(pitch, start, length, vel):
    return {"id": 0, "pitch": int(pitch), "startPpq": int(start), "lengthPpq": max(1, int(length)), "velocity": int(vel)}


def track(name, notes, *, program=0, drums=False, drum_pitch=-1, volume=0.7, sends=(0.0, 0.0, 0.0)):
    return {"id": 0, "type": "midi", "name": name, "mute": False, "solo": False, "volume": volume,
            "pan": 0.0, "sends": list(sends), "fx": json.loads(json.dumps(FX)),
            "instrument": "gm", "gmProgram": program, "drums": drums, "drumPitch": drum_pitch,
            "regions": [{"id": 0, "startPpq": 0, "lengthPpq": N_BARS * BAR, "muted": False, "notes": notes}]}


def keys_notes(cand, rng):
    out = []
    for bar in range(N_BARS):
        hits = cand["loop"][bar % len(cand["loop"])]
        for i, (name, beat, length) in enumerate(hits):
            root, rh = CH[name]
            start = bar * BAR + int(beat * BEAT)
            # 小節の頭は強め、2回目の打鍵は弱め（弾き直しのニュアンス）
            base = 80 if beat == 0 else 66
            out.append(note(root + 12, start, length * BEAT, base - 8 + rng.randint(-3, 3)))
            for k, p in enumerate(rh):
                # 下の音から少しずつ遅らせて、和音を同時に置いた硬さを避ける（1音あたり12ティック≒8ms前後）
                out.append(note(p, start + 12 * (k + 1), length * BEAT - 12 * (k + 1), base + rng.randint(-5, 5)))
    return out


def bass_notes(cand):
    out = []
    for bar in range(N_BARS):
        hits = cand["loop"][bar % len(cand["loop"])]
        seen = set()
        for name, beat, length in hits:
            root = CH[name][0]
            pc = root % 12
            p = 24 + pc if 24 + pc >= 31 else 36 + pc   # G0〜F#1の1オクターブ上＝31〜42に収める
            start = bar * BAR + int(beat * BEAT)
            out.append(note(p, start, min(length, 1.5) * BEAT, 92 if (name, 0) not in seen else 80))
            seen.add((name, 0))
    return out


def drum_tracks():
    kick, snare, hat = [], [], []
    for bar in range(N_BARS):
        b = bar * BAR
        kick.append(note(36, b, 240, 110))
        kick.append(note(36, b + 2 * BEAT, 240, 104))
        if bar % 2 == 1:
            kick.append(note(36, b + int(2.5 * BEAT), 240, 88))   # 2小節に1回だけ3拍裏に足す
        snare.append(note(38, b + BEAT, 240, 104))
        snare.append(note(38, b + 3 * BEAT, 240, 108))
        for e in range(8):
            hat.append(note(42, b + e * 480, 200, 88 if e % 2 == 0 else 58))
    return [track("Kick", kick, drums=True, drum_pitch=36, volume=0.8),
            track("Snare", snare, drums=True, drum_pitch=38, volume=0.6),
            track("Hat", hat, drums=True, drum_pitch=42, volume=0.5)]


def vlq(n):
    b = [n & 0x7F]
    n >>= 7
    while n:
        b.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(b))


def write_mid(path, notes, bpm, program):
    ev = [(0, 1, bytes([0xC0, program]))]
    for n in notes:
        ev.append((n["startPpq"], 2, bytes([0x90, n["pitch"], n["velocity"]])))
        ev.append((n["startPpq"] + n["lengthPpq"], 0, bytes([0x80, n["pitch"], 0])))
    ev.sort(key=lambda e: (e[0], e[1]))
    tempo = int(60_000_000 / bpm)
    body = b"\x00\xff\x51\x03" + tempo.to_bytes(3, "big")
    t = 0
    for tick, _, data in ev:
        body += vlq(tick - t) + data
        t = tick
    body += vlq(max(0, N_BARS * BAR - t)) + b"\xff\x2f\x00"
    path.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 0, 1, BEAT) + b"MTrk" + struct.pack(">I", len(body)) + body)


def main():
    meta = []
    for c in CANDS:
        rng = random.Random(int(c["id"]))
        keys = keys_notes(c, rng)
        proj = {
            "version": 21, "nextId": 100000, "bpm": float(c["bpm"]), "sampleRate": 48000.0, "memo": "",
            "tracks": [track("Keys", keys, program=c["prog"], volume=1.0 if c["prog"] == 0 else 0.7, sends=(0.18, 0.0, 0.0)),
                       track("Bass", bass_notes(c), program=33, volume=0.7)] + drum_tracks(),
            "markers": [{"bar": 1, "beat": 0, "type": "hook"}],
            "cycle": {"start": 0, "end": 0, "enabled": False},
            "fadeOut": {"start": 0, "end": 0},
            "buses": BUSES,
            "master": {"gain": 1.0, "limiter": {"gain": 7.0, "ceiling": -1.0, "release": 60.0}},
        }
        d = OUT / f"cand-{c['id']}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "project.json").write_text(json.dumps(proj, ensure_ascii=False, indent=1))
        write_mid(OUT / f"cand-{c['id']}-keys.mid", keys, c["bpm"], c["prog"])
        meta.append({k: c[k] for k in ("id", "title", "bpm", "key", "tone", "like", "label")})
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print("wrote", len(CANDS), "candidates to", OUT)


main()
