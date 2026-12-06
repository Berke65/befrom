"""Fiyat, tarih ve sıçrama kontrolleri."""

from datetime import date, datetime
from decimal import Decimal

from src.data.types import Candle
from src.validation.calendar import session_date
from src.validation.quality import describe, inspect_candles


def _candle(day: date, close: str, open_: str | None = None) -> Candle:
    price = Decimal(close)
    return Candle(
        date=day,
        open=Decimal(open_) if open_ is not None else price,
        high=price,
        low=price,
        close=price,
        volume=Decimal("1000"),
    )


def test_republic_day_evening_uses_the_previous_session() -> None:
    now = datetime.fromisoformat("2026-10-29T19:00:00+03:00")
    assert session_date(now) == date(2026, 10, 28)


def test_weekend_and_monday_morning_use_friday() -> None:
    saturday = datetime.fromisoformat("2026-12-05T12:00:00+03:00")
    monday_morning = datetime.fromisoformat("2026-12-07T10:00:00+03:00")
    assert session_date(saturday) == date(2026, 12, 4)
    assert session_date(monday_morning) == date(2026, 12, 4)


def test_session_close_includes_today() -> None:
    closed = datetime.fromisoformat("2026-12-07T18:10:00+03:00")
    assert session_date(closed) == date(2026, 12, 7)


def test_ten_percent_jump_is_allowed_and_larger_is_not() -> None:
    now = datetime.fromisoformat("2026-12-02T19:00:00+03:00")
    allowed = inspect_candles(
        [_candle(date(2026, 12, 1), "100"), _candle(date(2026, 12, 2), "110")],
        asset_type="stock",
        now=now,
    )
    assert [issue.issue_type for issue in allowed] == []
    flagged = inspect_candles(
        [_candle(date(2026, 12, 1), "100"), _candle(date(2026, 12, 2), "111")],
        asset_type="stock",
        now=now,
    )
    assert [issue.issue_type for issue in flagged] == ["suspicious_move"]


def test_nan_price_is_invalid() -> None:
    now = datetime.fromisoformat("2026-12-02T19:00:00+03:00")
    issues = inspect_candles(
        [_candle(date(2026, 12, 2), "100", open_="NaN")],
        asset_type="stock",
        now=now,
    )
    assert issues[0].issue_type == "invalid_price"


def test_silver_eight_percent_equality_is_allowed() -> None:
    now = datetime.fromisoformat("2026-12-02T19:00:00+03:00")
    allowed = inspect_candles(
        [_candle(date(2026, 12, 1), "100"), _candle(date(2026, 12, 2), "108")],
        asset_type="commodity",
        now=now,
    )
    assert [issue.issue_type for issue in allowed] == []
    flagged = inspect_candles(
        [_candle(date(2026, 12, 1), "65.24380246"), _candle(date(2026, 12, 2), "70.46638782")],
        asset_type="commodity",
        now=now,
    )
    assert flagged[0].issue_type == "suspicious_move"
    assert Decimal(flagged[0].details["change_pct"]) > Decimal("8")
    assert "8,0047" in describe(flagged[0])


def test_crypto_close_at_0245_tr_expects_the_utc_candle_from_two_calendar_days_ago() -> None:
    now = datetime.fromisoformat("2026-12-06T02:45:00+03:00")
    fresh = inspect_candles(
        [_candle(date(2026, 12, 4), "100")],
        asset_type="crypto",
        now=now,
    )
    assert fresh == []
    stale = inspect_candles(
        [_candle(date(2026, 12, 3), "100")],
        asset_type="crypto",
        now=now,
    )
    assert stale[0].issue_type == "stale_date"
    assert stale[0].details["last"] == "2026-12-03"
    assert stale[0].details["expected"] == "2026-12-04"
    assert describe(stale[0]) == "son veri 2026-12-03, beklenen 2026-12-04, atlandı"


def test_stock_bar_from_the_previous_session_is_stale_after_close() -> None:
    now = datetime.fromisoformat("2026-12-02T19:00:00+03:00")
    issues = inspect_candles(
        [_candle(date(2026, 12, 1), "100")],
        asset_type="stock",
        now=now,
    )
    assert issues[0].issue_type == "stale_date"
