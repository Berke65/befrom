"""v2 raporu (docs/BACKTEST_V2.md §11). Türkçe, sade.

Hüküm verdict.py'den gelir; burada yeniden hesaplanmaz, yalnız gösterilir. Tanımlayıcı
sayılar (medyan, yenme oranı, stop/gap oranı, düşüş) signals.csv satırlarından okunur ve
hükme girmez. Sayılar yalnız gösterimde yuvarlanır (virgüllü ondalık).

render() saftır (dosya, ağ, saat yok). read_units() birim klasörlerini okur; dosya yazımı,
PROVA başlığı kararı ve run_manifest D4'tedir (banner parametresi verilirse en üste yazılır).
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from src.backtest.output import read_rows
from src.backtest.v2 import bootstrap_v2 as bs
from src.backtest.v2.verdict import (
    CANDIDATES,
    GECTI,
    INFO,
    IZLEMEYE_DEGER,
    KALDI,
    KARARSIZ,
    KARARSIZ_VERI,
    MIN_RESULTS,
    MIN_YEAR_RESULTS,
    SENSITIVITIES,
    SINANMADI,
    THRESHOLD,
    CandidateStats,
    Decision,
    unit_name,
)

TITLE = "Kural geliştirme (v2) geriye dönük test sonucu"
CANDIDATE_NAMES = {
    "K1": "K1: 12-1 göreli güç, haftalık, en güçlü 5 (2×ATR stop, 20 seans)",
    "K2": "K2: K1 + XU100 200 günlük ortalama filtresi",
    "K3": "K3: K1 seçimi, 60 seans, stopsuz",
}
MEANING = {
    GECTI: "geçmişte hem rastgele seçimi hem net mevduatı yendi; yıllara yayıldı ve duyarlılıklarda dayandı",
    IZLEMEYE_DEGER: "rastgele seçimi yendi ama mevduata karşı kanıt yetersiz; yalnız canlı sessiz izleme hakkı",
    KALDI: "geçmişte rastgele seçimden anlamlı bir üstünlüğü yoktu ya da mevduattan açıkça kötüydü",
    KARARSIZ_VERI: "hüküm için veri yetersiz ya da kirli",
    KARARSIZ: "ne açık bir üstünlük ne açık bir başarısızlık görüldü",
    SINANMADI: "sabit sıra önceki adayda kırıldığı için sınanmadı; sonuçları yalnız keşif",
}
ACTION = {  # §10
    GECTI: "aday açık kalır; 36 ay ve en az 750 resmi sonuç canlı sessiz izleme (D7). Gerçek para yok",
    IZLEMEYE_DEGER: "aday \"mevduat kanıtı yok\" notuyla açık kalır; GEÇTİ ile aynı sessiz izleme. Gerçek para yok",
    KALDI: "aday kapanır; yeniden deneme ve varyant yok",
    KARARSIZ_VERI: "bu veriyle kapanır; yeniden sınav yalnız yeni ön kayıt ve ileri tarihli veriyle",
    KARARSIZ: "bu veriyle kapanır; yeniden sınav yalnız yeni ön kayıt ve ileri tarihli veriyle",
    SINANMADI: "keşif raporu; canlı izleme ve gerçek para yok",
}
CLUSTER_NAMES = {bs.WEEK: "hafta", bs.MONTH: "ay", bs.QUARTER: "çeyrek", bs.HALF: "yarıyıl"}
METRIC_NAMES = {bs.RANDOM: "Rastgele farkı (%95)", bs.DEPOSIT: "Mevduat farkı (%98,33)"}
VARIANT_NAMES = {
    "ana": "Ana hesap",
    "D1": "D1 stopaj %0 (veto)",
    "D2": "D2 kayma %0,25/yön (veto)",
    "D3": "D3 %10,5 sıçrama dışlaması (veto)",
    "B1": "B1 kırılmalar dahil (yalnız bilgi)",
}
FEW_CLUSTERS_NOTE = (
    "K3 notu: hüküm 23 çeyrek ve 12 yarıyılla verilir. Az kümeli yüzdelik bootstrap aralığı dar "
    "çıkarma eğilimindedir; 12 kümede %98,33'ün kuyruğu birkaç uç yarıyıla bağlıdır. K3 hükmü bu "
    "yüzden en zayıf hükümdür (§6). Ek kural yoktur."
)


def num(value: float | Fraction | Decimal | None, digits: int = 3, sign: bool = True) -> str:
    if value is None:
        return "-"
    text = f"{float(value):+.{digits}f}" if sign else f"{float(value):.{digits}f}"
    return text.replace(".", ",")


def share(part: int, whole: int) -> str:
    return "-" if whole == 0 else "%" + f"{100 * part / whole:.1f}".replace(".", ",")


# --- tanımlayıcı sayılar (hükme girmez) ---------------------------------------------------


def _d(text: str | None) -> Decimal | None:
    return None if text is None or text == "" else Decimal(text)


def describe(rows: Sequence[Mapping[str, str]]) -> dict[str, str]:
    official = [row for row in rows if row["status"] == "sonuc"]
    nets = [_d(row["net_return_pct"]) for row in official]
    drawdowns = [d for row in official if (d := _d(row["max_drawdown_pct"])) is not None]
    vs_random = [d for row in official if (d := _d(row["ana_random_diff"])) is not None]
    vs_deposit = [d for row in official if (d := _d(row["ana_deposit_diff"])) is not None]
    vs_index = [n - b for row, n in zip(official, nets, strict=True)
                if (b := _d(row["benchmark_return_pct"])) is not None]
    return {
        "sonuc": str(len(official)),
        "medyan": num(statistics.median(nets), 2) if nets else "-",
        "ortalama": num(sum(nets) / len(nets), 2) if nets else "-",
        "rastgele_yenme": share(sum(d > 0 for d in vs_random), len(vs_random)),
        "endeks_yenme": share(sum(d > 0 for d in vs_index), len(vs_index)),
        "mevduat_yenme": share(sum(d > 0 for d in vs_deposit), len(vs_deposit)),
        "stop_gap": share(sum(row["exit_reason"] in ("stop", "gap") for row in official), len(official)),
        "en_kotu_dusus": num(min(drawdowns), 2) if drawdowns else "-",
        "medyan_dusus": num(statistics.median(drawdowns), 2) if drawdowns else "-",
    }


# --- parçalar -----------------------------------------------------------------------------


def verdict_line(decision: Decision) -> str:
    return f"**{decision.verdict}**: {MEANING[decision.verdict]}."


def estimate_rows(label: str, estimate: bs.Estimate) -> list[str]:
    if estimate.n == 0:
        return [f"| {label} | 0 | - | - | - | - | - |"]
    lines = []
    for item in estimate.clusters:
        chosen = "**seçildi**" if estimate.chosen is not None and item.cluster == estimate.chosen.cluster else ""
        lines.append(
            f"| {label} | {estimate.n} | {num(estimate.mean)} | {CLUSTER_NAMES[item.cluster]} ({item.groups}) | "
            f"{num(item.interval.low)} | {num(item.interval.high)} | {chosen} |"
        )
    return lines


def intervals_table(stats: CandidateStats) -> list[str]:
    lines = ["| Ölçüt | n | Nokta tahmini | Küme (sayı) | Alt | Üst | Hüküm aralığı |", "|---|---|---|---|---|---|---|"]
    lines += estimate_rows(METRIC_NAMES[bs.RANDOM], stats.main.random)
    lines += estimate_rows(METRIC_NAMES[bs.DEPOSIT], stats.main.deposit)
    return lines


def _chosen(estimate: bs.Estimate) -> str:
    if estimate.chosen is None:
        return "-"
    return f"{num(estimate.low)} / {num(estimate.high)} ({CLUSTER_NAMES[estimate.chosen.cluster]})"


def sensitivity_table(stats: CandidateStats) -> list[str]:
    lines = ["| Hesap | Dahil | Rastgele nokta | Rastgele aralığı | Mevduat nokta | Mevduat aralığı |",
             "|---|---|---|---|---|---|"]
    for name in ("ana", *SENSITIVITIES, *INFO):
        v = stats.variants[name]
        lines.append(f"| {VARIANT_NAMES[name]} | {v.included} | {num(v.random.mean)} | {_chosen(v.random)} | "
                     f"{num(v.deposit.mean)} | {_chosen(v.deposit)} |")
    return lines


def years_table(stats: CandidateStats, rows: Sequence[Mapping[str, str]]) -> list[str]:
    by_year: dict[int, list[Mapping[str, str]]] = {}
    for row in rows:
        by_year.setdefault(date.fromisoformat(row["decision_day"]).year, []).append(row)
    lines = [
        "| Yıl | Resmi sonuç | Rastgele farkı ort. | Sayıldı (≥ 30) | Artı | Net medyan | Rastgeleyi yenme | "
        "Mevduatı yenme | Stop/gap |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for y in stats.years:
        d = describe(by_year.get(y.year, []))
        lines.append(f"| {y.year} | {y.results} | {num(y.random_mean)} | {'evet' if y.counted else 'hayır'} | "
                     f"{'evet' if y.positive else 'hayır'} | {d['medyan']} | {d['rastgele_yenme']} | "
                     f"{d['mevduat_yenme']} | {d['stop_gap']} |")
    return lines


def checks_list(decision: Decision) -> list[str]:
    lines = ["GEÇTİ şartları:"]
    lines += [f"- {'✓' if ok else '✗'} {name}" for name, ok in decision.checks["gecti"].items()]
    lines += ["", "KALDI şartları (biri yeter):"]
    lines += [f"- {'✓' if ok else '✗'} {name}" for name, ok in decision.checks["kaldi"].items()]
    lines += ["", "İZLEMEYE DEĞER şartları:"]
    lines += [f"- {'✓' if ok else '✗'} {name}" for name, ok in decision.checks["izleme"].items()]
    return lines


def counts_lines(stats: CandidateStats, days: Sequence[Mapping[str, str]] | None) -> list[str]:
    c = stats.counts
    lines = []
    if days is not None:
        closed = sum(row["regime_blocked"] == "1" for row in days)
        lines.append(f"- Karar günü {len(days)}" + (f"; XU100 filtresinin kapattığı hafta {closed}"
                                                     if stats.candidate == "K2" else ""))
    lines += [
        f"- Seçim {c.selections}; bütçe ya da lot yüzünden düşen {c.dropped}; sinyal {c.signals}.",
        f"- Ölçülemeyen {c.unmeasurable}; ölçülebilir {c.measurable}; tutma kırılmasıyla çıkan {c.broken}.",
        f"- Kırılma payı {share(c.broken, c.measurable)} ({c.broken}/{c.measurable}; sınır %5, "
        f"{'AŞIYOR' if c.break_exceeds else 'aşmıyor'}).",
        f"- Resmi sonuç n = {stats.n} (en az {MIN_RESULTS}); mevduatı hesaplanabilen n_m = {stats.n_m}; "
        f"rastgele ölçütünden düşen {stats.main.random_dropped}; mevduat ölçütünden düşen "
        f"{stats.main.deposit_dropped}.",
    ]
    return lines


def candidate_section(stats: CandidateStats, decision: Decision, hukum: Sequence[Mapping[str, str]],
                      tekrar: Sequence[Mapping[str, str]], days: Sequence[Mapping[str, str]] | None) -> list[str]:
    title = CANDIDATE_NAMES[stats.candidate]
    parts = [f"## {title}", "", f"Hüküm: {verdict_line(decision)}", ""]
    parts += [f"- {reason}" for reason in decision.reasons] + [""]
    parts += [f"Şimdi ne olacak: {ACTION[decision.verdict]}.", ""]
    if decision.verdict == SINANMADI:
        parts += ["Bu aday sınanmadı; aşağıdaki sayılar yalnız keşiftir, hüküm değildir.", ""]
    parts += ["### Sayılar (hüküm dönemi)", ""] + counts_lines(stats, days) + [""]
    d = describe(hukum)
    parts += [
        f"Net getiri medyanı {d['medyan']}, ortalaması {d['ortalama']} (%); rastgeleyi yenme {d['rastgele_yenme']}, "
        f"endeksi yenme {d['endeks_yenme']}, mevduatı yenme {d['mevduat_yenme']}; stop ya da gap {d['stop_gap']}; "
        f"en kötü düşüş {d['en_kotu_dusus']}, medyan düşüş {d['medyan_dusus']} (%).", "",
    ]
    parts += ["### Aralıklar (puan)", ""] + intervals_table(stats) + [""]
    parts += [f"Ekonomik eşik e = {num(THRESHOLD[stats.candidate], 1)} puan.", ""]
    parts += ["### Yıllar (hüküm dönemi)", ""] + years_table(stats, hukum) + [""]
    if stats.best_years:
        for year, mean in stats.without_best:
            parts.append(f"En iyi yıl {year}; o yılın sinyalleri çıkarılınca kalan rastgele farkı ortalaması "
                         f"{num(mean)} puan.")
        if len(stats.best_years) > 1:
            parts.append("En iyi yılda eşitlik var: eşit yılların her biri ayrı ayrı çıkarıldı.")
    else:
        parts.append(f"Sayılan yıl yok (en az {MIN_YEAR_RESULTS} resmi sonuç gerekir); en iyi yıl yok.")
    parts.append("")
    r = stats.repeat_random
    t = describe(tekrar)
    parts += [
        "### Tekrar dönemi (2012-2020)", "",
        f"Resmi sonuç {stats.repeat_counts.results}; düşen {stats.repeat_counts.dropped}; ölçülemeyen "
        f"{stats.repeat_counts.unmeasurable}; tutma kırılmasıyla çıkan {stats.repeat_counts.broken}. "
        f"Rastgele farkı nokta tahmini {num(r.mean)} puan (n = {r.n}; şart > 0); aralık {_chosen(r)}, "
        f"yalnız bilgi. Net medyan {t['medyan']}, rastgeleyi yenme {t['rastgele_yenme']}.", "",
    ]
    parts += ["### Duyarlılıklar", ""] + sensitivity_table(stats) + [""]
    parts += checks_list(decision) + [""]
    if stats.candidate == "K3":
        parts += [FEW_CLUSTERS_NOTE, ""]
    return parts


def order_lines(decisions: Sequence[Decision]) -> list[str]:
    untested = [d for d in decisions if not d.tested]
    if not untested:
        return ["Sabit sıra K1 → K2 → K3 kırılmadı; üç aday da sınandı."]
    return [f"Sabit sıra K1 → K2 → K3: {untested[0].reasons[0]}. "
            f"Sınanmayan: {', '.join(d.candidate for d in untested)}."]


def render(stats: Mapping[str, CandidateStats], decisions: Sequence[Decision],
           rows_by_unit: Mapping[str, Sequence[Mapping[str, str]]],
           days_by_unit: Mapping[str, Sequence[Mapping[str, str]]] | None = None, *,
           banner: str | None = None) -> str:
    parts = [f"# {banner} · {TITLE}" if banner else f"# {TITLE}", ""]
    if banner:
        parts += [f"**{banner}**", ""]
    parts += ["## Özet", ""]
    for decision in decisions:
        parts.append(f"- {decision.candidate}: {verdict_line(decision)}")
    parts += [""] + order_lines(decisions) + [""]
    parts += [
        "Farklar yüzde puanıdır (sinyal başına). Rastgele ölçütü %95, mevduat ölçütü %98,33 aralıkla; "
        "hüküm her ölçütte en geniş küme aralığıyla ve yuvarlanmamış değerlerle verildi "
        "(docs/BACKTEST_V2.md §6-§9). Gerçek para kuralı değişmez.", "",
    ]
    for decision in decisions:
        c = decision.candidate
        days = None if days_by_unit is None else days_by_unit.get(unit_name(c, "hukum"))
        parts += candidate_section(stats[c], decision, rows_by_unit[unit_name(c, "hukum")],
                                   rows_by_unit[unit_name(c, "tekrar")], days)
    return "\n".join(parts).rstrip("\n") + "\n"


def read_units(folder: Path) -> tuple[dict[str, list[dict[str, str]]], dict[str, list[dict[str, str]]]]:
    """folder/<birim>/signals.csv ve days.csv (output.write_result düzeni)."""
    rows, days = {}, {}
    for candidate in CANDIDATES:
        for period in ("hukum", "tekrar"):
            name = unit_name(candidate, period)
            rows[name] = read_rows(Path(folder) / name / "signals.csv")
            days[name] = read_rows(Path(folder) / name / "days.csv")
    return rows, days
