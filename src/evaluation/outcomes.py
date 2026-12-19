"""Ölçüm ufukları.

Hisse ve gümüş ufku işlem günüdür (sonraki mum sayısı).
Kripto ufku takvim günüdür. Getiri hesabı burada değil, tek ölçüm tanımının
bulunduğu src/evaluation/measure.py'dedir. Eski tanımın (sinyal günü
kapanışından giriş, komisyonsuz) sonuçları signal_outcomes tablosunda arşivdir.
"""

from __future__ import annotations

from src.config import COMMODITY_HORIZONS, CRYPTO_HORIZONS, STOCK_HORIZONS


def horizons_for(asset_type: str) -> tuple[int, ...]:
    if asset_type == "crypto":
        return CRYPTO_HORIZONS
    if asset_type == "commodity":
        return COMMODITY_HORIZONS
    return STOCK_HORIZONS


def uses_calendar_days(asset_type: str) -> bool:
    return asset_type == "crypto"
