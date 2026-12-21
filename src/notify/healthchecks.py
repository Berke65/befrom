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


def ping_url(url: str | None, event: str) -> None:
    if not url or not url.strip():
        return
    base = url.strip().rstrip("/")
    target = base if event in {"", "success"} else f"{base}/{event}"
    try:
        response = requests.get(target, timeout=10)
        response.raise_for_status()
    except Exception as exc:
        logger.warning("Healthchecks pingi başarısız (%s): %s", target, exc)


def ping_mode(mode: str, event: str, urls: dict[str, str | None]) -> None:
    for key in _MODE_KEYS[mode]:
        ping_url(urls.get(key), event)
