# 画面なしの書き出し・測定コマンド（daw_cli）

## 概要・やりたいこと

AIに曲を相談し、自然言語の指示で直してもらう流れを作りたい。AIが回すループは「観る → 判断 → 触る → 確かめる」で、このうち「触る」の土台として、project.jsonの説明書（`docs/project-format.md`、コミット`a7c9d26`）を先に作った。

このplanは、その次の2つを作る。

- **② 画面なしの書き出し（`daw_cli render`）**: LaLaを開かずに、プロジェクトをWAVに書き出す。あなたが聴き比べる（A/B）WAVを作る用
- **③ 書き出した音を測ってテキストで出す（`daw_cli measure`）**: 曲全体・セクションごと・トラックごとのラウドネスや帯域を、JSONで出す。AIが自分の変更の結果を確かめる用

これで、AIは「project.jsonを書き換える → 書き出す → 測り直す」をLaLaを閉じたまま自分で回せるようになる。あなたは書き出された変更前・変更後のWAVを聴いて決めるだけになる。

### このplanでやらないこと

- ④ project.jsonの外部変更をLaLaが検知して読み込み直す（別のplanにする）
- 音量・パン・センドをdBで保存する形式への移行、歌詞の機能、MCP・ソケット、A/B専用の画面
- 「被り度」「こもり度」のような判定値（判断はモデルに任せ、手で書かない）
- ⌘E（リージョン書き出し）の挙動の変更
- スペクトログラム画像の出力（必要になってから）

## 前提・わかっていること

### 決めたこと（2026-11-16の会話）

1. **②と③は1つのコマンド`daw_cli`にまとめる。**サブコマンドは`render`と`measure`
2. **書き出しの指示を組み立てる部分を、アプリの⌘BとCLIで共有する。** CLIが独自に組み立てると「アプリで聴いた音とAIが測った音が違う」が起こり得る。組み立てが1か所なら、組み立てに由来するずれは起きない
   - ただし移調・伸縮・ピッチ補正の再計算は組み立ての外にある。アプリの⌘Bは今のまま（再計算中に押したら、その時点で鳴っている音＝原音で書き出す。「聴こえているまま書き出す」の方針どおり）にし、CLIは再計算が済むまで待ってから書き出す。アプリとCLIを比べる確認は、再計算が済んだ状態で行う（1回目で決定）
3. **ステムの中身**: トラック単体（FX・フェーダー・パンの後）で、センドは乗せず、MasterとLimiterと曲末フェードは通さない。リバーブ・ディレイの返しは別のステム3本にする
   - トラックのステムと返しを全部足すと、Masterに入る前のミックスになる（これを回帰テストの不変条件にする）
   - 返しをトラックごとに混ぜないのは、返しが複数のトラックから送られた音の合計で、トラックごとに分けられないため。Logicでトラックを一括で書き出すときも、Auxは別ファイルになる
   - Limiterはミックス全体に反応するので、トラック単体に掛けると実際とは違う潰れ方になる
4. **測る項目は数値だけ。判断の言葉は入れない**（項目は下の「measureの出力」）
5. **測定はC++で書き、同じCLIに入れる。**アプリのメーターや⌘Bの完了表示と同じ部品（`Loudness`名前空間のK特性の係数・ゲーティング集計、`TruePeakDetector`）を使うので、AIが言う数値とLaLaの表示が一致する。Python環境にも依存しない。決まった項目以外の分析は、書き出したステムを材料にAIがその場でPythonを書けば済む
6. **`measure`はWAVも受け付ける。**リファレンス曲を自分の曲と同じ物差しで測るため

### コードで確かめたこと

