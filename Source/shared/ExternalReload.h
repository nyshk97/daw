#pragma once

#include <set>

#include "Project.h"
#include "UndoStack.h"

// project.json の外部変更（AI が書き換えた等）を、起動中の LaLa が読み込み直すための判断ロジック。
// メッセージスレッド専用。UI（MainComponent）はここを呼ぶだけにする（daw_tests で固定するため）。
// 設計の真実の源: docs/plans/2026-11-16-1106-external-reload.md（決定表・項目ごとの扱い）
namespace ExternalReload
{
// ---- 読むか止めるかの判定 ----

// ファイルを読んだ直後（Project::load の前）の判定
enum class PreAction
{
    ignoreOwn, // LaLa が最後に読んだ・書いた文字列と同じ（自分の保存）
    defer,     // 録音中・メニューが開いている等。終わってから判定し直す
    proceed,   // 読んで判定に進む
};
PreAction beforeLoad (bool textEqualsBaseline, bool mustDefer);

// 読んだ後の判定
enum class Action
{
    invalid, // 読めない（JSON が壊れている・load 失敗・クリップを飛ばした・SR が食い違う）。読まない
    same,    // 読んだ中身が今の中身と同じ。基準だけ更新する
    reload,  // 読み込む（undo 1件）
    block,   // LaLa に「どのファイルの版にも無い手作業」がある。読まずに保留する
};
// currentIsKnown: 今の中身（Project::DigestScope::content）が、このセッションで LaLa が読んだ・保存した・
//   外から読み込んだ版のどれかと同じか（＝守るべき手作業が無い）
// userRequested: 保留のトーストを押した・保存の確認で「外の変更を読み込む」を選んだ（block を飛ばす）
Action afterLoad (bool loadOk, juce::int64 loadedDigest, juce::int64 currentDigest,
                  bool currentIsKnown, bool userRequested);

// サンプルレートの食い違い（両方確定済みで違う値）。LaLa が未確定（0）なら食い違わない（ファイルの値を取る）
bool sampleRateConflicts (double current, double loaded);

// load の結果から「読めなかった理由」を決める（空 = 読める）。ログの reason= に出す
juce::String invalidReason (bool projectLoaded, const Project::LoadIssues& issues, bool sampleRateConflict);

// ---- 反映 ----

// 取り込んだ後のメモ。LaLa のメモが baseMemo（最後に読んだ・書いたファイルのメモ）から変わっていれば
// LaLa で書きかけなので LaLa のものを残し、変わっていなければファイルのものを取る（決めたこと8）。
// 読み込み（apply）と、中身が同じだった（same）ときの両方で使う（メモは中身の比較に入れないので、
// メモだけの書き換えは same になる）
juce::String mergeMemo (const juce::String& current, const juce::String& baseMemo, const juce::String& fileMemo);

// 外部読み込みの1件の EditKind（読み込み直後と、その1件をまたぐ undo / redo の snapshot の押し方）。
// clipValue（MIDI世代を据え置く push＝鳴っている音を乱さない）にするのは、トラックの並び・種類・id・
// MIDI（リージョン・ノート・楽器・サンプル設定）・BPM がすべて同じで、オーディオのクリップは gain と
// フェードしか違わないときだけ。それ以外は structure（保守的に倒す: 誤って据え置くと、消えたノートの
// オフが失われて鳴りっぱなしになる＝Project.h の SnapshotChange の注意）。
// BPM は MIDI の発音タイミングを決めるので入れる。key・loopAnchor・markers は発音に効かないので入れない。
// 曲末フェードは通常の編集でも clipValue なので入れない。ミキサーの値は atomic で効くので入れない
UndoStack::EditKind classifyKind (const std::vector<Track>& before, double beforeBpm,
                                  const std::vector<Track>& after, double afterBpm);

// 今のプロジェクトがメモリに持つ素材（原音・サンプル・解析カーブ）を、読み込みで使い回す用に集める
Project::LoadReuse collectReuse (const Project& project);

// 読み込んだ loaded を project へ反映し、前の版を undo へ1件積む。順番（前の版を取る → 反映 → 積む）を
// この関数に閉じる（順番を間違えると A/B が壊れる＝UndoStack::captureBefore の注意）。
// 項目ごとの扱い（決定表）:
// - トラック: ファイルの並び・中身。同じ id のトラックは既存の TrackParams を残して値だけ書き込む
//   （DSP の状態と UI の束縛を保つ）。solo は LaLa の値（新しいトラックは OFF）
// - markers・曲末フェード・BPM・キー・アンカー・バス・Master: ファイルの値
// - サイクル: LaLa の値 / メモ: LaLa のメモが baseMemo（最後に読んだ・書いたメモ）から変わっていれば LaLa のもの
// - sampleRate: LaLa が未確定（0）ならファイルの値 / nextId: 大きい方
// loaded は中身を移されて空になる。戻り値はこの1件の EditKind
UndoStack::EditKind apply (Project& project, Project& loaded, UndoStack& undo, const juce::String& baseMemo);

// ---- ファイルの監視 ----

// project.json の stat を 0.5 秒ごとに受け取り、「落ち着いた変更」を判定に回すかを決める状態機械。
// 時刻と stat は呼び出し側が渡す（テストで実ファイルに触らないため）
class FileWatch
{
public:
    struct Stat
    {
        bool exists = false;
        juce::int64 modifiedMs = 0;
        juce::int64 size = -1;
        bool operator== (const Stat& o) const
        {
            return exists == o.exists && modifiedMs == o.modifiedMs && size == o.size;
        }
        bool operator!= (const Stat& o) const { return ! (*this == o); }
    };
    static Stat statOf (const juce::File& file);

