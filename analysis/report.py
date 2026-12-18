"""E9: dışa aktarmadan bütün ölçütleri hesaplar; özet CSV ve öğrenme eğrisi grafiği yazar.

"Tüm kartlar" ve "yalnızca model" (öğrenen kartın modelle seçildiği karşılaştırmalar) ayrı
raporlanır. Varsayılan ana analizdir: persona hesapları çıkarılır, ekip hesapları dahildir
(katılımcılar ekip üyeleri). `--exclude-team` yalnız gerçek hesapları bırakır; `--only persona`
yalnız persona hesaplarını raporlar (M8). Her bölümde katılımcı başına tercih ve kesişme de vardır.

Pilot protokolünün birincil ölçütü "yalnızca model" bölümünde öğrenenin seçilenler içindeki payıdır:
güven aralığı ve %50'ye karşı binom testi toplu ve kişi kişi, ayrıca kişi düzeyinde işaret testi.
Toplu test aynı kişinin kararlarının birbirine benzediğini hesaba katmaz; tanımlayıcı sunulur.
Sol/sağ kontrolü: yöntemden bağımsız soldaki kartın seçilme payı.

    python -m analysis.report --input <klasör ya da .zip> --output-dir data/analysis
    python -m analysis.report --input <...> --only persona
"""

import argparse
import csv
import json
from dataclasses import dataclass, fields
from pathlib import Path

from . import metrics
from .export import ONLY_GROUPS, Export, load_export

SECTIONS = {"tum_kartlar": "Tüm kartlar", "yalnizca_model": "Yalnızca model"}
_LEARNED_SETTINGS = Path(__file__).resolve().parent.parent / "recommendation" / "learned_settings.json"


def cold_start_limit() -> int:
    """Öğrenme eğrisindeki işaret çizgisi: öğrenen yöntemin soğuk başlangıç sınırı (ayar dosyasından)."""
    return int(json.loads(_LEARNED_SETTINGS.read_text(encoding="utf-8"))["cold_start_limit"])


@dataclass(frozen=True)
class AnalysisSettings:
    window: int
    bucket_size: int
    confidence_level: float  # güven aralığı düzeyi (pilot protokolü: %95)
    null_share: float        # binom testinin karşılaştırdığı pay (pilot protokolü: %50)

    def __post_init__(self) -> None:
        for name in ("window", "bucket_size"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} pozitif tam sayı olmalı")
        for name in ("confidence_level", "null_share"):
            value = getattr(self, name)
            if type(value) not in (int, float) or not 0 < value < 1:
                raise ValueError(f"{name} 0 ile 1 arasında olmalı")

    @property
    def test_kwargs(self) -> dict[str, float]:
        return {"null_share": float(self.null_share), "confidence": float(self.confidence_level)}

    @classmethod
    def load(cls, path: str | Path | None = None) -> "AnalysisSettings":
        source = Path(path) if path is not None else Path(__file__).with_name("analysis_settings.json")
        data = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) != {f.name for f in fields(cls)}:
            raise ValueError("Analiz ayarlarında eksik veya bilinmeyen alan var")
        return cls(**data)


def _section(comparisons, settings: AnalysisSettings) -> dict:
    curve = metrics.learning_curve(comparisons, settings.window)
    people = metrics.participants(comparisons, settings.window, **settings.test_kwargs)
    return {
        "tercih": metrics.preference(comparisons),
        "kabul": metrics.acceptance(comparisons),
        "degisiklik": metrics.change_counts(comparisons),
        "kacinci_cift": metrics.pair_of_acceptance(comparisons),
        "ogrenme_egrisi": curve,
        "kesisme": metrics.crossover_point(curve),
        "dilimler": metrics.preference_by_bucket(comparisons, settings.bucket_size),
        "haftalar": metrics.preference_by_week(comparisons),
        "tek_kart": metrics.single_card_rate(comparisons),
        "katilimcilar": people,
        "ogrenen_testi": metrics.learned_share_test(comparisons, **settings.test_kwargs),
        "isaret_testi": metrics.participant_sign_test(people, **settings.test_kwargs),
        "sol_kart": metrics.left_card_share(comparisons, confidence=settings.confidence_level),
    }


def build_report(export: Export, settings: AnalysisSettings) -> dict[str, dict]:
    return {"tum_kartlar": _section(export.comparisons, settings),
            "yalnizca_model": _section(metrics.model_only(export.comparisons), settings)}


