#!/usr/bin/env python3
"""Apply the repository-owned, version-checked HISE audio safety changes.

Required both for local HISE source builds and CI; no exporter snapshot owns this
code. Preserve line endings and unrelated HISE edits; refuse unknown anchors.
"""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE = '#include "hi_core/hi_core/OiGrandadAudioSafety.h"\n'


def replace_once(text, old, new, path):
    if new in text:
        return text
    if text.count(old) != 1:
        raise ValueError(f'Unsupported HISE source in {path}: expected one safety patch anchor')
    return text.replace(old, new, 1)


def apply(source):
    changes = {}
    matrix = source / 'hi_core/hi_modules/modulators/mods/MatrixModulator.cpp'
    gain = source / 'hi_core/hi_modules/effects/fx/GainEffect.cpp'
    frontend = source / 'hi_frontend/frontend/FrontEndProcessor.cpp'
    header = source / 'hi_frontend/frontend/FrontEndProcessor.h'
    for path in [matrix, gain, frontend, header]:
        original = path.read_bytes()
        newline = '\r\n' if b'\r\n' in original else '\n'
        text = original.decode().replace('\r\n', '\n')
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
        else:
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
        changes[path] = text.replace('\n', newline).encode()
    safety = source / 'hi_core/hi_core/OiGrandadAudioSafety.h'
    changes[safety] = (ROOT / 'oi grandad/BuildScripts/hise_safety/OiGrandadAudioSafety.h').read_bytes()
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
