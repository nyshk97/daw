"""RealStratの型（パターンのMIDI）と和音を、aurender用のnotes.jsonにする。
使い方: mknotes.py <pattern.mid> <out.json> [--bars 8] [--octave 0] [--lead 0.25]
和音は1小節ずつ B♭maj9 → Am7 → Gm9 → C9sus（89BPM）。型は小節の頭に合わせて繰り返す。
"""
import json, sys, math
import mido
BPM = 89.0
BEAT = 60.0 / BPM
args = sys.argv[1:]
mid, out = args[0], args[1]
opt = dict(zip(args[2::2], args[3::2]))
bars = int(opt.get("--bars", 8)); lead = float(opt.get("--lead", 0.25)); octv = int(opt.get("--octave", 0))
# 和音（鍵盤で押さえる形。RealStratが名前を読み取って、ギターの押さえ方に組み直す）
CH = [[46, 50, 53, 57, 60],      # B♭maj9: B♭ D F A C
      [45, 48, 52, 55],          # Am7:   A C E G
      [43, 46, 50, 53, 57],      # Gm9:   G B♭ D F A
      [48, 53, 55, 58, 62]]      # C9sus: C F G B♭ D
m = mido.MidiFile(mid)
tpb = m.ticks_per_beat
ev = []   # (beat_on, beat_len, note, vel, ch)
on = {}
length_beats = 0
for t in m.tracks:
    tt = 0
    for x in t:
        tt += x.time
        if x.type == "note_on" and x.velocity > 0:
            on[(x.channel, x.note)] = (tt, x.velocity)
        elif x.type in ("note_off", "note_on"):
            k = (x.channel, x.note)
            if k in on:
                s, v = on.pop(k)
                ev.append((s / tpb, (tt - s) / tpb, x.note, v, x.channel))
        length_beats = max(length_beats, tt / tpb)
pat_beats = 2 if length_beats <= 2 else math.ceil(length_beats / 4 - 1e-6) * 4   # 半小節の型は半小節で、それ以外は小節の倍数へ切り上げて繰り返す
notes = []
total_beats = bars * 4
b = 0
while b < total_beats:
    for s, l, n, v, c in ev:
        if b + s < total_beats:
            notes.append({"pitch": n, "start": lead + (b + s) * BEAT, "length": max(0.02, min(l, total_beats - b - s) * BEAT - 0.005), "velocity": v, "channel": c})
    b += pat_beats
for bar in range(bars):
    ch = CH[bar % 4]
    st = lead + bar * 4 * BEAT - 0.03          # 型の最初の一打より少し前に押さえる
    for p in ch:
        notes.append({"pitch": p + 12 * octv, "start": max(0.0, st), "length": 4 * BEAT - 0.04, "velocity": 90})
notes.sort(key=lambda n: n["start"])
json.dump(notes, open(out, "w"))
print(f"{mid.split('/')[-1]}: pattern {length_beats:.2f} beats -> loop {pat_beats} beats, {len(notes)} notes, {total_beats*BEAT+lead:.2f}s")
