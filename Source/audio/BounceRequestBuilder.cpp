#include "BounceRequestBuilder.h"

#include <cmath>

#include "../shared/Ppq.h"
#include "../shared/Project.h"
#include "../shared/SynthBank.h"

namespace BounceRequestBuilder
{
void fillBusesAndMaster (const Project& project, BounceRenderer::Request& request)
{
    for (int b = 0; b < numSendBuses; ++b)
    {
        request.busGain[b] = project.busParams[b]->gain.load();
        request.busMute[b] = project.busParams[b]->mute.load();
    }
    request.busReverb[0] = Reverb::load (project.busParams[0]->reverb);
    request.busReverb[1] = Reverb::load (project.busParams[1]->reverb);
    request.busDelay = Delay::load (project.busParams[2]->delay);
    request.masterGain = project.masterParams->gain.load();
    request.limiter = Limiter::load (project.masterParams->limiter);
}

Status buildFullMix (Project& project, SynthBank& synthBank, double sampleRate, double bpm,
                     const Options& options, BounceRenderer::Request& request, juce::String& error)
{
    const double sr = sampleRate;
    request.sampleRate = sr;
    request.bpm = bpm;

    // バス・Masterも開始時の値をプレーン値へ固定する（トラックのmute/solo/gainと同じ扱い）
    fillBusesAndMaster (project, request);

    // 開始時点のmute/solo/gainをプレーン値へ固定する（共有atomicのTrackParamsはワーカーへ渡さない。
    // 保存ダイアログ表示中に変えられた値もここで確定する）
    bool anySolo = false;
    for (auto& track : project.tracks)
        anySolo = anySolo || track.params->solo.load();

    const double tps = Ppq::ticksPerSample (request.bpm, sr);
    // クリップ参照とノートのフラット化を再利用（synthは空のまま）。エンジンへは渡さないので
    // MIDI世代は進めない（進めると、この後のリージョンゲイン調整でエンジンが世代変更と誤認して
    // 鳴っているMIDIを消音＋再発音してしまう）
    auto snapshot = project.buildSnapshot (Project::SnapshotChange::offlineRender);
    juce::int64 endSample = 0;

    for (size_t i = 0; i < snapshot->tracks.size() && i < project.tracks.size(); ++i)
    {
        auto& model = project.tracks[i];
        auto& params = *model.params;
        const bool audible = ! params.mute.load() && (! anySolo || params.solo.load());
        const float gain = params.gain.load();
        if (! audible || gain <= 0.0f)
            continue; // 非可聴トラックはリクエストに入れない（RTのprocessと同じ規則）

        BounceRenderer::TrackRender trackRender;
        trackRender.projectIndex = (int) i;
        trackRender.trackId = model.id;
        trackRender.name = model.name;
        trackRender.gain = gain;
        trackRender.pan = params.pan.load();
        for (int b = 0; b < numSendBuses; ++b)
            trackRender.sends[b] = params.sends[b].load();
        trackRender.loadFxFrom (params); // EQ/Comp/Sat/Lo-fi（個別コピーは漏れ事故のため禁止）
        trackRender.clips = std::move (snapshot->tracks[i].clips);
        trackRender.notes = std::move (snapshot->tracks[i].notes);

        // 終端 = 最後のクリップ終端 / MIDIリージョン終端。リージョンは最後のノートの後の
        // 余白も範囲に含めるため、ノート終端でなくモデル側のリージョン境界から算出する
        // （スナップショットには境界情報が残らない）。ミュートリージョンは含めない。
        // ループはここに効く: オーディオは展開済みのクリップ実体から取れるが、MIDIは
        // モデル側から算出するので totalLengthPpq（ループ終端）を見ないと本体終端で切れる
        for (auto& clip : trackRender.clips)
            endSample = juce::jmax (endSample, clip.startSample + clip.lengthSamples);
        if (model.type == TrackType::midi)
            for (auto& region : model.midiRegions)
                if (! region.muted)
                    endSample = juce::jmax (endSample, (juce::int64) std::llround (
                                                (double) (region.startPpq + region.totalLengthPpq()) / tps));

        // 固定モード（One Shot）のサンプルはノート長でもリージョン長でもなく「サンプル全長」鳴る。
        // テールの上限（5秒・-60dB打ち切り）に依存させず、範囲自体を末尾まで延ばす
        // （サイクルON時はこの後で範囲を上書きするので、指定範囲どおりに切れる）
        endSample = juce::jmax (endSample, BounceRenderer::oneShotEndSample (model, trackRender.notes,
                                                                            request.bpm, sr));

        // ノートも音声もないトラックはレンダリング対象にしない（終端への寄与は上で済んでいる。
        // ノートのないリージョンだけのプロジェクトはリージョン終端までの無音が書き出される）
        if (trackRender.clips.empty() && trackRender.notes.empty())
            continue;

        if (model.type == TrackType::midi)
        {
            // RT側の共有インスタンスとはprocessBlockが並走するため共有不可。専用に生成する
            trackRender.synth = synthBank.createIndependent (model, sr, BounceRenderer::renderBlockSize);
            if (trackRender.synth == nullptr)
            {
                error = synthBank.takeCreateErrors().joinIntoString ("\n");
                return Status::synthFailed;
            }
        }

        request.tracks.push_back (std::move (trackRender));
    }

    // テール（MIDIの余韻・EQ等のリングアウトを-60dB打ち切りまで書く）の要否は Request 側の
    // 共通判定に任せる（BounceRenderer::trackWantsTail。テストも同じ入口を通る）。
    // サイクル書き出し・曲末フェードは後段で wantTail=false に上書きされ厳密長のまま
    request.resolveWantTail();

    if (endSample <= 0)
    {
        bool hasContent = false;
        for (const auto& track : project.tracks)
            hasContent = hasContent || ! track.clips.empty() || ! track.midiRegions.empty();
        return hasContent ? Status::allSilent : Status::noContent;
    }
    request.endSample = endSample;

    // 曲末フェード。位置は16分音符単位のまま渡し、サンプル換算はレンダラ側が SongFade で行う
    request.fadeOutStartSixteenths = project.fadeOutStartSixteenths;
    request.fadeOutEndSixteenths = project.fadeOutEndSixteenths;

    // サイクルON時はその範囲を書き出す（Logicのサイクル書き出しと同じ）。
    // ループ素材用途なのでMIDIがあってもテールを付けず、出力長＝範囲サンプル長ちょうどにする
    if (options.honorCycle && project.cycleEnabled && project.hasCycleRange())
    {
        const double sixteenthLen = sr * 60.0 / request.bpm / 4.0;
        request.startSample = (juce::int64) std::llround ((double) project.cycleStartSixteenths * sixteenthLen);
        request.endSample = (juce::int64) std::llround ((double) project.cycleEndSixteenths * sixteenthLen);
        request.wantTail = false;
    }
    else
    {
        // 曲末フェードの終端＝曲そのものの終端。終端の置き換えとテールの落とし方は
        // Request 側に閉じてある（テスト可能にするため。規則はそちらのコメント参照）
        request.applySongFadeToRange();
    }
    return Status::ok;
}
} // namespace BounceRequestBuilder
