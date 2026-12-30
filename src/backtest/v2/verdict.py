"""v2 hükmü (docs/BACKTEST_V2.md §3.6, §6-§9). Saf: dosya, ağ ve saat okumaz.

Girdi: birim başına signals.csv satırları (metin, output.signal_record sütunları). Hüküm
yalnız bunlardan çıkar (§14: rapor koşusunda CSV'lerden yeniden hesaplanır).

- Resmi sonuç (§3.6): hüküm birimindeki status = "sonuc" (ölçülebilir, tutma kırılmasıyla
  çıkmamış). n = resmi sonuç; n_m = mevduatı hesaplanabilen resmi sonuç.
- Kırılma payı = kırılma / ölçülebilir (kırılma + sonuç); "> %5" tam sayıyla karşılaştırılır.
- Rastgele farkı ve mevduat farkı: satırdaki <varyant>_random_diff ve <varyant>_deposit_diff;
  değeri olmayan satır o ölçütten düşer (§3.7, §3.8). Duyarlılıkta satır kümesi
  <varyant>_included (D3'te %10,5 dışlaması, B1'de %20 dışlaması yok).
- Aralıklar bootstrap_v2 ile; her ölçüt ve varyant kendi en geniş kümesini seçer.
- Sabit sıra K1 → K2 → K3 (§7): sonraki aday yalnız öncekinin n ≥ 300, kırılma payı ≤ %5 ve
  rastgele alt ucu > 0 (ana hesap) ise sınanır; kırılınca kalanlar SINANMADI.
- Hükümler §9 sırasıyla: SINANMADI, KARARSIZ (veri), GEÇTİ, KALDI, İZLEMEYE DEĞER, KARARSIZ.

Bütün karşılaştırmalar yuvarlanmamış değerle yapılır (aralık sınırları float, ortalamalar
tam sayı toplamından); dosyaya 6 haneyle yazılır.

Okuma kararı (D3, kullanıcı onayıyla): en iyi yılda eşitlik olursa eşit yılların HER BİRİ
ayrı ayrı çıkarıldığında kalan ortalama > 0 olmalıdır (§9 GEÇTİ 4 eşitliği yazmaz).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction

from src.backtest.v2 import bootstrap_v2 as bs

CANDIDATES = ("K1", "K2", "K3")
SENSITIVITIES = ("D1", "D2", "D3")
"""Veto duyarlılıkları (§8)."""
INFO = ("B1",)
"""Yalnız bilgi, hükmü etkilemez."""
VARIANTS = ("ana", *SENSITIVITIES, *INFO)

MIN_RESULTS = 300
MIN_YEAR_RESULTS = 30
YEAR_SHARE_PCT = 60
BREAK_SHARE_PCT = 5
THRESHOLD: dict[str, float] = {"K1": 0.5, "K2": 0.5, "K3": 1.5}
"""e: ekonomik eşik, puan (§9)."""

SINANMADI = "SINANMADI"
KARARSIZ_VERI = "KARARSIZ (veri)"
GECTI = "GEÇTİ"
KALDI = "KALDI"
IZLEMEYE_DEGER = "İZLEMEYE DEĞER"
KARARSIZ = "KARARSIZ"
VERDICTS = (SINANMADI, KARARSIZ_VERI, GECTI, KALDI, IZLEMEYE_DEGER, KARARSIZ)


def unit_name(candidate: str, period: str) -> str:
    return f"{candidate}_{period}"


def _dec(text: str | None) -> Decimal | None:
    if text is None or text == "":
        return None
    return Decimal(text)


# --- istatistikler ------------------------------------------------------------------------


@dataclass(frozen=True)
class VariantStats:
    name: str
    included: int
    random: bs.Estimate
    deposit: bs.Estimate

    @property
    def random_dropped(self) -> int:
        return self.included - self.random.n

    @property
    def deposit_dropped(self) -> int:
        return self.included - self.deposit.n


@dataclass(frozen=True)
class YearStat:
    year: int
    results: int
    random_n: int
    random_mean: Fraction | None
    """Yılın rastgele farkı ortalaması (tam kesir; gösterimde float)."""

    @property
    def counted(self) -> bool:
        return self.results >= MIN_YEAR_RESULTS

    @property
    def positive(self) -> bool:
        return self.random_mean is not None and self.random_mean > 0


@dataclass(frozen=True)
class Counts:
    selections: int
    dropped: int
    unmeasurable: int
    broken: int
    results: int

    @property
    def measurable(self) -> int:
        return self.broken + self.results

    @property
    def signals(self) -> int:
        return self.selections - self.dropped

    @property
    def break_exceeds(self) -> bool:
        """Kırılma payı > %5 (tam sayıyla; ölçülebilir 0 ise pay yok)."""
        return self.broken * 100 > BREAK_SHARE_PCT * self.measurable

    @property
    def break_share(self) -> Fraction | None:
        return None if self.measurable == 0 else Fraction(self.broken, self.measurable)


@dataclass(frozen=True)
class CandidateStats:
    candidate: str
    counts: Counts
    n: int
    n_m: int
    variants: dict[str, VariantStats]
    years: tuple[YearStat, ...]
    best_years: tuple[int, ...]
    without_best: tuple[tuple[int, Fraction | None], ...]
    """En iyi yıl (eşitlikte her biri) çıkarılınca kalanların rastgele farkı ortalaması."""
    repeat_counts: Counts
    repeat_random: bs.Estimate
    """Tekrar dönemi (2012-2020) rastgele farkı; yalnız nokta tahmini hükme girer."""

    @property
    def main(self) -> VariantStats:
        return self.variants["ana"]


def counts_of(rows: Sequence[Mapping[str, str]]) -> Counts:
    status = [row["status"] for row in rows]
    return Counts(selections=len(status), dropped=status.count("dusen"),
                  unmeasurable=status.count("olculemez"), broken=status.count("kirilma"),
                  results=status.count("sonuc"))


def _included(rows: Sequence[Mapping[str, str]], variant: str) -> list[Mapping[str, str]]:
    if variant == "ana":
        return [row for row in rows if row["status"] == "sonuc"]
    return [row for row in rows if row[f"{variant}_included"] == "1"]


def _pairs(rows: Sequence[Mapping[str, str]], column: str) -> tuple[list[int], list[date]]:
    values, days = [], []
    for row in rows:
        value = _dec(row[column])
        if value is not None:
            values.append(bs.scaled(value))
            days.append(date.fromisoformat(row["decision_day"]))
    return values, days


def variant_stats(rows: Sequence[Mapping[str, str]], candidate: str, variant: str, *,
                  n_boot: int = bs.N_BOOT) -> VariantStats:
    included = _included(rows, variant)
    random_values, random_days = _pairs(included, f"{variant}_random_diff")
    deposit_values, deposit_days = _pairs(included, f"{variant}_deposit_diff")
    return VariantStats(
        name=variant, included=len(included),
        random=bs.estimate(random_values, random_days, candidate, bs.RANDOM, n_boot=n_boot),
        deposit=bs.estimate(deposit_values, deposit_days, candidate, bs.DEPOSIT, n_boot=n_boot),
    )


def _mean(values: Sequence[int]) -> Fraction | None:
    return None if not values else Fraction(sum(values), len(values) * bs.v1.SCALE)


def year_stats(official: Sequence[Mapping[str, str]]) -> tuple[YearStat, ...]:
    by_year: dict[int, list[Mapping[str, str]]] = {}
    for row in official:
        by_year.setdefault(date.fromisoformat(row["decision_day"]).year, []).append(row)
    stats = []
    for year in sorted(by_year):
        values, _days = _pairs(by_year[year], "ana_random_diff")
        stats.append(YearStat(year, len(by_year[year]), len(values), _mean(values)))
    return tuple(stats)


def best_years(years: Sequence[YearStat]) -> tuple[int, ...]:
    """Sayılan yıllar içinde rastgele farkı ortalaması en yüksek olan(lar)."""
    scored = [y for y in years if y.counted and y.random_mean is not None]
    if not scored:
        return ()
    top = max(y.random_mean for y in scored)
    return tuple(y.year for y in scored if y.random_mean == top)


def without_year(official: Sequence[Mapping[str, str]], year: int) -> Fraction | None:
    rest = [row for row in official if date.fromisoformat(row["decision_day"]).year != year]
    values, _days = _pairs(rest, "ana_random_diff")
    return _mean(values)


def candidate_stats(candidate: str, hukum: Sequence[Mapping[str, str]], tekrar: Sequence[Mapping[str, str]], *,
                    n_boot: int = bs.N_BOOT) -> CandidateStats:
    official = _included(hukum, "ana")
    variants = {name: variant_stats(hukum, candidate, name, n_boot=n_boot) for name in VARIANTS}
    years = year_stats(official)
    best = best_years(years)
    repeat_values, repeat_days = _pairs(_included(tekrar, "ana"), "ana_random_diff")
    return CandidateStats(
        candidate=candidate, counts=counts_of(hukum), n=len(official), n_m=variants["ana"].deposit.n,
        variants=variants, years=years, best_years=best,
        without_best=tuple((year, without_year(official, year)) for year in best),
        repeat_counts=counts_of(tekrar),
        repeat_random=bs.estimate(repeat_values, repeat_days, candidate, bs.RANDOM, n_boot=n_boot),
    )


# --- hüküm --------------------------------------------------------------------------------


def _gt(value: float | Fraction | None, bound: float) -> bool:
    return value is not None and value > bound


def _lt(value: float | None, bound: float) -> bool:
    return value is not None and value < bound


def year_share_ok(years: Sequence[YearStat]) -> bool:
    """Sayılan yılların en az %60'ında yıllık ortalama > 0; sayılan yıl yoksa sağlanmaz."""
    counted = [y for y in years if y.counted]
    if not counted:
        return False
    return sum(y.positive for y in counted) * 100 >= YEAR_SHARE_PCT * len(counted)


