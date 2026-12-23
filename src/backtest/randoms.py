"""Geriye dönük test: aynı gün eşleşen rastgele seçim (docs/BACKTEST.md §5).

Seçim canlıdaki pick_random / rank_symbols ile yapılır; tekrar i'nin tohumu
f"{prefix}-{i}". Havuzdaki her (varlık, gün) bir kez ölçülür (önbellek); tekrarlar
yalnız seçim yapar. Sonucu değiştirmez: aynı (varlık, gün, stop) aynı ölçümü verir.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from src.backtest.positions import PositionResult
from src.portfolio.random_book import Eligible, pick_random


@dataclass(frozen=True)
class RandomDay:
    asset_type: str
    day: date
    count: int
    draws: int
    draws_used: int
    mean_net_pct: Decimal | None
    """Ölçülebilir pozisyonu olan tekrarların ortalaması (her tekrar: seçilenlerin ortalaması)."""
    draws_used_ex_jump: int | None
    mean_net_pct_ex_jump: Decimal | None
    """Duyarlılık 2 (yalnız hisse): sıçrama sınırını aşan pozisyonlar çıkarılarak."""


def draw_seed(prefix: str, index: int) -> str:
    return f"{prefix}-{index}"


def _mean(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    return sum(values, Decimal("0")) / Decimal(len(values))


def random_day(
    *,
    asset_type: str,
    day: date,
    count: int,
    eligible: list[Eligible],
    budget: Decimal,
    draws: int,
    prefix: str,
    measure: Callable[[str, date, Decimal, Decimal], PositionResult],
    jump_limit_pct: Decimal | None,
) -> tuple[RandomDay, list[tuple[str, Decimal, PositionResult, int]]]:
    """(özet, havuz ölçümleri). measure(symbol, day, stop, quantity) önbellekli olmalı.

    Havuz ölçümleri: (sembol, stop, sonuç, seçilme sayısı); randoms.csv'ye yazılır.
    """
    per_draw: list[Decimal] = []
    per_draw_ex: list[Decimal] = []
    picked: dict[tuple[str, Decimal], list] = {}
    for index in range(draws):
        states = pick_random(
            draw_seed(prefix, index), budget, {(asset_type, day): count}, set(), eligible, []
        )
        nets: list[Decimal] = []
        nets_ex: list[Decimal] = []
        for state in states:
            result = measure(state.symbol, state.signal_date, state.stop_price, state.quantity)
            slot = picked.setdefault((state.symbol, state.stop_price), [result, 0])
            slot[1] += 1
            if not result.measurable or result.net_return_pct is None:
                continue
            nets.append(result.net_return_pct)
            change = result.max_daily_close_change_pct
            if jump_limit_pct is not None and (change is None or change <= jump_limit_pct):
                nets_ex.append(result.net_return_pct)
        mean = _mean(nets)
        if mean is not None:
            per_draw.append(mean)
        mean_ex = _mean(nets_ex)
        if mean_ex is not None:
            per_draw_ex.append(mean_ex)
    summary = RandomDay(
        asset_type=asset_type,
        day=day,
        count=count,
        draws=draws,
        draws_used=len(per_draw),
        mean_net_pct=_mean(per_draw),
        draws_used_ex_jump=None if jump_limit_pct is None else len(per_draw_ex),
        mean_net_pct_ex_jump=None if jump_limit_pct is None else _mean(per_draw_ex),
    )
    pool = [
        (symbol, stop, result, times)
        for (symbol, stop), (result, times) in sorted(picked.items(), key=lambda item: item[0])
    ]
    return summary, pool
