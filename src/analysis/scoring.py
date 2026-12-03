"""Kural puanı. Ağırlıklar çağıran tarafından rule_weights tablosundan gelir."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import pandas as pd

from src.config import (
    COOLDOWN_DAYS,
    DEFAULT_RULE_WEIGHTS,
    MACD_CROSS_LOOKBACK,
    NEAR_52W_LOW_BAND,
    PULLBACK_BAND,
    RSI_OVERSOLD,
    RSI_RECOVERY_HIGH,
    RSI_RECOVERY_LOOKBACK,
    RSI_RECOVERY_LOW,
    RULE_NAMES,
    SCORE_THRESHOLD,
    VOLUME_SPIKE_RATIO,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RuleHit:
    rule: str
    weight: Decimal


@dataclass(frozen=True)
class ScoreResult:
    total: Decimal
    hits: list[RuleHit]
    snapshot: dict[str, float]


def is_actionable(total: Decimal) -> bool:
    return total >= SCORE_THRESHOLD


def cooldown_since(today: date, days: int = COOLDOWN_DAYS) -> date:
    """Bu tarihten itibaren (eşit dahil) sinyal varsa yenisi yazılmaz."""
    return today - timedelta(days=days)


def is_within_cooldown(signal_date: date, today: date, days: int = COOLDOWN_DAYS) -> bool:
    return signal_date >= cooldown_since(today, days)


def _decimal(value: object) -> Decimal:
    return Decimal(str(value))


def _resolve_weights(weights: dict[str, Decimal]) -> dict[str, Decimal]:
    resolved: dict[str, Decimal] = {}
    for name in RULE_NAMES:
        if name in weights:
            resolved[name] = Decimal(weights[name])
        else:
            resolved[name] = DEFAULT_RULE_WEIGHTS[name]
            logger.warning("%s ağırlığı tabloda yok, varsayılan kullanıldı", name)
    return resolved


def _macd_crossed_up(frame: pd.DataFrame) -> bool:
    start = max(len(frame) - MACD_CROSS_LOOKBACK, 1)
    for index in range(start, len(frame)):
        previous = frame.iloc[index - 1]
        current = frame.iloc[index]
        if any(pd.isna(previous[column]) or pd.isna(current[column]) for column in ("macd", "macd_signal")):
            continue
        crossed = float(previous["macd"]) <= float(previous["macd_signal"]) and float(
            current["macd"]
        ) > float(current["macd_signal"])
        if crossed:
            return True
    return False


def _round(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.0001")))


def _snapshot(last: pd.Series, volume_avg: Decimal) -> dict[str, float]:
    close = _decimal(last["close"])
    low_52 = _decimal(last["low_52w"])
    high_52 = _decimal(last["high_52w"])
    volume = _decimal(last["volume"])
    distance_low = (close - low_52) / low_52 * Decimal("100") if low_52 > 0 else Decimal("0")
    distance_high = (high_52 - close) / high_52 * Decimal("100") if high_52 > 0 else Decimal("0")
    volume_ratio = volume / volume_avg if volume_avg > 0 else Decimal("0")
    return {
        "rsi": _round(_decimal(last["rsi"])),
        "sma20": _round(_decimal(last["sma20"])),
        "sma50": _round(_decimal(last["sma50"])),
        "sma200": _round(_decimal(last["sma200"])),
        "macd": _round(_decimal(last["macd"])),
        "macd_signal": _round(_decimal(last["macd_signal"])),
        "macd_hist": _round(_decimal(last["macd_hist"])),
        "atr": _round(_decimal(last["atr"])),
        "volume": _round(volume),
        "volume_avg_20": _round(volume_avg),
        "volume_ratio": _round(volume_ratio),
        "low_52w": _round(low_52),
        "high_52w": _round(high_52),
        "distance_to_low_pct": _round(distance_low),
        "distance_to_high_pct": _round(distance_high),
        "close": _round(close),
    }


def score_latest(frame: pd.DataFrame, weights: dict[str, Decimal]) -> ScoreResult:
    """Son kapanmış mum için kural puanını hesaplar.

    rsi_recovery: RSI 30 ile 45 arasında (sınırlar dahil), dünden yüksek
    ve 3 gün öncesine göre de yükselmiş.
    near_52w_low yalnızca yükselen trend yokken ceza yazar.
    """
    needed = RSI_RECOVERY_LOOKBACK + 1
    if len(frame) < needed:
        raise ValueError("Puanlama için yeterli mum yok")

    resolved = _resolve_weights(weights)
    last = frame.iloc[-1]
    previous = frame.iloc[-2]
    close = _decimal(last["close"])
    sma200 = _decimal(last["sma200"])
    sma50 = _decimal(last["sma50"])
    rsi = _decimal(last["rsi"])
    volume = _decimal(last["volume"])
    volume_avg = _decimal(last["volume_avg_20"])
    low_52 = _decimal(last["low_52w"])

    trend_up = close > sma200
    hits: list[RuleHit] = []

    def add(rule: str, condition: bool) -> None:
        if condition:
            hits.append(RuleHit(rule=rule, weight=resolved[rule]))

    add("trend_up", trend_up)
    near_sma50 = sma50 > 0 and abs(close - sma50) / sma50 <= PULLBACK_BAND
    add("pullback_sma50", trend_up and near_sma50)
    add("rsi_oversold", rsi < RSI_OVERSOLD)

    rsi_three_days_ago = _decimal(frame.iloc[-1 - RSI_RECOVERY_LOOKBACK]["rsi"])
    recovering = (
        RSI_RECOVERY_LOW <= rsi <= RSI_RECOVERY_HIGH
        and rsi > _decimal(previous["rsi"])
        and rsi > rsi_three_days_ago
    )
    add("rsi_recovery", recovering)
    add("macd_cross_up", _macd_crossed_up(frame))

    positive_day = close > _decimal(previous["close"])
    if frame.attrs.get("volume_known", True):
        volume_spike = volume_avg > 0 and volume >= VOLUME_SPIKE_RATIO * volume_avg and positive_day
        add("volume_spike", volume_spike)
    else:
        logger.info("Hacim verisi yok, volume_spike atlandı")

    near_low = low_52 > 0 and (close - low_52) / low_52 <= NEAR_52W_LOW_BAND
    add("near_52w_low", near_low and not trend_up)

    total = sum((hit.weight for hit in hits), Decimal("0"))
    return ScoreResult(total=total, hits=hits, snapshot=_snapshot(last, volume_avg))