def without_best_ok(stats: CandidateStats) -> bool:
    return bool(stats.without_best) and all(_gt(mean, 0) for _year, mean in stats.without_best)


def data_reasons(stats: CandidateStats) -> list[str]:
    reasons = []
    if stats.n < MIN_RESULTS:
        reasons.append(f"resmi sonuç {stats.n} < {MIN_RESULTS}")
    if stats.n_m < MIN_RESULTS:
        reasons.append(f"mevduatı hesaplanabilen resmi sonuç {stats.n_m} < {MIN_RESULTS}")
    if stats.counts.break_exceeds:
        reasons.append(f"kırılma payı %{BREAK_SHARE_PCT}'i aşıyor ({stats.counts.broken}/{stats.counts.measurable})")
    return reasons


P1 = "1 rastgele aralığının alt ucu > 0"
P2 = "2 mevduat aralığının alt ucu > 0"
P3 = "3 sayılan yılların en az %60'ında yıllık rastgele farkı > 0"
P4 = "4 en iyi yıl çıkarılınca kalan rastgele farkı > 0"
P5 = "5 tekrar döneminde (2012-2020) rastgele farkı nokta tahmini > 0"


def pass_checks(stats: CandidateStats) -> dict[str, bool]:
    """§9 GEÇTİ 1-6."""
    main = stats.main
    checks = {
        P1: _gt(main.random.low, 0),
        P2: _gt(main.deposit.low, 0),
        P3: year_share_ok(stats.years),
        P4: without_best_ok(stats),
        P5: _gt(stats.repeat_random.mean, 0),
    }
    for name in SENSITIVITIES:
        v = stats.variants[name]
        checks[f"6 {name}: rastgele ve mevduat alt ucu > 0"] = _gt(v.random.low, 0) and _gt(v.deposit.low, 0)
    return checks


