# tools/soundlab — 音源を外で鳴らして持ち込む実験の道具

設計は [docs/design/sound-palette.md](../../docs/design/sound-palette.md)、経緯と実測は
[docs/labs/reference-beat.md](../../docs/labs/reference-beat.md) の 2026-12-03。
実験で動いた形をそのまま置いたものが多い（引数の検査・テストは無い）。道具として使うのは `upper_loops.py`
（`mise run upper`）で、ほかはその部品か実験の記録。

LaLaはプラグインを読まない。プラグイン音源（Keyscape等のAudioUnit）は、ここの小さなプログラムで
LaLaの外で鳴らしてWAVにし、オーディオのクリップとしてプロジェクトに置く。

## 中身

| ファイル | 役割 |
|---|---|
| `upper_loops.py` | **上モノの候補ループを作ってループの棚に置く**（`mise run upper -- gen --ref <リファレンス>`）。進行の型をリファレンスのキーへ移し、目録から系統が散るように楽器を選び、楽器の系統ごとの弾き方で鳴らす。`check`（1音の高さのずれを測る）・`verify`（置いたループを継ぎ目・構成音・キーで確かめる）・`list` |
| `sketch.py` | **ビートのたたき台を組む**（`mise run sketch -- make --upper <棚のループ>... --kit boogie tape606 --out <置き場>`）。上モノ＋キットの単発（サンプル音源のトラック）＋Omnisphereで鳴らしたベースをLaLaのプロジェクトにし、`daw_cli`で書き出して測り、釣り合いを解いてから書き出し直す。置き場にプロジェクトのフォルダ・ミックスのWAV・測った値の`.json`が並ぶ |
| `ladder.py` / `ladder_lines.py` / `ladder_back.py` / `ladder_ref.py` | お手本との差がどのパートにあるかを耳で分ける「はしご」（実験の形のまま・パスは決め打ち）。`ladder`＝お手本に自分のパートを1つ入れる / `ladder_lines`＝お手本の音符を自分の音色で鳴らす / `ladder_back`＝全部自分の音色（音符はお手本）から1パートずつお手本の音に戻す / `ladder_ref`＝その一般形（リファレンス・小節・上モノのステム・楽器を引数で） |
| `mixlab.py` | できあがったミックスに後から、帯域の配分・高い音の広がり・山を抑える処理を1つずつ掛ける実験（まとめ方のどれが効くかを分ける用） |
| `phrase_len.py` | 上モノの「形の長さ」を測る（小節ごとのリズムの形が、n小節ずれでどれだけ似ているか）。1小節ずれが高い＝1小節の形の繰り返し（平坦に聞こえる）。`refs`でminiのリファレンス、`packs`で棚のパック全部 |
| `kits.json` | 土台のキット（単発3つ＋ベースの音色）と、釣り合いの目標値（キック比のスネア・ハット、ドラム比のベース・上モノ） |
| `palette.json` | 上モノの棚の目録（楽器・パッチ・弾き方・移調・本人の耳の評価）。音色の状態は `/Volumes/ExternalSSD/Spectrasonics/presets/palette/` に作られる |
| `aurender.swift` | AudioUnit音源を**画面を開かずに**鳴らしてWAV（48kHz・24bit・ステレオ。`--float 1`で32bit浮動小数点）へ書き出す |
| `aushow.swift` | AudioUnit音源の**画面をウィンドウに出す**だけのホスト。認証と、音色を選んで状態を保存するのに使う |
| `omni_patch.py` | Omnisphere・Keyscapeのパッチを**画面を開かずに**探し（名前・説明文・属性）、保存した状態に差し込んで .aupreset にする（`--plugin keyscape`）。書いた音より1〜2オクターブ下で鳴るパッチが多いので、測って移調してから使う |
| `realstrat_notes.py` | MusicLab RealStratの演奏の型（パターンのMIDI）と和音を、`aurender`用のnotes.jsonにする |
| `guitar_strum.py` | ギターのストロークを打ち込みで作る。自分で書いた型（拍・下ろす/上げる/止める・強さ）を、Omnisphere向け（弦ごとの音に展開）とRealStrat向け（和音＋Stroke Map）の両方に出す |
| `guitar_sparse.py` | まばらで柔らかいギターの弾き方（2音ずつ・単音・和音を1回置いて返す）をnotes.jsonにする。CBSの2曲の性格を借りたもの |
| `guitar_density.py` | ギターの音が1小節に何回弾いているか・アタックがどれだけ目立つか・明るさを測る（曲から切り出したステムにも使う） |
| `guitar_check.py` | 書き出したギターが、型どおりの位置で鳴っているか・和音の構成音が合っているかを測る（AIは音を聴けないので、その代わり） |
| `upper_progressions.py` | 上モノの進行5型（9thのコード・2〜8小節）をLaLaのプロジェクトとMIDIで書き出す |
| `upper_instruments.py` | 同じ進行を、楽器ごとの弾き方（和音・分散・刻み・伸ばし）で書き出す |