- ⌘Bの組み立ては`MainComponent::beginBounce`（`Source/ui/MainComponent.cpp:2314`）にある。中身は、バス・Masterの値の固定、mute/soloの判定、`Project::buildSnapshot (offlineRender)`、終端の算出（ワンショットの延長込み）、`synthBank.createIndependent`、`Request::resolveWantTail`、曲末フェード（`applySongFadeToRange`）、サイクルの上書き。BPMは`transport.bpm`（アプリではproject.bpmと同期している）
- ⌘E（`beginRegionBounce`、同`:2565`）も、バス・Masterの値を固定する部分が⌘Bと重複している
- `BounceRenderer`は`juce::Thread`で、`start` → `status`のポーリング → `takeResult`で使う。余韻を打ち切るかはMasterを通した後の音が-60dBを下回ったかで判定し（`BounceRenderer.cpp:581`）、先頭のLimiterの遅延ぶんを捨ててから書く（`:634`）。→ 出力ごとに別々に書き出すと、ステムごとに長さと余韻の終わり方がずれる。書き出しは2パスで、2パス目で**ピークが1.0を超えると全体を自動で縮める**（`BounceRenderer.cpp:650`の`convertPass`）。ステムは単体でもMasterの前なので1.0を超え得る → ステムを縮めると相対レベルが崩れるので、**ステムは32bit floatで縮めずに書く**
- 範囲を指定した書き出しは、範囲の頭から冷えた状態で始まる（前の区間のリバーブの残りやコンプの状態が無い）。→ **セクションの書き出しと測定は、曲全体を書き出してから切り出す**
- `Project::load`の直後、移調・伸縮・ピッチ補正のあるクリップは「原音のまま」の状態（`Project.cpp:1299`）。アプリは`RenderCache`で再計算してから差し替えている（`MainComponent.cpp:354`〜`395`）。**CLIもこれを済ませてから書き出さないと、黙って原音で鳴る**。`RenderCache`にはテスト用の`waitForRenders` / `drainCompletedNow`があり、同期で回せる
- `RenderCache`は`Timer` / `AsyncUpdater`を使うので、MessageManagerが要る。`daw_tests`は`juce::ScopedJuceInitialiser_GUI`で初期化していて（`TestsMain.cpp:16254`）、内蔵GM音源（AU）もそれで鳴っている（`testSynthBank`）
- ラウドネスの部品（`Source/shared/LoudnessMeter.h`の`Loudness`名前空間）はEBU Tech 3341の基準で検証済み（`TestsMain.cpp:6169`）。K特性フィルタを掛けているのは、RTのメーターでは`MasterMeterSource`、ファイルの計測では`Loudness::measureFile`の2か所（`LoudnessMeter.h:19`）。Limiterの潰し量は`MasterLimiter::blockMaxGainReductionDb`（`MasterLimiter.h:60`）で取れる（コメントには「バウンス側では読まない」とある）
- FFTは`juce::dsp::FFT`（`SpectrumAnalyzer`が使用）。`daw_tests`は`juce_dsp`をリンク済み
- dev版のアプリには`--open <dir> --bounce <path>`の起動引数がある（`Source/Main.cpp:109`）→ アプリの⌘BとCLIの出力の比較を自動で回せる。ただし`--bounce`は起動から900ms後に書き出しを始めるだけで、移調・伸縮の再計算を待たない（`Main.cpp:257`）
- このmini（`TsubasanoMac-mini`）には`~/Music/daw/`が無く、実際の曲が無い → テスト用のプロジェクトはスクリプトで作る

### コマンドの仕様（決定表）

```
mise run cli -- render  <プロジェクト> --out <mix.wav> [--section <名前> | --bars <a-b>] [--stems <フォルダ>]
mise run cli -- measure <プロジェクト | file.wav> [--section <名前> | --bars <a-b>] [--keep-renders <フォルダ>]
```

