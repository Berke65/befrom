"""Kripto kaynak sırası. Ağ yok, cevaplar sahte."""

import json
from datetime import UTC, datetime

from src.data.crypto import fetch_crypto_ohlcv, probe_source


def _ms(year: int, month: int, day: int) -> int:
    return int(datetime(year, month, day, tzinfo=UTC).timestamp() * 1000)


class _Response:
    def __init__(self, status: int, payload, url: str) -> None:
        self.status_code = status
        self._payload = payload
        self.url = url
        self.text = payload if isinstance(payload, str) else json.dumps(payload)

    def json(self):
        if isinstance(self._payload, str):
            raise ValueError(self._payload)
        return self._payload


def _install(monkeypatch, routes: dict):
    calls: list[tuple[str, dict]] = []

    def fake_get(url, params=None, timeout=20):
        calls.append((url, params))
        for key, response in routes.items():
            if key in url:
                return response
        raise AssertionError(url)

    monkeypatch.setattr("src.data.crypto.requests.get", fake_get)
    return calls


def _binance(*closes: str) -> _Response:
    rows = []
    for offset, close in enumerate(closes, start=1):
        rows.append([_ms(2024, 6, offset), close, close, close, close, "5"])
    return _Response(200, rows, "https://data-api.binance.vision/api/v3/klines")


