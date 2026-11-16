#pragma once

#include <optional>
#include <vector>
#include <juce_audio_formats/juce_audio_formats.h>

#include "../audio/BiquadFilter.h"
#include "MasterMeterStats.h"
#include "TruePeakDetector.h"

// ラウドネス計測の計算部品（ITU-R BS.1770-5 / EBU R128 準拠）。
// plan: docs/plans/2026-08-16-1523-fx-batch2-meters-limiter.md
//
// - K-weighting: 「耳の感度」を近似する前処理フィルタ（高域シェルフ＋低域カット）。
//   これを通した二乗平均がラウドネス＝「大きく聴こえる度合い」の物理量になる
// - short-term: 直近3秒の窓。ミックス中に「いまどのくらい」を読む値
// - integrated: 再生した範囲全体の平均。無音や静かな区間をゲート（除外）してから平均する
//   （絶対ゲート-70 LUFS → 相対ゲート-10 LU の2段。curtain区間で平均が薄まるのを防ぐ）
//
// **K-weightingフィルタの適用者は1箇所だけ**: RT経路は MasterMeterSource（オーディオ
// スレッド）が適用し、ここは係数・エネルギー→LUFS変換・ゲーティング集計の部品を提供する。
// オフライン（ファイル・メモリ上のバッファ）の走査は OfflineScanner が回す（measureFile と
// MixMeasure＝daw_cli の測定が共有）
namespace Loudness
{
inline constexpr double subBlockSeconds = 0.1;   // リングの刻み（100ms）
inline constexpr int subBlocksPerGatingBlock = 4; // 400msゲーティングブロック = 100ms×4（75%重複で1刻みずつ進む）
inline constexpr int shortTermSubBlocks = 30;     // short-term 3秒 = 100ms×30
inline constexpr int correlationSubBlocks = 3;    // 相関の表示窓 約300ms
inline constexpr double absoluteGateLufs = -70.0;
inline constexpr double relativeGateLu = -10.0;

// K-weighting 2段の係数（fs依存。libebur128と同じ解析式でBS.1770の48kHzテーブルを一般SRへ拡張）
void kWeightingCoefficients (double sampleRate, Biquad& shelf, Biquad& highpass);

// エネルギー（K-weighting後のch合算 mean square）→ LUFS
inline double energyToLufs (double meanSquare)
{
    return -0.691 + 10.0 * std::log10 (meanSquare > 1.0e-12 ? meanSquare : 1.0e-12);
}

// integrated（2段ゲーティング）。subPowers = 100msサブブロックごとのch合算 mean square
// （完全な公称長のサブブロックのみ渡すこと。末尾の不完全な400ms窓は規格どおり捨てる）。
// 有効なゲーティングブロックが1つも無ければ nullopt
std::optional<double> computeIntegratedLufs (const std::vector<float>& subPowers);

// リング → 表示値の集約（メッセージスレッド専用。読み手はMainComponentの常時Timerの一箇所だけ）。
// 世代切替（再生開始）で内部を仕切り直し、リングあふれを検知したら計測無効にする
class MasterMeterAggregator
{
public:
    // リングの新着を取り込み、表示値を更新する（30Hz Timerから呼ぶ。popで消費する）
    void consume (MasterMeterRing& ring);

    const MasterMeterFeed& feed() const { return current; }

    // プロジェクト切替等での全消去
    void reset();

private:
    void resetSession (juce::uint32 newGeneration);
    void rebuildFeed();

    juce::uint32 generation = 0;
    bool haveGeneration = false;
    bool overflowed = false; // 現行世代が汚染されているか（consumeで毎回導出）
    // あふれで汚染された世代（同一セッション内では無効のまま・別世代が来たら回復）
    juce::uint32 taintedGeneration = 0;
    bool haveTaint = false;

    // integrated用: 完全サブブロックのch合算 mean square（再生開始からの全履歴）
    std::vector<float> subPowers;

    // short-term / 相関用: 直近サブブロックの生統計（部分ブロック含む）
    struct Recent
    {
        double kwSumSq = 0.0; // L+R合算の二乗和
        double rawLL = 0.0, rawRR = 0.0, rawLR = 0.0;
        int numSamples = 0;
        bool complete = false; // 公称100msぶん揃った完全ブロックか（short-termの3秒窓判定用）
    };
    std::vector<Recent> recent; // 末尾が最新（shortTermSubBlocks+1 に切り詰め）

    float maxTruePeak = 0.0f;
    MasterMeterFeed current;
};

// オフライン（ファイル・メモリ上のバッファ）で K-weighting とトゥルーピークを走査する部品。
// **K-weighting フィルタを回す実装はここ1箇所**（RT経路は MasterMeterSource）。measureFile と
// MixMeasure（daw_cli の測定）が共有する。状態を持つので、先頭から順に process すること
class OfflineScanner
{
public:
    OfflineScanner (double sampleRate, int numChannels); // numChannels は 1 か 2

    // buffer の [startSample, startSample + numSamples) を処理する。powersOut が nullptr でなければ、
    // サンプルごとの「K-weighting 後の ch 合算の二乗」を powersOut[0 .. numSamples) に書く
    void process (const juce::AudioBuffer<float>& buffer, int startSample, int numSamples, double* powersOut);

    // 最大トゥルーピーク（線形）。遅延カーネル内の残りも出し切る（呼んだ後は process しない）
    float finish();

private:
    int numChannels = 2;
    Biquad shelf, highpass;
    TruePeakDetector truePeak;
    float maxTruePeak = 0.0f;
};

// バウンス完了時のファイル一括計測（BounceRendererワーカーから呼ぶ。メッセージスレッド禁止）。
// integrated LUFS と最大トゥルーピーク(dBTP)を返す。読めなければ false
bool measureFile (const juce::File& file, double& integratedLufsOut, double& truePeakDbOut);
} // namespace Loudness