def _fmt(value) -> str:
    if value is None:
        return ""
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def _fmt_p(value) -> str:
    """p değeri: küçük değerler 0.0000'a yuvarlanmasın diye 4 anlamlı basamak."""
    return "" if value is None else f"{value:.4g}"


def _test_rows(key: str, prefix: str, test: metrics.BinomialResult, success: str) -> list[tuple[str, str, str]]:
    return [(key, f"{prefix}_n", _fmt(test.trials)), (key, f"{prefix}_{success}", _fmt(test.successes)),
            (key, f"{prefix}_pay", _fmt(test.share)), (key, f"{prefix}_ga_alt", _fmt(test.ci_low)),
            (key, f"{prefix}_ga_ust", _fmt(test.ci_high)), (key, f"{prefix}_p", _fmt_p(test.p_value)),
            (key, f"{prefix}_h0_pay", _fmt(test.null_share)), (key, f"{prefix}_guven", _fmt(test.confidence))]


def summary_rows(report: dict[str, dict]) -> list[tuple[str, str, str]]:
    rows = []
    for key, section in report.items():
        p = section["tercih"]
        rows += [(key, "tercih_toplam", _fmt(p.total))]
        rows += [(key, f"tercih_{k}", _fmt(v)) for k, v in p.rates.items()]
        rows += [(key, "tercih_ogrenen_secilenler_icinde", _fmt(p.learned_share_of_chosen))]
        rows += _test_rows(key, "ogrenen_testi", section["ogrenen_testi"], "ogrenen")
        rows += _test_rows(key, "isaret_testi", section["isaret_testi"], "ustte")
        rows += _test_rows(key, "sol_kart", section["sol_kart"], "sol")
        for method, a in section["kabul"].items():
            rows += [(key, f"kabul_{method}_toplam", _fmt(a.total)),
                     (key, f"kabul_{method}_kabul_orani", _fmt(a.accepted_rate))]
            rows += [(key, f"kabul_{method}_{k}", _fmt(v)) for k, v in a.rates.items()]
        for method, ch in section["degisiklik"].items():
            rows += [(key, f"degisiklik_{method}_ortalama", _fmt(ch.mean)),
                     (key, f"degisiklik_{method}_degistirme_ortalama", _fmt(ch.mean_swaps))]
        pair = section["kacinci_cift"]
        rows += [(key, "kacinci_cift_ortalama", _fmt(pair.mean)),
                 (key, "kacinci_cift_kabulsuz_oturum", _fmt(pair.sessions_without_acceptance)),
                 (key, "kesisme_karari", _fmt(section["kesisme"]))]
        single = section["tek_kart"]
        rows += [(key, "tek_kart_toplam_kart", _fmt(single.total)),
                 (key, "tek_kart_sayisi", _fmt(single.count)),
                 (key, "tek_kart_orani", _fmt(single.rate))]
        for week, w in section["haftalar"].items():
            rows += [(key, f"hafta_{week}_ogrenen", _fmt(w.rates["ogrenen"]))]
        for person in section["katilimcilar"]:
            prefix = f"katilimci_{person.user_id}"
            rows += [(key, f"{prefix}_karar", _fmt(person.decisions)),
                     (key, f"{prefix}_ogrenen", _fmt(person.preference.rates["ogrenen"])),
                     (key, f"{prefix}_kural", _fmt(person.preference.rates["kural"])),
                     (key, f"{prefix}_son_pencere_ogrenen", _fmt(person.final_learned_rate)),
                     (key, f"{prefix}_kesisme", _fmt(person.crossover))]
            rows += _test_rows(key, f"{prefix}_ogrenen_testi", person.learned_test, "ogrenen")
    return rows


def write_summary(report: dict[str, dict], path: Path, *, is_fake: bool) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        if is_fake:
            writer.writerow(("# SAHTE VERİ: gerçek kullanıcı verisi değildir",))
        writer.writerow(("bolum", "olcut", "deger"))
        writer.writerows(summary_rows(report))


# E10 grafiğiyle aynı renkler (dataviz varsayılan paleti 1. ve 2. yuva) ve mürekkepler.
_LEARNED_COLOR, _RULE_COLOR = "#2a78d6", "#eb6834"
_INK, _INK_SECONDARY, _MUTED = "#0b0b0b", "#52514e", "#898781"
_GRID, _AXIS, _SURFACE = "#e1e0d9", "#c3c2b7", "#fcfcfb"


