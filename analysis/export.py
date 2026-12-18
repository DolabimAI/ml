"""E9: C10 dışa aktarmasını (klasör ya da .zip) okuyup karşılaştırma kayıtlarına çevirir.

Dosya ve sütun adları yalnız `export_format.json`'dadır. Liste tablolarının id'leri koda
çevrilir; sonuç bayrakları (tercih/kabul oranına girer mi) dışa aktarılan `result_statuses`
tablosundan okunur. Ekip ve persona hesapları varsayılan olarak çıkarılır; hesabını
silmiş katılımcının kararları (kimliksiz araştırma verisi, C9) analize girer.
"""

import csv
import io
import json
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

FAKE_MARKER = "SAHTE_VERI.txt"
ACCEPTED_METHODS = ("kural", "ogrenen")
ONLY_GROUPS = ("team", "persona")  # yalnız bu hesaplar (M8: persona sonuçları ayrı raporlanır)


@dataclass(frozen=True)
class TableFormat:
    file: str
    columns: dict[str, str]  # iç ad → CSV sütunu


@dataclass(frozen=True)
class ExportFormat:
    files: dict[str, TableFormat]
    details: dict[str, TableFormat] = field(default_factory=dict)  # isteğe bağlı: katılımcı tablosu

    @classmethod
    def load(cls, path: str | Path | None = None) -> "ExportFormat":
        source = Path(path) if path is not None else Path(__file__).with_name("export_format.json")
        data = json.loads(source.read_text(encoding="utf-8"))

        def tables(section: dict) -> dict[str, TableFormat]:
            return {name: TableFormat(spec["file"], dict(spec["columns"])) for name, spec in section.items()}

        return cls(tables(data["files"]), tables(data.get("details", {})))


@dataclass(frozen=True)
class Comparison:
    id: int
    user_id: str
    session_id: int
    sequence_no: int
    result_key: str
    selected: str | None        # kural, ogrenen, yok, ikisi ya da boş
    acceptance: str | None      # temiz, degisiklikle, red ya da boş
    in_preference: bool
    in_acceptance: bool
    pick_mode: str
    created_at: datetime
    main_changes: int           # değişen ana parça (yer) sayısı; aynı yer iki kez değişse de 1
    main_swaps: int             # aksesuar dışındaki outfit_changes satırları (değiştirme sayısı)
    accessory_changes: int
    is_single_card: bool        # iki kombinin ana parça kümesi aynı (C# ComparisonRules.IsSingleCard)
    left_method: str | None     # soldaki kartın yöntemi (kural, ogrenen); sol/sağ kontrolü için


@dataclass(frozen=True)
class Participant:
    """Tezdeki katılımcı tablosu için; bilgi dışa aktarmada yoksa None."""
    id: str                     # katılımcı kodu (K1, K2…)
    age: int | None             # çalışmaya başlarken yaş (age_at_start)
    type: str | None            # C10 türü: gercek, ekip, persona
    is_deleted: bool | None     # hesabını silmiş mi
    wardrobe_size: int | None   # onaylanmış ve silinmemiş parça sayısı


@dataclass(frozen=True)
class Export:
    comparisons: tuple[Comparison, ...]  # katılımcı, zaman ve id sırasıyla
    team_user_ids: frozenset[str]
    persona_user_ids: frozenset[str]
    is_fake: bool
    participants: tuple[Participant, ...] = ()  # analize alınan hesaplar, kod sırasıyla


def _bool(value: str, where: str) -> bool:
    text = value.strip().lower()
    if text in ("true", "t", "1"):
        return True
    if text in ("false", "f", "0"):
        return False
    raise ValueError(f"{where}: boolean değil: {value!r}")


def _optional(value: str) -> str | None:
    return value if value.strip() else None


def _ids(value: str, where: str) -> frozenset[int]:
    """Dizi sütunu: PostgreSQL `{1,2}` ya da JSON `[1,2]`."""
    text = value.strip()
    if len(text) < 2 or (text[0], text[-1]) not in (("{", "}"), ("[", "]")):
        raise ValueError(f"{where}: dizi değil: {value!r}")
    return frozenset(int(part) for part in text[1:-1].split(",") if part.strip())


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))


