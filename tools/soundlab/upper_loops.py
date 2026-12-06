#!/usr/bin/env python
"""上モノの候補ループを作って、ループの棚（ライブラリ）に置く。

曲を作る流れ（docs/design/sound-palette.md「曲を作る流れ」）の1段目:
  リファレンス → この道具で候補を5〜7本 → LaLaのLoopsタブで選ぶ → 土台のキットを当てる

- 進行: CBSの6曲から借りた性格（9thのコード・2〜4小節）で書いた型を、リファレンスのキーへ移す
  （進行そのものは写さない）。AIが曲ごとに書いた進行を spec で渡してもよい
- 楽器: 目録（palette.json）から、系統が散るように選ぶ（「楽器が似すぎ」が一番の不満だったため）
- 弾き方: 楽器の系統で決まる（鍵盤は和音・ギターはまばらな2音・伸びる音は伸ばす・叩く系は8分で1音ずつ）
- 鳴らすのはminiのKeyscape / Omnisphere（aurender。画面は開かない）。書き出した音は1周の長さに
  「折り返して」から置く。頭より前に置いた音と最後の音の余韻を、ループの反対側へ足し込むので、
  ループさせたときと同じ音になる（継ぎ目でプツッといわない）

使い方:
  upper_loops.py gen --ref <リファレンスフォルダ> [--count 6] [--seed N] [--spec spec.json] [--dry-run]
  upper_loops.py gen --key C#:major --bpm 82 --name 曲名 ...
  upper_loops.py check <目録のid>...   # 1音鳴らして、書いた高さとのずれを測る（目録の transpose を決める）
  upper_loops.py verify <置き場>       # 置いたループを継ぎ目・構成音・キーの数字で確かめる（聴く代わり）
  upper_loops.py list                 # 目録と進行の型の一覧

置き場: <ライブラリ>/loops/LaLa Upper/<名前>/<キー> <BPM>bpm <名前> <番号> <楽器> <型>.wav
       と、同じ名前の .json（作り方の記録: 進行・楽器・音符・測った値）。置いたあと索引（index.json）を作り直す。

spec（AIが曲ごとに書くとき）: {"candidates": [{"instrument": "rhodes-classic", "template": "down4"},
  {"instrument": "jazz-guitar", "bars": ["Fmaj9", "Em7", "Dm9 G9sus", "Cmaj9"], "title": "…", "long_last": true}]}
  bars は目標のキーのまま書く（移調しない）。1小節に2つ書くと半分ずつ。
  音符まで書くとき: 上に加えて "score": [[拍, [高さ…], 長さか null, 強さ], …]（ループの頭＝拍0。bars はベースが従う進行として要る）
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import plistlib
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "tools" / "library"))
sys.path.insert(0, str(REPO / "tools" / "drumlab"))
import omni_patch  # noqa: E402

PALETTE = HERE / "palette.json"
AURENDER_SRC = HERE / "aurender.swift"
AURENDER_BIN = Path.home() / "Library/Caches/lala-soundlab/aurender"
DEFAULT_LIBRARY = Path.home() / "Music" / "daw" / "library"
PACK = "LaLa Upper"

SR = 48000            # aurender の書き出しSR。LaLaのLoopsタブは取り込み時にプロジェクトのSRへ直す
PREROLL = 1.0         # 秒。頭より前に置く音（ギターの弦ずらし・立ち上がりの補正）のための余白
TARGET_LUFS = -20.0   # 候補どうしを同じ聴感の大きさで聴き比べるため。パックの素材（ピーク正規化）より少し小さめ
PEAK_CEIL_DB = -1.0   # 揃えたあとピークがこれを超えたら下げる（取り込み後にクリップさせない）
PARALLEL = 3          # 同時に鳴らす音源の数（1つ20秒前後の読み込み待ちがあるので並べる）

SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
NOTE_PC = {n: i for i, n in enumerate(SHARP)} | {n: i for i, n in enumerate(FLAT)}
FLAT_MAJOR = {5, 10, 3, 8, 1, 6}   # F B♭ E♭ A♭ D♭ G♭ メジャーはフラットで書く
FLAT_MINOR = {2, 7, 0, 5, 10, 3}   # D G C F B♭ E♭ マイナーも同じ

# 右手の4音（ルートからの半音）。9th系はルートを抜いた形（3・5・7・9）。左手でルートを1つ足す
QUALITIES = {
    "maj9": [4, 7, 11, 2], "maj7": [0, 4, 7, 11], "6/9": [4, 9, 2, 7], "add9": [0, 4, 7, 2], "": [0, 4, 7, 0],
    "m9": [3, 7, 10, 2], "m7": [0, 3, 7, 10], "m11": [3, 10, 2, 5], "m": [0, 3, 7, 0], "m6": [0, 3, 7, 9],
    "7": [0, 4, 7, 10], "9": [4, 7, 10, 2], "13": [4, 10, 2, 9],
    "9sus": [5, 7, 10, 2], "7sus": [0, 5, 7, 10], "m7b5": [0, 3, 6, 10], "dim7": [0, 3, 6, 9],
}
QUALITIES["9sus4"] = QUALITIES["9sus"]
QUALITIES["7sus4"] = QUALITIES["7sus"]

# 進行の型（メジャーはC、マイナーはAで書いておき、キーへ移す）。1小節に2つ書くと半分ずつ。
# long_last: 型の最後の小節を1回だけ長く弾く（4小節の型で、最後が1コードのもの。12/03に耳を通した形）
TEMPLATES = {
    "sway2": dict(title="2コードの往復", mode="major", bars=["Cmaj9", "Fmaj9"]),
    "down4": dict(title="1小節ずつ下がる", mode="major", bars=["Fmaj9", "Em7", "Dm9", "G9sus"], long_last=True),
    "move4": dict(title="半小節ごとに動く", mode="major", bars=["Dm9 G9sus", "Cmaj9 Am9", "Dm9 G9sus", "Cmaj9"], long_last=True),
    "marusa": dict(title="丸サ進行", mode="major", bars=["Fmaj9", "E7", "Am9", "Gm9 C13"]),
    "rise4": dict(title="明るく上がる", mode="major", bars=["Cmaj9", "Em7", "Fmaj9", "G9sus"], long_last=True),
    "msway2": dict(title="マイナーの往復", mode="minor", bars=["Am9", "Dm9"]),
    "mcycle4": dict(title="マイナーで回る", mode="minor", bars=["Am9", "Fmaj9", "Dm9", "Em7"]),
}


# --- コードと音の並び ------------------------------------------------------------

def parse_chord(sym: str) -> tuple[int, str]:
    m = re.fullmatch(r"([A-G])([#b]?)(.*)", sym)
    if not m or m.group(3) not in QUALITIES:
        raise SystemExit(f"読めないコード: {sym}（使える種類: {', '.join(k or '(三和音)' for k in QUALITIES)}）")
    return NOTE_PC[m.group(1) + m.group(2)], m.group(3)


ACCIDENTAL: dict[int, str] = {}   # リファレンスのキーの書き方（C# / Db）に合わせる: {キーの音: "#" か "b"}


def spell(pc: int, key_root: int, key_mode: str) -> str:
    pref = ACCIDENTAL.get(key_root)
    flats = pref == "b" if pref else key_root in (FLAT_MAJOR if key_mode == "major" else FLAT_MINOR)
    return (FLAT if flats else SHARP)[pc % 12]


def key_token(root: int, mode: str) -> str:
    """ファイル名のキー（index.py が読む形）。例: C#maj / Ebmaj / F#min"""
    return spell(root, root, mode) + ("maj" if mode == "major" else "min")


