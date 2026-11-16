#include "MixValues.h"

MixValues MixValues::capture (const Project& project)
{
    MixValues values;
    values.tracks.reserve (project.tracks.size());
    for (const auto& track : project.tracks)
    {
        const auto& p = *track.params;
        TrackValues t;
        t.trackId = track.id;
        t.gain = p.gain.load();
        t.pan = p.pan.load();
        for (int b = 0; b < numSendBuses; ++b)
            t.sends[b] = p.sends[b].load();
        t.mute = p.mute.load();
        t.eqEnabled = p.eqEnabled.load();
        t.compEnabled = p.compEnabled.load();
        t.satEnabled = p.satEnabled.load();
        t.lofiEnabled = p.lofiEnabled.load();
        t.eq = Eq::loadAll (p.eqBands);
        t.comp = Comp::load (p.comp);
        t.sat = Sat::load (p.sat);
        t.lofi = Lofi::load (p.lofi);
        values.tracks.push_back (t);
    }
    for (int b = 0; b < numSendBuses; ++b)
    {
        const auto& p = *project.busParams[b];
        values.buses[b].gain = p.gain.load();
        values.buses[b].mute = p.mute.load();
        values.buses[b].reverb = Reverb::load (p.reverb);
        values.buses[b].delay = Delay::load (p.delay);
    }
    values.masterGain = project.masterParams->gain.load();
    values.limiter = Limiter::load (project.masterParams->limiter);
    return values;
}

void MixValues::apply (Project& project) const
{
    for (const auto& t : tracks)
    {
        auto it = std::find_if (project.tracks.begin(), project.tracks.end(),
                                [&t] (const Track& track) { return track.id == t.trackId; });
        if (it == project.tracks.end() || it->params == nullptr)
            continue;
        auto& p = *it->params;
        // 値域は読み込み・UIと同じ規則で通す（取り込んだ値が範囲外のまま鳴らないように）
        p.gain.store (juce::jlimit (0.0f, 1.0f, t.gain));
        p.pan.store (juce::jlimit (-1.0f, 1.0f, t.pan));
        for (int b = 0; b < numSendBuses; ++b)
            p.sends[b].store (juce::jlimit (0.0f, 1.0f, t.sends[b]));
        p.mute.store (t.mute);
        p.eqEnabled.store (t.eqEnabled);
        p.compEnabled.store (t.compEnabled);
        p.satEnabled.store (t.satEnabled);
        p.lofiEnabled.store (t.lofiEnabled);
        for (int i = 0; i < Eq::numBands; ++i)
            Eq::store (p.eqBands[i], Eq::normalized (i, t.eq[(size_t) i]));
        Comp::store (p.comp, Comp::normalized (t.comp));
        Sat::store (p.sat, Sat::normalized (t.sat));
        Lofi::store (p.lofi, Lofi::normalized (t.lofi));
    }
    for (int b = 0; b < numSendBuses; ++b)
    {
        auto& p = *project.busParams[b];
        p.gain.store (juce::jlimit (0.0f, 1.0f, buses[b].gain));
        p.mute.store (buses[b].mute);
        Reverb::store (p.reverb, Reverb::normalized (buses[b].reverb, Reverb::defaultsForBus (b)));
        Delay::store (p.delay, Delay::normalized (buses[b].delay));
    }
    project.masterParams->gain.store (juce::jlimit (0.0f, 1.0f, masterGain));
    Limiter::store (project.masterParams->limiter, Limiter::normalized (limiter));
}
