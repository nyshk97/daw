#pragma once

#include <optional>
#include <vector>
#include <juce_audio_basics/juce_audio_basics.h>

// daw_cli の measure が出す数値の計算（判断の言葉は出さない。数値だけ）。
// plan: docs/plans/2026-11-16-0907-headless-render-measure.md / 項目の意味: docs/cli.md
//
// ラウドネスとトゥルーピークは Loudness の部品（K-weighting は OfflineScanner の1箇所だけが回す）を
// 呼ぶだけ＝アプリのメーター・⌘Bの完了表示と同じ物差し。
namespace MixMeasure
{
inline constexpr int numBands = 7;

struct Band
{
    const char* key;
    double loHz, hiHz; // [lo, hi)
};

// ミックスの解説でよく使う区切り（docs/cli.md）
inline constexpr Band bands[numBands] = {
    { "sub", 20.0, 60.0 },          { "low", 60.0, 250.0 },        { "lowMid", 250.0, 500.0 },
    { "mid", 500.0, 2000.0 },       { "highMid", 2000.0, 4000.0 }, { "presence", 4000.0, 6000.0 },
    { "air", 6000.0, 20000.0 },
};

// 無音などで値が出ないものは nullopt（JSONでは null）
struct Levels
{
    std::optional<double> lufs;             // integrated（2段ゲーティング）
    std::optional<double> shortTermMaxLufs; // 3秒窓の最大（3秒に満たない区間は nullopt）
    std::optional<double> truePeakDb;
    std::optional<double> bandsDb[numBands]; // 帯域ごとの RMS（dBFS）
    bool stereo = false;                    // 2ch の入力か（1ch なら下の2つは nullopt）
    std::optional<double> correlation;      // 左右の相関 -1..1
    std::optional<double> sideToMidDb;      // side/mid のエネルギー比（dB）
};

// Limiter の処理ブロックの記録（BounceRenderer::Result::LimiterBlock と同じ中身。shared/ から
// audio/ を参照しないための写し）
struct LimiterBlock
{
    juce::int64 fileStart = 0;
    int length = 0;
    float grDb = 0.0f;
};

struct LimiterStats
{
    double maxDb = 0.0;
    std::optional<double> meanDb; // 絶対ゲートを超えたブロックが無ければ nullopt
};

// 1本の音（ステレオ or モノ）を測る。K-weighting は状態を持つので、バッファ全体を先頭から1回だけ
// 走査し、範囲ごとの値はその結果から切り出す（＝区間の頭に前の区間の影響が残る、曲の中のとおり）
class Analyzer
{
public:
    Analyzer (const juce::AudioBuffer<float>& buffer, double sampleRate);

    // [start, end) を測る（範囲外は丸める）。withBands = false なら帯域とステレオを省く（セクション用）
    Levels levels (juce::int64 start, juce::int64 end, bool withBands) const;

    // [start, end) に入る（重なる）ブロックで集計する。平均は、そのブロックのK-weighting後の
    // エネルギーをLUFSに直した値が -70 を超えるブロックだけで取る（無音・余韻で薄まらないように）。
    // 範囲に入るブロックが1つも無ければ nullopt
    std::optional<LimiterStats> limiter (const std::vector<LimiterBlock>& blocks,
                                         juce::int64 start, juce::int64 end) const;

    juce::int64 length() const { return (juce::int64) buffer.getNumSamples(); }

private:
    const juce::AudioBuffer<float>& buffer;
    double sampleRate;
    int numChannels;
    std::vector<double> cumulativePower; // K-weighting後の ch 合算の二乗の累積和（size = N + 1）
    double meanPower (juce::int64 start, juce::int64 end) const;
};

// ---- JSON ----
juce::var toVar (const Levels& levels, bool withBands);
juce::var toVar (const std::optional<LimiterStats>& stats);
juce::var number (const std::optional<double>& value, int decimals = 2); // nullopt → null
} // namespace MixMeasure
