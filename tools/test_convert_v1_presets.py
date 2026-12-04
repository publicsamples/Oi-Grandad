"""Offline checks for real-library migration, payload integrity and route semantics."""

import copy
from pathlib import Path
import unittest

import convert_v1_presets as migration


class ConversionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.converter = migration.Converter(
            migration.ROOT / "preset-conversion/trial-report.json"
            if not (migration.NEW / "AudioFiles").is_dir() else None)
        cls.results = {}
        for path in sorted((migration.OLD / "User Presets").rglob("*.preset")):
            root, report = cls.converter.convert(path)
            cls.results[path.stem] = (copy.deepcopy(root), copy.deepcopy(report))

    def test_real_library_inventory_and_skip_policy(self):
        skipped = {name for name, (root, _) in self.results.items() if root is None}
        self.assertEqual(skipped, {"VD Groove", "Try Arp", "mf groove", "Bunker"})
        self.assertEqual(len(self.results) - len(skipped), 67)
        self.assertTrue(migration.TRIAL.issubset(self.results))

    def test_all_presets_have_fixed_voice_settings_and_valid_routes(self):
        for name, (root, _) in self.results.items():
            if root is None:
                continue
            with self.subTest(preset=name):
                controls = {c.get("id"): c for c in root.find("Content")}
                self.assertEqual(float(controls["Poly"].get("value")), 1)
                self.assertEqual(float(controls["VoiceNumber"].get("value")), 4)
                self.assertNotIn("Hold", controls)
                for v in range(1, 5):
                    self.assertEqual(float(controls[f"maxGrains{v}"].get("value")), 4)
                    self.assertEqual(float(controls[f"release{v - 1}"].get("value")), 0)
                    self.assertEqual(float(controls[f"PostMode{v}"].get("value")), 9)
                    self.assertIn(float(controls[f"ResMode{v}"].get("value")), (2, 3, 4))
                connections = list(root.find("MatrixData"))
                keys = [(c.get("TargetId"), c.get("SourceIndex")) for c in connections]
                self.assertEqual(len(set(keys)), len(keys))
                for c in connections:
                    self.assertIn(c.get("TargetId"), self.converter.targets)
                    index = int(c.get("SourceIndex"))
                    self.assertTrue(self.converter.sources[index].startswith(("LFO", "Track")))
                    self.assertLessEqual(abs(float(c.get("Intensity"))), 1)
                    self.assertGreater(abs(float(c.get("Intensity"))), 1e-6)
                    # Centre left/right pan; other routes keep unipolar sources.
                    self.assertEqual(c.get("Mode"), "2" if c.get("TargetId").endswith("_Pan") else "1")

    def test_sample_paths_resolve_to_identical_files(self):
        if not (migration.NEW / "AudioFiles").is_dir():
            self.skipTest("V2 samples moved; earlier verified mappings are reused, not rehashed.")
        unique = {}
        for root, report in self.results.values():
            if root is not None:
                unique.update({p["from"]: p["to"] for p in report["samples"]})
        # Eight other existing samples occur only in the four skipped presets.
        self.assertEqual(len(unique), 176)
        for old_ref, new_ref in unique.items():
            old = migration.OLD / "AudioFiles" / old_ref.removeprefix("{AUDIO_FILES}")
            new = migration.NEW / "AudioFiles" / new_ref.removeprefix("{AUDIO_FILES}")
            self.assertEqual(self.converter.samples.digest(old), self.converter.samples.digest(new))

    def test_reused_mappings_match_earlier_report(self):
        if not self.converter.samples.cached:
            self.skipTest("Live sample verification is being used.")
        for root, report in self.results.values():
            if root is not None:
                for entry in report["samples"]:
                    self.assertEqual(self.converter.samples.cached[entry["from"]], entry["to"])

    def test_known_juce_payload_and_phase_reversal(self):
        fixture = "36...............vO....+....9C...vO...f+.........vO"
        values = [0, 0, .5, .5, 1, .5, 1, 0, .5]
        self.assertEqual(migration.decode_floats(fixture), values)
        self.assertEqual(migration.encode_floats(values), fixture)
        self.assertEqual(migration.reverse_payload(migration.reverse_payload(fixture, True), True), fixture)
        fixture = migration.encode_floats([0, .25, .5, 1])
        self.assertEqual(migration.decode_floats(migration.reverse_payload(fixture, False)), [1, .5, .25, 0])

    def test_neutral_depths_do_not_create_routes_and_sources_are_reindexed(self):
        converter = self.converter
        converter.routes = {}
        converter.issues = []
        converter.route(1, "Voice_1_PositionA", 0)
        self.assertEqual(converter.routes, {})
        converter.route(1, "Voice_1_PositionA", -.25)
        converter.route(1, "Voice_1_PositionA", .1)
        self.assertAlmostEqual(converter.routes[("Voice_1_PositionA", 8)], -.15)
        converter.route(16, "Voice_1_PositionA", .4)
        self.assertEqual(converter.sources[23], "Track4")
        self.assertEqual(converter.routes[("Voice_1_PositionA", 23)], .4)

    def test_serialized_controls_have_valid_ranges_and_payloads(self):
        for root, _ in self.results.values():
            if root is None:
                continue
            for c in root.find("Content"):
                meta = self.converter.ui[c.get("id")]
                if c.get("type") in {"ScriptSlider", "ScriptButton", "ScriptComboBox"}:
                    lo, hi = sorted((float(meta.get("min", 0)), float(meta.get("max", 1))))
                    if c.get("type") == "ScriptComboBox":
                        lo = 1
                    self.assertGreaterEqual(float(c.get("value")) + 1e-8, lo)
                    self.assertLessEqual(float(c.get("value")), hi + 1e-8)
                elif c.get("type") in {"ScriptTable", "ScriptSliderPack"}:
                    values = migration.decode_floats(c.get("data"))
                    if c.get("id").startswith("TableVis"):
                        self.assertEqual(values, [1, 1, 1, 1])


if __name__ == "__main__":
    unittest.main()
