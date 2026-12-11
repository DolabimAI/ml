"""M10: C# API üzerinden gerçek Python denemesi (`python -m recommendation.api_check`).

Betiğin kendisi çalışan C# API ve ml servisi ister; burada ağ gerektirmeyen kısımlar denenir:
dışa aktarmadan okunan sonuçların Z-D36, T-24, T-32 ve T-33 ölçütlerine göre değerlendirilmesi,
keşif sayısı için beklenen aralık, kart kaydının yazılıp okunması ve yer tutucu görsel.
"""

import argparse
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from recommendation import api_check
from recommendation.api_check import COLD_START_LIMIT, ISTANBUL, CardLog, Checker, Run

MODES = {"model": "1", "kesif": "2", "soguk_baslangic": "3"}
RESULTS = {"HICBIRI": "1", "OGRENEN_BEGENILDI": "2"}


def make_checker() -> Checker:
    args = argparse.Namespace(api="http://127.0.0.1:1", python="http://127.0.0.1:1", seed=42)
    checker = Checker(args)
    checker.run = Run(started=datetime(2026, 12, 6, 16, 20, 9, tzinfo=ISTANBUL))
    return checker


def scenario(after_modes: list[str], *, t24_results=("HICBIRI", "HICBIRI", "HICBIRI"), repeats=(),
             no_more=True, extra_session=False, cold_modes=None):
    """Geçen bir çalıştırmanın kart kaydı ve ona uyan dışa aktarma tabloları; parametrelerle bozulur."""
    checker = make_checker()
    run = checker.run
    run.sessions_created = [1, 2]
    run.no_candidates = {"status": 422, "code": "no_candidates"}
    run.t24 = {"session_id": 1, "attempt": 1, "cards": [100, 101, 102], "outfits_seen": 6,
               "repeats": list(repeats), "no_more_candidates": no_more}
    comparisons = []
    for cid, result in zip(run.t24["cards"], t24_results):
        run.cards.append(CardLog(cid, 1, "is", 0, False, frozenset({1}), frozenset({2})))
        comparisons.append({"id": str(cid), "result_id": RESULTS[result], "learned_pick_mode_id": MODES["soguk_baslangic"]})
    cold_modes = cold_modes or ["soguk_baslangic"] * COLD_START_LIMIT
    cards = [(prior, mode) for prior, mode in enumerate(cold_modes)]
    cards += [(COLD_START_LIMIT + i, mode) for i, mode in enumerate(after_modes)]
    for offset, (prior, mode) in enumerate(cards):
        cid = 200 + offset
        run.cards.append(CardLog(cid, 2, "gunluk", prior, False, frozenset({3}), frozenset({4})))
        comparisons.append({"id": str(cid), "result_id": RESULTS["OGRENEN_BEGENILDI"], "learned_pick_mode_id": MODES[mode]})
    sessions = [{"id": "1", "participant_code": "K7"}, {"id": "2", "participant_code": "K7"},
                {"id": "9", "participant_code": "K1"}]
    if extra_session:
        sessions.append({"id": "3", "participant_code": "K7"})
    tables = {
        "learned_pick_modes": [{"id": v, "value": k} for k, v in MODES.items()],
        "result_statuses": [{"id": v, "value": k} for k, v in RESULTS.items()],
        "comparison_sessions": sessions,
        "comparisons": comparisons,
    }
    return checker, tables