| 項目 | 決め |
|---|---|
| mute / solo | ⌘Bと同じに従う（ミュートしたトラックは「使わない」という決定として扱う）。soloが1つでもあれば`measure`の`warnings`に出す |
| サイクル | **無視する**（⌘Bと違う点）。サイクルは繰り返し聴くための一時的な状態で、残っていると「曲全体」が黙って短くなるため。範囲は`--section` / `--bars`で明示する |
| BPM | project.jsonの`bpm` |
| `sampleRate`が0（未確定） | エラーで終わる |
| `--section` | 画面と同じ表示名（`verse1`・`hook2`、同じ種類が1つだけなら`hook`）。知らない名前ならエラーにし、使える名前の一覧を出す |
| `--bars a-b` | 1始まり・bも含む（終わりは小節b+1の頭） |
| 範囲の書き出し | 曲全体を書き出してから範囲を切り出す（範囲の頭に前の区間の残響が入る＝曲の中で鳴っているとおり）。範囲を指定したら、全ての出力（ミックス・ステム）と全ての測定項目（`master`・`stems`・`limiterGrDb`を含む）をその範囲で切り出す。`sections`は範囲に重なるものだけで、範囲で切ってから測り、一部が切られたセクションには`clipped: true`を付ける。秒数（`startSec` / `endSec`）は常に曲頭から |
| `--out`（ミックス） | ⌘Bと同じ形式（24bit・ピークが1.0を超えたら縮める）。アプリの⌘Bとサンプル単位で一致させる |
| `--stems` | 鳴っているトラックごとに`track-<NN>-<名前>.wav`（NNはプロジェクト全体での1始まりの並び順・2桁0埋め。鳴らないトラックも数えるので、ミュートしても他のトラックの番号は変わらない。名前は`juce::File::createLegalFileName`を通す）。鳴っているバス（センドが0より大きいトラックがあり、ミュートされていない）ごとに`bus-reverb-a.wav` / `bus-reverb-b.wav` / `bus-delay.wav`。32bit float・縮めない。ミックスと同じ1回の書き出しで書き、長さと時刻はミックスに揃う |
| 移調・伸縮・ピッチ補正の再計算 | 書き出しの前に同期で済ませる。失敗したら、または読み込みでピッチ補正が無効にされたら（`Project::modifiedOnLoad`）、エラーで終わる（原音で黙って書き出さない）。アプリの⌘Bは今のまま（決めたこと2） |
| 出力 | `measure`のJSONだけを標準出力へ。警告とエラーは標準エラーへ。成功0・失敗1で終わる |
| `measure`にWAVを渡したとき | 曲全体の項目だけ（セクション・ステムは無し。`limiterGrDb`は`null`）。SRは問わない。モノのWAVなら`stereo`は`null` |

### measureの出力（schema 1）

```jsonc
{
  "schema": 1,
  "source": { "kind": "project", "path": "...", "bpm": 90, "sampleRate": 48000, "lengthSec": 152.3 },
  "warnings": ["solo active: Vocal"],
  "master": {                       // Master・Limiter・曲末フェードの後（⌘Bと同じ音）
    "lufs": -14.2,                  // integrated
    "shortTermMaxLufs": -11.8,      // 3秒窓の最大
    "truePeakDb": -1.0,
    "plrDb": 13.2,                  // truePeakDb − lufs。大きいほど抑揚が残っている
    "limiterGrDb": { "max": 3.1, "mean": 0.8 },
    "bandsDb": { "sub": -30.1, "low": -18.2, "lowMid": -22.0, "mid": -21.3, "highMid": -25.4, "presence": -28.0, "air": -31.2 },
    "stereo": { "correlation": 0.82, "sideToMidDb": -9.5 }
  },
  "sections": [ { "name": "verse1", "startBar": 1, "startBeat": 0, "startSec": 0.0, "endSec": 42.7, "clipped": false, "lufs": -15.1, "shortTermMaxLufs": -13.0, "truePeakDb": -1.2 } ],
  "stems": [
    { "name": "Vocal", "kind": "track", "index": 3, "trackId": 12, "file": "track-03-Vocal.wav", "lufs": -20.3, "truePeakDb": -4.1, "bandsDb": { }, "stereo": { } },
    { "name": "Reverb A", "kind": "bus", "file": "bus-reverb-a.wav", "lufs": -31.0, "truePeakDb": -18.2, "bandsDb": { }, "stereo": { } }
  ]
}
```

