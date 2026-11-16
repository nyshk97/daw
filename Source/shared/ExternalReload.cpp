#include "ExternalReload.h"

#include "MixValues.h"

namespace ExternalReload
{
PreAction beforeLoad (bool textEqualsBaseline, bool mustDefer)
{
    if (textEqualsBaseline)
        return PreAction::ignoreOwn;
    if (mustDefer)
        return PreAction::defer;
    return PreAction::proceed;
}

Action afterLoad (bool loadOk, juce::int64 loadedDigest, juce::int64 currentDigest,
                  bool currentIsKnown, bool userRequested)
{
    if (! loadOk)
        return Action::invalid;
    if (loadedDigest == currentDigest)
        return Action::same;
    if (currentIsKnown || userRequested)
        return Action::reload;
    return Action::block;
}

bool sampleRateConflicts (double current, double loaded)
{
    return current > 0.0 && loaded > 0.0 && ! juce::approximatelyEqual (current, loaded);
}

juce::String invalidReason (bool projectLoaded, const Project::LoadIssues& issues, bool sampleRateConflict)
{
    if (! projectLoaded)
        return "parse";
    if (issues.missingWav > 0 || issues.missingSample > 0)
        return "missing_wav";
    if (issues.badRange > 0)
        return "bad_range";
    if (sampleRateConflict)
        return "sample_rate";
    return {};
}

juce::String mergeMemo (const juce::String& current, const juce::String& baseMemo, const juce::String& fileMemo)
{
    return current == baseMemo ? fileMemo : current;
}

namespace
{
bool sameNotes (const std::vector<MidiNote>& a, const std::vector<MidiNote>& b)
{
    if (a.size() != b.size())
        return false;
    for (size_t i = 0; i < a.size(); ++i)
        if (a[i].id != b[i].id || a[i].pitch != b[i].pitch || a[i].startPpq != b[i].startPpq
            || a[i].lengthPpq != b[i].lengthPpq || a[i].velocity != b[i].velocity)
            return false;
    return true;
}

bool sameMidi (const Track& a, const Track& b)
{
    if (a.instrument != b.instrument || a.gmProgram != b.gmProgram || a.drums != b.drums
        || a.drumPitch != b.drumPitch || a.sampleFile != b.sampleFile
        || a.samplePitchFollow != b.samplePitchFollow || a.sampleMono != b.sampleMono
        || a.sampleRootNote != b.sampleRootNote || ! juce::exactlyEqual (a.sampleGain, b.sampleGain)
        || a.sampleStartOffset != b.sampleStartOffset
        || ! juce::exactlyEqual (a.sampleSourceRate, b.sampleSourceRate)
        || a.midiRegions.size() != b.midiRegions.size())
        return false;
    for (size_t i = 0; i < a.midiRegions.size(); ++i)
    {
        const auto& ra = a.midiRegions[i];
        const auto& rb = b.midiRegions[i];
        if (ra.id != rb.id || ra.startPpq != rb.startPpq || ra.lengthPpq != rb.lengthPpq
            || ra.muted != rb.muted || ra.loopCount != rb.loopCount || ! sameNotes (ra.notes, rb.notes))
            return false;
    }
    return true;
}

// gain・フェード・表示名以外が同じか
bool sameClipsExceptGainAndFades (const Track& a, const Track& b)
{
    if (a.clips.size() != b.clips.size())
        return false;
    for (size_t i = 0; i < a.clips.size(); ++i)
    {
        const auto& ca = a.clips[i];
        const auto& cb = b.clips[i];
        if (ca.id != cb.id || ca.fileName != cb.fileName || ca.startSample != cb.startSample
            || ca.offsetSamples != cb.offsetSamples || ca.lengthSamples != cb.lengthSamples
            || ca.muted != cb.muted || ca.loopCount != cb.loopCount
            || ca.transposeSemitones != cb.transposeSemitones
            || ! juce::exactlyEqual (ca.stretchRatio, cb.stretchRatio)
            || ca.renderDomainOffset != cb.renderDomainOffset || ca.renderDomainLength != cb.renderDomainLength
            || ca.pitchCorrection.has_value() != cb.pitchCorrection.has_value())
            return false;
        if (ca.pitchCorrection.has_value()
            && (! (ca.pitchCorrection->digest() == cb.pitchCorrection->digest())
                || ! (ca.pitchCorrection->curveDigest == cb.pitchCorrection->curveDigest)))
            return false;
    }
    return true;
}
} // namespace

UndoStack::EditKind classifyKind (const std::vector<Track>& before, double beforeBpm,
                                  const std::vector<Track>& after, double afterBpm)
{
    if (! juce::exactlyEqual (beforeBpm, afterBpm) || before.size() != after.size())
        return UndoStack::EditKind::structure;
    for (size_t i = 0; i < before.size(); ++i)
    {
        const auto& a = before[i];
        const auto& b = after[i];
        if (a.id != b.id || a.type != b.type)
            return UndoStack::EditKind::structure;
        if (a.type == TrackType::midi ? ! sameMidi (a, b) : ! sameClipsExceptGainAndFades (a, b))
            return UndoStack::EditKind::structure;
    }
    return UndoStack::EditKind::clipValue;
}

Project::LoadReuse collectReuse (const Project& project)
{
    Project::LoadReuse reuse;
    for (const auto& track : project.tracks)
    {
        for (const auto& clip : track.clips)
        {
            if (clip.audio != nullptr && clip.fileName.isNotEmpty())
                reuse.wavs.emplace (clip.fileName, clip.audio);
            if (clip.pitchCorrection.has_value() && clip.pitchCurve != nullptr)
                reuse.curves.emplace (clip.pitchCorrection->curveDigest, clip.pitchCurve);
        }
        if (track.sampleAudio != nullptr && track.sampleFile.isNotEmpty())
            reuse.samples.emplace (track.sampleFile,
                                   Project::LoadReuse::Sample { track.sampleAudio, track.sampleSourceRate,
                                                                track.samplePeakCache });
    }
    return reuse;
}

UndoStack::EditKind apply (Project& project, Project& loaded, UndoStack& undo, const juce::String& baseMemo)
{
    // 1. 前の版（反映する前に取る。TrackParams は共有なので、後で取るとミキサー値が新しい値になる）
    auto before = UndoStack::captureBefore (project);
    const auto kind = classifyKind (project.tracks, project.bpm, loaded.tracks, loaded.bpm);

    // 2. 反映。ファイルの値（読み込んだ TrackParams の値）を先に取っておき、既存の TrackParams へ書き込む
    const auto fileMix = MixValues::capture (loaded);
    for (auto& track : loaded.tracks)
    {
        const auto existing = std::find_if (project.tracks.begin(), project.tracks.end(),
                                            [&track] (const Track& t) { return t.id == track.id; });
        if (existing != project.tracks.end() && existing->params != nullptr)
            track.params = existing->params; // solo を含めて既存のまま（値は下の apply で書く）
        else
            track.params->solo.store (false); // 新しいトラックは聴き比べの状態を持ち込まない
    }
    project.tracks = std::move (loaded.tracks);
    fileMix.apply (project); // solo には触らない

    project.markers = std::move (loaded.markers);
    project.fadeOutStartSixteenths = loaded.fadeOutStartSixteenths;
    project.fadeOutEndSixteenths = loaded.fadeOutEndSixteenths;
    project.bpm = loaded.bpm;
    project.key = loaded.key;
    project.loopAnchor = loaded.loopAnchor;
    project.memo = mergeMemo (project.memo, baseMemo, loaded.memo); // LaLa で書きかけのメモは残す
    if (project.sampleRate <= 0.0 && loaded.sampleRate > 0.0)
        project.sampleRate = loaded.sampleRate; // 開いたときと同じ（食い違いは呼び出し側が invalid にする）
    project.raiseNextId (loaded.peekNextId());
    // サイクルは LaLa の値のまま（「今どう聴くか」の状態）

    // 3. 積む
    undo.pushExternal (std::move (before), kind);
    return kind;
}

// ---- FileWatch ----

FileWatch::Stat FileWatch::statOf (const juce::File& file)
{
    Stat stat;
    stat.exists = file.existsAsFile();
    if (stat.exists)
    {
        stat.modifiedMs = file.getLastModificationTime().toMilliseconds();
        stat.size = file.getSize();
    }
    return stat;
}

void FileWatch::setBaseline (const juce::String& text, Stat stat)
{
    baselineText = text;
    hasBaseline = true;
    lastSeen = stat;
    lastJudged = stat;
    rejudge = false;
}

bool FileWatch::poll (Stat stat, juce::int64 nowMs)
{
    if (stat != lastSeen)
    {
        lastSeen = stat;
        lastChangeMs = nowMs; // 動いている間は待つ（書き込み途中を読まない）
        return false;
    }
    if (nowMs - lastChangeMs < settleMs)
        return false;
    if (rejudge)
    {
        rejudge = false;
        return true;
    }
    return stat != lastJudged;
}

// ---- WavGcGuard ----

namespace
{
juce::StringArray listGcTargets (const juce::File& dir)
{
    juce::StringArray names;
    for (const char* pattern : { "clip-*.wav", "instr-*.wav" }) // Project::save の GC と同じ対象
        for (auto& file : dir.findChildFiles (juce::File::findFiles, false, pattern))
            names.add (file.getFileName());
    return names;
}
} // namespace

void WavGcGuard::noteExisting (const juce::File& dir)
{
    for (auto& name : listGcTargets (dir))
        existingAtStart.insert (name);
}

void WavGcGuard::noteReferenced (const Project& project)
{
    for (const auto& track : project.tracks)
    {
        for (const auto& clip : track.clips)
            if (clip.fileName.isNotEmpty())
                everReferenced.insert (clip.fileName);
        if (track.sampleFile.isNotEmpty())
            everReferenced.insert (track.sampleFile);
    }
}

void WavGcGuard::noteReferenced (const juce::StringArray& fileNames)
{
    for (auto& name : fileNames)
        everReferenced.insert (name);
}

juce::StringArray WavGcGuard::protectedFiles (const juce::File& dir) const
{
    juce::StringArray result;
    for (auto& name : listGcTargets (dir))
        if (existingAtStart.count (name) == 0 && everReferenced.count (name) == 0)
            result.add (name);
    return result;
}
} // namespace ExternalReload
