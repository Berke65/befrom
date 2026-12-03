"""BTC/TRY için üç fiyat kaynağına tek istek. Tarama ve veritabanı yok."""

from __future__ import annotations

import logging
import sys

from src.data.crypto import (
    binance_klines_params,
    btcturk_klines_params,
    coingecko_ohlc_params,
    probe_source,
)
from src.logging_setup import setup_logging

logger = logging.getLogger(__name__)


def main() -> int:
    setup_logging()
    symbol = "BTC/TRY"
    probes = (
        ("binance", binance_klines_params(symbol)),
        ("btcturk", btcturk_klines_params(symbol)),
        ("coingecko", coingecko_ohlc_params(symbol)),
    )
    for name, (url, params) in probes:
        status, body = probe_source(symbol, url, params)
        logger.info("%s HTTP %s %s params=%s", name, status, url, params)
        logger.info("%s gövde: %s", name, " ".join(body.split()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
