# Converted v2.4 bank

30 presets converted from the supplied `v2_4` folder. Originals are unchanged.
Copy `User Presets/V2_4 Converted` into the current instrument's User Presets folder.
The ZIP has that same folder structure. Audio files are not included.

601 modulation connections were reconstructed using the 2.4.0, 2.4.4 and 2.4.6
UI processor bindings, with later metadata used for saved controls absent from
their declared version. G1–G4 map to Track1–Track4. Sample references were checked
against the installed AudioFiles collection; duplicate candidates were verified
byte-identical with SHA-256. Paths use the portable `{AUDIO_FILES}` prefix.

The bank has compressor off, eight grains per voice, no Delay/Space delay-time
modulation, bipolar pan modulation, and all four stage labels enabled.
Polyphony, voice count, amplitude releases and normal/round-robin/crossfade
selection are retained where valid. All four LFO stages retain their individual
tables and step data. The preset Hold switch is cleared to avoid starting notes
on recall. Master gain is capped at -6 dB for initial audition headroom.

## Approximations

- Earlier global post effects are replicated per voice; shared feedback and tails differ.
- Legacy transport/read modes use current Normal playback. Fixed-grain modes use
  Scrub/Multi. Legacy pitch modes are remapped by meaning; Glide uses Detune.
- Legacy reset-source menus use the current LFO threshold trigger inputs.
- Obsolete macro processor assignments and modulation of macro controls are omitted.
  Saved direct musical controls and macro knob values remain.
- Values beyond the current ranges are clipped and recorded, including voice
  volume above 1, grain durations above 500 ms and pitch beyond ±12 semitones.
  Modulation depths are normalized to current matrix ranges and capped at ±1;
  differences in destination scaling and modulation curves can change the sound.
- `Misc/Qjive.preset` is skipped because `MicroFreak Bits/MfBits-30.aif` is missing.

`report.json` records source hashes, resolved samples, route counts, corrections,
approximations and unused legacy controls for each preset.

These are offline conversions: XML, sample existence, control ranges, matrix
destinations, pan polarity and the requested settings have been checked. No
native build or audio audition was performed. Headroom is not an audio-level
guarantee, particularly while the instrument's gain modulation is being revised.

Reproduce from the repository root:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 tools/convert_v24_presets.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tools -p 'test_convert_v24_presets.py'
```

The converter refuses to overwrite any output preset whose contents differ.
