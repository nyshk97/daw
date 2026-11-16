review session: 133b897b-17a8-4710-80b1-1acd1da9e081

## 1回目

````text
## P0
- `Source/audio/RenderCache.h:RenderCache::waitForRenders` / `drainCompletedNow`（plan Phase 3 > ステップ4）— 見出しが `// ---- テスト用（アプリ本体では使わない）----` のまま残っています / ステップはチェック済みですが、コメントを直す作業が抜けています。daw_cli が本番の経路で使うようになったのに「テスト用」と書いてあると、次に触る人が消したり変えたりしかねません / 見出しを「画面なしの利用者向け（daw_cli・daw_tests。アプリ本体はTimer/AsyncUpdater経由）」に直してください
- `Source/audio/MasterLimiter.h:MasterLimiter::blockMaxGainReductionDb`（plan Phase 4 > ステップ2）— 「UI向け（…バウンス側インスタンスでは読まない）」のコメントが直っていません / `BounceRenderer::mixBusesAndMaster` が `recordLimiterBlocks` のときにバウンス側のインスタンスからこの値を読むようになったので、コメントと実装が食い違っています / 「UI向け＋daw_cli の測定用（BounceRenderer が extras.recordLimiterBlocks のときブロックごとに読む）」に書き換えてください
- `Tests/TestsMain.cpp:testBounceRequestBuilder`（plan Phase 2 > ステップ6）— planのテスト項目のうち「空のプロジェクト」がありません。あるのは全トラックをミュートした場合だけです / トラックが0本のときや、クリップもリージョンも無いときの `silent` が固定されていません / `tracks` を空にしたプロジェクトと、リージョンだけでノートが無いMIDIトラック（`endSample>0` で `ok` になり、無音で書き出される）の2件を足してください

## P1
- `Source/audio/BounceRequestBuilder.h:BounceRequestBuilder::Status`（plan Phase 2 > ステップ4）— planでは `ok / noContent / allSilent / synthFailed` と決めましたが、実装では `noContent` と `allSilent` が `silent` 1つにまとまっています。この変更は「方針変更」に記録されていません / アプリの表示は今と同じなので壊れはしません。ただ、CLIのエラーが「全部ミュート」なのか「空」なのかを区別できず、AIがどちらを直せばいいか分かりません / 2つに分けて、CLIのエラー文も分けてください。まとめたままにするなら、planの「方針変更」にその理由を書いてください
- `Source/ui/MainComponent.cpp:MainComponent::debugPollBounce`（plan Phase 2 > ステップ1）— 失敗回数の基準を `debugStartBounce` の呼ばれた時点（起動から900ms後）で取っています / 起動から900msの間に再計算が失敗すると、値はすでに原音へ戻っていて `renderPending` も解けています。そのため「失敗なし・待ちなし」と判断され、原音で基準WAVを書き出します。planが防ぎたかった「処理の速さで結果が変わる」がそのまま残っています / `--bounce` は起動時にしか通らない経路なので、`failuresAtStart` に 0 を渡す（起動からの失敗が1件でもあれば中止）形にしてください
- `Source/cli/CliMain.cpp:renderProject`（plan Phase 3 > ステップ3）— `sampleRate` が0かどうかの判定が、`prepareClipDomains (project, project.sampleRate=0, …)` の後（`renderAll` の中）で行われています。planの順番は「読み込み → sampleRateが0ならエラー → 再計算」です / 手で書き換えたJSONで、SRが0なのに移調・伸縮がある場合、SR 0 のまま `reconcile` / `collectRequests` が回ります。本来のエラー文が出ずに、意味の分からない失敗になるか、最大10分のタイムアウトまで待つことになります / `openProject` の中か `prepareClipDomains` の前に `sampleRate <= 0` の判定を移してください
- `Source/cli/CliMain.cpp:runRender` / `runMeasure`（`--stems` / `--keep-renders`）— 出力フォルダに前回の `track-*.wav` / `bus-*.wav` がそのまま残ります / トラックをミュートしたり消したりしてから同じフォルダに書き出すと、古いステムが混ざります。「書き換える → render → 比べる」の流れでAIが古いファイルを今の音だと思い込みます / 書く前にそのフォルダの `track-*.wav` / `bus-*.wav`（と `mix.wav`）を消すのを勧めます
- `Source/shared/LoudnessMeter.h:Loudness`（冒頭のコメント）— 「ファイル一括計測（measureFile）だけは自前でフィルタも回す」と書いたままです / 実際には `OfflineScanner` が回していて、`MixMeasure` も同じものを使っています。「適用者は1箇所」という約束を書いた肝心の場所が古くなっています / 「オフラインの走査は `OfflineScanner`（measureFile・MixMeasure が共有）」に直してください

