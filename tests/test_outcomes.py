"""Gümüş gramı, kapanmamış kripto mumu ve bekleme süresi.

Getiri ve başarı kuralı testleri tests/test_measure.py'dedir."""

from datetime import UTC, date, datetime
from decimal import Decimal

from src.analysis.scoring import cooldown_since
from src.data.commodities import silver_gram_candles
from src.data.crypto import drop_unclosed_daily
from src.data.types import Candle


def _bar(day: date, close: str, high: str | None = None, low: str | None = None) -> Candle:
    close_d = Decimal(close)
    return Candle(
        date=day,
        open=close_d,
        high=Decimal(high) if high is not None else close_d,
        low=Decimal(low) if low is not None else close_d,
        close=close_d,
        volume=Decimal("1"),
    )


def test_silver_gram_uses_same_day_usdtry_close() -> None:
    day = date(2026, 1, 2)
    silver = [
        Candle(
            date=day,
            open=Decimal("31.1035"),
            high=Decimal("62.2070"),
            low=Decimal("15.55175"),
            close=Decimal("31.1035"),
            volume=Decimal("10"),
        )
    ]
    usdtry = [_bar(day, "40")]
    gram = silver_gram_candles(silver, usdtry)
    assert gram[0].close == Decimal("40.00000000")
    assert gram[0].high == Decimal("80.00000000")
    assert gram[0].low == Decimal("20.00000000")


def test_open_crypto_candle_is_dropped() -> None:
    candles = [_bar(date(2026, 12, 2), "10"), _bar(date(2026, 12, 3), "11")]
    still_open = datetime(2026, 12, 3, 21, 0, tzinfo=UTC)
    closed = datetime(2026, 12, 4, 0, 1, tzinfo=UTC)
    assert [bar.date for bar in drop_unclosed_daily(candles, still_open)] == [date(2026, 12, 2)]
    assert [bar.date for bar in drop_unclosed_daily(candles, closed)] == [
        date(2026, 12, 2),
        date(2026, 12, 3),
    ]


def test_cooldown_includes_the_signal_day_plus_ten() -> None:
    assert cooldown_since(date(2026, 12, 13)) == date(2026, 12, 3)
