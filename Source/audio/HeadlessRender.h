#pragma once

#include <optional>
#include <vector>

#include "BounceRenderer.h"

class Project;
class SynthBank;

// 画面なしの書き出し・測定（daw_cli）の本体。CLI の main は引数を読んでここを呼ぶだけにする
// （判断をここに置くと daw_tests で固定できる）。
// plan: docs/plans/2026-11-16-0907-headless-render-measure.md / 使い方: docs/cli.md
namespace HeadlessRender
{
// 移調・伸縮・ピッチ補正の再計算を同期で済ませる（読込直後のクリップは原音素通しで始まるため、
// 待たずに書き出すと黙って原音で鳴る）。アプリと違い、失敗しても値を原音へ戻さず失敗として返す
// （戻すと renderPending が解けて失敗を見逃す）。失敗・タイムアウト・待ちの残りがあれば false
bool prepareClipDomains (Project& project, double sampleRate, int timeoutMs, juce::String& error);

// ステム1本
struct Stem
{
    enum class Kind { track, bus };
    Kind kind = Kind::track;
    juce::String name;    // トラック名 / バス名（"Reverb A" 等）
    int index = 0;        // トラック: プロジェクト全体での1始まりの並び（鳴らないトラックも数える）
    juce::uint64 trackId = 0;
    int busIndex = -1;
    juce::String fileName; // track-03-Vocal.wav / bus-reverb-a.wav
    juce::File file;       // workDir 内の実体（32bit float・縮めない）
};

struct RenderSet
{
    juce::File mix;        // ⌘Bと同じ形式（24bit・ピークが1.0を超えたら縮める）
    juce::File mixFloat;   // mix の縮める前（float）。測定はこちら
    juce::File preMaster;  // Masterの前（ステムとの和の確認用）
    std::vector<Stem> stems;
    std::vector<BounceRenderer::Result::LimiterBlock> limiterBlocks;
    juce::int64 lengthSamples = 0;
    double sampleRate = 0.0;
    double bpm = 0.0;
    bool scaled = false;   // mix を縮めたか（そのときの量 = scaledByDb）
    double scaledByDb = 0.0;
    juce::StringArray warnings; // 測定・書き出しの読み違いを防ぐ注意（solo 等）
};

struct RenderOptions
{
    bool stems = false;     // トラック・返しのステムを書く
    bool preMaster = false; // preMaster を書く（テスト・確認用）
};

// 曲全体を1回だけ書き出す（サイクルは無視・mute/solo は⌘Bと同じ）。出力は workDir に置く。
// 呼ぶ前に prepareClipDomains を済ませておくこと
bool renderAll (Project& project, SynthBank& synthBank, const juce::File& workDir,
                const RenderOptions& options, RenderSet& out, juce::String& error);

// ---- 範囲・セクション ----
struct Range
{
    juce::int64 start = 0, end = 0; // サンプル [start, end)
};

struct Section
{
    juce::String name; // 画面と同じ表示名（verse1・hook2、1つだけなら hook）。最初のマーカーより前は "pre"
    int startBeats = 0;
    juce::int64 start = 0, end = 0;
};

// マーカーの区間（拍単位の境界をサンプルへ換算。最後は totalLength まで）。マーカーが0個なら空
std::vector<Section> sections (const Project& project, double sampleRate, juce::int64 totalLength);

// --section / --bars を範囲に直す（どちらも空なら nullopt を返して true）。終わりは totalLength で丸める
bool resolveRange (const Project& project, double sampleRate, juce::int64 totalLength,
                   const juce::String& sectionName, const juce::String& barsSpec,
                   std::optional<Range>& out, juce::String& error);

// src の [range) を dst へ（ビット深度は src と同じ。range が nullopt なら全体をコピー）
bool copyWav (const juce::File& src, const juce::File& dst, const std::optional<Range>& range, juce::String& error);

// ---- 測定（schema 1。項目の意味は docs/cli.md）----
juce::var measureProject (const Project& project, const RenderSet& set, const std::optional<Range>& range,
                          juce::String& error);
juce::var measureWavFile (const juce::File& file, juce::String& error);
} // namespace HeadlessRender
