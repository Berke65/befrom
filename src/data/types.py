"""Katmanlar arasında dolaşan sade veri tipleri."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class Candle:
    date: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    source: str = ""
    instant: datetime | None = None


@dataclass(frozen=True)
class PriceTarget:
    symbol: str
    asset_type: str
