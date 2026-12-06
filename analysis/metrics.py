"""E9: tercih oranı, kabul oranı, değişiklik sayısı, kaçıncı çiftte kabul ve öğrenme eğrisi.

Girdi `export.load_export`'un karşılaştırmalarıdır (katılımcı ve zaman sırasıyla). Hangi
sonucun hangi orana girdiği kayıttaki bayraklardan gelir:
- Tercih: `_SECILDI`, `_TEMIZ`, `_DEGISIKLIKLE`, `_RED` ve HICBIRI ("ikisi de seçilmedi").
- Kabul: yalnız kural ya da öğrenen kartı seçilip son kararı verilenler; HICBIRI girmez (T-45).
- AYNI_, TEPKISIZ ve BEKLIYOR hiçbir ölçüte girmez.

Tek kart oranı bir ölçüt değil, izleme sayısıdır: kaç kartta iki yöntem aynı kombini seçti.
"""

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterable, Sequence

from .export import ACCEPTED_METHODS, Comparison

PREFERENCE_KEYS = ("kural", "ogrenen", "yok")
ACCEPTANCE_KEYS = ("temiz", "degisiklikle", "red")


@dataclass(frozen=True)
class PreferenceResult:
    counts: dict[str, int]      # kural, ogrenen, yok (ikisi de seçilmedi)
    total: int

    @property
    def rates(self) -> dict[str, float]:
        return {key: (n / self.total if self.total else 0.0) for key, n in self.counts.items()}

    @property
    def learned_share_of_chosen(self) -> float | None:
        """Bir kart seçildiğinde öğrenenin payı (HICBIRI paydada yok)."""
        chosen = self.counts["kural"] + self.counts["ogrenen"]
        return self.counts["ogrenen"] / chosen if chosen else None


@dataclass(frozen=True)
class AcceptanceResult:
    counts: dict[str, int]      # temiz, degisiklikle, red
    total: int

    @property
    def rates(self) -> dict[str, float]:
        return {key: (n / self.total if self.total else 0.0) for key, n in self.counts.items()}

    @property
    def accepted_rate(self) -> float | None:
        """Temiz ya da değişiklikle kabul oranı."""
        return (self.counts["temiz"] + self.counts["degisiklikle"]) / self.total if self.total else None


@dataclass(frozen=True)
class ChangeResult:
    accepted_count: int
    mean: float | None            # değişen ana parça sayısı ortalaması (ölçütün kendisi)
    mean_swaps: float | None      # ana parça değiştirme sayısı ortalaması (aynı parça iki kez = 2)
    distribution: dict[int, int]  # değişen ana parça sayısı → kabul edilen karşılaştırma sayısı


@dataclass(frozen=True)
class SingleCardResult:
    count: int                  # tek kart (iki kombin aynı)
    total: int                  # bütün kartlar; BEKLIYOR ve TEPKISIZ dahil

    @property
    def rate(self) -> float | None:
        return self.count / self.total if self.total else None


@dataclass(frozen=True)
class PairResult:
    distribution: dict[int, int]  # kabulün geldiği çift sırası → oturum sayısı
    mean: float | None
    sessions_without_acceptance: int


@dataclass(frozen=True)
class CurvePoint:
    decision: int          # katılımcının kaçıncı tercih kararı
    participants: int      # bu sıraya ulaşan katılımcı sayısı
    learned_rate: float    # son `window` kararda öğrenen payı, katılımcılar ortalaması
    rule_rate: float
    neither_rate: float


@dataclass(frozen=True)
class ParticipantResult:
    user_id: str                        # C10'da katılımcı kodu (K1, K2…)
    decisions: int                      # tercih kararı sayısı (HICBIRI dahil)
    preference: PreferenceResult
    curve: tuple[CurvePoint, ...]       # yalnız bu katılımcının kayan pencere eğrisi
    crossover: int | None               # kendi eğrisinde öğrenenin sonuna kadar önde kaldığı ilk karar

    @property
    def final_learned_rate(self) -> float | None:
        """Son penceredeki öğrenen payı."""
        return self.curve[-1].learned_rate if self.curve else None


