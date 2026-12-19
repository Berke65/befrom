"""Varlık evreni ve varsayılan kural ağırlıklarını veritabanına yazar."""

from __future__ import annotations

import csv
import logging
import secrets

from src.config import (
    ASSET_TYPES,
    BENCHMARK_SYMBOLS,
    DEFAULT_FEE_RATES,
    DEFAULT_RULE_WEIGHTS,
    DEPOSIT_WITHHOLDING,
    GOLD_FUTURES_SYMBOL,
    GOLD_SYMBOL,
    SILVER_FUTURES_SYMBOL,
    SILVER_SYMBOL,
    USDTRY_SYMBOL,
    XU100_SYMBOL,
    assets_csv_path,
)
from src.db.models import AssetType
from src.db.repository import Repository

logger = logging.getLogger(__name__)


def to_storage_symbol(kod: str, asset_type: str) -> str:
    """CSV kodunu veri kaynağının beklediği sembole çevirir."""
    code = kod.strip().upper()
    if code in {"USDTRY", "USDTRY=X"}:
        return USDTRY_SYMBOL
    if code in {"SI=F", "SI"}:
        return SILVER_FUTURES_SYMBOL
    if code in {"XAG_GRAM", "GUMUS"}:
        return SILVER_SYMBOL
    if code in {"GC=F", "GC"}:
        return GOLD_FUTURES_SYMBOL
    if code in {"XAU_GRAM", "ALTIN"}:
        return GOLD_SYMBOL
    if code in {"XU100", "XU100.IS"}:
        return XU100_SYMBOL
    if asset_type == "stock":
        return code if code.endswith(".IS") else f"{code}.IS"
    if asset_type == "crypto":
        return code if "/" in code else f"{code}/TRY"
    return code


def _flag(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "evet", "yes"}


def seed_assets(repo: Repository) -> int:
    """CSV kaynak kabul edilir; ad ve endeks bayrakları her çalışmada güncellenir."""
    path = assets_csv_path()
    written = 0
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for line_no, row in enumerate(reader, start=2):
            kod = (row.get("kod") or "").strip()
            name = (row.get("ad") or "").strip()
            asset_type = (row.get("tür") or "").strip().lower()
            if not kod or not name or asset_type not in ASSET_TYPES:
                logger.warning("assets.csv satır %s atlandı: eksik veya geçersiz", line_no)
                continue
            symbol = to_storage_symbol(kod, asset_type)
            repo.upsert_asset(
                symbol=symbol,
                name=name,
                asset_type=AssetType(asset_type),
                is_bist30=_flag(row.get("endeks_bist30") or ""),
                is_bist100=_flag(row.get("endeks_bist100") or ""),
                is_active=_flag(row.get("aktif") or ""),
                is_benchmark=symbol in BENCHMARK_SYMBOLS,
            )
            written += 1
    logger.info("%s varlık CSV'den işlendi", written)
    return written


def seed_settings(repo: Repository) -> None:
    """Stopaj, rastgele seed ve komisyon oranları bir kez yazılır.

    Sonraki çalışmalar değiştirmez; oran elle değiştirilirse kayıtlı sonuçlar
    evaluate'te yeniden hesaplanır ve run_logs.notes'a yazılır.
    """
    repo.ensure_setting("deposit_withholding", format(DEPOSIT_WITHHOLDING, "f"))
    repo.ensure_setting("random_seed", secrets.token_hex(16))
    for asset_type, rate in DEFAULT_FEE_RATES.items():
        repo.ensure_setting(f"fee_rate_{asset_type}", format(rate, "f"))


def seed_rule_weights(repo: Repository) -> None:
    """Eksik ağırlıkları ekler. Tabloda duran değerlerin üzerine yazmaz."""
    for asset_type in ASSET_TYPES:
        for rule_name, weight in DEFAULT_RULE_WEIGHTS.items():
            repo.ensure_rule_weight(rule_name, AssetType(asset_type), weight)
    logger.info("Kural ağırlıkları kontrol edildi")
