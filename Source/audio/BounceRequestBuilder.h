#pragma once

#include "BounceRenderer.h"

class Project;
class SynthBank;

// ⌘B（曲全体の書き出し）の Request を Project から組み立てる。アプリ（MainComponent::beginBounce）と
// 画面なしの書き出し（daw_cli）が同じ組み立てを通る＝組み立てに由来する「アプリで聴いた音と
// CLI で測った音のずれ」が起きない。
// plan: docs/plans/2026-11-16-0907-headless-render-measure.md
//
// 移調・伸縮・ピッチ補正の再計算は組み立ての外（呼び出し側が済ませてから呼ぶ）。アプリは
// 再計算中なら「鳴っている音」で書き出し、CLI は済むまで待つ（plan の「決めたこと2」）。
namespace BounceRequestBuilder
{
enum class Status
{
    ok,
    noContent,   // クリップもリージョンも1つも無い
    allSilent,   // 中身はあるが、ミュート・solo・フェーダー0・ミュートされたリージョンで鳴るものが無い
    synthFailed, // ソフトウェア音源を作れなかった（詳細は error）
};

struct Options
{
    // サイクルONならその範囲を書き出す（アプリの⌘B）。daw_cli は false: サイクルは繰り返し聴く
    // ための一時的な状態で、残っていると「曲全体」が黙って短くなるため（plan の決定表）
    bool honorCycle = true;
};

// バス・Master の値を開始時点のプレーン値へ固定する（⌘B・⌘E 共通）
void fillBusesAndMaster (const Project& project, BounceRenderer::Request& request);

// sampleRate / bpm は呼び出し側が解決した値（アプリは transport、CLI は project.json）。
// targetFile・extras は触らない（呼び出し側が詰める）。ok 以外のとき request の中身は使わないこと
Status buildFullMix (Project& project, SynthBank& synthBank, double sampleRate, double bpm,
                     const Options& options, BounceRenderer::Request& request, juce::String& error);
} // namespace BounceRequestBuilder