@dataclass(frozen=True)
class Bucket:
    start: int
    end: int
    result: PreferenceResult


def model_only(comparisons: Iterable[Comparison]) -> tuple[Comparison, ...]:
    """Öğrenen kartın modelle seçildiği karşılaştırmalar (keşif ve soğuk başlangıç dışarıda)."""
    return tuple(c for c in comparisons if c.pick_mode == "model")


def preference(comparisons: Iterable[Comparison]) -> PreferenceResult:
    counts = dict.fromkeys(PREFERENCE_KEYS, 0)
    for c in comparisons:
        if c.in_preference and c.selected in counts:
            counts[c.selected] += 1
    return PreferenceResult(counts, sum(counts.values()))


def acceptance(comparisons: Iterable[Comparison]) -> dict[str, AcceptanceResult]:
    counts = {method: dict.fromkeys(ACCEPTANCE_KEYS, 0) for method in ACCEPTED_METHODS}
    for c in comparisons:
        if c.in_acceptance and c.selected in counts and c.acceptance in ACCEPTANCE_KEYS:
            counts[c.selected][c.acceptance] += 1
    return {method: AcceptanceResult(n, sum(n.values())) for method, n in counts.items()}


def _is_accepted(c: Comparison) -> bool:
    return c.in_acceptance and c.selected in ACCEPTED_METHODS and c.acceptance in ("temiz", "degisiklikle")


def single_card_rate(comparisons: Iterable[Comparison]) -> SingleCardResult:
    """Bütün kartlarda tek kart payı; sonuç koduna değil iki kombine bakar (TEPKISIZ tek kart da sayılır)."""
    flags = [c.is_single_card for c in comparisons]
    return SingleCardResult(sum(flags), len(flags))


def change_counts(comparisons: Iterable[Comparison]) -> dict[str, ChangeResult]:
    """Kabulden önce değişen ana parça sayısı, yönteme göre (aksesuar ve red sayılmaz)."""
    parts: dict[str, list[int]] = {method: [] for method in ACCEPTED_METHODS}
    swaps: dict[str, list[int]] = {method: [] for method in ACCEPTED_METHODS}
    for c in comparisons:
        if _is_accepted(c):
            parts[c.selected].append(c.main_changes)
            swaps[c.selected].append(c.main_swaps)
    return {method: ChangeResult(len(parts[method]), statistics.fmean(parts[method]) if parts[method] else None,
                                 statistics.fmean(swaps[method]) if swaps[method] else None,
                                 dict(sorted(Counter(parts[method]).items())))
            for method in ACCEPTED_METHODS}


def pair_of_acceptance(comparisons: Iterable[Comparison]) -> PairResult:
    """Oturumda ilk kabulün kaçıncı çiftte geldiği (önceki çiftler İkisi de olmaz).

    Yalnız tercih analizine giren karşılaştırması olan oturumlar sayılır; tek kartla (AYNI_)
    biten oturum analize girmez.
    """
    sessions: dict[int, list[Comparison]] = defaultdict(list)
    for c in comparisons:
        sessions[c.session_id].append(c)
    firsts, without = [], 0
    for rows in sessions.values():
        rows.sort(key=lambda c: c.sequence_no)
        accepted = next((c for c in rows if _is_accepted(c)), None)
        if accepted is not None:
            firsts.append(accepted.sequence_no)
        elif any(c.in_preference for c in rows):
            without += 1
    return PairResult(dict(sorted(Counter(firsts).items())), statistics.fmean(firsts) if firsts else None, without)


