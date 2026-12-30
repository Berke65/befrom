"""v2 PROVA verisi: deterministik sentetik paket (gerçek veri YOK, ağ YOK).

Gerçek paketle aynı biçim (src.backtest.bundle.write_bundle, kip "prova"), aynı doğrulama
yolu (check_bundle). Yalnız tam sayı aritmetiği (random.Random(str) tohumu, randrange);
fiyatlar 0,0001 biriminde tam sayı, böylece Windows ve Linux'ta aynı baytlar çıkar.

Evren gerçekten ayrıdır: V001.IS.. hisseleri ve girdi XU100.IS; haftalık mevduat. Tarihler
gerçek birimlerin dönemini kapsar (2009-06'dan kesime), böylece "tam" prova gerçek koşunun
aynı birimlerini, aynı tekrar ve bootstrap sayısıyla koşar.

Boyutlar:
- tam: 100 hisse, bütün birimler (engine.UNITS), 1000 rastgele tekrar, 10.000 bootstrap
  tekrarı. Gerçek koşunun süre provası.
- kucuk: 12 hisse, kısa birimler, 20 rastgele tekrar, 500 bootstrap tekrarı. Bağlantı provası.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from src.backtest.bundle import UniverseEntry, csv_text, expected_document, write_bundle
from src.backtest.v2 import engine, rules
from src.backtest.v2.bootstrap_v2 import N_BOOT
from src.config import XU100_SYMBOL
from src.data.types import Candle
from src.validation.calendar import is_session_day

START = date(2009, 6, 1)
CUTOFF = date(2026, 12, 22)
_UNIT = Decimal("0.0001")
_BP = 10_000


@dataclass(frozen=True)
class Size:
    name: str
    stocks: int
    draws: int
    n_boot: int
    units: tuple[engine.Unit, ...]
    start: date = START
    end: date = CUTOFF


def _short_units() -> tuple[engine.Unit, ...]:
    hukum = (date(2025, 1, 1), date(2025, 3, 31))
    tekrar = (date(2019, 1, 1), date(2019, 3, 31))
    return tuple(
        engine.Unit(f"{c}_{p}", c, p, *span)
        for c in rules.CANDIDATES
        for p, span in (("hukum", hukum), ("tekrar", tekrar))
    )


SIZES: dict[str, Size] = {
    "tam": Size("tam", 100, engine.DRAWS, N_BOOT, engine.UNITS),
    "kucuk": Size("kucuk", 12, 20, 500, _short_units()),
}


def symbols(count: int) -> list[str]:
    return [f"V{index:03d}.IS" for index in range(1, count + 1)]


def prova_universe(count: int) -> list[UniverseEntry]:
    items = [UniverseEntry(symbol, "stock", "evren") for symbol in symbols(count)]
    items.append(UniverseEntry(XU100_SYMBOL, "stock", "girdi"))
    return items


def _sessions(start: date, end: date) -> list[date]:
    days, current = [], start
    while current <= end:
        if is_session_day(current):
            days.append(current)
        current += timedelta(days=1)
    return days


def _scaled(units: int, bp: int) -> int:
    return max(1, units * (_BP + bp) // _BP)


def walk(symbol: str, days: list[date], *, start_units: int, drift_bp: int, sigma_bp: int, tag: str) -> list[Candle]:
    """Tam sayı rastgele yürüyüş; günlük kapanış değişimi |%10|'un altında kalır."""
    rng = random.Random(f"befrom-v2-prova|{tag}|{symbol}")
    out, previous = [], start_units
    for day in days:
        open_ = _scaled(previous, rng.randrange(-sigma_bp // 3, sigma_bp // 3 + 1))
        close = _scaled(open_, drift_bp + rng.randrange(-sigma_bp, sigma_bp + 1))
        high = _scaled(max(open_, close), rng.randrange(0, sigma_bp // 2 + 1))
        low = max(1, min(open_, close) * (_BP - rng.randrange(0, sigma_bp // 2 + 1)) // _BP)
        volume = 1_000_000 + rng.randrange(0, 9_000_001)
        out.append(Candle(date=day, open=open_ * _UNIT, high=high * _UNIT, low=low * _UNIT, close=close * _UNIT,
                          volume=volume * _UNIT, source="yahoo"))
        previous = close
    return out


def weekly_rates(start: date, end: date, tag: str) -> list[tuple[date, Decimal]]:
    rng = random.Random(f"befrom-v2-prova|{tag}|mevduat")
    rates, current, level = [], start, 2_000
    while current <= end:
        if current.weekday() == 4:
            level = min(6_000, max(500, level + rng.randrange(-60, 61)))
            rates.append((current, Decimal(level) / 100))
        current += timedelta(days=1)
    return rates


def market(count: int, start: date = START, end: date = CUTOFF, tag: str = "p1"):
    """(evren, ham seriler, mevduat): paketin içeriği."""
    days = _sessions(start, end)
    picker = random.Random(f"befrom-v2-prova|{tag}|baslangic")
    series = {}
    for symbol in symbols(count):
        series[symbol] = walk(symbol, days, start_units=100_000 + picker.randrange(0, 2_000_000),
                              drift_bp=picker.randrange(-2, 5), sigma_bp=150 + picker.randrange(0, 150), tag=tag)
    series[XU100_SYMBOL] = walk(XU100_SYMBOL, days, start_units=500_000_000, drift_bp=2, sigma_bp=110, tag=tag)
    return prova_universe(count), series, weekly_rates(start - timedelta(days=60), end, tag)


def write_prova_bundle(folder: Path, size: Size, tag: str = "p1") -> dict:
    """Paketi folder'a yazar; beklenen belge (frozen.json biçimi, kip prova) döner."""
    universe, series, rates = market(size.stocks, size.start, size.end, tag)
    quality = csv_text(("symbol", "status"), [(u.symbol, "tamam") for u in universe])
    write_bundle(folder, mode="prova", cutoff=size.end, universe=universe, series=series, deposit=rates,
                 quality=quality, deposit_label="PROVA sentetik mevduat")
    return expected_document(folder, {"artifact": None, "size": size.name})
