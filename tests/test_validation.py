"""Fiyat, tarih ve sıçrama kontrolleri."""

import statistics
from datetime import date, datetime, timedelta
from decimal import Decimal

from src.config import TIMEZONE
from src.data.types import Candle
from src.validation.calendar import add_sessions, is_session_day, session_date
from src.validation.quality import describe, inspect_candles, silver_jump_limit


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


def test_silver_holiday_gap_uses_volatility_instead_of_eight_percent() -> None:
    day = date(2026, 6, 1)
    price = Decimal("100")
    candles = []
    for step in range(22):
        candles.append(_candle(day, format(price, "f")))
        price *= Decimal("1.04") if step % 2 == 0 else Decimal("0.96")
        day = add_sessions(day, 1)
    last = candles[-1]
    gap_day = add_sessions(last.date, 10)
    candles.append(_candle(gap_day, format(last.close * Decimal("1.10"), "f")))
    now = datetime(gap_day.year, gap_day.month, gap_day.day, 19, 0, tzinfo=TIMEZONE)
    issues = inspect_candles(candles, asset_type="commodity", now=now)
    assert [issue.issue_type for issue in issues if issue.issue_type == "suspicious_move"] == []
    next_day = add_sessions(last.date, 1)
    adjacent = inspect_candles(
        [last, _candle(next_day, format(last.close * Decimal("1.10"), "f"))],
        asset_type="commodity",
        now=datetime(next_day.year, next_day.month, next_day.day, 19, 0, tzinfo=TIMEZONE),
    )
    assert any(issue.issue_type == "suspicious_move" for issue in adjacent)


def _sessions_until(last: date, count: int) -> list[date]:
    days: list[date] = []
    day = last
    while len(days) < count:
        if is_session_day(day):
            days.append(day)
        day -= timedelta(days=1)
    return list(reversed(days))


def _alternating(days: list[date], up: str, down: str) -> list[Candle]:
    price = Decimal("100")
    candles = []
    for step, day in enumerate(days):
        candles.append(_candle(day, format(price, "f")))
        price *= Decimal(up) if step % 2 == 0 else Decimal(down)
    return candles


def test_silver_gap_limit_never_drops_below_eight_percent_on_27_11_2026() -> None:
    history = _alternating(_sessions_until(date(2026, 11, 25), 21), "1.034", "0.966")
    last = history[-1]
    candles = [*history, _candle(date(2026, 11, 27), format(last.close * Decimal("1.06"), "f"))]
    window = history[-21:]
    returns = [right.close / left.close - 1 for left, right in zip(window, window[1:], strict=False)]
    old_limit = statistics.stdev(returns) * Decimal(2).sqrt()
    assert Decimal("0.04") < old_limit < Decimal("0.06")
    assert silver_jump_limit(candles, len(candles) - 1) == Decimal("0.08")
    now = datetime(2026, 11, 27, 19, 0, tzinfo=TIMEZONE)
    issues = inspect_candles(candles, asset_type="commodity", now=now)
    assert [issue for issue in issues if issue.issue_type == "suspicious_move"] == []


def test_silver_gap_limit_is_at_least_eight_percent_for_any_volatility() -> None:
    for up, down in [("1.001", "0.999"), ("1.01", "0.99"), ("1.03", "0.97"), ("1.06", "0.94")]:
        history = _alternating(_sessions_until(date(2026, 11, 25), 21), up, down)
        for gap in (2, 3, 4, 10, 15):
            jumped = history[-1].date + timedelta(days=gap)
            candles = [*history, _candle(jumped, format(history[-1].close, "f"))]
            assert silver_jump_limit(candles, len(candles) - 1) >= Decimal("0.08")
    short = [_candle(date(2026, 11, 25), "100"), _candle(date(2026, 11, 30), "100")]
    assert silver_jump_limit(short, 1) == Decimal("0.08")
