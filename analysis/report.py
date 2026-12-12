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
    fig.text(0.08, 0.04, ("Sahte dışa aktarmadır; gerçek kullanıcı verisi değildir. " if is_fake else "")
             + "Kalan pay: ikisi de seçilmedi. Sağa doğru katılımcı sayısı azalabilir.",
             fontsize=8.5, color=_MUTED)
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
    print(f"\nYazıldı: {output / 'E9-ozet.csv'}, {output / 'E9-ogrenme-egrisi.png'}, "
          f"{output / 'E9-katilimci-egrileri.png'}")


if __name__ == "__main__":
    main()