class ReportTests(unittest.TestCase):
    def test_passing_run(self):
        """Z-D36, T-24, T-32 ve T-33 (50 kartta 45 model, 5 keşif) geçer; katılımcı kodu yalnız kendi oturumlarından."""
        checker, tables = scenario(["model"] * 45 + ["kesif"] * 5)
        summary, ok = checker.report(tables)
        self.assertTrue(ok, summary["checks"])
        self.assertEqual(summary["participant_code"], "K7")
        checks = summary["checks"]
        self.assertEqual(checks["Z-D36 no_candidates"]["sessions_in_export"], 2)
        self.assertEqual(checks["T-24"]["results"], ["HICBIRI"] * 3)
        self.assertEqual(checks["T-32"]["cold_start_cards"], 3 + COLD_START_LIMIT)
        self.assertEqual(checks["T-33"]["modes"], {"kesif": 5, "model": 45})
        self.assertEqual(checks["T-33"]["kesif_expected_range"], [1, 9])

    def test_z_d36_fails_when_extra_session_written(self):
        """Z-D36: 422 dönse de dışa aktarmada fazladan oturum varsa kalır."""
        checker, tables = scenario(["model"] * 45 + ["kesif"] * 5, extra_session=True)
        summary, ok = checker.report(tables)
        self.assertFalse(ok)
        self.assertFalse(summary["checks"]["Z-D36 no_candidates"]["ok"])

    def test_z_d36_fails_without_422(self):
        checker, tables = scenario(["model"] * 45 + ["kesif"] * 5)
        checker.run.no_candidates = {"status": 201, "code": None}
        summary, ok = checker.report(tables)
        self.assertFalse(summary["checks"]["Z-D36 no_candidates"]["ok"])
        self.assertFalse(ok)

    def test_t24_fails_on_repeat_missing_end_or_wrong_result(self):
        """T-24: tekrar eden kombin, noMoreCandidates gelmemesi ya da HICBIRI olmayan kart kaldırır."""
        cases = {"tekrar": {"repeats": [[1, 2, 3]]}, "bitmedi": {"no_more": False},
                 "sonuc": {"t24_results": ("HICBIRI", "OGRENEN_BEGENILDI", "HICBIRI")}}
        for name, kwargs in cases.items():
            with self.subTest(name):
                checker, tables = scenario(["model"] * 45 + ["kesif"] * 5, **kwargs)
                summary, ok = checker.report(tables)
                self.assertFalse(summary["checks"]["T-24"]["ok"])
                self.assertFalse(ok)

    def test_t24_error_fails(self):
        checker, tables = scenario(["model"] * 45 + ["kesif"] * 5)
        checker.run.t24 = {"error": "5 denemede de tek kart geldi"}
        summary, ok = checker.report(tables)
        self.assertFalse(summary["checks"]["T-24"]["ok"])
        self.assertFalse(ok)

    def test_t32_fails_when_model_before_cold_start_limit(self):
        """T-32: 10 öğrenme kararından önce soguk_baslangic dışında bir biçim kalır."""
        cold = ["soguk_baslangic"] * (COLD_START_LIMIT - 1) + ["model"]
        checker, tables = scenario(["model"] * 45 + ["kesif"] * 5, cold_modes=cold)
        summary, ok = checker.report(tables)
        self.assertFalse(summary["checks"]["T-32"]["ok"])
        self.assertEqual(summary["checks"]["T-32"]["mismatches"][0]["mode"], "model")
        self.assertFalse(ok)

    def test_t33_fails_outside_expected_range_or_single_mode(self):
        """T-33: keşif yok, keşif aralık dışında, ya da hep soguk_baslangic (notla) kalır."""
        cases = {"kesif-yok": ["model"] * 50, "fazla-kesif": ["model"] * 35 + ["kesif"] * 15,
                 "hep-soguk": ["soguk_baslangic"] * 50}
        for name, after in cases.items():
            with self.subTest(name):
                checker, tables = scenario(after)
                summary, ok = checker.report(tables)
                self.assertFalse(summary["checks"]["T-33"]["ok"])
                self.assertFalse(ok)
        self.assertTrue(summary["checks"]["T-33"]["notes"])

    def test_card_missing_from_export_is_mismatch(self):
        checker, tables = scenario(["model"] * 45 + ["kesif"] * 5)
        tables["comparisons"] = [row for row in tables["comparisons"] if row["id"] != "205"]
        summary, ok = checker.report(tables)
        self.assertEqual(summary["checks"]["T-32"]["mismatches"], [{"comparison": 205, "problem": "dışa aktarmada yok"}])
        self.assertFalse(ok)


class BinomialIntervalTests(unittest.TestCase):
    def test_known_values(self):
        """%10 keşif oranı için 50 kartta beklenen aralık 1–9."""
        self.assertEqual(api_check._binomial_interval(50, 0.10), (1, 9))
        self.assertEqual(api_check._binomial_interval(0, 0.10), (0, 0))

    def test_interval_covers_at_least_95_percent(self):
        import math
        for n in (10, 30, 50, 100):
            low, high = api_check._binomial_interval(n, 0.10)
            mass = sum(math.comb(n, k) * 0.1**k * 0.9 ** (n - k) for k in range(low, high + 1))
            self.assertGreaterEqual(mass, 0.95, n)


class RunFileTests(unittest.TestCase):
    def test_save_and_load_round_trip(self):
        """Kart kaydı yazılıp okununca aynı çalıştırma çıkar (`--from-run` için)."""
        checker, _ = scenario(["model"] * 3)
        run = checker.run
        run.items = {11: ("kazak", "siyah", "koyu", ("gunluk", "is"))}
        run.weather = {"city": "İstanbul", "feelsLikeTemp": -3.3}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(api_check, "OUTPUT_DIR", Path(tmp)):
            path = api_check.save_run(run)
            self.assertEqual(path.name, "run-20261206-162009.json")
            loaded = api_check.load_run(path)
        self.assertEqual(loaded, run)


class PlaceholderTests(unittest.TestCase):
    def test_png_magic_bytes(self):
        """C# dosya türünü ilk baytlardan anlar; yer tutucu geçerli PNG başlığıyla başlar."""
        png = api_check._placeholder_png()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertTrue(png.endswith(b"IEND\xaeB`\x82"))

    def test_wardrobe_has_no_spor_and_six_is_outfits(self):
        """Z-D36 ve T-24 dolabın bu kurgusuna dayanır: spor yok, is havuzu 3 üst × 2 alt × 1 ayakkabı."""
        styles = [set(item[3]) for item in api_check.WARDROBE]
        self.assertFalse(any("spor" in s for s in styles))
        is_items = [item[0] for item in api_check.WARDROBE if "is" in item[3]]
        self.assertEqual(sorted(is_items), sorted(["kazak", "gomlek", "gomlek", "kumas_pantolon",
                                                   "kumas_pantolon", "klasik_ayakkabi"]))


if __name__ == "__main__":
    unittest.main()
