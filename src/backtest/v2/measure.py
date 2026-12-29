"""v2 ölçümü: tek pozisyon (docs/BACKTEST_V2.md §3.4, §3.5, §8).

İkinci formül yok: giriş, çıkış (gap, stop, ufuk), net getiri, kıyas ve mevduat canlı
src.evaluation.measure.measure_horizon ile; D1 mevduatı canlı deposit_return_pct ile;
tutma kırılmasında günlük değişim canlı quality._change ile (karar anındaki %20 kırılma
tanımı) hesaplanır. Burada yalnız girdi dilimlenir (sonucu değiştirmeden hızlandırmak için;
tests/test_v2_engine.py tam listeyle eşitliği sınar) ve duyarlılıklar (§8) tanımlanır.

- Ana hesap: c = 0,002, stopaj %17,5, |kapanış değişimi| > %20 olan pozisyon dışlanır.
- D1: mevduat stopajı %0. D2: c = 0,0045 (mevduat değişmez). D3: > %10,5 dışlanır.
  B1: %20 dışlaması yok (yalnız bilgi).
- Kırılma karşılaştırması yuvarlanmamış değerle yapılır (ön kayıt yuvarlama yazmaz).
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from src.backtest.positions import Series, _benchmark_slice, _forward_slice, fee_for
from src.config import STOCK_BREAK_LIMIT
from src.evaluation.measure import (
    DEPOSIT_RATE_MAX_AGE_DAYS,
    deposit_return_pct,
    measure_horizon,
    pct4,
)
from src.validation.quality import _change

STOCK = "stock"
FEE = fee_for(STOCK)
"""Hisse tek yön komisyon (canlı varsayılan): 0,002."""
SLIP_FEE = Decimal("0.0045")
"""D2: komisyon 0,002 + kayma 0,0025, tek yön."""
WITHHOLDING = Decimal("0.175")
WITHHOLDING_D1 = Decimal("0")
BREAK_LIMIT = STOCK_BREAK_LIMIT
"""Tutma süresinde |ardışık kapanış değişimi| bunu AŞARSA pozisyon çıkar (oran: 0,20)."""
D3_LIMIT = Decimal("0.105")
_ONE = Decimal("1")


@dataclass(frozen=True)
class Variant:
    name: str
    slip: bool
    """Net getiri D2 komisyonuyla."""
    d1: bool
    """Mevduat %0 stopajla."""
    limit: Decimal | None
    """Tutma süresinde izin verilen en büyük |değişim| (oran); None: dışlama yok."""


VARIANTS: tuple[Variant, ...] = (
    Variant("ana", slip=False, d1=False, limit=BREAK_LIMIT),
    Variant("D1", slip=False, d1=True, limit=BREAK_LIMIT),
    Variant("D2", slip=True, d1=False, limit=BREAK_LIMIT),
    Variant("D3", slip=False, d1=False, limit=min(D3_LIMIT, BREAK_LIMIT)),
    Variant("B1", slip=False, d1=False, limit=None),
)
BY_NAME = {variant.name: variant for variant in VARIANTS}


@dataclass(frozen=True)
class RateBook:
    """Tarihe göre sıralı haftalık brüt oranlar (canlı deposit_return_pct'in sırasıyla)."""

    rates: tuple[tuple[date, Decimal], ...]
    dates: tuple[date, ...]

    @classmethod
    def of(cls, rates: list[tuple[date, Decimal]]) -> RateBook:
        ordered = tuple(sorted(rates, key=lambda item: item[0]))
        return cls(ordered, tuple(item[0] for item in ordered))

    def between(self, start: date, end: date) -> list[tuple[date, Decimal]]:
        """[start − 21 gün, end] gözlemleri. deposit_return_pct(start, end) için tam listeyle
        aynı sonucu verir: start'tan önceki ve 21 günden eski gözlem hiçbir günde kullanılamaz."""
        low = bisect_left(self.dates, start - timedelta(days=DEPOSIT_RATE_MAX_AGE_DAYS))
        high = bisect_right(self.dates, end)
        return list(self.rates[low:high])


@dataclass(frozen=True)
class Measured:
    measurable: bool
    entry_date: date | None = None
    entry_price: Decimal | None = None
    exit_date: date | None = None
    exit_price: Decimal | None = None
    exit_reason: str | None = None
    net: Decimal | None = None
    """Net getiri (%), c = 0,002, 4 hane (canlı measure_horizon)."""
    net_slip: Decimal | None = None
    """D2: c = 0,0045."""
    max_gain: Decimal | None = None
    max_drawdown: Decimal | None = None
    benchmark: Decimal | None = None
    """XU100, komisyonsuz (yalnız bilgi)."""
    deposit: Decimal | None = None
    """Net mevduat (%), stopaj %17,5; hesaplanamazsa None."""
    deposit_d1: Decimal | None = None
    """D1: stopaj %0."""
    max_change: Decimal | None = None
    """D kapanışından çıkış günü kapanışına en büyük |ardışık kapanış değişimi| (oran, yuvarlanmaz)."""

    def kept(self, variant: Variant) -> bool:
        """Ölçülebilir ve tutma kırılması yüzünden dışlanmamış."""
        if not self.measurable:
            return False
        if variant.limit is None or self.max_change is None:
            return True
        return self.max_change <= variant.limit

    def net_for(self, variant: Variant) -> Decimal | None:
        return self.net_slip if variant.slip else self.net

    def deposit_for(self, variant: Variant) -> Decimal | None:
        return self.deposit_d1 if variant.d1 else self.deposit


UNMEASURABLE = Measured(measurable=False)


def max_close_change(series: Series, signal_date: date, exit_date: date) -> Decimal | None:
    """D mumundan çıkış mumuna ardışık kapanışlar; değişim canlı kırılma tanımıyla (_change)."""
    start = max(0, bisect_right(series.dates, signal_date) - 1)
    stop = bisect_right(series.dates, exit_date)
    candles = series.candles[start:stop]
    changes = [
        abs(change)
        for previous, current in zip(candles, candles[1:], strict=False)
        if (change := _change(previous, current)) is not None
    ]
    return max(changes) if changes else None


def measure(
    *,
    series: Series,
    signal_date: date,
    stop: Decimal,
    horizon: int,
    benchmark: Series | None,
    rates: RateBook,
) -> Measured:
    """Tek pozisyon, ufuk horizon seans (K1/K2: 20, K3: 60). Getiri adetten bağımsızdır."""
    forward = _forward_slice(series, STOCK, signal_date, horizon)
    if not forward:
        return UNMEASURABLE
    window = rates.between(forward[0].date, forward[-1].date)
    bench = _benchmark_slice(benchmark, forward[0].date, forward[-1].date)
    common = dict(asset_type=STOCK, signal_date=signal_date, stop=stop, quantity=_ONE, candles=forward,
                  horizon=horizon, benchmark=bench, withholding=WITHHOLDING)
    main = measure_horizon(fee=FEE, rates=window, **common)
    if main is None:
        return UNMEASURABLE
    slip = measure_horizon(fee=SLIP_FEE, rates=[], **common)
    if slip is None or (slip.exit_date, slip.exit_price) != (main.exit_date, main.exit_price):
        raise RuntimeError("ölçüm tutarsız: komisyon çıkışı değiştirdi")
    d1 = deposit_return_pct(window, WITHHOLDING_D1, main.entry_date, main.exit_date)
    return Measured(
        measurable=True,
        entry_date=main.entry_date,
        entry_price=main.entry_price,
        exit_date=main.exit_date,
        exit_price=main.exit_price,
        exit_reason=main.exit_reason,
        net=main.net_return_pct,
        net_slip=slip.net_return_pct,
        max_gain=main.max_gain_pct,
        max_drawdown=main.max_drawdown_pct,
        benchmark=main.benchmark_return_pct,
        deposit=main.deposit_return_pct,
        deposit_d1=None if d1 is None else pct4(d1),
        max_change=max_close_change(series, signal_date, main.exit_date),
    )