class _Source:
    """Klasör ya da .zip içinden dosya okur."""

    def __init__(self, path: Path):
        self.path = path
        self.zip = zipfile.ZipFile(path) if path.is_file() else None
        if self.zip is not None:
            self.names = {Path(name).name: name for name in self.zip.namelist()}

    def exists(self, file: str) -> bool:
        return file in self.names if self.zip is not None else (self.path / file).exists()

    def text(self, file: str) -> str:
        if self.zip is not None:
            if file not in self.names:
                raise ValueError(f"Dışa aktarmada {file} yok")
            return self.zip.read(self.names[file]).decode("utf-8-sig")
        target = self.path / file
        if not target.exists():
            raise ValueError(f"Dışa aktarmada {file} yok")
        return target.read_text(encoding="utf-8-sig")


def _optional_rows(source: _Source, table: TableFormat) -> list[dict[str, str]] | None:
    """Ayrıntı tablosu: dosya ya da sütunlardan biri yoksa None (hata değil)."""
    if not source.exists(table.file):
        return None
    reader = csv.DictReader(io.StringIO(source.text(table.file)))
    if any(column not in (reader.fieldnames or ()) for column in table.columns.values()):
        return None
    return [{internal: row[column] for internal, column in table.columns.items()} for row in reader]


def _code_key(code: str) -> tuple:
    """K2 < K10: katılımcı kodlarının doğal sırası."""
    prefix = code.rstrip("0123456789")
    digits = code[len(prefix):]
    return (prefix, int(digits) if digits else -1, code)


def _participant_details(source: _Source, fmt: ExportFormat, kept: list[str]) -> tuple[Participant, ...]:
    people = _optional_rows(source, fmt.details["participants"]) if "participants" in fmt.details else None
    clothes = _optional_rows(source, fmt.details["clothes"]) if "clothes" in fmt.details else None
    by_id = {row["id"]: row for row in people or ()}
    sizes: dict[str, int] | None = None
    if clothes is not None:
        sizes = {}
        for row in clothes:
            if _optional(row["approved_at"]) is not None and _optional(row["deleted_at"]) is None:
                sizes[row["user_id"]] = sizes.get(row["user_id"], 0) + 1
    result = []
    for code in sorted(kept, key=_code_key):
        row = by_id.get(code)
        age = _optional(row["age"]) if row is not None else None
        result.append(Participant(
            id=code, age=int(age) if age is not None else None,
            type=_optional(row["type"]) if row is not None else None,
            is_deleted=(_bool(row["is_deleted"], "participants.is_deleted")
                        if row is not None and _optional(row["is_deleted"]) is not None else None),
            wardrobe_size=sizes.get(code, 0) if sizes is not None else None))
    return tuple(result)


def _rows(source: _Source, table: TableFormat) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(source.text(table.file)))
    missing = [column for column in table.columns.values() if column not in (reader.fieldnames or ())]
    if missing:
        raise ValueError(f"{table.file} içinde sütun yok: {', '.join(missing)}")
    return [{internal: row[column] for internal, column in table.columns.items()} for row in reader]