@dataclass
class Span:
    """1つのコードが鳴る区間（拍。ループの頭＝0）"""
    start: float
    length: float
    root: int
    quality: str
    name: str
    long_hit: bool = False
    rh: list[int] = field(default_factory=list)
    lh: int = 0


def build_spans(bars: list[str], loop_bars: int, long_last: bool, shift: int, key_root: int, key_mode: str) -> list[Span]:
    spans = []
    for b in range(loop_bars):
        chords = bars[b % len(bars)].split()
        last_of_cycle = (b % len(bars)) == len(bars) - 1
        for i, sym in enumerate(chords):
            pc, q = parse_chord(sym)
            pc = (pc + shift) % 12
            ln = 4.0 / len(chords)
            spans.append(Span(start=b * 4 + i * ln, length=ln, root=pc, quality=q,
                              name=spell(pc, key_root, key_mode) + q,
                              long_hit=long_last and last_of_cycle and len(chords) == 1))
    return spans


def voice(spans: list[Span]) -> None:
    """右手の4音を、前のコードから動きが少ない形に置く（ループの頭は最後のコードから続くように2周回す）。"""
    lo, hi = 52, 76
    prev = None
    for _ in range(2):
        for sp in spans:
            pcs = [(sp.root + iv) % 12 for iv in QUALITIES[sp.quality]]
            opts = [[p for p in range(lo, hi + 1) if p % 12 == pc] for pc in pcs]
            best, best_score = None, None
            for combo in _product(opts):
                v = sorted(combo)
                if len(set(v)) < 4 or v[-1] - v[0] > 14:
                    continue
                score = (sum(abs(a - b) for a, b in zip(v, prev)) if prev else abs(sum(v) / 4 - 61) * 2)
                score += 3 * sum(1 for a, b in zip(v, v[1:]) if b - a == 1)   # 半音でぶつかる隣り合いは避ける
                score += max(0, v[-1] - 72)                                    # 上に行きすぎない
                if best_score is None or score < best_score:
                    best, best_score = v, score
            if best is None:
                raise SystemExit(f"{sp.name}: 置き方が見つからない")
            sp.rh = best
            lh = sp.root + 48
            while lh >= best[0] - 2:
                lh -= 12
            sp.lh = lh
            prev = best


def _product(opts):
    if not opts:
        yield []
        return
    for x in opts[0]:
        for rest in _product(opts[1:]):
            yield [x] + rest


# --- 弾き方（楽器の系統で決まる） -----------------------------------------------------
# 音符は (高さ, 拍, 長さ〔拍〕, 強さ, ずらし〔秒〕)。ずらしは手で弾いたときの揺れ・和音の弦ずらし

def _n(p, beat, ln, vel, dt_s=0.0):
    return {"pitch": int(p), "beat": round(beat, 4), "len": round(ln, 4),
            "vel": max(1, min(127, int(vel))), "dt": round(dt_s, 4)}


# --- フレーズ（鍵盤とギター）---------------------------------------------------------
# お手本のギター（CBS yes?）は「4小節でひとつのフレーズ」だった: リズムの形が次の小節と似ている度合いは0.27（毎小節ちがう）、
# 4小節ずれると0.80（戻るが毎回少し違う）、鳴り始めの位置の形は32小節で14通り。1小節の決まった形をコードだけ替えて並べた
# 初版（Rhodesは次の小節と0.99・形は1通り）は、本人の耳で「短い決まった形をずっと繰り返している」「メロディが平坦」だった
# （2026-12-05）。そこで: ①4小節とも違うリズムの形を並べる ②一番上の音を4小節かけて動かす（山・下り・波）
# ③8小節のループにして、後半は最後の小節の形と上の音の行き先を変える（前半は開いて終わり、後半は下がって閉じる）

# 1小節のリズムの形: (拍, 長さ〔拍〕, 強さ s/m/w)。ギターは種類（dy=2音 / sg=単音）も持つ
KEY_CELLS = {
    "two": [(0, 2.4, "s"), (2.5, 1.4, "w")],                    # 頭と3拍目の裏（初版の形）
    "three": [(0, 1.4, "s"), (1.5, 0.9, "w"), (3.0, 0.9, "m")],
    "late": [(0.5, 1.4, "m"), (2.0, 1.8, "s")],                 # 頭を空けて裏から入る
    "push": [(0, 0.9, "s"), (1.0, 0.4, "w"), (1.5, 2.3, "m")],
    "hold": [(0, 3.6, "s")],                                    # 伸ばして間を作る
    "pickup": [(0, 1.9, "s"), (2.0, 0.9, "w"), (3.5, 0.45, "w")],  # 最後に次の小節へつなぐ音
}
KEY_SHAPES = [["two", "late", "three", "hold"], ["three", "two", "push", "hold"], ["two", "push", "late", "pickup"],
              ["push", "two", "three", "hold"], ["late", "three", "two", "pickup"]]