## P2
- `Source/audio/HeadlessRender.cpp:renderAll`（`mix scaled by X dB in --out` の警告）— `measure` には `--out` が無いのに、同じ文面で `warnings` に入ります / 読んだAIが混乱します / `measure` では「the bounced mix (⌘B/--out) would be scaled by X dB」のように、どの出力の話かを書き分けてください
- `Source/audio/BounceRenderer.cpp:BounceRenderer::mixBusesAndMaster`（`limiterBlocks` の記録）— 曲末フェードの境界で短くなったブロックや、flush（L サンプル）も1ブロックとして同じ重みで平均に入ります。planの定義は「1024サンプルのブロックごと」です / 影響はごく小さいです / 平均を長さで重み付けするか、docs/cli.md にブロックの長さがそろわないことを書いてください
- `Source/cli/CliMain.cpp:runMeasure` — `measure` でも24bitに直す2パス目と `Loudness::measureFile` が毎回走りますが、結果は使っていません / 長い曲だと書き出しの時間が無駄に延びます / `Request` に「24bitを作らない」オプションを足してください
- `Source/cli/CliMain.cpp:runMeasure`（入力の判定）— project.json のパスそのものを渡すと、WAVだと思って読もうとし、「音声ファイルを読めませんでした」で終わります / AIが間違えやすい渡し方です / `project.json` が渡されたら親フォルダとして扱うか、分かるエラー文を出してください
- `.mise.toml:tasks.cli` — mise はタスクをリポジトリのルートで走らせるので、相対パスは呼んだ場所ではなくリポジトリのルートを基準に解決されます / サブフォルダから相対パスで呼ぶと、思っていない場所に書き出します / docs/cli.md に「パスは絶対パスかルートからの相対パス」と一言書いてください

## Q
- `Source/audio/HeadlessRender.cpp:measureProject`（`sections` で `clipped: true` のもの）— 範囲で一部が切られたセクションの `startSec` / `endSec` は切った後の範囲を指しますが、`startBar` / `startBeat` はマーカーの元の位置のままです。1つのオブジェクトの中で基準が混ざっています / どちらに揃えるか（全部を切った範囲にする / 全部をマーカーの位置にして、測った範囲は別のキーで出す）を決めないと、schema 1 のまま `docs/cli.md` に意味を確定して書けません。AIがセクションの位置を読み違える元にもなります

`daw_tests` もビルドも回していません。差分とコードを読んで出した指摘です。

````

**対応**: P0を3件とも反映: RenderCache.h の見出しを「画面なしの利用者向け（daw_cli・daw_tests）」に、MasterLimiter.h の blockMaxGainReductionDb のコメントを「BounceRenderer も recordLimiterBlocks のとき読む」に直した。testBounceRequestBuilder に「トラックが無い → noContent」と「ノートの無いリージョンだけのMIDIトラック → ok・トラック無し・終端96000」を足した。
P1: Status を plan どおり noContent / allSilent に分けた（アプリは同じアラート、CLIはエラー文を分けた）。dev版 --bounce の失敗の基準を起動から（0）にした。CLI の sampleRate=0 の判定を openProject（再計算の前）へ移した。LoudnessMeter.h 冒頭の「measureFile だけは自前でフィルタ」を OfflineScanner の説明に直した。
P2: 縮めた警告の文面を「bounced mix (⌘B / render --out) scaled by X dB」にした（measure でも意味が通る）。Limiter の平均をブロックの長さで重み付けにし、docs/cli.md にも書いた。project.json そのものを渡されたらフォルダとして扱うようにした。docs/cli.md に「パスは絶対パスか ~/ 始まり（mise はルートで走る）」を書いた。
Q（clipped のセクションの startBar/startBeat と startSec/endSec の基準）は自分で決めた: startBar/startBeat はマーカーの位置、startSec/endSec は測った範囲 / 根拠: plan の決定表「秒数は常に曲頭から・clipped: true を付ける」はセクションの識別と測った範囲を分けて持つ前提 / 反映先: plan の measure の出力・docs/cli.md の sections[] の行。
見送り: P1「--stems / --keep-renders のフォルダに前回のステムが残る」は、ユーザーが指定したフォルダのファイルを消す仕組みを足すことになるので終了報告に回す。P2「measure で24bitの2パス目を飛ばす」はRequestへのオプションの追加なので終了報告に回す。

