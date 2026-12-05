#include <juce_core/juce_core.h>
#include "OiGrandadAudioSafetyContext.h"
#include <cassert>

int main()
{
    oi_grandad_safety::Context context;
    context.presetLoading("/test/CreepMidler.preset");
    context.presetLoading("/test/Four Stretch.preset");
    auto& stats = context.stats;
    stats.beginBlock(128, 10);
    const float excessive = 42.0f;
    stats.observe(7, &excessive, 1);
    stats.endBlock();
    stats.latched = 1;
    const auto text = juce::JSON::toString(context.report("2.5.3", "AudioUnit"));
    const auto report = juce::JSON::parse(text);
    assert(report.isObject());
    assert(report.getProperty("mute_latched", false));
    assert((int)report.getProperty("output_channels", 0) == 10);
    const auto history = report.getProperty("preset_load_history", juce::var());
    assert(history.size() == 2);
    assert(history[1].getProperty("from", "").toString() == "/test/CreepMidler.preset");
    assert(history[1].getProperty("to", "").toString() == "/test/Four Stretch.preset");
    const auto sources = report.getProperty("sources", juce::var());
    assert((int)sources[7].getProperty("extreme", 0) == 1);
    const auto events = report.getProperty("recent_events", juce::var());
    assert(events.size() == 1 && (int)events[0].getProperty("preset_token", 0) == 2);
    assert(!context.summary().isEmpty());
    // Statistics reset must not erase preset history or reopen the safety mute.
    stats.resetRequested = 1;
    stats.beginBlock(64, 2);
    stats.endBlock();
    const auto after = context.report("2.5.3", "AudioUnit");
    assert(after.getProperty("mute_latched", false));
    assert(after.getProperty("preset_load_history", juce::var()).size() == 2);
    assert((int)after.getProperty("reset_generation", 0) == 1);
}