GTR_CELLS = {
    "three": [(0, 1.5, "s", "dy"), (1.75, 0.6, "w", "dy"), (2.5, 1.3, "m", "dy")],   # 初版の形
    "answer": [(0.5, 1.0, "m", "sg"), (1.5, 0.5, "w", "sg"), (2.0, 1.8, "s", "dy")],
    "tail": [(0, 2.3, "s", "dy"), (2.75, 0.45, "w", "sg"), (3.25, 0.7, "m", "sg")],
    "walk": [(1.0, 0.9, "m", "sg"), (2.0, 0.45, "w", "sg"), (2.5, 1.4, "s", "dy")],
    "hold": [(0, 3.4, "s", "dy")],
    "pickup": [(0, 1.4, "s", "dy"), (3.5, 0.45, "w", "sg")],
}
GTR_SHAPES = [["three", "answer", "tail", "hold"], ["tail", "walk", "three", "hold"], ["three", "walk", "answer", "pickup"],
              ["answer", "three", "tail", "hold"], ["walk", "tail", "three", "pickup"]]
ACCENT = {"s": 80, "m": 72, "w": 64}
# 一番上の音の動き（4小節を0〜1として、中心からの半音）
CONTOURS = {
    "arch": lambda x: 5 * math.sin(math.pi * x) - 1,     # 上がって下りる
    "descend": lambda x: 4 - 8 * x,                      # 下りていく
    "wave": lambda x: 3.5 * math.sin(2 * math.pi * x),   # 上がって下がって戻る
    "valley": lambda x: 2 - 5 * math.sin(math.pi * x),   # 下りて上がる
}
PHRASE_STYLES = ("block", "guitar", "guitar_sparse")
PHRASE_BARS, PHRASE_LOOP_BARS = 4, 8


def _span_at(spans, beat):
    return next(sp for sp in spans if sp.start <= beat < sp.start + sp.length)


def _phrase_hits(spans, cells, shapes, rng):
    """8小節ぶんの (拍, 長さ, 強さ, 種類, コード) を作る。後半4小節は前半と同じ形で、最後の小節だけ替える。
    コードの変わり目をまたぐ音はそこで切り、どの音も頭に乗っていないコードには短い音を足す（どのコードも1回は鳴る）"""
    seq = list(rng.choice(shapes))
    second = seq[:3] + ["pickup" if seq[3] == "hold" else "hold"]
    hits = []
    for bar, cell in enumerate(seq + second):
        for h in cells[cell]:
            beat = bar * 4 + h[0]
            sp = _span_at(spans, beat)
            hits.append([beat, min(h[1], sp.start + sp.length - beat), h[2], h[3] if len(h) > 3 else "ch", sp])
    for sp in spans:
        if sp.start < PHRASE_LOOP_BARS * 4 and not any(sp.start <= h[0] < sp.start + 0.3 for h in hits):
            nxt = min([h[0] for h in hits if h[0] > sp.start] + [sp.start + sp.length])
            hits.append([sp.start, max(0.4, min(1.5, nxt - sp.start)), "w", "ch" if cells is KEY_CELLS else "dy", sp])
    hits.sort(key=lambda h: h[0])
    return hits, seq, second


def _target(contour, beat, center):
    """その拍での、一番上の音の狙い。後半の最後の小節は3半音下げて、下がって閉じる"""
    x = (beat % (PHRASE_BARS * 4)) / (PHRASE_BARS * 4)
    return center + CONTOURS[contour](x) - (3 if beat >= (PHRASE_LOOP_BARS - 1) * 4 else 0)


def _repeat_first_half(notes: list[dict], rng) -> list[dict]:
    """後半の頭3小節を、前半の同じ小節の音で置き換える（強さだけ少し揺らす）。お手本は同じメロディが4小節ごとに帰ってくる
    （音の高さの形の4小節ずれが0.93）。後半を作り直すと、前の音からのつながりで別の音を選び、帰ってこなかった（0.55〜0.62）"""
    half, last = PHRASE_BARS * 4, (PHRASE_LOOP_BARS - 1) * 4
    first = [n for n in notes if n["beat"] < half]
    again = [{**n, "beat": round(n["beat"] + half, 4), "vel": max(1, min(127, n["vel"] + rng.randint(-3, 3)))}
             for n in first if n["beat"] < half - 4]
    return first + again + [n for n in notes if n["beat"] >= last]


def _voicing_for(sp, target_top, prev):
    """右手の4音。一番上の音が狙いに近く、前の和音から動きが少ない形"""
    pcs = [(sp.root + iv) % 12 for iv in QUALITIES[sp.quality]]
    opts = [[p for p in range(52, 81) if p % 12 == pc] for pc in pcs]
    best, best_score = None, None
    for combo in _product(opts):
        v = sorted(combo)
        if len(set(v)) < 4 or v[-1] - v[0] > 14:
            continue
        score = 3 * abs(v[-1] - target_top) + (0.5 * sum(abs(x - y) for x, y in zip(v, prev)) if prev else 0)
        score += 3 * sum(1 for x, y in zip(v, v[1:]) if y - x == 1)
        if best_score is None or score < best_score:
            best, best_score = v, score
    return best


def style_block(spans, rng, octave=0):
    """鍵盤の和音を、4小節のフレーズで弾く（上のコメント）。下から順に8msずつずらす。左手のルートは弱い音では弾かない"""
    hits, seq, second = _phrase_hits(spans, KEY_CELLS, KEY_SHAPES, rng)
    contour = rng.choice(sorted(CONTOURS))
    out, prev = [], None
    for beat, ln, acc, _, sp in hits:
        rh = _voicing_for(sp, _target(contour, beat, 66), prev)
        prev = rh
        base = ACCENT[acc]
        if acc != "w":
            lh = sp.root + 48
            while lh >= rh[0] - 2:
                lh -= 12
            out.append(_n(lh + 12 * octave, beat, ln, base - 8 + rng.randint(-3, 3)))
        for k, p in enumerate(rh):
            out.append(_n(p + 12 * octave, beat, ln, base + rng.randint(-5, 5) + (3 if k == 3 else 0), 0.008 * (k + 1)))
    style_block.last = {"cells": seq + second, "contour": contour}
    return _repeat_first_half(out, rng)