## 上モノの候補を作る（upper_loops.py）

miniで動かす（音源はminiにしか無い）。置き場は `~/Music/daw/library/loops/LaLa Upper/<名前>/`（iCloud Driveなので手元のMacへ届く）。
置いたあと索引（index.json）を作り直すので、手元のLaLaのLoopsタブにそのまま出る。

```sh
mise run upper -- gen --ref ~/Music/daw/references/<リファレンス> --dry-run   # 組み合わせとコードだけ見る
mise run upper -- gen --ref ~/Music/daw/references/<リファレンス>             # 6本作って棚に置く（1分ほど）
mise run upper -- gen --key C#:major --bpm 82 --name 曲名 --spec spec.json    # AIが曲ごとに書いた進行で作る
mise run upper -- verify ~/Music/daw/library/loops/"LaLa Upper"/<名前>        # 聴く代わりに数字で確かめる
mise run upper -- check <目録のid>                                            # 新しい楽器の高さのずれを測る
```

- 楽器を目録に足すときは、`omni_patch.py search` でパッチ名を探し、`palette.json` に1行足して `check` で高さを測る
  （ずれていたら `transpose` に書く）
- ファイル名はキーとBPMを先頭に置く（`C#maj 82bpm …`）。index.py がファイル名から読むため。BPMは整数でしか読まれないので、
  リファレンスのBPMを丸めたテンポで鳴らす
- 隣の `.json` は作り方の記録（進行・楽器・音符・測った値）。`looproots.py` はこれを見つけると、音から読まずに記録の進行を返す
  （ルートを弾かないギターや分散和音は、音から読むとトニックに退化するため）

## たたき台を組む（sketch.py）

```sh
U=~/Music/daw/library/loops/"LaLa Upper"/<名前>
mise run sketch -- make --upper "$U/<ループ1>.wav" "$U/<ループ2>.wav" --kit boogie tape606 --out ~/Music/daw/sketches/<名前>
```

- 上モノ1本×キット1つにつき、ベースを鳴らす20秒＋書き出し3回（解く前・解いた後・測定）。4本で2分弱
- 出力の1行で、釣り合いが目標どおりか（スネア-2.05・ハット-20.10dB、ベース±0・上モノ-4LU）と、Limiterが掛かっていないか（0.0 dB）を見る
- **ミックスのピークは-4dBFSに収める**（ドラム全体-22 LUFSのままだとLimiterが2.7〜5.7dB掛かり、キックの頭が潰れた）。
  そのぶん全体は-21〜-23 LUFSと小さい。聴き比べのページでは、お手本を同じ大きさに下げて並べる
- **ベースのトラックに30Hzのハイパス**。Tom-Tom Bassは書いた高さの2オクターブ下（13〜19Hz）に基音と同じくらい強い成分がある。
  ベースの高さを測るときは、いちばん強い山でなく「書いた高さに山があるか・その下に何も無いか」で見る
  （Warm Simple Bassは2倍音が基音より強い音があり、いちばん強い山だけ見るとオクターブを読み違える）
- お手本の切り出しは `track.wav`（分析に使った版）から。`source.wav` は長さが違い、basics.json の小節の時刻が合わない

### たたき台の中身（2026-12-05のはしごで決まったもの）

- **ベースは動く弾き方が既定**（`--bass walk`。頭は休む・短く切る・コードの手前で音階を下りて着地する。`--bass root`で初版のルートを伸ばす形）。
  位置は `--ref` のカードの分析値を使う
- **まとめ方が既定で掛かる**（`--no-polish`で外す）: ベースの125Hzと上モノの1kHzのEQ（`--ref` があるときだけ。お手本の声抜きの帯域が目標）・
  ハット / スネア / 上モノを Reverb A へ送る・山と平均の差が14dBを超える分だけ Master の Limiter に突っ込む。出力の末尾に掛けた量が出る
- `--hat-db` `--snare-db` でドラムの釣り合いを替えられる（既定はCBSの4曲の中央値）。`--tag` で同じ上モノ・キットの条件違いを並べる

### 上モノの譜面をAIが書く（spec の score）

規則のくじ引きより、1曲ぶん書いた譜面の方が本人の耳で良かった（2例）。spec の候補に `"score": [[拍, [高さ…], 長さか null, 強さ], …]` を足すと、
そのまま鳴らす（長さ null＝次の音の頭まで・3音以上は下から転がす）。`bars`（進行）はベースが従うので必ず書く。
書いたら `verify` で構成音の割合を見る（音程の書き間違いが出る）。

### お手本と比べるときの決まり（はしごで踏んだ罠）

- お手本のステムを物差しにするのは、**声の無い区間か、声より十分大きいパートだけ**（green は声がかぶって鍵盤が壊れていた）。
  カードの `arrangement.sections` で `vocals` が入っていない区間を探す
