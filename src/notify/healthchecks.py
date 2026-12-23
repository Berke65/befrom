"""healthchecks.io pingi. Adres yoksa atlanır, hata çalışmayı durdurmaz."""

from __future__ import annotations

import logging

import requests

logger = logging.getLogger(__name__)

_MODE_KEYS = {
    "bist": ("bist",),
    "crypto": ("crypto",),
    "evaluate": ("evaluate",),
    "all": ("bist", "crypto", "evaluate"),
    "backup": ("backup",),
    "report": ("report",),
}


def ping_url(url: str | None, event: str, name: str = "") -> None:
    """Ping adresi gizlidir: hiçbir log satırına adres ya da requests hata metni
    (adresi içerir) yazılmaz; yalnız ad, olay ve hata türü/HTTP kodu."""
    label = f"{name or '-'}/{event or 'success'}"
    if not url or not url.strip():
        if name:
            logger.info("HC_PING_%s tanımlı değil, ping atlandı (%s)", name.upper(), label)
        return
    base = url.strip().rstrip("/")
    target = base if event in {"", "success"} else f"{base}/{event}"
    try:
        response = requests.get(target, timeout=10)
        response.raise_for_status()
    except requests.HTTPError as exc:
        status = getattr(exc.response, "status_code", "?")
        logger.warning("Healthchecks pingi başarısız (%s): HTTP %s", label, status)
    except Exception as exc:
        logger.warning("Healthchecks pingi başarısız (%s): %s", label, type(exc).__name__)


def ping_mode(mode: str, event: str, urls: dict[str, str | None]) -> None:
    for key in _MODE_KEYS[mode]:
        ping_url(urls.get(key), event, key)