- 帯域: `sub` 20〜60 / `low` 60〜250 / `lowMid` 250〜500 / `mid` 500〜2k / `highMid` 2k〜4k / `presence` 4k〜6k / `air` 6k〜20k Hz。値は帯域ごとのRMSをdBFSで（ステム同士で比べられる絶対値）。Hann窓のスペクトルをパーセバルの定理で補正し、L/Rはパワーの平均を取る
- `limiterGrDb`: 1024サンプルのブロックごとの最大の潰し量の、最大と平均。平均は、そのブロックのmasterのK特性後のエネルギーをLUFSに直した値が-70を超えるブロックだけで取る（無音や余韻で平均が薄まらないように）。範囲を指定したときは範囲に入るブロックだけで計算する
- `sections`: マスターの書き出しをマーカーの境界で切り出して測る。境界はマーカーの`startBeats`（拍単位。小節の途中もあり得る）からサンプル位置へ換算する。最初のマーカーより前は`pre`、最後のセクションは書き出しの終わり（余韻込み）まで。マーカーが0個なら`sections`は空
- 無音で値が出ないもの（-∞のLUFS、3秒に満たない区間の短期LUFSなど）は`null`
- 項目の意味は、Phase 5で`docs/cli.md`に書く（project-format.mdと同じく、AIが読む前提）
- 一部が切られたセクション（`clipped: true`）の位置: `startBar` / `startBeat`はマーカーの位置のまま、`startSec` / `endSec`は実際に測った範囲（/polish-impl 1回目で決定）

## 実装計画

### 事前準備 [人間👨‍💻]
- [x] なし（Phase 1〜5はminiで完結する。実際の曲での確認は最後の「動作確認」）。実際には mini の初回ビルドで、署名のキーチェーンの許可（「常に許可」）と dev版の「ダウンロード」フォルダへのアクセス許可が要った（ログ参照）

### Phase 1: テスト用プロジェクトを作るスクリプト [AI🤖]
- [x] ~~`tools/cli/make_fixtures.py`~~ `scripts/seed-cli-fixtures.sh`を書く（Python標準ライブラリだけ・冪等・出力先は引数で受ける）。WAVは48kHz・24bitで、正弦波やノイズのバーストを決まった値で生成する
  - `full`: モノのクリップ／ステレオのクリップ／gain・フェード・ループ付きのクリップ／移調＋伸縮したクリップ／GM音源のメロディ／GMの固定ピッチのドラム／サンプル音源のトラック（`instr-001.wav`）／3つのバスへのセンド／一部のトラックでEQ・Comp・Sat・Lo-fiを効かせる／Limiterが潰す量のgain／曲末フェード／マーカー（verse・hook・verse・hook）／サイクルOFF・soloなし
  - `solo`: `full`と同じ中身で、1トラックをsolo・1トラックをmute
  - ピッチ補正は入れない（解析のサイドカーが要る。ログに残す）
- [x] 生成したproject.jsonを`docs/project-format.md`の値域と照らし、`python3 -m json.tool`が通ることを確かめる
- [x] 生成手順をVERIFY.mdに追記する（Phase 5でまとめて直してもよい）

### Phase 2: 書き出しの組み立てを`ui/`の外へ出す [AI🤖]
- [x] dev版の`--bounce`を、移調・伸縮の再計算が終わってから（全クリップで`renderPending`が残っていなくなってから）書き出す形に直す（今は起動900ms後に再計算を待たずに書き出すので、基準のWAVが加工後になるか原音になるかが処理の速さで変わる）。待っている間に再計算の失敗が届いたら、基準を作らずに中止してログに出す（アプリは失敗時に値を原音へ戻すので、そのまま待つと原音で書き出してしまう）。待った時間をログに出す
- [x] **移す前に**、今のdev版で~~`full`~~`plain`・`solo`の⌘B出力を基準として保存する（`LaLa-dev.app --open <fixture> --bounce <path>`。アプリを起動する確認の前に`~/Library/CloudStorage/Dropbox/dotfiles/.claude/references/mac-app-verification.md`を読む）。保存する前に、同じfixtureを2回書き出してビット単位で一致すること（内蔵GM音源を含めて、同じ入力から同じ音が出ること）を確かめる
- [x] 比較スクリプト（WAVのサンプル単位の一致）が差を検出できることを確かめる（`volume`を1か所だけ変えたfixtureで不一致になる）
- [x] `Source/audio/BounceRequestBuilder.{h,cpp}`を作り、`beginBounce`の組み立てを移す
  - `buildFullMix (Project&, SynthBank&, double sampleRate, double bpm, const Options&, BounceRenderer::Request&) → Status`（`ok` / `noContent` / `allSilent` / `synthFailed`＋エラー文）
  - `Options`はサイクルを尊重するか（アプリは尊重・CLIは無視）など、呼び出し元で違う部分だけを持つ
  - バス・Masterの値を固定する部分を関数に切り出し、⌘E（`beginRegionBounce`）からも呼ぶ
  - 新しいソースは、UI以外の共通ソースをまとめたCMakeの変数に足す（変数はここで作り、`daw`・`daw_tests`・Phase 3の`daw_cli`が参照する。一覧を3つ持たない）
