"""Aynı gün, kaliteyi geçen evrenden, sistemin sinyal sayısı kadar rastgele seçim.

Sıra sha256(seed, tarih, varlık sınıfı, sembol) ile kurulur. Python hash() kullanılmaz.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from src.portfolio.budget import BudgetCandidate, allocate, applied_stop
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


def place_random(
    repo,
    budget: Decimal,
    created: list[tuple[str, date]],
    eligible: list[Eligible],
) -> None:
    counts: dict[tuple[str, date], int] = {}
    for asset_type, day in created:
        counts[(asset_type, day)] = counts.get((asset_type, day), 0) + 1
    if not counts:
        return
    seed = repo.ensure_setting("random_seed", _fresh_seed())
    existing = {
        (row.asset_type, row.signal_date)
        for row in repo.list_paper("random")
    }
    chosen: list[BudgetCandidate] = []
    meta: dict[str, Eligible] = {}
    for (asset_type, day), count in counts.items():
        if count <= 0 or (asset_type, day) in existing:
            continue
        pool = [
            item
            for item in eligible
            if item.asset_type == asset_type and item.signal_date == day
        ]
        ranked = rank_symbols(seed, day, asset_type, [item.symbol for item in pool])
        by_symbol = {item.symbol: item for item in pool}
        for symbol in ranked[:count]:
            item = by_symbol[symbol]
            chosen.append(
                BudgetCandidate(
                    symbol=item.symbol,
                    asset_type=item.asset_type,
                    score=Decimal("1"),
                    price=item.price,
                    atr=item.atr,
                )
            )
            meta[item.symbol] = item
    for allocation in allocate(chosen, budget):
        item = meta[allocation.symbol]
        stop, _low_confidence = applied_stop(item.price, allocation.stop_price, item.source)
        repo.save_paper(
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


def _fresh_seed() -> str:
    return secrets.token_hex(16)
