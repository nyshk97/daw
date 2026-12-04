# tools/soundlab — 音源を外で鳴らして持ち込む実験の道具

設計は [docs/design/sound-palette.md](../../docs/design/sound-palette.md)、経緯と実測は
[docs/labs/reference-beat.md](../../docs/labs/reference-beat.md) の 2026-12-03。
**実験で動いた形をそのまま置いたもの**で、道具として整えてはいない（引数の検査・テスト・miseのタスクは無い）。

LaLaはプラグインを読まない。プラグイン音源（Keyscape等のAudioUnit）は、ここの小さなプログラムで
LaLaの外で鳴らしてWAVにし、オーディオのクリップとしてプロジェクトに置く。

## 中身

| ファイル | 役割 |
|---|---|
| `aurender.swift` | AudioUnit音源を**画面を開かずに**鳴らしてWAV（48kHz・24bit・ステレオ）へ書き出す |
| `aushow.swift` | AudioUnit音源の**画面をウィンドウに出す**だけのホスト。認証と、音色を選んで状態を保存するのに使う |
| `omni_patch.py` | Omnisphereのパッチを**画面を開かずに**探し（名前・説明文・属性）、保存した状態に差し込んで .aupreset にする。書いた音より1〜2オクターブ下で鳴るパッチが多いので、測って移調してから使う |
| `realstrat_notes.py` | MusicLab RealStratの演奏の型（パターンのMIDI）と和音を、`aurender`用のnotes.jsonにする |
| `guitar_strum.py` | ギターのストロークを打ち込みで作る。自分で書いた型（拍・下ろす/上げる/止める・強さ）を、Omnisphere向け（弦ごとの音に展開）とRealStrat向け（和音＋Stroke Map）の両方に出す |
| `guitar_sparse.py` | まばらで柔らかいギターの弾き方（2音ずつ・単音・和音を1回置いて返す）をnotes.jsonにする。CBSの2曲の性格を借りたもの |
| `guitar_density.py` | ギターの音が1小節に何回弾いているか・アタックがどれだけ目立つか・明るさを測る（曲から切り出したステムにも使う） |
| `guitar_check.py` | 書き出したギターが、型どおりの位置で鳴っているか・和音の構成音が合っているかを測る（AIは音を聴けないので、その代わり） |
| `upper_progressions.py` | 上モノの進行5型（9thのコード・2〜8小節）をLaLaのプロジェクトとMIDIで書き出す |
| `upper_instruments.py` | 同じ進行を、楽器ごとの弾き方（和音・分散・刻み・伸ばし）で書き出す |

## 使い方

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

- **録音を読む音源は、状態を読ませてから待たないと音が欠ける**。Keyscapeは `--wait 15` で欠け0・2回の書き出しが完全に一致。
  待ち無しだと和音14か所の大半が無音になり、書き出すたびに欠け方が変わる
- **Keyscapeは、音色を読んでいない既定の状態だと無音**（認証前も無音）。必ず `--load` で音色入りの状態を渡す
- 書き出し先の `AVAudioFile` は、閉じないとヘッダが書かれず長さ0のWAVになる（プログラムの最後で参照を外している）
- **RealStratのインストーラーは、最後に「Install Guitarix」の確認を出したまま止まる**（別のウィンドウの後ろに隠れる。「Not Now」で先へ進む。
  押すまでインストーラーは97%のままだが、音源そのものはその前に入っていて鳴らせる）
- 半小節の長さの型（Funkに多い）は、半小節で繰り返さないと小節の後ろ半分が無音になる
- `aushow` はコマンドラインの素のプログラムなので、Dockには `exec` として出る
- Python の pedalboard は、macOS標準のAudioUnitの一覧を引くとセグフォで落ちた（0.9.26・Python 3.14）ので使っていない
