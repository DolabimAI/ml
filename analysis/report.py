"""E9: dışa aktarmadan bütün ölçütleri hesaplar; özet CSV ve öğrenme eğrisi grafiği yazar.

"Tüm kartlar" ve "yalnızca model" (öğrenen kartın modelle seçildiği karşılaştırmalar) ayrı
raporlanır. Varsayılan ana analizdir: persona hesapları çıkarılır, ekip hesapları dahildir
(katılımcılar ekip üyeleri). `--exclude-team` yalnız gerçek hesapları bırakır.

    python -m analysis.report --input <klasör ya da .zip> --output-dir data/analysis
"""

import argparse
import csv
import json
from dataclasses import dataclass, fields
from pathlib import Path

from . import metrics
from .export import Export, load_export

SECTIONS = {"tum_kartlar": "Tüm kartlar", "yalnizca_model": "Yalnızca model"}


@dataclass(frozen=True)
class AnalysisSettings:
    window: int
    bucket_size: int

    def __post_init__(self) -> None:
        for name in ("window", "bucket_size"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} pozitif tam sayı olmalı")

    @classmethod
    def load(cls, path: str | Path | None = None) -> "AnalysisSettings":
        source = Path(path) if path is not None else Path(__file__).with_name("analysis_settings.json")
        data = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) != {f.name for f in fields(cls)}:
            raise ValueError("Analiz ayarlarında eksik veya bilinmeyen alan var")
        return cls(**data)


def _section(comparisons, settings: AnalysisSettings) -> dict:
    curve = metrics.learning_curve(comparisons, settings.window)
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
    }


def build_report(export: Export, settings: AnalysisSettings) -> dict[str, dict]:
    return {"tum_kartlar": _section(export.comparisons, settings),
            "yalnizca_model": _section(metrics.model_only(export.comparisons), settings)}


def _fmt(value) -> str:
    if value is None:
        return ""
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def summary_rows(report: dict[str, dict]) -> list[tuple[str, str, str]]:
    rows = []
    for key, section in report.items():
        p = section["tercih"]
        rows += [(key, "tercih_toplam", _fmt(p.total))]
        rows += [(key, f"tercih_{k}", _fmt(v)) for k, v in p.rates.items()]
        rows += [(key, "tercih_ogrenen_secilenler_icinde", _fmt(p.learned_share_of_chosen))]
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


def _population(include_team: bool, include_persona: bool) -> str:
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
    parser.set_defaults(include_team=True)
    args = parser.parse_args(argv)

    settings = AnalysisSettings.load()
    export = load_export(args.input, include_team=args.include_team, include_persona=args.include_persona)
    report = build_report(export, settings)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    write_summary(report, output / "E9-ozet.csv", is_fake=export.is_fake)
    plot_learning_curve(report, output / "E9-ogrenme-egrisi.png", window=settings.window, is_fake=export.is_fake,
                        population=_population(args.include_team, args.include_persona))

    if export.is_fake:
        print("UYARI: SAHTE VERİ. Gerçek kullanıcı verisi değildir.")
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
    print(f"\nYazıldı: {output / 'E9-ozet.csv'}, {output / 'E9-ogrenme-egrisi.png'}")


if __name__ == "__main__":
    main()
