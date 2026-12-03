"""Günlük mum göstergeleri. Hesap pandas-ta ile yapılır."""

from __future__ import annotations

import pandas as pd

from src.config import (
    ATR_PERIOD,
    MACD_FAST,
    MACD_SIGNAL,
    MACD_SLOW,
    MIN_HISTORY_BARS,
    RSI_PERIOD,
    SMA_LONG,
    SMA_MID,
    SMA_SHORT,
    VOLUME_AVG_WINDOW,
    WEEKS_52_BARS,
)
from src.data.types import Candle

REQUIRED_COLUMNS = (
    "rsi",
    "sma20",
    "sma50",
    "sma200",
    "macd",
    "macd_signal",
    "macd_hist",
    "atr",
    "volume_avg_20",
    "low_52w",
    "high_52w",
    "close",
    "open",
    "volume",
)


def _macd_series(macd: pd.DataFrame, prefix: str) -> pd.Series:
    matches = [column for column in macd.columns if str(column).startswith(prefix)]
    if not matches:
        raise RuntimeError(f"MACD kolonu bulunamadı: {prefix}")
    return macd[matches[0]]


def compute_indicators(candles: list[Candle]) -> pd.DataFrame:
    import pandas_ta as ta

    frame = pd.DataFrame(
        {
            "date": [candle.date for candle in candles],
            "open": [float(candle.open) for candle in candles],
            "high": [float(candle.high) for candle in candles],
            "low": [float(candle.low) for candle in candles],
            "close": [float(candle.close) for candle in candles],
            "volume": [float(candle.volume) for candle in candles],
        }
    )
    frame["rsi"] = ta.rsi(frame["close"], length=RSI_PERIOD)
    frame["sma20"] = ta.sma(frame["close"], length=SMA_SHORT)
    frame["sma50"] = ta.sma(frame["close"], length=SMA_MID)
    frame["sma200"] = ta.sma(frame["close"], length=SMA_LONG)
    macd = ta.macd(frame["close"], fast=MACD_FAST, slow=MACD_SLOW, signal=MACD_SIGNAL)
    if macd is None:
        frame["macd"] = pd.NA
        frame["macd_hist"] = pd.NA
        frame["macd_signal"] = pd.NA
    else:
        frame["macd"] = _macd_series(macd, "MACD_")
        frame["macd_hist"] = _macd_series(macd, "MACDh_")
        frame["macd_signal"] = _macd_series(macd, "MACDs_")
    frame["atr"] = ta.atr(frame["high"], frame["low"], frame["close"], length=ATR_PERIOD)
    volume_avg = ta.sma(frame["volume"], length=VOLUME_AVG_WINDOW)
    if volume_avg is None:
        volume_avg = frame["volume"].rolling(VOLUME_AVG_WINDOW).mean()
    frame["volume_avg_20"] = volume_avg
    # 250 mum eşiğinde 52 haftalık pencere de dolsun diye min_periods 250.
    frame["low_52w"] = frame["low"].rolling(WEEKS_52_BARS, min_periods=MIN_HISTORY_BARS).min()
    frame["high_52w"] = frame["high"].rolling(WEEKS_52_BARS, min_periods=MIN_HISTORY_BARS).max()
    frame.attrs["volume_known"] = not candles or candles[-1].source != "coingecko"
    return frame


def frame_ready(frame: pd.DataFrame) -> bool:
    if frame.empty or len(frame) < MIN_HISTORY_BARS:
        return False
    last = frame.iloc[-1]
    return all(pd.notna(last[column]) for column in REQUIRED_COLUMNS)