- [x] `MainComponent::beginBounce`は`buildFullMix`を呼び、Statusごとに今と同じアラートを出すだけにする
- [x] `daw_tests`にbuilderのテストを足す（mute/soloの判定・空のプロジェクト・サイクルの上書き・曲末フェード）
- [x] 確かめる: `mise run test`が通る。移したあとのアプリの⌘B出力が基準とサンプル単位で一致する

### Phase 3: `daw_cli render` [AI🤖]
- [x] `CMakeLists.txt`に`juce_add_console_app(daw_cli ...)`を足す（ソースはPhase 2で作った共通ソースの変数＋`Source/cli/CliMain.cpp`。リンク・定義は`daw_tests`に揃える）。`Source/cli/`はメッセージスレッド側の入口として扱い、判断ロジックは置かない（`audio/`・`shared/`の関数を呼ぶだけ）
- [x] `.mise.toml`に`cli`タスクを足す（~~`test`タスクと同じく`depends = ['build']`~~ 毎回`daw_cli`だけをビルドして、古いバイナリで測らないようにする。実行するのは`build/daw_cli_artefacts/Debug/daw_cli`。可変長引数は`usage`の`var=#true`＋`eval "set -- $usage_args"`の型）
- [x] 読み込み: `ScopedJuceInitialiser_GUI` → `Project::load`（警告は標準エラーへ）→ `sampleRate`が0ならエラー
- [x] 移調・伸縮・ピッチ補正の再計算: `RenderCache`の`collectRequests` / `onRenderReady`は`MainComponent`と同じ配線で組み、アプリの読み込み時と同じく`ClipDomains::reconcile` → `syncNow` → `waitForRenders` → `drainCompletedNow`の順で回す。**`onRenderFailed`はアプリと違い、値を戻さず（アプリは`rollbackFailedRequest`で原音の値に戻すので、戻すと`renderPending`が解けて失敗を見逃す）、失敗した指紋とクリップ名を集めるだけにする。**失敗が1件でもあるか、`renderPending`が残っていれば（タイムアウトを含め）、クリップ名を添えてエラーにする。`waitForRenders` / `drainCompletedNow`のコメントを「テスト用」から「画面なしの利用者向け」に直す
- [x] `BounceRenderer`が、**1回の書き出しで複数の出力を同時に書ける**ようにする。出力はmaster（今のまま）/ `preMaster`（Master・Limiter・曲末フェードを通さない）/ トラックごとのdry（センドを乗せない）/ バスごとの返し。全部を同じブロック境界で書き、長さ・余韻の打ち切り・閉じるフェードはmasterの判定に揃える。先頭を捨てる処理（Limiterの遅延ぶん）はLimiterを通る出力だけにして、全ファイルの時刻を揃える。master以外は32bit floatで縮めずに書く
- [x] `daw_tests`: masterの出力が変わらないこと。全トラックのdry＋全バスの返しの和が、`preMaster`と許容誤差（1e-5）で一致すること（余韻の部分も含めて）
- [x] `render`の本体: 全体 → `--out`。`--stems`は同じ1回の書き出しで上の命名どおりに書く。`--section` / `--bars`は全体を書いてから、全ての出力を切り出す
- [x] 確かめる: CLIの書き出しを、アプリの⌘Bと比べる。GM音源を通らないもの（`solo`・サンプル音源だけのsolo）はサンプル単位で一致、GM音源を含むもの（`plain`・`full`）は差が -60dBFS以下で、曲全体のLUFS・トゥルーピークがアプリの⌘Bの完了表示と一致する（同じプロセス内のDLSどうしが影響し合うため。ログ参照）。範囲の切り出しの長さが`round(範囲の終わり) − round(範囲の頭)`（サンプル）と一致する。`full`の書き出しにかかった時間を記録する