def style_sustain(spans, rng, octave=0):
    """伸びる音: コードの間ずっと伸ばす"""
    out = []
    for sp in spans:
        ln = sp.length - 0.05
        out.append(_n(sp.lh + 12 * octave, sp.start, ln, 60 + rng.randint(-2, 2)))
        for p in sp.rh:
            out.append(_n(p + 12 * octave, sp.start, ln, 66 + rng.randint(-3, 3)))
    return out


def style_arp(spans, rng, octave=0):
    """叩く系: 8分で1音ずつ。音は1拍半伸ばして、鳴っている音に重ねる"""
    out = []
    for sp in spans:
        seq = [sp.lh + 12, sp.rh[0], sp.rh[1], sp.rh[3], sp.rh[2], sp.rh[1], sp.rh[3], sp.rh[2]]
        for e in range(int(round(sp.length * 2))):
            vel = (82 if e % 4 == 0 else 68) + rng.randint(-5, 5)
            out.append(_n(seq[e % 8] + 12 * octave, sp.start + e * 0.5, 1.5, vel, rng.uniform(-0.004, 0.006)))
    return out


def _roles(q: str) -> tuple[int, int, int, int | None]:
    ivs = set(QUALITIES[q])
    third = 4 if 4 in ivs else 3 if 3 in ivs else 5 if 5 in ivs else 0
    fifth = 7 if 7 in ivs else 6 if 6 in ivs else 7
    seventh = 11 if 11 in ivs else 10 if 10 in ivs else 9 if 9 in ivs else 0
    ninth = 2 if 2 in ivs else None
    return third, fifth, seventh, ninth


def style_guitar(spans, rng, octave=0):
    """まばらなギターを、4小節のフレーズで弾く。2音（3度と7度・5度と9度など）と単音を混ぜ、上の音が狙いの動きをなぞる。
    1小節に3回前後・裏の音は少し後ろへ・2音は12msずらす（12/04に耳を通した弾き方のまま、形だけ4小節に伸ばした）"""
    hits, seq, second = _phrase_hits(spans, GTR_CELLS, GTR_SHAPES, rng)
    contour = rng.choice(sorted(CONTOURS))
    out, prev_low = [], 62
    for beat, ln, acc, kind, sp in hits:
        third, fifth, seventh, ninth = _roles(sp.quality)
        tones = [t for t in (third, fifth, seventh, ninth) if t is not None]
        target = _target(contour, beat, 69)
        d = rng.uniform(-0.006, 0.010) + (0.008 if beat % 1 else 0.0)
        v = ACCENT[acc] - 4 + rng.randint(-5, 5)
        if kind == "sg":
            pcs = {(sp.root + t) % 12 for t in tones}
            p = min((x for x in range(60, 79) if x % 12 in pcs), key=lambda x: (abs(x - target), x))
            out.append(_n(p + 12 * octave, beat, ln, v, d))
            continue
        best, best_score = None, None
        for i1 in tones:
            for i2 in tones:
                gap = (i2 - i1) % 12
                if not 3 <= gap <= 9:
                    continue
                for lo in (x for x in range(55, 70) if x % 12 == (sp.root + i1) % 12):
                    score = 3 * abs(lo + gap - target) + abs(lo - prev_low)
                    if best_score is None or score < best_score:
                        best, best_score = (lo, lo + gap), score
        prev_low = best[0]
        out.append(_n(best[0] + 12 * octave, beat, ln, v, d))
        out.append(_n(best[1] + 12 * octave, beat, ln, v + 3, d + 0.012))
    style_guitar.last = {"cells": seq + second, "contour": contour}
    return _repeat_first_half(out, rng)


# お手本のギター（CBS yes?・9〜16小節の採譜）を数えると、まばらな2音の弾き方（上の style_guitar）とは別物だった:
#   弾く回数 6.1回/小節（自分3.4）/ 1回に鳴らす音は1〜4音が混ざり、3音以上が半分近く（自分は2音まで）/
#   一番上の音が動く幅 14半音・D4〜F5（自分5半音）/ 一番下の音は F#3 あたり（自分 F#4）/ 3音以上は約80msかけて転がす / 位置は16分の裏に散る
# お手本の音符を自分の音色で鳴らすと本人の耳で「お手本に近い」＝差は音色でなく弾いている中身（2026-12-05のはしご）。
# 12/04の「単音か2音が9割」は、転がした和音を40ms以内でまとめて数えたための読み違い。
# フレーズは写さず、この性格を借りる: 低い弦のルートを含む3〜4音の和音を転がす・2音と単音でつなぐ・上の音を広く動かす・次に弾くまで鳴らす
FULL_CELLS = {   # (16分の位置, 種類 ch=転がす和音 / dy=2音 / sg=単音, 強さ)
    "a": [(0, "ch", "s"), (4, "dy", "w"), (7, "sg", "m"), (8, "ch", "s"), (11, "sg", "w"), (14, "ch", "m")],
    "b": [(1, "ch", "s"), (4, "sg", "w"), (8, "ch", "m"), (11, "dy", "m"), (14, "sg", "m"), (15, "sg", "w")],
    "c": [(0, "ch", "s"), (3, "sg", "w"), (6, "dy", "m"), (8, "sg", "m"), (10, "ch", "s"), (14, "dy", "m")],
    "d": [(0, "ch", "s"), (4, "ch", "m"), (8, "sg", "m"), (10, "sg", "w"), (12, "dy", "m")],
    "hold": [(0, "ch", "s"), (6, "sg", "w"), (8, "ch", "m")],
    "pickup": [(0, "ch", "s"), (4, "dy", "m"), (8, "ch", "m"), (12, "sg", "m"), (14, "sg", "w"), (15, "sg", "m")],
}
FULL_SHAPES = [["a", "b", "c", "hold"], ["b", "a", "d", "hold"], ["a", "c", "b", "pickup"], ["c", "a", "d", "hold"], ["b", "d", "a", "pickup"]]
FULL_CONTOUR_SCALE = 1.7      # 上の音の動きを、まばらな版の1.7倍に広げる（狙い: 12半音以上）
ROLL_S = 0.026                # 和音は低い弦から1本26msずつ（4音で約80ms＝お手本の中央値）


