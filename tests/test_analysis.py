"""E9: dışa aktarılan CSV'lerden analiz ölçütleri (iskelet, sahte veriyle).

Testlerdeki küçük dışa aktarmalar elle kurulur; beklenen değerler elle hesaplanmıştır.
CSV sütun adları `analysis/export_format.json`'dan okunur; testler bu eşlemeyi kullanır.
"""

import contextlib
import csv
import io
import json
import re
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from analysis import metrics
from analysis.export import ExportFormat, load_export
from analysis.fake import write_fake_export
from analysis.report import AnalysisSettings, build_report, main as report_main

T0 = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"
TEAM = "99999999-9999-4999-8999-999999999999"
PERSONA = "88888888-8888-4888-8888-888888888888"


class ExportBuilder:
    """Testler için küçük bir dışa aktarma: iç alan adlarıyla satır ekler, eşlemeyle yazar."""

    def __init__(self):
        self.participants = []
        self.sessions = []
        self.comparisons = []
        self.changes = []
        self._clock = 0

    def participant(self, user_id, is_team=False, is_persona=False):
        self.participants.append({"id": user_id, "is_team": is_team, "is_persona": is_persona})
        return self

    def session(self, user_id, results, *, pick_modes=None, changes=None, single=(), lefts=None):
        """results: sıra sırasıyla sonuç kodları (KT, HB, ...). changes: {sıra: [kategori, ...]}.

        AYNI_ sonuçları ve `single` içindeki sıralar tek karttır (iki kombin aynı). lefts: {sıra:
        soldaki yöntem}; verilmeyen sırada sol kart kuraldır, None boş hücre yazar.
        """
        session_id = len(self.sessions) + 1
        self.sessions.append({"id": session_id, "user_id": user_id,
                              "created_at": T0 + timedelta(minutes=self._clock)})
        for sequence_no, key in enumerate(results, start=1):
            self._clock += 1
            comparison_id = len(self.comparisons) + 1
            mode = (pick_modes or {}).get(sequence_no, "model")
            self.comparisons.append({
                "id": comparison_id, "session_id": session_id, "sequence_no": sequence_no,
                "result_key": key, "pick_mode": mode, "single": key.startswith("A") or sequence_no in single,
                "left": (lefts or {}).get(sequence_no, "kural"),
                "created_at": T0 + timedelta(minutes=self._clock),
            })
            for order_no, category in enumerate((changes or {}).get(sequence_no, ()), start=1):
                self.changes.append({"id": len(self.changes) + 1, "comparison_id": comparison_id,
                                     "order_no": order_no, "category": category})
        return self

    def write(self, directory, *, array_style="pg"):
        fmt = ExportFormat.load()
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        lookups = _lookups()
        ids = {name: {row["value"] if "value" in row else row["result_key"]: row["id"] for row in rows}
               for name, rows in lookups.items()}
        result_ids = {row["result_key"]: row["id"] for row in lookups["result_statuses"]}

        def arr(values):
            return "{" + ",".join(map(str, values)) + "}" if array_style == "pg" else json.dumps(values)

        tables = dict(lookups)
        tables["participants"] = self.participants
        tables["comparison_sessions"] = [{**s, "created_at": s["created_at"].isoformat()} for s in self.sessions]
        tables["comparisons"] = [{
            "id": c["id"], "session_id": c["session_id"], "sequence_no": c["sequence_no"],
            "left_method_id": ids["methods"][c["left"]] if c["left"] else "", "rule_outfit": arr([1, 2, 3]),
            "learned_outfit": arr([3, 1, 2] if c["single"] else [4, 5, 6]), "accessories": arr([]),
            "result_id": result_ids[c["result_key"]],
            "learned_pick_mode_id": ids["learned_pick_modes"][c["pick_mode"]],
            "final_outfit": "", "created_at": c["created_at"].isoformat(),
            "selected_at": "", "completed_at": "",
        } for c in self.comparisons]
        tables["outfit_changes"] = [{
            "id": ch["id"], "comparison_id": ch["comparison_id"], "order_no": ch["order_no"],
            "category_id": ids["categories"][ch["category"]], "method_id": ids["methods"]["kural"],
            "old_item_id": 1, "new_item_id": 7, "created_at": T0.isoformat(),
        } for ch in self.changes]

        for name, rows in tables.items():
            table = fmt.files[name]
            columns = list(table.columns.values())
            with (directory / table.file).open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(columns)
                for row in rows:
                    writer.writerow([_cell(row.get(internal)) for internal in table.columns])
        return directory


