"""Geriye dönük test için sentetik piyasa (gerçek veri YOK).

Fiyatlar sabit tohumlu geometrik rastgele yürüyüş. Market.grow(day, drift) bir sonraki
mumu üretir; bilinen cevap testinde motor gün gün ilerletilir: D kararı verilir, sonra
D'den sonraki mum (sinyal verilen varlığa kayma eklenerek) üretilir.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal

from src.backtest.engine import MarketData
from src.backtest.positions import Series
from src.data.types import Candle
from src.db.models import Asset, AssetType
from src.validation.calendar import is_session_day

_Q = Decimal("0.0001")


def _d(value: float) -> Decimal:
    return Decimal(str(value)).quantize(_Q)


def make_assets(stocks: int = 0, silver: bool = False, crypto: int = 0) -> list[Asset]:
    assets: list[Asset] = []
    for index in range(stocks):
        assets.append(Asset(id=len(assets) + 1, symbol=f"S{index:02d}.IS", name=f"S{index}",
                            asset_type=AssetType.stock))
    if silver:
        assets.append(Asset(id=len(assets) + 1, symbol="XAG_GRAM", name="Gümüş",
                            asset_type=AssetType.commodity))
    for index in range(crypto):
        symbol = "BTC/TRY" if index == 0 else f"C{index:02d}/TRY"
        assets.append(Asset(id=len(assets) + 1, symbol=symbol, name=symbol,
                            asset_type=AssetType.crypto))
    return assets


def trading_day(kind: str, day: date) -> bool:
    return kind == "crypto" or is_session_day(day)


class Market:
    """Sembol başına bağımsız yürüyüş; kıyas serileri de üretilir."""

    def __init__(self, assets: list[Asset], seed: int, sigma: float = 0.02) -> None:
        self.rng = random.Random(seed)
        self.sigma = sigma
        self.kinds = {asset.symbol: asset.asset_type.value for asset in assets}
        if any(kind in {"stock", "commodity"} for kind in self.kinds.values()):
            self.kinds.setdefault("XU100.IS", "stock")
            self.kinds.setdefault("USDTRY=X", "commodity")
        if "crypto" in self.kinds.values():
            self.kinds.setdefault("BTC/TRY", "crypto")
        self.data = MarketData(series={symbol: Series([], []) for symbol in self.kinds}, rates=[])
        self.last: dict[str, float] = {symbol: 50 + 100 * self.rng.random() for symbol in self.kinds}

    def candle(self, symbol: str, day: date, drift: float = 0.0) -> Candle:
        rng, sigma = self.rng, self.sigma
        previous = self.last[symbol]
        open_ = previous * (1 + drift) * (1 + rng.gauss(0, sigma * 0.3))
        close = open_ * (1 + rng.gauss(0, sigma))
        high = max(open_, close) * (1 + abs(rng.gauss(0, sigma * 0.3)))
        low = min(open_, close) * (1 - abs(rng.gauss(0, sigma * 0.3)))
        volume = 1000 * rng.lognormvariate(0, 0.6)
        self.last[symbol] = float(_d(close))
        source = "binance" if self.kinds[symbol] == "crypto" else "yahoo"
        return Candle(date=day, open=_d(open_), high=_d(high), low=_d(low), close=_d(close),
                      volume=_d(volume), source=source)

    def grow(self, day: date, drift: dict[str, float] | None = None) -> None:
        """day için mum (o sınıfın işlem günüyse); haftalık mevduat oranı Cuma."""
        for symbol, kind in self.kinds.items():
            if trading_day(kind, day):
                self.data.series[symbol].append(self.candle(symbol, day, (drift or {}).get(symbol, 0.0)))
        if day.weekday() == 4:
            self.data.rates.append((day, Decimal("40")))

    def history(self, start: date, end: date) -> None:
        day = start
        while day <= end:
            self.grow(day)
            day += timedelta(days=1)
