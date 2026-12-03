"""Yahoo Finance günlük mumları. BIST sembolleri .IS uzantılıdır."""

from __future__ import annotations

import logging
import math
from datetime import date
from decimal import Decimal

import pandas as pd

from src.config import HISTORY_PERIOD, TIMEZONE
from src.data.retry import with_retry
from src.data.types import Candle

logger = logging.getLogger(__name__)


def _decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    number = float(value)
    if math.isnan(number) or math.isinf(number):
        return None
    return Decimal(f"{number:.8f}")


def _bar_date(value: object) -> date:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is not None:
        stamp = stamp.tz_convert(TIMEZONE)
    return stamp.date()


def extract_symbol_frame(raw: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Tek sembolün OHLCV çerçevesini toplu indirme sonucundan ayırır."""
    if raw is None or raw.empty:
        return pd.DataFrame()
    if not isinstance(raw.columns, pd.MultiIndex):
        return raw
    level0 = set(raw.columns.get_level_values(0))
    level1 = set(raw.columns.get_level_values(1))
    if symbol in level0:
        frame = raw[symbol]
        return frame if isinstance(frame, pd.DataFrame) else pd.DataFrame()
    if symbol in level1:
        return raw.xs(symbol, axis=1, level=1)
    return pd.DataFrame()


def candles_from_ohlcv_frame(frame: pd.DataFrame) -> list[Candle]:
    if frame is None or frame.empty:
        return []
    renamed = frame.copy()
    renamed.columns = [str(column).strip().lower() for column in renamed.columns]
    if not {"open", "high", "low", "close"}.issubset(renamed.columns):
        return []
    by_date: dict[date, Candle] = {}
    for index, row in renamed.iterrows():
        close = _decimal(row["close"])
        open_ = _decimal(row["open"])
        high = _decimal(row["high"])
        low = _decimal(row["low"])
        if None in (close, open_, high, low):
            continue
        volume = _decimal(row["volume"]) if "volume" in renamed.columns else Decimal("0")
        if volume is None:
            volume = Decimal("0")
        bar_date = _bar_date(index)
        by_date[bar_date] = Candle(
            date=bar_date,
            open=open_,
            high=high,
            low=low,
            close=close,
            volume=volume,
        )
    return [by_date[key] for key in sorted(by_date)]


def _download(symbols: list[str]) -> pd.DataFrame:
    import yfinance as yf

    return yf.download(
        tickers=symbols,
        period=HISTORY_PERIOD,
        interval="1d",
        auto_adjust=True,
        progress=False,
        group_by="ticker",
        threads=False,
    )


def fetch_yahoo_symbols(symbols: list[str]) -> dict[str, list[Candle]]:
    unique = list(dict.fromkeys(symbols))
    parsed = {symbol: [] for symbol in unique}
    if not unique:
        return parsed
    try:
        raw = with_retry(lambda: _download(unique))
        for symbol in unique:
            parsed[symbol] = candles_from_ohlcv_frame(extract_symbol_frame(raw, symbol))
    except Exception:
        logger.warning("Toplu Yahoo indirmesi başarısız, semboller tek tek denenecek", exc_info=True)

    for symbol in unique:
        if parsed[symbol]:
            continue
        try:
            single = with_retry(lambda symbol=symbol: _download([symbol]))
            parsed[symbol] = candles_from_ohlcv_frame(extract_symbol_frame(single, symbol))
        except Exception as exc:
            logger.warning("%s Yahoo fiyatı alınamadı: %s", symbol, exc)
            parsed[symbol] = []
    return parsed