def style_guitar_full(spans, rng, octave=0):
    """低い弦を含む和音を転がし、2音と単音でつなぐギター（上のコメント）。どの音も次に弾くまで鳴らす"""
    cells = {k: [(pos / 4.0, 4.0, acc, kind) for pos, kind, acc in v] for k, v in FULL_CELLS.items()}
    hits, seq, second = _phrase_hits(spans, cells, FULL_SHAPES, rng)
    contour = rng.choice(sorted(CONTOURS))
    beats = sorted({h[0] for h in hits}) + [PHRASE_LOOP_BARS * 4.0]
    out, prev, prev_low = [], None, 62
    for beat, ln, acc, kind, sp in hits:
        nxt = min(b for b in beats if b > beat)
        ln = max(0.2, min(ln, nxt - beat, 2.0) - 0.03)                 # 次に弾くまで（コードの変わり目・2拍を上限）
        x = (beat % (PHRASE_BARS * 4)) / (PHRASE_BARS * 4)
        target = 70 + FULL_CONTOUR_SCALE * CONTOURS[contour](x) - (3 if beat >= (PHRASE_LOOP_BARS - 1) * 4 else 0)
        target = max(62, min(78, target))
        d = rng.uniform(-0.006, 0.010) + (0.008 if (beat * 4) % 2 else 0.0)
        v = ACCENT[acc] - 4 + rng.randint(-5, 5)
        third, fifth, seventh, ninth = _roles(sp.quality)
        tones = [t for t in (third, fifth, seventh, ninth) if t is not None]
        if kind == "ch":
            rh = _voicing_for(sp, target, prev)
            prev = rh
            low = sp.root + 48
            while low >= rh[1] - 2:
                low -= 12
            for j, pch in enumerate([low] + rh[1:]):                    # 低い弦のルート＋上の3音
                out.append(_n(pch + 12 * octave, beat, ln, v + (3 if j == 3 else 0) - (4 if j == 0 else 0), d + ROLL_S * j))
        elif kind == "sg":
            pcs = {(sp.root + t) % 12 for t in tones}
            pch = min((q for q in range(60, 80) if q % 12 in pcs), key=lambda q: (abs(q - target), q))
            out.append(_n(pch + 12 * octave, beat, ln, v, d))
        else:
            best, best_score = None, None
            for i1 in tones:
                for i2 in tones:
                    gap = (i2 - i1) % 12
                    if not 3 <= gap <= 9:
                        continue
                    for lo in (q for q in range(55, 72) if q % 12 == (sp.root + i1) % 12):
                        score = 3 * abs(lo + gap - target) + abs(lo - prev_low)
                        if best_score is None or score < best_score:
                            best, best_score = (lo, lo + gap), score
            prev_low = best[0]
            out.append(_n(best[0] + 12 * octave, beat, ln, v, d))
            out.append(_n(best[1] + 12 * octave, beat, ln, v + 3, d + 0.012))
    style_guitar_full.last = {"cells": seq + second, "contour": contour}
    return _repeat_first_half(out, rng)


def score_notes(events: list, loop_bars: int, style: str, rng) -> list[dict]:
    """AIが1曲ぶん書いた譜面をそのまま鳴らす。events は [拍, [高さ…], 長さ〔拍〕か null, 強さ]。
    長さが null なら次の音の頭まで伸ばす（上限4拍）。3音以上は下から転がす（ギターは1本26ms・鍵盤は8ms）。強さと位置を少し揺らす。
    規則で数字（弾く回数・和音の厚み・上の音の幅）をお手本に合わせた版は、本人の耳で「良くも悪くもなっていない」だった（2026-12-05）。
    メロディの魅力は数字からは作れなかったので、曲ごとにモチーフから書く口を用意した"""
    ev = sorted(events, key=lambda x: x[0])
    starts = sorted({x[0] for x in ev}) + [loop_bars * 4.0]
    roll = ROLL_S if style.startswith("guitar") else 0.008
    out = []
    for beat, pitches, ln, vel in ev:
        if ln is None:
            ln = min(4.0, min(b for b in starts if b > beat) - beat) - 0.03
        d = rng.uniform(-0.005, 0.008)
        for j, pch in enumerate(sorted(pitches)):
            top = j == len(pitches) - 1
            out.append(_n(pch, beat, ln, vel + rng.randint(-3, 3) + (3 if top and len(pitches) > 1 else 0),
                          d + (roll * j if len(pitches) >= 3 else 0.012 * j)))
    return out


STYLES = {"block": style_block, "sustain": style_sustain, "arp": style_arp,
          "guitar": style_guitar_full, "guitar_sparse": style_guitar}


# --- 目録と音源 -----------------------------------------------------------------

def load_palette() -> dict:
    return json.loads(PALETTE.read_text())


def entry_by_id(pal: dict, iid: str) -> dict:
    for e in pal["upper"]:
        if e["id"] == iid:
            return e
    raise SystemExit(f"目録に無い楽器: {iid}（list で一覧）")


