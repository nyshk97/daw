#include "MixMeasure.h"

#include <cmath>
#include <juce_dsp/juce_dsp.h>

#include "LoudnessMeter.h"

namespace MixMeasure
{
namespace
{
constexpr int fftOrder = 13; // 8192点（48kHzで約5.9Hz刻み。sub帯 20〜60Hz にも数本入る）
constexpr int fftSize = 1 << fftOrder;
constexpr int fftHop = fftSize / 2;
// これより小さい値は「無音」として null にする（-120dBFS。Loudness::measureFile の下限と同じ。
// リバーブの返しに残る -200dB 級の端数を数値として出しても意味が無い）
constexpr double silentPower = 1.0e-12;

std::optional<double> toDb (double power)
{
    if (! (power > silentPower))
        return std::nullopt;
    return 10.0 * std::log10 (power);
}
} // namespace

Analyzer::Analyzer (const juce::AudioBuffer<float>& source, double rate)
    : buffer (source), sampleRate (rate), numChannels (juce::jlimit (1, 2, source.getNumChannels()))
{
    const auto n = buffer.getNumSamples();
    cumulativePower.assign ((size_t) n + 1, 0.0);
    Loudness::OfflineScanner scanner (sampleRate, numChannels);
    constexpr int chunk = 8192;
    std::vector<double> powers ((size_t) chunk);
    for (int pos = 0; pos < n; pos += chunk)
    {
        const int len = juce::jmin (chunk, n - pos);
        scanner.process (buffer, pos, len, powers.data());
        for (int i = 0; i < len; ++i)
            cumulativePower[(size_t) (pos + i + 1)] = cumulativePower[(size_t) (pos + i)] + powers[(size_t) i];
    }
}

double Analyzer::meanPower (juce::int64 start, juce::int64 end) const
{
    if (end <= start)
        return 0.0;
    return (cumulativePower[(size_t) end] - cumulativePower[(size_t) start]) / (double) (end - start);
}

Levels Analyzer::levels (juce::int64 start, juce::int64 end, bool withBands) const
{
    Levels out;
    start = juce::jlimit ((juce::int64) 0, length(), start);
    end = juce::jlimit (start, length(), end);
    if (end <= start)
        return out;

    // ---- integrated / short-term（100msサブブロック。完全なものだけ＝規格どおり）----
    const auto subLen = (juce::int64) std::lround (Loudness::subBlockSeconds * sampleRate);
    std::vector<float> subPowers;
    for (auto pos = start; pos + subLen <= end; pos += subLen)
        subPowers.push_back ((float) meanPower (pos, pos + subLen));
    out.lufs = Loudness::computeIntegratedLufs (subPowers);
    if ((int) subPowers.size() >= Loudness::shortTermSubBlocks)
    {
        double best = -1.0;
        double window = 0.0;
        for (size_t i = 0; i < subPowers.size(); ++i)
        {
            window += subPowers[i];
            if (i >= (size_t) Loudness::shortTermSubBlocks)
                window -= subPowers[i - (size_t) Loudness::shortTermSubBlocks];
            if (i + 1 >= (size_t) Loudness::shortTermSubBlocks)
                best = juce::jmax (best, window / Loudness::shortTermSubBlocks);
        }
        if (best > 0.0)
            out.shortTermMaxLufs = Loudness::energyToLufs (best);
    }

    // ---- トゥルーピーク（範囲の頭から走査し直す。端の補間の差は無視できる）----
    {
        Loudness::OfflineScanner scanner (sampleRate, numChannels);
        constexpr int chunk = 8192;
        for (auto pos = start; pos < end; pos += chunk)
            scanner.process (buffer, (int) pos, (int) juce::jmin ((juce::int64) chunk, end - pos), nullptr);
        const double tp = (double) scanner.finish();
        if (tp * tp > silentPower)
            out.truePeakDb = 20.0 * std::log10 (tp);
    }

    out.stereo = numChannels >= 2;
    if (! withBands)
        return out;

    // ---- 帯域（Hann窓の平均パワースペクトル。パーセバルの定理で補正して、帯域ごとの
    //      平均二乗＝RMSの二乗にする。L/R はパワーの平均）----
    if (end - start >= fftSize)
    {
        juce::dsp::FFT fft (fftOrder);
        std::vector<float> window ((size_t) fftSize);
        double windowSq = 0.0;
        for (int i = 0; i < fftSize; ++i)
        {
            window[(size_t) i] = 0.5f - 0.5f * std::cos (juce::MathConstants<float>::twoPi * (float) i / (float) fftSize);
            windowSq += (double) window[(size_t) i] * window[(size_t) i];
        }
        std::vector<double> binPower ((size_t) fftSize / 2 + 1, 0.0);
        std::vector<float> data ((size_t) fftSize * 2);
        int frames = 0;
        for (auto pos = start; pos + fftSize <= end; pos += fftHop)
        {
            for (int ch = 0; ch < numChannels; ++ch)
            {
                const float* src = buffer.getReadPointer (ch, (int) pos);
                std::fill (data.begin(), data.end(), 0.0f);
                for (int i = 0; i < fftSize; ++i)
                    data[(size_t) i] = src[i] * window[(size_t) i];
                fft.performFrequencyOnlyForwardTransform (data.data(), true);
                for (int k = 0; k <= fftSize / 2; ++k)
                {
                    const double mag = data[(size_t) k];
                    const double oneSided = (k == 0 || k == fftSize / 2) ? 1.0 : 2.0;
                    binPower[(size_t) k] += oneSided * mag * mag / ((double) fftSize * windowSq);
                }
            }
            ++frames;
        }
        const double norm = 1.0 / (double) (frames * numChannels);
        for (int b = 0; b < numBands; ++b)
        {
            double power = 0.0;
            for (int k = 0; k <= fftSize / 2; ++k)
            {
                const double hz = (double) k * sampleRate / (double) fftSize;
                if (hz >= bands[b].loHz && hz < bands[b].hiHz)
                    power += binPower[(size_t) k];
            }
            out.bandsDb[b] = toDb (power * norm);
        }
    }

    // ---- ステレオ ----
    if (out.stereo)
    {
        const float* l = buffer.getReadPointer (0);
        const float* r = buffer.getReadPointer (1);
        double ll = 0.0, rr = 0.0, lr = 0.0, mm = 0.0, ss = 0.0;
        for (auto i = start; i < end; ++i)
        {
            const double a = l[i], b = r[i];
            ll += a * a;
            rr += b * b;
            lr += a * b;
            const double m = 0.5 * (a + b), s = 0.5 * (a - b);
            mm += m * m;
            ss += s * s;
        }
        const auto n = (double) (end - start);
        if (ll / n > silentPower && rr / n > silentPower)
            out.correlation = lr / std::sqrt (ll * rr);
        if ((mm + ss) / n > silentPower)
        {
            // 片方が完全に0でも有限の値にする（±120dB で頭打ち）
            const double eps = 1.0e-12 * (mm + ss);
            out.sideToMidDb = 10.0 * std::log10 ((ss + eps) / (mm + eps));
        }
    }
    return out;
}

std::optional<LimiterStats> Analyzer::limiter (const std::vector<LimiterBlock>& blocks,
                                               juce::int64 start, juce::int64 end) const
{
    LimiterStats stats;
    bool any = false;
    double sum = 0.0, gatedLength = 0.0; // 長さで重み付け（曲末フェードの境界・flush のブロックは短い）
    for (const auto& block : blocks)
    {
        const auto bStart = juce::jmax (block.fileStart, start);
        const auto bEnd = juce::jmin (block.fileStart + block.length, end);
        if (bEnd <= bStart)
            continue;
        any = true;
        stats.maxDb = juce::jmax (stats.maxDb, (double) block.grDb);
        const auto s = juce::jlimit ((juce::int64) 0, length(), block.fileStart);
        const auto e = juce::jlimit (s, length(), block.fileStart + block.length);
        if (e > s && Loudness::energyToLufs (meanPower (s, e)) > Loudness::absoluteGateLufs)
        {
            sum += (double) block.grDb * (double) (bEnd - bStart); // 重みは範囲と重なる長さ
            gatedLength += (double) (bEnd - bStart);
        }
    }
    if (! any)
        return std::nullopt;
    if (gatedLength > 0.0)
        stats.meanDb = sum / gatedLength;
    return stats;
}

juce::var number (const std::optional<double>& value, int decimals)
{
    if (! value.has_value() || ! std::isfinite (*value))
        return {};
    const double scale = std::pow (10.0, decimals);
    return std::round (*value * scale) / scale;
}

juce::var toVar (const Levels& levels, bool withBands)
{
    auto* obj = new juce::DynamicObject();
    obj->setProperty ("lufs", number (levels.lufs));
    obj->setProperty ("shortTermMaxLufs", number (levels.shortTermMaxLufs));
    obj->setProperty ("truePeakDb", number (levels.truePeakDb));
    if (withBands)
    {
        auto* bandObj = new juce::DynamicObject();
        for (int b = 0; b < numBands; ++b)
            bandObj->setProperty (bands[b].key, number (levels.bandsDb[b]));
        obj->setProperty ("bandsDb", juce::var (bandObj));
        if (levels.stereo)
        {
            auto* stereoObj = new juce::DynamicObject();
            stereoObj->setProperty ("correlation", number (levels.correlation, 3));
            stereoObj->setProperty ("sideToMidDb", number (levels.sideToMidDb));
            obj->setProperty ("stereo", juce::var (stereoObj));
        }
        else
        {
            obj->setProperty ("stereo", juce::var());
        }
    }
    return juce::var (obj);
}

juce::var toVar (const std::optional<LimiterStats>& stats)
{
    if (! stats.has_value())
        return {};
    auto* obj = new juce::DynamicObject();
    obj->setProperty ("max", number (stats->maxDb));
    obj->setProperty ("mean", number (stats->meanDb));
    return juce::var (obj);
}
} // namespace MixMeasure
