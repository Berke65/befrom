"""Satış, eldeki miktarı aşamaz."""

from __future__ import annotations

from decimal import Decimal


class Oversell(Exception):
    """Satış eldeki miktarı aşıyor."""


def assert_sell_fits(held: Decimal, quantity: Decimal) -> None:
    if quantity > held:
        raise Oversell("Eldeki miktardan fazla satılamaz.")
