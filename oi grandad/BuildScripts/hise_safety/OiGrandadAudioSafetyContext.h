#pragma once
#include "OiGrandadAudioSafety.h"

namespace oi_grandad_safety
{
// Called only by the loading/message threads. The audio callback uses stats
// directly and never touches the history lock or any JUCE object here.
class Context
{
public:
    Diagnostics stats;

    void presetLoading(const juce::String& path)
    {
        const juce::ScopedLock lock(historyLock);
        const auto token = stats.presetToken.fetch_add(1) + 1;
        juce::DynamicObject::Ptr entry = new juce::DynamicObject();
        entry->setProperty("token", static_cast<int>(token));
        entry->setProperty("utc", juce::Time::getCurrentTime().toISO8601(true));
        entry->setProperty("from", previousPreset);
        entry->setProperty("to", path.isEmpty() ? "<host state / unnamed>" : path);
        entry->setProperty("block_at_load_request", static_cast<double>(stats.blocks.load()));
        entry->setProperty("reset_generation", static_cast<int>(stats.resetGeneration.load()));
        previousPreset = path;
        history.add(juce::var(entry.get()));
        if (history.size() > 128) history.remove(0);
    }

    static juce::String slotName(int slot)
    {
        return slot < 4 ? "Track" + juce::String(slot + 1)
             : slot < 8 ? "Voice " + juce::String(slot - 3) + " matrix volume"
                        : "Voice " + juce::String(slot - 7) + " gain consumer";
    }

    juce::var report(const juce::String& version, const juce::String& wrapper)
    {
        juce::DynamicObject::Ptr root = new juce::DynamicObject();
        root->setProperty("schema", "oi-grandad-audio-safety-1");
        root->setProperty("safety_build", "@OI_GRANDAD_SAFETY_BUILD@");
        root->setProperty("build", version);
        root->setProperty("compiled", juce::String(__DATE__) + " " + __TIME__);
        root->setProperty("format", wrapper);
        root->setProperty("os", juce::SystemStats::getOperatingSystemName());
        root->setProperty("exported_utc", juce::Time::getCurrentTime().toISO8601(true));
        root->setProperty("sample_rate", static_cast<int>(stats.sampleRate.load()));
        root->setProperty("latest_block_size", static_cast<int>(stats.blockSize.load()));
        root->setProperty("output_channels", static_cast<int>(stats.channels.load()));
        root->setProperty("blocks_since_reset", static_cast<double>(stats.blocks.load()));
        root->setProperty("reset_generation", static_cast<int>(stats.resetGeneration.load()));
        root->setProperty("reset_pending", stats.resetRequested.load() != 0);
        root->setProperty("mute_latched", stats.latched.load() != 0);
        root->setProperty("fault_entries", static_cast<double>(stats.faultEntries.load()));
        root->setProperty("muted_blocks", static_cast<double>(stats.mutedBlocks.load()));
        root->setProperty("limited_blocks", static_cast<double>(stats.limitedBlocks.load()));
        root->setProperty("blocks_with_limiter_reduction", static_cast<double>(stats.recoveryBlocks.load()));
        root->setProperty("peak_before_output_guard_linear", bitsFloat(stats.outputPeak.load()));
        root->setProperty("maximum_gain_reduction_fraction", bitsFloat(stats.maxReduction.load()));
        root->setProperty("first_fault_reason", static_cast<int>(stats.firstFaultKind.load()));
        root->setProperty("first_fault_channel_1based", static_cast<int>(stats.firstFaultChannel.load()));
        root->setProperty("first_fault_preset_token", static_cast<int>(stats.firstFaultPreset.load()));
        root->setProperty("first_fault_block", static_cast<double>(stats.firstFaultBlock.load()));
        root->setProperty("first_fault_sample_rate", static_cast<int>(stats.firstFaultSampleRate.load()));
        root->setProperty("first_fault_block_size", static_cast<int>(stats.firstFaultBlockSize.load()));
        root->setProperty("notes", "Live counters are approximate snapshots. Source counts are affected processing calls, not samples or unique faults. Range clipping can be ordinary additive modulation. Extreme means magnitude >4 in normalized source/gain units. Events: 1 extreme source/gain, 2 non-finite source/gain, 3 non-finite output, 4 extreme output. Output event location is a 1-based channel; other locations are 0-based source slots. Preset history includes load requests, not proof of completion. Reports contain local preset paths, but no audio.");
        juce::Array<juce::var> sources;
        for (int i = 0; i < Diagnostics::numSlots; ++i)
        {
            const auto& s = stats.slots[i];
            juce::DynamicObject::Ptr object = new juce::DynamicObject();
            object->setProperty("name", slotName(i));
            object->setProperty("observations", static_cast<double>(s.calls.load()));
            object->setProperty("outside_0_1", static_cast<double>(s.range.load()));
            object->setProperty("extreme", static_cast<double>(s.extreme.load()));
            object->setProperty("nonfinite", static_cast<double>(s.nonfinite.load()));
            object->setProperty("maximum_finite_magnitude", bitsFloat(s.peak.load()));
            sources.add(juce::var(object.get()));
        }
        root->setProperty("sources", juce::var(sources));
        juce::Array<juce::var> eventList;
        const auto count = stats.eventCount.load();
        const auto first = count > Diagnostics::eventCapacity ? count - Diagnostics::eventCapacity + 1 : 1u;
        for (auto i = first; i <= count && i != 0; ++i)
        {
            Diagnostics::Event event;
            if (!stats.readEvent(i, event)) continue;
            juce::DynamicObject::Ptr object = new juce::DynamicObject();
            object->setProperty("sequence", static_cast<double>(event.sequence));
            object->setProperty("block", static_cast<double>(event.block));
            object->setProperty("preset_token", static_cast<int>(event.preset));
            object->setProperty("kind", static_cast<int>(event.kind));
            object->setProperty("sample_rate", static_cast<int>(event.sampleRate));
            object->setProperty("block_size", static_cast<int>(event.blockSize));
            object->setProperty("channels", static_cast<int>(event.channels));
            object->setProperty("location", static_cast<int>(event.location));
            object->setProperty("finite_value_or_magnitude", bitsFloat(event.value));
            object->setProperty("value_semantics", event.kind <= 2 ? "source maximum finite magnitude since reset" : "finite fault sample, or zero for nonfinite");
            eventList.add(juce::var(object.get()));
        }
        root->setProperty("recent_events", juce::var(eventList));
        root->setProperty("events_overwritten", static_cast<double>(count > Diagnostics::eventCapacity ? count - Diagnostics::eventCapacity : 0));
        {
            const juce::ScopedLock lock(historyLock);
            root->setProperty("preset_load_history", juce::var(history));
        }
        return juce::var(root.get());
    }

