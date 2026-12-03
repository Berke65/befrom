"""Puanlamaya yalnızca kapanmış günlük mum girer."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from src.config import SESSION_CLOSE, TIMEZONE
from src.data.types import Candle


def closed_candles(
    candles: list[Candle],
    *,
    asset_type: str,
    now: datetime | None = None,
) -> list[Candle]:
    """Açık mumu seriden çıkarır.

    Kripto günü 00:00 UTC'de açılır; kapanmamış son mum atılır.
    Hisse ve gümüşte bugünün mumu 18:10 TR'den önce kullanılmaz.
    """
    if not candles:
        return []
    moment = _aware(now)
    if asset_type == "crypto":
        return _drop_open_crypto_day(candles, moment.astimezone(UTC))
    today = moment.astimezone(TIMEZONE).date()
    if moment.astimezone(TIMEZONE).timetz().replace(tzinfo=None) >= SESSION_CLOSE:
        return [candle for candle in candles if candle.date <= today]
    return [candle for candle in candles if candle.date < today]


def _aware(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(TIMEZONE)
    if now.tzinfo is None:
        return now.replace(tzinfo=TIMEZONE)
    return now


def _drop_open_crypto_day(candles: list[Candle], now_utc: datetime) -> list[Candle]:
    last = candles[-1]
    # Mum tarihi, 00:00 UTC açılışının İstanbul günüdür; takvim günü aynıdır.
    close_at = datetime.combine(last.date + timedelta(days=1), time(0, 0), tzinfo=UTC)
    if now_utc < close_at:
        return candles[:-1]
    return list(candles)