def ensure_aurender() -> Path:
    if not AURENDER_BIN.exists() or AURENDER_BIN.stat().st_mtime < AURENDER_SRC.stat().st_mtime:
        AURENDER_BIN.parent.mkdir(parents=True, exist_ok=True)
        print("aurender をビルドしています…", file=sys.stderr)
        subprocess.run(["swiftc", "-O", str(AURENDER_SRC), "-o", str(AURENDER_BIN)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return AURENDER_BIN


def ensure_state(pal: dict, e: dict) -> Path:
    """目録の楽器の状態（.aupreset）。無いか、パッチが替わっていたら作り直す"""
    d = Path(pal["presets_dir"]) / "palette"
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"{e['id']}.aupreset"
    if out.exists():
        with open(out, "rb") as f:
            if plistlib.load(f).get("name") == e["patch"]:
                return out
    plug = pal["plugins"][e["plugin"]]
    omni_patch.make_state(e["plugin"], e["lib"], e["patch"], Path(pal["presets_dir"]) / plug["base"], out)
    return out


def render(pal: dict, e: dict, notes_s: list[dict], out_wav: Path, tail: float) -> None:
    plug = pal["plugins"][e["plugin"]]
    state = ensure_state(pal, e)
    nj = out_wav.with_suffix(".notes.json")
    nj.write_text(json.dumps(notes_s))
    cmd = [str(ensure_aurender()), "render", *plug["au"], str(nj), str(out_wav), "--load", str(state),
           "--wait", str(plug["wait"]), "--float", "1", "--tail", str(tail)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out_wav.exists():
        raise SystemExit(f"{e['id']}: 書き出しに失敗（{r.returncode}）\n{r.stderr[-800:]}")


def to_seconds(notes: list[dict], bpm: float, e: dict) -> list[dict]:
    beat_s = 60.0 / bpm
    attack = e.get("attack_ms", 0) / 1000.0
    return [{"pitch": n["pitch"] + e.get("transpose", 0), "start": round(PREROLL + n["beat"] * beat_s + n["dt"] - attack, 5),
             "length": round(max(0.05, n["len"] * beat_s), 5), "velocity": n["vel"]} for n in notes]


def fold(x: np.ndarray, length: int, pre: int) -> np.ndarray:
    """1周（length サンプル）に折り返す。頭より前（pre）は最後へ、1周より後ろ（余韻）は頭へ足し込む"""
    out = np.zeros((length, x.shape[1]), dtype=np.float64)
    body = x[pre:]
    for k in range(0, len(body), length):
        seg = body[k:k + length]
        out[:len(seg)] += seg
    head = x[:pre]
    if len(head):
        out[length - len(head):] += head[-length:]
    return out


def finish(raw: Path, loop_bars: int, bpm: float) -> tuple[np.ndarray, dict]:
    from kittarget import loudness_lufs
    x, sr = sf.read(str(raw), dtype="float64", always_2d=True)
    assert sr == SR, sr
    length = int(round(loop_bars * 4 * 60.0 / bpm * SR))
    y = fold(x, length, int(round(PREROLL * SR)))
    mono = y.mean(axis=1)
    raw_peak = float(np.abs(y).max())
    if raw_peak < 1e-6:
        raise SystemExit(f"{raw.name}: 無音（音色の状態が読めていない）")
    lufs = loudness_lufs(mono, SR)
    y *= 10 ** ((TARGET_LUFS - lufs) / 20)
    ceil = 10 ** (PEAK_CEIL_DB / 20)
    peak = float(np.abs(y).max())
    if peak > ceil:
        y *= ceil / peak
    return y, {"lufs": round(loudness_lufs(y.mean(axis=1), SR), 2),
               "peak_dbfs": round(20 * math.log10(float(np.abs(y).max())), 2),
               "length_samples": length}


def measure(y: np.ndarray, bpm: float) -> dict:
    import librosa
    from index import compute_features, estimate_bars
    m = librosa.resample(y.mean(axis=1).astype(np.float32), orig_sr=SR, target_sr=22050)
    f = compute_features(m, 22050)["features"]
    return {"features": f, "loop_bars_estimate": estimate_bars(m, 22050, bpm)}


# --- 候補の組み立て ---------------------------------------------------------------

def ref_meta(refdir: Path) -> tuple[int, str, float]:
    card = json.loads((refdir / "card.json").read_text())
    g = card.get("global", {})
    key = g.get("key")
    if not key or not g.get("bpm"):
        raise SystemExit(f"card.json にキーかBPMが無い: {refdir}（--key と --bpm で渡す）")
    if len(key["root"]) > 1:
        ACCIDENTAL[NOTE_PC[key["root"]]] = key["root"][1]
    return NOTE_PC[key["root"]], key["mode"], float(g["bpm"])


def auto_plan(pal: dict, key_mode: str, count: int, rng: random.Random) -> list[dict]:
    """楽器は系統を順に回して1つずつ取る（同じ系統を続けない）。耳を通ったものを系統の中で先に出す。
    進行の型は、マイナーのキーならマイナーの型を先に、残りはメジャーの型（平行調で鳴らす）"""
    fams: dict[str, list[dict]] = {}
    for e in pal["upper"]:
        if (e.get("ear") or "").startswith("外れ"):
            continue
        fams.setdefault(e["family"], []).append(e)
    for es in fams.values():
        rng.shuffle(es)
        es.sort(key=lambda e: 0 if e.get("ear") else 1)
    order = list(fams)
    rng.shuffle(order)
    picks = []
    while len(picks) < count and any(fams.values()):
        for f in order:
            if fams[f] and len(picks) < count:
                picks.append(fams[f].pop(0))
    majors = [k for k, t in TEMPLATES.items() if t["mode"] == "major"]
    minors = [k for k, t in TEMPLATES.items() if t["mode"] == "minor"]
    rng.shuffle(majors)
    rng.shuffle(minors)
    temps = (minors + majors) if key_mode == "minor" else majors
    # 型は順に回し、一周したら、同じ系統でまだ使っていない型を先に選ぶ（同じ系統×同じ進行を並べない）
    used: dict[str, set[str]] = {}
    count_by: dict[str, int] = {t: 0 for t in temps}
    plan = []
    for i, e in enumerate(picks):
        fam = used.setdefault(e["family"], set())
        t = min(temps, key=lambda t: (t in fam, count_by[t], (temps.index(t) - i) % len(temps)))
        fam.add(t)
        count_by[t] += 1
        plan.append({"instrument": e["id"], "template": t})
    return plan


def realize(c: dict, key_root: int, key_mode: str, phrase: bool = False) -> dict:
    """候補1つ分の、実際のキー・小節・コードの並びを決める"""
    if "template" in c:
        t = TEMPLATES[c["template"]]
        # マイナーのキーにメジャーの型を当てるときは、平行調（短3度上のメジャー）で鳴らす
        if t["mode"] == "major":
            root, mode = (key_root if key_mode == "major" else (key_root + 3) % 12), "major"
            shift = root
        else:
            root, mode = (key_root if key_mode == "minor" else (key_root + 9) % 12), "minor"
            shift = (root - 9) % 12
        bars, long_last, title, tid = t["bars"], t.get("long_last", False), t["title"], c["template"]
    else:
        root, mode, shift = key_root, key_mode, 0
        bars, long_last, title, tid = c["bars"], c.get("long_last", False), c.get("title", "AIが書いた進行"), c.get("id", "spec")
    loop_bars = len(bars) * math.ceil(4 / len(bars))   # 4小節以上の、型の長さの倍数（2小節の型は2周で4小節）
    if phrase and PHRASE_LOOP_BARS % len(bars) == 0:
        loop_bars = PHRASE_LOOP_BARS                   # フレーズの弾き方は8小節（後半で形を変えるため）
    spans = build_spans(bars, loop_bars, long_last, shift, root, mode)
    voice(spans)
    return {"key_root": root, "key_mode": mode, "template": tid, "title": title, "loop_bars": loop_bars, "spans": spans}


def next_number(outdir: Path) -> int:
    nums = [int(m.group(1)) for p in outdir.glob("*.wav") if (m := re.search(r" (\d{2,3}) ", p.stem))]
    return max(nums, default=0) + 1


def cmd_gen(a) -> None:
    pal = load_palette()
    if a.ref:
        refdir = Path(a.ref).expanduser()
        key_root, key_mode, bpm_f = ref_meta(refdir)
        name = a.name or refdir.name
    else:
        if not (a.key and a.bpm and a.name):
            raise SystemExit("--ref か、--key・--bpm・--name の3つを渡す")
        r, m = a.key.split(":")
        key_root, key_mode, bpm_f, name = NOTE_PC[r], m, float(a.bpm), a.name
    if a.key:
        r, m = a.key.split(":")
        key_root, key_mode = NOTE_PC[r], m
        if len(r) > 1:
            ACCIDENTAL[key_root] = r[1]
    if a.bpm:
        bpm_f = float(a.bpm)
    bpm = round(bpm_f)   # ファイル名のBPMは整数でしか読まれないので、整数のテンポで鳴らす
    seed = a.seed if a.seed is not None else random.randrange(1, 10**6)
    rng = random.Random(seed)

    plan = json.loads(Path(a.spec).read_text())["candidates"] if a.spec else auto_plan(pal, key_mode, a.count, rng)
    library = Path(a.library).expanduser()
    outdir = library / "loops" / PACK / name
    first = next_number(outdir) if outdir.exists() else 1

    jobs = []
    for i, c in enumerate(plan):
        e = entry_by_id(pal, c["instrument"])
        style = c.get("style", e["style"])
        r = realize(c, key_root, key_mode, phrase=style in PHRASE_STYLES)
        if "score" in c:
            notes = score_notes(c["score"], r["loop_bars"], style, random.Random(seed * 100 + i))
            r["phrase"], style = {"score": True}, "score"
        else:
            notes = STYLES[style](r["spans"], random.Random(seed * 100 + i), e.get("octave", 0))
            r["phrase"] = getattr(STYLES[style], "last", None) if style in PHRASE_STYLES else None
        num = first + i
        stem = f"{key_token(r['key_root'], r['key_mode'])} {bpm}bpm {name} {num:02d} {e['id']} {r['template']}"
        jobs.append((stem, e, r, style, notes))
        chords = " | ".join(" ".join(s.name for s in r["spans"] if int(s.start // 4) == b) for b in range(r["loop_bars"]))
        print(f"{num:02d}  {e['family']}・{e['id']}（{style}）  {r['title']}  {r['loop_bars']}小節: {chords}")
    print(f"seed={seed}  BPM {bpm}（リファレンス {bpm_f:g}）  置き場: {outdir}")
    if a.dry_run:
        return

    outdir.mkdir(parents=True, exist_ok=True)
    ensure_aurender()
    for _, e, *_ in jobs:
        ensure_state(pal, e)   # 並べて鳴らす前に、状態のファイルを1つずつ作っておく

    with tempfile.TemporaryDirectory() as tmp:
        # 並べるのは音源を鳴らす段だけ（スレッドはプロセスを起こして待つだけにする）。
        # 数値計算のスレッドと同時にプロセスを起こすと、OpenBLASの fork 前の後片付けが計算の終わりを待ったまま
        # 止まる（2026-12-05に実際に10分止まった）。測る・書く段は、全部鳴らし終えてから1本ずつ
        def play(job):
            stem, e, r, style, notes = job
            render(pal, e, to_seconds(notes, bpm, e), Path(tmp) / f"{stem}.raw.wav", float(e.get("tail", 3)))

        with ThreadPoolExecutor(PARALLEL) as ex:
            list(ex.map(play, jobs))

        def one(job):
            stem, e, r, style, notes = job
            raw = Path(tmp) / f"{stem}.raw.wav"
            y, levels = finish(raw, r["loop_bars"], bpm)
            wav = outdir / f"{stem}.wav"
            sf.write(str(wav), y.astype(np.float32), SR, subtype="PCM_24")
            m = measure(y, bpm)
            side = {
                "tool": "tools/soundlab/upper_loops.py", "created": dt.datetime.now().isoformat(timespec="seconds"),
                "reference": name, "seed": seed, "key": key_token(r["key_root"], r["key_mode"]), "bpm": bpm,
                "loop_bars": r["loop_bars"], "template": r["template"], "title": r["title"],
                "chords": [{"beat": s.start, "beats": s.length, "name": s.name, "root_pc": s.root} for s in r["spans"]],
                "instrument": {k: e[k] for k in ("id", "family", "plugin", "lib", "patch")}, "style": style,
                "phrase": r["phrase"], "levels": levels, **m, "notes": notes,
            }
            wav.with_suffix(".json").write_text(json.dumps(side, ensure_ascii=False, indent=1))
            return stem, r["loop_bars"], levels, m

        for stem, bars, levels, m in map(one, jobs):
            # 索引が読む小節数が書いた小節数と違うと、Loopsタブで採用したときの切り方とベースの追従がずれる
            warn = "" if m["loop_bars_estimate"] == bars else f"  ← 索引の小節の推定が {bars} と違う"
            print(f"wrote {stem}.wav  {levels['lufs']} LUFS / peak {levels['peak_dbfs']} dBFS / "
                  f"明るさ {m['features']['spectral_centroid_hz_median']:.0f}Hz / 小節の推定 {m['loop_bars_estimate']}{warn}")

    if not a.no_index:
        from index import build_index, write_atomic
        index, summary = build_index(library)
        write_atomic(library / "index.json", index)
        print(f"index.json: {len(index['entries'])}件（新規 {summary['new']} / 再利用 {summary['reused']}"
              f" / 読めず除外 {summary['skipped']} / 消滅 {summary['removed']}）")


def cmd_check(a) -> None:
    """1音（書いた高さ60＝真ん中のド）を鳴らして、実際に鳴った高さとのずれを半音で出す"""
    import librosa
    pal = load_palette()
    for iid in a.ids:
        e = entry_by_id(pal, iid)
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "c.wav"
            render(pal, e, [{"pitch": 60 + e.get("transpose", 0), "start": 0.3, "length": 1.6, "velocity": 90}], raw, 1.0)
            x, sr = sf.read(str(raw), dtype="float32", always_2d=True)
        y = x.mean(axis=1)[int(0.4 * sr):int(1.8 * sr)]
        f0, voiced, _ = librosa.pyin(y, fmin=40, fmax=2000, sr=sr, frame_length=4096)
        f0 = f0[voiced] if voiced.any() else f0[~np.isnan(f0)]
        if len(f0) == 0:
            print(f"{iid}: 高さを測れなかった（無音か、高さの無い音）")
            continue
        hz = float(np.median(f0))
        off = 12 * math.log2(hz / librosa.midi_to_hz(60))
        print(f"{iid}: {hz:.1f}Hz  書いた高さとのずれ {off:+.2f}半音（transpose {e.get('transpose', 0)} を当てた後）")


def cmd_verify(a) -> None:
    """置いたループを、聴く代わりに3つの数字で確かめる（AIは音を聴けないので）。
    継ぎ目: 最後のサンプル→最初のサンプルの飛び。曲中の隣り合うサンプルの差の99.9%点より十分小さければ、
            ループさせてもプツッといわない
    構成音: コードの区間ごとに、クロマ（12音の強さ）のうち書いたコードの音が占める割合。鍵盤の音源で0.4〜0.8が
            「読み取れている」の目安（labs 2026-12-04）。低いと、移調や置き方を間違えて別の音が鳴っている
    キー:   音から推定したキー（進行によっては平行調や近い調に寄る。進行の型が III7 を通る丸サ進行など）"""
    import librosa
    sys.path.insert(0, str(REPO / "tools" / "reference"))
    from basics import estimate_key
    for w in sorted(Path(a.folder).expanduser().glob("*.wav")):
        side_p = w.with_suffix(".json")
        if not side_p.exists():
            continue
        side = json.loads(side_p.read_text())
        y, sr = sf.read(str(w), always_2d=True)
        m = y.mean(axis=1)
        seam, p999 = abs(m[0] - m[-1]), float(np.percentile(np.abs(np.diff(m)), 99.9))
        beat = 60.0 / side["bpm"]
        chroma = librosa.feature.chroma_cqt(y=m.astype(np.float32), sr=sr, hop_length=1024)
        t = librosa.frames_to_time(np.arange(chroma.shape[1]), sr=sr, hop_length=1024)
        fr = []
        for c in side["chords"]:
            sel = (t >= c["beat"] * beat + 0.05) & (t < (c["beat"] + c["beats"]) * beat - 0.05)
            v = chroma[:, sel].sum(axis=1)
            _, q = parse_chord(c["name"])
            pcs = {(c["root_pc"] + iv) % 12 for iv in QUALITIES[q]} | {c["root_pc"]}
            fr.append(float(v[list(pcs)].sum() / max(v.sum(), 1e-9)))
        yh = librosa.effects.harmonic(librosa.resample(m.astype(np.float32), orig_sr=sr, target_sr=22050))
        key = estimate_key(yh, 22050)[0]["key"]
        # 継ぎ目の線は「曲中のふつうの差（99.9%点）を超えない」。1/4以下にしていたら、高い成分の多い音（ストラト等）で
        # 継ぎ目が曲中の差の半分でも引っかかった（折り返しで作っているので、連続は作りで保証されている）
        flag = "" if seam <= p999 and min(fr) >= 0.5 else "  ← 要確認"
        print(f"{w.stem:<50} 継ぎ目 {seam:.4f}（曲中 {p999:.4f}） 構成音 最小{min(fr):.2f}・中央{np.median(fr):.2f}  "
              f"キー推定 {key}{flag}")


def cmd_list(_a) -> None:
    pal = load_palette()
    for e in pal["upper"]:
        print(f"{e['id']:<22}{e['family']:<6}{e['style']:<8}{e['patch']:<36}{e.get('ear') or '（耳は未確認）'}")
    print()
    for k, t in TEMPLATES.items():
        print(f"{k:<9}{t['mode']:<6}{t['title']:<12}{' | '.join(t['bars'])}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen", help="候補を作って棚に置く")
    g.add_argument("--ref", help="分析済みのリファレンスフォルダ（card.json のキーとBPMを使う）")
    g.add_argument("--key", help="キーを上書き（例 C#:major / F#:minor）")
    g.add_argument("--bpm", type=float, help="BPMを上書き")
    g.add_argument("--name", help="置き場のフォルダ名（既定はリファレンスのフォルダ名）")
    g.add_argument("--count", type=int, default=6)
    g.add_argument("--seed", type=int)
    g.add_argument("--spec", help="候補を自分で決めるときのJSON（docstring参照）")
    g.add_argument("--library", default=str(DEFAULT_LIBRARY))
    g.add_argument("--dry-run", action="store_true", help="組み合わせとコードだけ出して、鳴らさない")
    g.add_argument("--no-index", action="store_true", help="置いたあと索引を作り直さない")
    c = sub.add_parser("check", help="1音鳴らして、書いた高さとのずれを測る")
    c.add_argument("ids", nargs="+")
    v = sub.add_parser("verify", help="置いたループを、継ぎ目・構成音・キーの数字で確かめる")
    v.add_argument("folder", help="例 ~/Music/daw/library/loops/'LaLa Upper'/<名前>")
    sub.add_parser("list", help="目録と進行の型の一覧")
    a = ap.parse_args()
    {"gen": cmd_gen, "check": cmd_check, "verify": cmd_verify, "list": cmd_list}[a.cmd](a)


if __name__ == "__main__":
    main()
