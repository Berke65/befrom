"""TCMB EVDS mevduat faizi. Anahtar adreste değil, istek başlığındadır ve yazdırılmaz."""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from datetime import date, datetime
from decimal import Decimal

SERIES = "TP.TRY.MT01"
NOTICE = "Mevduat kıyası: veri yok"
_BASE = "https://evds3.tcmb.gov.tr/igmevdsms-dis"

logger = logging.getLogger(__name__)


def net_annual_percent(gross: Decimal, withholding: Decimal) -> Decimal:
    """Yıllık brüt orandan stopaj düşülmüş net oran, yüzde olarak."""
    return gross * (Decimal(1) - withholding)


def daily_factor(gross: Decimal, withholding: Decimal) -> Decimal:
    net = net_annual_percent(gross, withholding) / Decimal(100)
    return (Decimal(1) + net) ** (Decimal(1) / Decimal(365)) - Decimal(1)


def carried_rate(observations: list[tuple[date, Decimal]], day: date) -> Decimal | None:
    prior = [rate for observed, rate in observations if observed <= day]
    if not prior:
        return None
    return prior[-1]


def series_accepted(name: str, frequency: str) -> bool:
    folded = name.casefold()
    weekly = "hafta" in frequency.casefold() or frequency.casefold() == "weekly"
    one_month = "1 ay" in folded or "1 aya" in folded or "1 month" in folded
    return "mevduat" in folded and one_month and weekly


def _items(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for key in ("items", "Items"):
            rows = payload.get(key)
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
    return []


def describe_series(payload: object) -> tuple[str, str]:
    for row in _items(payload):
        code = str(row.get("SERIE_CODE") or row.get("serie_code") or "")
        if code and code != SERIES:
            continue
        name = str(row.get("SERIE_NAME") or row.get("serie_name") or "")
        frequency = str(row.get("FREQUENCY_STR") or row.get("frequency_str") or "")
        if name or frequency:
            return name, frequency
    return "", ""


def parse_observations(payload: object) -> list[tuple[date, Decimal]]:
    found: list[tuple[date, Decimal]] = []
    for row in _items(payload):
        raw_day = row.get("Tarih") or row.get("tarih")
        raw_value = row.get("TP_TRY_MT01")
        if raw_value is None:
            raw_value = row.get(SERIES)
        if not raw_day or raw_value in (None, "", "null"):
            continue
        try:
            day = datetime.strptime(str(raw_day), "%d-%m-%Y").date()
            rate = Decimal(str(raw_value).replace(",", "."))
        except (ValueError, ArithmeticError):
            continue
        found.append((day, rate))
    found.sort(key=lambda item: item[0])
    return found


def _fetch(path: str, key: str) -> object:
    request = urllib.request.Request(
        f"{_BASE}/{path}",
        headers={"key": key, "User-Agent": "befrom"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def refresh_deposit(repo, today: date) -> str | None:
    """Seri doğrulanırsa oranlar yazılır. Erişim yoksa tarama sürer, uyarı metni döner."""
    del today
    key = os.environ.get("EVDS_API_KEY", "").strip()
    if not key:
        logger.info("EVDS anahtarı yok")
        return NOTICE
    try:
        meta = _fetch(f"serieList/type=json&code={SERIES}", key)
        name, frequency = describe_series(meta)
        logger.info("EVDS seri %s ad=%s frekans=%s", SERIES, name, frequency)
        if not series_accepted(name, frequency):
            logger.info("EVDS seri doğrulanamadı, oran yazılmadı")
            return NOTICE
        payload = _fetch(
            f"series={SERIES}&startDate=01-01-2024&endDate=01-01-2999&type=json",
            key,
        )
        rows = parse_observations(payload)
        if not rows:
            logger.info("EVDS seri boş")
            return NOTICE
        repo.replace_rates(SERIES, rows)
        logger.info("EVDS gözlem sayısı %s", len(rows))
        return None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        logger.info("EVDS erişilemedi: %s", type(exc).__name__)
        return NOTICE
    except Exception as exc:
        logger.info("EVDS okunamadı: %s", type(exc).__name__)
        return NOTICE