def load_export(path: str | Path, *, include_team: bool = True, include_persona: bool = False,
                only: str | None = None, export_format: ExportFormat | None = None) -> Export:
    """Dışa aktarmayı okur. Varsayılan ana analizdir: persona hesapları çıkarılır, ekip hesapları
    dahildir (6 Aralık kararı: kullanıcı çalışmasının katılımcıları ekip üyeleri).

    `only="team"` ya da `only="persona"` yalnız o hesapları tutar; varsayılan dışı `include_*` ile
    birlikte verilemez.
    """
    if only is not None and only not in ONLY_GROUPS:
        raise ValueError(f"only {', '.join(ONLY_GROUPS)} olmalı: {only!r}")
    if only is not None and (not include_team or include_persona):
        raise ValueError("only, include_team=False ya da include_persona=True ile birlikte kullanılamaz")
    fmt = export_format if export_format is not None else ExportFormat.load()
    source = _Source(Path(path))
    tables = {name: _rows(source, table) for name, table in fmt.files.items()}

    lookup = {name: {int(row["id"]): row for row in tables[name]}
              for name in ("methods", "categories", "learned_pick_modes", "result_statuses")}
    team = frozenset(row["id"] for row in tables["participants"]
                     if _bool(row["is_team"], "participants.is_team"))
    persona = frozenset(row["id"] for row in tables["participants"]
                        if _bool(row["is_persona"], "participants.is_persona"))
    if only is None:
        excluded = (frozenset() if include_team else team) | (frozenset() if include_persona else persona)
        skipped = lambda user_id: user_id in excluded  # noqa: E731
    else:
        kept = team if only == "team" else persona
        skipped = lambda user_id: user_id not in kept  # noqa: E731
    known = frozenset(row["id"] for row in tables["participants"])
    session_user = {int(row["id"]): row["user_id"] for row in tables["comparison_sessions"]}
    # Listede olmayan katılımcı sessizce "gerçek" sayılırsa ekip ya da persona hesabı ana analize sızar.
    unknown = sorted(set(session_user.values()) - known)
    if unknown:
        raise ValueError(f"comparison_sessions içindeki katılımcı participants içinde yok: {', '.join(unknown)}")

    # Kombinde her ana yerde (ust, alt, tek_parca, dis, ayakkabi) bir parça vardır; aynı yerin
    # art arda değişmesi (26 → 27 → 28) tek parça değişikliğidir.
    main_slots: dict[int, set[str]] = {}
    main_swaps: dict[int, int] = {}
    accessory_changes: dict[int, int] = {}
    for row in tables["outfit_changes"]:
        comparison_id = int(row["comparison_id"])
        category = lookup["categories"][int(row["category_id"])]["value"]
        if category == "aksesuar":
            accessory_changes[comparison_id] = accessory_changes.get(comparison_id, 0) + 1
        else:
            main_slots.setdefault(comparison_id, set()).add(category)
            main_swaps[comparison_id] = main_swaps.get(comparison_id, 0) + 1

    comparisons = []
    for row in tables["comparisons"]:
        session_id = int(row["session_id"])
        if session_id not in session_user:
            raise ValueError(f"comparisons {row['id']}: oturum comparison_sessions içinde yok: {session_id}")
        user_id = session_user[session_id]
        if skipped(user_id):
            continue
        status = lookup["result_statuses"][int(row["result_id"])]
        selected = _optional(status["selected"])
        comparison_id = int(row["id"])
        left = _optional(row["left_method_id"])
        comparisons.append(Comparison(
            id=comparison_id, user_id=user_id, session_id=session_id, sequence_no=int(row["sequence_no"]),
            result_key=status["result_key"], selected=selected, acceptance=_optional(status["acceptance"]),
            in_preference=_bool(status["in_preference_analysis"], "result_statuses.in_preference_analysis"),
            # T-45: HICBIRI ve tek kart, liste tablosu ne derse desin kabul oranına girmez.
            in_acceptance=(_bool(status["in_acceptance_analysis"], "result_statuses.in_acceptance_analysis")
                           and selected in ACCEPTED_METHODS),
            pick_mode=lookup["learned_pick_modes"][int(row["learned_pick_mode_id"])]["value"],
            created_at=_timestamp(row["created_at"]),
            main_changes=len(main_slots.get(comparison_id, ())),
            main_swaps=main_swaps.get(comparison_id, 0),
            accessory_changes=accessory_changes.get(comparison_id, 0),
            is_single_card=(_ids(row["rule_outfit"], "comparisons.rule_outfit")
                            == _ids(row["learned_outfit"], "comparisons.learned_outfit")),
            left_method=lookup["methods"][int(left)]["value"] if left is not None else None,
        ))
    comparisons.sort(key=lambda c: (c.user_id, c.created_at, c.id))
    kept = [code for code in known if not skipped(code)]
    return Export(tuple(comparisons), team, persona, source.exists(FAKE_MARKER),
                  _participant_details(source, fmt, kept))
