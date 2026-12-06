#!/usr/bin/env python
"""ビートのたたき台を組む: 上モノの候補（upper_loops.py）＋キットのドラム＋進行に従うベース → LaLaのプロジェクト。

上モノは単体では選べなかった（2026-12-05の耳:「ドラムが入って初めてイメージできる」）。全部入りを聴いて1つ選び、
気になるパートだけ差し替える流れの、全部入りを作る道具（docs/design/sound-palette.md「曲を作る流れ」）。

1本のたたき台＝1つのプロジェクトのフォルダ。選んだものがそのままLaLaで開ける:
  Upper（オーディオ・上モノのループ）/ Bass（オーディオ・Omnisphereで鳴らしたループ）/
  Kick・Snare・Hat（MIDI＋サンプル音源。キットの単発を instr-NNN.wav として持ち込む。打ち方は基準のパターン）

音量は決め打ちにせず、書き出して測って解く（キットごとに単発のエネルギーが違うので、固定の値では釣り合いが崩れる）:
  1回目の書き出しのステムから、スネアとハットをキック基準の帯域RMSの差（kits.json の balance_db）に、
  ベースと上モノをドラム全体基準の聴感の差（levels_lu）に合わせる倍率を出し、プロジェクトに書いて2回目を書き出す。

使い方（miniで。音源と単発がminiにしか無い）:
  sketch.py make --upper <棚のループ.wav>... --kit boogie tape606 --out <置き場> [--bars 8]
    → <置き場>/<番号>-<楽器>-<キット>/project.json ほか、<置き場>/<同じ名前>.wav（ミックス）と .json（測った値）
  sketch.py list   # キットの一覧
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "tools" / "drumlab"))
import upper_loops as ul  # noqa: E402

KITS = HERE / "kits.json"
SR = 48000
BAR, BEAT = 3840, 960
V0 = 0.5                 # 1回目の書き出しのフェーダー（解く前の仮の値）
DRUMS_LUFS = -22.0       # ドラム全体の聴感の大きさの出発点（下の PEAK_DB に収まらなければ全体を下げる）
PEAK_DB = -4.0           # Masterに入る前のミックスのピークの上限。Limiter（天井-1dB）がキックの頭を潰さない余裕。
                         # -22 LUFSのままだとLimiterが2.7〜5.7dB掛かった（2026-12-05）
MAX_GAIN = 3.981         # クリップのgain・sampleGainの上限（+12dB）
LANES = ("kick", "snare", "hat")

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


def load_kits() -> dict:
    return json.loads(KITS.read_text())


# --- 音符 ---------------------------------------------------------------------

def bass_notes(side: dict) -> list[dict]:
    """ルートだけのベース（12/03〜04に耳を通した形）: コードの頭で1回、1小節続くコードは3拍目の裏でもう1回。
    型の最後を長く1回弾く小節（上モノが伸ばすところ）は頭の1回だけ。高さは G1〜F#2（31〜42）に収める"""
    t = ul.TEMPLATES.get(side["template"], {})
    cycle = len(t.get("bars", [])) or side["loop_bars"]
    out = []
    for c in side["chords"]:
        pc = c["root_pc"]
        p = 24 + pc if 24 + pc >= 31 else 36 + pc
        bar = int(c["beat"] // 4)
        long_hit = t.get("long_last", False) and bar % cycle == cycle - 1 and c["beats"] >= 4
        out.append({"pitch": p, "beat": c["beat"], "len": min(c["beats"], 1.5), "vel": 92, "dt": 0.0})
        if c["beats"] >= 4 and not long_hit:
            out.append({"pitch": p, "beat": c["beat"] + 2.5, "len": 1.4, "vel": 80, "dt": 0.0})
    return out


# お手本（CBS yes?）のベースは、ルートを置いていなかった: 小節の前半は休み、後半に F#→F#（オクターブ下）→F→D# と音階を下りて、
# 次の小節の頭の少し後に D#→C# と着地する。どの音も16分音符1個ぶん前後で切る。これを自分の音色（Warm Simple Bass）で鳴らすと
# 本人の耳で「全然違和感ない」、ルートを1.5拍伸ばす初版は「結構違和感」だった（2026-12-05のはしご）＝差は音色でなく弾き方。
# フレーズそのものは写さず、性格だけ借りる: ①位置はリファレンスの分析値（16分ごとの鳴りやすさ）から2小節の形を作って繰り返す
# ②短く切る ③コードの変わり目の手前の音は、次のルートへ音階を1つずつ下りる ④2つ目の音はオクターブ下に落とすことがある
DEFAULT_BASS_PROFILE = [0.3, 0.1, 0.6, 0.1, 0.45, 0.1, 0.2, 0.1, 0.4, 0.1, 0.45, 0.1, 0.6, 0.15, 0.55, 0.3]
SCALES = {"major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10]}


def _bass_pitch(pc: int) -> int:
    return 24 + pc if 24 + pc >= 31 else 36 + pc     # G1〜F#2（31〜42）


def _step_above(pitch: int, steps: int, key_root: int, mode: str) -> int:
    """pitch から、キーの音階で steps 個ぶん上の音"""
    scale = sorted({(key_root + d) % 12 for d in SCALES[mode]})
    p = pitch
    for _ in range(steps):
        p += 1
        while p % 12 not in scale:
            p += 1
    return p


def bass_walk(side: dict, card: dict | None, rng) -> list[dict]:
    m = re.fullmatch(r"([A-G][#b]?)(maj|min)", side["key"])
    key_root, mode = ul.NOTE_PC[m.group(1)], "major" if m.group(2) == "maj" else "minor"
    bass = (card or {}).get("bass", {})
    prof = np.array(bass.get("onset_rate_by_16th") or DEFAULT_BASS_PROFILE, dtype=float)
    per_bar = int(np.clip(round(bass.get("notes_per_bar", 3.5) * 0.8), 2, 4))   # 分析値は曲全体の平均で、多めに出る
    # 2小節の形（16分の位置）。重みの大きい位置から、隣り合わない（16分で連続しない）ように取る
    motif = []
    for bar in range(2):
        w = prof.copy() * np.array([0.5 + rng.random() for _ in range(16)])
        picked = []
        for i in np.argsort(w)[::-1]:
            if len(picked) < per_bar and all(abs(int(i) - j) > 1 for j in picked):
                picked.append(int(i))
        motif.append(sorted(picked))
    bars = side["loop_bars"]
    onsets = [(b * 16 + i) / 4.0 for b in range(bars) for i in motif[b % 2]]         # 拍
    chords = side["chords"]
    out = []
    for ci, c in enumerate(chords):
        nxt = chords[(ci + 1) % len(chords)]
        root, nroot = _bass_pitch(c["root_pc"]), _bass_pitch(nxt["root_pc"])
        mine = [t for t in onsets if c["beat"] <= t < c["beat"] + c["beats"]]
        n_app = min(2, max(0, len(mine) - 1)) if nxt["root_pc"] != c["root_pc"] else 0
        for k, t in enumerate(mine):
            from_end = len(mine) - 1 - k
            if from_end < n_app:
                p = _step_above(nroot, from_end + 1, key_root, mode)      # 次のルートの2つ上 → 1つ上、と下りて着地へ
                if p - root > 9:
                    p -= 12
            elif k == 1 and len(mine) - n_app >= 2 and rng.random() < 0.6:
                p = root - 12 if root - 12 >= 28 else root + 12           # 2つ目はオクターブを替える
            else:
                p = root
            out.append({"pitch": p, "beat": round(t, 4), "len": 0.3 if from_end else 0.45, "vel": 96 if k == 0 else 88, "dt": 0.0})
    return out


def _note(pitch, start, length, vel):
    return {"id": 0, "pitch": int(pitch), "startPpq": int(start), "lengthPpq": int(length), "velocity": int(vel)}


def drum_notes() -> dict[str, list[dict]]:
    """基準のパターン（2小節）: 1・3キック / 2・4スネア / 8分ハット。2小節目だけ3拍目の裏にキックを足す"""
    kick, snare, hat = [], [], []
    for bar in range(2):
        b = bar * BAR
        kick += [_note(36, b, 240, 110), _note(36, b + 2 * BEAT, 240, 104)]
        if bar == 1:
            kick.append(_note(36, b + int(2.5 * BEAT), 240, 88))
        snare += [_note(38, b + BEAT, 240, 104), _note(38, b + 3 * BEAT, 240, 108)]
        hat += [_note(42, b + e * 480, 200, 88 if e % 2 == 0 else 58) for e in range(8)]
    return {"kick": kick, "snare": snare, "hat": hat}


# --- プロジェクト ---------------------------------------------------------------

def _track(name: str, kind: str, **kw) -> dict:
    return {"id": 0, "type": kind, "name": name, "mute": False, "solo": False, "volume": V0, "pan": 0.0,
            "sends": [0.0, 0.0, 0.0], "fx": json.loads(json.dumps(FX)), **kw}


def build_project(pdir: Path, side: dict, upper_wav: Path, bass_wav: Path, kit: dict, samples_dir: Path, bars: int) -> dict:
    pdir.mkdir(parents=True)
    loop_len = sf.info(str(upper_wav)).frames
    reps = max(1, bars // side["loop_bars"])
    shutil.copyfile(upper_wav, pdir / "clip-001.wav")
    shutil.copyfile(bass_wav, pdir / "clip-002.wav")

    def clip(file, name):
        return [{"file": file, "name": name, "startSample": 0, "offsetSamples": 0, "lengthSamples": loop_len,
                 "muted": False, "loopCount": reps - 1, "gain": 1.0, "id": 0}]

    tracks = [_track("Upper", "audio", clips=clip("clip-001.wav", side["instrument"]["patch"])),
              _track("Bass", "audio", clips=clip("clip-002.wav", kit["bass"]["patch"]))]
    # ベースに30Hzのハイパス（12dB/oct）。Tom-Tom Bassは書いた高さの2オクターブ下（13〜19Hz）に、基音と同じくらい強い
    # 成分を持つ（2026-12-05実測）。耳にはほぼ聞こえないが音量の余裕を食う。いちばん低い音（G1・49Hz）は約0.5dBしか削らない
    tracks[1]["fx"]["eq"]["bands"][0] |= {"enabled": True, "freq": 30.0}
    notes = drum_notes()
    for i, lane in enumerate(LANES, start=1):
        src = samples_dir / kit[lane]
        y, sr = sf.read(str(src), always_2d=True)
        sf.write(str(pdir / f"instr-{i:03d}.wav"), y, sr, subtype="PCM_24")   # SRは元のまま（サンプル音源が合わせる）
        tracks.append(_track(lane.capitalize(), "midi", instrument="sample", gmProgram=0, drums=False, drumPitch=-1,
                             sampleFile=f"instr-{i:03d}.wav", sampleName=src.stem, samplePitchFollow=False,
                             sampleMono=False, sampleRootNote=60, sampleGain=1.0, sampleStartOffset=0,
                             regions=[{"id": 0, "startPpq": 0, "lengthPpq": 2 * BAR, "muted": False,
                                       "loopCount": bars // 2 - 1, "notes": notes[lane]}]))
    m = re.fullmatch(r"([A-G][#b]?)(maj|min)", side["key"])
    return {
        "version": 21, "nextId": 100000, "bpm": float(side["bpm"]), "sampleRate": float(SR), "memo": "",
        "key": {"root": ul.NOTE_PC[m.group(1)], "mode": "major" if m.group(2) == "maj" else "minor"},
        "tracks": tracks, "markers": [{"bar": 1, "beat": 0, "type": "hook"}],
        "cycle": {"start": 0, "end": 0, "enabled": False}, "fadeOut": {"start": 0, "end": 0},
        "buses": BUSES, "master": {"gain": 1.0, "limiter": {"gain": 0.0, "ceiling": -1.0, "release": 60.0}},
    }


def save(pdir: Path, proj: dict) -> None:
    (pdir / "project.json").write_text(json.dumps(proj, ensure_ascii=False, indent=1))


def cli(*args: str) -> str:
    """daw_cli（mise run cli。毎回ビルドを確かめてから走る）"""
    r = subprocess.run(["mise", "run", "cli", "--", *args], cwd=REPO, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"daw_cli {' '.join(args[:2])} が失敗:\n{r.stderr[-1500:]}")
    for line in r.stderr.splitlines():
        if line.startswith("warning:"):
            print("  " + line)
    return r.stdout


def read_stems(folder: Path) -> dict[str, np.ndarray]:
    out = {}
    for f in sorted(folder.glob("track-*.wav")):
        name = re.fullmatch(r"track-\d+-(.+)", f.stem).group(1).lower()
        out[name] = sf.read(str(f), dtype="float64", always_2d=True)[0].mean(axis=1)
    return out


def band_rms(y: np.ndarray, lane: str) -> float:
    from kittarget import LANES as BANDS, _bandpass
    return float(np.sqrt(np.mean(_bandpass(y, SR, *BANDS[lane]["detect"]) ** 2))) + 1e-12


def db(x: float) -> float:
    return 20 * math.log10(max(x, 1e-12))


def solve(stems: dict[str, np.ndarray], kits: dict) -> dict[str, float]:
    """1回目のステムから、各トラックに掛ける倍率を出す"""
    from kittarget import loudness_lufs
    k = band_rms(stems["kick"], "kick")
    mult = {"kick": 1.0}
    for lane in ("snare", "hat"):
        mult[lane] = k * 10 ** (kits["balance_db"][lane] / 20) / band_rms(stems[lane], lane)
    drums = sum(stems[lane] * mult[lane] for lane in LANES)
    g = 10 ** ((DRUMS_LUFS - loudness_lufs(drums, SR)) / 20)
    for lane in LANES:
        mult[lane] *= g
    for name in ("bass", "upper"):
        mult[name] = 10 ** ((DRUMS_LUFS + kits["levels_lu"][name] - loudness_lufs(stems[name], SR)) / 20)
    peak = float(np.abs(sum(stems[n] * m for n, m in mult.items())).max())
    ceil = 10 ** (PEAK_DB / 20)
    if peak > ceil:
        mult = {n: m * ceil / peak for n, m in mult.items()}
    return mult


def apply(proj: dict, mult: dict[str, float]) -> None:
    """倍率をフェーダーに書く。フェーダーは0dBまでなので、超える分はクリップのgain / sampleGain（FXの前・+12dBまで）へ"""
    for t in proj["tracks"]:
        total = V0 * mult[t["name"].lower()]
        t["volume"] = round(min(total, 1.0), 4)
        extra = total / t["volume"]
        if extra > MAX_GAIN:
            raise SystemExit(f"{t['name']}: +12dBを超える持ち上げが要る（{db(extra):.1f}dB）。素材が小さすぎる")
        if t["type"] == "audio":
            t["clips"][0]["gain"] = round(extra, 4)
        else:
            t["sampleGain"] = round(extra, 4)


def report(stems: dict[str, np.ndarray]) -> dict:
    from kittarget import loudness_lufs
    k = band_rms(stems["kick"], "kick")
    drums_l = loudness_lufs(sum(stems[lane] for lane in LANES), SR)
    return {
        "snare_minus_kick_db": round(db(band_rms(stems["snare"], "snare") / k), 2),
        "hat_minus_kick_db": round(db(band_rms(stems["hat"], "hat") / k), 2),
        "drums_lufs": round(drums_l, 2),
        "bass_minus_drums_lu": round(loudness_lufs(stems["bass"], SR) - drums_l, 2),
        "upper_minus_drums_lu": round(loudness_lufs(stems["upper"], SR) - drums_l, 2),
    }


# --- まとめ方 -------------------------------------------------------------------
# 音符も音色もそのままで、できあがったミックスの帯域の配分・高い音の広がり・山と平均の差をお手本に寄せると、本人の耳で「良い」
# （2026-12-05。ただし「lo-fi感の根本解決ではない」＝根本は上モノのギターの音だった）。それをLaLaのFXでやる:
#   帯域: ベースの125Hzあたりが多ければベースのEQで引き、1kHzあたりが少なければ上モノのEQで足す（お手本の声抜きの配分が目標）
#   広がり: ドラムのサンプルは全部モノで真ん中に固まる。ハット・スネア・上モノを Reverb A に少し送って、高い音を左右に出す
#   まとまり: 山と平均の差が大きい分だけ、MasterのLimiterに突っ込む（上限6dB）
SENDS_A = {"hat": 0.25, "snare": 0.12, "upper": 0.15}
CREST_TARGET_DB = 14.0


def third_octaves(y: np.ndarray, sr: int) -> dict[int, float]:
    """1/3オクターブごとの、全体に対する割合（dB）"""
    from scipy.signal import welch
    f, pw = welch(y, sr, nperseg=16384)
    out = {}
    for c in 1000 * 2 ** (np.arange(-13, 12) / 3):
        sel = (f >= c / 2 ** (1 / 6)) & (f < c * 2 ** (1 / 6))
        if sel.any() and c < sr / 2:
            out[int(round(c))] = float(pw[sel].sum())
    tot = sum(out.values()) + 1e-30
    return {c: 10 * math.log10(v / tot + 1e-30) for c, v in out.items()}


def ref_spectrum(refdir: Path) -> dict[int, float]:
    """お手本の声抜き（6分割の声以外の合計）の帯域の配分"""
    sd = refdir / "stems" / "htdemucs_6s" / "track"
    y = None
    for f in sorted(sd.glob("*.wav")):
        if f.stem == "vocals":
            continue
        x, sr = sf.read(str(f), dtype="float64", always_2d=True)
        x = x.mean(axis=1)
        y = x if y is None else y + x[:len(y)]
    return third_octaves(y, sr)


def eq_gains(mix: np.ndarray, target: dict[int, float]) -> dict[str, float]:
    mine = third_octaves(mix, SR)
    diff = lambda lo, hi: float(np.mean([mine[c] - target[c] for c in mine if lo <= c <= hi and c in target]))
    return {"bass_125": -float(np.clip(diff(95, 165), 0, 6)), "upper_1k": float(np.clip(-diff(780, 1300), 0, 6))}


def crest_db(y: np.ndarray) -> float:
    return 20 * math.log10(float(np.abs(y).max()) / (float(np.sqrt(np.mean(y ** 2))) + 1e-12))


# --- 本体 ---------------------------------------------------------------------

def cmd_make(a) -> None:
    kits = load_kits()
    if a.snare_db is not None:
        kits["balance_db"]["snare"] = a.snare_db
    if a.hat_db is not None:
        kits["balance_db"]["hat"] = a.hat_db
    pal = ul.load_palette()
    by_id = {k["id"]: k for k in kits["kits"]}
    chosen = [by_id[k] for k in a.kit]
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    uppers = []
    for w in a.upper:
        w = Path(w).expanduser()
        side = json.loads(w.with_suffix(".json").read_text())
        uppers.append((w, side))

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # ベースを鳴らす（上モノ×ベースの音色ごと。並べるのは音源を鳴らす段だけ — GOTCHAS.md のBLASとforkの項）
        ul.ensure_aurender()
        jobs = []
        for ui, (_, side) in enumerate(uppers):
            for kit in chosen:
                ul.ensure_state(pal, kit["bass"])
                jobs.append((ui, kit, side, tmp / f"bass-{ui}-{kit['id']}.raw.wav"))

        card = json.loads((Path(a.ref).expanduser() / "card.json").read_text()) if a.ref else None
        target = ref_spectrum(Path(a.ref).expanduser()) if a.ref and a.polish else None
        lines: dict[str, list] = {}

        def play(job):
            _, kit, side, raw = job
            notes = bass_walk(side, card, random.Random(a.seed * 100 + job[0])) if a.bass == "walk" else bass_notes(side)
            lines[raw.name] = notes
            ul.render(pal, kit["bass"], ul.to_seconds(notes, side["bpm"], kit["bass"]), raw, 3.0)

        with ThreadPoolExecutor(ul.PARALLEL) as ex:
            list(ex.map(play, jobs))

        for ui, kit, side, raw in jobs:
            upper_wav = uppers[ui][0]
            y, _ = ul.finish(raw, side["loop_bars"], side["bpm"])
            bass_wav = tmp / f"bass-{ui}-{kit['id']}.wav"
            sf.write(str(bass_wav), y.astype(np.float32), SR, subtype="PCM_24")

            num = upper_wav.stem.split()[3]
            name = f"{num}-{side['instrument']['id']}-{kit['id']}" + ("-walk" if a.bass == "walk" else "") + (f"-{a.tag}" if a.tag else "")
            pdir = out / name
            if pdir.exists():
                raise SystemExit(f"もうある: {pdir}（消すか、別の --out にする）")
            proj = build_project(pdir, side, upper_wav, bass_wav, kit, Path(kits["samples_dir"]), a.bars)
            save(pdir, proj)
            s0 = tmp / f"{name}-stems0"
            cli("render", str(pdir), "--out", str(tmp / f"{name}-0.wav"), "--stems", str(s0))
            st = read_stems(s0)
            mult = solve(st, kits)
            polish = {}
            if a.polish:
                tr = {t["name"].lower(): t for t in proj["tracks"]}
                if target is not None:
                    # 釣り合いを解いた状態の合計から、帯域の過不足を測ってEQに書く。EQで大きさが変わるので、釣り合いは解き直す
                    polish = eq_gains(sum(st[n] * mult[n] for n in mult), target)
                    tr["bass"]["fx"]["eq"]["bands"][1] |= {"freq": 125.0, "gain": round(polish["bass_125"], 2), "q": 1.2}
                    tr["upper"]["fx"]["eq"]["bands"][1] |= {"freq": 1000.0, "gain": round(polish["upper_1k"], 2), "q": 0.8}
                    save(pdir, proj)
                    s0b = tmp / f"{name}-stems0b"
                    cli("render", str(pdir), "--out", str(tmp / f"{name}-0b.wav"), "--stems", str(s0b))
                    st = read_stems(s0b)
                    mult = solve(st, kits)
                for n, v in SENDS_A.items():
                    tr[n]["sends"][0] = v
                pre = sum(st[n] * mult[n] for n in mult)
                polish["limiter_gain"] = round(float(np.clip(crest_db(pre) - CREST_TARGET_DB, 0, 6)), 1)
                proj["master"]["limiter"]["gain"] = polish["limiter_gain"]
            apply(proj, mult)
            save(pdir, proj)
            s1 = tmp / f"{name}-stems1"
            mix = out / f"{name}.wav"
            cli("render", str(pdir), "--out", str(mix), "--stems", str(s1))
            rep = report(read_stems(s1))
            rep["polish"] = polish
            m = json.loads(cli("measure", str(pdir)))["master"]
            rep |= {"mix_lufs": m["lufs"], "true_peak_db": m["truePeakDb"], "limiter_gr_max_db": m["limiterGrDb"]["max"]}
            rec = {"tool": "tools/soundlab/sketch.py", "name": name, "upper": upper_wav.name, "kit": kit["id"],
                   "key": side["key"], "bpm": side["bpm"], "bars": a.bars, "title": side["title"],
                   "chords": [c["name"] for c in side["chords"]], "bass": a.bass, "bass_notes": lines[raw.name], "measured": rep,
                   "volumes": {t["name"]: t["volume"] for t in proj["tracks"]}}
            (out / f"{name}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))
            print(f"{name}: スネア{rep['snare_minus_kick_db']:+.2f} ハット{rep['hat_minus_kick_db']:+.2f}dB（キック比）/ "
                  f"ベース{rep['bass_minus_drums_lu']:+.2f} 上モノ{rep['upper_minus_drums_lu']:+.2f}LU（ドラム比）/ "
                  f"ミックス {rep['mix_lufs']} LUFS・ピーク {rep['true_peak_db']} dBTP・Limiter {rep['limiter_gr_max_db']} dB"
                  + (f" / まとめ方 {polish}" if polish else ""))


def cmd_list(_a) -> None:
    for k in load_kits()["kits"]:
        print(f"{k['id']:<9}{k['label']}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make", help="上モノ×キットのたたき台を作る")
    m.add_argument("--upper", nargs="+", required=True, help="upper_loops.py が作ったループ（隣に .json があるもの）")
    m.add_argument("--kit", nargs="+", required=True, help="キットのid（list で一覧）")
    m.add_argument("--out", required=True, help="置き場（プロジェクトのフォルダとミックスが並ぶ）")
    m.add_argument("--bars", type=int, default=8, help="たたき台の長さ（小節。偶数）")
    m.add_argument("--bass", choices=["walk", "root"], default="walk",
                   help="ベースの弾き方。walk＝休み・短い音・次のルートへ歩く（既定）/ root＝ルートを伸ばす（初版。比べる用）")
    m.add_argument("--ref", help="リファレンスのフォルダ（card.json のベースの位置の分析値を walk に使う）")
    m.add_argument("--seed", type=int, default=1)
    m.add_argument("--snare-db", type=float, help="スネアの大きさ（キック比dB）。既定は kits.json の balance_db（CBSの4曲の中央値）")
    m.add_argument("--hat-db", type=float, help="ハットの大きさ（キック比dB）。例: yes? は -16.2（中央値 -20.1 より4dB大きい）")
    m.add_argument("--no-polish", dest="polish", action="store_false",
                   help="まとめ方（帯域のEQ・Reverbへの送り・Limiter）を掛けない。既定は掛ける（帯域のEQは --ref があるときだけ）")
    m.add_argument("--tag", default="", help="名前の後ろに付ける印（同じ上モノ・キットで条件を変えた版を並べる用）")
    sub.add_parser("list", help="キットの一覧")
    a = ap.parse_args()
    {"make": cmd_make, "list": cmd_list}[a.cmd](a)


if __name__ == "__main__":
    main()