def _btcturk(*closes: str) -> _Response:
    payload = {"s": "ok", "t": [], "o": [], "h": [], "l": [], "c": [], "v": []}
    for offset, close in enumerate(closes, start=1):
        payload["t"].append(_ms(2024, 6, offset) // 1000)
        payload["o"].append(close)
        payload["h"].append(close)
        payload["l"].append(close)
        payload["c"].append(close)
        payload["v"].append("3")
    return _Response(200, payload, "https://graph-api.btcturk.com/v1/klines/history")


def _rejected(status: int, body: str, url: str) -> _Response:
    return _Response(status, body, url)


def test_binance_uses_the_vision_host_and_btcturk_uses_daily_resolution(monkeypatch) -> None:
    calls = _install(
        monkeypatch,
        {
            "data-api.binance.vision": _binance("100", "101"),
            "graph-api.btcturk.com": _btcturk("100", "101"),
        },
    )
    candles, issue = fetch_crypto_ohlcv("BTC/TRY")
    assert issue is None
    assert candles[-1].source == "binance"
    assert candles[-1].close > 0
    binance_url, binance_params = calls[0]
    assert binance_url == "https://data-api.binance.vision/api/v3/klines"
    assert binance_params["symbol"] == "BTCTRY"
    assert binance_params["interval"] == "1d"
    btcturk_params = calls[1][1]
    assert btcturk_params["resolution"] == "1D"
    assert btcturk_params["from"] > 0
    assert all("coingecko" not in url for url, _params in calls)


def test_price_gap_between_binance_and_btcturk_is_flagged(monkeypatch) -> None:
    _install(
        monkeypatch,
        {
            "data-api.binance.vision": _binance("100", "100"),
            "graph-api.btcturk.com": _btcturk("100", "110"),
        },
    )
    candles, issue = fetch_crypto_ohlcv("ETH/TRY")
    assert candles[-1].source == "binance"
    assert issue is not None
    assert issue.issue_type == "price_divergence"
    assert issue.details["left_source"] == "binance"
    assert issue.details["right_source"] == "btcturk"


def test_two_percent_gap_between_exchanges_is_flagged(monkeypatch) -> None:
    _install(
        monkeypatch,
        {
            "data-api.binance.vision": _binance("100", "100"),
            "graph-api.btcturk.com": _btcturk("100", "102"),
        },
    )
    _candles, issue = fetch_crypto_ohlcv("ETH/TRY")
    assert issue is not None
    assert issue.details["right_source"] == "btcturk"


def test_two_percent_gap_against_coingecko_is_accepted(monkeypatch) -> None:
    _install(
        monkeypatch,
        {
            "data-api.binance.vision": _binance("100", "100"),
            "graph-api.btcturk.com": _rejected(400, "INVALID_REQUEST_ERROR", "https://graph-api.btcturk.com"),
            "/ohlc": _Response(
                200,
                [
                    [_ms(2024, 6, 1), 100, 100, 100, 100],
                    [_ms(2024, 6, 2), 102, 102, 102, 102],
                    [_ms(2024, 6, 3), 102, 102, 102, 102],
                ],
                "https://api.coingecko.com/ohlc",
            ),
        },
    )
    candles, issue = fetch_crypto_ohlcv("ETH/TRY")
    assert candles[-1].source == "binance"
    assert issue is None


def test_four_percent_gap_against_coingecko_is_flagged(monkeypatch) -> None:
    _install(
        monkeypatch,
        {
            "data-api.binance.vision": _binance("100", "100"),
            "graph-api.btcturk.com": _rejected(400, "INVALID_REQUEST_ERROR", "https://graph-api.btcturk.com"),
            "/ohlc": _Response(
                200,
                [
                    [_ms(2024, 6, 1), 100, 100, 100, 100],
                    [_ms(2024, 6, 2), 104, 104, 104, 104],
                    [_ms(2024, 6, 3), 104, 104, 104, 104],
                ],
                "https://api.coingecko.com/ohlc",
            ),
        },
    )
    _candles, issue = fetch_crypto_ohlcv("ETH/TRY")
    assert issue is not None
    assert issue.details["right_source"] == "coingecko"


def test_btcturk_becomes_primary_when_binance_is_blocked(monkeypatch) -> None:
    _install(
        monkeypatch,
        {
            "data-api.binance.vision": _rejected(451, "restricted location", "https://data-api.binance.vision"),
            "graph-api.btcturk.com": _btcturk("100", "100"),
            "/ohlc": _Response(
                200,
                [
                    [_ms(2024, 6, 1), 100, 100, 100, 100],
                    [_ms(2024, 6, 2), 100, 100, 100, 100],
                    [_ms(2024, 6, 3), 100, 100, 100, 100],
                ],
                "https://api.coingecko.com/ohlc",
            ),
        },
    )
    candles, issue = fetch_crypto_ohlcv("SOL/TRY")
    assert candles[-1].source == "btcturk"
    assert issue is None


def test_only_coingecko_skips_the_cross_check_and_has_no_volume(monkeypatch, caplog) -> None:
    daily = []
    for offset in range(1, 5):
        daily.append([_ms(2024, 6, offset), 100 + offset])
    _install(
        monkeypatch,
        {
            "data-api.binance.vision": _rejected(451, "restricted", "https://data-api.binance.vision"),
            "graph-api.btcturk.com": _rejected(400, "INVALID_REQUEST_ERROR", "https://graph-api.btcturk.com"),
            "/ohlc": _Response(
                200,
                [
                    [_ms(2024, 6, 1), 1, 1, 1, 1],
                    [_ms(2024, 6, 5), 1, 1, 1, 1],
                    [_ms(2024, 6, 9), 1, 1, 1, 1],
                ],
                "https://api.coingecko.com/ohlc",
            ),
            "market_chart": _Response(200, {"prices": daily}, "https://api.coingecko.com/market_chart"),
        },
    )
    with caplog.at_level("INFO"):
        candles, issue = fetch_crypto_ohlcv("BTC/TRY")
    assert issue is None
    assert candles[-1].source == "coingecko"
    assert all(candle.volume == 0 for candle in candles)
    assert "çapraz kontrol atlandı" in caplog.text


def test_probe_logs_status_without_retry(monkeypatch) -> None:
    calls = _install(
        monkeypatch,
        {"data-api.binance.vision": _rejected(451, "restricted location", "https://data-api.binance.vision/api/v3/klines")},
    )
    status, body = probe_source("BTC/TRY", "https://data-api.binance.vision/api/v3/klines", {"symbol": "BTCTRY"})
    assert status == 451
    assert "restricted" in body
    assert len(calls) == 1