## 2回目

````text
## P0

## P1
- `docs/cli.md:何をどう書き出すか`（`--out` の行）と plan の Phase 4 > ステップ3 — 警告の文面は `bounced mix (⌘B / render --out) scaled by X dB…` に変わりましたが、この2か所は古い `mix scaled by X dB`（plan 側は `… in --out`）のままです / docs/cli.md はAIがそのまま読み、文字列で検索する前提の説明書です。今の文面には `mix scaled by` という並びが含まれないので、検索しても見つかりません / 2か所とも新しい文面に揃えてください。plan のステップには「文面は /polish-impl 1回目で変更」と書き添えてください

## P2
- `Tests/TestsMain.cpp:testMixMeasure`（Limiter の集計）— 長さによる重み付けに変えましたが、テストのブロックは全部1024サンプルのままです。さらに `std::cout << "  limiter mean=" …` という調べるときの出力が残っています / 重み付けが効いているかを確かめるテストがありません。テストの出力にも余計な行が混ざります / 長さの違うブロック（たとえば 1024 と 256）で平均が長さ比どおりになるケースを1件足し、`std::cout` の行は消してください
- `Source/shared/MixMeasure.cpp:Analyzer::limiter` — 重みが `block.length`（ブロック全体の長さ）です / 範囲の端で一部だけ入るブロックは、範囲外の分まで重みに数えられます。ずれはごく小さいです / 重みを `bEnd - bStart`（範囲と重なる長さ）にすると、範囲を指定したときの定義と一致します
- `Source/audio/BounceRequestBuilder.cpp:buildFullMix`（`allSilent` の判定）と `Source/audio/HeadlessRender.cpp:renderAll`（エラー文）— 鳴らない理由が「トラックの gain が 0」や「リージョンが全部ミュート」の場合も `allSilent` になり、エラー文は「全トラックがミュートか、soloの外です」と出ます / AIが直す場所を取り違えます / エラー文を「ミュート・solo・gain 0・ミュートされたリージョンで、鳴るものがありません」のように広げてください
- `Source/ui/MainComponent.h:debugStartBounce` のコメントと `VERIFY.md`（`--bounce` の行）— どちらも「待っている間に失敗が届いたら中止」のままです / 実装は「起動してからの失敗が1件でもあれば中止」に変わったので、説明が実装より狭くなっています / 「起動から（`--bounce` が始まる前を含めて）失敗が1件でもあれば中止」に直してください

## Q

前回のP0〜P2は全部反映されていることを確かめました。新しく壊れたところや、planに反するところは見つかっていません。`--stems` / `--keep-renders` のフォルダに前回のステムが残る件と、`measure` で24bitの2パス目を飛ばす件は、見送りの理由が妥当なので繰り返していません。今回も `daw_tests` とビルドは回しておらず、差分とコードを読んで出した指摘です。

````

**対応**: 収束（P0なし）。書き換えで済むP1/P2を反映: docs/cli.md と plan の警告の文面を新しい「bounced mix (⌘B / render --out) scaled by X dB」に揃えた（plan には「文面は/polish-impl 1回目で変更」を添えた）。Limiter の平均の重みを「範囲と重なる長さ」にした。allSilent のエラー文とコメントを「ミュート・solo・フェーダー0・ミュートされたリージョンで鳴るものが無い」に広げた。MainComponent.h と VERIFY.md の --bounce の説明を「起動から失敗が1件でもあれば中止」に直した。testMixMeasure の調べるための std::cout を消した。
見送り: P2「長さの違うブロックで重み付けを確かめるテスト」は検査の追加なので終了報告に回す。
