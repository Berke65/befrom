"""Prova verisi: deterministik sentetik paket (gerçek veri YOK, ağ YOK).

Yalnız tam sayı aritmetiği (random.Random(str) tohumu, randrange); fiyatlar 0,0001
birimde tam sayı. Böylece Windows ve Linux'ta aynı baytlar çıkar (prova_frozen.json ve
parmak izi). Prova evreni gerçek evrenden ayrıdır: P01.IS.. hisseleri, XAG_GRAM, BTC/TRY
ve iki sentetik kripto; girdiler XU100.IS, USDTRY=X, SI=F. Tarihler gerçek birimlerin
dönemini kapsar (2009'dan kesime), böylece prova gerçek koşunun aynı birimlerini koşar.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal

from src.backtest.bundle import UniverseEntry
from src.config import SILVER_FUTURES_SYMBOL, SILVER_SYMBOL, USDTRY_SYMBOL, XU100_SYMBOL
from src.data.types import Candle
from src.validation.calendar import is_session_day

START = date(2009, 1, 1)
PROVA_STOCKS = tuple(f"P{index:02d}.IS" for index in range(1, 9))
PROVA_CRYPTO = ("BTC/TRY", "PA/TRY", "PB/TRY")
_UNIT = Decimal("0.0001")


def prova_universe() -> list[UniverseEntry]:
    items = [UniverseEntry(symbol, "stock", "evren") for symbol in PROVA_STOCKS]
    items.append(UniverseEntry(SILVER_SYMBOL, "commodity", "evren"))
    items += [UniverseEntry(symbol, "crypto", "evren") for symbol in PROVA_CRYPTO]
    items += [
        UniverseEntry(XU100_SYMBOL, "stock", "girdi"),
        UniverseEntry(USDTRY_SYMBOL, "commodity", "girdi"),
        UniverseEntry(SILVER_FUTURES_SYMBOL, "commodity", "girdi"),
    ]
    return items


def _trades(kind: str, day: date) -> bool:
    if kind == "crypto":
        return True
    if kind == "stock":
        return is_session_day(day)
    return day.weekday() < 5  # ABD vadeli ve kur: hafta içi


def _kind(symbol: str) -> str:
    if symbol in PROVA_CRYPTO:
        return "crypto"
    if symbol in PROVA_STOCKS or symbol == XU100_SYMBOL:
        return "stock"
    return "commodity"


def _start_price(symbol: str) -> int:
    if symbol == USDTRY_SYMBOL:
        return 15_000  # 1,5000
    if symbol == SILVER_FUTURES_SYMBOL:
        return 150_000  # 15,0000
    if symbol in PROVA_CRYPTO:
        return 5_000_000 + 1_000_000 * PROVA_CRYPTO.index(symbol)
    return 100_000 + 10_000 * (sum(map(ord, symbol)) % 20)


def candles(symbol: str, end: date, start: date = START) -> list[Candle]:
    """Sembol başına bağımsız tam sayılı yürüyüş. Günlük değişim en fazla ~%6 (sıçrama yok)."""
    rng = random.Random(f"befrom-prova-{symbol}")
    kind = _kind(symbol)
    drift = 2 if symbol == USDTRY_SYMBOL else 0  # kur yavaş yükselir (baz puan / gün)
    close = _start_price(symbol)
    source = "binance" if kind == "crypto" else "yahoo"
    out: list[Candle] = []
    day = start
    while day <= end:
        if _trades(kind, day):
            gap = rng.randrange(-40, 41)
            move = sum(rng.randrange(-150, 151) for _ in range(4)) + drift
            open_ = max(10_000, close * (10_000 + gap) // 10_000)
            new_close = max(10_000, open_ * (10_000 + move) // 10_000)
            high = max(open_, new_close) * (10_000 + rng.randrange(0, 80)) // 10_000
            low = min(open_, new_close) * (10_000 - rng.randrange(0, 80)) // 10_000
            volume = rng.randrange(500, 5_000) * 1_000
            out.append(
                Candle(
                    date=day,
                    open=Decimal(open_) * _UNIT,
                    high=Decimal(high) * _UNIT,
                    low=Decimal(low) * _UNIT,
                    close=Decimal(new_close) * _UNIT,
                    volume=Decimal(volume),
                    source=source,
                )
            )
            close = new_close
        day += timedelta(days=1)
    return out


def deposit(end: date, start: date = START) -> list[tuple[date, Decimal]]:
    """Haftalık (Cuma) yıllık oran, yüzde; tam sayılı küçük oynama."""
    rng = random.Random("befrom-prova-mevduat")
    rate = 400_000  # 40,0000
    out = []
    day = start
    while day <= end:
        if day.weekday() == 4:
            rate = max(50_000, rate + rng.randrange(-2_000, 2_001))
            out.append((day, Decimal(rate) * _UNIT))
        day += timedelta(days=1)
    return out


def prova_sources(end: date | None = None):
    """freeze.Sources: ağsız sentetik kaynaklar. end: üretilecek son gün (kesimden sonra da)."""
    from src.backtest.freeze import CUTOFF, Sources

    last = end or (CUTOFF + timedelta(days=5))  # kesimden sonra fazladan mum: kesilir
    return Sources(
        universe=prova_universe,
        yahoo=lambda symbol: candles(symbol, last),
        binance=lambda symbol: candles(symbol, last),
        deposit=lambda: ("prova mevduat (sentetik)", deposit(last)),
    )
