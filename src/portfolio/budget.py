"""Bütçeyi en yüksek puanlı en fazla 5 sinyal arasında paylaştırır.

Tek varlığa ayrılan pay %25'i geçmez. Tavanı aşan pay, tavanın altında
kalanlara puanlarıyla orantılı olarak devredilir. Hisse adedi tam sayıya
yuvarlanır; kripto ve gümüş ondalıklı kalır.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

from src.config import ATR_STOP_MULTIPLIER, MAX_ALLOCATION_RATIO, MAX_SIGNAL_COUNT


@dataclass(frozen=True)
class BudgetCandidate:
    symbol: str
    asset_type: str
    score: Decimal
    price: Decimal
    atr: Decimal


@dataclass(frozen=True)
class Allocation:
    symbol: str
    asset_type: str
    score: Decimal
    ratio: Decimal
    amount_try: Decimal
    quantity: Decimal
    spent_try: Decimal
    stop_price: Decimal


def allocation_ratios(
    scores: dict[str, Decimal],
    max_ratio: Decimal = MAX_ALLOCATION_RATIO,
) -> dict[str, Decimal]:
    remaining = Decimal("1")
    open_scores = {key: Decimal(value) for key, value in scores.items()}
    assigned: dict[str, Decimal] = {}
    while open_scores:
        total = sum(open_scores.values(), Decimal("0"))
        if total <= 0 or remaining <= 0:
            for key in open_scores:
                assigned[key] = Decimal("0")
            break
        proposed = {key: remaining * (value / total) for key, value in open_scores.items()}
        overflows = [key for key, ratio in proposed.items() if ratio > max_ratio]
        if not overflows:
            assigned.update(proposed)
            break
        for key in overflows:
            assigned[key] = max_ratio
            remaining -= max_ratio
            del open_scores[key]
    return assigned


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def _stop(price: Decimal, atr: Decimal) -> Decimal:
    stop = price - ATR_STOP_MULTIPLIER * atr
    if stop < 0:
        return Decimal("0")
    return stop


def applied_stop(price: Decimal, atr_stop: Decimal, source: str) -> tuple[Decimal, bool]:
    """CoinGecko mumunda ATR güvenilir değil; stop fiyatın %8 altıdır."""
    if source == "coingecko":
        return price * Decimal("0.92"), True
    return atr_stop, False


def allocate(
    candidates: list[BudgetCandidate],
    budget: Decimal,
    *,
    max_count: int = MAX_SIGNAL_COUNT,
    max_ratio: Decimal = MAX_ALLOCATION_RATIO,
) -> list[Allocation]:
    ranked = sorted(candidates, key=lambda item: (-item.score, item.symbol))[:max_count]
    if not ranked or budget <= 0:
        return []
    ratios = allocation_ratios({item.symbol: item.score for item in ranked}, max_ratio=max_ratio)
    allocations: list[Allocation] = []
    for item in ranked:
        ratio = ratios.get(item.symbol, Decimal("0"))
        amount = _money(budget * ratio)
        if item.price <= 0 or amount <= 0:
            quantity = Decimal("0")
            spent = Decimal("0")
        elif item.asset_type == "stock":
            quantity = (amount / item.price).to_integral_value(rounding=ROUND_DOWN)
            spent = _money(quantity * item.price)
        else:
            quantity = (amount / item.price).quantize(Decimal("0.00000001"), rounding=ROUND_DOWN)
            spent = _money(quantity * item.price)
        allocations.append(
            Allocation(
                symbol=item.symbol,
                asset_type=item.asset_type,
                score=item.score,
                ratio=ratio,
                amount_try=amount,
                quantity=quantity,
                spent_try=spent,
                stop_price=_stop(item.price, item.atr),
            )
        )
    return allocations
