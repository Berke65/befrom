"""v2 kuralları: karar günü, havuz, 12-1 göreli güç, endeks rejimi, K1/K2/K3 seçimi.

Ön kayıt docs/BACKTEST_V2.md §3.1-3.3 ve §4 bağlayıcıdır. Saf fonksiyonlar: saat okumaz,
veritabanına ve ağa dokunmaz; D kararı yalnız D 18:30 TR'de kapanmış mumlarla verilir.
Canlı fonksiyonlar (inspect_candles, compute_indicators, allocate, applied_stop,
available_budget, max_ratio_for, closed_candles, is_session_day) ve v1 pencere kuralı
(src/backtest/engine.py window, scan_moment, shift_years) import edilir, kopyalanmaz.
Ölçüm, rastgele kıyas, hüküm ve workflow sonraki dilimlerde (D2-D4).
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

import pandas as pd

from src.analysis.indicators import compute_indicators
from src.backtest.engine import scan_moment, shift_years, window
from src.backtest.positions import Series
from src.config import MAX_SIGNAL_COUNT, XU100_SYMBOL
from src.data.types import Candle
from src.db.models import Asset
from src.db.repository import asset_type_value
from src.jobs.runner import _price  # canlı kayıt yuvarlaması (8 hane, yarım yukarı)
from src.portfolio.budget import (
    BudgetCandidate,
    allocate,
    applied_stop,
    available_budget,
    max_ratio_for,
)
from src.portfolio.random_book import Eligible
from src.validation.calendar import is_session_day
from src.validation.quality import inspect_candles

STOCK = "stock"
INDEX_SYMBOL = XU100_SYMBOL

RS_SKIP_BARS = 21
"""Son 1 ay (seans) atlanır."""
RS_LOOKBACK_BARS = 252
"""12 ay (seans)."""
MIN_BARS = RS_LOOKBACK_BARS + 1
"""RS için t − 252 mumu gerekir: pencerede en az 253 mum."""
TOP_N = MAX_SIGNAL_COUNT
REGIME_BARS = 200
BUDGET = Decimal("13000")
ZERO = Decimal("0")

CANDIDATES = ("K1", "K2", "K3")
HORIZONS = {"K1": 20, "K2": 20, "K3": 60}
HUKUM = (date(2021, 1, 1), date(2026, 11, 20))
K3_LAST_DAY = date(2026, 9, 24)
"""60. seansı 2026-12-18'i aşmayan son gün (§5)."""
TEKRAR = (date(2012, 1, 1), date(2020, 12, 31))


# --- karar günü ---------------------------------------------------------------------------


def is_decision_day(day: date) -> bool:
    """ISO haftasının ilk seans günü (hafta takvim yılından bağımsız bütün)."""
    if not is_session_day(day):
        return False
    return not any(is_session_day(day - timedelta(days=back)) for back in range(1, day.weekday() + 1))


def decision_days(start: date, end: date) -> list[date]:
    days: list[date] = []
    day = start
    while day <= end:
        if is_decision_day(day):
            days.append(day)
        day += timedelta(days=1)
    return days


# --- pencere ve göreli güç ----------------------------------------------------------------


def stock_window(series: Series, day: date) -> list[Candle]:
    """D 18:30 TR'de kapanmış, D'den 2 takvim yılı önceki günden SONRAKİ mumlar (v1 window)."""
    return window(series, STOCK, scan_moment("bist", day), day)


def relative_strength(candles: list[Candle]) -> Decimal | None:
    """RS = close[t − 21] / close[t − 252] − 1; t son mum. 253 mumdan azsa None."""
    if len(candles) < MIN_BARS:
        return None
    t = len(candles) - 1
    base = candles[t - RS_LOOKBACK_BARS].close
    if base <= 0:
        return None
    return candles[t - RS_SKIP_BARS].close / base - 1


# --- havuz --------------------------------------------------------------------------------


@dataclass(frozen=True)
class PoolEntry:
    symbol: str
    asset_id: int
    rs: Decimal
    price: Decimal
    """D kapanışı, canlı zincirdeki gibi gösterge çerçevesinden (Decimal(str(close)))."""
    atr: Decimal
    source: str
    eligible: Eligible
    """Rastgele kıyasın havuz kaydı (canlı Eligible)."""


def pool_entry(asset: Asset, series: Series | None, day: date) -> tuple[PoolEntry | None, str | None]:
    """(kayıt, None) ya da (None, dışlama sebebi). Sıra §3.2: kalite, tarih, mum, ATR."""
    if series is None:
        return None, "veri_yok"
    now = scan_moment("bist", day)
    candles = stock_window(series, day)
    if inspect_candles(candles, asset_type=STOCK, now=now):
        return None, "kalite"
    if candles[-1].date != day:
        return None, "tarih"
    rs = relative_strength(candles)
    if rs is None:
        return None, "kisa"
    last = compute_indicators(candles).iloc[-1]
    if pd.isna(last["atr"]) or pd.isna(last["close"]):
        return None, "atr"
    price = Decimal(str(last["close"]))
    atr = Decimal(str(last["atr"]))
    if not (price > 0 and atr.is_finite() and atr >= 0):
        return None, "atr"
    source = candles[-1].source
    eligible = Eligible(symbol=asset.symbol, asset_id=asset.id, asset_type=STOCK, signal_date=day,
                        price=price, atr=atr, source=source)
    return PoolEntry(asset.symbol, asset.id, rs, price, atr, source, eligible), None