### Phase 4: `daw_cli measure` [AI🤖]
- [x] `Source/shared/MixMeasure.{h,cpp}`: floatのL/R＋SR（＋セクションの境界）を受けて、上のschemaの値を返す。ラウドネスは`Loudness`の部品（K特性の係数・ゲーティング集計）、トゥルーピークは`TruePeakDetector`を呼ぶだけにし、K特性フィルタを回す実装は`Loudness::measureFile`と共有する（3か所目を書かない）。帯域は`juce::dsp::FFT`の平均スペクトル、ステレオは相関とside/mid比
- [x] `BounceRenderer`がブロックごとの記録（Limiterの潰し量・masterのレベル・書き出したファイル上の位置）を`Result`に載せ、最大・平均（定義は上の`limiterGrDb`）は`MixMeasure`が範囲に入るブロックだけで計算する（曲全体の最大・平均だけでは、範囲を指定したときの値を出せないため）。`MasterLimiter.h`の「バウンス側では読まない」のコメントも直す
- [x] `--out`が自動で縮められたら`warnings`に`bounced mix (⌘B / render --out) scaled by X dB`を出す（/polish-planの見送り分を「推し」で追加。文面は/polish-impl 1回目で変更）
- [x] `measure`の本体: プロジェクトなら、Phase 3の1回の書き出し（master・トラックごとのdry・バスごとの返し）を測る。測るmasterはfloatで縮める前の音。セクションはmasterを切り出して測る。WAVならmasterの項目だけ。`--keep-renders`があれば測った音をそのフォルダに残す（名前は`--stems`と同じ命名に、縮める前のfloatの`mix.wav`を足したもの）
- [x] `daw_tests`: EBU Test 1（1kHz・各ch -23dBFS → -23.0 LUFS）、フルスケールの1kHz正弦 → `mid` = -3.01dB（帯域の絶対値。/polish-planの見送り分を「推し」で追加）、100Hzの正弦 → `low`が最大で他の帯域は30dB以上下、L=R → 相関+1、L=−R → 相関−1かつsideがmidより大きい、無音 → `null`
- [x] 確かめる: `full`の`sections`の数がマーカーの数（＋最初のマーカーの前）と合う。出力が`python3 -m json.tool`を通る

### Phase 5: ドキュメント [AI🤖]
- [x] `docs/cli.md`を書く（コマンドの使い方・出力の各項目の意味と単位・「書き換える → render / measure → 比べる」の手順）。`docs/project-format.md`からもリンクする
- [x] `CLAUDE.md`: 「ビルド・実行コマンド」に`mise run cli`を足し、「実装済みの大枠」に画面なしの書き出し・測定を足す
- [x] `VERIFY.md`: fixtureの生成 → render → measure → アプリの⌘Bとの一致、の手順を足す

### 動作確認 [人間👨‍💻]
- [ ] 曲のあるMacで、実際の曲1つに`mise run cli -- measure`と`render --stems`を回してもらう（AIに頼めばよい）。LUFSとトゥルーピークが、LaLaのメーターの表示と合っているかを見る
- [ ] 書き出されたステムを聴いて、曲の各トラックの音に聴こえるかを確かめる
- [ ] あわせて、`docs/project-format.md`を実物のproject.jsonと見比べる（前回のコミットで残った確認）

