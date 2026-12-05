#include "OiGrandadAudioSafety.h"
#include <cassert>
#include <thread>

using namespace oi_grandad_safety;

int main()
{
    const std::uint32_t nanBits = 0x7fc00000u, infBits = 0x7f800000u;
    float nan, inf;
    std::memcpy(&nan, &nanBits, sizeof(nan));
    std::memcpy(&inf, &infBits, sizeof(inf));
    assert(!finite(nan) && !finite(inf) && !finite(-inf));
    assert(normalizedGain(nan) == 0 && normalizedGain(inf) == 0);
    assert(normalizedGain(-50) == 0 && normalizedGain(50) == 1);
    assert(normalizedGain(0.36f) == 0.36f);

    OutputGuard guard;
    guard.prepare(48000);
    float left[4] = {0.1f, -0.2f, 0.3f, -0.4f};
    float right[4] = {-0.1f, 0.2f, -0.3f, 0.4f};
    float* stereo[] = {left, right};
    guard.process(stereo, 2, 4);
    assert(left[2] == 0.3f && right[2] == -0.3f); // Below ceiling: bit-identical.
    left[0] = 2;
    right[0] = -1;
    guard.process(stereo, 2, 4);
    assert(left[0] <= OutputGuard::ceiling && right[0] == -left[0] * 0.5f);
    assert(!guard.isFaulted()); // Ordinary summing is limited, not fault-muted.

    const float faults[] = {nan, inf, -inf, 1.0e30f, -1.0e30f};
    for (float bad : faults)
    {
        guard.prepare(48000);
        left[0] = 0.1f; left[3] = bad; right[0] = 0.2f;
        guard.process(stereo, 2, 4);
        assert(guard.isFaulted());
        for (int i = 0; i < 4; ++i)
            assert(left[i] == 0 && right[i] == 0); // Even before the bad sample.
        left[0] = 0.5f;
        guard.process(stereo, 2, 4);
        assert(left[0] == 0); // New preset/next callback cannot reopen fault.
    }

    guard.prepare(44100);
    left[0] = 0.2f;
    guard.process(stereo, 2, 4);
    assert(left[0] == 0.2f && !guard.isFaulted());
    // The reported legal route cannot amplify without bound, even if Track2
    // supplies an invalid transient after being enabled by a preset change.
    assert(normalizedGain(0.36f + 0.20f * 1.0e30f) == 1.0f);
    assert(normalizedGain(0.36f + 0.20f * nan) == 0.0f);
    assert(normalizedGain(0.36f + 0.20f * 0.5f) > 0.45f);

    // Instrumentation observes pre-clamp values without changing the audio.
    Diagnostics stats, otherInstance;
    guard.prepare(48000, &stats);
    stats.presetToken = 17;
    stats.beginBlock(4, 2);
    const float tracking[] = {0.5f, 1.2f, -0.1f, nan};
    const float matrix[] = {0.36f + 0.2f * 20.0f, nan};
    stats.observe(1, tracking, 4); // Track2
    stats.observe(7, matrix, 2);  // voice 4 volume
    stats.observe(-1, matrix, 2); // unrelated processor: excluded
    left[0] = 0.2f;
    guard.process(stereo, 2, 4, &stats);
    stats.endBlock();
    assert(stats.slots[1].range == 1 && stats.slots[1].extreme == 0 && stats.slots[1].nonfinite == 1);
    assert(stats.slots[7].extreme == 1 && stats.slots[7].nonfinite == 1);
    assert(stats.faultEntries == 0 && stats.limitedBlocks == 0);
    assert(stats.sampleRate == 48000 && stats.blocks == 1);
    Diagnostics::Event event;
    assert(stats.readEvent(1, event) && event.location == 1 && event.preset == 17 && event.kind == 2);
    assert(stats.readEvent(2, event) && event.location == 7 && event.kind == 2);

    stats.beginBlock(4, 2);
    left[0] = 2.0f;
    guard.process(stereo, 2, 4, &stats);
    stats.endBlock();
    assert(stats.limitedBlocks == 1 && stats.faultEntries == 0);
    assert(bitsFloat(stats.outputPeak) == 2.0f);
    assert(bitsFloat(stats.maxReduction) > 0.5f);
    stats.beginBlock(4, 2);
    right[3] = nan;
    guard.process(stereo, 2, 4, &stats);
    stats.endBlock();
    assert(stats.faultEntries == 1 && stats.firstFaultKind == 3 && stats.firstFaultChannel == 2);
    assert(stats.latched == 1 && stats.mutedBlocks == 1);
    assert(stats.readEvent(3, event) && event.kind == 3 && event.location == 2);
    assert(event.sampleRate == 48000 && event.blockSize == 4 && event.channels == 2);
    assert(stats.firstFaultPreset == 17 && stats.firstFaultBlock == 3 && stats.firstFaultSampleRate == 48000);
    assert(otherInstance.blocks == 0 && otherInstance.latched == 0);

    stats.resetRequested = 1;
    stats.beginBlock(4, 2);
    left[0] = 0.2f;
    guard.process(stereo, 2, 4, &stats);
    stats.endBlock();
    assert(stats.resetGeneration == 1 && stats.blocks == 1 && stats.resetRequested == 0);
    assert(stats.slots[1].calls == 0 && stats.faultEntries == 0 && stats.eventCount == 0);
    assert(stats.latched == 1 && stats.mutedBlocks == 1 && guard.isFaulted() && left[0] == 0);
    guard.prepare(44100, &stats);
    assert(stats.latched == 0 && stats.resetGeneration == 1 && stats.blocks == 1);

    // Bounded history reports overwrites; readers never accept a replaced slot.
    for (int i = 0; i < Diagnostics::eventCapacity + 10; ++i) stats.event(1, 7, 5.0f);
    assert(!stats.readEvent(1, event));
    assert(stats.readEvent(Diagnostics::eventCapacity + 10, event) && event.location == 7);

    std::atomic<std::uint32_t> peakBits{0};
    maximum(peakBits, -0.0f); maximum(peakBits, nan); maximum(peakBits, inf); maximum(peakBits, 0.5f);
    assert(bitsFloat(peakBits) == 0.5f); // Negative zero/NaN cannot poison max.

    // Multiple processor workers can publish counters without lost increments.
    std::thread workers[4];
    const float badSource[] = {0.5f, 5.0f, nan};
    for (auto& worker : workers)
        worker = std::thread([&] { for (int i = 0; i < 1000; ++i) otherInstance.observe(0, badSource, 3); });
    for (auto& worker : workers) worker.join();
    assert(otherInstance.slots[0].calls == 4000 && otherInstance.slots[0].extreme == 4000);
    assert(otherInstance.slots[0].nonfinite == 4000 && bitsFloat(otherInstance.slots[0].peak) == 5.0f);

    // Concurrent UI snapshots during event wrap must never accept a torn event.
    Diagnostics concurrent;
    std::atomic<bool> finished{false};
    std::thread producer([&] {
        for (int i = 1; i <= 10000; ++i) concurrent.event(1, i % 12, static_cast<float>(i % 100));
        finished = true;
    });
    while (!finished.load())
    {
        const auto sequence = concurrent.eventCount.load();
        if (concurrent.readEvent(sequence, event))
        {
            assert(event.location == sequence % 12);
            assert(bitsFloat(event.value) == static_cast<float>(sequence % 100));
        }
    }
    producer.join();

    // Enabling telemetry must not change the protection's audio result.
    OutputGuard plain, instrumented;
    Diagnostics parity;
    plain.prepare(48000); instrumented.prepare(48000, &parity);
    float a[128], b[128]; float* ap[] = {a}; float* bp[] = {b};
    for (int block = 0; block < 40; ++block)
    {
        for (int i = 0; i < 128; ++i) a[i] = b[i] = static_cast<float>((i * 17 + block * 13) % 401 - 200) / 70.0f;
        if (block == 20) a[127] = b[127] = nan;
        parity.beginBlock(128, 1);
        plain.process(ap, 1, 128); instrumented.process(bp, 1, 128, &parity);
        parity.endBlock();
        assert(std::memcmp(a, b, sizeof(a)) == 0);
    }
}
