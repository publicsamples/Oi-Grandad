#!/usr/bin/env python3
"""Apply the repository-owned, version-checked HISE audio safety changes.

Required both for local HISE source builds and CI; no exporter snapshot owns this
code. Preserve line endings and unrelated HISE edits; refuse unknown anchors.
"""
import argparse
import difflib
import hashlib
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
INCLUDE = '#include "hi_core/hi_core/OiGrandadAudioSafety.h"\n'


def diagnostic_patches():
    """Applied after the original safety patch; inverse supports safe upgrades."""
    return {
        'hi_core/hi_core/MainController.h': [
            ('#define MAINCONTROLLER_H_INCLUDED', '#define MAINCONTROLLER_H_INCLUDED\n#include "OiGrandadAudioSafetyContext.h"'),
            ('public:\n\n#if HI_RUN_UNIT_TESTS',
             'public:\n\n\toi_grandad_safety::Context audioSafetyContext;\n\n#if HI_RUN_UNIT_TESTS'),
        ],
        'hi_core/hi_core/UserPresetHandler.cpp': [
            ('void MainController::UserPresetHandler::loadUserPresetInternal()\n{',
             'void MainController::UserPresetHandler::loadUserPresetInternal()\n{\n'
             '\tmc->audioSafetyContext.presetLoading(currentlyLoadedFile.getFullPathName());'),
        ],
        'hi_core/hi_modules/modulators/mods/MatrixModulator.h': [
            ('\tString customTargetId;', '\tint audioSafetySlot = -1;\n\tString customTargetId;'),
        ],
        'hi_core/hi_modules/modulators/mods/MatrixModulator.cpp': [
            ('\tswitch(m)\n\t{\n\tcase GainMode:',
             '\tfor (int voice = 1; voice <= 4; ++voice)\n'
             '\t\tif (id == "Voice_" + String(voice) + "_Volume") audioSafetySlot = voice + 3;\n'
             '\tswitch(m)\n\t{\n\tcase GainMode:'),
            ('\t// Matrix accumulation is normalized before any physical-unit conversion.\n',
             '\tgetMainController()->audioSafetyContext.stats.observe(audioSafetySlot, ptr, numSamples);\n'
             '\t// Matrix accumulation is normalized before any physical-unit conversion.\n'),
        ],
        'hi_core/hi_modules/effects/fx/GainEffect.h': [
            ('\tbool invertPolarity = false;', '\tint audioSafetySlot = -1;\n\tbool invertPolarity = false;'),
        ],
        'hi_core/hi_modules/effects/fx/GainEffect.cpp': [
            ('\tmodChains.reserve(InternalChains::numInternalChains);',
             '\tfor (int voice = 1; voice <= 4; ++voice)\n'
             '\t\tif (uid == "Simple Gain" + String(voice)) audioSafetySlot = voice + 7;\n'
             '\tmodChains.reserve(InternalChains::numInternalChains);'),
            ('\tconst float gainModValue = oi_grandad_safety::normalizedGain(\n'
             '\t\tmodChains[InternalChains::GainChain].getOneModulationValue(startSample));',
             '\tconst float rawGainModValue = modChains[InternalChains::GainChain].getOneModulationValue(startSample);\n'
             '\tgetMainController()->audioSafetyContext.stats.observe(audioSafetySlot, &rawGainModValue, 1);\n'
             '\tconst float gainModValue = oi_grandad_safety::normalizedGain(rawGainModValue);'),
        ],
        'hi_core/hi_modules/hardcoded/HardcodedModules.h': [
            ('    HardcodedTimeVariantModulator(MainController* mc, const String& uid, Modulation::Mode m);',
             '    int audioSafetyTrackingSlot = -1;\n'
             '    HardcodedTimeVariantModulator(MainController* mc, const String& uid, Modulation::Mode m);'),
        ],
        'hi_core/hi_modules/hardcoded/HardcodedModules.cpp': [
            ('  TimeVariantModulator(mc, uid, m)\n{\n    numChannelsToRender = 1;',
             '  TimeVariantModulator(mc, uid, m)\n{\n'
             '    for (int track = 1; track <= 4; ++track)\n'
             '        if (uid == "Track" + String(track)) audioSafetyTrackingSlot = track - 1;\n'
             '    numChannelsToRender = 1;'),
            ('        opaqueNode->process(d);\n    }\n}\n\nvoid HardcodedTimeVariantModulator::handleHiseEvent',
             '        opaqueNode->process(d);\n'
             '        getMainController()->audioSafetyContext.stats.observe(audioSafetyTrackingSlot, modData, numSamples);\n'
             '    }\n}\n\nvoid HardcodedTimeVariantModulator::handleHiseEvent'),
        ],
        'hi_frontend/frontend/FrontEndProcessor.cpp': [
            ('void FrontendProcessor::processBlock (AudioSampleBuffer& buffer, MidiBuffer& midiMessages)\n{',
             'void FrontendProcessor::processBlock (AudioSampleBuffer& buffer, MidiBuffer& midiMessages)\n{\n'
             '\taudioSafetyContext.stats.beginBlock(buffer.getNumSamples(), buffer.getNumChannels());'),
            ('\t\tbuffer.getNumChannels(), buffer.getNumSamples());\n};',
             '\t\tbuffer.getNumChannels(), buffer.getNumSamples(), &audioSafetyContext.stats);\n'
             '\taudioSafetyContext.stats.endBlock();\n};'),
            ('    audioSafetyOutputGuard.prepare(newSampleRate);',
             '    audioSafetyOutputGuard.prepare(newSampleRate, &audioSafetyContext.stats);'),
        ],
        'hi_frontend/frontend/FrontendProcessorEditor.h': [
            ('\tvoid setControlHighlight (ParameterControlHighlightInfo p) override;',
             '\tbool keyPressed(const KeyPress& key) override;\n'
             '\tstd::unique_ptr<DialogWindow> audioSafetyDiagnosticsWindow;\n\n'
             '\tvoid setControlHighlight (ParameterControlHighlightInfo p) override;'),
        ],
        'hi_frontend/frontend/FrontendProcessorEditor.cpp': [
            ('namespace hise { using namespace juce;',
             '#include "hi_core/hi_core/OiGrandadAudioSafetyDialog.h"\n\nnamespace hise { using namespace juce;'),
            ('\tScopedValueSetter<bool> svs(fp->getInterfaceCreationFlag(), true);',
             '\tScopedValueSetter<bool> svs(fp->getInterfaceCreationFlag(), true);\n'
             '\tsetWantsKeyboardFocus(true); // Enables the diagnostic shortcut after clicking the UI.'),
            ('FrontendProcessorEditor::~FrontendProcessorEditor()\n{',
             'FrontendProcessorEditor::~FrontendProcessorEditor()\n{\n\taudioSafetyDiagnosticsWindow.reset();'),
            ('void FrontendProcessorEditor::resized()\n{',
             'bool FrontendProcessorEditor::keyPressed(const KeyPress& key)\n'
             '{\n'
             '\tif (key.getKeyCode() == \'D\' && key.getModifiers().isCtrlDown() && key.getModifiers().isAltDown())\n'
             '\t{\n'
             '\t\tif (!audioSafetyDiagnosticsWindow)\n'
             '\t\t\taudioSafetyDiagnosticsWindow.reset(new OiGrandadSafetyWindow(*static_cast<FrontendProcessor*>(getAudioProcessor()), *this));\n'
             '\t\taudioSafetyDiagnosticsWindow->setVisible(true);\n'
             '\t\taudioSafetyDiagnosticsWindow->toFront(true);\n'
             '\t\treturn true;\n'
             '\t}\n'
             '\treturn AudioProcessorEditor::keyPressed(key);\n'
             '}\n\nvoid FrontendProcessorEditor::resized()\n{'),
        ],
    }


