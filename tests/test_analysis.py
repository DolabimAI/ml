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

    def session(self, user_id, results, *, pick_modes=None, changes=None, single=()):
        """results: sıra sırasıyla sonuç kodları (KT, HB, ...). changes: {sıra: [kategori, ...]}.

        AYNI_ sonuçları ve `single` içindeki sıralar tek karttır (iki kombin aynı).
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
            "left_method_id": ids["methods"]["kural"], "rule_outfit": arr([1, 2, 3]),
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
                                            "kesisme", "dilimler", "haftalar", "tek_kart", "katilimcilar"})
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


if __name__ == "__main__":
    unittest.main()
