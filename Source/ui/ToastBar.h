#pragma once

#include <functional>
#include <juce_gui_basics/juce_gui_basics.h>

#include "Fonts.h"
#include "Theme.h"

// 画面右下に数秒だけ出る通知（レポート生成の完了/失敗など、モーダルにするほどでない知らせ）。
// クリックで onClick を実行して消える。モーダルではなく、他の操作を一切妨げない。
// 置き場所は親（MainComponent）の resized が右下に固定する。
// 消えない表示（setSticky）を1つ持てる: 一時的な通知が上書きしても、それが消えたら出し直す
//（外部変更の保留。本人がターミナルにいる間に出るので、6秒で消えると見逃す）
class ToastBar : public juce::Component,
                 private juce::Timer
{
public:
    ToastBar() { setInterceptsMouseClicks (true, false); }

    // 表示する（表示中に再度呼ばれたら上書き）。isError で左端のアクセント色が変わる。
    // onClickAction は省略可（nullptr ならクリックでただ消える）
    void show (const juce::String& text, bool isError, std::function<void()> onClickAction)
    {
        display (text, isError, std::move (onClickAction), false);
        startTimer (6000);
    }

    // 消えない表示。押すと onClickAction を呼ぶ（表示は消さない＝消すのは呼び出し側の clearSticky）。
    // 一時的な通知の表示中でもすぐに差し替える（新しく保留になった時点で、前の通知は古い知らせになっている）
    void setSticky (const juce::String& text, std::function<void()> onClickAction)
    {
        stickyMessage = text;
        stickyAction = std::move (onClickAction);
        hasSticky = true;
        stopTimer();
        display (stickyMessage, false, stickyAction, true);
    }

    void clearSticky()
    {
        hasSticky = false;
        stickyAction = nullptr;
        if (showingSticky)
            setVisible (false);
        showingSticky = false;
    }

    void dismiss()
    {
        stopTimer();
        if (hasSticky)
            display (stickyMessage, false, stickyAction, true);
        else
        {
            showingSticky = false;
            setVisible (false);
        }
    }

    void paint (juce::Graphics& g) override
    {
        auto bounds = getLocalBounds().toFloat();
        g.setColour (Theme::windowBg.brighter (0.15f));
        g.fillRoundedRectangle (bounds, 6.0f);
        g.setColour (juce::Colours::black.withAlpha (0.3f));
        g.drawRoundedRectangle (bounds.reduced (0.5f), 6.0f, 1.0f);
        g.setColour (error ? juce::Colour (0xffc47b7b) : Theme::playGreen);
        g.fillRoundedRectangle (bounds.removeFromLeft (4.0f), 2.0f);
        g.setColour (juce::Colours::white.withAlpha (0.85f));
        g.setFont (Fonts::small());
        g.drawFittedText (message, getLocalBounds().reduced (14, 6), juce::Justification::centredLeft, 2);
    }

    void mouseUp (const juce::MouseEvent& e) override
    {
        if (! getLocalBounds().contains (e.getPosition()))
            return;
        const auto action = onClick; // dismiss 後に実行（action が別ウィンドウを開くため）
        if (! showingSticky)
            dismiss(); // 消えない表示は押しても消さない（消すかは action の結果で呼び出し側が決める）
        if (action != nullptr)
            action();
    }

    void mouseEnter (const juce::MouseEvent&) override
    {
        if (onClick != nullptr)
            setMouseCursor (juce::MouseCursor::PointingHandCursor);
    }

private:
    void timerCallback() override { dismiss(); }

    void display (const juce::String& text, bool isError, std::function<void()> action, bool sticky)
    {
        message = text;
        error = isError;
        onClick = std::move (action);
        showingSticky = sticky;
        setVisible (true);
        toFront (false);
        repaint();
    }

    juce::String message;
    bool error = false;
    std::function<void()> onClick;
    bool showingSticky = false;
    bool hasSticky = false;
    juce::String stickyMessage;
    std::function<void()> stickyAction;

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (ToastBar)
};
