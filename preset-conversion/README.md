# Oi, Grandad! v1 → v2 conversion trial

## Full bank

Following acceptance of the trial, all **67 usable presets** have been generated
in `v2 samples & presets/User Presets/V1 Converted`. This includes the original
eight trial selections, so install the full bank instead of both banks if you
want to avoid duplicates. The other four source presets remain skipped.

The full bank uses the same mappings and −6 dB master headroom as the trial.
`full-report.json` lists every output and its approximations. The full archive
is `Oi_Grandad_V1_Converted.zip`. Round robin has not been changed as part of
this conversion; presets that select it retain that setting for the later fix.

To regenerate the full bank while the v2 AudioFiles folder is available:

```sh
python3 tools/convert_v1_presets.py --all --output 'v2 samples & presets/User Presets/V1 Converted' --report preset-conversion/full-report.json
```

If the v2 samples have been moved, append
`--sample-map preset-conversion/trial-report.json` to reuse the previously
byte-verified paths. The report records this explicitly, and does not claim
that destination files were rechecked. Source files must still exist.

## Original trial

Eight provisional presets are in `v2 samples & presets/User Presets/V1 Conversion Trial`.
The original libraries are untouched. This is a trial for auditioning before the
remaining library is generated. It is not an acoustically verified conversion.

## Fixed settings

| Control | Saved value | Behaviour |
| --- | ---: | --- |
| Poly | 1 | Monophonic |
| VoiceNumber | 4 | All four voices available |
| maxGrains1–4 | 4 | Menu item 4: 32 grains |
| release0–3 | 0 | No release stage |
| ResMode1–4 | 2 / 3 / 4 | Low / high / band pass |
| PostMode1–4 | 9 | Delay |
| PowerBtn1–4 | 0 | Voice containers enabled |
| MasterVol | −6 dB | Trial headroom; not a loudness match |
| MidiNote | 37 | MIDI note 60 for the Play button |

Hold is transient in v2 and is not serialized. Press Play or send MIDI after
loading. Voices with no source sample remain silent even though all four are enabled.

## Trial selection

| Preset | Useful comparison |
| --- | --- |
| 00 Initial Patch | Baseline playback, pitch, duration and levels |
| Grain Acid | Rhythmic grain and pitch modulation |
| Disco Grandad | Groove and delay |
| Bellicose | Noncentral pitch and slow envelopes |
| Another Grace | Ambient texture and modulation |
| DFsweeper | Filtering and legacy round robin |
| XF Bells | Four-voice crossfade |
| Scary | Dense grains and crossfade |

Use the supplied v2 audio collection. The trial includes no duplicate samples:
every rewritten sample reference is backed by a byte-identical file there.
Copy the `V1 Conversion Trial` bank into the User Presets folder used by v2, or
use these files directly if that is already the active content location.

Start with the same MIDI note (60) and a common tempo such as 120 BPM. Check
pitch and scan behaviour first, then modulator patterns, filtering, texture and
delay. Compare loudness after compensating for the deliberate −6 dB master
setting. The useful feedback is which preset differs and how: tuning, rhythm,
scan position, grain texture, filter, envelope, crossfade or level.

## Mapping and limitations

The converter reads `origin/v1` using `git show`, without changing branches. It
uses the v1 XML component-to-processor/parameter bindings to disambiguate names,
and the v2 UI definitions to obtain real destination IDs and ranges. It does not
copy controls merely because their names match. `trial-report.json` audits all
71 source presets, including the 63 that were not written in this trial.

### Samples

All sample matches require identical SHA-256 hashes, rather than just matching
filenames. Waveform `rangeStart` and `rangeEnd` are retained. There are 190 unique
references in the source bank: 184 have exact matches, six files are absent.
Skipping the four presets that use absent files leaves 67 candidates referencing
176 unique existing samples.

Skipped: **VD Groove**, **Try Arp**, **mf groove**, **Bunker**.

### Granular playback

Normal transport, single scrub position, forward grains and stack mixing are
used. Additional positions are initialized to the original position; glide,
scatter, bloom and diffusion are neutral. Maximum grains is always 32.

V1 density changes spawn spacing; v2 mix changes the weighting of a grain stack.
The approximation estimates v1 average overlap from grain length, pitch and
density, then maps overlap to v2's `1 + 31 × mix` coverage. This uses a 44.1 kHz
reference and 120 BPM for synced grain lengths. It is not a dry/wet conversion.
Density modulation uses the local slope of that approximation, with intensity
limits reported. The engines' scheduler, gain compensation and distribution
remain different.

