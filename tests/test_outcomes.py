"""Getiri penceresi ve başarı kuralı."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from src.analysis.scoring import cooldown_since
from src.data.commodities import silver_gram_candles
from src.data.crypto import drop_unclosed_daily
from src.data.types import Candle
from src.evaluation.outcomes import measure, select_window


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


def test_trading_horizon_uses_bar_count_and_beats_benchmark() -> None:
    signal = date(2026, 1, 1)
    prices = [
        _bar(signal, "100"),
        _bar(date(2026, 1, 2), "110", high="112", low="99"),
        _bar(date(2026, 1, 3), "105", high="108", low="90"),
        _bar(date(2026, 1, 6), "130"),
    ]
    window = select_window(prices, signal, 2, calendar=False, today=date(2026, 1, 6))
    assert window is not None and [bar.date for bar in window] == [
        date(2026, 1, 2),
        date(2026, 1, 3),
    ]
    benchmark = [_bar(signal, "200"), _bar(date(2026, 1, 3), "204")]
    draft = measure(Decimal("100"), window, benchmark, signal, 2)
    assert draft is not None
    assert draft.return_pct == Decimal("5")
    assert draft.max_gain_pct == Decimal("12")
    assert draft.max_drawdown_pct == Decimal("-10")
    assert draft.benchmark_return_pct == Decimal("2")
    assert draft.is_success is True


def test_equal_benchmark_is_not_success() -> None:
    signal = date(2026, 1, 1)
    prices = [_bar(date(2026, 1, 2), "110")]
    benchmark = [_bar(signal, "100"), _bar(date(2026, 1, 2), "110")]
    draft = measure(Decimal("100"), prices, benchmark, signal, 1)
    assert draft is not None
    assert draft.is_success is False


def test_calendar_horizon_waits_until_the_target_date() -> None:
    signal = date(2026, 1, 1)
    prices = [_bar(date(2026, 1, 8), "110")]
    assert select_window(prices, signal, 7, calendar=True, today=date(2026, 1, 7)) is None
    window = select_window(prices, signal, 7, calendar=True, today=date(2026, 1, 8))
    assert window is not None and window[-1].date == date(2026, 1, 8)


def test_missing_benchmark_is_not_success() -> None:
    draft = measure(
        Decimal("100"),
        [_bar(date(2026, 1, 2), "110")],
        [],
        date(2026, 1, 1),
        1,
    )
    assert draft is not None
    assert draft.benchmark_return_pct is None
    assert draft.is_success is False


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


def test_short_history_window_is_not_ready() -> None:
    signal = date(2026, 1, 1)
    prices = [_bar(signal + timedelta(days=1), "101")]
    assert select_window(prices, signal, 5, calendar=False, today=date(2026, 1, 10)) is None
