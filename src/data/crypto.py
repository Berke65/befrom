"""Binance TRY pariteleri. Hata olursa BtcTurk yedeği kullanılır."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from decimal import Decimal

from src.config import CROSSCHECK_MAX_DIFF, OHLCV_LIMIT, TIMEZONE
from src.data.candles import closed_candles
from src.data.retry import with_retry
from src.data.types import Candle
from src.validation.quality import QualityIssue, divergence_issue

logger = logging.getLogger(__name__)

_binance = None
_btcturk = None


def _decimal(value: object) -> Decimal:
    return Decimal(f"{float(value):.8f}")


def drop_unclosed_daily(candles: list[Candle], now: datetime | None = None) -> list[Candle]:
    """Eski ad. Yeni kod closed_candles kullanır."""
    return closed_candles(candles, asset_type="crypto", now=now)


def _parse_rows(rows: list[list[float]]) -> list[Candle]:
    by_date: dict[date, Candle] = {}
    for row in rows:
        opened = datetime.fromtimestamp(row[0] / 1000, tz=UTC).astimezone(TIMEZONE)
        candle = Candle(
            date=opened.date(),
            open=_decimal(row[1]),
            high=_decimal(row[2]),
            low=_decimal(row[3]),
            close=_decimal(row[4]),
            volume=_decimal(row[5]),
        )
        by_date[candle.date] = candle
    ordered = [by_date[key] for key in sorted(by_date)]
    return closed_candles(ordered, asset_type="crypto")


def _exchanges():
    global _binance, _btcturk
    if _binance is None or _btcturk is None:
        import ccxt

        _binance = ccxt.binance({"enableRateLimit": True, "options": {"defaultType": "spot"}})
        _btcturk = ccxt.btcturk({"enableRateLimit": True})
    return _binance, _btcturk


def _ensure_markets(exchange) -> None:
    if not getattr(exchange, "markets", None):
        with_retry(exchange.load_markets)


def _fetch(exchange, symbol: str) -> list[Candle]:
    _ensure_markets(exchange)
    if symbol not in exchange.markets:
        raise RuntimeError(f"{exchange.id} üzerinde {symbol} çifti yok")
    rows = with_retry(lambda: exchange.fetch_ohlcv(symbol, timeframe="1d", limit=OHLCV_LIMIT))
    if not rows:
        raise RuntimeError(f"{exchange.id} {symbol} için mum dönmedi")
    candles = _parse_rows(rows)
    if not candles:
        raise RuntimeError(f"{exchange.id} {symbol} için kapanmış mum yok")
    return candles


def _compare_closes(primary: list[Candle], other: list[Candle]) -> QualityIssue | None:
    if not primary or not other:
        return None
    last = primary[-1]
    match = next((candle for candle in reversed(other) if candle.date == last.date), None)
    if match is None or match.close <= 0 or last.close <= 0:
        logger.warning("Ortak kapanış tarihi yok, karşılaştırma atlandı")
        return None
    gap = abs(last.close / match.close - 1)
    if gap <= CROSSCHECK_MAX_DIFF:
        return None
    return divergence_issue(
        issue_date=last.date,
        binance_close=last.close,
        btcturk_close=match.close,
        gap=gap,
    )


def fetch_crypto_ohlcv(symbol: str) -> tuple[list[Candle], QualityIssue | None]:
    binance, btcturk = _exchanges()
    try:
        primary = _fetch(binance, symbol)
    except Exception as exc:
        logger.warning("%s Binance'ten alınamadı, BtcTurk deneniyor: %s", symbol, exc)
        return _fetch(btcturk, symbol), None
    try:
        other = _fetch(btcturk, symbol)
    except Exception as exc:
        logger.warning("%s BtcTurk karşılaştırması atlandı: %s", symbol, exc)
        return primary, None
    return primary, _compare_closes(primary, other)
