# daw_cli — 画面なしの書き出し・測定

LaLaを開かずに、プロジェクトをWAVに書き出す（`render`）・書き出した音を測ってJSONで出す（`measure`）コマンド。主な使い手はClaude Codeで、「project.jsonを書き換える → 書き出す → 測り直す」を自分で回して、変更が狙いどおりに効いたかを確かめるために使う。

- project.jsonの書き換え方: [project-format.md](project-format.md)（先に読む）
- 設計の経緯: [plans/2026-11-16-0907-headless-render-measure.md](plans/2026-11-16-0907-headless-render-measure.md)

## 使い方

```sh
mise run cli -- render  <プロジェクト> --out <mix.wav> [--section <名前> | --bars <a-b>] [--stems <フォルダ>]
mise run cli -- measure <プロジェクト | file.wav> [--section <名前> | --bars <a-b>] [--keep-renders <フォルダ>]
```

- `<プロジェクト>`はproject.jsonのあるフォルダ（`~/Music/daw/<名前>`）
- `mise run cli`は毎回`daw_cli`だけをビルドしてから走る（アプリは触らない）。ビルドの出力は標準エラーに出るので、`measure`のJSONは`> out.json`でそのまま受けられる
- パスは絶対パスか`~/`始まりで渡す（`mise run`はリポジトリのルートで走るので、相対パスは呼んだ場所でなくルートから解決される）。`project.json`そのものを渡してもよい（フォルダとして扱う）
- **`--stems` / `--keep-renders`は毎回新しい（空の）フォルダに書く**。同じ名前のファイルは上書きされるが、前回あって今回は無いファイル（ミュートした・消したトラックのステムなど）は消えずに残り、今の音と混ざる（`--stems /tmp/after-1-stems`のように書き出しごとにフォルダを分ける）
- 成功で0、失敗で1を返す。エラー・警告は標準エラーへ（`error: …` / `warning: …`）
- **LaLaでそのプロジェクトを開いている間でも使える**（読むだけで書き換えない）。ただし、LaLaで未保存の変更はファイルに無いので反映されない。逆に、AIが書き換えたproject.jsonは起動中のLaLaが読み込み直す（[project-format.md](project-format.md)「LaLaを開いたまま書き換えるとき」）ので、測った音とLaLaで聴く音は同じファイルの版になる。違いは`solo`と`cycle`だけ（LaLaは自分の状態を残し、`render` / `measure`はファイルの`solo`に従い、`cycle`は無視する）

### 例

```sh
# 曲全体を測る
mise run cli -- measure ~/Music/daw/my-song > /tmp/before.json
# project.json を書き換えたあと、2番のhookだけ測り直す
mise run cli -- measure ~/Music/daw/my-song --section hook2 > /tmp/after.json
# 聴き比べ用のWAVと、トラックごとのステムを書き出す
mise run cli -- render ~/Music/daw/my-song --out /tmp/after.wav --stems /tmp/after-stems
# リファレンス曲を同じ物差しで測る
mise run cli -- measure ~/Music/daw/references/<名前>/track.wav
```

## 何をどう書き出すか

| 項目 | 決まり |
|---|---|
| 鳴らす音 | アプリの⌘B（曲全体の書き出し）と同じ組み立て（`BounceRequestBuilder`）を通る。mute / soloも⌘Bと同じ |
| サイクル | **無視する**（⌘Bと違う点）。サイクルは繰り返し聴くための一時的な状態で、残っていると「曲全体」が黙って短くなるため。範囲は`--section` / `--bars`で指定する |
| 移調・伸縮・ピッチ補正 | 書き出しの前に再計算を済ませる。失敗したら、または読み込みでピッチ補正が無効になったら、エラーで終わる（原音で黙って書き出さない） |
| `--out`（ミックス） | ⌘Bと同じ形式（24bit・ピークが0dBFSを超えたら全体を縮める）。縮めたら`warning: bounced mix (⌘B / render --out) scaled by X dB`（measureの`warnings`にも同じ文面が入る） |
| `--stems` | 鳴っているトラックごとに`track-<NN>-<名前>.wav`、鳴っているバスごとに`bus-reverb-a.wav` / `bus-reverb-b.wav` / `bus-delay.wav`。**32bit float・縮めない** |
| ステムの中身 | トラック: FX・フェーダー・パンの後で、センドを含まない（ドライ）。バス: バスFXの後 × バスのgain（返しの音）。どちらもMaster・Limiter・曲末フェードを通さない。**全トラックのステムと全バスの返しを足すと、Masterに入る前のミックスになる** |
| ステムの番号NN | プロジェクト全体での1始まりの並び（鳴らないトラックも数える）。ミュートしても他のトラックの番号は変わらない |
| 長さと時刻 | ミックスとステムは同じ1回の書き出しから作るので、長さも頭の位置も揃っている（そのまま重ねて比べられる） |
| `--section` | 画面と同じ名前（同じ種類が2つ以上なら`verse1` `verse2`、1つだけなら`hook`）。最初のマーカーより前は`pre`。大文字小文字は区別しない |
| `--bars a-b` | 1始まり・bも含む（`--bars 17-24`は17小節目の頭〜25小節目の頭） |
| 範囲の切り出し | **曲全体を書き出してから切り出す**。範囲の頭には前の区間から続く残響やコンプの状態が入っている＝曲の中で鳴っているとおり。範囲を指定したら、ミックス・ステム・測定の全項目をその範囲で切る |

