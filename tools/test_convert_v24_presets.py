"""Regression checks against the supplied v2.4 bank; never play audio or write it."""
import hashlib
import unittest
import xml.etree.ElementTree as ET

from convert_v24_presets import Converter, SOURCE, limits, clamp, validate


class ConversionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.converter = Converter()
        cls.results = [(p, *cls.converter.convert(p)) for p in sorted(SOURCE.rglob('*.preset'))]

    def test_bank_inventory_and_originals(self):
        self.assertEqual(len(self.results), 31)
        self.assertEqual(sum(r is not None for _, r, _ in self.results), 30)
        for path, root, report in self.results:
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), report['source_sha256'])
            if root is None:
                self.assertEqual(path.stem, 'Qjive')
                self.assertIn('MfBits-30.aif', report['sample'])

    def test_preserved_v2_features_and_all_primary_positions(self):
        for path, root, _ in self.results:
            if root is None:
                continue
            old = {c.get('id'): c for c in ET.parse(path).find('Content')}
            controls = {c.get('id'): c for c in root.find('Content')}
            for id in ['Poly', 'VoiceNumber', 'Playback'] + [f'release{i}' for i in range(4)]:
                if id in old:
                    lo, hi = limits(self.converter.ui[id])
                    self.assertAlmostEqual(float(controls[id].get('value')),
                                           clamp(float(old[id].get('value')), lo, hi), places=3)
            for v in range(1, 5):
                suffix = '' if v == 1 else str(v-1)
                amount = float(old['posmod'+suffix].get('value'))
                selection = round(float(old['pos1modsel'+suffix].get('value')))
                if selection and abs(amount) > 1e-6:
                    routes = [c for c in root.find('MatrixData') if c.get('TargetId') == f'Voice_{v}_PositionA']
                    self.assertEqual(len(routes), 1, (path, v))
                    source = f'LFO{selection}' if selection <= 12 else f'Track{selection-12}'
                    self.assertEqual(self.converter.sources[int(routes[0].get('SourceIndex'))], source)
                    self.assertAlmostEqual(float(routes[0].get('Intensity')), clamp(amount, -1, 1))

    def test_current_schema_and_requested_settings(self):
        for _, root, _ in self.results:
            if root is not None:
                validate(root, self.converter.ui, self.converter.sources, self.converter.targets)

    def test_post_parameters_follow_binding_instead_of_names(self):
        for path, root, report in self.results:
            if root is None or report['source_version'] != '2.4.6':
                continue
            old = {c.get('id'): c for c in ET.parse(path).find('Content')}
            new = {c.get('id'): c for c in root.find('Content')}
            for oldid, newid in [('PostMeta5', 'PostMeta4'), ('PostMeta4', 'PostMeta5')]:
                if oldid in old:
                    self.assertAlmostEqual(float(new[newid].get('value')), clamp(float(old[oldid].get('value'))), places=7)


if __name__ == '__main__':
    unittest.main()
