"""Geriye dönük test hükmü (docs/BACKTEST.md §5-§8). Saf: yalnız birim CSV'lerini okur.

Sınıf başına (hisse, kripto; gümüş hükümsüz):
- Resmi sonuç: hüküm dönemindeki ölçülebilir sinyal (signals.csv measurable=1, period=hukum).
  50 ve yıl başına 10 sayımı resmi sonuçla yapılır (§7, metin aynen).
- Rastgele ölçütü: net − aynı gün rastgele ortalaması; ortalaması olmayan satır bu ölçütten
  düşer, düşen sayısı ve ölçütün n'i raporlanır.
- Mevduat ölçütü: net − net mevduat; hesaplanabilen < 50 ise mevduat "yetersiz".
- Güven aralığı: haftalık ve aylık kümeli bootstrap, geniş olan.
- Hüküm sırası: yetersiz → açıkça kötü → başarılı → kararsız.
- Duyarlılık: stopaj %0 (mevduat ölçütü alternatif stopajla) ve hissede sıçrama (tutma
  süresinde |günlük kapanış değişimi| > %10,5 olanlar hem sinyalden hem rastgeleden çıkar).
  Ana hükümden farklı hüküm veren duyarlılık (yetersiz dahil) → kararsız; ana hüküm yetersizse
  yetersiz kalır.
- Gümüş kesim kuralı (hisse): BIST hüküm biriminde gümüşün ilk 5 kesimini değiştirdiği günler,
  hisse sinyali çıkan günlerin %5'ini AŞARSA kararsız (yetersiz yetersiz kalır).

Hüküm yuvarlanmamış değerlerle verilir; verdict.json'a yazarken 6 haneye yuvarlanır.
Dosya deterministiktir (zaman damgası yok, sıralı anahtar, LF, UTF-8).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from src.backtest import bootstrap
from src.backtest.output import read_rows

MIN_RESULTS = 50
MIN_YEAR_RESULTS = 10
SILVER_SHARE_LIMIT = Decimal("5")  # yüzde; AŞARSA
JUMP_LIMIT_PCT = Decimal("10.5")
VERDICT_CLASSES = ("stock", "crypto")
CLASS_UNIT = {"stock": "bist_hukum", "crypto": "kripto_hukum"}

YETERSIZ = "yetersiz"
ACIKCA_KOTU = "acikca_kotu"
BASARILI = "basarili"
KARARSIZ = "kararsiz"
VERDICT_NAMES = {
    YETERSIZ: "yetersiz",
    ACIKCA_KOTU: "açıkça kötü",
    BASARILI: "başarılı",
    KARARSIZ: "kararsız",
}


def _dec(text: str | None) -> Decimal | None:
    if text is None or text == "":
        return None
    return Decimal(text)


@dataclass(frozen=True)
class Row:
    decision_day: date
    net: Decimal
    random_mean: Decimal | None
    random_mean_ex_jump: Decimal | None
    deposit: Decimal | None
    deposit_alt: Decimal | None
    max_change: Decimal | None

    @property
    def week(self) -> tuple[int, int]:
        iso = self.decision_day.isocalendar()
        return (iso.year, iso.week)

    @property
    def month(self) -> tuple[int, int]:
        return (self.decision_day.year, self.decision_day.month)


def official_rows(signals: list[dict[str, str]], asset_type: str) -> list[Row]:
    """Hüküm dönemindeki ölçülebilir sinyaller (resmi sonuç)."""
    rows = []
    for raw in signals:
        if raw["asset_type"] != asset_type or raw["period"] != "hukum" or raw["measurable"] != "1":
            continue
        net = _dec(raw["net_return_pct"])
        if net is None:
            continue
        rows.append(
            Row(
                decision_day=date.fromisoformat(raw["decision_day"]),
                net=net,
                random_mean=_dec(raw.get("random_mean_net_pct")),
                random_mean_ex_jump=_dec(raw.get("random_mean_net_pct_ex_jump")),
                deposit=_dec(raw.get("deposit_return_pct")),
                deposit_alt=_dec(raw.get("deposit_return_pct_alt")),
                max_change=_dec(raw.get("max_daily_close_change_pct")),
            )
        )
    return sorted(rows, key=lambda row: row.decision_day)


def without_jumps(rows: list[Row], limit: Decimal = JUMP_LIMIT_PCT) -> list[Row]:
    """Duyarlılık 2: |değişim| > sınır çıkar (tam sınır kalır). Değer mutlak (positions.py)."""
    return [row for row in rows if row.max_change is None or abs(row.max_change) <= limit]


@dataclass
class Metric:
    n: int
    mean: float | None = None
    weekly: bootstrap.Interval | None = None
    monthly: bootstrap.Interval | None = None
    used_name: str | None = None
    used: bootstrap.Interval | None = None


def metric(pairs: list[tuple[Row, Decimal]]) -> Metric:
    """pairs: (satır, ölçüt değeri). Aralıklar haftalık ve aylık kümeyle."""
    if not pairs:
        return Metric(n=0)
    values = [bootstrap.scaled(value) for _row, value in pairs]
    weekly = bootstrap.interval(values, [row.week for row, _ in pairs])
    monthly = bootstrap.interval(values, [row.month for row, _ in pairs])
    used_name, used = bootstrap.wider(weekly, monthly)
    return Metric(
        n=len(pairs), mean=bootstrap.point_mean(values), weekly=weekly, monthly=monthly,
        used_name=used_name, used=used,
    )


@dataclass
class YearStat:
    year: int
    results: int
    random_n: int
    random_mean: float | None
    counted: bool
    positive: bool


@dataclass
class Variant:
    """Bir hesap varyantı (ana ya da duyarlılık) ve onun hükmü."""

    name: str
    results: int
    random: Metric
    random_dropped: int
    deposit: Metric
    deposit_sufficient: bool
    years: list[YearStat]
    verdict: str
    reasons: list[str] = field(default_factory=list)


def year_stats(rows: list[Row], random_of) -> list[YearStat]:
    stats = []
    for year in sorted({row.decision_day.year for row in rows}):
        in_year = [row for row in rows if row.decision_day.year == year]
        values = [bootstrap.scaled(row.net - random_of(row)) for row in in_year if random_of(row) is not None]
        mean = bootstrap.point_mean(values) if values else None
        counted = len(in_year) >= MIN_YEAR_RESULTS
        stats.append(
            YearStat(year=year, results=len(in_year), random_n=len(values), random_mean=mean,
                     counted=counted, positive=mean is not None and mean > 0)
        )
    return stats


def base_verdict(
    results: int, random: Metric, deposit: Metric, deposit_sufficient: bool, years: list[YearStat]
) -> tuple[str, list[str]]:
    """§7 adım 1-4 ve mevduat kuralı. Sınırlar yuvarlanmamış."""
    if results < MIN_RESULTS:
        return YETERSIZ, [f"resmi sonuç {results} < {MIN_RESULTS}"]
    reasons: list[str] = []
    if random.used is not None and random.used.high < 0:
        reasons.append("rastgele ölçütünün üst sınırı 0'ın altında")
    if deposit_sufficient and deposit.used is not None and deposit.used.high < 0:
        reasons.append("mevduat ölçütünün üst sınırı 0'ın altında")
    if reasons:
        return ACIKCA_KOTU, reasons
    counted = [stat for stat in years if stat.counted]
    positive = sum(1 for stat in counted if stat.positive)
    checks = {
        "rastgele alt sınırı 0'ın üstünde": random.used is not None and random.used.low > 0,
        "mevduat yeterli ve alt sınırı 0'ın üstünde": deposit_sufficient
        and deposit.used is not None
        and deposit.used.low > 0,
        "sayılan yılların yarısından fazlasında pozitif": bool(counted) and 2 * positive > len(counted),
    }
    if all(checks.values()):
        return BASARILI, list(checks)
    return KARARSIZ, [f"sağlanmadı: {name}" for name, ok in checks.items() if not ok]


def variant(name: str, rows: list[Row], random_of, deposit_of) -> Variant:
    random_pairs = [(row, row.net - random_of(row)) for row in rows if random_of(row) is not None]
    deposit_pairs = [(row, row.net - deposit_of(row)) for row in rows if deposit_of(row) is not None]
    random = metric(random_pairs)
    deposit = metric(deposit_pairs)
    sufficient = len(deposit_pairs) >= MIN_RESULTS
    years = year_stats(rows, random_of)
    verdict, reasons = base_verdict(len(rows), random, deposit, sufficient, years)
    return Variant(
        name=name, results=len(rows), random=random, random_dropped=len(rows) - len(random_pairs),
        deposit=deposit, deposit_sufficient=sufficient, years=years, verdict=verdict,
        reasons=reasons,
    )


@dataclass(frozen=True)
class SilverShare:
    changed_days: int
    stock_signal_days: int

    @property
    def exceeds(self) -> bool:
        """changed / stock_days > %5, kesin karşılaştırma (tam sayıyla)."""
        if self.changed_days == 0:
            return False
        if self.stock_signal_days == 0:
            return True
        return Decimal(self.changed_days) * 100 > SILVER_SHARE_LIMIT * self.stock_signal_days

    @property
    def pct(self) -> float | None:
        if self.stock_signal_days == 0:
            return None
        return 100 * self.changed_days / self.stock_signal_days


def silver_share(days: list[dict[str, str]]) -> SilverShare:
    """BIST hüküm birimi days.csv: hisse satırlarında gümüş kesim değişimi ve sinyal günü."""
    stock = [row for row in days if row["asset_type"] == "stock"]
    changed = {row["decision_day"] for row in stock if row["silver_cut_changed"] == "1"}
    signal_days = {row["decision_day"] for row in stock if int(row["signals"] or 0) >= 1}
    return SilverShare(changed_days=len(changed), stock_signal_days=len(signal_days))


@dataclass
class ClassVerdict:
    asset_type: str
    verdict: str
    main: Variant
    sensitivities: list[Variant]
    silver: SilverShare | None
    reasons: list[str]


def class_verdict(asset_type: str, signals: list[dict[str, str]], days: list[dict[str, str]]) -> ClassVerdict:
    rows = official_rows(signals, asset_type)
    main = variant("ana", rows, lambda r: r.random_mean, lambda r: r.deposit)
    sensitivities = [variant("stopaj_0", rows, lambda r: r.random_mean, lambda r: r.deposit_alt)]
    if asset_type == "stock":
        sensitivities.append(
            variant("sicrama_10_5", without_jumps(rows), lambda r: r.random_mean_ex_jump, lambda r: r.deposit)
        )
    silver = silver_share(days) if asset_type == "stock" else None
    if main.verdict == YETERSIZ:
        return ClassVerdict(asset_type, YETERSIZ, main, sensitivities, silver, list(main.reasons))
    final, reasons = main.verdict, list(main.reasons)
    differing = [s.name for s in sensitivities if s.verdict != main.verdict]
    if differing:
        final = KARARSIZ
        reasons.append("ana hükümden farklı hüküm veren duyarlılık: " + ", ".join(differing))
    if silver is not None and silver.exceeds:
        final = KARARSIZ
        reasons.append("gümüşün kesimi değiştirdiği günler hisse sinyal günlerinin %5'ini aşıyor")
    return ClassVerdict(asset_type, final, main, sensitivities, silver, reasons)


# --- dosya ------------------------------------------------------------------------------


def _f(value: float | None) -> str | None:
    return None if value is None else f"{value:.6f}"


def _interval(value: bootstrap.Interval | None) -> dict | None:
    return None if value is None else {"low": _f(value.low), "high": _f(value.high)}


def _metric(value: Metric) -> dict:
    return {
        "n": value.n, "mean": _f(value.mean), "weekly": _interval(value.weekly),
        "monthly": _interval(value.monthly), "used": value.used_name, "used_interval": _interval(value.used),
    }


def _variant(value: Variant) -> dict:
    return {
        "name": value.name, "verdict": value.verdict, "reasons": value.reasons,
        "results": value.results, "random": _metric(value.random), "random_dropped": value.random_dropped,
        "deposit": _metric(value.deposit), "deposit_sufficient": value.deposit_sufficient,
        "years": [
            {"year": y.year, "results": y.results, "random_n": y.random_n, "random_mean": _f(y.random_mean),
             "counted": y.counted, "positive": y.positive}
            for y in value.years
        ],
    }


def verdict_document(verdicts: list[ClassVerdict]) -> dict:
    return {
        "parameters": parameters(),
        "classes": {
            v.asset_type: {
                "verdict": v.verdict, "reasons": v.reasons, "main": _variant(v.main),
                "sensitivities": [_variant(s) for s in v.sensitivities],
                "silver": None if v.silver is None else {
                    "changed_days": v.silver.changed_days, "stock_signal_days": v.silver.stock_signal_days,
                    "pct": _f(v.silver.pct), "exceeds": v.silver.exceeds,
                },
            }
            for v in verdicts
        },
        "silver": "hüküm verilmez (tek varlık, rastgele havuzu yok)",
    }


def parameters() -> dict:
    return {
        "min_results": MIN_RESULTS, "min_year_results": MIN_YEAR_RESULTS,
        "silver_share_limit_pct": format(SILVER_SHARE_LIMIT, "f"), "jump_limit_pct": format(JUMP_LIMIT_PCT, "f"),
        "bootstrap_seed": bootstrap.SEED, "bootstrap_draws": bootstrap.N_BOOT,
        "percentiles": list(bootstrap.PERCENTILES), "percentile_method": bootstrap.METHOD,
        "value_digits": bootstrap.DIGITS, "file_digits": 6,
        "cluster_mean": "çekilen kümelerdeki bütün gözlemlerin ortalaması",
    }


def dumps(document: dict) -> str:
    return json.dumps(document, sort_keys=True, ensure_ascii=False, indent=2) + "\n"


def compute(units: Path) -> tuple[list[ClassVerdict], str]:
    """units/<birim>/signals.csv ve days.csv → (hükümler, verdict.json metni)."""
    verdicts = []
    for asset_type in VERDICT_CLASSES:
        folder = units / CLASS_UNIT[asset_type]
        verdicts.append(
            class_verdict(asset_type, read_rows(folder / "signals.csv"), read_rows(folder / "days.csv"))
        )
    return verdicts, dumps(verdict_document(verdicts))