## measureの出力（schema 1）

```jsonc
{
  "schema": 1,
  "source": { "kind": "project", "path": "...", "bpm": 90, "sampleRate": 48000, "lengthSec": 152.3,
              "range": { "startSec": 64.0, "endSec": 85.3 } },   // 範囲を指定したときだけ
  "warnings": ["solo active: Vocal（soloのトラックだけを書き出している）"],
  "master": {
    "lufs": -14.2, "shortTermMaxLufs": -11.8, "truePeakDb": -1.0, "plrDb": 13.2,
    "limiterGrDb": { "max": 3.1, "mean": 0.8 },
    "bandsDb": { "sub": -30.1, "low": -18.2, "lowMid": -22.0, "mid": -21.3, "highMid": -25.4, "presence": -28.0, "air": -31.2 },
    "stereo": { "correlation": 0.82, "sideToMidDb": -9.5 }
  },
  "sections": [ { "name": "verse1", "startBar": 1, "startBeat": 0, "startSec": 0.0, "endSec": 42.7, "clipped": false,
                  "lufs": -15.1, "shortTermMaxLufs": -13.0, "truePeakDb": -1.2 } ],
  "stems": [ { "name": "Vocal", "kind": "track", "index": 3, "trackId": 12, "file": "track-03-Vocal.wav",
               "lufs": -20.3, "truePeakDb": -4.1, "bandsDb": { }, "stereo": { } } ]
}
```

値が出ないもの（無音・-120dBFS未満・3秒に満たない区間の短期LUFSなど）は`null`。

### 各項目の意味

| 項目 | 意味 | 読み方 |
|---|---|---|
| `master` | Master・Limiter・曲末フェードの後＝⌘Bで書き出される音（縮める前） | LaLaのメーターや⌘Bの完了表示と同じ物差し |
| `lufs` | integrated LUFS（耳の感じ方に寄せた音量。無音や静かな区間を除いた平均） | 配信サービスはおおむね -14 LUFS前後に揃えて再生する。それより大きく作っても、配信では下げられる |
| `shortTermMaxLufs` | 3秒窓のLUFSの最大 | 一番盛り上がった3秒の大きさ。`lufs`との差が大きいほど、曲の中の起伏が大きい |
| `truePeakDb` | トゥルーピーク（サンプルの間に出る山も含めた最大値、dBTP） | 0に近いほど配信のエンコードで歪みやすい。LaLaのLimiterの天井（既定 -1.0）より上には基本的に出ない |
| `plrDb` | `truePeakDb − lufs`（Peak to Loudness Ratio） | 大きいほど音の頭が潰れておらず抑揚が残っている。小さいほど音圧を稼いだ（潰した）音 |
| `limiterGrDb.max` / `.mean` | Master Limiterの潰し量（dB）の最大と平均（Limiterの処理ブロックごと。平均はブロックの長さで重み付け） | 平均は音のあるブロックだけで取る（無音・余韻で薄まらない）。平均が数dBを超えると、潰れて平たく聴こえやすい。WAVを測ったときは`null` |
| `bandsDb` | 帯域ごとのRMS（dBFS）。`sub` 20〜60 / `low` 60〜250 / `lowMid` 250〜500 / `mid` 500〜2k / `highMid` 2k〜4k / `presence` 4k〜6k / `air` 6k〜20k Hz | 絶対値なので、ステム同士・リファレンスと並べて比べられる（フルスケールの正弦波1本が -3.01dB）。帯域の幅が違うので、帯域どうしの値の大小で「どこが出すぎ」とは言えない |
| `stereo.correlation` | 左右の相関（-1〜1） | 1＝左右が同じ（モノ）、0付近＝広い、マイナス＝打ち消し合う成分が多い（モノで聴くと痩せる・消える） |
| `stereo.sideToMidDb` | side（左右の差）とmid（左右の和）のエネルギー比 | 大きいほど広がって聴こえる。モノの素材は -120（頭打ち） |
| `sections[]` | マーカーごとの区間をmasterから切り出して測った値 | 区間ごとの`lufs`を並べると曲の盛り上がりの曲線になる。`startBar` / `startBeat`はそのセクションのマーカーの位置、`startSec` / `endSec`は実際に測った範囲（曲頭からの秒）。範囲を指定して一部だけ切られた区間は`clipped: true`で、そのときは`startSec`がマーカーの位置より後ろになる |
| `stems[]` | トラック（`kind: track`）とバスの返し（`kind: bus`）ごとの値 | Masterの前の音なので`truePeakDb`は0を超えることがある（floatなので歪んではいない）。`index`はステムのファイル名のNNと同じ |

### 比べるときの注意

- **リファレンス曲と比べるときは、まずLUFSを揃えて考える**（大きい方が良く聴こえる錯覚がある）。帯域の値は`bandsDb`から曲全体の`lufs`を引いた相対値で比べるとよい
- `sections`と`master`は同じ書き出しから切り出しているので、範囲を指定していなければ同じ時間軸で比べられる
- 内蔵GM音源のトラックは、アプリの⌘Bとビット一致しない（同じプロセス内のほかの音源インスタンスの影響で -60dBFS以下の差が出る。GOTCHAS.md「内蔵GM音源（DLS）」）。測定値（LUFS・ピーク）には現れない大きさ

## 確かめ方

手順はVERIFY.md「画面なしの書き出し・測定（daw_cli）」。テスト用プロジェクトは`scripts/seed-cli-fixtures.sh`で作る。
