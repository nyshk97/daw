#include "HeadlessRender.h"

#include <cmath>

#include "../shared/ClipDomains.h"
#include "../shared/MixMeasure.h"
#include "../shared/Project.h"
#include "../shared/SynthBank.h"
#include "BounceRequestBuilder.h"
#include "RenderCache.h"

namespace HeadlessRender
{
namespace
{
juce::String jp (const char* text) { return juce::String::fromUTF8 (text); }

constexpr const char* busFileNames[numSendBuses] = { "bus-reverb-a.wav", "bus-reverb-b.wav", "bus-delay.wav" };

double clampedBpm (const Project& project) { return juce::jlimit (20.0, 400.0, project.bpm); }

double samplesPerBeat (const Project& project, double sampleRate)
{
    return sampleRate * 60.0 / clampedBpm (project);
}

bool readWav (const juce::File& file, juce::AudioBuffer<float>& out, double& sampleRate, juce::String& error)
{
    juce::AudioFormatManager manager;
    manager.registerBasicFormats();
    std::unique_ptr<juce::AudioFormatReader> reader (manager.createReaderFor (file));
    if (reader == nullptr || reader->sampleRate <= 0.0)
    {
        error = jp (u8"音声ファイルを読めませんでした: ") + file.getFullPathName();
        return false;
    }
    const int channels = juce::jlimit (1, 2, (int) reader->numChannels);
    if (reader->lengthInSamples > (juce::int64) std::numeric_limits<int>::max())
    {
        error = jp (u8"音声ファイルが長すぎます: ") + file.getFullPathName();
        return false;
    }
    out.setSize (channels, (int) reader->lengthInSamples);
    if (! reader->read (&out, 0, (int) reader->lengthInSamples, 0, true, channels > 1))
    {
        error = jp (u8"音声ファイルを読めませんでした: ") + file.getFullPathName();
        return false;
    }
    sampleRate = reader->sampleRate;
    return true;
}
} // namespace

bool prepareClipDomains (Project& project, double sampleRate, int timeoutMs, juce::String& error)
{
    ClipDomains::reconcile (project, sampleRate);

    juce::StringArray failed;
    RenderCache cache; // failed より後に宣言＝先に壊れる（コールバックが failed を参照するため）
    cache.collectRequests = [&]
    {
        bool attached = false;
        return ClipDomains::collectRequests (
            project, sampleRate, [&cache] (const RenderFingerprint& fp) { return cache.lookup (fp); }, attached);
    };
    cache.onRenderReady = [&] (const std::shared_ptr<const RenderedDomain>& domain)
    { ClipDomains::attachRenderResult (project, sampleRate, domain); };
    // アプリと違い値を戻さない（rollbackFailedRequest を呼ぶと renderPending が解けて失敗を見逃す）
    cache.onRenderFailed = [&] (const RenderFingerprint& fingerprint)
    {
        for (const auto& track : project.tracks)
            for (const auto& clip : track.clips)
                if (clip.requestedFingerprint (sampleRate) == fingerprint)
                    failed.addIfNotAlreadyThere (track.name + " / "
                                                 + (clip.name.isNotEmpty() ? clip.name : clip.fileName));
    };

    cache.syncNow();
    const bool finished = cache.waitForRenders (timeoutMs);
    cache.drainCompletedNow();

    if (! failed.isEmpty())
    {
        error = jp (u8"移調・伸縮・ピッチ補正の再計算に失敗しました: ") + failed.joinIntoString (", ");
        return false;
    }
    const auto pending = ClipDomains::pendingRenderLabels (project, sampleRate);
    if (! finished || ! pending.isEmpty())
    {
        error = jp (u8"移調・伸縮・ピッチ補正の再計算が終わりませんでした: ")
                + (pending.isEmpty() ? jp (u8"（タイムアウト）") : pending.joinIntoString (", "));
        return false;
    }
    return true;
}

bool renderAll (Project& project, SynthBank& synthBank, const juce::File& workDir,
                const RenderOptions& options, RenderSet& out, juce::String& error)
{
    out = {};
    const double sr = project.sampleRate;
    if (sr <= 0.0)
    {
        error = jp (u8"サンプルレートが未確定のプロジェクトは書き出せません（project.jsonのsampleRateが0）");
        return false;
    }
    const double bpm = clampedBpm (project);

    BounceRenderer::Request request;
    BounceRequestBuilder::Options builderOptions;
    builderOptions.honorCycle = false; // サイクルは無視（plan の決定表）
    juce::String synthError;
    switch (BounceRequestBuilder::buildFullMix (project, synthBank, sr, bpm, builderOptions, request, synthError))
    {
        case BounceRequestBuilder::Status::ok: break;
        case BounceRequestBuilder::Status::noContent:
            error = jp (u8"書き出す内容がありません（クリップもリージョンもありません）");
            return false;
        case BounceRequestBuilder::Status::allSilent:
            error = jp (u8"鳴るものがありません（トラックのミュート・solo・フェーダー0・ミュートされたリージョンで、鳴るクリップ・ノートが1つも無い）");
            return false;
        case BounceRequestBuilder::Status::synthFailed:
            error = jp (u8"ソフトウェア音源を作成できませんでした: ") + synthError;
            return false;
    }

    if (! workDir.createDirectory())
    {
        error = jp (u8"作業フォルダを作れませんでした: ") + workDir.getFullPathName();
        return false;
    }
    out.mix = workDir.getChildFile ("mix-24bit.wav");
    out.mixFloat = workDir.getChildFile ("mix.wav");
    request.targetFile = out.mix;
    request.extras.masterFloat = out.mixFloat;
    request.extras.recordLimiterBlocks = true;
    if (options.preMaster)
    {
        out.preMaster = workDir.getChildFile ("pre-master.wav");
        request.extras.preMaster = out.preMaster;
    }
    if (options.stems)
    {
        request.extras.trackDry.resize (request.tracks.size());
        for (size_t i = 0; i < request.tracks.size(); ++i)
        {
            const auto& track = request.tracks[i];
            Stem stem;
            stem.kind = Stem::Kind::track;
            stem.name = track.name;
            stem.index = track.projectIndex + 1;
            stem.trackId = track.trackId;
            stem.fileName = "track-" + juce::String (stem.index).paddedLeft ('0', 2) + "-"
                            + juce::File::createLegalFileName (track.name) + ".wav";
            stem.file = workDir.getChildFile (stem.fileName);
            request.extras.trackDry[i] = stem.file;
            out.stems.push_back (stem);
        }
        for (int b = 0; b < numSendBuses; ++b)
        {
            if (! request.busSendActive (b)) // 鳴っているバス（センド>0のトラックがあり、ミュートでない）だけ
                continue;
            Stem stem;
            stem.kind = Stem::Kind::bus;
            stem.name = SendBuses::names[b];
            stem.busIndex = b;
            stem.fileName = busFileNames[b];
            stem.file = workDir.getChildFile (stem.fileName);
            request.extras.busReturn[b] = stem.file;
            out.stems.push_back (stem);
        }
    }

    juce::StringArray soloed;
    for (const auto& track : project.tracks)
        if (track.params->solo.load())
            soloed.add (track.name);
    if (! soloed.isEmpty())
        out.warnings.add ("solo active: " + soloed.joinIntoString (", ")
                          + jp (u8"（soloのトラックだけを書き出している）"));

    // 内蔵GM音源（AU）は破棄時にメッセージスレッドでの後片付けを待つ。最後の参照をワーカーが手放すと、
    // メッセージループを回していない CLI ではそこで止まる（アプリはループが回っているので起きない）。
    // ここで参照を持ち、書き出しが終わってからメッセージスレッド＝この関数の中で手放す
    std::vector<std::shared_ptr<SynthInstance>> keepSynthsAlive;
    for (const auto& track : request.tracks)
        if (track.synth != nullptr)
            keepSynthsAlive.push_back (track.synth);

    BounceRenderer renderer;
    renderer.start (std::move (request));
    while (renderer.status() == BounceRenderer::Status::running)
        juce::Thread::sleep (5);
    auto result = renderer.takeResult();
    if (result.status != BounceRenderer::Status::success)
    {
        error = result.errorMessage.isNotEmpty() ? result.errorMessage : jp (u8"書き出しに失敗しました");
        return false;
    }
    if ((options.stems || options.preMaster) && result.extraSamplesWritten != result.writtenSamples)
    {
        error = "internal: stem length " + juce::String (result.extraSamplesWritten)
                + " != mix length " + juce::String (result.writtenSamples);
        return false;
    }

    out.limiterBlocks = std::move (result.limiterBlocks);
    out.lengthSamples = result.writtenSamples;
    out.sampleRate = sr;
    out.bpm = bpm;
    out.scaled = result.scaled;
    if (result.scaled && result.peak > 0.0f)
    {
        out.scaledByDb = 20.0 * std::log10 (0.999 / (double) result.peak);
        out.warnings.add ("bounced mix (⌘B / render --out) scaled by " + juce::String (out.scaledByDb, 2) + " dB"
                          + jp (u8"（ピークが0dBFSを超えたので、⌘Bと同じく全体を縮めた。measureの数値は縮める前）"));
    }
    return true;
}

std::vector<Section> sections (const Project& project, double sampleRate, juce::int64 totalLength)
{
    std::vector<Section> out;
    if (project.markers.empty())
        return out;
    const double spb = samplesPerBeat (project, sampleRate);
    auto toSample = [&] (int beats)
    { return juce::jlimit ((juce::int64) 0, totalLength, (juce::int64) std::llround ((double) beats * spb)); };

    if (project.markers.front().startBeats > 0)
        out.push_back ({ "pre", 0, 0, toSample (project.markers.front().startBeats) });
    for (size_t i = 0; i < project.markers.size(); ++i)
    {
        const auto start = toSample (project.markers[i].startBeats);
        const auto end = i + 1 < project.markers.size() ? toSample (project.markers[i + 1].startBeats) : totalLength;
        out.push_back ({ SectionMarkers::displayName (project.markers, (int) i), project.markers[i].startBeats,
                         start, juce::jmax (start, end) });
    }
    return out;
}

bool resolveRange (const Project& project, double sampleRate, juce::int64 totalLength,
                   const juce::String& sectionName, const juce::String& barsSpec,
                   std::optional<Range>& out, juce::String& error)
{
    out.reset();
    if (sectionName.isEmpty() && barsSpec.isEmpty())
        return true;
    if (sectionName.isNotEmpty() && barsSpec.isNotEmpty())
    {
        error = jp (u8"--sectionと--barsは同時に指定できません");
        return false;
    }

    if (sectionName.isNotEmpty())
    {
        const auto list = sections (project, sampleRate, totalLength);
        juce::StringArray names;
        for (const auto& s : list)
        {
            if (s.name.equalsIgnoreCase (sectionName))
            {
                if (s.end <= s.start)
                {
                    error = jp (u8"セクションが曲の終わりより後ろにあります: ") + s.name;
                    return false;
                }
                out = Range { s.start, s.end };
                return true;
            }
            names.add (s.name);
        }
        error = list.empty() ? jp (u8"マーカーが無いので--sectionは使えません（--barsを使う）")
                             : jp (u8"セクションが見つかりません: ") + sectionName
                                   + jp (u8"（使える名前: ") + names.joinIntoString (", ") + jp (u8"）");
        return false;
    }

    // --bars a-b（1始まり・b も含む）または --bars a
    const auto trimmed = barsSpec.trim();
    const auto firstText = trimmed.upToFirstOccurrenceOf ("-", false, false).trim();
    const auto lastText = trimmed.containsChar ('-') ? trimmed.fromFirstOccurrenceOf ("-", false, false).trim() : firstText;
    const bool numeric = firstText.containsOnly ("0123456789") && lastText.containsOnly ("0123456789")
                         && firstText.isNotEmpty() && lastText.isNotEmpty();
    const int first = firstText.getIntValue(), last = lastText.getIntValue();
    if (! numeric || first < 1 || last < first)
    {
        error = jp (u8"--barsは「開始-終了」の小節番号で指定します（1始まり・終了も含む。例: 17-24）: ") + barsSpec;
        return false;
    }
    const double spb = samplesPerBeat (project, sampleRate);
    const auto start = (juce::int64) std::llround ((double) (first - 1) * 4.0 * spb);
    const auto end = juce::jmin (totalLength, (juce::int64) std::llround ((double) last * 4.0 * spb));
    if (start >= totalLength)
    {
        error = jp (u8"指定した小節が曲の終わりより後ろです: ") + barsSpec;
        return false;
    }
    out = Range { start, end };
    return true;
}

bool copyWav (const juce::File& src, const juce::File& dst, const std::optional<Range>& range, juce::String& error)
{
    juce::AudioFormatManager manager;
    manager.registerBasicFormats();
    std::unique_ptr<juce::AudioFormatReader> reader (manager.createReaderFor (src));
    if (reader == nullptr)
    {
        error = jp (u8"音声ファイルを読めませんでした: ") + src.getFullPathName();
        return false;
    }
    const auto total = reader->lengthInSamples;
    const auto start = range.has_value() ? juce::jlimit ((juce::int64) 0, total, range->start) : (juce::int64) 0;
    const auto end = range.has_value() ? juce::jlimit (start, total, range->end) : total;

    dst.getParentDirectory().createDirectory();
    const auto temp = dst.getSiblingFile ("." + dst.getFileName() + ".tmp");
    temp.deleteFile();
    {
        juce::WavAudioFormat wav;
        std::unique_ptr<juce::OutputStream> stream (temp.createOutputStream());
        auto writer = stream != nullptr
                          ? wav.createWriterFor (stream, juce::AudioFormatWriterOptions {}
                                                             .withSampleRate (reader->sampleRate)
                                                             .withNumChannels ((int) reader->numChannels)
                                                             .withBitsPerSample ((int) reader->bitsPerSample))
                          : nullptr;
        if (writer == nullptr)
        {
            error = jp (u8"書き出しファイルを作成できませんでした: ") + dst.getFullPathName();
            return false;
        }
        // 整数のまま読み書きする（float 経由だと 24bit の丸めで ±1LSB ずれる。float の WAV は
        // JUCE の約束どおり int 配列の中身が float のビット列になる＝どちらもビットそのまま運べる）
        constexpr int chunk = 65536;
        const int numChannels = (int) reader->numChannels;
        std::vector<std::vector<int>> data ((size_t) numChannels, std::vector<int> ((size_t) chunk));
        std::vector<int*> channels;
        for (auto& c : data)
            channels.push_back (c.data());
        channels.push_back (nullptr); // write() はゼロ終端の配列を受ける
        for (auto pos = start; pos < end; pos += chunk)
        {
            const int n = (int) juce::jmin ((juce::int64) chunk, end - pos);
            if (! reader->read (channels.data(), numChannels, pos, n, false)
                || ! writer->write (const_cast<const int**> (channels.data()), n))
            {
                error = jp (u8"書き出しに失敗しました: ") + dst.getFullPathName();
                return false;
            }
        }
    }
    dst.deleteFile();
    if (! temp.moveFileTo (dst))
    {
        error = jp (u8"書き出しファイルを置けませんでした: ") + dst.getFullPathName();
        return false;
    }
    return true;
}

juce::var measureProject (const Project& project, const RenderSet& set, const std::optional<Range>& range,
                          juce::String& error)
{
    juce::AudioBuffer<float> masterAudio;
    double fileRate = 0.0;
    if (! readWav (set.mixFloat, masterAudio, fileRate, error))
        return {};
    const double sr = set.sampleRate;
    const auto total = (juce::int64) masterAudio.getNumSamples();
    const auto r = range.value_or (Range { 0, total });

    auto* root = new juce::DynamicObject();
    root->setProperty ("schema", 1);

    auto* source = new juce::DynamicObject();
    source->setProperty ("kind", "project");
    source->setProperty ("path", project.directory.getFullPathName());
    source->setProperty ("bpm", set.bpm);
    source->setProperty ("sampleRate", sr);
    source->setProperty ("lengthSec", MixMeasure::number ((double) total / sr, 3));
    if (range.has_value())
    {
        auto* rangeObj = new juce::DynamicObject();
        rangeObj->setProperty ("startSec", MixMeasure::number ((double) r.start / sr, 3));
        rangeObj->setProperty ("endSec", MixMeasure::number ((double) r.end / sr, 3));
        source->setProperty ("range", juce::var (rangeObj));
    }
    root->setProperty ("source", juce::var (source));

    juce::Array<juce::var> warnings;
    for (const auto& w : set.warnings)
        warnings.add (w);
    root->setProperty ("warnings", warnings);

    // ---- master ----
    MixMeasure::Analyzer master (masterAudio, sr);
    const auto masterLevels = master.levels (r.start, r.end, true);
    auto masterVar = MixMeasure::toVar (masterLevels, true);
    if (auto* obj = masterVar.getDynamicObject())
    {
        std::optional<double> plr;
        if (masterLevels.truePeakDb.has_value() && masterLevels.lufs.has_value())
            plr = *masterLevels.truePeakDb - *masterLevels.lufs;
        obj->setProperty ("plrDb", MixMeasure::number (plr));
        std::vector<MixMeasure::LimiterBlock> blocks;
        blocks.reserve (set.limiterBlocks.size());
        for (const auto& b : set.limiterBlocks)
            blocks.push_back ({ b.fileStart, b.length, b.grDb });
        obj->setProperty ("limiterGrDb", MixMeasure::toVar (master.limiter (blocks, r.start, r.end)));
    }
    root->setProperty ("master", masterVar);

    // ---- sections（master を切り出して測る。範囲指定なら範囲に重なるものだけ・範囲で切る）----
    juce::Array<juce::var> sectionList;
    for (const auto& s : sections (project, sr, total))
    {
        const auto start = juce::jmax (s.start, r.start);
        const auto end = juce::jmin (s.end, r.end);
        if (end <= start)
            continue;
        const auto levels = master.levels (start, end, false);
        auto* obj = new juce::DynamicObject();
        obj->setProperty ("name", s.name);
        obj->setProperty ("startBar", s.startBeats / 4 + 1);
        obj->setProperty ("startBeat", s.startBeats % 4);
        obj->setProperty ("startSec", MixMeasure::number ((double) start / sr, 3));
        obj->setProperty ("endSec", MixMeasure::number ((double) end / sr, 3));
        obj->setProperty ("clipped", start != s.start || end != s.end);
        obj->setProperty ("lufs", MixMeasure::number (levels.lufs));
        obj->setProperty ("shortTermMaxLufs", MixMeasure::number (levels.shortTermMaxLufs));
        obj->setProperty ("truePeakDb", MixMeasure::number (levels.truePeakDb));
        sectionList.add (juce::var (obj));
    }
    root->setProperty ("sections", sectionList);

    // ---- stems（1本ずつ読んで測る＝メモリに全部は載せない）----
    juce::Array<juce::var> stemList;
    for (const auto& stem : set.stems)
    {
        juce::AudioBuffer<float> audio;
        double rate = 0.0;
        if (! readWav (stem.file, audio, rate, error))
            return {};
        MixMeasure::Analyzer analyzer (audio, sr);
        auto levelsVar = MixMeasure::toVar (analyzer.levels (r.start, r.end, true), true);
        auto* obj = new juce::DynamicObject();
        obj->setProperty ("name", stem.name);
        obj->setProperty ("kind", stem.kind == Stem::Kind::track ? "track" : "bus");
        if (stem.kind == Stem::Kind::track)
        {
            obj->setProperty ("index", stem.index);
            obj->setProperty ("trackId", (juce::int64) stem.trackId);
        }
        obj->setProperty ("file", stem.fileName);
        if (auto* levelsObj = levelsVar.getDynamicObject())
            for (const auto& prop : levelsObj->getProperties())
                if (prop.name.toString() != "shortTermMaxLufs") // ステムは全体のラウドネスとピーク・帯域・ステレオだけ
                    obj->setProperty (prop.name, prop.value);
        stemList.add (juce::var (obj));
    }
    root->setProperty ("stems", stemList);
    return juce::var (root);
}

juce::var measureWavFile (const juce::File& file, juce::String& error)
{
    juce::AudioBuffer<float> audio;
    double sr = 0.0;
    if (! readWav (file, audio, sr, error))
        return {};

    auto* root = new juce::DynamicObject();
    root->setProperty ("schema", 1);
    auto* source = new juce::DynamicObject();
    source->setProperty ("kind", "wav");
    source->setProperty ("path", file.getFullPathName());
    source->setProperty ("sampleRate", sr);
    source->setProperty ("channels", audio.getNumChannels());
    source->setProperty ("lengthSec", MixMeasure::number ((double) audio.getNumSamples() / sr, 3));
    root->setProperty ("source", juce::var (source));
    root->setProperty ("warnings", juce::Array<juce::var>());

    MixMeasure::Analyzer analyzer (audio, sr);
    const auto levels = analyzer.levels (0, analyzer.length(), true);
    auto masterVar = MixMeasure::toVar (levels, true);
    if (auto* obj = masterVar.getDynamicObject())
    {
        std::optional<double> plr;
        if (levels.truePeakDb.has_value() && levels.lufs.has_value())
            plr = *levels.truePeakDb - *levels.lufs;
        obj->setProperty ("plrDb", MixMeasure::number (plr));
        obj->setProperty ("limiterGrDb", juce::var()); // WAV には Limiter の記録が無い
    }
    root->setProperty ("master", masterVar);
    root->setProperty ("sections", juce::Array<juce::var>());
    root->setProperty ("stems", juce::Array<juce::var>());
    return juce::var (root);
}
} // namespace HeadlessRender