def fail_checks(stats: CandidateStats) -> dict[str, bool]:
    """§9 KALDI: biri yeter."""
    e = THRESHOLD[stats.candidate]
    return {
        f"rastgele aralığının üst ucu < +{e:.1f}".replace(".", ","): _lt(stats.main.random.high, e),
        "mevduat aralığının üst ucu < 0": _lt(stats.main.deposit.high, 0),
    }


def watch_checks(stats: CandidateStats) -> dict[str, bool]:
    """§9 İZLEMEYE DEĞER: GEÇTİ 1, 3, 4, 5 + mevduat nokta tahmini > 0 + D1-D3."""
    passed = pass_checks(stats)
    checks = {key: passed[key] for key in (P1, P3, P4, P5)}
    checks["mevduat farkı nokta tahmini > 0"] = _gt(stats.main.deposit.mean, 0)
    for name in SENSITIVITIES:
        v = stats.variants[name]
        checks[f"{name}: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0"] = (
            _gt(v.random.low, 0) and _gt(v.deposit.mean, 0)
        )
    return checks


def opens_next(stats: CandidateStats) -> list[str]:
    """§7: sıradaki adayın sınanması için eksik şartlar (boş liste: açar)."""
    missing = []
    if stats.n < MIN_RESULTS:
        missing.append(f"{stats.candidate} resmi sonuç {stats.n} < {MIN_RESULTS}")
    if stats.counts.break_exceeds:
        missing.append(f"{stats.candidate} kırılma payı %{BREAK_SHARE_PCT}'i aşıyor")
    if not _gt(stats.main.random.low, 0):
        missing.append(f"{stats.candidate} rastgele alt ucu > 0 değil")
    return missing


