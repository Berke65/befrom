"""Gizli değerleri metinden siler: Telegram bot token'ı ve healthchecks ping adresi.

Telegram adresi token'ı yolunda taşır (/bot<TOKEN>/sendMessage); requests bu yolu
HTTP, zaman aşımı ve bağlantı hatası metinlerine koyar. Ping adresleri de gizlidir.
Log biçimleyicisi, hata kayıtları ve uyarılar bu fonksiyondan geçer.
"""

from __future__ import annotations

import re

_PATTERNS = (
    (re.compile(r"bot\d+:[A-Za-z0-9_-]+"), "bot***"),
    (re.compile(r"(hc-ping\.com)/[^\s'\"/)]+(?:/[^\s'\")]+)?"), r"\1/***"),
    (re.compile(r"(/ping)/[0-9a-fA-F-]{20,}(?:/[^\s'\")]+)?"), r"\1/***"),
    # Healthchecks ping UUID'si (requests "url: /<uuid>/fail" biçiminde de yazar).
    (re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"), "***"),
)


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
