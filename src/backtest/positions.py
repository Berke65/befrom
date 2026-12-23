"""Geriye dönük test: tek pozisyonun ölçümü (docs/BACKTEST.md §5, §8).

İkinci formül yok: ölçüm canlıdaki measure.measure_horizon, %0 stopajlı mevduat
measure.deposit_return_pct ile yapılır. Burada yalnız girdi dilimlenir (sonucu
değiştirmeden hızlandırmak için; tests/test_backtest_engine.py eşitliği sınar) ve
duyarlılık 2 için tutma süresindeki en büyük günlük kapanış değişimi hesaplanır.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from src.config import DEFAULT_FEE_RATES
from src.data.types import Candle
from src.evaluation.measure import (
    deposit_return_pct,
    final_horizon,
    measure_horizon,
    pct4,
    rate6,
)
from src.evaluation.outcomes import uses_calendar_days


@dataclass(frozen=True)
class Series:
    """Tarihe göre sıralı, tekrar etmeyen mum serisi ve tarih listesi (ikili arama için)."""

    candles: list[Candle]
    dates: list[date]

    @classmethod
    def of(cls, candles: list[Candle]) -> Series:
        ordered = sorted(candles, key=lambda candle: candle.date)
        dates = [candle.date for candle in ordered]
        if len(set(dates)) != len(dates):
            raise ValueError("seride tekrar eden tarih var")
        return cls(ordered, dates)

    def append(self, candle: Candle) -> None:
        if self.dates and candle.date <= self.dates[-1]:
            raise ValueError("mum tarih sırasıyla eklenmeli")
        self.candles.append(candle)
        self.dates.append(candle.date)


@dataclass(frozen=True)
class PositionResult:
    measurable: bool
    entry_date: date | None = None
    entry_price: Decimal | None = None
    exit_date: date | None = None
    exit_price: Decimal | None = None
    exit_reason: str | None = None
    net_return_pct: Decimal | None = None
    max_gain_pct: Decimal | None = None
    max_drawdown_pct: Decimal | None = None
    benchmark_return_pct: Decimal | None = None
    deposit_return_pct: Decimal | None = None
    """Ana stopajla (BACKTEST.md: %17,5)."""
    deposit_return_pct_alt: Decimal | None = None
    """Duyarlılık 1 stopajıyla (BACKTEST.md: %0)."""
    max_daily_close_change_pct: Decimal | None = None
    """Duyarlılık 2: D kapanışından çıkış gününe ardışık kapanışlar arası en büyük |değişim|."""


UNMEASURABLE = PositionResult(measurable=False)


def fee_for(asset_type: str) -> Decimal:
    """Canlıdaki fee_rate_for'un settings satırı yokken verdiği değer."""
    return rate6(DEFAULT_FEE_RATES[asset_type])


def _forward_slice(series: Series, asset_type: str, signal_date: date, horizon: int) -> list[Candle]:
    start = bisect_right(series.dates, signal_date)
    if uses_calendar_days(asset_type):
        stop = bisect_right(series.dates, signal_date + timedelta(days=horizon))
    else:
        stop = start + horizon
    return series.candles[start:stop]


def _benchmark_slice(benchmark: Series | None, entry: date, last: date) -> list[Candle]:
    if benchmark is None:
        return []
    start = max(0, bisect_left(benchmark.dates, entry) - 1)
    return benchmark.candles[start : bisect_right(benchmark.dates, last)]


def _max_close_change(series: Series, signal_date: date, exit_date: date) -> Decimal | None:
    start = bisect_right(series.dates, signal_date) - 1
    stop = bisect_right(series.dates, exit_date)
    closes = [candle.close for candle in series.candles[max(0, start) : stop]]
    changes = [
        abs(current / previous - 1) * 100
        for previous, current in zip(closes, closes[1:], strict=False)
        if previous > 0
    ]
    return pct4(max(changes)) if changes else None


def measure_position(
    *,
    asset_type: str,
    series: Series,
    signal_date: date,
    stop: Decimal,
    quantity: Decimal,
    benchmark: Series | None,
    rates: list[tuple[date, Decimal]],
    withholding: Decimal,
    withholding_alt: Decimal,
) -> PositionResult:
    """Resmi ufukta (canlıdaki final_horizon) tek ölçüm; ölçülemiyorsa UNMEASURABLE."""
    horizon = final_horizon(asset_type)
    forward = _forward_slice(series, asset_type, signal_date, horizon)
    if not forward:
        return UNMEASURABLE
    result = measure_horizon(
        asset_type=asset_type,
        signal_date=signal_date,
        stop=stop,
        quantity=quantity,
        candles=forward,
        horizon=horizon,
        benchmark=_benchmark_slice(benchmark, forward[0].date, forward[-1].date),
        fee=fee_for(asset_type),
        rates=rates,
        withholding=withholding,
    )
    if result is None:
        return UNMEASURABLE
    alt = deposit_return_pct(rates, withholding_alt, result.entry_date, result.exit_date)
    return PositionResult(
        measurable=True,
        entry_date=result.entry_date,
        entry_price=result.entry_price,
        exit_date=result.exit_date,
        exit_price=result.exit_price,
        exit_reason=result.exit_reason,
        net_return_pct=result.net_return_pct,
        max_gain_pct=result.max_gain_pct,
        max_drawdown_pct=result.max_drawdown_pct,
        benchmark_return_pct=result.benchmark_return_pct,
        deposit_return_pct=result.deposit_return_pct,
        deposit_return_pct_alt=None if alt is None else pct4(alt),
        max_daily_close_change_pct=_max_close_change(series, signal_date, result.exit_date),
    )