    // 書き込み途中を読まないための待ち（stat がこの時間動かなければ落ち着いたとみなす）
    static constexpr juce::int64 settleMs = 400;

    // 基準（自分の保存の判定に使う文字列）を更新する。更新するのは、読み込めた・same・LaLa が書いた、
    // のときだけ（invalid では更新しない: 更新すると、AI が WAV を置いて同じ JSON を書き直したときに
    // 「自分の保存」として無視される）。その時点の stat は判定済みにする
    void setBaseline (const juce::String& text, Stat stat);
    bool isBaseline (const juce::String& text) const { return hasBaseline && text == baselineText; }

    // 判定に回すべき落ち着いた変更があれば true。判定し直すのは stat が変わったときと、
    // requestRejudge（保留が解けるのを待つ）のときだけ。基準と比べないのは、invalid で基準を
    // 更新しないので、基準だけで比べると 0.5 秒ごとに読み直してエラーを出し続けるため
    bool poll (Stat stat, juce::int64 nowMs);

    // 判定を終えた。この stat ではもう判定しない。poll が true を返したら、結果に関わらず毎回呼ぶ
    void markJudged (Stat stat) { lastJudged = stat; }

    // 保留（defer）。markJudged に加えて呼ぶ。次の落ち着いたポーリングで、stat が変わっていなくても
    // 1回だけ判定し直す（保留が続くなら、そのたびに呼び直す）
    void requestRejudge() { rejudge = true; }

private:
    juce::String baselineText;
    bool hasBaseline = false;
    Stat lastSeen, lastJudged;
    juce::int64 lastChangeMs = 0;
    bool rejudge = false;
};

// ---- WAV の掃除（保存時の GC）の保護 ----

// AI は WAV を置いてから project.json を書く。その間に保存が入ると、今の GC は「どこからも参照されていない」
// としてその WAV を消す。そこで、セッション開始時に無く、このセッションで一度も参照していない
// clip-*.wav / instr-*.wav は消さない（次のセッションの最初の保存では、開いた時点から在る未参照として今どおり消える）
class WavGcGuard
{
public:
    void noteExisting (const juce::File& dir); // セッション開始時（プロジェクトを開いた時点）に1回
    void noteReferenced (const Project& project);
    void noteReferenced (const juce::StringArray& fileNames);

    // GC から守るファイル名（Project::save の keepReferencedWavs に足す）
    juce::StringArray protectedFiles (const juce::File& dir) const;

private:
    std::set<juce::String> existingAtStart, everReferenced;
};
} // namespace ExternalReload
