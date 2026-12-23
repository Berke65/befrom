"""Aynı gün, kaliteyi geçen evrenden, sistemin sinyal sayısı kadar rastgele seçim.

Sıra sha256(seed, tarih, varlık sınıfı, sembol) ile kurulur. Python hash() kullanılmaz.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from src.portfolio.budget import (
    BudgetCandidate,
    Holding,
    allocate,
    applied_stop,
    available_budget,
    concentrated_symbols,
    max_ratio_for,
)
from src.portfolio.shadow import PaperState


@dataclass(frozen=True)
class Eligible:
    symbol: str
    asset_id: int
    asset_type: str
    signal_date: date
    price: Decimal
    atr: Decimal
    source: str


def rank_symbols(seed: str, day: date, asset_type: str, symbols: list[str]) -> list[str]:
    def key(symbol: str) -> bytes:
        payload = f"{seed}|{day.isoformat()}|{asset_type}|{symbol}".encode()
        return hashlib.sha256(payload).digest()

    return sorted(dict.fromkeys(symbols), key=key)


def pick_random(
    seed: str,
    budget: Decimal,
    counts: dict[tuple[str, date], int],
    existing: set[tuple[str, date]],
    eligible: list[Eligible],
    holdings: list[Holding],
) -> list[PaperState]:
    """Saf seçim: (sınıf, gün) başına sinyal sayısı kadar, aynı bütçe ve stop kuralıyla.

    Canlıda place_random, geriye dönük testte farklı tohumlarla doğrudan çağrılır."""
    states: list[PaperState] = []
    meta: dict[str, Eligible] = {}
    for (asset_type, day), count in counts.items():
        if count <= 0 or (asset_type, day) in existing:
            continue
        pool = [
            item
            for item in eligible
            if item.asset_type == asset_type
            and item.signal_date == day
            and item.symbol not in concentrated_symbols(holdings)
        ]
        ranked = rank_symbols(seed, day, asset_type, [item.symbol for item in pool])
        by_symbol = {item.symbol: item for item in pool}
        class_budget = available_budget(budget, asset_type, holdings)
        group: list[BudgetCandidate] = []
        for symbol in ranked[:count]:
            item = by_symbol[symbol]
            group.append(
                BudgetCandidate(
                    symbol=item.symbol,
                    asset_type=item.asset_type,
                    score=Decimal("1"),
                    price=item.price,
                    atr=item.atr,
                )
            )
            meta[symbol] = item
        for allocation in allocate(
            group,
            class_budget,
            max_count=count,
            max_ratio=max_ratio_for(budget, class_budget),
        ):
            item = meta[allocation.symbol]
            stop, _low_confidence = applied_stop(item.price, allocation.stop_price, item.source)
            states.append(
                PaperState(
                    book="random",
                    signal_id=None,
                    asset_id=item.asset_id,
                    asset_type=item.asset_type,
                    symbol=item.symbol,
                    quantity=allocation.quantity,
                    stop_price=stop,
                    signal_date=item.signal_date,
                    status="waiting_entry",
                )
            )
    return states


def place_random(
    repo,
    budget: Decimal,
    created: list[tuple[str, date]],
    eligible: list[Eligible],
    holdings: list[Holding] | None = None,
) -> None:
    counts: dict[tuple[str, date], int] = {}
    for asset_type, day in created:
        counts[(asset_type, day)] = counts.get((asset_type, day), 0) + 1
    if not counts:
        return
    held = holdings or []
    seed = repo.ensure_setting("random_seed", _fresh_seed())
    existing = {
        (row.asset_type, row.signal_date)
        for row in repo.list_paper("random")
    }
    for state in pick_random(seed, budget, counts, existing, eligible, held):
        repo.save_paper(state)


def _fresh_seed() -> str:
    return secrets.token_hex(16)
