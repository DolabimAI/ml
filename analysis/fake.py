"""E9: analiz kodunu denemek için SAHTE dışa aktarma üretir.

**Bu veri sahtedir; gerçek kullanıcı verisi değildir.** Yalnız iskeletin uçtan uca çalıştığını
göstermek içindir; sayıları tezde sonuç olarak kullanılmaz. Biçim `export_format.json`'daki
eşlemeyle yazılır; klasöre `SAHTE_VERI.txt` işareti bırakılır, rapor grafiğe bunu yazar.

    python -m analysis.fake --output data/analysis/sahte_export
"""

import argparse
import csv
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .export import FAKE_MARKER, ExportFormat

METHODS = ("kural", "ogrenen", "ortak_kural")
CATEGORIES = ("ust", "alt", "tek_parca", "dis", "ayakkabi", "aksesuar")
PICK_MODES = (("model", False), ("kesif", True), ("soguk_baslangic", True))
# api/db/002_seed_lookups.sql ile aynı satırlar (value, result_key, selected, acceptance, tercih, kabul).
RESULT_STATUSES = (
    ("BEKLIYOR", "BK", None, None, False, False), ("KURAL_SECILDI", "KS", "kural", None, True, False),
    ("OGRENEN_SECILDI", "OS", "ogrenen", None, True, False), ("KURAL_TEMIZ", "KT", "kural", "temiz", True, True),
    ("KURAL_DEGISIKLIKLE", "KD", "kural", "degisiklikle", True, True), ("KURAL_RED", "KR", "kural", "red", True, True),
    ("OGRENEN_TEMIZ", "OT", "ogrenen", "temiz", True, True),
    ("OGRENEN_DEGISIKLIKLE", "OD", "ogrenen", "degisiklikle", True, True),
    ("OGRENEN_RED", "OR", "ogrenen", "red", True, True), ("HICBIRI", "HB", "yok", None, True, False),
    ("AYNI_TEMIZ", "AT", "ikisi", "temiz", False, False),
    ("AYNI_DEGISIKLIKLE", "AD", "ikisi", "degisiklikle", False, False),
    ("AYNI_RED", "AR", "ikisi", "red", False, False), ("TEPKISIZ", "TP", None, None, False, False),
)
START = datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)
DAYS = 7
REAL_PARTICIPANTS = 5  # ardından bir ekip ve bir persona hesabı
COLD_START = 10
EXPLORATION = 0.10


def _learned_preference(learning_decisions: int, bias: float) -> float:
    """Sahte zevk: öğrenen kartın seçilme olasılığı karar biriktikçe artar."""
    return min(0.85, max(0.15, 0.40 + bias + 0.35 * min(1.0, learning_decisions / 30)))


def _simulate(rng: random.Random):
    participants, sessions, comparisons = [], [], []
    for index in range(REAL_PARTICIPANTS + 2):
        user_id = f"K{index + 1}"  # C10: katılımcı kodu kayıt sırasıyla K1, K2…
        rng.getrandbits(128)  # eski UUID çekimi; tohum 42'nin geri kalan sahte verisi değişmesin
        participants.append({"id": user_id, "is_team": index == REAL_PARTICIPANTS,
                             "is_persona": index == REAL_PARTICIPANTS + 1})
        bias = rng.uniform(-0.15, 0.15)
        learning = 0
        for day in range(DAYS):
            for slot in range(rng.randint(2, 4)):
                created = START + timedelta(days=day, hours=2 * slot, minutes=rng.randint(0, 50))
                session_id = len(sessions) + 1
                sessions.append({"id": session_id, "user_id": user_id, "created_at": created})
                for sequence_no in range(1, 6):
                    created += timedelta(minutes=1)
                    if learning < COLD_START:
                        mode = "soguk_baslangic"
                    else:
                        mode = "kesif" if rng.random() < EXPLORATION else "model"
                    roll = rng.random()
                    changed: list[str] = []
                    if roll < 0.08:
                        key = rng.choice(("AT", "AT", "AD", "AR"))
                        if key == "AD":
                            changed = [rng.choice(CATEGORIES[:5])]
                    elif roll < 0.11:
                        key = "TP"
                    elif roll < 0.11 + max(0.05, 0.25 - learning / 200):
                        key = "HB"
                    else:
                        method = "O" if rng.random() < _learned_preference(learning, bias) else "K"
                        end = rng.random()
                        if end < 0.03:
                            key = method + "S"
                        elif end < 0.60:
                            key = method + "T"
                        elif end < 0.85:
                            key = method + "D"
                            changed = rng.sample(CATEGORIES[:5], rng.randint(1, 2))
                            if rng.random() < 0.3:
                                changed.append(changed[0])  # aynı parça ikinci kez değişti (26 → 27 → 28)
                        else:
                            key = method + "R"
                            changed = rng.sample(CATEGORIES[:5], rng.randint(0, 2))
                        if rng.random() < 0.3:
                            changed.append("aksesuar")  # aksesuar değişikliği "değişiklik" sayılmaz
                    comparisons.append({"session_id": session_id, "sequence_no": sequence_no, "key": key,
                                        "mode": mode, "created_at": created, "changes": changed})
                    if key in ("KT", "KD", "KR", "OT", "OD", "OR", "HB"):
                        learning += 1
                    if key != "HB":
                        break
    return participants, sessions, comparisons


