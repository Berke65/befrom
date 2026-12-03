"""Puanlama kurallarının temel davranışları."""

from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
from src.analysis.scoring import cooldown_since, is_actionable, is_within_cooldown, score_latest
from src.config import DEFAULT_RULE_WEIGHTS


def _frame(**overrides: object) -> pd.DataFrame:
    base = {
        "date": date(2026, 1, 1),
        "open": 99.0,
        "high": 101.0,
        "low": 98.0,
        "close": 100.0,
        "volume": 1000.0,
        "rsi": 50.0,
        "sma20": 90.0,
        "sma50": 100.0,
        "sma200": 80.0,
        "macd": 0.0,
        "macd_signal": 0.1,
        "macd_hist": -0.1,
        "atr": 5.0,
        "volume_avg_20": 1000.0,
        "low_52w": 70.0,
        "high_52w": 130.0,
    }
    rows = []
    for offset in range(6):
        row = dict(base)
        row["date"] = date(2026, 1, 1) + timedelta(days=offset)
        rows.append(row)
    frame = pd.DataFrame(rows)
    for key, value in overrides.items():
        if isinstance(value, list):
            frame.loc[frame.index[-len(value) :], key] = value
        else:
            frame.loc[frame.index[-1], key] = value
    return frame


def _rules(result) -> set[str]:
    return {hit.rule for hit in result.hits}


def test_trend_and_pullback_stay_under_threshold() -> None:
    result = score_latest(_frame(), DEFAULT_RULE_WEIGHTS)
    assert result.total == Decimal("4")
    assert _rules(result) == {"trend_up", "pullback_sma50"}
    assert is_actionable(result.total) is False


def test_table_weight_overrides_default() -> None:
    weights = dict(DEFAULT_RULE_WEIGHTS)
    weights["trend_up"] = Decimal("3")
    result = score_latest(_frame(), weights)
    assert result.total == Decimal("5")
    assert is_actionable(result.total) is True


def test_signal_when_macd_and_volume_join_the_trend() -> None:
    frame = _frame(
        close=[99.0, 100.0],
        volume=[1000.0, 2000.0],
        macd=[0.0, 0.2],
        macd_signal=[0.1, 0.1],
    )
    result = score_latest(frame, DEFAULT_RULE_WEIGHTS)
    assert {"macd_cross_up", "volume_spike", "trend_up", "pullback_sma50"} <= _rules(result)
    assert result.total == Decimal("6")


def test_pullback_requires_uptrend() -> None:
    result = score_latest(_frame(close=90.0, sma200=100.0, sma50=90.0), DEFAULT_RULE_WEIGHTS)
    assert "pullback_sma50" not in _rules(result)
    assert "trend_up" not in _rules(result)


def test_rsi_boundaries_are_exclusive_between_rules() -> None:
    oversold = score_latest(_frame(rsi=29.99), DEFAULT_RULE_WEIGHTS)
    assert "rsi_oversold" in _rules(oversold)
    assert "rsi_recovery" not in _rules(oversold)

    at_thirty = score_latest(
        _frame(rsi=[28.0, 29.0, 29.5, 30.0]),
        DEFAULT_RULE_WEIGHTS,
    )
    assert "rsi_oversold" not in _rules(at_thirty)
    assert "rsi_recovery" in _rules(at_thirty)

    at_forty_five = score_latest(
        _frame(rsi=[40.0, 41.0, 44.0, 45.0]),
        DEFAULT_RULE_WEIGHTS,
    )
    assert "rsi_recovery" in _rules(at_forty_five)

    above = score_latest(_frame(rsi=[40.0, 42.0, 44.0, 45.01]), DEFAULT_RULE_WEIGHTS)
    assert "rsi_recovery" not in _rules(above)


def test_old_macd_cross_is_ignored() -> None:
    frame = _frame()
    frame.loc[:, "macd"] = 0.0
    frame.loc[:, "macd_signal"] = 0.1
    frame.loc[1, "macd"] = 0.2
    result = score_latest(frame, DEFAULT_RULE_WEIGHTS)
    assert "macd_cross_up" not in _rules(result)


def test_near_52w_low_penalizes_only_without_uptrend() -> None:
    falling = score_latest(
        _frame(close=72.0, sma200=80.0, sma50=90.0, low_52w=70.0),
        DEFAULT_RULE_WEIGHTS,
    )
    assert _rules(falling) == {"near_52w_low"}
    assert falling.total == Decimal("-1")

    rising = score_latest(
        _frame(close=105.0, sma200=100.0, sma50=50.0, low_52w=100.0),
        DEFAULT_RULE_WEIGHTS,
    )
    assert "near_52w_low" not in _rules(rising)
    assert "trend_up" in _rules(rising)


def test_penalty_uses_table_weight() -> None:
    weights = dict(DEFAULT_RULE_WEIGHTS)
    weights["near_52w_low"] = Decimal("-3")
    result = score_latest(
        _frame(close=72.0, sma200=80.0, sma50=90.0, low_52w=70.0),
        weights,
    )
    assert result.total == Decimal("-3")


def test_volume_spike_starts_at_one_and_a_half_times() -> None:
    exact = score_latest(
        _frame(close=[99.0, 100.0], volume=[1000.0, 1500.0]),
        DEFAULT_RULE_WEIGHTS,
    )
    assert "volume_spike" in _rules(exact)
    below = score_latest(
        _frame(close=[99.0, 100.0], volume=[1000.0, 1499.0]),
        DEFAULT_RULE_WEIGHTS,
    )
    assert "volume_spike" not in _rules(below)


def test_missing_volume_skips_the_spike_rule(caplog) -> None:
    frame = _frame(close=[99.0, 100.0], volume=[1000.0, 5000.0])
    frame.attrs["volume_known"] = False
    with caplog.at_level("INFO"):
        result = score_latest(frame, DEFAULT_RULE_WEIGHTS)
    assert "volume_spike" not in _rules(result)
    assert "volume_spike atlandı" in caplog.text


def test_cooldown_includes_the_tenth_calendar_day() -> None:
    signal_date = date(2026, 12, 3)
    assert cooldown_since(date(2026, 12, 13)) == signal_date
    assert is_within_cooldown(signal_date, date(2026, 12, 13)) is True
    assert is_within_cooldown(signal_date, date(2026, 12, 14)) is False
