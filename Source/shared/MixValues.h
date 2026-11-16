#pragma once

#include <vector>

#include "Project.h"

// ミキサーの値（トラックの TrackParams・バス・Master の atomic 値）のプレーンなスナップショット。
// メッセージスレッド専用。
//
// 通常の undo はミキサー値を持たない（UndoStack.h 冒頭。TrackParams は全 state で共有）。
// 外部変更の読み込みの1件だけがこれを持ち、⌘Z / ⇧⌘Z で「AI案」と「元の版」の音量・パン・センド・
// ミュート・FX を往復させる（設計: docs/plans/2026-11-16-1106-external-reload.md）。
// solo は入れない（「今どう聴くか」の状態。聴き比べで動かさない）
struct MixValues
{
    struct TrackValues
    {
        juce::uint64 trackId = 0;
        float gain = 0.8f;
        float pan = 0.0f;
        float sends[numSendBuses] {};
        bool mute = false;
        bool eqEnabled = true;
        bool compEnabled = false;
        bool satEnabled = true;
        bool lofiEnabled = true;
        Eq::Values eq = Eq::defaultValues();
        Comp::Values comp;
        Sat::Values sat;
        Lofi::Values lofi;
    };

    struct BusValues
    {
        float gain = 1.0f;
        bool mute = false;
        Reverb::Values reverb;
        Delay::Values delay;
    };

    std::vector<TrackValues> tracks;
    BusValues buses[numSendBuses];
    float masterGain = 1.0f;
    Limiter::Values limiter;

    static MixValues capture (const Project& project);

    // トラックは id で突き合わせて書き込む（project に無い id は飛ばす）。バス・Master は常に書き込む。
    // solo とメーター・DSP の実行状態には触らない（TrackParams を作り直さないので EQ の履歴や
    // コンプのエンベロープも途切れない）
    void apply (Project& project) const;
};