def replace_once(text, old, new, path):
    if new in text:
        return text
    if text.count(old) != 1:
        raise ValueError(f'Unsupported HISE source in {path}: expected one safety patch anchor')
    return text.replace(old, new, 1)


def preserve_line_endings(original, text, newline):
    """Keep unchanged lines byte-exact, including upstream mixed LF/CRLF."""
    old_lines = original.decode().splitlines(keepends=True)
    normalized = [line.replace('\r\n', '\n') for line in old_lines]
    new_lines = text.splitlines(keepends=True)
    result = []
    for tag, a, b, c, d in difflib.SequenceMatcher(a=normalized, b=new_lines, autojunk=False).get_opcodes():
        result.extend(old_lines[a:b] if tag == 'equal' else [line.replace('\n', newline) for line in new_lines[c:d]])
    return ''.join(result).encode()


def apply(source):
    changes = {}
    matrix = source / 'hi_core/hi_modules/modulators/mods/MatrixModulator.cpp'
    gain = source / 'hi_core/hi_modules/effects/fx/GainEffect.cpp'
    frontend = source / 'hi_frontend/frontend/FrontEndProcessor.cpp'
    header = source / 'hi_frontend/frontend/FrontEndProcessor.h'
    diagnostics = diagnostic_patches()
    paths = list(dict.fromkeys([matrix, gain, frontend, header] + [source / p for p in diagnostics]))
    for path in paths:
        original = path.read_bytes()
        newline = '\r\n' if b'\r\n' in original else '\n'
        text = original.decode().replace('\r\n', '\n')
        extra = diagnostics.get(path.relative_to(source).as_posix(), [])
        # Restore only our exact previous diagnostic snippets before checking the
        # original safety anchors. This supports clean and already-patched trees.
        for old, new in reversed(extra):
            if old != new and new in text:
                if text.count(new) != 1:
                    raise ValueError(f'Duplicate diagnostic patch in {path}')
                text = text.replace(new, old, 1)
        if path in [matrix, gain, header] and INCLUDE not in text:
            text = INCLUDE + text
        patches = []
        if path == matrix:
            patches = [
                ('\tbaseValue.set(norm);', '\tbaseValue.set(oi_grandad_safety::normalizedGain((float)norm));'),
                ('\treturn iv;\n}', '\tif (getMode() == Modulation::GainMode)\n\t\tiv = oi_grandad_safety::normalizedGain(iv);\n\n\treturn iv;\n}'),
                ('\tif(rangeData.outputRange.isNonDefault())\n',
                 '\t// Matrix accumulation is normalized before any physical-unit conversion.\n'
                 '\toi_grandad_safety::boundNormalized(ptr, numSamples);\n\n'
                 '\tif(rangeData.outputRange.isNonDefault())\n'),
                ('\t\tModBufferExpansion::applySkewFactor(ptr, numSamples, rangeData.outputRange.rng);\n\t}\n}',
                 '\t\tModBufferExpansion::applySkewFactor(ptr, numSamples, rangeData.outputRange.rng);\n\t}\n'
                 '\t// A gain chain consumes linear factors, never dB or negative values.\n'
                 '\tif (getMode() == Modulation::GainMode)\n'
                 '\t\toi_grandad_safety::boundNormalized(ptr, numSamples);\n}'),
            ]
        elif path == gain:
            old = 'const float gainModValue = modChains[InternalChains::GainChain].getOneModulationValue(startSample);'
            patches = [(old, 'const float gainModValue = oi_grandad_safety::normalizedGain(\n'
                             '\t\tmodChains[InternalChains::GainChain].getOneModulationValue(startSample));')]
        elif path == header:
            old = '    bool deactivatedBecauseOfMemoryLimitation = false;'
            patches = [(old, old + '\n\n\toi_grandad_safety::OutputGuard audioSafetyOutputGuard;')]
        elif path == frontend:
            old = '\tgetDelayedRenderer().processWrapped(buffer, midiMessages);\n#endif\n};'
            patches = [
                (old, '\tgetDelayedRenderer().processWrapped(buffer, midiMessages);\n#endif\n'
                 '\t// Final boundary: after rendering, downsampling and output routing.\n'
                 '\taudioSafetyOutputGuard.process(buffer.getArrayOfWritePointers(),\n'
                 '\t\tbuffer.getNumChannels(), buffer.getNumSamples());\n};'),
                ('    getDelayedRenderer().prepareToPlayWrapped(newSampleRate, samplesPerBlock);',
                 '    audioSafetyOutputGuard.prepare(newSampleRate);\n'
                 '    getDelayedRenderer().prepareToPlayWrapped(newSampleRate, samplesPerBlock);'),
            ]
        for old, new in patches:
            text = replace_once(text, old, new, path)
        for old, new in extra:
            text = replace_once(text, old, new, path)
        changes[path] = preserve_line_endings(original, text, newline)
    safety_files = sorted((ROOT / 'oi grandad/BuildScripts/hise_safety').glob('*.h'))
    fingerprint = hashlib.sha256(Path(__file__).read_bytes() + b''.join(p.read_bytes() for p in safety_files)).hexdigest()[:12]
    revision = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', '--short=12', 'HEAD'], text=True).strip()
    for safety in safety_files:
        changes[source / 'hi_core/hi_core' / safety.name] = safety.read_bytes().replace(
            b'@OI_GRANDAD_SAFETY_BUILD@', f'{revision}/audio-safety-{fingerprint}'.encode())
    # Validate every anchor before writing any file.
    for path, data in changes.items():
        if not path.exists() or path.read_bytes() != data:
            path.write_bytes(data)
            print(f'Applied audio safety: {path.relative_to(source)}')
    print('HISE audio safety patches verified.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hise-source', type=Path, default=ROOT / 'HISE')
    apply(parser.parse_args().hise_source.resolve())
