"""v2 motoru: kararlar bir kez, K1/K2/K3 ayrı ölçüm (docs/BACKTEST_V2.md §3.4-3.8, §5, §8).

- Kararlar: birimlerin karar günlerinin birleşimi için rules.decide_day her gün BİR kez
  çağrılır (havuz, rejim ve üç adayın seçimi aynı kararda). Karar günleri birbirinden
  bağımsızdır (tekrar kuralı yok, durum taşınmaz).
- Ölçüm: measure.measure (canlı measure_horizon). Aynı (sembol, gün, stop, ufuk) bir kez
  ölçülür; sinyal ve rastgele aynı önbelleği kullanır.
- Rastgele: canlı pick_random, tohum v1 draw_seed ile "befrom-v2-20261229-{i}", i = 0..999;
  aynı havuz (sinyal hisseleri dahil), o günün kaydedilen sinyal sayısı kadar. Adet ya da
  harcama 0 olan seçim düşer (sinyaldeki gibi). Stop sinyaldeki gibi 8 haneye yuvarlanır;
  K3'te stop 0 ve ufuk 60.
- Duyarlılıklar (D1, D2, D3, B1) sinyale ve rastgeleye aynı Variant kuralıyla uygulanır.
- Düşen, ölçülemeyen ve tutma kırılması yüzünden çıkan sinyaller ayrı sayılır.

Saf hesap: saat okumaz, veritabanına ve ağa dokunmaz, log ve çıktı yazmaz (v1 quiet_logs).
Bootstrap, hüküm, rapor, kilit ve workflow D3-D4'te.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from src.backtest.engine import quiet_logs
from src.backtest.positions import Series
from src.backtest.randoms import draw_seed
from src.backtest.v2 import rules
from src.backtest.v2.measure import (
    BREAK_LIMIT,
    BY_NAME,
    D3_LIMIT,
    FEE,
    SLIP_FEE,
    VARIANTS,
    WITHHOLDING,
    WITHHOLDING_D1,
    Measured,
    RateBook,
    Variant,
    measure,
)
from src.config import MEASURE_VERSION
from src.db.models import Asset
from src.db.repository import asset_type_value
from src.jobs.runner import _price  # canlı kayıt yuvarlaması (8 hane, yarım yukarı)
from src.portfolio.budget import _money  # canlı allocate'in harcama yuvarlaması (kuruş, aşağı)
from src.portfolio.random_book import pick_random

PREFIX = "befrom-v2-20261229"
DRAWS = 1000
MODES: dict[str, tuple[bool, int]] = {"K1": (True, 20), "K2": (True, 20), "K3": (False, 60)}
"""Aday → (stop var mı, ufuk seans)."""
ZERO = Decimal("0")


@dataclass(frozen=True)
class Unit:
    name: str
    candidate: str
    period: str
    """'hukum' ya da 'tekrar'."""
    start: date
    end: date


UNITS: tuple[Unit, ...] = (
    Unit("K1_hukum", "K1", "hukum", *rules.HUKUM),
    Unit("K2_hukum", "K2", "hukum", *rules.HUKUM),
    Unit("K3_hukum", "K3", "hukum", rules.HUKUM[0], rules.K3_LAST_DAY),
    Unit("K1_tekrar", "K1", "tekrar", *rules.TEKRAR),
    Unit("K2_tekrar", "K2", "tekrar", *rules.TEKRAR),
    Unit("K3_tekrar", "K3", "tekrar", *rules.TEKRAR),
)


# --- rastgele -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Position:
    symbol: str
    stop: Decimal
    quantity: Decimal
    dropped: bool


@dataclass(frozen=True)
class RandomDay:
    day: date
    count: int
    draws: int
    with_stop: bool
    horizon: int
    values: tuple[tuple[str, int, Decimal | None], ...]
    """Varyant başına (ad, kullanılan tekrar, R_D). R_D: pozisyonu kalan tekrarların ortalaması."""

    def used(self, variant: str) -> int:
        return next(used for name, used, _mean in self.values if name == variant)

    def mean(self, variant: str) -> Decimal | None:
        return next(mean for name, _used, mean in self.values if name == variant)


@dataclass(frozen=True)
class PoolRecord:
    """Rastgele tekrarlarda seçilen (gün, sembol, stop): randoms.csv."""

    day: date
    symbol: str
    stop: Decimal
    quantity: Decimal
    dropped: bool
    times_picked: int
    measured: Measured | None

    @property
    def measurable(self) -> bool:
        return self.measured is not None and self.measured.measurable

    @property
    def exit_reason(self) -> str | None:
        return None if self.measured is None else self.measured.exit_reason


def _mean(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    return sum(values, ZERO) / Decimal(len(values))


# --- sinyal -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Metric:
    included: bool
    """Ölçülebilir ve bu varyantın tutma dışlamasından geçti."""
    random_mean: Decimal | None
    random_diff: Decimal | None
    deposit_diff: Decimal | None


@dataclass(frozen=True)
class SignalRecord:
    unit: str
    candidate: str
    period: str
    decision_day: date
    symbol: str
    rs: Decimal
    price: Decimal
    stop: Decimal
    quantity: Decimal
    status: str
    """'dusen' (adet/harcama 0), 'olculemez', 'kirilma' (ana %20 dışlaması) ya da 'sonuc'."""
    measured: Measured | None
    random: RandomDay | None

    def metric(self, variant: str | Variant) -> Metric:
        chosen = BY_NAME[variant] if isinstance(variant, str) else variant
        m = self.measured
        if m is None or not m.kept(chosen):
            mean = None if self.random is None else self.random.mean(chosen.name)
            return Metric(False, mean, None, None)
        net = m.net_for(chosen)
        mean = None if self.random is None else self.random.mean(chosen.name)
        deposit = m.deposit_for(chosen)
        return Metric(
            included=True,
            random_mean=mean,
            random_diff=None if mean is None or net is None else net - mean,
            deposit_diff=None if deposit is None or net is None else net - deposit,
        )


@dataclass(frozen=True)
class DayRecord:
    unit: str
    decision_day: date
    pool: int
    excluded: dict[str, int]
    regime_blocked: bool
    picks: int
    signals: int
    dropped: int
    random_count: int


@dataclass
class UnitResult:
    unit: Unit
    signals: list[SignalRecord]
    days: list[DayRecord]
    randoms: list[PoolRecord]
    counts: dict
    manifest: dict


@dataclass
class Result:
    decisions: dict[date, rules.DayDecision]
    units: dict[str, UnitResult] = field(default_factory=dict)


# --- motor --------------------------------------------------------------------------------


class Engine:
    def __init__(
        self,
        assets: list[Asset],
        series: Mapping[str, Series],
        rates: list[tuple[date, Decimal]],
        *,
        units: tuple[Unit, ...] = UNITS,
        draws: int = DRAWS,
        prefix: str = PREFIX,
    ) -> None:
        for unit in units:
            if unit.candidate not in MODES:
                raise ValueError("bilinmeyen aday")
        self.assets = sorted(assets, key=lambda asset: asset.symbol)
        self.series = dict(sorted(series.items()))
        self.rates = RateBook.of(rates)
        self.units = units
        self.draws = draws
        self.prefix = prefix
        self._measured: dict[tuple[str, date, Decimal, int], Measured] = {}
        self._draws: dict[tuple[date, int], tuple[tuple[Position, ...], ...]] = {}
        self._randoms: dict[tuple[date, int, bool, int], tuple[RandomDay, list[PoolRecord]]] = {}

    # --- kararlar ---------------------------------------------------------------------

    def decision_days(self) -> list[date]:
        return sorted({day for unit in self.units for day in rules.decision_days(unit.start, unit.end)})

    def decide(self) -> dict[date, rules.DayDecision]:
        return {day: rules.decide_day(self.assets, self.series, day) for day in self.decision_days()}

    # --- ölçüm ------------------------------------------------------------------------

    def measured(self, symbol: str, day: date, stop: Decimal, horizon: int) -> Measured:
        key = (symbol, day, stop, horizon)
        if key not in self._measured:
            self._measured[key] = measure(
                series=self.series[symbol],
                signal_date=day,
                stop=stop,
                horizon=horizon,
                benchmark=self.series.get(rules.INDEX_SYMBOL),
                rates=self.rates,
            )
        return self._measured[key]

    def draw_positions(self, decision: rules.DayDecision, count: int) -> tuple[tuple[Position, ...], ...]:
        """Tekrar başına seçilen pozisyonlar (canlı pick_random). Stop burada 2×ATR (yuvarlanmış)."""
        key = (decision.day, count)
        if key in self._draws:
            return self._draws[key]
        eligible = [entry.eligible for entry in decision.pool]
        prices = {entry.symbol: entry.price for entry in decision.pool}
        draws = []
        for index in range(self.draws):
            states = pick_random(draw_seed(self.prefix, index), rules.BUDGET,
                                 {(rules.STOCK, decision.day): count}, set(), eligible, [])
            positions = []
            for state in states:
                quantity = _price(state.quantity)
                spent = _money(state.quantity * prices[state.symbol])
                positions.append(Position(state.symbol, _price(state.stop_price), quantity,
                                          dropped=quantity <= 0 or spent <= 0))
            draws.append(tuple(positions))
        self._draws[key] = tuple(draws)
        return self._draws[key]

    def random_day(self, decision: rules.DayDecision, count: int, candidate: str) -> tuple[RandomDay, list[PoolRecord]]:
        with_stop, horizon = MODES[candidate]
        key = (decision.day, count, with_stop, horizon)
        if key in self._randoms:
            return self._randoms[key]
        per_draw: dict[str, list[Decimal]] = {variant.name: [] for variant in VARIANTS}
        picked: dict[tuple[str, Decimal], list] = {}
        for positions in self.draw_positions(decision, count):
            nets: dict[str, list[Decimal]] = {variant.name: [] for variant in VARIANTS}
            for position in positions:
                stop = position.stop if with_stop else ZERO
                slot = picked.setdefault((position.symbol, stop), [position, 0, None])
                slot[1] += 1
                if position.dropped:
                    continue
                result = self.measured(position.symbol, decision.day, stop, horizon)
                slot[2] = result
                for variant in VARIANTS:
                    if result.kept(variant):
                        value = result.net_for(variant)
                        if value is not None:
                            nets[variant.name].append(value)
            for variant in VARIANTS:
                mean = _mean(nets[variant.name])
                if mean is not None:
                    per_draw[variant.name].append(mean)
        summary = RandomDay(
            day=decision.day, count=count, draws=self.draws, with_stop=with_stop, horizon=horizon,
            values=tuple((v.name, len(per_draw[v.name]), _mean(per_draw[v.name])) for v in VARIANTS),
        )
        pool = [
            PoolRecord(day=decision.day, symbol=symbol, stop=stop, quantity=position.quantity,
                       dropped=position.dropped, times_picked=times, measured=result)
            for (symbol, stop), (position, times, result) in sorted(picked.items(), key=lambda item: item[0])
        ]
        self._randoms[key] = (summary, pool)
        return self._randoms[key]

    # --- birim ------------------------------------------------------------------------

    def unit_result(self, unit: Unit, decisions: dict[date, rules.DayDecision]) -> UnitResult:
        with_stop, horizon = MODES[unit.candidate]
        signals: list[SignalRecord] = []
        days: list[DayRecord] = []
        pool: list[PoolRecord] = []
        for day in rules.decision_days(unit.start, unit.end):
            decision = decisions[day]
            selection = decision.selections[unit.candidate]
            kept = selection.signals
            random = None
            if kept:
                random, picked = self.random_day(decision, len(kept), unit.candidate)
                pool.extend(picked)
            for pick in selection.picks:
                if pick.dropped:
                    status, measured, attached = "dusen", None, None
                else:
                    measured = self.measured(pick.symbol, day, pick.stop, horizon)
                    attached = random
                    if not measured.measurable:
                        status = "olculemez"
                    elif not measured.kept(BY_NAME["ana"]):
                        status = "kirilma"
                    else:
                        status = "sonuc"
                signals.append(SignalRecord(
                    unit=unit.name, candidate=unit.candidate, period=unit.period, decision_day=day,
                    symbol=pick.symbol, rs=pick.rs, price=pick.price, stop=pick.stop, quantity=pick.quantity,
                    status=status, measured=measured, random=attached,
                ))
            excluded: dict[str, int] = {}
            for reason in decision.excluded.values():
                excluded[reason] = excluded.get(reason, 0) + 1
            days.append(DayRecord(
                unit=unit.name, decision_day=day, pool=len(decision.pool), excluded=dict(sorted(excluded.items())),
                regime_blocked=bool(decision.regime is not None and decision.regime.blocks),
                picks=len(selection.picks), signals=len(kept), dropped=len(selection.dropped),
                random_count=len(kept),
            ))
        counts = unit_counts(unit, signals, days)
        return UnitResult(unit=unit, signals=signals, days=days, randoms=pool, counts=counts,
                          manifest=self.manifest(unit, counts))

    def run(self) -> Result:
        with quiet_logs():
            decisions = self.decide()
            result = Result(decisions=decisions)
            for unit in self.units:
                result.units[unit.name] = self.unit_result(unit, decisions)
        return result

    def manifest(self, unit: Unit, counts: dict) -> dict:
        with_stop, horizon = MODES[unit.candidate]
        return {
            "unit": unit.name,
            "candidate": unit.candidate,
            "period": unit.period,
            "start": unit.start.isoformat(),
            "end": unit.end.isoformat(),
            "with_stop": with_stop,
            "horizon": horizon,
            "top_n": rules.TOP_N,
            "budget": format(rules.BUDGET, "f"),
            "draws": self.draws,
            "random_prefix": self.prefix,
            "fee": format(FEE, "f"),
            "slip_fee": format(SLIP_FEE, "f"),
            "withholding": format(WITHHOLDING, "f"),
            "withholding_d1": format(WITHHOLDING_D1, "f"),
            "break_limit": format(BREAK_LIMIT, "f"),
            "d3_limit": format(D3_LIMIT, "f"),
            "variants": [v.name for v in VARIANTS],
            "measure_version": MEASURE_VERSION,
            "assets": [asset.symbol for asset in self.assets if asset_type_value(asset.asset_type) == rules.STOCK],
            "counts": counts,
        }


def unit_counts(unit: Unit, signals: list[SignalRecord], days: list[DayRecord]) -> dict:
    """§11 sayımları. Kırılma payı = kırılma / ölçülebilir (ana hesap)."""
    dropped = sum(row.status == "dusen" for row in signals)
    unmeasurable = sum(row.status == "olculemez" for row in signals)
    broken = sum(row.status == "kirilma" for row in signals)
    measurable = sum(row.status in ("kirilma", "sonuc") for row in signals)
    variants = {}
    for variant in VARIANTS:
        included = [row for row in signals if row.metric(variant).included]
        variants[variant.name] = {
            "dahil": len(included),
            "rastgele_olculu": sum(row.metric(variant).random_diff is not None for row in included),
            "rastgele_disi": sum(row.metric(variant).random_mean is None for row in included),
            "mevduat_olculu": sum(row.metric(variant).deposit_diff is not None for row in included),
            "mevduat_disi": sum(row.metric(variant).deposit_diff is None for row in included),
        }
    return {
        "karar_gunu": len(days),
        "rejim_kapali_hafta": sum(day.regime_blocked for day in days) if unit.candidate == "K2" else None,
        "secim": len(signals),
        "dusen": dropped,
        "sinyal": len(signals) - dropped,
        "olculemez": unmeasurable,
        "olculebilir": measurable,
        "kirilma": broken,
        "kirilma_payi": None if measurable == 0 else format(Decimal(broken) / Decimal(measurable), "f"),
        "variants": variants,
    }