def _preference_sequences(comparisons: Iterable[Comparison]) -> dict[str, list[Comparison]]:
    by_user: dict[str, list[Comparison]] = defaultdict(list)
    for c in comparisons:
        if c.in_preference and c.selected in PREFERENCE_KEYS:
            by_user[c.user_id].append(c)
    for rows in by_user.values():
        rows.sort(key=lambda c: (c.created_at, c.id))
    return by_user


def learning_curve(comparisons: Iterable[Comparison], window: int) -> tuple[CurvePoint, ...]:
    """Her katılımcının kendi tercih sırasında son `window` karardaki paylar; sonra ortalama.

    E10'un sentetik eğrisiyle aynı tanım. Bir sıraya ulaşmayan katılımcı o noktada yoktur.
    """
    if type(window) is not int or window < 1:
        raise ValueError("window pozitif tam sayı olmalı")
    sequences = list(_preference_sequences(comparisons).values())
    longest = max((len(s) for s in sequences), default=0)
    points = []
    for i in range(longest):
        shares = {key: [] for key in PREFERENCE_KEYS}
        for seq in sequences:
            if i >= len(seq):
                continue
            span = seq[max(0, i + 1 - window): i + 1]
            for key in PREFERENCE_KEYS:
                shares[key].append(sum(c.selected == key for c in span) / len(span))
        points.append(CurvePoint(i + 1, len(shares["kural"]), statistics.fmean(shares["ogrenen"]),
                                 statistics.fmean(shares["kural"]), statistics.fmean(shares["yok"])))
    return tuple(points)


def crossover_point(curve: Sequence[CurvePoint]) -> int | None:
    """Öğrenen kartın sonuna kadar kural kartından sık seçildiği ilk sıra (E10 ile aynı)."""
    for k, point in enumerate(curve):
        if all(p.learned_rate > p.rule_rate for p in curve[k:]):
            return point.decision
    return None


def _participant_key(code: str) -> tuple:
    """Katılımcı kodları (K1, K2, K10) sayıyla sıralanır; başka biçimdeki kimlikler metin olarak."""
    match = re.fullmatch(r"([A-Za-z]*)(\d+)", code)
    return (0, match[1], int(match[2])) if match else (1, code, 0)


def participants(comparisons: Iterable[Comparison], window: int) -> tuple[ParticipantResult, ...]:
    """Katılımcı başına tercih, kendi öğrenme eğrisi ve kesişme noktası (M8: persona başına).

    Ortalama eğriyle aynı tanım: tercih kararları zaman sırasıyla, son `window` karar. Tercih
    kararı olmayan katılımcı (yalnız AYNI_, TEPKISIZ, BEKLIYOR) listede yer almaz.
    """
    results = []
    for user_id, seq in _preference_sequences(comparisons).items():
        curve = learning_curve(seq, window)
        results.append(ParticipantResult(user_id, len(seq), preference(seq), curve, crossover_point(curve)))
    return tuple(sorted(results, key=lambda r: _participant_key(r.user_id)))


def preference_by_bucket(comparisons: Iterable[Comparison], size: int) -> tuple[Bucket, ...]:
    """Katılımcının kaçıncı tercih kararı olduğuna göre dilimler (1–10, 11–20, ...)."""
    if type(size) is not int or size < 1:
        raise ValueError("size pozitif tam sayı olmalı")
    grouped: dict[int, list[Comparison]] = defaultdict(list)
    for seq in _preference_sequences(comparisons).values():
        for i, c in enumerate(seq):
            grouped[i // size].append(c)
    return tuple(Bucket(b * size + 1, (b + 1) * size, preference(grouped[b])) for b in sorted(grouped))


def preference_by_week(comparisons: Iterable[Comparison]) -> dict[str, PreferenceResult]:
    """ISO haftasına göre tercih (ör. "2026-W50")."""
    grouped: dict[str, list[Comparison]] = defaultdict(list)
    for c in comparisons:
        year, week, _ = c.created_at.isocalendar()
        grouped[f"{year}-W{week:02d}"].append(c)
    return {week: preference(rows) for week, rows in sorted(grouped.items())}
