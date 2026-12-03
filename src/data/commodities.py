"""Gram gümüş TL fiyatı: SI=F × USDTRY=X / 31.1035.

OHLC alanlarının her biri, o günün dolar kapanışıyla çarpılır.
Vadeli işlem ve kurun gün içi tepeleri aynı anda oluşmadığı için
tepe × tepe kullanılmaz.
"""

from __future__ import annotations

from decimal import Decimal

from src.config import TROY_OZ_GRAMS
from src.data.types import Candle


def _convert(price: Decimal, usdtry_close: Decimal) -> Decimal:
    return (price * usdtry_close / TROY_OZ_GRAMS).quantize(Decimal("0.00000001"))


def silver_gram_candles(silver_usd: list[Candle], usdtry: list[Candle]) -> list[Candle]:
    rates = {candle.date: candle.close for candle in usdtry if candle.close > 0}
    converted: list[Candle] = []
    for bar in silver_usd:
        rate = rates.get(bar.date)
        if rate is None:
            continue
        converted.append(
            Candle(
                date=bar.date,
                open=_convert(bar.open, rate),
                high=_convert(bar.high, rate),
                low=_convert(bar.low, rate),
                close=_convert(bar.close, rate),
                volume=bar.volume,
            )
        )
    return converted
