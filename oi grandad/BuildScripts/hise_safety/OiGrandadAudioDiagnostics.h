#pragma once
#include <atomic>
#include <cstdint>
#include <cstring>

namespace oi_grandad_safety
{
// Only 32-bit lock-free atomics cross threads. No audio-side strings, allocation,
// OS calls or file IO. Source counters are MPSC; event publication is performed
// once per frontend callback by its single audio consumer.
static_assert(ATOMIC_INT_LOCK_FREE == 2, "Diagnostics require lock-free 32-bit atomics");
inline std::uint32_t floatBits(float v) noexcept
{
    std::uint32_t bits; std::memcpy(&bits, &v, 4); return bits;
}
inline float bitsFloat(std::uint32_t bits) noexcept
{
    float v; std::memcpy(&v, &bits, 4); return v;
}
inline bool finiteBits(float v) noexcept
{
    const volatile std::uint32_t bits = floatBits(v);
    return (bits & 0x7f800000u) != 0x7f800000u;
}
inline void maximum(std::atomic<std::uint32_t>& destination, float magnitude) noexcept
{
    const auto bits = floatBits(magnitude) & 0x7fffffffu;
    if (bits >= 0x7f800000u) return;
    auto current = destination.load(std::memory_order_relaxed);
    while (current < bits && !destination.compare_exchange_weak(current, bits, std::memory_order_relaxed)) {}
}

struct Diagnostics
{
    enum { numSlots = 12, eventCapacity = 128 };
    // 0..3 = Track1..4, 4..7 = voice matrix volume, 8..11 = SimpleGain consumer.
    struct Slot
    {
        std::atomic<std::uint32_t> calls{0}, range{0}, extreme{0}, nonfinite{0}, peak{0};
        void clear() noexcept { calls = 0; range = 0; extreme = 0; nonfinite = 0; peak = 0; }
    } slots[numSlots];

    struct Event
    {
        std::uint32_t sequence = 0, block = 0, preset = 0, kind = 0, location = 0, value = 0;
        std::uint32_t sampleRate = 0, blockSize = 0, channels = 0;
    };
    struct AtomicEvent
    {
        std::atomic<std::uint32_t> sequence{0}, block{0}, preset{0}, kind{0}, location{0}, value{0};
        std::atomic<std::uint32_t> sampleRate{0}, blockSize{0}, channels{0};
    } events[eventCapacity];

    std::atomic<std::uint32_t> blocks{0}, limitedBlocks{0}, recoveryBlocks{0}, faultEntries{0}, mutedBlocks{0};
    std::atomic<std::uint32_t> outputPeak{0}, maxReduction{0}, latched{0}, firstFaultKind{0}, firstFaultChannel{0};
    std::atomic<std::uint32_t> firstFaultPreset{0}, firstFaultBlock{0}, firstFaultSampleRate{0}, firstFaultBlockSize{0};
    std::atomic<std::uint32_t> sampleRate{0}, blockSize{0}, channels{0}, presetToken{0};
    std::atomic<std::uint32_t> resetRequested{0}, resetGeneration{0}, eventCount{0};

    void observe(int slot, const float* values, int count) noexcept
    {
        if (slot < 0 || slot >= numSlots) return;
        bool outside = false, extreme = false, invalid = false;
        float peak = 0.0f;
        for (int i = 0; i < count; ++i)
        {
            const float v = values[i];
            if (!finiteBits(v)) { invalid = true; continue; }
            const float a = v < 0.0f ? -v : v;
            if (a > peak) peak = a;
            outside |= v < 0.0f || v > 1.0f;
            extreme |= a > 4.0f; // Separate expected additive clipping from anomalies.
        }
        auto& s = slots[slot];
        s.calls.fetch_add(1, std::memory_order_relaxed);
        if (outside) s.range.fetch_add(1, std::memory_order_relaxed);
        if (extreme) s.extreme.fetch_add(1, std::memory_order_relaxed);
        if (invalid) s.nonfinite.fetch_add(1, std::memory_order_relaxed);
        maximum(s.peak, peak);
    }

    void beginBlock(int samples, int outputs) noexcept
    {
        if (resetRequested.exchange(0))
        {
            for (auto& s : slots) s.clear();
            blocks = 0; limitedBlocks = 0; recoveryBlocks = 0; faultEntries = 0; mutedBlocks = 0;
            outputPeak = 0; maxReduction = 0; firstFaultKind = 0; firstFaultChannel = 0;
            firstFaultPreset = 0; firstFaultBlock = 0; firstFaultSampleRate = 0; firstFaultBlockSize = 0;
            writeSequence = 0; eventCount = 0;
            for (auto& event : events) event.sequence = 0;
            for (int i = 0; i < numSlots; ++i) { lastExtreme[i] = 0; lastInvalid[i] = 0; }
            resetGeneration.fetch_add(1);
            // Deliberately retain latched state, guard gain and preset context.
        }
        currentPreset = presetToken.load();
        blockSize = static_cast<std::uint32_t>(samples);
        channels = static_cast<std::uint32_t>(outputs);
        blocks.fetch_add(1, std::memory_order_relaxed);
    }

    void event(std::uint32_t kind, std::uint32_t location, float value) noexcept
    {
        const auto sequence = ++writeSequence;
        auto& e = events[(sequence - 1) % eventCapacity];
        // Atomic payload + sequence validation avoids C++ data races on wrap.
        e.sequence = 0;
        e.block = blocks.load(); e.preset = currentPreset;
        e.kind = kind; e.location = location; e.value = floatBits(value);
        e.sampleRate = sampleRate.load(); e.blockSize = blockSize.load(); e.channels = channels.load();
        e.sequence = sequence;
        eventCount = sequence;
    }

    void endBlock() noexcept
    {
        for (int i = 0; i < numSlots; ++i)
        {
            const auto x = slots[i].extreme.load(), n = slots[i].nonfinite.load();
            if (x != lastExtreme[i] || n != lastInvalid[i])
                event(n != lastInvalid[i] ? 2 : 1, static_cast<std::uint32_t>(i), bitsFloat(slots[i].peak.load()));
            lastExtreme[i] = x; lastInvalid[i] = n;
        }
    }

    bool readEvent(std::uint32_t sequence, Event& result) const noexcept
    {
        if (!sequence) return false;
        const auto& e = events[(sequence - 1) % eventCapacity];
        if (e.sequence.load() != sequence) return false;
        result.sequence = sequence; result.block = e.block.load(); result.preset = e.preset.load();
        result.kind = e.kind.load(); result.location = e.location.load(); result.value = e.value.load();
        result.sampleRate = e.sampleRate.load(); result.blockSize = e.blockSize.load(); result.channels = e.channels.load();
        return e.sequence.load() == sequence;
    }

private:
    std::uint32_t writeSequence = 0, currentPreset = 0;
    std::uint32_t lastExtreme[numSlots] = {}, lastInvalid[numSlots] = {};
};
}
