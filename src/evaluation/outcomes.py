"""Vadesi dolan sinyallerin getiri, tepe ve dip ölçümü.

Hisse ve gümüş ufku işlem günüdür (sonraki mum sayısı).
Kripto ufku takvim günüdür. Başarı: getiri pozitif ve kıyas getirisinden yüksek.
BTC sinyali kendi getirisiyle kıyaslanır; eşitlikte başarılı sayılmaz.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from src.config import COMMODITY_HORIZONS, CRYPTO_HORIZONS, STOCK_HORIZONS
from src.data.types import Candle


@dataclass(frozen=True)
class OutcomeDraft:
    horizon_days: int
    horizon_date: date
    price_at_horizon: Decimal
    return_pct: Decimal
    max_gain_pct: Decimal
    max_drawdown_pct: Decimal
    benchmark_return_pct: Decimal | None
    is_success: bool


def horizons_for(asset_type: str) -> tuple[int, ...]:
    if asset_type == "crypto":
        return CRYPTO_HORIZONS
    if asset_type == "commodity":
        return COMMODITY_HORIZONS
    return STOCK_HORIZONS


def uses_calendar_days(asset_type: str) -> bool:
    return asset_type == "crypto"


def select_window(
    candles: list[Candle],
    signal_date: date,
    horizon: int,
    *,
    calendar: bool,
    today: date,
) -> list[Candle] | None:
    if calendar:
        target = signal_date + timedelta(days=horizon)
        if today < target:
            return None
        window = [candle for candle in candles if signal_date < candle.date <= target]
        return window or None
    forward = [candle for candle in candles if candle.date > signal_date]
    if len(forward) < horizon:
        return None
    return forward[:horizon]


def close_on_or_before(candles: list[Candle], day: date) -> Decimal | None:
    prior = [candle.close for candle in candles if candle.date <= day]
    if not prior:
        return None
    return prior[-1]


def _percent(entry: Decimal, price: Decimal) -> Decimal:
    return (price / entry - Decimal("1")) * Decimal("100")


def measure(
    entry: Decimal,
    window: list[Candle],
    benchmark: list[Candle],
    signal_date: date,
    horizon_days: int,
) -> OutcomeDraft | None:
    if not window or entry <= 0:
        return None
    last = window[-1]
    highest = max(candle.high for candle in window)
    lowest = min(candle.low for candle in window)
    return_pct = _percent(entry, last.close)
    max_gain_pct = _percent(entry, highest)
    max_drawdown_pct = _percent(entry, lowest)

    bench_entry = close_on_or_before(benchmark, signal_date)
    bench_exit = close_on_or_before(benchmark, last.date)
    benchmark_return: Decimal | None = None
    if bench_entry is not None and bench_exit is not None and bench_entry > 0:
        benchmark_return = _percent(bench_entry, bench_exit)

    # Kıyas eşitse (örneğin BTC'nin kendisi) başarılı sayılmaz.
    is_success = return_pct > 0 and benchmark_return is not None and return_pct > benchmark_return
    return OutcomeDraft(
        horizon_days=horizon_days,
        horizon_date=last.date,
        price_at_horizon=last.close,
        return_pct=return_pct,
        max_gain_pct=max_gain_pct,
        max_drawdown_pct=max_drawdown_pct,
        benchmark_return_pct=benchmark_return,
        is_success=is_success,
    )