    juce::String summary() const
    {
        juce::String text = "Safety mute: ";
        text += stats.latched.load() ? "LATCHED — reinitialise the instance to recover\n" : "not latched\n";
        text += "Audio: " + juce::String(stats.sampleRate.load()) + " Hz; latest block " + juce::String(stats.blockSize.load()) + " samples\n";
        text += "Processed blocks: " + juce::String(stats.blocks.load()) + "   Emergency faults: " + juce::String(stats.faultEntries.load()) + "\n";
        text += "Limited blocks: " + juce::String(stats.limitedBlocks.load()) + "   Muted blocks: " + juce::String(stats.mutedBlocks.load()) + "\n";
        text += "Peak before guard: " + juce::String(bitsFloat(stats.outputPeak.load()), 5) + " linear\n";
        text += "Maximum gain reduction: " + juce::String(100.0f * bitsFloat(stats.maxReduction.load()), 2) + "%\n\n";
        text += "Location                         Range clips / Extreme / Non-finite / Peak\n";
        for (int i = 0; i < Diagnostics::numSlots; ++i)
        {
            const auto& s = stats.slots[i];
            text += slotName(i).paddedRight(' ', 32) + juce::String(s.range.load()) + " / "
                  + juce::String(s.extreme.load()) + " / " + juce::String(s.nonfinite.load())
                  + " / " + juce::String(bitsFloat(s.peak.load()), 5) + "\n";
        }
        text += "\nRange clips alone do not establish an overload. Counts are processing calls.\n";
        text += "Reset clears statistics on the next audio callback; it cannot unmute.\n";
        if (stats.resetRequested.load()) text += "RESET PENDING: waiting for an audio callback.\n";
        return text;
    }

private:
    juce::CriticalSection historyLock;
    juce::Array<juce::var> history;
    juce::String previousPreset = "<startup>";
};
}
