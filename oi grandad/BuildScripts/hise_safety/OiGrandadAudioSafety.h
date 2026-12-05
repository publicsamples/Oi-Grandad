#pragma once

#include <cstdint>
#include <cstring>
#include "OiGrandadAudioDiagnostics.h"

// Independent of JUCE so the actual safety code can be fault-injection tested
// without loading a plug-in or connecting an audio device.
namespace oi_grandad_safety
{
inline bool finite(float value) noexcept
{
    static_assert(sizeof(float) == sizeof(std::uint32_t), "Requires IEEE float32");
    std::uint32_t bits;
    std::memcpy(&bits, &value, sizeof(bits));
    // A bit test remains effective in release builds using -ffast-math.
    // Prevent finite-math optimisers from replacing the bit classification with
    // a floating-point assumption that NaN/Inf cannot occur.
    const volatile std::uint32_t classification = bits;
    return (classification & 0x7f800000u) != 0x7f800000u;
}

inline float normalizedGain(float value) noexcept
{
    if (!finite(value) || value < 0.0f)
        return 0.0f;
    return value > 1.0f ? 1.0f : value;
}

inline void boundNormalized(float* values, int count) noexcept
{
    for (int i = 0; i < count; ++i)
        values[i] = normalizedGain(values[i]);
}

class OutputGuard
{
public:
    static constexpr float ceiling = 0.98f;
    static constexpr float faultThreshold = 8.0f; // +18 dBFS: fail closed.

    void prepare(double sampleRate, Diagnostics* diagnostics = nullptr) noexcept
    {
        releaseSamples = sampleRate > 0.0 ? sampleRate * 0.25 : 12000.0;
        gain = 1.0f;
        fault = false;
        if (diagnostics)
        {
            diagnostics->sampleRate = static_cast<std::uint32_t>(sampleRate > 0 ? sampleRate : 0);
            diagnostics->latched = 0;
        }
    }

    bool isFaulted() const noexcept { return fault; }

    void process(float* const* channels, int numChannels, int numSamples, Diagnostics* diagnostics = nullptr) noexcept
    {
        float peak = 0.0f;
        float rawFinitePeak = 0.0f;
        if (!fault)
        {
            for (int c = 0; c < numChannels; ++c)
                for (int i = 0; i < numSamples; ++i)
                {
                    const float v = channels[c][i];
                    if (!finite(v) || v > faultThreshold || v < -faultThreshold)
                    {
                        if (!fault && diagnostics)
                        {
                            const auto reason = finite(v) ? 4u : 3u;
                            diagnostics->faultEntries.fetch_add(1);
                            std::uint32_t empty = 0;
                            if (diagnostics->firstFaultKind.compare_exchange_strong(empty, reason))
                            {
                                diagnostics->firstFaultChannel = static_cast<std::uint32_t>(c + 1);
                                diagnostics->firstFaultPreset = diagnostics->presetToken.load();
                                diagnostics->firstFaultBlock = diagnostics->blocks.load();
                                diagnostics->firstFaultSampleRate = diagnostics->sampleRate.load();
                                diagnostics->firstFaultBlockSize = diagnostics->blockSize.load();
                            }
                            diagnostics->event(reason, static_cast<std::uint32_t>(c + 1), finite(v) ? v : 0.0f);
                        }
                        fault = true;
                    }
                    else
                    {
                        const float magnitude = v < 0.0f ? -v : v;
                        if (magnitude > peak) peak = magnitude;
                    }
                    if (finite(v))
                    {
                        const float magnitude = v < 0.0f ? -v : v;
                        if (magnitude > rawFinitePeak) rawFinitePeak = magnitude;
                    }
                }
        }

        if (diagnostics) maximum(diagnostics->outputPeak, rawFinitePeak);
        if (fault)
        {
            if (diagnostics)
            {
                diagnostics->latched = 1;
                diagnostics->mutedBlocks.fetch_add(1, std::memory_order_relaxed);
            }
            // Mute the entire block, including samples preceding the fault, and
            // stay muted until the host prepares/reinitialises this instance.
            for (int c = 0; c < numChannels; ++c)
                for (int i = 0; i < numSamples; ++i)
                    channels[c][i] = 0.0f;
            return;
        }

        const float required = peak > ceiling ? ceiling / peak : 1.0f;
        const float release = static_cast<float>(numSamples / releaseSamples);
        gain += (1.0f - gain) * (release < 1.0f ? release : 1.0f);
        if (required < gain)
            gain = required;
        if (diagnostics)
        {
            if (required < 1.0f) diagnostics->limitedBlocks.fetch_add(1, std::memory_order_relaxed);
            if (gain < 0.9999f) diagnostics->recoveryBlocks.fetch_add(1, std::memory_order_relaxed);
            maximum(diagnostics->maxReduction, 1.0f - gain);
        }
        // One gain for every output channel preserves channel balance. The
        // current callback buffer provides lookahead, with no extra latency.
        for (int c = 0; c < numChannels; ++c)
            for (int i = 0; i < numSamples; ++i)
            {
                const float v = channels[c][i] * gain;
                channels[c][i] = v > ceiling ? ceiling : (v < -ceiling ? -ceiling : v);
            }
    }

private:
    double releaseSamples = 12000.0;
    float gain = 1.0f;
    bool fault = false;
};
}
