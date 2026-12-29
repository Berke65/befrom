"""v2 motor testleri için sentetik piyasa (gerçek veri YOK).

İki tür seri:
- flat_*: elle kurulmuş, sabit fiyatlı seri (high = p + 0,5, low = p − 0,5). Sabit seride
  ATR(14) tam 1,0 çıkar; stop = p − 2 tam olur. Elle hesaplanan örnekler bunu kullanır.
- random_market: sabit tohumlu rastgele yürüyüş (açılış boşluklu), XU100 ve haftalık mevduat.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from decimal import Decimal

from src.backtest.positions import Series
from src.data.types import Candle
from src.db.models import Asset, AssetType
from src.validation.calendar import is_session_day

INDEX = "XU100.IS"
_Q = Decimal("0.0001")
HALF = Decimal("0.5")


def q4(value: float | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(_Q)


def sessions_until(day: date, count: int) -> list[date]:
    """day dahil, geriye doğru count seans (artan sırada)."""
    days: list[date] = []
    current = day
    while len(days) < count:
        if is_session_day(current):
            days.append(current)
        current -= timedelta(days=1)
    return sorted(days)


def sessions_after(day: date, count: int) -> list[date]:
    days: list[date] = []
    current = day + timedelta(days=1)
    while len(days) < count:
        if is_session_day(current):
            days.append(current)
        current += timedelta(days=1)
    return days


def sessions_between(start: date, end: date) -> list[date]:
    days, current = [], start
    while current <= end:
        if is_session_day(current):
            days.append(current)
        current += timedelta(days=1)
    return days


def bar(day: date, close: Decimal | str | int, *, open_: Decimal | str | int | None = None,
        high: Decimal | str | int | None = None, low: Decimal | str | int | None = None) -> Candle:
    close = Decimal(str(close))
    open_ = close if open_ is None else Decimal(str(open_))
    high = max(open_, close) + HALF if high is None else Decimal(str(high))
    low = min(open_, close) - HALF if low is None else Decimal(str(low))
    return Candle(date=day, open=open_, high=high, low=low, close=close, volume=Decimal("1000"), source="yahoo")


def stock(index: int, symbol: str) -> Asset:
    return Asset(id=index + 1, symbol=symbol, name=symbol, asset_type=AssetType.stock)


def flat_history(day: date, price: Decimal | str | int = 100, bars: int = 300) -> list[Candle]:
    return [bar(d, price) for d in sessions_until(day, bars)]


def forward_path(day: date, spec: dict[int, Candle | Callable[[date], Candle]], *, count: int,
                 default: Callable[[int, date], Candle]) -> list[Candle]:
    """D'den sonraki count seans; spec[k] (1 tabanlı) o mumu verir, yoksa default(k, gün)."""
    out = []
    for k, d in enumerate(sessions_after(day, count), start=1):
        item = spec.get(k)
        out.append(item(d) if callable(item) else item if item is not None else default(k, d))
    return out


def weekly_rates(start: date, end: date, value: str | Decimal = "40",
                 skip: Iterable[tuple[date, date]] = ()) -> list[tuple[date, Decimal]]:
    """Her cuma brüt oran; skip aralıklarında (uçlar dahil) yayın yok."""
    gaps = list(skip)
    rates, current = [], start
    while current <= end:
        if current.weekday() == 4 and not any(a <= current <= b for a, b in gaps):
            rates.append((current, Decimal(str(value))))
        current += timedelta(days=1)
    return rates


def random_walk(rng: random.Random, days: list[date], *, start: float, drift: float = 0.0003,
                sigma: float = 0.018, jumps: dict[date, float] | None = None) -> list[Candle]:
    jumps = jumps or {}
    candles, previous = [], start
    for day in days:
        factor = jumps.get(day, 1.0)
        open_ = previous * (1 + rng.gauss(0, sigma * 0.35)) * factor
        close = open_ * (1 + rng.gauss(drift, sigma))
        high = max(open_, close) * (1 + abs(rng.gauss(0, sigma * 0.3)))
        low = min(open_, close) * (1 - abs(rng.gauss(0, sigma * 0.3)))
        candles.append(Candle(date=day, open=q4(open_), high=q4(high), low=q4(low), close=q4(close),
                              volume=q4(1000 * rng.lognormvariate(0, 0.5)), source="yahoo"))
        previous = float(q4(close))
    return candles


def random_market(seed: int, stocks: int, start: date, end: date, *,
                  jumps: dict[str, dict[date, float]] | None = None,
                  index_drift: float = 0.0002) -> tuple[list[Asset], dict[str, Series]]:
    rng = random.Random(seed)
    days = sessions_between(start, end)
    assets = [stock(i, f"S{i:02d}.IS") for i in range(stocks)]
    series = {
        asset.symbol: Series.of(random_walk(rng, days, start=50 + 100 * rng.random(),
                                            jumps=(jumps or {}).get(asset.symbol)))
        for asset in assets
    }
    series[INDEX] = Series.of(random_walk(rng, days, start=8000.0, drift=index_drift, sigma=0.01))
    return assets, series