V1 unsynced grain control is translated through its 20–1600 ms network range
and the core granulator's 800 ms limit in the checked-out HISE implementation.
V2's saved control range is 1–500 ms, so longer unsynced settings are capped and
reported. This is a material limitation for long-grain sounds. Synced grain
tempo indices are retained. Old `gmulti` values are retained when present,
although the v1 network examined has no connection for that parameter.

V1's quarter-length linear grain fades have no exact equivalent in v2's window
family. The trial uses a triangle/gate blend. Pan and pitch spread retain their
normalized amounts, with different distributions in the new engine.

### Pitch and envelopes

Saved v1 semitone controls, where present, take precedence. Older pitch knobs
are translated using their 1.25 centre as unity and the legacy pitch range/skew.
That mapping still needs a tuning comparison with the binary. Tempo-synced
pitch is mapped to v2 pitch sync, tempo and division controls.
The legacy pitch-depth route drives the sync tempo only; stale amounts are not
applied to normal pitch when sync is off.

Attack and decay are converted from normalized values through the legacy
time/skew ranges. Sustain is converted from linear amplitude to dB. Release is
always zero, as requested. Values beyond the new control ranges are capped and
listed per preset.

### Filter and delay

Filter type maps LP → 2, HP → 3, BP → 4. Cutoff, resonance and mix are mapped to
Poly FX, including the changed resonance macro skew. Moving the filter into the
polyphonic section and using another DSP implementation can change the sound.

Post FX is always Delay. Mix and feedback are translated; its feedback low pass
is opened. None of the source presets saves the delay-time controls present in
the v1 branch UI. The trial therefore uses the v1 delay network's unsynced
default, 1000 ms. This is a fallback, not a recovered preset value. V1 delay
tempo sync cannot be represented by this v2 delay module and is reported.

### Modulators and matrix

The twelve old sources map to LFO1–12. Patterns and table point data are decoded,
validated, and copied to all four corresponding v2 stages, with stage 1 selected.
Stage display packs (`TableVis1–12`) retain `[1, 1, 1, 1]`, keeping all four
numbered background boxes visible. Their contents do not select the active stage.
Legacy reverse direction is baked into reversed step/curve data. Free/note
trigger modes are retained. Source-driven resets are approximated through
v2 external trigger inputs; their threshold/reset timing can differ.

Most legacy depths become `2 × depth − 1`; pan depth is already bipolar and is
retained. Left/right pan routes use **bipolar** mode; pan-spread and the other
routes use signed intensities with unipolar source signals. A negative amount
alone does not imply that the source itself should be centred.
Both old position inputs route to the same primary scrub position. Duplicate
source/destination connections are summed. Out-of-range sums are capped and
reported. Grain-time modulation amounts account for the changed destination
range; nonlinear response and intermediate clipping cannot be reproduced exactly.

G1–G4 map to the corresponding v2 tracking envelopes. They are an approximation
of the old waveform-tracking sources. The old tracking/send ratio controls have
no direct equivalent. V1's source UI has some duplicate bindings: the later
saved binding wins, and the ignored duplicate is named in the report. This
includes the apparent seventh tempo-depth knob actually bound to source 1.

Round robin and enabled crossfade are mapped to Playback. Old crossfade curve
selection has no saved counterpart in the v2 UI examined, so the v2 curve is
used. Obsolete controls in three historical presets remain explicitly unmapped.

Unrelated macro, randomizer, new effect and modulation state is initialized
explicitly. No routes, samples or musical settings are borrowed from a v2 preset.
Old MIDI automation is not copied because the parameter layout has changed.

## Reproducing and checking

From the repository root:

```sh
python3 tools/convert_v1_presets.py --audit-only
python3 -m unittest discover -s tools -p 'test_convert_v1_presets.py' -v
python3 tools/convert_v1_presets.py
```

The default writes only the eight trial presets. Identical reruns are allowed;
an existing preset with different bytes is never overwritten. For a revised
trial use a new `--output` directory and `--report` filename. `--all` exists for
the subsequent full batch, after the trial's mapping has been reviewed.

The checks exercise all 67 candidates, all sample mappings, HISE binary payloads,
matrix source/destination validity, signed route handling, ranges, and the fixed
voice/filter/effect settings. They do not verify audio or successful loading in
the standalone. The supplied v2 app was opened and its controls inspected; its
preset browser was empty, and no trial preset has been loaded or auditioned.
No native build, installation, commit or push was performed.
