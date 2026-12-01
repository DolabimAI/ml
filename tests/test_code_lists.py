"""Ortak-5: ml içindeki sabit listelerin (35 alt tür, 13 renk, 3 ton) birbirine uyması.

Tek kaynak `shared/codes.json`'dur. Öneri ve görüntü modüllerinin kendi ayar dosyalarında
tuttuğu kopyalar (renk grupları, renk tonu aralıkları, aksesuar alt türleri, sentetik
profiller) bu listeyle aynı kalmalı. Üç depo karşılaştırması `python -m service.codes`
çıktısıyla yapılır.
"""

import contextlib
import io
import json
import unittest
from pathlib import Path

from service import codes

ROOT = Path(__file__).resolve().parent.parent


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


GROUPS = {c["value"]: c["group"] for c in codes.load_codes()["colors"]}
NEUTRAL = {v for v, g in GROUPS.items() if g == "notr"}
VIVID = {v for v, g in GROUPS.items() if g == "canli"}


class InternalConsistencyTests(unittest.TestCase):
    def test_color_groups_are_neutral_or_vivid(self):
        self.assertEqual(set(GROUPS.values()), {"notr", "canli"})
        self.assertEqual((len(NEUTRAL), len(VIVID)), (6, 7))

    def test_rule_settings_color_groups_match_shared_codes(self):
        # Nötr/canlı grubu DB'de değil Python'da; iki Python kopyası birbirinden ayrışmamalı.
        rule = load("recommendation/rule_settings.json")
        self.assertEqual(set(rule["neutral_colors"]), NEUTRAL)
        self.assertEqual(set(rule["color_wheel"]), VIVID)
        self.assertLessEqual({c for pair in rule["complementary_pairs"] for c in pair}, VIVID)

    def test_vision_hue_ranges_cover_exactly_the_vivid_colors(self):
        ranges = load("vision/color_settings.json")["hue_ranges"]
        self.assertEqual(sorted(r["color"] for r in ranges), sorted(VIVID))

    def test_catalog_lists_match_shared_codes_in_order(self):
        catalog = load("recommendation/catalog.json")
        shared = codes.load_codes()
        self.assertEqual(catalog["categories"], shared["categories"])
        self.assertEqual([s["value"] for s in catalog["subtypes"]], list(codes.subtype_values()))
        self.assertEqual(catalog["colors"], list(codes.color_values()))
        self.assertEqual(catalog["tones"], list(codes.tone_values()))

    def test_accessory_settings_use_all_and_only_accessory_subtypes(self):
        settings = load("recommendation/accessory_settings.json")
        accessories = {v for v in codes.subtype_values() if codes.subtype_category(v) == "aksesuar"}
        self.assertEqual(set(settings["cold_subtypes"]) | set(settings["warm_subtypes"]), accessories)

    def test_synthetic_profiles_use_shared_codes(self):
        for name, profile in load("recommendation/synthetic_profiles.json").items():
            with self.subTest(profile=name):
                self.assertLessEqual(set(profile.get("liked_colors") or ()), set(codes.color_values()))
                self.assertLessEqual(set(profile.get("liked_tones") or ()), set(codes.tone_values()))


class DumpTests(unittest.TestCase):
    """Ortak-5: 6 Aralık'ta üç depodaki listeler düz metinle karşılaştırılır."""

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            codes.main(list(argv))
        return out.getvalue().splitlines()

    def test_single_list_prints_one_value_per_line_in_order(self):
        self.assertEqual(self.run_main("subtypes"), list(codes.subtype_values()))
        self.assertEqual(self.run_main("colors"), list(codes.color_values()))
        self.assertEqual(self.run_main("tones"), ["acik", "orta", "koyu"])

    def test_full_dump_has_counts_and_attributes(self):
        lines = self.run_main()
        self.assertIn("# subtypes (35)", lines)
        self.assertIn("# colors (13)", lines)
        self.assertIn("# tones (3)", lines)
        self.assertIn("tisort\tust", lines)
        self.assertIn("siyah\tnotr", lines)
        self.assertEqual(len(lines), 3 + 35 + 13 + 3)

    def test_unknown_list_is_rejected(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            codes.main(["renkler"])


if __name__ == "__main__":
    unittest.main()