# --- rejim --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Regime:
    available: int
    """Penceredeki, tarihi D'den küçük XU100 mumu."""
    observations: int
    """Ortalamaya giren mum: en çok 200."""
    last: Decimal | None
    mean: Decimal | None
    down: bool | None
    """L < O. 200 gözlem yoksa None."""

    @property
    def blocks(self) -> bool:
        """K2 bu hafta sinyal vermez: rejim düşüş ya da 200 gözlem yok."""
        return self.down is None or self.down


def regime_window(index: Series | None, day: date) -> list[Candle]:
    """XU100: D'den 2 takvim yılı önceki günden sonraki ve tarihi D'den KÜÇÜK mumlar."""
    if index is None:
        return []
    start = bisect_right(index.dates, shift_years(day, -2))
    stop = bisect_left(index.dates, day)
    return index.candles[start:stop]


def regime(index: Series | None, day: date) -> Regime:
    candles = regime_window(index, day)
    if len(candles) < REGIME_BARS:
        last = candles[-1].close if candles else None
        return Regime(len(candles), len(candles), last, None, None)
    used = [candle.close for candle in candles[-REGIME_BARS:]]
    mean = sum(used, ZERO) / Decimal(REGIME_BARS)
    last = used[-1]
    return Regime(len(candles), REGIME_BARS, last, mean, last < mean)


# --- seçim --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Pick:
    symbol: str
    asset_id: int
    rs: Decimal
    price: Decimal
    stop: Decimal
    amount: Decimal
    quantity: Decimal
    spent: Decimal

    @property
    def dropped(self) -> bool:
        """Adet ya da harcama 0: sinyal olmaz, yerine sıradaki alınmaz (canlıdaki gibi)."""
        return self.quantity <= 0 or self.spent <= 0


@dataclass(frozen=True)
class Selection:
    candidate: str
    picks: tuple[Pick, ...] = ()
    """RS sırasıyla; düşenler dahil."""

    @property
    def signals(self) -> list[Pick]:
        return [pick for pick in self.picks if not pick.dropped]

    @property
    def dropped(self) -> list[Pick]:
        return [pick for pick in self.picks if pick.dropped]


def ranked(pool: list[PoolEntry]) -> list[PoolEntry]:
    """RS büyükten küçüğe, eşitlikte sembol alfabe sırası."""
    return sorted(pool, key=lambda entry: (-entry.rs, entry.symbol))


def _momentum_picks(pool: list[PoolEntry], *, with_stop: bool) -> tuple[Pick, ...]:
    """İlk 5, eşit ağırlık (puan 1): canlı allocate, hisse payı ve %25 tavanı (rastgeleyle aynı)."""
    top = ranked(pool)[:TOP_N]
    if not top:
        return ()
    class_budget = available_budget(BUDGET, STOCK, [])
    group = [BudgetCandidate(symbol=e.symbol, asset_type=STOCK, score=Decimal("1"), price=e.price, atr=e.atr)
             for e in top]
    allocations = {
        item.symbol: item
        for item in allocate(group, class_budget, max_count=len(group),
                             max_ratio=max_ratio_for(BUDGET, class_budget))
    }
    picks = []
    for entry in top:
        allocation = allocations[entry.symbol]
        if with_stop:
            stop, _low_confidence = applied_stop(entry.price, allocation.stop_price, entry.source)
            stop = _price(stop)
        else:
            stop = ZERO
        picks.append(Pick(symbol=entry.symbol, asset_id=entry.asset_id, rs=entry.rs, price=_price(entry.price),
                          stop=stop, amount=allocation.amount_try, quantity=_price(allocation.quantity),
                          spent=allocation.spent_try))
    return tuple(picks)


@dataclass(frozen=True)
class DayDecision:
    day: date
    pool: tuple[PoolEntry, ...]
    """Sembol sırasıyla (varlık listesinin sırasından bağımsız)."""
    excluded: dict[str, str] = field(default_factory=dict)
    regime: Regime | None = None
    selections: dict[str, Selection] = field(default_factory=dict)


def decide_day(assets: list[Asset], series: Mapping[str, Series], day: date) -> DayDecision:
    """Tek karar günü D: havuz, rejim ve üç adayın seçimi."""
    pool: list[PoolEntry] = []
    excluded: dict[str, str] = {}
    for asset in sorted(assets, key=lambda item: item.symbol):
        if asset_type_value(asset.asset_type) != STOCK:
            continue
        entry, reason = pool_entry(asset, series.get(asset.symbol), day)
        if entry is None:
            excluded[asset.symbol] = reason or "bilinmiyor"
        else:
            pool.append(entry)
    state = regime(series.get(INDEX_SYMBOL), day)
    k1 = _momentum_picks(pool, with_stop=True)
    selections = {
        "K1": Selection("K1", k1),
        "K2": Selection("K2", () if state.blocks else k1),
        "K3": Selection("K3", _momentum_picks(pool, with_stop=False)),
    }
    return DayDecision(day=day, pool=tuple(pool), excluded=excluded, regime=state, selections=selections)
