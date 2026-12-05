"""Patch plumbing tests; all mutations occur in temporary HISE source copies."""
from pathlib import Path
import tempfile
import unittest
import subprocess

from apply_hise_audio_safety import apply, ROOT, diagnostic_patches, preserve_line_endings

FILES = ['hi_core/hi_modules/modulators/mods/MatrixModulator.cpp',
         'hi_core/hi_modules/effects/fx/GainEffect.cpp',
         'hi_frontend/frontend/FrontEndProcessor.cpp',
         'hi_frontend/frontend/FrontEndProcessor.h']
FILES = list(dict.fromkeys(FILES + list(diagnostic_patches())))


class SafetyPatchTests(unittest.TestCase):
    def test_mixed_line_endings(self):
        original = b'one\r\ntwo\nthree\r\n'
        self.assertEqual(preserve_line_endings(original, 'one\ntwo\nadded\nthree\n', '\r\n'),
                         b'one\r\ntwo\nadded\r\nthree\r\n')

    def tree(self, directory):
        root = Path(directory)
        for file in FILES:
            path = root / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(subprocess.check_output(['git', '-C', str(ROOT / 'HISE'), 'show', f'HEAD:{file}']))
        (root / 'hi_core/hi_core').mkdir(parents=True, exist_ok=True)
        return root

    def test_idempotent_and_line_endings_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.tree(directory)
            before = {f: (root / f).read_bytes() for f in FILES}
            apply(root)
            first = {f: (root / f).read_bytes() for f in FILES}
            for file in FILES:
                self.assertNotEqual(before[file], first[file])
            apply(root)
            self.assertEqual(first, {f: (root / f).read_bytes() for f in FILES})
            for file in FILES:
                self.assertEqual(b'\r\n' in before[file], b'\r\n' in first[file])
            for line in before['hi_core/hi_core/MainController.h'].splitlines(keepends=True):
                if b'setCustomCodeHandler' in line or b'hasCustomLogger()' in line:
                    self.assertIn(line, first['hi_core/hi_core/MainController.h'])
            self.assertEqual((root / 'hi_core/hi_core/OiGrandadAudioSafety.h').read_bytes(),
                             (ROOT / 'oi grandad/BuildScripts/hise_safety/OiGrandadAudioSafety.h').read_bytes())

    def test_unknown_source_refused_without_partial_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.tree(directory)
            # A future incompatible frontend must not silently omit protection.
            (root / FILES[2]).write_text('// incompatible upstream source\n')
            before = {f: (root / f).read_bytes() for f in FILES}
            with self.assertRaises(ValueError):
                apply(root)
            self.assertEqual(before, {f: (root / f).read_bytes() for f in FILES})
            self.assertFalse((root / 'hi_core/hi_core/OiGrandadAudioSafety.h').exists())


if __name__ == '__main__':
    unittest.main()
