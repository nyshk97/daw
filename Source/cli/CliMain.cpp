// daw_cli — 画面なしの書き出し・測定（AIが project.json を書き換えて、結果を自分で確かめる用）。
// plan: docs/plans/2026-11-16-0907-headless-render-measure.md / 使い方: docs/cli.md
//
// ここは引数を読んで HeadlessRender を呼ぶだけ（判断は audio/HeadlessRender に置く＝daw_tests で固定できる）。
// 出力: measure の JSON だけを標準出力へ。警告・エラーは標準エラーへ。成功 0・失敗 1 で終わる

#include <iostream>

#include <juce_audio_utils/juce_audio_utils.h>

#include "audio/HeadlessRender.h"
#include "shared/Project.h"
#include "shared/SynthBank.h"

namespace
{
juce::String jp (const char* text) { return juce::String::fromUTF8 (text); }

constexpr int renderTimeoutMs = 10 * 60 * 1000; // 移調・伸縮・ピッチ補正の再計算を待つ上限

void printUsage()
{
    std::cerr << jp (u8R"(使い方:
  daw_cli render  <プロジェクト> --out <mix.wav> [--section <名前> | --bars <a-b>] [--stems <フォルダ>]
  daw_cli measure <プロジェクト | file.wav> [--section <名前> | --bars <a-b>] [--keep-renders <フォルダ>]

  <プロジェクト>   project.jsonのあるフォルダ（例: ~/Music/daw/<名前>）
  --section       画面と同じセクション名（verse1・hook2等。最初のマーカーより前はpre）
  --bars a-b      小節の範囲（1始まり・bも含む）
  --stems         トラック・バスの返しのステムを書くフォルダ（32bit float・縮めない）
  --keep-renders  measureが測った音（mix.wav＝縮める前のfloatと各ステム）を残すフォルダ
詳しくはdocs/cli.md)").toRawUTF8() << std::endl;
}

int fail (const juce::String& message)
{
    std::cerr << "error: " << message.toRawUTF8() << std::endl;
    return 1;
}

juce::File resolvePath (const juce::String& text)
{
    if (text.startsWith ("~/"))
        return juce::File::getSpecialLocation (juce::File::userHomeDirectory).getChildFile (text.substring (2));
    return juce::File::getCurrentWorkingDirectory().getChildFile (text);
}

struct Args
{
    juce::String command;
    juce::File input;
    juce::File out, stems, keepRenders;
    juce::String section, bars;
};

bool parse (int argc, char** argv, Args& args, juce::String& error)
{
    if (argc < 3)
        return false;
    args.command = argv[1];
    args.input = resolvePath (juce::String::fromUTF8 (argv[2]));
    if (args.input.getFileName() == "project.json") // project.json そのものを渡されたらフォルダとして扱う
        args.input = args.input.getParentDirectory();
    for (int i = 3; i < argc; ++i)
    {
        const juce::String flag (argv[i]);
        const bool hasValue = i + 1 < argc;
        auto value = [&] { return juce::String::fromUTF8 (argv[++i]); };
        if (flag == "--out" && hasValue)
            args.out = resolvePath (value());
        else if (flag == "--stems" && hasValue)
            args.stems = resolvePath (value());
        else if (flag == "--keep-renders" && hasValue)
            args.keepRenders = resolvePath (value());
        else if (flag == "--section" && hasValue)
            args.section = value();
        else if (flag == "--bars" && hasValue)
            args.bars = value();
        else
        {
            error = jp (u8"知らない引数か、値がありません: ") + flag;
            return false;
        }
    }
    return true;
}

// 作業フォルダ（書き出した音を一時的に置く）。成否にかかわらず消す
struct WorkDir
{
    juce::File dir = juce::File::getSpecialLocation (juce::File::tempDirectory)
                         .getChildFile ("daw-cli-" + juce::Uuid().toString());
    ~WorkDir() { dir.deleteRecursively(); }
};

std::unique_ptr<Project> openProject (const juce::File& dir, juce::String& error)
{
    juce::StringArray warnings;
    auto project = Project::load (dir, warnings, error);
    for (const auto& w : warnings)
        std::cerr << "warning: " << w.toRawUTF8() << std::endl;
    if (project == nullptr)
        return nullptr;
    // SR が未確定なら、再計算（SR が要る）より前に止める
    if (project->sampleRate <= 0.0)
    {
        error = jp (u8"サンプルレートが未確定のプロジェクトは書き出せません（project.json の sampleRate が 0）");
        return nullptr;
    }
    // 読込でピッチ補正が無効にされた＝鳴る音が保存された状態と違う。原音で黙って書き出さない
    if (project->modifiedOnLoad)
    {
        error = jp (u8"読み込みでピッチ補正が無効になりました（解析ファイルが無い・壊れている）。LaLaで開いて確かめてください");
        return nullptr;
    }
    return project;
}

bool renderProject (Project& project, SynthBank& synthBank, const juce::File& workDir, bool stems,
                    HeadlessRender::RenderSet& set, juce::String& error)
{
    if (! HeadlessRender::prepareClipDomains (project, project.sampleRate, renderTimeoutMs, error))
        return false;
    HeadlessRender::RenderOptions options;
    options.stems = stems;
    if (! HeadlessRender::renderAll (project, synthBank, workDir, options, set, error))
        return false;
    for (const auto& w : set.warnings)
        std::cerr << "warning: " << w.toRawUTF8() << std::endl;
    return true;
}

int runRender (const Args& args)
{
    if (args.out == juce::File())
        return fail (jp (u8"renderには--out <mix.wav> が要ります"));
    juce::String error;
    auto project = openProject (args.input, error);
    if (project == nullptr)
        return fail (error);

    SynthBank synthBank;
    WorkDir work;
    HeadlessRender::RenderSet set;
    if (! renderProject (*project, synthBank, work.dir, args.stems != juce::File(), set, error))
        return fail (error);

    std::optional<HeadlessRender::Range> range;
    if (! HeadlessRender::resolveRange (*project, set.sampleRate, set.lengthSamples, args.section, args.bars, range, error))
        return fail (error);

    if (! HeadlessRender::copyWav (set.mix, args.out, range, error))
        return fail (error);
    std::cerr << "wrote " << args.out.getFullPathName().toRawUTF8() << std::endl;
    if (args.stems != juce::File())
    {
        for (const auto& stem : set.stems)
            if (! HeadlessRender::copyWav (stem.file, args.stems.getChildFile (stem.fileName), range, error))
                return fail (error);
        std::cerr << "wrote " << set.stems.size() << " stems to " << args.stems.getFullPathName().toRawUTF8() << std::endl;
    }
    return 0;
}

int runMeasure (const Args& args)
{
    juce::String error;
    juce::var result;

    if (args.input.existsAsFile())
    {
        if (args.section.isNotEmpty() || args.bars.isNotEmpty())
            return fail (jp (u8"WAVには--section / --barsを使えません（マーカーとBPMが無いため）"));
        result = HeadlessRender::measureWavFile (args.input, error);
        if (result.isVoid())
            return fail (error);
    }
    else
    {
        auto project = openProject (args.input, error);
        if (project == nullptr)
            return fail (error);

        SynthBank synthBank;
        WorkDir work;
        HeadlessRender::RenderSet set;
        if (! renderProject (*project, synthBank, work.dir, true, set, error))
            return fail (error);

        std::optional<HeadlessRender::Range> range;
        if (! HeadlessRender::resolveRange (*project, set.sampleRate, set.lengthSamples, args.section, args.bars, range, error))
            return fail (error);

        result = HeadlessRender::measureProject (*project, set, range, error);
        if (result.isVoid())
            return fail (error);

        if (args.keepRenders != juce::File())
        {
            if (! HeadlessRender::copyWav (set.mixFloat, args.keepRenders.getChildFile ("mix.wav"), range, error))
                return fail (error);
            for (const auto& stem : set.stems)
                if (! HeadlessRender::copyWav (stem.file, args.keepRenders.getChildFile (stem.fileName), range, error))
                    return fail (error);
        }
    }

    std::cout << juce::JSON::toString (result).toRawUTF8() << std::endl;
    return 0;
}
} // namespace

int main (int argc, char** argv)
{
    juce::ScopedJuceInitialiser_GUI juceInit; // MessageManager（内蔵GM音源のAU・RenderCache に必要）

    Args args;
    juce::String error;
    if (! parse (argc, argv, args, error))
    {
        if (error.isNotEmpty())
            std::cerr << "error: " << error.toRawUTF8() << std::endl;
        printUsage();
        return 1;
    }
    if (args.command == "render")
        return runRender (args);
    if (args.command == "measure")
        return runMeasure (args);
    printUsage();
    return 1;
}
