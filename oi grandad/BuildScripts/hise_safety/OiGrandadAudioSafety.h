#pragma once

#include <cstdint>
#include <cstring>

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

    void prepare(double sampleRate) noexcept
    {
        releaseSamples = sampleRate > 0.0 ? sampleRate * 0.25 : 12000.0;
        gain = 1.0f;
        fault = false;
    }

    bool isFaulted() const noexcept { return fault; }

    void process(float* const* channels, int numChannels, int numSamples) noexcept
    {
        float peak = 0.0f;
        if (!fault)
        {
            for (int c = 0; c < numChannels; ++c)
                for (int i = 0; i < numSamples; ++i)
                {
                    const float v = channels[c][i];
                    if (!finite(v) || v > faultThreshold || v < -faultThreshold)
                        fault = true;
                    else
                    {
                        const float magnitude = v < 0.0f ? -v : v;
                        if (magnitude > peak)
                            peak = magnitude;
                    }
                }
        }

        if (fault)
        {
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