def _cell(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    return "" if value is None else value


def _lookups():
    keys = [("BEKLIYOR", "BK", None, None, False, False), ("KURAL_SECILDI", "KS", "kural", None, True, False),
            ("OGRENEN_SECILDI", "OS", "ogrenen", None, True, False),
            ("KURAL_TEMIZ", "KT", "kural", "temiz", True, True),
            ("KURAL_DEGISIKLIKLE", "KD", "kural", "degisiklikle", True, True),
            ("KURAL_RED", "KR", "kural", "red", True, True),
            ("OGRENEN_TEMIZ", "OT", "ogrenen", "temiz", True, True),
            ("OGRENEN_DEGISIKLIKLE", "OD", "ogrenen", "degisiklikle", True, True),
            ("OGRENEN_RED", "OR", "ogrenen", "red", True, True), ("HICBIRI", "HB", "yok", None, True, False),
            ("AYNI_TEMIZ", "AT", "ikisi", "temiz", False, False),
            ("AYNI_DEGISIKLIKLE", "AD", "ikisi", "degisiklikle", False, False),
            ("AYNI_RED", "AR", "ikisi", "red", False, False), ("TEPKISIZ", "TP", None, None, False, False)]
    return {
        "methods": [{"id": i, "value": v} for i, v in enumerate(("kural", "ogrenen", "ortak_kural"), 1)],
        "categories": [{"id": i, "value": v} for i, v in
                       enumerate(("ust", "alt", "tek_parca", "dis", "ayakkabi", "aksesuar"), 1)],
        "learned_pick_modes": [{"id": 1, "value": "model", "is_random": False},
                               {"id": 2, "value": "kesif", "is_random": True},
                               {"id": 3, "value": "soguk_baslangic", "is_random": True}],
        "result_statuses": [{"id": i, "value": v, "result_key": k, "selected": s, "acceptance": a,
                             "in_preference_analysis": p, "in_acceptance_analysis": q}
                            for i, (v, k, s, a, p, q) in enumerate(keys, 1)],
    }


class AnalysisTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def load(self, builder, **kwargs):
        return load_export(builder.write(self.tmp / "export"), **kwargs)


class LoadTests(AnalysisTestCase):
    def test_lookups_are_resolved_to_codes(self):
        export = self.load(ExportBuilder().participant(USER_A).session(USER_A, ["HB", "OT"]))
        self.assertEqual([c.result_key for c in export.comparisons], ["HB", "OT"])
        ot = export.comparisons[1]
        self.assertEqual((ot.user_id, ot.selected, ot.acceptance, ot.pick_mode), (USER_A, "ogrenen", "temiz", "model"))
        self.assertTrue(ot.in_preference and ot.in_acceptance)

    def test_team_accounts_are_included_by_default(self):
        # 6 Aralık kararı: kullanıcı çalışmasının katılımcıları ekip üyeleri; ana analiz onları içerir.
        builder = (ExportBuilder().participant(USER_A).participant(TEAM, is_team=True)
                   .session(USER_A, ["KT"]).session(TEAM, ["OT", "OT"]))
        self.assertEqual(len(self.load(builder).comparisons), 3)
        only_real = load_export(self.tmp / "export", include_team=False)
        self.assertEqual({c.user_id for c in only_real.comparisons}, {USER_A})
        self.assertEqual(only_real.team_user_ids, frozenset({TEAM}))

    def test_persona_accounts_are_excluded_by_default(self):
        builder = (ExportBuilder().participant(USER_A).participant(PERSONA, is_persona=True)
                   .participant(TEAM, is_team=True)
                   .session(USER_A, ["KT"]).session(PERSONA, ["OT", "OT"]).session(TEAM, ["KR"]))
        export = self.load(builder)
        self.assertEqual({c.user_id for c in export.comparisons}, {USER_A, TEAM})
        self.assertEqual(export.persona_user_ids, frozenset({PERSONA}))
        directory = self.tmp / "export"
        self.assertEqual({c.user_id for c in load_export(directory, include_persona=True).comparisons},
                         {USER_A, PERSONA, TEAM})
        self.assertEqual({c.user_id for c in load_export(directory, include_team=False).comparisons},
                         {USER_A})

    def test_only_persona_or_team_keeps_just_those_accounts(self):
        # M8: persona sonuçları gerçek katılımcılardan ayrı raporlanır.
        builder = (ExportBuilder().participant(USER_A).participant(PERSONA, is_persona=True)
                   .participant(TEAM, is_team=True)
                   .session(USER_A, ["KT"]).session(PERSONA, ["OT", "OT"]).session(TEAM, ["KR"]))
        builder.write(self.tmp / "export")
        directory = self.tmp / "export"
        self.assertEqual({c.user_id for c in load_export(directory, only="persona").comparisons}, {PERSONA})
        self.assertEqual({c.user_id for c in load_export(directory, only="team").comparisons}, {TEAM})

    def test_only_cannot_be_combined_with_include_or_unknown(self):
        directory = ExportBuilder().participant(USER_A).session(USER_A, ["KT"]).write(self.tmp / "export")
        load_export(directory, only="persona", include_team=True)  # varsayılan değer: hata değil
        for kwargs in ({"only": "persona", "include_team": False}, {"only": "persona", "include_persona": True},
                       {"only": "gercek"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                load_export(directory, **kwargs)

    def test_same_part_changed_twice_counts_as_one_part(self):
        # C7: alt parça 26 → 27 → 28 iki outfit_changes satırı yazar; değişen ana parça yine birdir.
        builder = ExportBuilder().participant(USER_A).session(
            USER_A, ["OD"], changes={1: ["alt", "alt", "aksesuar", "aksesuar"]})
        comparison = self.load(builder).comparisons[0]
        self.assertEqual((comparison.main_changes, comparison.main_swaps, comparison.accessory_changes),
                         (1, 2, 2))

    def test_main_and_accessory_changes_are_counted_separately(self):
        builder = ExportBuilder().participant(USER_A).session(
            USER_A, ["KD"], changes={1: ["ust", "aksesuar", "ayakkabi"]})
        comparison = self.load(builder).comparisons[0]
        self.assertEqual((comparison.main_changes, comparison.accessory_changes), (2, 1))

    def test_json_arrays_and_zip_input(self):
        builder = ExportBuilder().participant(USER_A).session(USER_A, ["KT", "OR"])
        directory = builder.write(self.tmp / "json", array_style="json")
        archive = self.tmp / "export.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            for path in directory.iterdir():
                zf.write(path, path.name)
        self.assertEqual([c.result_key for c in load_export(archive).comparisons], ["KT", "OR"])

    def test_missing_column_names_the_file_and_column(self):
        directory = ExportBuilder().participant(USER_A).session(USER_A, ["KT"]).write(self.tmp / "e")
        path = directory / ExportFormat.load().files["comparisons"].file
        rows = path.read_text(encoding="utf-8").splitlines()
        path.write_text("\n".join([rows[0].replace("result_id", "sonuc_id")] + rows[1:]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "result_id"):
            load_export(directory)


class PreferenceTests(AnalysisTestCase):
    def test_preference_counts_secildi_and_hicbiri_but_not_ayni_tepkisiz_bekliyor(self):
        builder = ExportBuilder().participant(USER_A).session(
            USER_A, ["KS", "OS", "KT", "OD", "OR", "HB", "AT", "TP", "BK"])
        result = metrics.preference(self.load(builder).comparisons)
        self.assertEqual(result.counts, {"kural": 2, "ogrenen": 3, "yok": 1})
        self.assertEqual(result.total, 6)
        self.assertAlmostEqual(result.rates["ogrenen"], 3 / 6)
        self.assertAlmostEqual(result.learned_share_of_chosen, 3 / 5)

    def test_t45_hicbiri_is_not_in_acceptance_rate(self):
        builder = ExportBuilder().participant(USER_A).session(USER_A, ["HB", "HB", "KT", "KR", "OS"])
        result = metrics.acceptance(self.load(builder).comparisons)
        self.assertEqual(result["kural"].counts, {"temiz": 1, "degisiklikle": 0, "red": 1})
        self.assertEqual(result["kural"].total, 2)
        self.assertEqual(result["ogrenen"].total, 0)
        self.assertAlmostEqual(result["kural"].accepted_rate, 0.5)

    def test_t45_hicbiri_excluded_even_if_lookup_flag_says_acceptance(self):
        # DB belgesinin eski hâli HICBIRI'yi kabul oranına alıyordu; genel plan kararı geçerli.
        builder = ExportBuilder().participant(USER_A).session(USER_A, ["HB", "OT"])
        directory = builder.write(self.tmp / "e")
        path = directory / ExportFormat.load().files["result_statuses"].file
        text = path.read_text(encoding="utf-8").replace("HICBIRI,HB,yok,,true,false", "HICBIRI,HB,yok,,true,true")
        path.write_text(text, encoding="utf-8")
        result = metrics.acceptance(load_export(directory).comparisons)
        self.assertEqual(sum(r.total for r in result.values()), 1)

    def test_model_only_keeps_model_pick_mode(self):
        builder = ExportBuilder().participant(USER_A).session(
            USER_A, ["OT", "KT", "OT"], pick_modes={1: "soguk_baslangic", 2: "kesif", 3: "model"})
        comparisons = metrics.model_only(self.load(builder).comparisons)
        self.assertEqual([c.sequence_no for c in comparisons], [3])


class SingleCardTests(AnalysisTestCase):
    def test_single_card_comes_from_outfits_not_result(self):
        # Tek kart: iki kombinin ana parça kümesi aynı (sıra önemsiz). TEPKISIZ kalan tek kart da sayılır.
        builder = ExportBuilder().participant(USER_A).session(
            USER_A, ["AT", "KT", "TP", "HB", "OT"], single={3})
        comparisons = self.load(builder).comparisons
        self.assertEqual([c.is_single_card for c in comparisons], [True, False, True, False, False])
        result = metrics.single_card_rate(comparisons)
        self.assertEqual((result.count, result.total), (2, 5))
        self.assertAlmostEqual(result.rate, 2 / 5)

    def test_single_card_rate_reads_json_arrays(self):
        builder = ExportBuilder().participant(USER_A).session(USER_A, ["AR", "KT"])
        directory = builder.write(self.tmp / "json", array_style="json")
        self.assertEqual([c.is_single_card for c in load_export(directory).comparisons], [True, False])

    def test_single_card_rate_of_empty_export_is_none(self):
        self.assertIsNone(metrics.single_card_rate(()).rate)


class ChangeAndPairTests(AnalysisTestCase):
    def test_change_count_is_main_parts_before_acceptance(self):
        builder = (ExportBuilder().participant(USER_A)
                   .session(USER_A, ["KD"], changes={1: ["ust", "alt", "aksesuar"]})
                   .session(USER_A, ["KT"], changes={1: ["aksesuar"]})
                   .session(USER_A, ["OD"], changes={1: ["dis"]})
                   .session(USER_A, ["OR"], changes={1: ["ust", "alt", "ayakkabi"]}))
        result = metrics.change_counts(self.load(builder).comparisons)
        self.assertEqual(result["kural"].accepted_count, 2)
        self.assertAlmostEqual(result["kural"].mean, 1.0)   # (2 + 0) / 2; aksesuar sayılmaz
        self.assertAlmostEqual(result["ogrenen"].mean, 1.0)  # red sayılmaz
        self.assertEqual(result["kural"].distribution, {0: 1, 2: 1})

    def test_change_count_reports_parts_and_swaps(self):
        builder = (ExportBuilder().participant(USER_A)
                   .session(USER_A, ["KD"], changes={1: ["ust", "ust", "ust", "alt"]})
                   .session(USER_A, ["KT"]))
        result = metrics.change_counts(self.load(builder).comparisons)["kural"]
        self.assertAlmostEqual(result.mean, 1.0)        # (2 parça + 0) / 2
        self.assertAlmostEqual(result.mean_swaps, 2.0)  # (4 değiştirme + 0) / 2
        self.assertEqual(result.distribution, {0: 1, 2: 1})

    def test_pair_of_acceptance(self):
        builder = (ExportBuilder().participant(USER_A)
                   .session(USER_A, ["HB", "HB", "OT"])
                   .session(USER_A, ["KD"])
                   .session(USER_A, ["HB", "KR"])        # kabul yok
                   .session(USER_A, ["HB", "AT"]))       # tek kart analize girmez; oturum kabulsüz
        result = metrics.pair_of_acceptance(self.load(builder).comparisons)
        self.assertEqual(result.distribution, {1: 1, 3: 1})
        self.assertAlmostEqual(result.mean, 2.0)
        self.assertEqual(result.sessions_without_acceptance, 2)


class LearningCurveTests(AnalysisTestCase):
    def test_rolling_window_per_participant_then_mean(self):
        # A: K K O O ; B: O O  — pencere 2
        builder = (ExportBuilder().participant(USER_A).participant(USER_B)
                   .session(USER_A, ["KT", "KT", "OT", "OT"]).session(USER_B, ["OT", "OT"]))
        curve = metrics.learning_curve(self.load(builder).comparisons, window=2)
        self.assertEqual([p.decision for p in curve], [1, 2, 3, 4])
        self.assertEqual([p.participants for p in curve], [2, 2, 1, 1])
        self.assertAlmostEqual(curve[0].learned_rate, 0.5)   # A: 0/1, B: 1/1
        self.assertAlmostEqual(curve[2].learned_rate, 0.5)   # A: K O
        self.assertAlmostEqual(curve[3].learned_rate, 1.0)
        self.assertEqual(metrics.crossover_point(curve), 4)

    def test_hicbiri_counts_in_window_as_neither(self):
        builder = ExportBuilder().participant(USER_A).session(USER_A, ["HB", "OT"])
        curve = metrics.learning_curve(self.load(builder).comparisons, window=2)
        self.assertAlmostEqual(curve[1].learned_rate, 0.5)
        self.assertAlmostEqual(curve[1].neither_rate, 0.5)

    def test_participants_have_their_own_crossover(self):
        # Pencere 2. A: K K O O O → öğrenen [0, 0, .5, 1, 1], kural [1, 1, .5, 0, 0] → kesişme 4.
        # B: O K O K → öğrenen [1, .5, .5, .5], kural [0, .5, .5, .5] → hep önde değil, kesişme yok.
        builder = (ExportBuilder().participant(USER_A).participant(USER_B)
                   .session(USER_A, ["KT", "KT", "OT", "OT", "OT"]).session(USER_B, ["OT", "KT", "OR", "KR"]))
        people = {p.user_id: p for p in metrics.participants(self.load(builder).comparisons, window=2)}
        a, b = people[USER_A], people[USER_B]
        self.assertEqual((a.decisions, a.preference.counts["ogrenen"], a.preference.counts["kural"]), (5, 3, 2))
        self.assertEqual(a.crossover, 4)
        self.assertAlmostEqual(a.final_learned_rate, 1.0)
        self.assertEqual((b.decisions, b.crossover), (4, None))
        self.assertAlmostEqual(b.final_learned_rate, 0.5)
        self.assertEqual([p.decision for p in a.curve], [1, 2, 3, 4, 5])

    def test_participants_skip_non_preference_and_keep_code_order(self):
        # TEPKISIZ ve AYNI_ karar sayılmaz; yalnız bunları olan katılımcı listede yok.
        builder = (ExportBuilder().participant(USER_B).participant(USER_A).participant(TEAM)
                   .session(USER_B, ["TP", "OT"]).session(USER_A, ["AT", "HB", "KT"]).session(TEAM, ["TP"]))
        people = metrics.participants(self.load(builder).comparisons, window=10)
        self.assertEqual([p.user_id for p in people], [USER_A, USER_B])
        self.assertEqual([p.decisions for p in people], [2, 1])
        self.assertEqual(people[0].preference.counts["yok"], 1)

    def test_participant_codes_sort_naturally(self):
        builder = ExportBuilder()
        for code in ("K10", "K2", "K1"):
            builder.participant(code).session(code, ["OT"])
        self.assertEqual([p.user_id for p in metrics.participants(self.load(builder).comparisons, window=10)],
                         ["K1", "K2", "K10"])

    def test_preference_by_bucket_uses_participant_order(self):
        builder = ExportBuilder().participant(USER_A).session(USER_A, ["KT", "KT", "OT", "OT", "OT"])
        buckets = metrics.preference_by_bucket(self.load(builder).comparisons, size=2)
        self.assertEqual([(b.start, b.end) for b in buckets], [(1, 2), (3, 4), (5, 6)])
        self.assertEqual([b.result.counts["ogrenen"] for b in buckets], [0, 2, 1])


# 4. hafta planı (1 Aralık) Z11 tablosu: C10'un yazacağı sütunlar ("C# API Uçları" 5. bölüm +
# Ömer'in okuyucusu için is_team, is_persona). Liste tablolarında Ömer'in sütun adları aynen kalır.
C10_COLUMNS = {
    "participants.csv": ["participant_code", "age_at_start", "type", "is_deleted", "is_team", "is_persona"],
    "comparison_sessions.csv": ["id", "participant_code", "city_id", "district_id", "target_date",
                                "time_of_day_id", "event_style_id", "wants_accessories", "feels_like_temp",
                                "weather_condition_id", "created_at"],
    "comparisons.csv": ["id", "session_id", "sequence_no", "left_method_id", "rule_outfit", "learned_outfit",
                        "accessories", "result_id", "learned_pick_mode_id", "final_outfit", "created_at",
                        "selected_at", "completed_at"],
    "outfit_changes.csv": ["id", "comparison_id", "order_no", "category_id", "method_id", "old_item_id",
                           "new_item_id", "created_at"],
    "methods.csv": ["id", "value"],
    "categories.csv": ["id", "value"],
    "learned_pick_modes.csv": ["id", "value", "is_random"],
    "result_statuses.csv": ["id", "value", "result_key", "selected", "acceptance", "in_preference_analysis",
                            "in_acceptance_analysis"],
}
# E9'un okumadığı, ama zip'te bulunan dosyalar (model doğruluğu ve listeler).
C10_UNREAD_FILES = ("clothes.csv", "model_predictions.csv", "label_changes.csv", "subtypes.csv", "colors.csv",
                    "tones.csv", "label_fields.csv", "label_change_stages.csv")


def _as_c10(directory):
    """Builder'ın yazdığı CSV'leri C10 sütun sırasına çevirir; E9'un okumadığı sütun ve dosyaları boş ekler."""
    for file, columns in C10_COLUMNS.items():
        path = directory / file
        with path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns)
            writer.writeheader()
            for row in rows:
                writer.writerow({column: row.get(column, "") for column in columns})
    for file in C10_UNREAD_FILES:
        (directory / file).write_text("id\n", encoding="utf-8")
    return directory


class C10FormatTests(AnalysisTestCase):
    """M9: 4. hafta planındaki C10 biçimi (katılımcı kodu K1, K2…, is_team, is_persona)."""

    def test_mapping_reads_only_columns_c10_writes(self):
        fmt = ExportFormat.load()
        for name, table in fmt.files.items():
            self.assertIn(table.file, C10_COLUMNS, name)
            self.assertLessEqual(set(table.columns.values()), set(C10_COLUMNS[table.file]), table.file)

    def test_participant_code_links_sessions_to_participants(self):
        fmt = ExportFormat.load()
        self.assertEqual(fmt.files["participants"].columns["id"], "participant_code")
        self.assertEqual(fmt.files["comparison_sessions"].columns["user_id"], "participant_code")

    def test_c10_shaped_zip_is_read_and_team_persona_are_separated(self):
        builder = (ExportBuilder().participant("K1").participant("K2", is_team=True)
                   .participant("K3", is_persona=True)
                   .session("K1", ["OT"]).session("K2", ["KT"]).session("K3", ["HB", "KD"], changes={2: ["ust"]}))
        directory = _as_c10(builder.write(self.tmp / "c10"))
        archive = self.tmp / "export.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            for path in sorted(directory.iterdir()):
                zf.write(path, f"export/{path.name}")
        export = load_export(archive)
        self.assertEqual([(c.user_id, c.result_key) for c in export.comparisons], [("K1", "OT"), ("K2", "KT")])
        self.assertEqual([c.user_id for c in load_export(archive, include_team=False).comparisons], ["K1"])
        self.assertEqual((export.team_user_ids, export.persona_user_ids), (frozenset({"K2"}), frozenset({"K3"})))
        everyone = load_export(archive, include_team=True, include_persona=True)
        self.assertEqual({c.user_id for c in everyone.comparisons}, {"K1", "K2", "K3"})
        self.assertEqual([c.main_changes for c in everyone.comparisons if c.result_key == "KD"], [1])
        self.assertFalse(export.is_fake)

    def test_session_of_unknown_participant_is_an_error(self):
        # Katılımcı listesinde olmayan bir kod sessizce "gerçek" sayılırsa ekip hesabı ana analize sızar.
        builder = ExportBuilder().participant("K1").session("K1", ["OT"]).session("K9", ["KT"])
        with self.assertRaisesRegex(ValueError, "K9"):
            self.load(builder)

    def test_comparison_of_unknown_session_is_an_error(self):
        builder = ExportBuilder().participant("K1").session("K1", ["OT"])
        builder.comparisons.append({**builder.comparisons[0], "id": 2, "session_id": 7})
        with self.assertRaisesRegex(ValueError, "comparison_sessions.*7"):
            self.load(builder)

    def test_fake_export_uses_participant_codes(self):
        directory = write_fake_export(self.tmp / "f", seed=42)
        export = load_export(directory, include_team=True, include_persona=True)
        self.assertEqual({c.user_id for c in export.comparisons}, {f"K{i}" for i in range(1, 8)})
        self.assertEqual((export.team_user_ids, export.persona_user_ids), (frozenset({"K6"}), frozenset({"K7"})))


class FakeExportAndReportTests(AnalysisTestCase):
    def test_fake_export_is_deterministic_and_marked(self):
        a = write_fake_export(self.tmp / "a", seed=42)
        b = write_fake_export(self.tmp / "b", seed=42)
        for path in sorted(a.iterdir()):
            self.assertEqual(path.read_bytes(), (b / path.name).read_bytes(), path.name)
        export = load_export(a)
        self.assertTrue(export.is_fake)
        self.assertGreater(len(export.comparisons), 100)

    def test_fake_export_uses_every_result_code_and_has_a_team_account(self):
        directory = write_fake_export(self.tmp / "f", seed=42)
        everyone = load_export(directory)
        self.assertGreater(len(everyone.comparisons), len(load_export(directory, include_team=False).comparisons))
        keys = {c.result_key for c in everyone.comparisons}
        self.assertLessEqual({"KS", "OS", "KT", "KD", "KR", "OT", "OD", "OR", "HB", "AT", "TP"}, keys)

    def test_fake_export_has_a_persona_account_and_repeated_swaps(self):
        directory = write_fake_export(self.tmp / "f", seed=42)
        self.assertEqual(len(load_export(directory).persona_user_ids), 1)
        everyone = load_export(directory, include_team=True, include_persona=True)
        self.assertGreater(len(everyone.comparisons), len(load_export(directory, include_team=True).comparisons))
        self.assertTrue(any(c.main_swaps > c.main_changes for c in everyone.comparisons))

    def test_report_has_all_metrics_for_all_cards_and_model_only(self):
        export = load_export(write_fake_export(self.tmp / "f", seed=42))
        report = build_report(export, AnalysisSettings.load())
        self.assertEqual(set(report), {"tum_kartlar", "yalnizca_model"})
        for section in report.values():
            self.assertEqual(set(section), {"tercih", "kabul", "degisiklik", "kacinci_cift", "ogrenme_egrisi",
                                            "kesisme", "dilimler", "haftalar", "tek_kart", "katilimcilar",
                                            "ogrenen_testi", "isaret_testi", "sol_kart"})
        self.assertGreater(report["tum_kartlar"]["tek_kart"].count, 0)
        self.assertLess(report["yalnizca_model"]["tercih"].total, report["tum_kartlar"]["tercih"].total)

    def test_cli_writes_graph_and_summary(self):
        directory = write_fake_export(self.tmp / "f", seed=42)
        out = self.tmp / "out"
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            report_main(["--input", str(directory), "--output-dir", str(out)])
        self.assertIn("SAHTE", stdout.getvalue())
        self.assertTrue((out / "E9-ogrenme-egrisi.png").stat().st_size > 10_000)
        summary = (out / "E9-ozet.csv").read_text(encoding="utf-8")
        self.assertIn("SAHTE", summary)
        self.assertIn("tercih_ogrenen", summary)
        first = min(c.user_id for c in load_export(directory).comparisons)
        self.assertIn(f"katilimci_{first}_kesisme", summary)
        self.assertTrue((out / "E9-katilimci-egrileri.png").stat().st_size > 10_000)
        # Pilot protokolü: birincil ölçütün GA ve binom testi, kişi başına test, işaret testi, sol/sağ kontrolü.
        for metric in ("yalnizca_model,ogrenen_testi_ga_alt", "yalnizca_model,ogrenen_testi_p",
                       f"yalnizca_model,katilimci_{first}_ogrenen_testi_p", "yalnizca_model,isaret_testi_p",
                       "tum_kartlar,sol_kart_pay", "tum_kartlar,sol_kart_p"):
            self.assertIn(metric, summary)
        text = stdout.getvalue()
        self.assertIn("%95 GA", text)
        self.assertIn("%50'ye karşı binom p=", text)
        self.assertIn("Kişi düzeyi işaret testi", text)
        self.assertIn("Sol kart seçilme payı", text)

    def test_cli_only_persona_reports_just_the_persona(self):
        # M8: persona sonuçları ayrı; sahte veride bir persona hesabı var.
        directory = write_fake_export(self.tmp / "f", seed=42)
        out = self.tmp / "out"
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            report_main(["--input", str(directory), "--output-dir", str(out), "--only", "persona"])
        text = stdout.getvalue()
        (persona,) = load_export(directory).persona_user_ids
        others = {c.user_id for c in load_export(directory, include_team=True).comparisons}
        self.assertIn("yalnız persona", text)
        self.assertIn(persona, text)
        summary = (out / "E9-ozet.csv").read_text(encoding="utf-8")
        self.assertIn(f"katilimci_{persona}_karar", summary)
        for other in others:
            self.assertNotIn(other, text + summary)
        for extra in ("--exclude-team", "--include-team", "--include-persona"):
            with self.subTest(extra=extra), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                report_main(["--input", str(directory), "--output-dir", str(out), "--only", "persona", extra])

    def test_cli_main_analysis_includes_team_by_default(self):
        # Varsayılan komut ana analizdir (ekip dahil, persona hariç); --include-team eski komutlar için aynı sonucu verir.
        directory = write_fake_export(self.tmp / "f", seed=42)

        def preference_total(*flags):
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                report_main(["--input", str(directory), "--output-dir", str(self.tmp / "out"), *flags])
            return int(re.search(r"(\d+) tercih kararı", stdout.getvalue()).group(1))

        everyone_but_persona = sum(c.in_preference for c in load_export(directory).comparisons)
        only_real = sum(c.in_preference for c in load_export(directory, include_team=False).comparisons)
        self.assertLess(only_real, everyone_but_persona)
        self.assertEqual(preference_total(), everyone_but_persona)
        self.assertEqual(preference_total("--include-team"), everyone_but_persona)
        self.assertEqual(preference_total("--exclude-team"), only_real)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            report_main(["--input", str(directory), "--include-team", "--exclude-team"])


class StatisticsTests(AnalysisTestCase):
    """Pilot protokolü (12 Ara): %95 güven aralığı, %50'ye karşı binom testi, işaret testi, sol/sağ kontrolü.

    Beklenen değerler elle hesaplandı; Clopper–Pearson sınırları scipy `binomtest` ile bir kez karşılaştırıldı
    (scipy bağımlılık değildir, testte kullanılmaz).
    """

    def num(self, value: float | None) -> float:
        """Değerin dolu olduğunu denetler; tip denetleyicisi için `float` döndürür."""
        self.assertIsNotNone(value)
        assert value is not None
        return value

    def test_binomial_test_two_sided_exact_p_and_clopper_pearson_interval(self):
        r = metrics.binomial_test(7, 10)
        self.assertAlmostEqual(self.num(r.share), 0.7)
        self.assertAlmostEqual(self.num(r.p_value), 352 / 1024)  # 2 × P(X ≥ 7) = 2 × 176/1024
        self.assertAlmostEqual(self.num(r.ci_low), 0.347547, places=5)
        self.assertAlmostEqual(self.num(r.ci_high), 0.933260, places=5)
        none = metrics.binomial_test(0, 10)
        self.assertAlmostEqual(self.num(none.p_value), 2 / 1024)
        self.assertEqual(none.ci_low, 0.0)
        self.assertAlmostEqual(self.num(none.ci_high), 1 - 0.025 ** (1 / 10), places=6)
        everyone = metrics.binomial_test(10, 10)
        self.assertEqual(everyone.ci_high, 1.0)
        self.assertAlmostEqual(self.num(everyone.ci_low), 0.025 ** (1 / 10), places=6)
        half = metrics.binomial_test(200, 400)
        self.assertAlmostEqual(self.num(half.p_value), 1.0)
        self.assertLess(self.num(half.ci_low), 0.5)
        self.assertGreater(self.num(half.ci_high), 0.5)

    def test_binomial_test_uses_point_probabilities_for_asymmetric_null(self):
        # Binom(2, 0,25): P(0)=0,5625, P(1)=0,375, P(2)=0,0625; p = olasılığı gözlenenden büyük olmayanlar.
        self.assertAlmostEqual(self.num(metrics.binomial_test(1, 2, null_share=0.25).p_value), 0.4375)
        self.assertAlmostEqual(self.num(metrics.binomial_test(2, 2, null_share=0.25).p_value), 0.0625)
        wide = metrics.binomial_test(7, 10, confidence=0.99)
        narrow = metrics.binomial_test(7, 10, confidence=0.90)
        self.assertLess(self.num(wide.ci_low), self.num(narrow.ci_low))
        self.assertGreater(self.num(wide.ci_high), self.num(narrow.ci_high))

    def test_binomial_test_without_trials_is_empty_and_bad_input_raises(self):
        empty = metrics.binomial_test(0, 0)
        self.assertEqual((empty.share, empty.ci_low, empty.ci_high, empty.p_value), (None, None, None, None))
        for args, kwargs in (((3, 2), {}), ((-1, 2), {}), ((1.0, 2), {}), ((1, 2), {"null_share": 1.0}),
                             ((1, 2), {"confidence": 0.0})):
            with self.subTest(args=args, kwargs=kwargs), self.assertRaises(ValueError):
                metrics.binomial_test(*args, **kwargs)  # pyright: ignore[reportArgumentType]  (bilerek hatalı girdi)

    def test_learned_share_test_counts_chosen_cards_only(self):
        # Paydada yalnız kural ve öğrenen seçimleri: HICBIRI, AYNI_ ve TEPKISIZ girmez.
        builder = ExportBuilder().participant(USER_A).session(USER_A, ["KS", "OS", "OT", "OD", "HB", "HB", "AT", "TP"])
        r = metrics.learned_share_test(self.load(builder).comparisons)
        self.assertEqual((r.successes, r.trials), (3, 4))
        self.assertAlmostEqual(self.num(r.p_value), 10 / 16)

    def test_left_card_share_ignores_method_and_skips_neither_and_single_cards(self):
        builder = ExportBuilder().participant(USER_A).session(
            USER_A, ["KT", "OT", "OS", "KS", "HB", "KT", "AT"], single=(6,),
            lefts={1: "kural", 2: "kural", 3: "ogrenen", 4: "ogrenen", 5: "ogrenen", 6: "kural"})
        comparisons = self.load(builder).comparisons
        self.assertEqual([c.left_method for c in comparisons][:4], ["kural", "kural", "ogrenen", "ogrenen"])
        r = metrics.left_card_share(comparisons)
        # 1: kural solda seçildi (sol), 2: öğrenen sağda (sağ), 3: öğrenen solda (sol), 4: kural sağda (sağ).
        self.assertEqual((r.successes, r.trials), (2, 4))

    def test_left_method_may_be_empty(self):
        builder = ExportBuilder().participant(USER_A).session(USER_A, ["KT", "OT"], lefts={1: None})
        comparisons = self.load(builder).comparisons
        self.assertIsNone(comparisons[0].left_method)
        self.assertEqual(metrics.left_card_share(comparisons).trials, 1)

    def test_participant_tests_and_sign_test_drop_ties(self):
        users = [f"K{i}" for i in range(1, 6)]
        builder = ExportBuilder()
        for user in users:
            builder.participant(user)
        builder.session("K1", ["OT", "OT", "OS", "KT"])   # 3/4 öğrenen → üstte
        builder.session("K2", ["OD"])                     # 1/1 → üstte
        builder.session("K3", ["KT", "KR"])               # 0/2 → altta
        builder.session("K4", ["OT", "KT"])               # 1/2 → eşit, sayılmaz
        builder.session("K5", ["HB", "HB"])               # seçilen kart yok, sayılmaz
        people = metrics.participants(self.load(builder).comparisons, 10)
        tests = {p.user_id: p.learned_test for p in people}
        self.assertEqual((tests["K1"].successes, tests["K1"].trials), (3, 4))
        self.assertIsNone(tests["K5"].share)
        sign = metrics.participant_sign_test(people)
        self.assertEqual((sign.successes, sign.trials), (2, 3))
        self.assertAlmostEqual(self.num(sign.p_value), 1.0)

    def test_sign_test_five_of_five_gives_protocol_p_value(self):
        # Pilot protokolü, sınırlılıklar: beşi de aynı yönde olsa kişi düzeyi işaret testinin p'si 0,0625.
        builder = ExportBuilder()
        for i in range(1, 6):
            builder.participant(f"K{i}").session(f"K{i}", ["OT", "OT", "KT"])
        sign = metrics.participant_sign_test(metrics.participants(self.load(builder).comparisons, 10))
        self.assertEqual((sign.successes, sign.trials), (5, 5))
        self.assertAlmostEqual(self.num(sign.p_value), 0.0625)

    def test_sign_test_and_left_control_keep_half_as_null(self):
        # Eşik ayardan gelse de işaret testinde "üstte" olasılığı 0,5; sol/sağ kontrolü her zaman %50'ye karşı.
        builder = ExportBuilder()
        for i in range(1, 6):
            builder.participant(f"K{i}").session(f"K{i}", ["OT", "OT", "OT", "KT"], lefts={4: "ogrenen"})
        comparisons = self.load(builder).comparisons
        people = metrics.participants(comparisons, 10, null_share=0.6)
        sign = metrics.participant_sign_test(people, null_share=0.6)
        self.assertEqual((sign.successes, sign.trials, sign.null_share), (5, 5, 0.5))
        self.assertAlmostEqual(self.num(sign.p_value), 0.0625)
        self.assertEqual(metrics.participant_sign_test(people, null_share=0.75).trials, 0)  # hepsi tam 3/4
        left = metrics.left_card_share(comparisons, confidence=0.9)
        self.assertEqual((left.null_share, left.confidence), (0.5, 0.9))
        report = build_report(self.load(builder), AnalysisSettings(10, 10, 0.95, 0.9))
        self.assertEqual(report["tum_kartlar"]["sol_kart"].null_share, 0.5)
        self.assertEqual(report["tum_kartlar"]["ogrenen_testi"].null_share, 0.9)

    def test_cli_without_preference_decisions_reports_no_data(self):
        builder = ExportBuilder().participant(USER_A).session(USER_A, ["TP", "BK", "AT"])
        directory = builder.write(self.tmp / "e")
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            report_main(["--input", str(directory), "--output-dir", str(self.tmp / "out")])
        self.assertIn("Kişi düzeyi işaret testi: veri yok", stdout.getvalue())
        self.assertIn("Sol kart seçilme payı (kontrol): veri yok", stdout.getvalue())
        summary = (self.tmp / "out" / "E9-ozet.csv").read_text(encoding="utf-8")
        self.assertIn("yalnizca_model,ogrenen_testi_n,0", summary)
        self.assertIn("yalnizca_model,ogrenen_testi_p,\n", summary)
        self.assertIn("tum_kartlar,sol_kart_h0_pay,0.5000", summary)

    def test_settings_hold_confidence_and_null_share(self):
        settings = AnalysisSettings.load()
        self.assertEqual((settings.confidence_level, settings.null_share), (0.95, 0.5))
        for name, value in (("confidence_level", 1.0), ("null_share", 0), ("null_share", "0.5"),
                            ("confidence_level", True), ("null_share", float("nan"))):
            values = {"window": 10, "bucket_size": 10, "confidence_level": 0.95, "null_share": 0.5, name: value}
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                AnalysisSettings(**values)

    def test_report_model_only_section_carries_primary_test(self):
        builder = ExportBuilder().participant(USER_A).session(
            USER_A, ["OT", "KT", "OT", "OT"], pick_modes={1: "soguk_baslangic", 2: "kesif"})
        report = build_report(self.load(builder), AnalysisSettings.load())
        self.assertEqual((report["tum_kartlar"]["ogrenen_testi"].successes,
                          report["tum_kartlar"]["ogrenen_testi"].trials), (3, 4))
        primary = report["yalnizca_model"]["ogrenen_testi"]
        self.assertEqual((primary.successes, primary.trials), (2, 2))
        self.assertAlmostEqual(self.num(primary.p_value), 0.5)


class ThesisTablesTests(AnalysisTestCase):
    """Tez 6.9: katılımcı tablosu (yaş, dolap), sayılı oranlar, ana grafik ve 10. karar çizgisi."""

    def _c10_with_details(self):
        builder = (ExportBuilder().participant("K1").participant("K2").participant("K3", is_team=True)
                   .session("K1", ["OT", "KT", "HB"]).session("K3", ["KT"]))
        directory = _as_c10(builder.write(self.tmp / "c10"))
        rows = list(csv.DictReader((directory / "participants.csv").open(encoding="utf-8")))
        ages = {"K1": "24", "K2": "", "K3": "26"}
        with (directory / "participants.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=C10_COLUMNS["participants.csv"])
            writer.writeheader()
            for row in rows:
                writer.writerow({**row, "age_at_start": ages[row["participant_code"]],
                                 "type": "ekip" if row["participant_code"] == "K3" else "gercek",
                                 "is_deleted": "true" if row["participant_code"] == "K2" else "false"})
        # K1: 3 onaylı, 1 silinmiş, 1 taslak (onaylanmamış) parça; K3: 1 onaylı.
        clothes = [("K1", "a", ""), ("K1", "a", ""), ("K1", "a", ""), ("K1", "a", "d"), ("K1", "", ""),
                   ("K3", "a", "")]
        with (directory / "clothes.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["id", "participant_code", "status_id", "approved_at", "deleted_at"])
            for i, (code, approved, deleted) in enumerate(clothes, 1):
                writer.writerow([i, code, 2, "2026-12-13T10:00:00Z" if approved else "",
                                 "2026-12-14T10:00:00Z" if deleted else ""])
        return directory

    def test_participant_details_read_age_type_and_approved_undeleted_wardrobe(self):
        export = load_export(self._c10_with_details(), include_team=False)
        self.assertEqual([(p.id, p.age, p.type, p.is_deleted, p.wardrobe_size) for p in export.participants],
                         [("K1", 24, "gercek", False, 3), ("K2", None, "gercek", True, 0)])

    def test_missing_details_do_not_fail_and_leave_cells_empty(self):
        # Eski dışa aktarma ve testler: yaş sütunu ve clothes.csv yok → hata değil, boş hücre.
        export = self.load(ExportBuilder().participant(USER_A).session(USER_A, ["OT"]))
        self.assertEqual([(p.age, p.type, p.wardrobe_size) for p in export.participants], [(None, None, None)])

    def test_participant_rows_skip_accounts_without_comparisons(self):
        from analysis.report import participant_rows
        export = load_export(self._c10_with_details(), include_team=False)
        # K1: 3 karşılaştırma, hepsi tercih kararı (OT, KT, HB); sahte oturumlarda seçilme biçimi model.
        rows = participant_rows(export)
        self.assertEqual([row[:5] for row in rows], [("K1", "24", "3", "3", "3")])

    def test_rates_are_written_with_counts_and_turkish_decimals(self):
        from analysis.report import _p_text, _pct, write_tables
        self.assertEqual(_pct(26, 42), "%61,9 (26/42)")
        self.assertEqual(_pct(0, 0), "—")
        self.assertEqual((_p_text(0.0004), _p_text(0.0342), _p_text(1.0)), ("p < 0,001", "p = 0,034", "p = 1,000"))
        export = load_export(self._c10_with_details(), include_team=False)
        path = self.tmp / "tablolar.md"
        write_tables(build_report(export, AnalysisSettings.load()), export, path, population="test",
                     source_name="deneme.zip")
        text = path.read_text(encoding="utf-8")
        self.assertIn("| K1 | 24 | 3 | 3 | 3 |", text)
        self.assertIn("| Öğrenen kart | %33,3 (1/3) |", text)
        self.assertIn("| İkisi de olmaz | %33,3 (1/3) |", text)
        self.assertIn("Kart seçilen kararlarda öğrenen kartın payı: %50,0 (1/2), %95 GA", text)
        self.assertNotIn("SAHTE", text)

    def test_learning_curve_marker_is_the_cold_start_limit_from_settings(self):
        from analysis.report import cold_start_limit
        settings = json.loads(Path("recommendation/learned_settings.json").read_text(encoding="utf-8"))
        self.assertEqual(cold_start_limit(), settings["cold_start_limit"])
        self.assertEqual(cold_start_limit(), 10)

    def test_cli_writes_thesis_tables_and_preference_chart(self):
        directory = write_fake_export(self.tmp / "f", seed=42)
        out = self.tmp / "out"
        with contextlib.redirect_stdout(io.StringIO()):
            report_main(["--input", str(directory), "--output-dir", str(out), "--exclude-team"])
        self.assertTrue((out / "E9-tercih-orani.png").stat().st_size > 10_000)
        text = (out / "E9-tablolar.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("> **SAHTE VERİ.**"))
        for heading in ("## Katılımcılar", "## Tercih oranı · Bütün veri",
                        "## Tercih oranı · Yalnızca modelin seçtiği kartlar", "## Yönteme göre sonuçlar · Bütün veri",
                        "## Değişiklik sayısı · Bütün veri"):
            self.assertIn(heading, text)
        self.assertRegex(text, r"\| K1 \| \d+ \| \d+ \| \d+ \| \d+ \| \d+ \|")
        self.assertNotIn("| K7 |", text)  # sahte ekip hesabı --exclude-team ile çıkar


if __name__ == "__main__":
    unittest.main()
