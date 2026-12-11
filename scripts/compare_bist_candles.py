"""07, 08 ve 09.12 BIST mumlarını Yahoo'nun güncel günlük mumlarıyla karşılaştırır.

Canlı taramaya bağlı değildir. DATABASE_URL ortamdan okunur ve yazdırılmaz.
"""

from __future__ import annotations

import os
import statistics
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf
from sqlalchemy import create_engine, text

VOLUME_AVG_WINDOW = 20
VOLUME_SPIKE_RATIO = Decimal("1.5")
TIMEZONE = ZoneInfo("Europe/Istanbul")

DATES = (date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9))
HISTORY_START = date(2026, 11, 1)


def _as_decimal(value: object) -> Decimal | None:
    try:
        if pd.isna(value):
            return None
    except TypeError:
        return None
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return Decimal(f"{number:.8f}")


def _bar_date(value: object) -> date:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is not None:
        stamp = stamp.tz_convert(TIMEZONE)
    return stamp.date()


def _percent(new: Decimal, old: Decimal) -> Decimal | None:
    if old == 0:
        return None
    return (new - old) / old * Decimal(100)


def _spike(closes: list[Decimal], volumes: list[Decimal]) -> bool | None:
    if len(closes) < VOLUME_AVG_WINDOW or len(closes) < 2:
        return None
    average = sum(volumes[-VOLUME_AVG_WINDOW:], Decimal(0)) / Decimal(VOLUME_AVG_WINDOW)
    positive = closes[-1] > closes[-2]
    return average > 0 and volumes[-1] >= VOLUME_SPIKE_RATIO * average and positive


def _load_db(url: str) -> dict[str, list[tuple[date, Decimal, Decimal]]]:
    engine = create_engine(url)
    query = text(
        """
        SELECT a.symbol, p.date, p.close, p.volume
        FROM price_history p
        JOIN assets a ON a.id = p.asset_id
        WHERE a.asset_type = 'stock'
          AND a.is_benchmark = false
          AND p.date >= :start
          AND p.date <= :end
        ORDER BY a.symbol, p.date
        """
    )
    grouped: dict[str, list[tuple[date, Decimal, Decimal]]] = defaultdict(list)
    try:
        with engine.connect() as conn:
            rows = conn.execute(query, {"start": HISTORY_START, "end": DATES[-1]})
            for symbol, day, close, volume in rows:
                grouped[symbol].append((day, Decimal(close), Decimal(volume)))
    finally:
        engine.dispose()
    return grouped


def _symbol_frame(raw: pd.DataFrame, symbol: str) -> pd.DataFrame:
    if not isinstance(raw.columns, pd.MultiIndex):
        return raw
    tickers = set(raw.columns.get_level_values(1))
    prices = set(raw.columns.get_level_values(0))
    if symbol in tickers:
        frame = raw.xs(symbol, axis=1, level=1)
        return frame if isinstance(frame, pd.DataFrame) else pd.DataFrame()
    if symbol in prices:
        frame = raw[symbol]
        return frame if isinstance(frame, pd.DataFrame) else pd.DataFrame()
    return pd.DataFrame()


def _bars_from_frame(frame: pd.DataFrame) -> dict[date, tuple[Decimal, Decimal]]:
    bars: dict[date, tuple[Decimal, Decimal]] = {}
    if frame.empty or "Close" not in frame.columns:
        return bars
    for index, row in frame.iterrows():
        close = _as_decimal(row["Close"])
        volume = _as_decimal(row["Volume"]) if "Volume" in frame.columns else Decimal(0)
        if close is None or volume is None:
            continue
        bars[_bar_date(index)] = (close, volume)
    return bars


def _load_yahoo(symbols: list[str]) -> dict[str, dict[date, tuple[Decimal, Decimal]]]:
    found: dict[str, dict[date, tuple[Decimal, Decimal]]] = {}
    for start in range(0, len(symbols), 25):
        batch = symbols[start : start + 25]
        try:
            raw = yf.download(
                batch,
                start="2026-12-01",
                end="2026-12-12",
                interval="1d",
                auto_adjust=True,
                progress=False,
                threads=False,
            )
        except Exception as exc:
            print(f"yahoo indirilemedi: {type(exc).__name__}")
            continue
        if raw is None or raw.empty:
            print("yahoo boş parti")
            continue
        for symbol in batch:
            found[symbol] = _bars_from_frame(_symbol_frame(raw, symbol))
    return found


def main() -> int:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        print("DATABASE_URL yok")
        return 1
    try:
        stored = _load_db(url)
    except Exception as exc:
        print(f"veritabanı okunamadı: {type(exc).__name__}")
        return 1
    symbols = sorted(stored)
    print(f"hisse sayısı: {len(symbols)}")
    yahoo = _load_yahoo(symbols)

    close_diffs: list[Decimal] = []
    volume_diffs: list[Decimal] = []
    differing = 0
    missing = 0
    flips: list[str] = []
    lines: list[str] = []

    for symbol, bars in stored.items():
        by_date = {day: (close, volume) for day, close, volume in bars}
        yh = yahoo.get(symbol, {})
        for target in DATES:
            if target not in by_date:
                continue
            db_close, db_volume = by_date[target]
            if target not in yh:
                missing += 1
                lines.append(f"{symbol} {target.isoformat()} Yahoo'da yok")
                continue
            yh_close, yh_volume = yh[target]
            close_pct = _percent(yh_close, db_close)
            volume_pct = _percent(yh_volume, db_volume)
            close_off = close_pct is not None and abs(close_pct) >= Decimal("0.01")
            volume_off = volume_pct is not None and abs(volume_pct) >= Decimal("0.01")
            if close_pct is not None:
                close_diffs.append(close_pct)
            if volume_pct is not None:
                volume_diffs.append(volume_pct)
            history = [item for item in bars if item[0] <= target]
            closes = [item[1] for item in history]
            volumes = [item[2] for item in history]
            before = _spike(closes, volumes)
            after = _spike(closes[:-1] + [yh_close], volumes[:-1] + [yh_volume])
            flipped = before is not None and after is not None and before != after
            if flipped:
                flips.append(f"{symbol} {target.isoformat()} {before} -> {after}")
            if close_off or volume_off or flipped:
                differing += 1
                lines.append(
                    f"{symbol} {target.isoformat()} "
                    f"kapanış {db_close} -> {yh_close} ({close_pct}%) "
                    f"hacim {db_volume} -> {yh_volume} ({volume_pct}%)"
                )

    def _stats(values: list[Decimal]) -> str:
        if not values:
            return "yok"
        absolute = [abs(value) for value in values]
        return (
            f"n={len(values)} en büyük {max(absolute):.4f}% "
            f"medyan {statistics.median(absolute):.4f}%"
        )

    print(f"kapanış farkı: {_stats(close_diffs)}")
    print(f"hacim farkı: {_stats(volume_diffs)}")
    print(f"farklı satır: {differing}")
    print(f"Yahoo'da eksik: {missing}")
    print(f"volume_spike değişen: {len(flips)}")
    for line in lines:
        print(line)
    for line in flips:
        print(f"spike {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
