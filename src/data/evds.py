"""TCMB EVDS mevduat faizi. Anahtar adreste değil, istek başlığındadır ve yazdırılmaz.

Adres ve başlık, EVDS 3 "Web Service and API Usage" kılavuzundan (docId=16, 21.12.2026
okundu): taban https://evds3.tcmb.gov.tr/igmevdsms-dis/, anahtar HTTP başlığı "key";
anahtarsız veya yanlış anahtar 403 döner. serieList yalnız type ve code alır, tarih almaz.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from decimal import Decimal

SERIES = "TP.TRY.MT01"
NOTICE = "Mevduat kıyası: veri yok"
_BASE = "https://evds3.tcmb.gov.tr/igmevdsms-dis"
_HOST = urllib.parse.urlsplit(_BASE).hostname or ""
TIMEOUT_SECONDS = 15
ATTEMPTS = 2
RETRY_PAUSE_SECONDS = 3.0
# Testler bunları değiştirir; gerçek saat ve bekleme testte kullanılmaz.
_clock = time.monotonic
_pause = time.sleep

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


def _field(row: dict, name: str) -> object:
    """Alan adı büyük/küçük harf duyarsız: kılavuz Serie_Code, eski cevap SERIE_CODE yazar."""
    if name in row:
        return row[name]
    wanted = name.casefold()
    for key, value in row.items():
        if str(key).casefold() == wanted:
            return value
    return None


def describe_series(payload: object) -> tuple[str, str]:
    for row in _items(payload):
        code = str(_field(row, "SERIE_CODE") or "")
        if code and code != SERIES:
            continue
        name = str(_field(row, "SERIE_NAME") or "")
        frequency = str(_field(row, "FREQUENCY_STR") or "")
        if name or frequency:
            return name, frequency
    return "", ""


def parse_observations(payload: object) -> list[tuple[date, Decimal]]:
    found: list[tuple[date, Decimal]] = []
    for row in _items(payload):
        raw_day = _field(row, "Tarih")
        raw_value = _field(row, "TP_TRY_MT01")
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


def _snippet(text: str, key: str) -> str:
    """Hata gövdesinin ilk 200 karakteri; anahtar geçerse gizlenir."""
    hidden = text.replace(key, "***") if key else text
    return " ".join(hidden.split())[:200]


def _reason(exc: BaseException, key: str) -> str:
    """Bağlantı hatasının asıl sebebi: URLError.reason (zaman aşımı, DNS, red...). Adres yazılmaz."""
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, BaseException):
        text = f"{type(reason).__name__}: {reason}"
    else:
        text = str(reason)
    return _snippet(text, key)


def _open(request: urllib.request.Request, key: str, kind: str) -> tuple[object, str, str]:
    """Bağlantı düzeyindeki hatada bir kez daha dener. HTTP cevabı (403 vb.) tekrar edilmez."""
    for attempt in range(1, ATTEMPTS + 1):
        started = _clock()
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                status = getattr(response, "status", None)
                headers = getattr(response, "headers", None)
                content_type = headers.get("Content-Type", "") if headers is not None else ""
                text = response.read().decode("utf-8", errors="replace")
                return status, content_type, text
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.info(
                "EVDS bağlantı hatası tür=%s deneme=%s/%s host=%s süre=%.1fs timeout=%ss "
                "hata=%s sebep=%s",
                kind,
                attempt,
                ATTEMPTS,
                _HOST,
                _clock() - started,
                TIMEOUT_SECONDS,
                type(exc).__name__,
                _reason(exc, key),
            )
            if attempt == ATTEMPTS:
                raise
            _pause(RETRY_PAUSE_SECONDS)
    raise AssertionError("ulaşılmaz")


def _fetch(path: str, key: str, *, kind: str, span: str = "yok (meta veri)") -> object:
    """İstek ve cevabı teşhis için loglar. Anahtar değeri ve tam adres hiçbir satıra yazılmaz."""
    logger.info(
        "EVDS istek tür=%s seri=%s aralık=%s key başlığı=%s",
        kind,
        SERIES,
        span,
        "var" if key else "yok",
    )
    request = urllib.request.Request(
        f"{_BASE}/{path}",
        headers={"key": key, "User-Agent": "befrom"},
    )
    try:
        status, content_type, text = _open(request, key, kind)
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        logger.info(
            "EVDS hata tür=%s durum=%s gövde=%s", kind, exc.code, _snippet(body, key)
        )
        raise
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        logger.info(
            "EVDS cevap JSON değil tür=%s durum=%s içerik=%s gövde=%s",
            kind,
            status,
            content_type,
            _snippet(text, key),
        )
        raise
    logger.info(
        "EVDS cevap tür=%s durum=%s içerik=%s satır=%s",
        kind,
        status,
        content_type,
        len(_items(payload)),
    )
    return payload


def refresh_deposit(repo, today: date) -> str | None:
    """Seri doğrulanırsa oranlar yazılır. Erişim yoksa tarama sürer, uyarı metni döner."""
    del today
    key = os.environ.get("EVDS_API_KEY", "").strip()
    if not key:
        logger.info("EVDS anahtarı yok (key başlığı=yok)")
        return NOTICE
    start, end = "01-01-2024", "01-01-2999"
    try:
        meta = _fetch(f"serieList/type=json&code={SERIES}", key, kind="serieList")
        name, frequency = describe_series(meta)
        logger.info("EVDS seri %s ad=%s frekans=%s", SERIES, name, frequency)
        if not series_accepted(name, frequency):
            logger.info("EVDS seri doğrulanamadı, oran yazılmadı")
            return NOTICE
        payload = _fetch(
            f"series={SERIES}&startDate={start}&endDate={end}&type=json",
            key,
            kind="series",
            span=f"{start}..{end}",
        )
        rows = parse_observations(payload)
        if not rows:
            logger.info("EVDS seri boş (ham satır=%s, okunan=0)", len(_items(payload)))
            return NOTICE
        repo.replace_rates(SERIES, rows)
        logger.info("EVDS gözlem sayısı %s", len(rows))
        return None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        logger.info(
            "EVDS erişilemedi: %s sebep=%s host=%s",
            type(exc).__name__,
            _reason(exc, key),
            _HOST,
        )
        return NOTICE
    except Exception as exc:
        logger.info("EVDS okunamadı: %s", type(exc).__name__)
        return NOTICE
