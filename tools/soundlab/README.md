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

/tmp/aurender list Kstn GOSW      # 名前・版・工場プリセット・パラメータ数
```

音源の種類の4文字（subtype / manufacturer）は `auval -a` で引く。

## 罠

- **録音を読む音源は、状態を読ませてから待たないと音が欠ける**。Keyscapeは `--wait 15` で欠け0・2回の書き出しが完全に一致。
  待ち無しだと和音14か所の大半が無音になり、書き出すたびに欠け方が変わる
- **Keyscapeは、音色を読んでいない既定の状態だと無音**（認証前も無音）。必ず `--load` で音色入りの状態を渡す
- 書き出し先の `AVAudioFile` は、閉じないとヘッダが書かれず長さ0のWAVになる（プログラムの最後で参照を外している）
- `aushow` はコマンドラインの素のプログラムなので、Dockには `exec` として出る
- Python の pedalboard は、macOS標準のAudioUnitの一覧を引くとセグフォで落ちた（0.9.26・Python 3.14）ので使っていない
