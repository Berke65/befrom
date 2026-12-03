"""Fazla satış girişte reddedilir."""

from decimal import Decimal

import pytest
from src.portfolio.guards import Oversell, assert_sell_fits
from tests.memory_repository import MemoryRepository


def test_sell_above_the_held_quantity_is_refused() -> None:
    repo = MemoryRepository()
    repo.trades.append(
        {"asset_id": 1, "tx_type": "buy", "quantity": Decimal("10"), "is_cancelled": False}
    )
    with pytest.raises(Oversell, match="Eldeki miktardan fazla satılamaz"):
        repo.record_sell(asset_id=1, quantity=Decimal("11"))
    assert_sell_fits(Decimal("10"), Decimal("10"))