- 進行を借りるときは、**ベースが鳴っているかを先に見る**（休んでいる区間の「いちばん強い音名」は残り音）。重ねる前に半音のぶつかりを数える（`ladder.py`）
- 採譜を鳴らし直すときは、同じ高さの割れをつなぎ、減衰する楽器は次の和音の頭まで伸ばす。それでも「忙しさ」は残る（音色の評価と分けて聞く）
- 3段で聞くときは「どちらに近いか」だけでなく「残った差は気になるか」も聞く

## 使い方（部品）

```sh
swiftc -O tools/soundlab/aurender.swift -o /tmp/aurender
swiftc -O tools/soundlab/aushow.swift   -o /tmp/aushow

# 1. 画面で音色を選び、ウィンドウを閉じると状態が .aupreset に保存される（Keyscapeは Kstn / GOSW）
/tmp/aushow Kstn GOSW --save ~/rhodes.aupreset

# 2. 画面なしで読み戻して書き出す。notes.json は [{"pitch":60,"start":0.0,"length":1.0,"velocity":80}, ...]（秒）
/tmp/aurender render Kstn GOSW notes.json out.wav --load ~/rhodes.aupreset --wait 15

/tmp/aurender list Kstn GOSW      # 名前・版・工場プリセット・パラメータの一覧（番地・名前・今の値・範囲）
```

### 演奏の型を持つギター音源（MusicLab RealStrat。`mlrs` / `mLab`）

和音を鍵盤で押さえ、弾き方は音源に付いてくる型（1250個のMIDI。`/Library/Application Support/MusicLab/RealStrat/Loops/Pattern Library/`）に任せる。
型のMIDIは低い鍵（1〜22番）で弾き方を指示していて（17・18＝全弦を下ろす/上げる、19・20＝弦を止めた音、21・22＝ゆっくり、10〜13＝4〜1弦を1本ずつ、8・9＝低音、4〜7＝高い弦だけ）、Patternモードの音源に和音と一緒に送ると、その和音をその弾き方で鳴らす。
画面は要らない（モードはパラメータで切り替えられる。状態の保存も要らない）。

```sh
P="/Library/Application Support/MusicLab/RealStrat/Loops/Pattern Library"
python tools/soundlab/realstrat_notes.py "$P/Pop Slow/NewAge_S_16th_60-100/S01_NewAge.mid" notes.json
# 21=3: Chordsモード / 67=1: Patternモード / 68=1: 型を外（MIDI）から受ける
/tmp/aurender render mlrs mLab notes.json out.wav --wait 15 --param 21=3 --param 67=1 --param 68=1
python tools/soundlab/guitar_check.py out.wav     # 最初の0.25秒は和音を先に押さえるための前置き。持ち込む前に切る
```

音源の種類の4文字（subtype / manufacturer）は `auval -a` で引く。

## 罠

- **数値計算のスレッドと、音源を起こすスレッドを同時に走らせない**。OpenBLASの計算中に別のスレッドが `subprocess` を起こすと、
  fork 前の後片付け（`blas_thread_shutdown_`）が計算の終わりを待ったまま止まる（2026-12-05、`upper_loops.py` が10分止まった。
  GOTCHAS.md「分析パイプライン」）。`upper_loops.py` は鳴らす段だけを並べ、測る段は全部鳴らし終えてから1本ずつにしてある
- **鳴る高さは楽器ごとに違う**（2026-12-05 実測・書いた60に対して）。Keyscapeのチェレスタ・ダルシトーン・トイピアノは1オクターブ上
  （実物のチェレスタと同じ）、OmnisphereのDimensional Vibralimbaは1オクターブ下。エレピ・ピアノ・ギター・パッドは書いたとおり。
  新しい楽器は `upper_loops.py check` で測る

- **録音を読む音源は、状態を読ませてから待たないと音が欠ける**。Keyscapeは `--wait 15` で欠け0・2回の書き出しが完全に一致。
  待ち無しだと和音14か所の大半が無音になり、書き出すたびに欠け方が変わる
- **Keyscapeは、音色を読んでいない既定の状態だと無音**（認証前も無音）。必ず `--load` で音色入りの状態を渡す
- 書き出し先の `AVAudioFile` は、閉じないとヘッダが書かれず長さ0のWAVになる（プログラムの最後で参照を外している）
- **RealStratのインストーラーは、最後に「Install Guitarix」の確認を出したまま止まる**（別のウィンドウの後ろに隠れる。「Not Now」で先へ進む。
  押すまでインストーラーは97%のままだが、音源そのものはその前に入っていて鳴らせる）
- 半小節の長さの型（Funkに多い）は、半小節で繰り返さないと小節の後ろ半分が無音になる
- `aushow` はコマンドラインの素のプログラムなので、Dockには `exec` として出る
- Python の pedalboard は、macOS標準のAudioUnitの一覧を引くとセグフォで落ちた（0.9.26・Python 3.14）ので使っていない
