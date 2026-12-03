"""pandas-ta göstergelerinin beklenen kolonları üretmesi."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from src.analysis.indicators import compute_indicators, frame_ready
from src.data.types import Candle


def test_indicators_are_ready_after_260_bars() -> None:
    start = date(2024, 1, 1)
    price = Decimal("100")
    candles: list[Candle] = []
    for offset in range(260):
        price = (price * Decimal("1.001")).quantize(Decimal("0.0001"))
        high = (price * Decimal("1.01")).quantize(Decimal("0.0001"))
        low = (price * Decimal("0.99")).quantize(Decimal("0.0001"))
        candles.append(
            Candle(
                date=start + timedelta(days=offset),
                open=price,
                high=high,
                low=low,
                close=price,
                volume=Decimal("1000"),
            )
        )
    frame = compute_indicators(candles)
    assert frame_ready(frame)
    last = frame.iloc[-1]
    assert last["sma20"] > 0
    assert last["sma200"] > 0
    assert last["atr"] > 0
    assert last["low_52w"] <= last["close"] <= last["high_52w"]


def _wilder_rsi(closes: list[float], period: int = 14) -> float:
    """pandas-ta ile aynı Wilder yumuşatması: ilk değişim tohum, sonra RMA."""
    deltas = [closes[index] - closes[index - 1] for index in range(1, len(closes))]
    gains = [max(delta, 0.0) for delta in deltas]
    losses = [max(-delta, 0.0) for delta in deltas]

    def rma(values: list[float]) -> float:
        alpha = 1.0 / period
        average = values[0]
        for value in values[1:]:
            average = (1.0 - alpha) * average + alpha * value
        return average

    avg_loss = rma(losses)
    if avg_loss == 0:
        return 100.0
    rs = rma(gains) / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def test_sma20_and_rsi14_match_an_independent_series() -> None:
    start = date(2025, 1, 1)
    closes = [100.0 + ((offset % 11) - 5) * 0.7 for offset in range(80)]
    candles = [
        Candle(
            date=start + timedelta(days=offset),
            open=Decimal(str(close)),
            high=Decimal(str(close + 1)),
            low=Decimal(str(close - 1)),
            close=Decimal(str(close)),
            volume=Decimal("1000"),
        )
        for offset, close in enumerate(closes)
    ]
    last = compute_indicators(candles).iloc[-1]
    expected_sma = sum(closes[-20:]) / 20
    assert last["sma20"] == pytest.approx(expected_sma, rel=1e-6, abs=1e-6)
    assert last["rsi"] == pytest.approx(_wilder_rsi(closes), rel=1e-9, abs=1e-9)
