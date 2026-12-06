"""Kapanmamış mum puanlamaya girmez."""

from datetime import date, datetime
from decimal import Decimal

from src.data.candles import closed_candles
from src.data.types import Candle


def _bar(day: date) -> Candle:
    price = Decimal("100")
    return Candle(date=day, open=price, high=price, low=price, close=price, volume=Decimal("1"))


def test_crypto_day_drops_until_the_next_utc_midnight() -> None:
    candles = [_bar(date(2026, 12, 2)), _bar(date(2026, 12, 3))]
    open_evening = datetime.fromisoformat("2026-12-03T21:00:00+00:00")
    closed = datetime.fromisoformat("2026-12-04T00:01:00+00:00")
    assert closed_candles(candles, asset_type="crypto", now=open_evening)[-1].date == date(2026, 12, 2)
    assert closed_candles(candles, asset_type="crypto", now=closed)[-1].date == date(2026, 12, 3)


def test_crypto_bar_open_on_december_5_is_still_open_at_0245_tr() -> None:
    candles = [_bar(date(2026, 12, 4)), _bar(date(2026, 12, 5))]
    moment = datetime.fromisoformat("2026-12-06T02:45:00+03:00")
    assert closed_candles(candles, asset_type="crypto", now=moment)[-1].date == date(2026, 12, 4)


def test_bist_today_waits_for_the_session_close() -> None:
    candles = [_bar(date(2026, 12, 4)), _bar(date(2026, 12, 7))]
    before = datetime.fromisoformat("2026-12-07T18:09:00+03:00")
    at_close = datetime.fromisoformat("2026-12-07T18:10:00+03:00")
    assert closed_candles(candles, asset_type="stock", now=before)[-1].date == date(2026, 12, 4)
    assert closed_candles(candles, asset_type="stock", now=at_close)[-1].date == date(2026, 12, 7)