@dataclass(frozen=True)
class Decision:
    candidate: str
    verdict: str
    reasons: tuple[str, ...]
    tested: bool
    checks: dict[str, dict[str, bool]]
    """Bilgi: 'gecti', 'kaldi', 'izleme' şart tabloları."""


def decide(stats: CandidateStats, tested: bool, untested_reason: str = "") -> Decision:
    checks = {"gecti": pass_checks(stats), "kaldi": fail_checks(stats), "izleme": watch_checks(stats)}

    def made(verdict: str, reasons: list[str]) -> Decision:
        return Decision(stats.candidate, verdict, tuple(reasons), tested, checks)

    if not tested:
        return made(SINANMADI, [untested_reason or "sabit sıra kırıldı"])
    data = data_reasons(stats)
    if data:
        return made(KARARSIZ_VERI, data)
    if all(checks["gecti"].values()):
        return made(GECTI, ["GEÇTİ'nin 6 şartı da sağlandı"])
    failed = [name for name, ok in checks["kaldi"].items() if ok]
    if failed:
        return made(KALDI, failed)
    if all(checks["izleme"].values()):
        missing = [name for name, ok in checks["gecti"].items() if not ok]
        return made(IZLEMEYE_DEGER, ["İZLEMEYE DEĞER şartları sağlandı",
                                     *(f"GEÇTİ için eksik: {name}" for name in missing)])
    return made(KARARSIZ, [f"sağlanmadı: {name}" for name, ok in checks["izleme"].items() if not ok]
                + [f"GEÇTİ için eksik: {name}" for name, ok in checks["gecti"].items()
                   if not ok and name not in checks["izleme"]])


