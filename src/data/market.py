"""Hisse, kripto ve gram gümüş fiyatlarını tek girişten toplar."""

from __future__ import annotations

import logging
from decimal import Decimal

from src.config import (
    GOLD_FUTURES_SYMBOL,
    GOLD_SYMBOL,
    SILVER_FUTURES_SYMBOL,
    SILVER_SYMBOL,
    USDTRY_SYMBOL,
)
from src.data.candles import closed_candles
from src.data.commodities import silver_gram_candles
from src.data.crypto import fetch_crypto_ohlcv
from src.data.stocks import fetch_yahoo_symbols
from src.data.types import Candle, PriceTarget
from src.validation.quality import QualityIssue

logger = logging.getLogger(__name__)

_SESSION_SYMBOLS = {
    SILVER_FUTURES_SYMBOL,
    GOLD_FUTURES_SYMBOL,
    USDTRY_SYMBOL,
    SILVER_SYMBOL,
    GOLD_SYMBOL,
}


def _log_silver_window(silver_usd: list[Candle], usdtry: list[Candle]) -> None:
    """Son 10 günün ons, kur ve gram kapanışını tam hassasiyetle yazar.

    Tarihler birebir eşleşmeyen günler gram hesabına girmez; ileri doldurma yoktur.
    """
    si = {candle.date: candle.close for candle in silver_usd}
    fx = {candle.date: candle.close for candle in usdtry}
    gram = silver_gram_candles(silver_usd, usdtry)
    window = gram[-10:]
    logger.info("Gram gümüş son %s gün: tarih SI=F USDTRY gram değişim%%", len(window))
    previous = gram[-11] if len(gram) > 10 else None
    for bar in window:
        change = "-"
        if previous is not None and previous.close > 0:
            change = format((bar.close / previous.close - 1) * Decimal("100"), "f")
        logger.info(
            "%s SI=%s USDTRY=%s gram=%s değişim=%s",
            bar.date.isoformat(),
            format(si[bar.date], "f"),
            format(fx[bar.date], "f"),
            format(bar.close, "f"),
            change,
        )
        previous = bar
    if not window:
        return
    start = window[0].date
    recent = [day for day in sorted(set(si) | set(fx)) if day >= start]
    only_si = [day.isoformat() for day in recent if day in si and day not in fx]
    only_fx = [day.isoformat() for day in recent if day in fx and day not in si]
    logger.info("Son pencerede yalnız SI=F: %s", only_si or "yok")
    logger.info("Son pencerede yalnız USDTRY: %s", only_fx or "yok")


def _error(symbol: str, message: str) -> dict[str, str]:
    return {"symbol": symbol, "stage": "fiyat", "message": message[:500]}


def _session_type(symbol: str) -> str:
    if symbol in _SESSION_SYMBOLS:
        return "commodity"
    return "stock"


def collect_prices(
    targets: list[PriceTarget],
) -> tuple[dict[str, list[Candle]], list[dict[str, str]], dict[str, list[QualityIssue]]]:
    errors: list[dict[str, str]] = []
    issues: dict[str, list[QualityIssue]] = {}
    result: dict[str, list[Candle]] = {}
    yahoo_symbols: list[str] = []
    crypto_symbols: list[str] = []
    wants_silver = False
    wants_gold = False

    for target in targets:
        if target.symbol == SILVER_SYMBOL:
            wants_silver = True
            continue
        if target.symbol == GOLD_SYMBOL:
            wants_gold = True
            continue
        if target.asset_type == "crypto":
            crypto_symbols.append(target.symbol)
        else:
            yahoo_symbols.append(target.symbol)

    if wants_silver or wants_gold:
        yahoo_symbols.append(USDTRY_SYMBOL)
    if wants_silver:
        yahoo_symbols.append(SILVER_FUTURES_SYMBOL)
    if wants_gold:
        yahoo_symbols.append(GOLD_FUTURES_SYMBOL)

    yahoo_symbols = list(dict.fromkeys(yahoo_symbols))
    crypto_symbols = list(dict.fromkeys(crypto_symbols))

    if yahoo_symbols:
        downloaded = fetch_yahoo_symbols(yahoo_symbols)
        for symbol in yahoo_symbols:
            candles = closed_candles(
                downloaded.get(symbol, []),
                asset_type=_session_type(symbol),
            )
            if candles:
                result[symbol] = candles
            else:
                errors.append(_error(symbol, "Yahoo fiyatı boş döndü"))

    if wants_silver:
        silver_usd = result.get(SILVER_FUTURES_SYMBOL, [])
        usdtry = result.get(USDTRY_SYMBOL, [])
        if silver_usd and usdtry:
            _log_silver_window(silver_usd, usdtry)
            silver = closed_candles(
                silver_gram_candles(silver_usd, usdtry),
                asset_type="commodity",
            )
            if silver:
                result[SILVER_SYMBOL] = silver
            else:
                errors.append(_error(SILVER_SYMBOL, "Gram gümüş serisi boş kaldı"))
        else:
            errors.append(_error(SILVER_SYMBOL, "SI=F veya USDTRY serisi eksik"))

    if wants_gold:
        gold_usd = result.get(GOLD_FUTURES_SYMBOL, [])
        usdtry = result.get(USDTRY_SYMBOL, [])
        if gold_usd and usdtry:
            gold = closed_candles(
                silver_gram_candles(gold_usd, usdtry),
                asset_type="commodity",
            )
            if gold:
                result[GOLD_SYMBOL] = gold
            else:
                errors.append(_error(GOLD_SYMBOL, "Gram altın serisi boş kaldı"))
        else:
            errors.append(_error(GOLD_SYMBOL, "GC=F veya USDTRY serisi eksik"))

    for symbol in crypto_symbols:
        try:
            candles, issue = fetch_crypto_ohlcv(symbol)
        except Exception as exc:
            logger.warning("%s kripto fiyatı alınamadı: %s", symbol, exc)
            errors.append(_error(symbol, str(exc)))
            continue
        if issue is not None:
            issues.setdefault(symbol, []).append(issue)
        if candles:
            result[symbol] = candles
        else:
            errors.append(_error(symbol, "Kripto fiyatı boş döndü"))

    return result, errors, issues
