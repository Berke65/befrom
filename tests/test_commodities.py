"""Gram gümüş, kur günü yoksa o günü atlar. İleri doldurma yoktur."""

from datetime import date
from decimal import Decimal

from src.data.commodities import silver_gram_candles
from src.data.types import Candle


def _bar(day: date, close: str) -> Candle:
    price = Decimal(close)
    return Candle(date=day, open=price, high=price, low=price, close=price, volume=Decimal("1"))


def test_missing_fx_day_is_skipped_instead_of_forward_filled() -> None:
    silver = [_bar(date(2026, 11, 25), "40"), _bar(date(2026, 11, 27), "43")]
    usdtry = [
        _bar(date(2026, 11, 25), "50"),
        _bar(date(2026, 11, 26), "80"),
        _bar(date(2026, 11, 27), "50"),
    ]
    gram = silver_gram_candles(silver, usdtry)
    assert [candle.date for candle in gram] == [date(2026, 11, 25), date(2026, 11, 27)]
    expected = (Decimal("43") * Decimal("50") / Decimal("31.1035")).quantize(Decimal("0.00000001"))
    assert gram[1].close == expected