def decide_all(stats: Mapping[str, CandidateStats]) -> list[Decision]:
    """Sabit sıra K1 → K2 → K3; kırılınca kalanlar SINANMADI."""
    decisions = []
    broken_at: str | None = None
    previous: CandidateStats | None = None
    for candidate in CANDIDATES:
        current = stats[candidate]
        if broken_at is None and previous is not None:
            missing = opens_next(previous)
            if missing:
                broken_at = f"sıra {previous.candidate}'de kırıldı: " + "; ".join(missing)
        decisions.append(decide(current, broken_at is None, broken_at or ""))
        previous = current
    return decisions


def compute(rows_by_unit: Mapping[str, Sequence[Mapping[str, str]]], *,
            n_boot: int = bs.N_BOOT) -> tuple[dict[str, CandidateStats], list[Decision]]:
    """rows_by_unit: 'K1_hukum', 'K1_tekrar', ... → signals.csv satırları."""
    stats = {
        candidate: candidate_stats(candidate, rows_by_unit[unit_name(candidate, "hukum")],
                                   rows_by_unit[unit_name(candidate, "tekrar")], n_boot=n_boot)
        for candidate in CANDIDATES
    }
    return stats, decide_all(stats)


# --- verdict.json -------------------------------------------------------------------------


def _f(value: float | Fraction | None) -> str | None:
    return None if value is None else f"{float(value):.6f}"


def _estimate(value: bs.Estimate) -> dict:
    return {
        "n": value.n, "mean": _f(value.mean),
        "clusters": [
            {"cluster": c.cluster, "groups": c.groups, "low": _f(c.interval.low), "high": _f(c.interval.high)}
            for c in value.clusters
        ],
        "chosen": None if value.chosen is None else value.chosen.cluster,
        "low": _f(value.low), "high": _f(value.high),
    }


def _counts(value: Counts) -> dict:
    return {
        "secim": value.selections, "dusen": value.dropped, "sinyal": value.signals,
        "olculemez": value.unmeasurable, "olculebilir": value.measurable, "kirilma": value.broken,
        "sonuc": value.results, "kirilma_payi": _f(value.break_share), "kirilma_payi_asar": value.break_exceeds,
    }


def verdict_document(stats: Mapping[str, CandidateStats], decisions: Sequence[Decision]) -> dict:
    out = {}
    for decision in decisions:
        s = stats[decision.candidate]
        out[decision.candidate] = {
            "verdict": decision.verdict, "reasons": list(decision.reasons), "tested": decision.tested,
            "checks": decision.checks, "n": s.n, "n_m": s.n_m, "counts": _counts(s.counts),
            "variants": {
                name: {"included": v.included, "random": _estimate(v.random), "deposit": _estimate(v.deposit)}
                for name, v in s.variants.items()
            },
            "years": [
                {"year": y.year, "results": y.results, "random_n": y.random_n, "random_mean": _f(y.random_mean),
                 "counted": y.counted, "positive": y.positive}
                for y in s.years
            ],
            "best_years": list(s.best_years),
            "without_best": [{"year": year, "random_mean": _f(mean)} for year, mean in s.without_best],
            "repeat": {"counts": _counts(s.repeat_counts), "random": _estimate(s.repeat_random)},
        }
    return {"parameters": parameters(), "candidates": out}


def parameters() -> dict:
    return {
        "min_results": MIN_RESULTS, "min_year_results": MIN_YEAR_RESULTS, "year_share_pct": YEAR_SHARE_PCT,
        "break_share_pct": BREAK_SHARE_PCT, "threshold": {k: _f(v) for k, v in THRESHOLD.items()},
        "order": list(CANDIDATES), "sensitivities": list(SENSITIVITIES), "info": list(INFO),
        "bootstrap_seed": bs.SEED, "bootstrap_draws": bs.N_BOOT, "percentile_method": bs.METHOD,
        "percentiles": {k: list(v) for k, v in bs.LEVELS.items()}, "clusters": {k: list(v) for k, v in bs.CLUSTERS.items()},
        "value_digits": bs.v1.DIGITS, "file_digits": 6,
    }


def dumps(document: dict) -> str:
    return json.dumps(document, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
