#!/usr/bin/env python3
"""Conservative, offline Oi, Grandad! v1 -> v2 trial preset converter.

Reads origin/v1 without checking it out. Never writes source presets or app settings.
The default is an eight-preset trial; --all is an explicit later batch operation.
See preset-conversion/README.md for the musical compromises.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "v1 samples & presets"
NEW = ROOT / "v2 samples & presets"
UI_PATH = "oi grandad/XmlPresetBackups/oi grandadUIData/oi grandadDesktop.xml"
OLD_XML = "oi grandad/XmlPresetBackups/oi grandad.xml"
ALPHABET = ".ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+"
TRIAL = {
    "00 Initial Patch", "Grain Acid", "Disco Grandad", "Bellicose",
    "Another Grace", "DFsweeper", "XF Bells", "Scary",
}
TEMPO_FACTORS = (4, 3, 2, 4 / 3, 1.5, 1, 2 / 3, .75, .5, 1 / 3,
                 .375, .25, 1 / 6, .1875, .125, 1 / 12, .09375, .0625, 1 / 24)
SUPPORTED = {"ScriptSlider", "ScriptButton", "ScriptComboBox", "ScriptSliderPack",
             "ScriptTable", "ScriptAudioWaveform"}


def clamp(v, lo=0.0, hi=1.0):
    return min(hi, max(lo, v))


def old_file(path):
    return subprocess.check_output(["git", "show", f"origin/v1:{path}"], cwd=ROOT)


def encode_floats(values):
    data = struct.pack("<" + "f" * len(values), *values)
    bits = int.from_bytes(data, "little")
    return str(len(data)) + "." + "".join(
        ALPHABET[(bits >> (6 * i)) & 63] for i in range((len(data) * 8 + 5) // 6))


def decode_floats(data):
    length, chars = data.split(".", 1)
    length = int(length)
    if length % 4 or length > 1_000_000:
        raise ValueError("Invalid HISE float payload length")
    bits = sum(ALPHABET.index(c) << (6 * i) for i, c in enumerate(chars))
    raw = bits.to_bytes((len(chars) * 6 + 7) // 8, "little")[:length]
    if len(raw) != length:
        raise ValueError("Truncated HISE payload")
    values = list(struct.unpack("<" + "f" * (length // 4), raw))
    if not all(math.isfinite(v) for v in values):
        raise ValueError("Nonfinite HISE data")
    return values


LINEAR_TABLE = encode_floats([0, 0, .5, 1, 1, .5])
ZERO_PACK = encode_floats([0] * 16)


def from_normalized(v, lo, hi, skew=1.0):
    return lo + (hi - lo) * clamp(v) ** (1 / skew)


def to_normalized(v, lo, hi, skew=1.0):
    return clamp((v - lo) / (hi - lo)) ** skew


def reverse_payload(data, table):
    values = decode_floats(data)
    if not table:
        return encode_floats(list(reversed(values)))
    if len(values) % 3:
        raise ValueError("Invalid table point payload")
    points = [values[i:i + 3] for i in range(0, len(values), 3)]
    result = []
    for j in range(len(points) - 1, -1, -1):
        # A table point stores the curvature of the segment ending at that point.
        result.extend([1 - points[j][0], points[j][1],
                       .5 if j == len(points) - 1 else 1 - points[j + 1][2]])
    return encode_floats(result)


class Samples:
    def __init__(self, mapping_report=None):
        self.by_name = {}
        self.hashes = {}
        self.cached = {}
        if mapping_report is not None:
            report = json.loads(Path(mapping_report).read_text())
            for preset in report["presets"]:
                for entry in preset.get("samples", []):
                    old, new = entry["from"], entry["to"]
                    if not old.startswith("{AUDIO_FILES}") or not new.startswith("{AUDIO_FILES}"):
                        raise ValueError("Invalid cached sample reference")
                    relative = Path(new.removeprefix("{AUDIO_FILES}"))
                    if relative.is_absolute() or ".." in relative.parts:
                        raise ValueError("Invalid cached sample path")
                    if old in self.cached and self.cached[old] != new:
                        raise ValueError(f"Conflicting cached sample mapping: {old}")
                    self.cached[old] = new
        if not (NEW / "AudioFiles").is_dir() and not self.cached:
            raise FileNotFoundError("V2 AudioFiles is absent. Supply --sample-map with the earlier verified report.")
        for path in sorted((NEW / "AudioFiles").rglob("*")):
            if path.is_file() and path.suffix.lower() in {".wav", ".aif", ".aiff", ".flac"}:
                self.by_name.setdefault(path.name.casefold(), []).append(path)

    def digest(self, path):
        if path not in self.hashes:
            self.hashes[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        return self.hashes[path]

    def resolve(self, reference):
        if not reference.startswith("{AUDIO_FILES}"):
            return None
        old = OLD / "AudioFiles" / reference.removeprefix("{AUDIO_FILES}")
        if not old.is_file():
            return None
        if reference in self.cached:
            return self.cached[reference]
        candidates = [p for p in self.by_name.get(old.name.casefold(), [])
                      if p.stat().st_size == old.stat().st_size and self.digest(p) == self.digest(old)]
        if not candidates:
            return None
        # Retain the old relative path when it still exists, otherwise choose a
        # stable shortest path among files whose actual bytes are identical.
        relative = old.relative_to(OLD / "AudioFiles")
        target = min(candidates, key=lambda p: (p.relative_to(NEW / "AudioFiles") != relative,
                                               len(p.parts), str(p)))
        return "{AUDIO_FILES}" + target.relative_to(NEW / "AudioFiles").as_posix()


class Converter:
    def __init__(self, mapping_report=None):
        self.old_root = ET.fromstring(old_file(OLD_XML))
        self.old_ui = {c.get("id"): c for c in self.old_root.iter("Component")}
        self.ui = {c.get("id"): c for c in ET.parse(ROOT / UI_PATH).getroot().iter("Component")}
        self.networks = {}
        self.samples = Samples(mapping_report)
        self.targets = {c.get("matrixTargetId") for c in self.ui.values() if c.get("matrixTargetId")}
        self.sources = [p.get("ID") for p in next(
            p for p in ET.parse(ROOT / "oi grandad/XmlPresetBackups/oi grandad.xml").getroot().iter("Processor")
            if p.get("ID") == "Global Modulator Container1"
        ).findall("./ChildProcessors/Processor/ChildProcessors/Processor")]

    def network(self, name):
        if name not in self.networks:
            self.networks[name] = ET.fromstring(old_file(f"oi grandad/DspNetworks/Networks/{name}.xml"))
        return self.networks[name]

    def old_default(self, network, parameter):
        p = self.network(network).find(f"./Node/Parameters/Parameter[@ID='{parameter}']")
        if p is None:
            raise ValueError(f"Missing network parameter: {network}.{parameter}")
        return float(p.get("Value", p.get("MinValue", 0)))

    def convert(self, source):
        old = ET.parse(source).getroot()
        self.old_controls = {c.get("id"): c for c in old.find("Content")}
        self.issues = []
        self.mapped = set()
        self.routes = {}
        self.sample_map = []
        self.bindings = {}
        # Respect saved control order when multiple legacy controls bind to the
        # same processor parameter. Never infer a parameter from its ID spelling.
        for c in old.find("Content"):
            meta = self.old_ui.get(c.get("id"))
            if meta is not None and meta.get("processorId") and meta.get("parameterId"):
                key = meta.get("processorId"), meta.get("parameterId")
                self.bindings[key] = c.get("id")
        self.controls = {}
        self.root = ET.Element("Preset", Version="2.5.0")
        content = ET.SubElement(self.root, "Content", Processor="ui")
        # Explicit neutral state, rather than copying another musical preset.
        for id, meta in self.ui.items():
            kind = meta.get("type")
            if kind not in SUPPORTED or meta.get("saveInPreset") == "0":
                continue
            lo, hi = sorted((float(meta.get("min", 0)), float(meta.get("max", 1))))
            value = float(meta.get("defaultValue", 0))
            if kind == "ScriptComboBox":
                value = max(1, value)
            else:
                value = clamp(value, lo, hi)
            control = ET.SubElement(content, "Control", type=kind, id=id, value=str(value))
            if kind == "ScriptSliderPack":
                control.set("data", encode_floats([1, 1, 1, 1]) if id.startswith("TableVis") else ZERO_PACK)
                control.set("value", "-1")
            elif kind == "ScriptTable":
                control.set("data", LINEAR_TABLE)
            elif kind == "ScriptAudioWaveform":
                control.attrib.update(data="", rangeStart="0", rangeEnd="0")
            self.controls[id] = control
        for c in old.iter("Control"):
            if c.get("type") == "ScriptAudioWaveform" and c.get("data"):
                target = self.samples.resolve(c.get("data"))
                if target is None:
                    return None, {"source": str(source.relative_to(OLD)), "status": "skipped",
                                  "reason": "missing or unmatched sample", "sample": c.get("data")}

        self.set("Poly", 1)
        # VoiceNumber is serialized before note-related controls (it clears Hold).
        self.set("VoiceNumber", 4)
        self.set("Playback", 1)
        self.set("MidiNote", 37)  # MIDI 60, the v1 Hold note.
        self.set("MasterVol", -6)  # Deliberate trial headroom, no loudness claim.
        self.set("MasterXf", 0)
        self.set("Smooth", 0)
        for voice in range(1, 5):
            self.voice(voice)
        for mod in range(1, 13):
            self.modulator(mod)
        self.crossfade()
        for i in range(1, 5):
            # Legacy G1..G4 were waveform tracking sources. v2 uses per-voice
            # tracking envelopes: this source substitution is deliberately flagged.
            self.set(f"EnvVoiceSel{i + 4}", i)
            self.set(f"EnvAtk{i}", 0)
            self.set(f"EnvDec{i}", 0)
            self.set(f"EnvSus{i}", 1)
            self.set(f"EnvRel{i}", 0)
            self.set(f"TrigPeak{i}", 0)
            self.set(f"EnvLoop{i}", 0)
        ET.SubElement(self.root, "MidiAutomation")
        ET.SubElement(self.root, "MPEData", Enabled="0")
        matrix = ET.SubElement(self.root, "MatrixData")
        for (target, index), amount in sorted(self.routes.items()):
            if abs(amount) < 1e-6:
                continue
            if abs(amount) > 1:
                self.warn(f"Combined route {self.sources[index]} -> {target} clipped to ±1.")
            ET.SubElement(matrix, "Connection", TargetId=target, Mode="2" if target.endswith("_Pan") else "1", SourceIndex=str(index),
                          Intensity=str(clamp(amount, -1, 1)), AuxIndex="-1", AuxIntensity="0", Inverted="0")
        self.validate()
        ignored = {}
        for id in set(self.old_controls) - self.mapped:
            meta = self.old_ui.get(id)
            if id in {"Hold", "Knob7", "mastervol"}:
                ignored[id] = "Transient/master UI state; do not start notes or overwrite per-voice levels."
            elif (meta is not None and meta.get("type") == "ScriptPanel") or id in {"presets", "envelopes1"}:
                ignored[id] = "Interface state."
            elif meta is not None and meta.get("parameterId"):
                key = meta.get("processorId"), meta.get("parameterId")
                if key in self.bindings and self.bindings[key] != id:
                    ignored[id] = f"Duplicate binding; later saved {self.bindings[key]} wins."
                elif meta.get("processorId", "").startswith("Script FX"):
                    ignored[id] = "Legacy tracking/send ratio has no direct v2 equivalent."
            elif id in {"ComboBox26", "ComboBox1", "ScriptSlider1", "ScriptSlider2", "ScriptSlider3"}:
                ignored[id] = "Inactive legacy crossfader settings."
        unknown = sorted(set(self.old_controls) - self.mapped - set(ignored))
        if unknown:
            self.warn("Historical saved controls absent from v1 branch UI: " + ", ".join(unknown) + ".")
        report = {"source": str(source.relative_to(OLD)), "status": "converted",
                  "source_version": old.get("Version"), "connections": len(matrix),
                  "samples": self.sample_map, "notes": self.issues,
                  "ignored_saved_controls": dict(sorted(ignored.items())),
                  "unmapped_saved_controls": unknown}
        return self.root, report

    def warn(self, message):
        if message not in self.issues:
            self.issues.append(message)

    def value(self, id, default=0):
        if id in self.old_controls:
            self.mapped.add(id)
            return float(self.old_controls[id].get("value", default))
        return float(default)

    def bound(self, processor, parameter, default=0):
        id = self.bindings.get((processor, parameter))
        return self.value(id, default) if id else float(default)

    def set(self, id, value):
        if id not in self.controls:
            # Non-saved macro mirrors are deliberately not invented.
            if id in self.ui and self.ui[id].get("saveInPreset") == "0":
                return
            raise ValueError(f"Unknown v2 saved control: {id}")
        meta = self.ui[id]
        if self.controls[id].get("type") in {"ScriptSlider", "ScriptButton", "ScriptComboBox"}:
            lo, hi = sorted((float(meta.get("min", 0)), float(meta.get("max", 1))))
            if meta.get("type") == "ScriptComboBox":
                lo = 1
            clipped = clamp(value, lo, hi)
            if abs(clipped - value) > 1e-5:
                self.warn(f"{id}: {value:.6g} limited to v2 range [{lo:g}, {hi:g}].")
            value = clipped
        self.controls[id].set("value", format(value, ".10g"))

    def route(self, selection, target, amount):
        if abs(amount) < 1e-6 or selection == 0:
            return
        selection = round(selection)
        if not 1 <= selection <= 16:
            self.warn(f"Invalid legacy modulation source {selection} for {target}; skipped.")
            return
        if target not in self.targets:
            raise ValueError(f"Unknown matrix target {target}")
        source = f"LFO{selection}" if selection <= 12 else f"Track{selection - 12}"
        if selection > 12:
            self.warn("G1–G4 waveform tracking replaced by the corresponding v2 tracking envelope; behaviour differs.")
        key = target, self.sources.index(source)
        self.routes[key] = self.routes.get(key, 0) + amount

    def voice(self, v):
        suffix = "" if v == 1 else str(v - 1)
        gran = "gran" if v == 1 else f"gran{v}"
        b = lambda p, d=0: self.bound(gran, p, d)
        vf = lambda p, d=0: self.value(p + suffix, d)
        self.set(f"maxGrains{v}", 4)
        self.set(f"PowerBtn{v}", 0)
        self.set(f"TransPort{v}", 1)
        self.set(f"StgSel{v}", 1)
        self.set(f"GrainXf{v}", 0)
        self.set(f"GrainDir{v}", 1)
        self.set(f"SpreadDirMode{v}", 1)
        self.set(f"GrainDirMode{v}", 1)
        self.set(f"PitchMode{v}", 1)
        self.set(f"Glide{v}", 0)
        self.set(f"Diff{v}", 0)
        self.set(f"Respawn{v}", 0)
        self.set(f"Jitter{v}", 0)
        self.set(f"Spawn{v}", 1)
        # V1's core grain uses linear fades over the outer quarters. v2 has a
        # different window family; a triangle/gate blend is only an approximation.
        self.set(f"WindowTempo{v}", .25)
        position = b("position", .5)
        self.set("pos" + suffix, position)
        for lane in "BCD":
            self.set(f"MultPos{lane}{v}", position)
        pitch_value = b("pitch", 1.25)
        # Legacy pitch control's centre is 1.25. Translate its normalized range
        # through the old core.granulator skew before expressing it in semitones.
        ratio = from_normalized((pitch_value - .5) / 1.5, .5, 2, .6309297535714574)
        semitones = 12 * math.log2(ratio)
        if (gran, "smei") in self.bindings:
            semitones = b("smei", 0)
            self.warn(f"Voice {v}: saved semitone control used in preference to legacy pitch-ratio knob.")
        self.set("pitch" + suffix, semitones)
        if (gran, "smei") not in self.bindings:
            self.warn(f"Voice {v}: legacy pitch mapping uses the 1.25 unity centre; confirm tuning by ear.")
        pitch_sync = self.value(f"psync{v}", 0)
        self.set(f"PtichSync{v}", pitch_sync)
        # Pma3 maps the pitch knob to a tempo index in v1's sync mode.
        self.set(f"PitchTempo{v}", round(clamp((pitch_value - .5) / 1.5) * 18))
        self.set(f"PitchDiv{v}", b("pmulti", 1))
        grain_sync = self.value(f"gsync{v}", 0)
        self.set(f"GrainSync{v}", grain_sync)
        grain_ms = min(800, from_normalized(b("grain2", .5), 20, 1600))
        self.set(f"grainsize{v}", grain_ms)
        self.set(f"graintempo{v}", round(b("grain", 5)))
        self.set(f"graindiv{v}", self.value(f"gmulti{v}", 1))
        effective_grain_ms = grain_ms
        if grain_sync:
            index = int(clamp(round(b("grain", 5)), 0, 18))
            effective_grain_ms = min(800, 500 * TEMPO_FACTORS[index] * self.value(f"gmulti{v}", 1))
            self.warn(f"Voice {v}: density overlap estimated at 120 BPM; grain duration itself remains tempo-synced.")
        density = b("dense", 0)
        # Estimate average overlap: old interval = length / ratio * (1-d)/2,
        # with a 400-sample floor. Use v2's 1 + 31*mix stack coverage.
        length_samples = effective_grain_ms * 44.1
        interval = max(400, length_samples / ratio * (1 - clamp(density, 0, .99)) / 2)
        coverage = clamp(length_samples / interval, 1, 32)
        self.set(f"Dense{v}", (coverage - 1) / 31)
        self.warn("Density -> mix is an overlap approximation at 44.1 kHz; grain scheduling and sound differ.")
        self.warn("Grain window uses a v2 triangle/gate blend in place of v1's trapezoid.")
        self.set("spread" + suffix, b("spread", 0))
        self.set("det" + suffix, b("detune", 0))
        self.warn("Pitch spread and pan spread retain normalized amounts but use v2's grain distribution.")
        self.set(f"attack{v - 1}", from_normalized(b("atk", 0), 0, 80000, .1976716816425323))
        self.set(f"decay{v - 1}", from_normalized(b("dcy", 1), 0, 10000, .1976716816425323))
        sustain = b("sus", 1)
        self.set(f"sustain{v - 1}", max(-100, 20 * math.log10(sustain)) if sustain > 0 else -100)
        self.set(f"release{v - 1}", 0)
        self.set(f"Vol{v - 1}", self.bound(f"vol{v}", "vol", .5))
        self.set(f"FinVol{v}", 0)
        self.set(f"pan{v - 1}", 2 * self.bound(f"pan{v}", "Pan", .5) - 1)
        filt = lambda p, d=0: self.bound(f"filter{v}", p, d)
        self.set(f"ResMode{v}", {1: 2, 2: 3, 3: 4}.get(round(filt("type", 1)), 2))
        self.set(f"PolyMix{v}", filt("Mix", 0))
        self.set(f"PolyMeta{v}", filt("cut", 1))
        # Resonance's macro range carries an additional skew in v2.
        self.set(f"PolyMetaB{v}", clamp(filt("res", 0)) ** .8589466150147589)
        delay = lambda p, d=0: self.bound(f"del{v}", p, d)
        self.set(f"PostMode{v}", 9)
        self.set(f"PostMix{v}", delay("dmix", 0))
        self.set(f"PostMeta{3 * (v - 1) + 2}", 1)  # Open feedback low pass.
        self.set(f"PostMeta{3 * (v - 1) + 3}", clamp(delay("dfeed", .5) / .8))
        # None of the supplied v1 presets stores DelayTime/DelayTimesync. Use the
        # v1 network's explicit unsynced default, not state from a previous load.
        old_time = self.old_default("delay", "timenosync") * 1000
        self.set(f"PostMeta{3 * (v - 1) + 1}", to_normalized(old_time, 0, 1000, .3010300099849701))
        self.warn("Delay time is absent from the source preset: using v1 network default 1000 ms.")
        if self.value(f"delaysync{v}", 0):
            self.warn(f"Voice {v}: v1 delay tempo sync cannot be retained by v2 Post FX Delay; using fixed time.")
        output = "OutputSelector" + suffix
        self.set(output, self.value(output, 1))
        waveform = "AudioWaveform" + suffix
        control = self.old_controls.get(waveform)
        if control is not None:
            self.mapped.add(waveform)
            reference = control.get("data", "")
            target = self.samples.resolve(reference) if reference else ""
            self.controls[waveform].attrib.update(data=target, rangeStart=control.get("rangeStart", "0"),
                                                  rangeEnd=control.get("rangeEnd", "0"))
            if reference:
                self.sample_map.append({"from": reference, "to": target})
        # Both legacy position inputs add to the same position, not Multi B/C/D.
        for selector, depth, target in [
            ("posmoddest", "position mod", "PositionA"),
            ("posdest2", "posmod2", "PositionA"),
            ("densedest", "densemod", "GrainMix"),
            ("spreaddest", "spreadmod", "PanSpread"),
            ("detunedest", "detunemod", "PitchSpread"),
            ("pmoddest", "pmod", "PitchTempo" if pitch_sync else "Pitch"),
            ("graindest", "grainmod", "GrainTempo" if grain_sync else "GrainMs"),
        ]:
            amount = 2 * b(depth, .5) - 1
            if depth == "pmod" and not pitch_sync:
                # In v1 Pma3 drives tempo_sync.Tempo only. Its controls are
                # hidden in normal pitch mode, so stale saved depth is inactive.
                if abs(amount) > 1e-6:
                    self.warn(f"Voice {v}: inactive v1 sync-pitch modulation was not applied to normal pitch.")
                continue
            if target == "GrainMs":
                amount *= 1580 / 499
            if target == "GrainTempo":
                amount *= 13 / 18
            if target == "GrainMix" and abs(amount) > 1e-6:
                # Local slope of overlap approximation; retain original sign.
                amount *= min(4, 2 * ratio / (31 * max(.01, 1 - density) ** 2))
            self.route(b(selector, 0), f"Voice_{v}_{target}", amount)
        for processor, selector, depth, target, bipolar in [
            (f"filter{v}", "cutdets", "cutmod", self.ui[f"PolyMeta{v}"].get("matrixTargetId"), False),
            (f"del{v}", "ddest", "dmod", f"Voice_{v}_PostFX_Meta1", False),
            (f"vol{v}", "voldest", "volmod", f"Voice_{v}_Volume", False),
            (f"pan{v}", "pandest", "panmod", f"Voice_{v}_Pan", True),
        ]:
            amount = self.bound(processor, depth, 0 if bipolar else .5)
            if not bipolar:
                amount = 2 * amount - 1
            self.route(self.bound(processor, selector, 0), target, amount)

    def modulator(self, i):
        proc = f"s{i}"
        b = lambda p, d=0: self.bound(proc, p, d)
        self.set(f"tempo{i}", round(b("tempo", 0)))
        self.set(f"Div{i}", b("multi", 1))
        self.set(f"OneShot{i}", b("onshot", 0))
        self.set(f"Stage{i}", 1)
        type_id = ["seq1type1", "seq1type2", "seqtype3", "seqtype4", "seqtype5", "seqtype6",
                   "stype1", "stype2", "stype3", "stype4", "stype5", "stype6"][i - 1]
        self.set(f"ModType{i}", self.value(type_id, 0))
        reverse = b("dir", 0) >= .5
        # Read by processor binding and index, not by overlapping slider-pack IDs.
        for kind in ["ScriptSliderPack", "ScriptTable"]:
            candidates = [c for c in self.old_controls.values()
                          if c.get("type") == kind and c.get("id") in self.old_ui
                          and self.old_ui[c.get("id")].get("processorId") == proc]
            if candidates:
                selected = candidates[-1]
                self.mapped.update(c.get("id") for c in candidates)
                data = selected.get("data") or (ZERO_PACK if kind == "ScriptSliderPack" else LINEAR_TABLE)
                decode_floats(data)
                if reverse:
                    data = reverse_payload(data, kind == "ScriptTable")
                targets = [id for id, meta in self.ui.items()
                           if meta.get("processorId") == f"LFO{i}" and meta.get("type") == kind
                           and not id.startswith("TableVis") and id in self.controls]
                for id in targets:
                    self.controls[id].set("data", data)
                    self.controls[id].set("value", "-1" if kind == "ScriptSliderPack" else "0")
        trigger = round(b("keysync", 1))
        self.set(f"TrigSel{i}", trigger if trigger in (1, 2) else 4)
        self.set(f"ExtTrig{i}", 0 if trigger > 2 else 1)
        if trigger > 2:
            self.route(trigger - 2, f"LFO{i}_ExtTrig", 1)
            self.warn("Modulator-driven reset approximated with v2 threshold trigger inputs.")
        amount = 2 * b("tempomod", .5) - 1
        self.route(b("moddest", 0), f"LFO{i}_Tempo", amount)

    def crossfade(self):
        if self.value("Enable", 0):
            self.set("Playback", 2)
        if self.value("xfade", 0):
            self.set("Playback", 3)
            self.set("MasterXf", self.value("ScriptSlider1", 0))
            self.set("Smooth", self.value("ScriptSlider3", 0))
            self.route(self.value("ComboBox1", 0), "Master_Xfade", self.value("ScriptSlider2", 0))
            mode = self.value("ComboBox26", 1)
            self.warn(f"Legacy crossfade curve selection {mode:g} has no saved v2 curve selector; using v2's curve.")

    def validate(self):
        for control in self.controls.values():
            value = float(control.get("value"))
            if not math.isfinite(value):
                raise ValueError(f"Nonfinite control: {control.get('id')}")
            if control.get("type") in {"ScriptSliderPack", "ScriptTable"}:
                decode_floats(control.get("data"))
        for v in range(1, 5):
            expected = {f"maxGrains{v}": 4, f"release{v - 1}": 0, f"PostMode{v}": 9,
                        "Poly": 1, "VoiceNumber": 4}
            for id, value in expected.items():
                if float(self.controls[id].get("value")) != value:
                    raise ValueError(f"Invariant failed: {id}")
            if float(self.controls[f"ResMode{v}"].get("value")) not in (2, 3, 4):
                raise ValueError("Invalid filter mode")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="Convert entire library instead of trial selection")
    parser.add_argument("--audit-only", action="store_true", help="Validate and report without writing presets")
    parser.add_argument("--output", type=Path, default=NEW / "User Presets/V1 Conversion Trial")
    parser.add_argument("--report", type=Path, default=ROOT / "preset-conversion/trial-report.json")
    parser.add_argument("--sample-map", type=Path, help="Reuse sample mappings from an earlier byte-verified report")
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.report = args.report.resolve()
    converter = Converter(args.sample_map)
    results = []
    for path in sorted((OLD / "User Presets").rglob("*.preset")):
        root, report = converter.convert(path)
        selected = args.all or path.stem in TRIAL
        report["selected"] = selected
        if root is not None and selected and not args.audit_only:
            output = args.output / path.parent.name / path.name
            output.parent.mkdir(parents=True, exist_ok=True)
            ET.indent(root, space="  ")
            data = ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"
            # Only deterministic converter-owned output is replaced on reruns.
            if output.exists() and output.read_bytes() != data:
                raise FileExistsError(f"Output differs; choose a new --output folder: {output}")
            output.write_bytes(data)
            report["output"] = str(output.relative_to(ROOT))
        results.append(report)
    summary = {"converted_candidates": sum(r["status"] == "converted" for r in results),
               "skipped": sum(r["status"] == "skipped" for r in results),
               "written": sum("output" in r for r in results),
               "source_ref": subprocess.check_output(["git", "rev-parse", "origin/v1"], cwd=ROOT, text=True).strip(),
               "trial_headroom_db": -6, "auditioned": False, "presets": results}
    summary["sample_verification"] = (
        {"method": "reused earlier byte-verified mappings", "report": str(args.sample_map.resolve()),
         "report_sha256": hashlib.sha256(args.sample_map.read_bytes()).hexdigest(),
         "destination_files_rechecked": False}
        if args.sample_map else {"method": "byte-identical SHA-256 matches", "destination_files_rechecked": True})
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "presets"}, indent=2))


if __name__ == "__main__":
    main()