## ログ
### 試したこと・わかったこと
- 2026-11-16 miniの初回ビルドは、ビルド後の署名（`codesign`）がキーチェーンの許可ダイアログ待ちで止まる（Stationの裏方から起動したプロセスなのでダイアログに人が要る）。dev版アプリは初回起動時に「ダウンロード」フォルダへのアクセス許可ダイアログで止まる（右パネルのファイルブラウザが`~/Downloads`を読む）。`daw_tests` / `daw_cli`はコンソールアプリで署名が無いので、キーチェーン無しで進められる
- 2026-11-16変更前のアプリ（HEADのオブジェクトから再リンク・ad-hoc署名）の⌘Bで`plain`・`solo`を2回ずつ書き出し、どちらも2回がバイト一致（内蔵GM音源も同じ入力から同じ音が出る）。これを基準にした
- 2026-11-16回帰ハッシュ（`hash-engine` 〜 `hash-fx-project-bounce`の5本）を、HEADのworktreeでビルドしたdaw_testsと変更後とで比べ、5本とも一致
- 2026-11-16 CLIが書き出しの終わりで止まった: レンダラーのワーカーが内蔵GM音源（AU）の最後の参照を手放すと、AUの破棄がメッセージスレッドでの後片付けを待つ。CLIはメッセージループを回していないので待ち続ける。CLI側で音源の参照を持ち、書き出しの後にメインスレッドで手放す形にした（`HeadlessRender::renderAll`）
- 2026-11-16 **内蔵GM音源（DLSMusicDevice）は、同じプロセス内のほかのインスタンスの有無で出力が変わる**（Kickを単独で書き出したときとKeysと一緒のときで、Kickのステムが最大 -69dBFSずれる。ピーク -14dBFSに対して約55dB下）。アプリは再生用のインスタンスも持っているので、GM音源のトラックはアプリとCLIでビット一致しない（最大 -63〜-71dBFS）。GM音源を通らない経路（オーディオ・サンプル音源・FX・センド・Limiter・曲末フェード）はビット一致する。`plain`の曲全体のLUFS・トゥルーピークはアプリの⌘Bの完了表示と一致（-11.14 LUFS / -0.92 dBTP）
- 2026-11-16範囲の切り出し（`copyWav`）をfloat経由にすると24bitの丸めで ±1LSBずれる → 整数のまま読み書きする形にした
- 2026-11-16 Limiterの平均の集計で、音の終わりの直後のブロックはK-weightingの余韻で絶対ゲートを超える（テストの前提を直した。実装は設計どおり）
- 2026-11-16リバーブの返しに -200dB級の端数が残り`truePeakDb: -210`のような意味の無い値が出た → -120dBFS未満は`null`（`Loudness::measureFile`の下限と同じ）

- 2026-11-16 アプリの⌘B（書き出しの組み立てを移した後）で `plain`・`solo` を書き出し、移す前の基準とバイト一致。`volume` を 0.9→0.89 に変えた版は一致しない（比較が差を検出できる）。`full` は2回の書き出しがバイト一致
- 2026-11-16 8小節の fixture は、`--bounce` が始まる起動900ms後には再計算が済んでいて `debug.bounce_wait waitedMs=0`（待つ経路を通っていない）。120秒のクリップを伸縮したプロジェクトで `waitedMs=7405` を確認し、そのときのアプリとCLIの書き出しがバイト一致（GM音源なし）
- 2026-11-16 CLIで `full` を測った `master`（-11.01 LUFS / -0.92 dBTP）と、アプリの⌘Bの完了表示・アプリの⌘BのWAVを `measure` で測った値が一致。書き出しは8小節で約2秒
- 2026-11-16 待っている間に再計算が失敗したときの中止（`debug.bounce_aborted`）と CLI の失敗のエラーは、失敗を起こす手段が無いので実機では通していない（再計算の失敗はレンダラー内部の例外・メモリ上限でしか起きない）

### 方針変更
- 2026-11-16テスト用プロジェクトの生成は`tools/cli/make_fixtures.py`ではなく`scripts/seed-cli-fixtures.sh`にした（既存のseederが`scripts/seed-*.sh`・`~/Music/daw/0-0-*`の型のため）。`0-0-cli-plain`（`full`から移調・伸縮を外したもの）を足した: 変更前のアプリの`--bounce`は再計算を待たないので、`full`では基準が一意に決まらない
- 2026-11-16アプリとCLIの一致の確認は「GM音源を通らない経路はビット一致、GM音源のトラックは差が -60dBFS以下でLUFS・トゥルーピークが一致」に分けた（上の「わかったこと」のDLSの性質のため。ビット一致は原理的に作れない）
- 2026-11-16 `cli`タスクは`depends = ['build']`をやめ、毎回`daw_cli`だけをビルドする形にした（`build`はアプリも作るので、miniでは署名のキーチェーン確認が走る。ビルドの出力を標準エラーへ回してJSONだけを標準出力に残す目的もある）
- 2026-11-16 Limiterのブロックの記録は「潰し量・ファイル上の位置」だけにし、ブロックのmasterのレベルは`MixMeasure`がmasterの音から計算する（同じ値をレンダラーとで二重に持たない）