def _population(include_team: bool, include_persona: bool, only: str | None = None) -> str:
    if only is not None:
        return {"team": "yalnız ekip hesapları", "persona": "yalnız persona hesapları"}[only]
    excluded = [name for name, included in (("ekip", include_team), ("persona", include_persona)) if not included]
    return " ve ".join(excluded) + " hesapları hariç" if excluded else "ekip ve persona hesapları dahil"


def plot_learning_curve(report: dict[str, dict], path: Path, *, window: int, is_fake: bool,
                        population: str = _population(True, False)) -> None:
    """Tek grafik: tüm kartlarda öğrenen ve kural kartının kayan penceredeki seçilme payı."""
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    from matplotlib.ticker import PercentFormatter

    curve = report["tum_kartlar"]["ogrenme_egrisi"]
    crossover = report["tum_kartlar"]["kesisme"]
    fig = Figure(figsize=(9, 5.2), facecolor=_SURFACE)
    ax = fig.add_axes((0.08, 0.17, 0.78, 0.66), facecolor=_SURFACE)
    if curve:
        x = [p.decision for p in curve]
        learned = [100 * p.learned_rate for p in curve]
        rule = [100 * p.rule_rate for p in curve]
        ax.plot(x, learned, color=_LEARNED_COLOR, linewidth=2, label="Öğrenen kart seçildi")
        ax.plot(x, rule, color=_RULE_COLOR, linewidth=2, linestyle=(0, (5, 2)), label="Kural kartı seçildi")
        for values, color, text in ((learned, _LEARNED_COLOR, "Öğrenen"), (rule, _RULE_COLOR, "Kural")):
            ax.plot(x[-1], values[-1], "o", color=color, markersize=6, markeredgecolor=_SURFACE,
                    markeredgewidth=2)
            ax.annotate(f"{text} %{values[-1]:.0f}", (x[-1], values[-1]), xytext=(8, 0),
                        textcoords="offset points", va="center", fontsize=10, color=_INK)
        cold = cold_start_limit()
        if x[0] <= cold <= x[-1]:
            ax.axvline(cold, color=_AXIS, linewidth=1.2, linestyle=":")
            # Çizim alanının üstünde: veriye ve kesişme yazısına hiç değmez.
            ax.annotate(f"{cold}. karar: soğuk başlangıç sınırı", (cold, 100), xytext=(0, 5),
                        textcoords="offset points", ha="center", va="bottom", fontsize=8.5, color=_MUTED,
                        annotation_clip=False)
        if crossover is not None:
            ax.axvline(crossover, color=_INK_SECONDARY, linewidth=1, linestyle="--")
            # Kesişme sağ yarıdaysa yazı çizginin soluna konur; yoksa grafiğin dışına taşar.
            right_half = crossover > (x[0] + x[-1]) / 2
            ax.annotate(f"kesişme: {crossover}. karar\nsonrasında öğrenen hep önde", (crossover, 97),
                        xytext=(-6 if right_half else 6, 0), textcoords="offset points",
                        ha="right" if right_half else "left", va="top", fontsize=9, color=_INK_SECONDARY)
        ax.set_xlim(1, max(x[-1], 2))
        ax.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=_INK_SECONDARY)
    ax.set_ylim(0, 100)
    ax.yaxis.set_major_formatter(PercentFormatter(decimals=0))
    ax.set_xlabel("Katılımcının kaçıncı tercih kararı", color=_INK_SECONDARY)
    ax.set_ylabel(f"Son {window} kararda seçilme payı", color=_INK_SECONDARY)
    ax.grid(axis="y", color=_GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(_AXIS)
    ax.tick_params(colors=_MUTED, length=0)
    people = curve[0].participants if curve else 0
    fig.text(0.08, 0.93, "Öğrenen kart kaç karardan sonra daha sık seçiliyor?",
             fontsize=14, fontweight="bold", color=_INK)
    fig.text(0.08, 0.88, ("SAHTE VERİ · " if is_fake else "") + f"{people} katılımcı ortalaması, {population}",
             fontsize=10, color=_INK_SECONDARY)
    fig.text(0.08, 0.015, ("Sahte dışa aktarmadır; gerçek kullanıcı verisi değildir. " if is_fake else "")
             + "Kalan pay: ikisi de seçilmedi. Sağa doğru katılımcı sayısı azalabilir. Soğuk başlangıç son kararı "
             "verilmiş kararları sayar;\nbekleyen kararlar da bu sıraya girdiği ve tek sınıflı geçmişte model kurulmadığı "
             "için model çizgiden biraz sonra devreye girebilir.",
             fontsize=8.5, color=_MUTED, va="bottom", linespacing=1.4)
    fig.savefig(path, dpi=150, facecolor=_SURFACE)


def plot_participant_curves(report: dict[str, dict], path: Path, *, window: int, is_fake: bool,
                            population: str) -> None:
    """Katılımcı başına küçük panel: tüm kartlarda öğrenen ve kural kartının kayan penceredeki payı."""
    import math

    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.ticker import PercentFormatter

    people = report["tum_kartlar"]["katilimcilar"]
    cols = max(1, min(3, len(people)))
    rows = max(1, math.ceil(len(people) / cols))
    # Tek ya da iki panelde de başlık, açıklama ve eksen yazıları sığsın diye en az 9 inç genişlik.
    width, height = max(9.0, 3.4 * cols + 0.6), 2.5 * rows + 1.5
    fig = Figure(figsize=(width, height), facecolor=_SURFACE)
    left, top, bottom = 0.65 / width, 1 - 1.15 / height, 0.75 / height
    axes = fig.subplots(rows, cols, squeeze=False, sharey=True,
                        gridspec_kw={"left": left, "right": 1 - 0.25 / width, "top": top, "bottom": bottom,
                                     "hspace": 0.55, "wspace": 0.12})
    longest = max((p.decisions for p in people), default=2)
    for index, ax in enumerate(axes.flat):
        ax.set_facecolor(_SURFACE)
        if index >= len(people):
            ax.set_visible(False)
            continue
        person = people[index]
        x = [p.decision for p in person.curve]
        ax.plot(x, [100 * p.learned_rate for p in person.curve], color=_LEARNED_COLOR, linewidth=2)
        ax.plot(x, [100 * p.rule_rate for p in person.curve], color=_RULE_COLOR, linewidth=2,
                linestyle=(0, (5, 2)))
        if person.crossover is not None:
            ax.axvline(person.crossover, color=_INK_SECONDARY, linewidth=1, linestyle="--")
        crossing = f"kesişme {person.crossover}" if person.crossover is not None else "kesişme yok"
        label = person.user_id if len(person.user_id) <= 8 else person.user_id[:8] + "…"  # K-kodu kısa; UUID kısaltılır
        ax.set_title(f"{label} · {person.decisions} karar · {crossing}", fontsize=9, color=_INK,
                     loc="left")
        ax.set_xlim(1, max(longest, 2))
        ax.set_ylim(0, 100)
        ax.yaxis.set_major_formatter(PercentFormatter(decimals=0))
        ax.grid(axis="y", color=_GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(_AXIS)
        ax.tick_params(colors=_MUTED, length=0, labelsize=8)
    fig.text(left, 1 - 0.35 / height, "Katılımcı başına öğrenme eğrisi", fontsize=13,
             fontweight="bold", color=_INK)
    fig.text(left, 1 - 0.62 / height,
             ("SAHTE VERİ · " if is_fake else "") + f"{len(people)} katılımcı, {population}; "
             f"son {window} kararda seçilme payı, x: kaçıncı tercih kararı", fontsize=9, color=_INK_SECONDARY)
    fig.legend(handles=[Line2D([], [], color=_LEARNED_COLOR, linewidth=2, label="Öğrenen kart"),
                        Line2D([], [], color=_RULE_COLOR, linewidth=2, linestyle=(0, (5, 2)), label="Kural kartı")],
               loc="upper right", bbox_to_anchor=(1 - 0.25 / width, 1 - 0.2 / height), ncol=2, frameon=False,
               fontsize=9, labelcolor=_INK_SECONDARY)
    fig.text(left, 0.12 / height,
             ("Sahte dışa aktarmadır; gerçek kullanıcı verisi değildir.\n" if is_fake else "")
             + "Kesişme: öğrenen kartın sonuna kadar kural kartından sık seçildiği ilk karar. Kalan pay: ikisi de seçilmedi.",
             fontsize=8, color=_MUTED, linespacing=1.5)
    fig.savefig(path, dpi=150, facecolor=_SURFACE)


def _pct(part: int, whole: int) -> str:
    """Tez biçimi: %61,9 (26/42); payda yoksa uzun çizgi."""
    if not whole:
        return "—"
    return f"%{100 * part / whole:.1f}".replace(".", ",") + f" ({part}/{whole})"


def _num(value: float | None, digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}".replace(".", ",")


def _p_text(value: float) -> str:
    """Tez biçimi: p < 0,001 ya da p = 0,034."""
    return "p < 0,001" if value < 0.001 else f"p = {value:.3f}".replace(".", ",")


def _test_text(test: metrics.BinomialResult) -> str:
    if not test.trials:
        return "—"
    ci = f"%{100 * test.ci_low:.1f}–%{100 * test.ci_high:.1f}".replace(".", ",")
    return f"{_pct(test.successes, test.trials)}, %{100 * test.confidence:g} GA {ci}, {_p_text(test.p_value)}"


_METHOD_NAMES = {"kural": "Kural kartı", "ogrenen": "Öğrenen kart"}


def participant_rows(export: Export) -> list[tuple[str, str, str, str, str, str]]:
    """Katılımcı tablosu: kod, yaş, dolaptaki parça, karşılaştırma, tercih kararı, modelin seçtiği kart.

    Yalnız en az bir karşılaştırması olan hesaplar; "karşılaştırma" gösterilen bütün kart çiftleridir
    (tek kart, BEKLIYOR ve TEPKISIZ dahil), "tercih kararı" tercih oranına girenlerdir.
    """
    by_user: dict[str, list] = {}
    for c in export.comparisons:
        by_user.setdefault(c.user_id, []).append(c)
    rows = []
    for person in export.participants:
        own = by_user.get(person.id, [])
        if not own:
            continue
        decisions = [c for c in own if c.in_preference]
        rows.append((person.id, "—" if person.age is None else str(person.age),
                     "—" if person.wardrobe_size is None else str(person.wardrobe_size), str(len(own)),
                     str(len(decisions)), str(sum(c.pick_mode == "model" for c in decisions))))
    return rows


def write_tables(report: dict[str, dict], export: Export, path: Path, *, population: str,
                 source_name: str) -> None:
    """Tezin 6.9 bölümüne aynen girecek tablolar (Markdown). Her oranın yanında sayısı vardır."""
    lines = []
    if export.is_fake:
        lines += ["> **SAHTE VERİ.** Bu tablolar gerçek kullanıcı verisi değildir; tezde kullanılmaz.", ""]
    lines += [f"# E9 tabloları · {source_name}", "",
              f"Kapsam: {population}. Toplam {len(export.comparisons)} karşılaştırma (gösterilen kart çifti).", ""]
    people = participant_rows(export)
    silent = len(export.participants) - len(people)
    lines += ["## Katılımcılar", "",
              "| Katılımcı | Yaş | Dolaptaki parça | Karşılaştırma | Tercih kararı | Modelin seçtiği kart |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    lines += [f"| {' | '.join(row)} |" for row in people]
    lines += ["", "Dolaptaki parça: dışa aktarma anında onaylanmış ve silinmemiş parçalar. Karşılaştırma: gösterilen "
              "bütün kart çiftleri (tek kart, bekleyen ve tepkisiz dahil). Tercih kararı: tercih oranına girenler. "
              "Modelin seçtiği kart: öğrenen kartın soğuk başlangıç ya da keşif olmadan modelle seçildiği "
              "tercih kararları."
              + (f" Bu kapsamda karşılaştırması olmayan {silent} hesap tabloya alınmadı." if silent else ""), ""]
    for key, label in (("tum_kartlar", "Bütün veri"), ("yalnizca_model", "Yalnızca modelin seçtiği kartlar")):
        s = report[key]
        p = s["tercih"]
        lines += [f"## Tercih oranı · {label}", "", "| Seçilen | Oran |", "| --- | ---: |",
                  f"| Kural kartı | {_pct(p.counts['kural'], p.total)} |",
                  f"| Öğrenen kart | {_pct(p.counts['ogrenen'], p.total)} |",
                  f"| İkisi de olmaz | {_pct(p.counts['yok'], p.total)} |", "",
                  f"Kart seçilen kararlarda öğrenen kartın payı: {_test_text(s['ogrenen_testi'])} "
                  f"(%{100 * s['ogrenen_testi'].null_share:g}'ye karşı iki yönlü kesin binom testi; aynı kişinin "
                  "kararları bağımsız olmadığı için tanımlayıcıdır).", "",
                  "| Katılımcı | Tercih kararı | Kural kartı | Öğrenen kart | İkisi de olmaz | Kart seçilenlerde öğrenen |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for person in s["katilimcilar"]:
            c, n = person.preference.counts, person.preference.total
            lines.append(f"| {person.user_id} | {n} | {_pct(c['kural'], n)} | {_pct(c['ogrenen'], n)} | "
                         f"{_pct(c['yok'], n)} | {_test_text(person.learned_test)} |")
        sign = s["isaret_testi"]
        if sign.trials:
            threshold = s["ogrenen_testi"].null_share
            lines += ["", f"Öğrenen kartın payı %{100 * threshold:g}'nin üstünde olan katılımcı: {sign.successes}/{sign.trials} "
                      f"(işaret testi, {_p_text(sign.p_value)})."]
        lines += ["", f"| Karar aralığı | Tercih kararı | Kural kartı | Öğrenen kart | İkisi de olmaz |",
                  "| --- | ---: | ---: | ---: | ---: |"]
        for bucket in s["dilimler"]:
            c, n = bucket.result.counts, bucket.result.total
            lines.append(f"| {bucket.start}–{bucket.end} | {n} | {_pct(c['kural'], n)} | {_pct(c['ogrenen'], n)} | "
                         f"{_pct(c['yok'], n)} |")
        lines += ["", "Karar aralığı: katılımcının kaçıncı tercih kararı olduğu (her katılımcı kendi sırasıyla).", ""]
        lines += [f"## Yönteme göre sonuçlar · {label}", "",
                  "| Seçilen kart | Karar | Temiz kabul | Değişiklikle kabul | Red |", "| --- | ---: | ---: | ---: | ---: |"]
        for method, a in s["kabul"].items():
            lines.append(f"| {_METHOD_NAMES[method]} | {a.total} | {_pct(a.counts['temiz'], a.total)} | "
                         f"{_pct(a.counts['degisiklikle'], a.total)} | {_pct(a.counts['red'], a.total)} |")
        lines += ["", "Kabul oranına yalnız kartın seçilip son kararın verildiği karşılaştırmalar girer; ikisi de "
                  "olmaz, tek kart, bekleyen ve tepkisiz kararlar girmez.", ""]
        lines += [f"## Değişiklik sayısı · {label}", "",
                  "| Seçilen kart | Kabul edilen | Ortalama değişen ana parça | 0 | 1 | 2 | 3 ve üstü |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for method, ch in s["degisiklik"].items():
            dist = ch.distribution
            n = ch.accepted_count
            lines.append(f"| {_METHOD_NAMES[method]} | {n} | {_num(ch.mean)} | {_pct(dist.get(0, 0), n)} | "
                         f"{_pct(dist.get(1, 0), n)} | {_pct(dist.get(2, 0), n)} | "
                         f"{_pct(sum(v for k, v in dist.items() if k >= 3), n)} |")
        pair = s["kacinci_cift"]
        sessions = sum(pair.distribution.values())
        lines += ["", "Değişen ana parça: kabulden önce değiştirilen yer sayısı (aynı yer iki kez değişse de 1); "
                  "aksesuar değişiklikleri sayılmaz.", "",
                  "| Kabulün geldiği çift | Oturum |", "| --- | ---: |"]
        lines += [f"| {k}. çift | {_pct(v, sessions)} |" for k, v in sorted(pair.distribution.items())]
        lines += ["", f"Kabulle biten oturumlarda ortalama {_num(pair.mean)}. çiftte kabul edildi; "
                  f"{pair.sessions_without_acceptance} oturum kabulsüz bitti.", ""]
        single, left = s["tek_kart"], s["sol_kart"]
        lines += [f"Tek kart (iki yöntem aynı kombini seçti): {_pct(single.count, single.total)} kart. "
                  f"Soldaki kartın seçilme payı (yerleşim kontrolü): {_test_text(left)}.", ""]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def plot_preference(report: dict[str, dict], path: Path, *, is_fake: bool, population: str) -> None:
    """Ana grafik: kart seçilen kararlarda öğrenen kartın payı; her katılımcı bir nokta, en sağda genel oran.

    İki panel: bütün kartlar ve yalnızca modelin seçtiği kartlar. Çizgiler %95 Clopper–Pearson güven aralığı.
    """
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    from matplotlib.ticker import PercentFormatter

    fig = Figure(figsize=(10, 5.6), facecolor=_SURFACE)
    axes = fig.subplots(1, 2, sharey=True, gridspec_kw={"left": 0.08, "right": 0.98, "top": 0.78,
                                                         "bottom": 0.2, "wspace": 0.08})
    for ax, (key, label) in zip(axes, (("tum_kartlar", "Bütün kartlar"),
                                        ("yalnizca_model", "Yalnızca modelin seçtiği kartlar"))):
        section = report[key]
        people = [p for p in section["katilimcilar"] if p.learned_test.trials]
        total = section["ogrenen_testi"]
        ax.set_facecolor(_SURFACE)
        ax.axhline(100 * total.null_share, color=_AXIS, linewidth=1, linestyle="--", zorder=1)
        names = [p.user_id for p in people] + ["Genel"]
        tests = [p.learned_test for p in people] + [total]
        for i, test in enumerate(tests):
            if not test.trials:
                continue
            overall = i == len(tests) - 1
            color = _LEARNED_COLOR if overall else _MUTED
            x = i + (0.6 if overall else 0)
            ax.vlines(x, 100 * test.ci_low, 100 * test.ci_high, color=color, linewidth=2 if overall else 1.2,
                      alpha=1 if overall else 0.7, zorder=2)
            ax.plot(x, 100 * test.share, "o", color=color, markersize=10 if overall else 8,
                    markeredgecolor=_SURFACE, markeredgewidth=2, zorder=3)
            ax.annotate(f"%{100 * test.share:.0f}\n{test.successes}/{test.trials}", (x, 100 * test.share),
                        xytext=(9, 0), textcoords="offset points", va="center", fontsize=8.5,
                        color=_INK if overall else _INK_SECONDARY, fontweight="bold" if overall else "normal")
        ax.set_xticks([i + (0.6 if i == len(names) - 1 else 0) for i in range(len(names))], names)
        ax.set_xlim(-0.6, len(names) + 0.3)
        ax.set_ylim(0, 100)
        ax.yaxis.set_major_formatter(PercentFormatter(decimals=0))
        # Başlık, %100'deki bir noktanın etiketine değmesin diye yukarıda.
        ax.set_title(f"{label} · {total.trials} karar", fontsize=10, color=_INK, loc="left", pad=20)
        ax.grid(axis="y", color=_GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(_AXIS)
        ax.tick_params(colors=_MUTED, length=0)
    axes[0].set_ylabel("Kart seçilen kararlarda öğrenen kartın payı", color=_INK_SECONDARY)
    fig.text(0.08, 0.93, "İki karttan biri seçildiğinde öğrenen kart ne sıklıkla seçildi?",
             fontsize=14, fontweight="bold", color=_INK)
    fig.text(0.08, 0.88, ("SAHTE VERİ · " if is_fake else "") + f"Katılımcı başına ve genel, {population}",
             fontsize=10, color=_INK_SECONDARY)
    test = report["tum_kartlar"]["ogrenen_testi"]
    fig.text(0.08, 0.05, ("Sahte dışa aktarmadır; gerçek kullanıcı verisi değildir. " if is_fake else "")
             + "Nokta: öğrenen kartın payı (ikisi de olmaz paydada yok). Dikey çizgi: "
             f"%{100 * test.confidence:g} Clopper–Pearson güven aralığı.\n"
             f"Kesikli çizgi: %{100 * test.null_share:g}"
             + (", iki yöntemin eşit seçildiği düzey" if test.null_share == 0.5 else "")
             + ". Yalnızca model: öğrenen kartı soğuk başlangıçta ya da keşifte rastgele seçilen kararlar çıkarıldı.",
             fontsize=8.5, color=_MUTED, linespacing=1.5)
    fig.savefig(path, dpi=150, facecolor=_SURFACE)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="E9 analiz raporu.")
    parser.add_argument("--input", required=True, help="C10 dışa aktarması: klasör ya da .zip")
    parser.add_argument("--output-dir", default="data/analysis")
    team = parser.add_mutually_exclusive_group()
    team.add_argument("--exclude-team", dest="include_team", action="store_false",
                      help="Ekip hesaplarını çıkar (yalnız gerçek hesaplar)")
    team.add_argument("--include-team", dest="include_team", action="store_true",
                      help="Ekip hesapları dahil; varsayılan budur, eski komutlar için duruyor")
    parser.add_argument("--include-persona", action="store_true", help="Persona hesaplarını da dahil et")
    parser.add_argument("--only", choices=ONLY_GROUPS,
                        help="Yalnız bu hesapları raporla (persona: M8 persona testi; team: yalnız ekip)")
    parser.set_defaults(include_team=None)  # verilmezse ekip dahil; None, açıkça verildiğini ayırır
    args = parser.parse_args(argv)
    if args.only and (args.include_team is not None or args.include_persona):
        parser.error("--only, --exclude-team, --include-team ve --include-persona ile birlikte kullanılamaz")
    args.include_team = args.include_team is not False

    settings = AnalysisSettings.load()
    population = _population(args.include_team, args.include_persona, args.only)
    export = load_export(args.input, include_team=args.include_team, include_persona=args.include_persona,
                         only=args.only)
    report = build_report(export, settings)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    write_summary(report, output / "E9-ozet.csv", is_fake=export.is_fake)
    plot_learning_curve(report, output / "E9-ogrenme-egrisi.png", window=settings.window, is_fake=export.is_fake,
                        population=population)
    plot_participant_curves(report, output / "E9-katilimci-egrileri.png", window=settings.window,
                            is_fake=export.is_fake, population=population)
    plot_preference(report, output / "E9-tercih-orani.png", is_fake=export.is_fake, population=population)
    write_tables(report, export, output / "E9-tablolar.md", population=population, source_name=Path(args.input).name)

    if export.is_fake:
        print("UYARI: SAHTE VERİ. Gerçek kullanıcı verisi değildir.")
    print(f"Kapsam: {population}")
    threshold = f"%{100 * settings.null_share:g}"

    def interval(test: metrics.BinomialResult) -> str:
        if not test.trials:
            return "veri yok"
        return (f"%{100 * test.share:.1f} ({test.successes}/{test.trials}), %{100 * test.confidence:g} GA "
                f"%{100 * test.ci_low:.1f}–%{100 * test.ci_high:.1f}, %{100 * test.null_share:g}'ye karşı binom "
                f"p={test.p_value:.4g}")
    for key, label in SECTIONS.items():
        s = report[key]
        p = s["tercih"]
        print(f"\n{label}: {p.total} tercih kararı")
        print("  Tercih: " + ", ".join(f"{k} %{100 * v:.1f}" for k, v in p.rates.items()))
        for method, a in s["kabul"].items():
            rate = "" if a.accepted_rate is None else f"%{100 * a.accepted_rate:.1f}"
            print(f"  Kabul ({method}): {rate} ({a.total} karar)")
        for method, ch in s["degisiklik"].items():
            mean = "" if ch.mean is None else f"{ch.mean:.2f}"
            swaps = "" if ch.mean_swaps is None else f"{ch.mean_swaps:.2f}"
            print(f"  Kabulden önce değişen ana parça ({method}): {mean} (değiştirme: {swaps})")
        pair = s["kacinci_cift"]
        mean = "" if pair.mean is None else f"{pair.mean:.2f}"
        print(f"  Kaçıncı çiftte kabul: ortalama {mean}, kabulsüz oturum {pair.sessions_without_acceptance}")
        print(f"  Kesişme: {s['kesisme'] if s['kesisme'] is not None else 'yok'}")
        single = s["tek_kart"]
        rate = "" if single.rate is None else f"%{100 * single.rate:.1f}"
        print(f"  Tek kart: {rate} ({single.count}/{single.total} kart)")
        print(f"  Öğrenen, seçilenler içinde: {interval(s['ogrenen_testi'])}"
              " (toplu; kişi içi bağımlılık hesaba katılmaz, tanımlayıcı)")
        sign = s["isaret_testi"]
        sign_text = (f"{sign.successes}/{sign.trials} katılımcıda öğrenen {threshold} üstünde, p={sign.p_value:.4g}"
                     if sign.trials else "veri yok")
        print(f"  Kişi düzeyi işaret testi: {sign_text}")
        print(f"  Sol kart seçilme payı (kontrol): {interval(s['sol_kart'])}")
        print("  Katılımcılar:")
        for person in s["katilimcilar"]:
            last = "" if person.final_learned_rate is None else f"%{100 * person.final_learned_rate:.0f}"
            crossing = person.crossover if person.crossover is not None else "yok"
            print(f"    {person.user_id}: {person.decisions} karar, öğrenen %{100 * person.preference.rates['ogrenen']:.1f},"
                  f" kural %{100 * person.preference.rates['kural']:.1f}, son {settings.window} kararda öğrenen {last},"
                  f" kesişme {crossing}")
            print(f"      öğrenen, seçilenler içinde: {interval(person.learned_test)}")
    print("\nKatılımcılar (tez tablosu): kod, yaş, dolaptaki parça, karşılaştırma, tercih kararı, modelin seçtiği kart")
    for row in participant_rows(export):
        print("  " + " | ".join(row))
    print(f"\nYazıldı: {output / 'E9-ozet.csv'}, {output / 'E9-tablolar.md'}, {output / 'E9-tercih-orani.png'}, "
          f"{output / 'E9-ogrenme-egrisi.png'}, {output / 'E9-katilimci-egrileri.png'}")


if __name__ == "__main__":
    main()
