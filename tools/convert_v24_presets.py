#!/usr/bin/env python3
"""Offline, separate-bank migration of the supplied 2.4 presets. No audio playback."""
import hashlib
import json
import math
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
import zipfile

from convert_v1_presets import (ROOT, UI_PATH, SUPPORTED, LINEAR_TABLE,
                                ZERO_PACK, encode_floats, decode_floats, clamp)

SOURCE = ROOT / 'v2_4'
OUTPUT = ROOT / 'preset-conversion/v24/User Presets/V2_4 Converted'
AUDIO = Path('/Library/Application Support/modularsamples/oi grandad/AudioFiles')


def version_ui(tag):
    return {c.get('id'): c for c in ET.fromstring(subprocess.check_output(
        ['git', 'show', f'{tag}:{UI_PATH}'], cwd=ROOT)).iter('Component')}


def limits(meta):
    if meta.get('type') == 'ScriptComboBox':
        return 1, max(1, len(meta.get('items', '').strip().splitlines()), float(meta.get('max', 1)))
    return sorted((float(meta.get('min', 0)), float(meta.get('max', 1))))


class Converter:
    def __init__(self):
        self.ui = {c.get('id'): c for c in ET.parse(ROOT / UI_PATH).iter('Component')}
        self.versions = {tag: version_ui(tag) for tag in ['2.4.0', '2.4.4', '2.4.6']}
        snapshot = ET.parse(ROOT / 'oi grandad/XmlPresetBackups/oi grandad.xml')
        container = next(p for p in snapshot.iter('Processor') if p.get('ID') == 'Global Modulator Container1')
        self.sources = [p.get('ID') for p in container.findall('./ChildProcessors/Processor/ChildProcessors/Processor')]
        self.targets = {c.get('matrixTargetId') for c in self.ui.values() if c.get('matrixTargetId')}
        self.samples = {}
        for p in sorted(AUDIO.rglob('*')):
            if p.is_file() and p.suffix.lower() in {'.wav', '.aif', '.aiff', '.flac'}:
                self.samples.setdefault(p.name.casefold(), []).append(p)

    def value(self, id, default=0):
        if id not in self.old:
            return default
        self.used.add(id)
        return float(self.old[id].get('value', default))

    def set(self, id, value):
        if id not in self.controls:
            return
        lo, hi = limits(self.ui[id])
        clipped = clamp(value, lo, hi)
        if value != clipped:
            self.notes.append(f'{id}: {value:g} limited to [{lo:g}, {hi:g}].')
        self.controls[id].set('value', format(clipped, '.10g'))

    def bound(self, processor, parameter, default=0):
        return self.value(self.bindings.get((processor, parameter)), default)

    def route(self, selection, target, amount):
        if abs(amount) < 1e-6 or not selection:
            return
        selection = round(selection)
        if not 1 <= selection <= 16:
            self.notes.append(f'Invalid source {selection} for {target}; omitted.')
            return
        if target not in self.targets:
            raise ValueError(f'Unknown target {target}')
        source = f'LFO{selection}' if selection <= 12 else f'Track{selection - 12}'
        if source in self.bypassed:
            self.notes.append(f'{source} was bypassed; its route to {target} omitted.')
            return
        key = target, self.sources.index(source)
        self.routes[key] = self.routes.get(key, 0) + amount

    def pair(self, proc, src, depth, target, fallback=None):
        selection = self.bound(proc, src)
        id = self.bindings.get((proc, depth))
        if id is None and fallback:
            id = fallback
        if id is None or not selection:
            return
        amount = self.value(id)
        meta = self.old_ui.get(id, {})
        # Signed controls already have a zero centre. Only legacy 0..1
        # modulation-depth controls require recentering.
        if float(meta.get('min', 0)) == 0:
            amount = 2 * amount - 1
        self.route(selection, target, amount)

    def convert(self, path):
        original = ET.parse(path).getroot()
        self.old = {c.get('id'): c for c in original.find('Content')}
        self.used, self.notes, self.routes = set(), [], {}
        tag = original.get('Version')
        self.old_ui = dict(self.versions[tag])
        # These banks retain some controls introduced after their Version tag.
        # Use later metadata only for IDs absent from the declared version.
        supplemental = sorted(set(self.old) - set(self.old_ui))
        for id in supplemental:
            if id in self.versions['2.4.6']:
                self.old_ui[id] = self.versions['2.4.6'][id]
        self.bindings = {}
        for id in self.old:
            m = self.old_ui.get(id, {})
            if m.get('processorId') and m.get('parameterId'):
                self.bindings[m.get('processorId'), m.get('parameterId')] = id
        self.bypassed = {f'LFO{i}' for i in range(1, 13) if self.value(f'Direction{i}') >= .5}
        report = dict(source=str(path.relative_to(SOURCE)), source_version=tag,
                      source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                      supplemental_metadata=supplemental, samples=[])
        # Resolve every sample before creating an output. Identically named
        # duplicates must be byte-identical; otherwise do not guess.
        sample_refs = {}
        for c in self.old.values():
            if c.get('type') != 'ScriptAudioWaveform' or not c.get('data'):
                continue
            ref = c.get('data')
            relative = ref.removeprefix('{AUDIO_FILES}') if ref.startswith('{AUDIO_FILES}') else ref.split('/AudioFiles/')[-1]
            candidates = self.samples.get(Path(relative).name.casefold(), [])
            exact = AUDIO / relative
            if exact in candidates:
                chosen = exact
            elif candidates and len({hashlib.sha256(p.read_bytes()).hexdigest() for p in candidates}) == 1:
                chosen = min(candidates, key=lambda p: (len(p.parts), str(p)))
            else:
                report.update(status='skipped', reason='missing or ambiguous sample', sample=ref)
                return None, report
            sample_refs[ref] = '{AUDIO_FILES}' + chosen.relative_to(AUDIO).as_posix()
            report['samples'].append(dict(source=ref, target=sample_refs[ref],
                sha256=hashlib.sha256(chosen.read_bytes()).hexdigest()))
        root = ET.Element('Preset', Version='2.5.0')
        content = ET.SubElement(root, 'Content', Processor='ui')
        self.controls = {}
        for id, meta in self.ui.items():
            kind = meta.get('type')
            if kind not in SUPPORTED or meta.get('saveInPreset') == '0':
                continue
            c = ET.SubElement(content, 'Control', type=kind, id=id, value='0')
            self.controls[id] = c
            self.set(id, float(meta.get('defaultValue', limits(meta)[0])))
            if kind in {'ScriptTable', 'ScriptSliderPack'}:
                c.set('data', LINEAR_TABLE if kind == 'ScriptTable' else ZERO_PACK)
                c.set('value', '0' if kind == 'ScriptTable' else '-1')
            elif kind == 'ScriptAudioWaveform':
                c.attrib.update(data='', rangeStart='0', rangeEnd='0')
            old = self.old.get(id)
            if old is not None and old.get('type') == kind:
                self.used.add(id)
                if kind in {'ScriptTable', 'ScriptSliderPack', 'ScriptAudioWaveform'}:
                    c.attrib.update({k: v for k, v in old.attrib.items() if k not in {'id', 'type'}})
                    if kind == 'ScriptAudioWaveform' and c.get('data'):
                        c.set('data', sample_refs[c.get('data')])
                else:
                    self.set(id, self.value(id))
        # Stage payload IDs are not an authority: match processor and data index.
        for id, old in self.old.items():
            kind = old.get('type')
            m = self.old_ui.get(id, {})
            proc = m.get('processorId', '')
            if kind not in {'ScriptTable', 'ScriptSliderPack'} or not proc.startswith('s') or not proc[1:].isdigit():
                continue
            index_key = 'tableIndex' if kind == 'ScriptTable' else 'SliderPackIndex'
            index = m.get(index_key, '0')
            for targetid, target in self.ui.items():
                if (targetid in self.controls and target.get('type') == kind
                        and target.get('processorId') == 'LFO' + proc[1:]
                        and target.get(index_key, '0') == index):
                    self.controls[targetid].set('data', old.get('data') or (LINEAR_TABLE if kind == 'ScriptTable' else ZERO_PACK))
                    self.used.add(id)
        for c in self.controls.values():
            if c.get('type') in {'ScriptTable', 'ScriptSliderPack'} and not c.get('data'):
                c.set('data', LINEAR_TABLE if c.get('type') == 'ScriptTable' else ZERO_PACK)
        # Rebind changed IDs using actual processor parameters, including the
        # swapped PostMeta4/PostMeta5 names and Track envelope input selectors.
        for id, m in self.ui.items():
            proc, param = m.get('processorId', ''), m.get('parameterId', '')
            oldproc = 's' + proc[3:] if proc.startswith('LFO') else ('ENV' + proc[5:] if proc.startswith('Track') else proc)
            oldparam = {'Resonance': 'ResLp', 'FxMix': 'ResoMix', 'GrainMix': 'Dense',
                        'GrainMs': 'GrainSize', 'PhaseScatter': 'Scatter', 'WindowShape': 'WinShape',
                        'PitchSpread': 'PitchSprd'}.get(param, param)
            key = oldproc, oldparam
            if key in self.bindings and id in self.controls and self.controls[id].get('type') in {'ScriptSlider', 'ScriptButton', 'ScriptComboBox'}:
                self.set(id, self.bound(*key))
        self.set('Hold', 0)
        self.set('CompPower', 1)
        master = self.value('MasterVol', -6)
        self.set('MasterVol', min(master, -6))
        if master > -6:
            self.notes.append(f'Master level reduced from {master:g} dB to -6 dB for audition headroom; loudness is not verified.')
        for v in range(1, 5):
            suffix = '' if v == 1 else str(v - 1)
            proc = f'Granular{v}'
            self.set(f'maxGrains{v}', 2)
            self.set(f'TransPort{v}', 1)
            if self.value(f'TransPort{v}', self.value('TransportMode', 1)) != 1 or self.value(f'Read{v}', self.value('ReadMode', 2)) != 2:
                self.notes.append(f'Voice {v}: legacy transport/read modes approximated by Normal (legacy time-invariant playback).')
            self.set(f'StgSel{v}', 1 + (round(self.value(f'StgSel{v}', 1)) - 1) % 2)
            if self.value(f'StgSel{v}', 1) > 2:
                self.notes.append(f'Voice {v}: fixed-grain mode approximated by Scrub/Multi.')
            pitchmode = round(self.value(f'PitchMode{v}', 1))
            self.set(f'PtichSync{v}', int(pitchmode == 3))
            self.set(f'PitchMode{v}', pitchmode if pitchmode <= 2 else (pitchmode - 2 if pitchmode >= 5 else 1))
            if pitchmode == 4:
                self.notes.append(f'Voice {v}: legacy Glide pitch mode approximated by Detune.')
            pairs = [('gainSrc', 'GainMod', f'Voice_{v}_Volume'),
                     ('PanSrc', 'PanMod', f'Voice_{v}_Pan'),
                     ('PitchSprdSrc', 'PitchSprdMod', f'Voice_{v}_PitchSpread'),
                     ('PitchSrc', 'PitchMod', f'Voice_{v}_PitchTempo' if pitchmode == 3 else f'Voice_{v}_Pitch'),
                     ('DenseSrc', 'DenseMod', f'Voice_{v}_GrainMix'),
                     ('SpreadSrc', 'SpreadMod', f'Voice_{v}_PanSpread'),
                     ('ScatterSrc', 'ScatterMod', f'Voice_{v}_GrainDensity'),
                     ('ResPitchSrc', 'RespPitchMod', self.ui[f'PolyMeta{v}'].get('matrixTargetId')),
                     ('ResLpSrc', 'ResLpMod', f'Voice_{v}_FX_Meta_2'),
                     ('ResoSrc', 'ResoMixMod', f'Voice_{v}_FX_Mix')]
            grain_target = self.ui[f'graintempo{v}' if self.value(f'GrainSync{v}') else f'grainsize{v}'].get('matrixTargetId')
            pairs.append(('GrainSrc', 'GrainMod', grain_target))
            win_src = 'WinShapeSrc' if (proc, 'WinShapeSrc') in self.bindings else 'WinSrc'
            pairs.append((win_src, 'WinShapeMod', f'Voice_{v}_WindowShape'))
            for src, depth, target in pairs:
                self.pair(proc, src, depth, target)
            self.route(self.value('pos1modsel' + suffix), f'Voice_{v}_PositionA', self.value('posmod' + suffix))
            for n, letter in [(2, 'B'), (3, 'C'), (4, 'D')]:
                self.pair(proc, f'Pos{n}Src', f'Pos{n}Mod', f'Voice_{v}_Position{letter}')
            # Older 2.4 snapshots have one global post effect. Replicate it
            # per voice, documenting the different signal topology.
            final = f'Final{v}' if (f'Final{v}', 'ResPitch') in self.bindings else 'Final1'
            if final == 'Final1' and v > 1:
                self.set(f'PostMode{v}', self.value('PostMode1', 1))
                self.notes.append('Global post effect replicated per voice; shared feedback/reverb tails will differ.')
            for param, targetid in [('ResPitch', f'PostMeta{3*v-2}'), ('ResLp', f'PostMeta{3*v-1}'),
                                    ('Meta', f'PostMeta{3*v}'), ('ResoMix', f'PostMix{v}')]:
                self.set(targetid, self.bound(final, param, float(self.controls[targetid].get('value'))))
            for src, depth, target in [('ResPitchSrc', 'RespPitchMod', f'Voice_{v}_PostFX_Meta1'),
                                       ('ResLpSrc', 'ResLpMod', f'Voice_{v}_PostFX_Meta2'),
                                       ('MetaSrc', 'MetaMod', f'Voice_{v}_PostFX_Meta3'),
                                       ('ResoSrc', 'ResoMixMod', f'Voice_{v}_PostFX_Mix')]:
                if src == 'ResPitchSrc' and float(self.controls[f'PostMode{v}'].get('value')) in (9, 10):
                    if self.bound(final, src) and self.bound(final, depth):
                        self.notes.append(f'Voice {v}: delay-time modulation removed.')
                    continue
                self.pair(final, src, depth, target)
        for i in range(1, 13):
            self.controls[f'TableVis{i}'].set('data', encode_floats([1]*4))
            trigger = round(self.value(f'TrigSel{i}', 1))
            self.set(f'TrigSel{i}', 3 if trigger == 19 else (4 if 3 <= trigger <= 18 else max(1, trigger)))
            self.set(f'ExtTrig{i}', 0 if 3 <= trigger <= 18 else 1)
            if 3 <= trigger <= 18:
                self.route(trigger - 2, f'LFO{i}_ExtTrig', 1)
                self.notes.append('Legacy modulator reset sources use current threshold trigger inputs.')
            self.pair(f's{i}', 'moddest', 'tempomod', f'LFO{i}_Tempo')
            self.pair(f's{i}', 'morphmodest', 'morphmod', f'LFO{i}_Stage')
        self.route(self.value('ComboBox1'), 'Master_Xfade', self.value('XfModMaster'))
        ET.SubElement(root, 'MidiAutomation')
        ET.SubElement(root, 'MPEData', Enabled='0')
        # Legacy macro processor IDs/parameter indices are no longer valid.
        # Preserve their current values through the corresponding saved UI,
        # rather than replaying obsolete processor assignments.
        if original.find('macro_controls') is not None:
            self.notes.append('Obsolete macro processor assignments omitted; direct musical controls retained.')
        for i in range(1, 9):
            if self.value(f'MacroScr{i}') and abs(self.value(f'MacroMod{i}')) > 1e-6:
                self.notes.append(f'Legacy modulation of macro {i} has no direct current matrix target; omitted.')
        matrix = ET.SubElement(root, 'MatrixData')
        for (target, index), amount in sorted(self.routes.items()):
            if abs(amount) > 1:
                self.notes.append(f'{self.sources[index]} -> {target}: depth {amount:g} limited to ±1.')
            ET.SubElement(matrix, 'Connection', TargetId=target, SourceIndex=str(index),
                          Mode='2' if target.endswith('_Pan') else '1', Intensity=str(clamp(amount, -1, 1)),
                          AuxIndex='-1', AuxIntensity='0', Inverted='0')
        report.update(status='converted', connections=len(matrix), notes=sorted(set(self.notes)),
                      unused_legacy_controls=sorted(set(self.old) - self.used))
        validate(root, self.ui, self.sources, self.targets)
        return root, report


