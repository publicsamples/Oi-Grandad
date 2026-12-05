#pragma once

// Included by FrontendProcessorEditor.cpp after the HISE/JUCE declarations.
namespace hise
{
class OiGrandadSafetyPanel final : public juce::Component, private juce::Timer
{
public:
    explicit OiGrandadSafetyPanel(FrontendProcessor& processor) : owner(processor)
    {
        addAndMakeVisible(display);
        display.setMultiLine(true);
        display.setReadOnly(true);
        display.setFont(juce::Font(juce::Font::getDefaultMonospacedFontName(), 13.0f, juce::Font::plain));
        addAndMakeVisible(reset);
        addAndMakeVisible(exportReport);
        addAndMakeVisible(status);
        reset.setButtonText("Reset statistics");
        exportReport.setButtonText("Export report...");
        reset.onClick = [this] { owner.audioSafetyContext.stats.resetRequested = 1; refresh(); };
        exportReport.onClick = [this] { exportJson(); };
        setSize(790, 540);
        refresh();
        startTimerHz(2);
    }

    void resized() override
    {
        auto area = getLocalBounds().reduced(12);
        auto footer = area.removeFromBottom(34);
        reset.setBounds(footer.removeFromLeft(150));
        footer.removeFromLeft(10);
        exportReport.setBounds(footer.removeFromLeft(150));
        status.setBounds(footer.reduced(8, 0));
        area.removeFromBottom(10);
        display.setBounds(area);
    }

private:
    void timerCallback() override { refresh(); }
    void refresh() { display.setText(owner.audioSafetyContext.summary(), false); }
    void exportJson()
    {
        if (chooser) return;
        chooser.reset(new juce::FileChooser("Export audio safety report (includes preset paths)",
            juce::File::getSpecialLocation(juce::File::userDocumentsDirectory).getChildFile("OiGrandad-audio-safety.json"), "*.json"));
        const juce::Component::SafePointer<OiGrandadSafetyPanel> safe(this);
        chooser->launchAsync(juce::FileBrowserComponent::saveMode | juce::FileBrowserComponent::canSelectFiles
                             | juce::FileBrowserComponent::warnAboutOverwriting,
            [safe](const juce::FileChooser& selected)
            {
                if (!safe) return;
                const auto file = selected.getResult();
                if (file != juce::File())
                {
                    const auto report = safe->owner.audioSafetyContext.report(
                        FrontendHandler::getVersionString(),
                        juce::AudioProcessor::getWrapperTypeDescription(safe->owner.wrapperType));
                    const bool ok = file.replaceWithText(juce::JSON::toString(report));
                    safe->status.setText(ok ? "Report saved" : "Could not save report", juce::dontSendNotification);
                }
                // Do not destroy the chooser while inside its completion callback.
                juce::MessageManager::callAsync([safe] { if (safe) safe->chooser.reset(); });
            });
    }
    FrontendProcessor& owner;
    juce::TextEditor display;
    juce::TextButton reset, exportReport;
    juce::Label status;
    std::unique_ptr<juce::FileChooser> chooser;
};

class OiGrandadSafetyWindow final : public juce::DialogWindow
{
public:
    OiGrandadSafetyWindow(FrontendProcessor& processor, juce::Component& parent)
        : DialogWindow("Audio safety diagnostics", juce::Colour(0xff252830), true)
    {
        setUsingNativeTitleBar(true);
        setContentOwned(new OiGrandadSafetyPanel(processor), true);
        setResizable(true, false);
        setResizeLimits(710, 510, 1400, 1000);
        centreAroundComponent(&parent, getWidth(), getHeight());
    }
    void closeButtonPressed() override { setVisible(false); }
};
}
