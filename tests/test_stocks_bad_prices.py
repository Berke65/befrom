"""Yahoo ayrıştırıcısı (src/data/stocks.py) açılış, yüksek, düşük ya da kapanışı boş, NaN ya da sonsuz
olan satırı atar (D4c). Canlı kod değişmez; yalnız sınanır.

v1 veri dondurması hisseleri ve XU100'ü src/backtest/probe.fetch_yahoo_max ile indirir; o da
extract_symbol_frame + candles_from_ohlcv_frame kullanır. Bu yüzden donmuş pakette (hisse ve XU100)
bozuk fiyatlı mum olamaz; v2'nin run.check_finite_prices'ı ikinci emniyettir. Hacim fiyat değildir:
boş ya da NaN hacim satırı attırmaz, 0 olur. yfinance indirmesi sahtedir (ağ yok).
"""

from __future__ import annotations

import math
import sys
import types
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from src.backtest import probe
from src.data.stocks import candles_from_ohlcv_frame, extract_symbol_frame

PRICES = ("Open", "High", "Low", "Close")
BAD = {"None": None, "NaN": float("nan"), "np.nan": np.nan, "pd.NA": pd.NA, "+inf": math.inf, "-inf": -math.inf,
       "np.inf": np.inf}
DAYS = pd.to_datetime(["2026-12-18", "2026-12-21", "2026-12-22"])


def frame(column: str | None = None, value=None) -> pd.DataFrame:
    """Üç günlük OHLCV; verilirse ortadaki günün bir fiyat sütunu bozulur (dtype object: None ve
    pd.NA olduğu gibi kalır)."""
    data = {"Open": [10.0, 11.0, 12.0], "High": [10.5, 11.5, 12.5], "Low": [9.5, 10.5, 11.5],
            "Close": [10.2, 11.2, 12.2], "Volume": [100.0, 200.0, 300.0]}
    made = pd.DataFrame(data, index=DAYS).astype(object)
    if column is not None:
        made.loc[DAYS[1], column] = value
    return made


def grouped(symbol: str, single: pd.DataFrame) -> pd.DataFrame:
    """yf.download(group_by="ticker") biçimi: sütunlar (sembol, alan)."""
    return pd.concat({symbol: single}, axis=1)


def test_clean_frame_keeps_every_row():
    candles = candles_from_ohlcv_frame(frame())
    assert [c.date.isoformat() for c in candles] == ["2026-12-18", "2026-12-21", "2026-12-22"]
    assert candles[1].close == Decimal("11.20000000")


@pytest.mark.parametrize("column", PRICES)
@pytest.mark.parametrize("label", BAD)
def test_row_with_an_empty_nan_or_infinite_price_is_dropped(column, label):
    candles = candles_from_ohlcv_frame(frame(column, BAD[label]))
    assert [c.date.isoformat() for c in candles] == ["2026-12-18", "2026-12-22"], (column, label)
    assert all(math.isfinite(v) for c in candles for v in (c.open, c.high, c.low, c.close))


@pytest.mark.parametrize("label", BAD)
def test_every_price_bad_on_one_row_drops_only_that_row(label):
    made = frame()
    for column in PRICES:
        made.loc[DAYS[0], column] = BAD[label]
    assert [c.date.isoformat() for c in candles_from_ohlcv_frame(made)] == ["2026-12-21", "2026-12-22"]


@pytest.mark.parametrize("label", ["None", "NaN", "pd.NA"])
def test_empty_or_nan_volume_does_not_drop_the_row(label):
    candles = candles_from_ohlcv_frame(frame("Volume", BAD[label]))
    assert len(candles) == 3 and candles[1].volume == Decimal("0")


@pytest.mark.parametrize("symbol", ["THYAO.IS", "XU100.IS"])
@pytest.mark.parametrize("column", PRICES)
def test_freeze_source_drops_the_bad_row_for_stocks_and_xu100(monkeypatch, symbol, column):
    """Dondurmanın kaynağı (probe.fetch_yahoo_max), yfinance'ın toplu biçimiyle, sahte indirmeyle."""
    calls = []

    def download(**kwargs):
        calls.append(kwargs)
        return grouped(symbol, frame(column, float("nan")))

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(download=download))
    candles = probe.fetch_yahoo_max(symbol)
    assert [c.date.isoformat() for c in candles] == ["2026-12-18", "2026-12-22"]
    assert calls == [{"tickers": [symbol], "period": "max", "interval": "1d", "auto_adjust": True,
                      "progress": False, "group_by": "ticker", "threads": False}]


def test_float_frame_from_numpy_is_also_cleaned():
    """yfinance'ın gerçek çıktısı float sütunlardır (NaN, inf)."""
    made = frame().astype(float)
    made.loc[DAYS[1], "Low"] = np.nan
    made.loc[DAYS[2], "High"] = np.inf
    assert [c.date.isoformat() for c in candles_from_ohlcv_frame(extract_symbol_frame(grouped("X.IS", made), "X.IS"))] \
        == ["2026-12-18"]
