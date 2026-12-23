"""TCMB gösterge kuru (USD döviz alış) EVDS'den; yalnız çapraz kontrol için okunur.

Mevduat akışına (evds.refresh_deposit) dokunmaz. Erişim, HTTP hatası, seri
doğrulanamaması ya da süre aşımı FxSkip olarak döner: koşu errors'ına yazılmaz,
yalnız not düşer. Anahtar ve adres hiçbir satıra yazılmaz.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from src.data.evds import _BASE, _HOST, _field, _items, _reason
from src.validation.fx_check import fx_series_accepted

# Aday kod; seri bilgisi (ad, frekans) doğrulanmadan gözlem kullanılmaz.
FX_SERIES = "TP.DK.USD.A.YTL"
_VALUE_FIELD = FX_SERIES.replace(".", "_")
TOTAL_BUDGET_SECONDS = 40.0
CALL_TIMEOUT_SECONDS = 15.0
ATTEMPTS = 2
RETRY_PAUSE_SECONDS = 3.0
LOOKBACK_DAYS = 14
# Testler bunları değiştirir; gerçek saat ve bekleme testte kullanılmaz.
_clock = time.monotonic
_pause = time.sleep
_urlopen = urllib.request.urlopen

logger = logging.getLogger(__name__)


class FxSkip(Exception):
    """Beklenen dış neden; koşu başarılı kalır."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _get(path: str, key: str, kind: str, deadline: float) -> object:
    for attempt in range(1, ATTEMPTS + 1):
        remaining = deadline - _clock()
        if remaining <= 0:
            raise FxSkip("süre")
        request = urllib.request.Request(
            f"{_BASE}/{path}", headers={"key": key, "User-Agent": "befrom"}
        )
        try:
            with _urlopen(request, timeout=min(CALL_TIMEOUT_SECONDS, remaining)) as response:
                text = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            logger.info("EVDS kur hata tür=%s durum=%s", kind, exc.code)
            raise FxSkip(f"EVDS HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.info(
                "EVDS kur bağlantı hatası tür=%s deneme=%s/%s host=%s hata=%s sebep=%s",
                kind, attempt, ATTEMPTS, _HOST, type(exc).__name__, _reason(exc, key),
            )
            if _clock() >= deadline:
                raise FxSkip("süre") from None
            if attempt == ATTEMPTS:
                raise FxSkip(f"EVDS erişilemedi: {type(exc).__name__}") from None
            if deadline - _clock() <= RETRY_PAUSE_SECONDS:
                raise FxSkip("süre") from None
            _pause(RETRY_PAUSE_SECONDS)
            continue
        if _clock() > deadline:
            raise FxSkip("süre")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            logger.info("EVDS kur cevabı JSON değil tür=%s", kind)
            raise FxSkip("EVDS cevabı okunamadı") from None
        logger.info("EVDS kur cevap tür=%s satır=%s", kind, len(_items(payload)))
        return payload
    raise FxSkip("süre")


def _describe(payload: object) -> tuple[str, str]:
    for row in _items(payload):
        code = str(_field(row, "SERIE_CODE") or "")
        if code and code != FX_SERIES:
            continue
        name = str(_field(row, "SERIE_NAME") or "")
        frequency = str(_field(row, "FREQUENCY_STR") or "")
        if name or frequency:
            return name, frequency
    return "", ""


def parse_fx(payload: object) -> list[tuple[date, Decimal]]:
    found: list[tuple[date, Decimal]] = []
    for row in _items(payload):
        raw_day = _field(row, "Tarih")
        raw_value = _field(row, _VALUE_FIELD)
        if raw_value is None:
            raw_value = row.get(FX_SERIES)
        if not raw_day or raw_value in (None, "", "null"):
            continue
        try:
            day = datetime.strptime(str(raw_day), "%d-%m-%Y").date()
            rate = Decimal(str(raw_value).replace(",", "."))
        except (ValueError, InvalidOperation):
            continue
        if rate > 0:
            found.append((day, rate))
    found.sort(key=lambda item: item[0])
    return found


def fetch_tcmb_usdtry(today: date) -> list[tuple[date, Decimal]]:
    """Son LOOKBACK_DAYS günün gözlemleri. Beklenen her sorun FxSkip; toplam süre 40 sn."""
    key = os.environ.get("EVDS_API_KEY", "").strip()
    if not key:
        raise FxSkip("EVDS anahtarı yok")
    deadline = _clock() + TOTAL_BUDGET_SECONDS
    meta = _get(f"serieList/type=json&code={FX_SERIES}", key, "serieList", deadline)
    name, frequency = _describe(meta)
    logger.info("EVDS kur seri %s ad=%s frekans=%s", FX_SERIES, name, frequency)
    if not fx_series_accepted(name, frequency):
        raise FxSkip(f"seri doğrulanamadı (ad={name or '-'}, frekans={frequency or '-'})")
    start = (today - timedelta(days=LOOKBACK_DAYS)).strftime("%d-%m-%Y")
    end = today.strftime("%d-%m-%Y")
    payload = _get(
        f"series={FX_SERIES}&startDate={start}&endDate={end}&type=json",
        key, "series", deadline,
    )
    rows = parse_fx(payload)
    logger.info("EVDS kur gözlem sayısı %s", len(rows))
    if not rows:
        raise FxSkip("TCMB seri boş")
    return rows
