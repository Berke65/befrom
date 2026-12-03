"""Hisse, kripto ve gram gümüş fiyatlarını tek girişten toplar."""

from __future__ import annotations

import logging

from src.config import SILVER_FUTURES_SYMBOL, SILVER_SYMBOL, USDTRY_SYMBOL
from src.data.candles import closed_candles
from src.data.commodities import silver_gram_candles
from src.data.crypto import fetch_crypto_ohlcv
from src.data.stocks import fetch_yahoo_symbols
from src.data.types import Candle, PriceTarget
from src.validation.quality import QualityIssue

logger = logging.getLogger(__name__)

_SESSION_SYMBOLS = {SILVER_FUTURES_SYMBOL, USDTRY_SYMBOL, SILVER_SYMBOL}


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

    for target in targets:
        if target.symbol == SILVER_SYMBOL:
            wants_silver = True
            continue
        if target.asset_type == "crypto":
            crypto_symbols.append(target.symbol)
        else:
            yahoo_symbols.append(target.symbol)

    if wants_silver:
        yahoo_symbols.extend([SILVER_FUTURES_SYMBOL, USDTRY_SYMBOL])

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