def validate(root, ui, sources, targets):
    controls = {c.get('id'): c for c in root.find('Content')}
    for id, c in controls.items():
        assert math.isfinite(float(c.get('value'))), id
        kind = c.get('type')
        if kind in {'ScriptTable', 'ScriptSliderPack'}:
            decode_floats(c.get('data'))
        elif kind in {'ScriptSlider', 'ScriptButton', 'ScriptComboBox'}:
            lo, hi = limits(ui[id])
            assert lo - 1e-7 * max(1, abs(lo)) <= float(c.get('value')) <= hi + 1e-7 * max(1, abs(hi)), id
        elif kind == 'ScriptAudioWaveform' and c.get('data'):
            assert c.get('data').startswith('{AUDIO_FILES}')
            assert (AUDIO / c.get('data').removeprefix('{AUDIO_FILES}')).is_file()
    assert float(controls['CompPower'].get('value')) == 1
    for v in range(1, 5):
        assert float(controls[f'maxGrains{v}'].get('value')) == 2
    for i in range(1, 13):
        assert decode_floats(controls[f'TableVis{i}'].get('data')) == [1]*4
    for c in root.find('MatrixData'):
        target = c.get('TargetId')
        assert target in targets and 0 <= int(c.get('SourceIndex')) < len(sources)
        assert -1 <= float(c.get('Intensity')) <= 1
        if target.endswith('_Pan'):
            assert c.get('Mode') == '2'
        if target.endswith('_PostFX_Meta1'):
            v = target.split('_')[1]
            assert float(controls[f'PostMode{v}'].get('value')) not in (9, 10)


