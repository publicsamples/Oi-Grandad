#include "OiGrandadAudioSafety.h"
#include <cassert>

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
}
