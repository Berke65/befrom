"""Kripto TRY mumları.

Kaynak sırası: Binance data-api, BtcTurk, CoinGecko.
ccxt Binance ana adresi ABD'deki GitHub runner'larından 451 alır.
data-api.binance.vision aynı kline ucunu piyasa verisi olarak sunar; ccxt'te
bu adres hazır değildir, istek doğrudan gider.

ccxt BtcTurk fetch_ohlcv günlük mumda resolution olarak "1 d" yollar ve
`from` alanını negatif yazar. BtcTurk bunu INVALID_REQUEST_ERROR ile reddeder.
Günlük mum graph-api kline ucundan, resolution=1D ve pozitif unix saniye ile alınır.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import requests

from src.config import (
    CROSSCHECK_COINGECKO_MAX_DIFF,
    CROSSCHECK_MAX_DIFF,
    OHLCV_LIMIT,
    RETRY_ATTEMPTS,
    RETRY_BASE_SECONDS,
    TIMEZONE,
)
from src.data.candles import closed_candles
from src.data.types import Candle
from src.validation.quality import QualityIssue, divergence_issue

logger = logging.getLogger(__name__)

BINANCE_KLINES_URL = "https://data-api.binance.vision/api/v3/klines"
BTCTURK_KLINES_URL = "https://graph-api.btcturk.com/v1/klines/history"
COINGECKO_OHLC_URL = "https://api.coingecko.com/api/v3/coins/{coin_id}/ohlc"
COINGECKO_CHART_URL = "https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart"

COINGECKO_IDS = {
    "BTC": "bitcoin",
    "ETH": "ethereum",
    "SOL": "solana",
    "AVAX": "avalanche-2",
    "XRP": "ripple",
    "BNB": "binancecoin",
    "ADA": "cardano",
    "LINK": "chainlink",
    "DOT": "polkadot",
    "DOGE": "dogecoin",
}

_RETRY_STATUSES = {429, 500, 502, 503, 504}
_SOURCE_ORDER = ("binance", "btcturk", "coingecko")


def _decimal(value: object) -> Decimal:
    return Decimal(f"{float(value):.8f}")


def pair_id(symbol: str) -> str:
    return symbol.replace("/", "")


def coin_id(symbol: str) -> str:
    base = symbol.split("/")[0]
    try:
        return COINGECKO_IDS[base]
    except KeyError as exc:
        raise RuntimeError(f"CoinGecko kimliği yok: {symbol}") from exc


def binance_klines_params(symbol: str) -> tuple[str, dict[str, str | int]]:
    return BINANCE_KLINES_URL, {"symbol": pair_id(symbol), "interval": "1d", "limit": OHLCV_LIMIT}


def btcturk_klines_params(symbol: str) -> tuple[str, dict[str, str | int]]:
    now = int(time.time())
    return BTCTURK_KLINES_URL, {
        "symbol": pair_id(symbol),
        "resolution": "1D",
        "from": now - OHLCV_LIMIT * 86400,
        "to": now,
    }


def coingecko_ohlc_params(symbol: str) -> tuple[str, dict[str, str]]:
    return COINGECKO_OHLC_URL.format(coin_id=coin_id(symbol)), {"vs_currency": "try", "days": "365"}


def coingecko_chart_params(symbol: str) -> tuple[str, dict[str, str]]:
    return (
        COINGECKO_CHART_URL.format(coin_id=coin_id(symbol)),
        {"vs_currency": "try", "days": "365"},
    )


def drop_unclosed_daily(candles: list[Candle], now: datetime | None = None) -> list[Candle]:
    """Eski ad. Yeni kod closed_candles kullanır."""
    return closed_candles(candles, asset_type="crypto", now=now)


def _parse_rows(rows: list[list[float]], *, source: str) -> list[Candle]:
    by_date: dict[date, Candle] = {}
    for row in rows:
        opened = datetime.fromtimestamp(row[0] / 1000, tz=UTC)
        volume = _decimal(row[5]) if len(row) > 5 and row[5] is not None else Decimal("0")
        candle = Candle(
            date=opened.astimezone(TIMEZONE).date(),
            open=_decimal(row[1]),
            high=_decimal(row[2]),
            low=_decimal(row[3]),
            close=_decimal(row[4]),
            volume=volume,
            source=source,
            instant=opened,
        )
        by_date[candle.date] = candle
    ordered = [by_date[key] for key in sorted(by_date)]
    return closed_candles(ordered, asset_type="crypto")


def _sleep_backoff(attempt: int) -> None:
    time.sleep(RETRY_BASE_SECONDS * (2 ** (attempt - 1)))


def _get(url: str, params: dict) -> requests.Response:
    last_error: Exception | None = None
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            response = requests.get(url, params=params, timeout=20)
        except requests.RequestException as exc:
            last_error = exc
            logger.warning("İstek ulaşmadı %s %s: %s", url, params, exc)
        else:
            if response.status_code in _RETRY_STATUSES and attempt < RETRY_ATTEMPTS:
                logger.warning(
                    "HTTP %s %s deneme %s/%s gövde=%s",
                    response.status_code,
                    response.url,
                    attempt,
                    RETRY_ATTEMPTS,
                    response.text[:500],
                )
                last_error = RuntimeError(f"HTTP {response.status_code}")
            elif response.status_code >= 400:
                logger.warning(
                    "HTTP %s %s params=%s gövde=%s",
                    response.status_code,
                    response.url,
                    params,
                    response.text[:500],
                )
                raise RuntimeError(f"HTTP {response.status_code} {response.url}")
            else:
                return response
        if attempt < RETRY_ATTEMPTS:
            _sleep_backoff(attempt)
    raise RuntimeError(f"{url} alınamadı: {last_error}")


def _fetch_binance(symbol: str) -> list[Candle]:
    url, params = binance_klines_params(symbol)
    payload = _get(url, params).json()
    if not isinstance(payload, list) or not payload:
        raise RuntimeError(f"Binance data-api {symbol} için mum dönmedi")
    candles = _parse_rows(payload, source="binance")
    if not candles:
        raise RuntimeError(f"Binance data-api {symbol} için kapanmış mum yok")
    return candles


def _fetch_btcturk(symbol: str) -> list[Candle]:
    url, params = btcturk_klines_params(symbol)
    response = _get(url, params)
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("s") != "ok":
        logger.warning(
            "BtcTurk kline reddedildi url=%s params=%s gövde=%s",
            response.url,
            params,
            response.text[:500],
        )
        message = payload.get("message") if isinstance(payload, dict) else "boş cevap"
        raise RuntimeError(f"BtcTurk {symbol}: {message}")
    stamps = payload.get("t") or []
    if not stamps:
        raise RuntimeError(f"BtcTurk {symbol} için mum dönmedi")
    rows = []
    for index, stamp in enumerate(stamps):
        rows.append(
            [
                float(stamp) * 1000,
                payload["o"][index],
                payload["h"][index],
                payload["l"][index],
                payload["c"][index],
                payload["v"][index],
            ]
        )
    candles = _parse_rows(rows, source="btcturk")
    if not candles:
        raise RuntimeError(f"BtcTurk {symbol} için kapanmış mum yok")
    return candles


def _daily_series(candles: list[Candle]) -> bool:
    if len(candles) < 3:
        return False
    gaps = sorted((candles[index].date - candles[index - 1].date).days for index in range(1, len(candles)))
    return gaps[len(gaps) // 2] <= 1


def _chart_bar(stamp_ms: float) -> tuple[date, datetime] | None:
    """CoinGecko günlük noktası 00:00 UTC anlık fiyatıdır.

    Bu an, Binance'te bir önceki gün açılan mumun kapanışıdır. Gün içi
    "şimdi" noktası günlük kapanış değildir.
    """
    instant = datetime.fromtimestamp(float(stamp_ms) / 1000, tz=UTC)
    if instant.hour or instant.minute or instant.second or instant.microsecond:
        return None
    return instant.date() - timedelta(days=1), instant


def _parse_chart(payload: dict, *, source: str) -> list[Candle]:
    points = payload.get("prices") or []
    by_date: dict[date, tuple[datetime, Decimal]] = {}
    for stamp, price in points:
        bar = _chart_bar(float(stamp))
        if bar is None:
            continue
        day, instant = bar
        by_date[day] = (instant, _decimal(price))
    candles = []
    for day in sorted(by_date):
        instant, price = by_date[day]
        candles.append(
            Candle(
                date=day,
                open=price,
                high=price,
                low=price,
                close=price,
                volume=Decimal("0"),
                source=source,
                instant=instant,
            )
        )
    closed = closed_candles(candles, asset_type="crypto")
    if not closed:
        raise RuntimeError("CoinGecko günlük serisi boş")
    return closed


def _fetch_coingecko(symbol: str) -> list[Candle]:
    url, params = coingecko_ohlc_params(symbol)
    payload = _get(url, params).json()
    if not isinstance(payload, list) or not payload:
        raise RuntimeError(f"CoinGecko {symbol} için OHLC dönmedi")
    rows = [[row[0], row[1], row[2], row[3], row[4], None] for row in payload]
    candles = _parse_rows(rows, source="coingecko")
    if _daily_series(candles):
        return candles
    logger.warning(
        "%s CoinGecko OHLC günlük değil, market_chart günlük fiyatına geçiliyor",
        symbol,
    )
    chart_url, chart_params = coingecko_chart_params(symbol)
    chart = _get(chart_url, chart_params).json()
    return _parse_chart(chart, source="coingecko")


def _try_source(symbol: str, source: str, fetch) -> list[Candle] | None:
    try:
        return fetch(symbol)
    except Exception as exc:
        logger.warning("%s %s kaynağından alınamadı: %s", symbol, source, exc)
        return None


def _compare_closes(
    left: list[Candle],
    right: list[Candle],
    left_source: str,
    right_source: str,
) -> QualityIssue | None:
    if not left or not right:
        return None
    last = left[-1]
    match = next((candle for candle in reversed(right) if candle.date == last.date), None)
    if match is None or match.close <= 0 or last.close <= 0:
        logger.warning(
            "%s ve %s için ortak kapanış tarihi yok, karşılaştırma atlandı",
            left_source,
            right_source,
        )
        return None
    gap = abs(last.close / match.close - 1)
    limit = CROSSCHECK_MAX_DIFF
    if "coingecko" in (left_source, right_source):
        limit = CROSSCHECK_COINGECKO_MAX_DIFF
    logger.info(
        "Çapraz kıyas %s an=%s tarih=%s fiyat=%s | %s an=%s tarih=%s fiyat=%s | fark=%s",
        left_source,
        last.instant.isoformat() if last.instant else last.date.isoformat(),
        last.date.isoformat(),
        format(last.close, "f"),
        right_source,
        match.instant.isoformat() if match.instant else match.date.isoformat(),
        match.date.isoformat(),
        format(match.close, "f"),
        format(gap * Decimal("100"), "f"),
    )
    if gap <= limit:
        return None
    return divergence_issue(
        issue_date=last.date,
        left_source=left_source,
        right_source=right_source,
        left_close=last.close,
        right_close=match.close,
        gap=gap,
    )


def _cross_check(
    symbol: str,
    found: dict[str, list[Candle]],
) -> QualityIssue | None:
    binance = found.get("binance")
    btcturk = found.get("btcturk")
    coingecko = found.get("coingecko")
    if binance and btcturk:
        return _compare_closes(binance, btcturk, "binance", "btcturk")
    if binance and coingecko:
        return _compare_closes(binance, coingecko, "binance", "coingecko")
    if btcturk and coingecko:
        return _compare_closes(btcturk, coingecko, "btcturk", "coingecko")
    only = next(iter(found))
    logger.info("%s için tek kaynak %s, çapraz kontrol atlandı", symbol, only)
    return None


def fetch_crypto_ohlcv(symbol: str) -> tuple[list[Candle], QualityIssue | None]:
    found: dict[str, list[Candle]] = {}
    binance = _try_source(symbol, "binance", _fetch_binance)
    btcturk = _try_source(symbol, "btcturk", _fetch_btcturk)
    if binance:
        found["binance"] = binance
    if btcturk:
        found["btcturk"] = btcturk
    if binance is None or btcturk is None:
        coingecko = _try_source(symbol, "coingecko", _fetch_coingecko)
        if coingecko:
            found["coingecko"] = coingecko
    if not found:
        raise RuntimeError(f"{symbol} için hiçbir kripto kaynağı veri vermedi")
    source = next(name for name in _SOURCE_ORDER if name in found)
    logger.info("%s fiyat kaynağı: %s", symbol, source)
    return found[source], _cross_check(symbol, found)


def probe_source(symbol: str, url: str, params: dict) -> tuple[int | None, str]:
    """Tanı işi: tek istek, yeniden deneme yok."""
    try:
        response = requests.get(url, params=params, timeout=20)
    except requests.RequestException as exc:
        return None, str(exc)
    return response.status_code, response.text[:400]