def write_fake_export(directory: str | Path, *, seed: int = 42) -> Path:
    """Sahte dışa aktarmayı `directory`'ye yazar ve klasörü döner. Aynı tohum aynı dosyaları üretir."""
    fmt = ExportFormat.load()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    participants, sessions, comparisons = _simulate(rng)

    method_id = {value: i for i, value in enumerate(METHODS, 1)}
    category_id = {value: i for i, value in enumerate(CATEGORIES, 1)}
    mode_id = {value: i for i, (value, _) in enumerate(PICK_MODES, 1)}
    result_id = {row[1]: i for i, row in enumerate(RESULT_STATUSES, 1)}

    def pg(values):
        return "{" + ",".join(str(v) for v in values) + "}"

    tables = {
        "methods": [{"id": i, "value": v} for v, i in method_id.items()],
        "categories": [{"id": i, "value": v} for v, i in category_id.items()],
        "learned_pick_modes": [{"id": i, "value": v, "is_random": r} for i, (v, r) in enumerate(PICK_MODES, 1)],
        "result_statuses": [{"id": i, "value": v, "result_key": k, "selected": s, "acceptance": a,
                             "in_preference_analysis": p, "in_acceptance_analysis": q}
                            for i, (v, k, s, a, p, q) in enumerate(RESULT_STATUSES, 1)],
        "participants": participants,
        "comparison_sessions": [{**s, "created_at": s["created_at"].isoformat()} for s in sessions],
        "comparisons": [], "outfit_changes": [],
    }
    for comparison_id, c in enumerate(comparisons, 1):
        single = c["key"][0] == "A"
        rule_outfit = rng.sample(range(1, 40), 3)
        learned_outfit = list(reversed(rule_outfit)) if single else rng.sample(range(1, 40), 3)
        tables["comparisons"].append({
            "id": comparison_id, "session_id": c["session_id"], "sequence_no": c["sequence_no"],
            "left_method_id": method_id["kural"] if single else method_id[rng.choice(("kural", "ogrenen"))],
            "rule_outfit": pg(rule_outfit), "learned_outfit": pg(learned_outfit),
            "accessories": pg([]), "result_id": result_id[c["key"]], "learned_pick_mode_id": mode_id[c["mode"]],
            "final_outfit": "", "created_at": c["created_at"].isoformat(), "selected_at": "", "completed_at": "",
        })
        for order_no, category in enumerate(c["changes"], 1):
            tables["outfit_changes"].append({
                "id": len(tables["outfit_changes"]) + 1, "comparison_id": comparison_id, "order_no": order_no,
                "category_id": category_id[category],
                "method_id": method_id["ortak_kural" if category == "aksesuar" else "kural"],
                "old_item_id": rng.randint(1, 40), "new_item_id": rng.randint(1, 40),
                "created_at": c["created_at"].isoformat(),
            })

    # Katılımcı tablosu ayrıntıları (yaş, dolap) ayrı üreteçle: tohum 42'nin geri kalan sahte verisi değişmesin.
    details_rng = random.Random(seed + 1)
    tables["clothes"] = []
    for person in participants:
        person.update(age=details_rng.randint(21, 27), type="persona" if person["is_persona"]
                      else "ekip" if person["is_team"] else "gercek", is_deleted=False)
        for _ in range(details_rng.randint(15, 35)):
            deleted = details_rng.random() < 0.1
            tables["clothes"].append({"user_id": person["id"], "approved_at": START.isoformat(),
                                      "deleted_at": START.isoformat() if deleted else None})

    for name, rows in tables.items():
        table = fmt.files[name] if name in fmt.files else fmt.details[name]
        columns = dict(table.columns)
        if name in fmt.details and name in fmt.files:  # aynı dosyanın isteğe bağlı sütunları (participants)
            columns.update(fmt.details[name].columns)
        with (directory / table.file).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(list(columns.values()))
            for row in rows:
                writer.writerow([("true" if v else "false") if isinstance(v, bool) else ("" if v is None else v)
                                 for v in (row.get(internal) for internal in columns)])
    (directory / FAKE_MARKER).write_text(
        "Bu klasördeki CSV'ler SAHTEDİR (analysis.fake, tohum "
        f"{seed}). Gerçek kullanıcı verisi değildir; tezde sonuç olarak kullanılmaz.\n", encoding="utf-8")
    return directory


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="E9 için SAHTE dışa aktarma üretir.")
    parser.add_argument("--output", default="data/analysis/sahte_export")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    path = write_fake_export(args.output, seed=args.seed)
    print(f"SAHTE dışa aktarma yazıldı: {path}")


if __name__ == "__main__":
    main()
