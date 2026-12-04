# Gain overload investigation — 4 December 2026

Reported reproduction: load **CreepMidler**, then **Four Stretch**. Four Stretch
usually works from other states. Removing its fourth voice's tracking-to-volume
route prevents the reported overload. No audio was played during this investigation.

## Evidence from the supplied presets

Four Stretch contains `Track2 -> Voice_4_Volume`, unipolar additive mode 1,
intensity **0.2000000477**, no inversion or auxiliary modulation. Its voice 4
base volume is **0.3599999845**. Track2 tracks voice 2, with attack/decay/release
0 and sustain 1. With a normal source between 0 and 1, the additive result should
stay around 0.36–0.56. These are legal matrix settings.

CreepMidler has no tracking-source matrix connections. The current script
bypasses unused sources, so this transition enables Track2 after it was bypassed.
Both files save the tracking controls explicitly. A missing saved tracking ADSR
value is therefore not established as the explanation.

These presets have been through the v1 conversion and subsequent edits. The
converter introduced the tracking-source substitution (G2 -> Track2), which can
expose a different engine path. This does **not** establish that the converter
is the sole cause, or that manually created presets are immune. The suspect
connection is also available through the ordinary modulation UI.

## Confirmed weaknesses in the checked-out HISE source

- `MatrixModulator::calculateBlock` accumulates raw matrix routes without bounding
  the final normalized value. Identity output ranges bypass the conversion step.
- `GainEffect::applyEffect` uses a modulation value directly as a linear gain
  multiplier, without checking finiteness or the expected 0–1 range.
- The frontend `processBlock` had no unconditional final-output safety boundary.
  The disabled `USE_HARD_CLIPPER` option is not an adequate non-finite/runaway guard.

An out-of-range or non-finite tracking value can therefore reach gain processing.
Exactly what produces that value on this transition remains **unconfirmed**.
Source enable/reset state, modulation buffers and runtime timing require a
controlled offline reproduction or an instrumented native build.

## Implemented protection

The repository-owned patcher applies narrowly checked changes to HISE:

1. Bound matrix accumulation to 0–1 before physical-unit conversion; keep gain
   mode outputs and inactive gain values finite and within 0–1. Clamp normalized
   base values as well.
2. Validate the modulation factor where SimpleGain consumes it. Non-finite and
   negative factors become zero; factors above one become one.
3. Guard the final frontend output, after routing/rendering/downsampling, across
   **all** output channels. A common block gain limits peaks to 0.98; gain recovery
   is approximately 250 ms. Finite audio below that ceiling passes unchanged
   when the limiter is inactive. Channel balance is retained.
4. A non-finite sample or magnitude above 8 (+18 dBFS) mutes the **entire** output
   block and latches silence. A later preset cannot clear this latch. Host
   preparation/reinitialisation, including reopening the instance, resets it.

The final guard does not depend on preset content or the bypassable compressor.
It applies to newly compiled frontend plug-ins and standalone applications.
The HISE editor receives the gain-bound changes only if HISE itself is rebuilt;
its backend audio output does not use the frontend guard.

The limiter can affect legitimately hot patches; very hot patches can trigger
the latch. A finite sample ceiling is not a true-peak guarantee or a guarantee
of safe acoustic sound pressure. Host gain, output hardware and listening level
remain outside the plug-in's control. This is containment, not proof the
transition bug is resolved.

## Building and validating

CI applies `tools/apply_hise_audio_safety.py` after checking the HISE submodule pin
on macOS, Windows, Linux and Linux diagnostics builds. The changes are stored in
the parent repository and do not require committing a modified HISE submodule.
The export preparation helper applies them to its `--hise-source` checkout too.

For a manual build with another checkout, run from the Oi-Grandad root:

```sh
python3 tools/apply_hise_audio_safety.py --hise-source /Users/rick/Documents/GitHub/HISE
```

Rebuild the plug-in/standalone from that patched source. Exporting new XML or
loading these files into an already-built application does not install protection.
Rebuild the HISE application separately to obtain the gain checks in its editor.

Tests (no plug-in loading, playback or audio device):

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tools -p test_hise_audio_safety.py
clang++ -std=c++14 -O2 -ffast-math -I 'oi grandad/BuildScripts/hise_safety' tools/test_hise_audio_safety.cpp -o /tmp/og-audio-safety-test
/tmp/og-audio-safety-test
```

Fault-injection checks cover normal audio, channel balance, moderate overshoots,
NaN, both infinities, large signed values, whole-block muting and latch/reset
behaviour. The finiteness bit test uses a volatile classification to survive
finite-math optimisations. The patcher is checked for idempotence, line-ending
preservation and refusal of unknown upstream source without partial writes.

No complete instrument/HISE build, actual preset-transition reproduction, CPU
benchmark or audio-level measurement has been performed. Those remain required
before release. Reproduce into an offline file with physical output disconnected,
inspect levels and fault behaviour before any listening test.