def main():
    converter = Converter()
    reports, outputs = [], []
    for path in sorted(SOURCE.rglob('*.preset')):
        root, report = converter.convert(path)
        reports.append(report)
        if root is not None:
            output = OUTPUT / path.relative_to(SOURCE)
            ET.indent(root, space='  ')
            data = ET.tostring(root, encoding='utf-8', xml_declaration=True) + b'\n'
            if output.exists() and output.read_bytes() != data:
                raise FileExistsError(f'Refusing to overwrite changed output: {output}')
            outputs.append((output, data))
    # All conversions validate before any presets are written.
    for output, data in outputs:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
    result = dict(converted=len(outputs), skipped=len(reports)-len(outputs), auditioned=False,
                  source_refs={tag: subprocess.check_output(['git', 'rev-parse', tag], text=True).strip()
                               for tag in converter.versions}, presets=reports)
    report_path = ROOT / 'preset-conversion/v24/report.json'
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    archive = ROOT / 'preset-conversion/Oi_Grandad_V24_Converted.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
        for output, data in outputs:
            z.writestr(str(output.relative_to(ROOT / 'preset-conversion/v24')), data)
        z.write(report_path, 'conversion-report.json')
        z.write(report_path.parent / 'README.md', 'README.md')
    print(json.dumps({k: v for k, v in result.items() if k != 'presets'}, indent=2))


if __name__ == '__main__':
    main()
