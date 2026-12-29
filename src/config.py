"""Uygulama sabitleri ve ortam ayarları.

Puan ağırlıklarının çalışan kopyası rule_weights tablosundadır.
Buradaki varsayılanlar yalnızca tabloda satır yokken kullanılır.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

TIMEZONE = ZoneInfo("Europe/Istanbul")

# Göstergeler
RSI_PERIOD = 14
SMA_SHORT = 20
SMA_MID = 50
SMA_LONG = 200
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
ATR_PERIOD = 14
VOLUME_AVG_WINDOW = 20
WEEKS_52_BARS = 252
MIN_HISTORY_BARS = 250

# Puanlama
SCORE_THRESHOLD = Decimal("5")
PULLBACK_BAND = Decimal("0.03")
RSI_OVERSOLD = Decimal("30")
RSI_RECOVERY_LOW = Decimal("30")
RSI_RECOVERY_HIGH = Decimal("45")
RSI_RECOVERY_LOOKBACK = 3
MACD_CROSS_LOOKBACK = 3
VOLUME_SPIKE_RATIO = Decimal("1.5")
NEAR_52W_LOW_BAND = Decimal("0.10")
COOLDOWN_DAYS = 10

# Veri doğrulama. Sıçrama "aşarsa" şüphelidir; eşitlik kabul edilir.
SESSION_CLOSE = time(18, 10)
STOCK_JUMP_LIMIT = Decimal("0.10")
SILVER_JUMP_LIMIT = Decimal("0.08")
CRYPTO_JUMP_LIMIT = Decimal("0.25")
CROSSCHECK_MAX_DIFF = Decimal("0.01")
CROSSCHECK_COINGECKO_MAX_DIFF = Decimal("0.03")
SUSPICIOUS_EXCLUSION_SESSIONS = 5
# Hissede düzeltilmemiş bölünme/bedelsiz ya da veri hatası: |kapanış değişimi| bunu AŞARSA
# kırılmadır; en yeni kırılma, kırılma mumu dahil son BREAK_EXCLUSION_BARS mumun içindeyken
# varlık puanlanmaz ve rastgele havuza girmez (göstergelerin en uzun penceresi 252 mum).
# Eşik %20 geçici: canlı veritabanı sorgularından sonra kesinleşecek (ROADMAP, bölünme dilimi).
STOCK_BREAK_LIMIT = Decimal("0.20")
BREAK_EXCLUSION_BARS = WEEKS_52_BARS

# Bütçe
MAX_SIGNAL_COUNT = 5
MAX_ALLOCATION_RATIO = Decimal("0.25")
ATR_STOP_MULTIPLIER = Decimal("2")

# Veri
HISTORY_PERIOD = "2y"
OHLCV_LIMIT = 500
TROY_OZ_GRAMS = Decimal("31.1035")
RETRY_ATTEMPTS = 3
RETRY_BASE_SECONDS = 2.0
YAHOO_BATCH_PAUSE_SECONDS = 0.0

# Telegram
TELEGRAM_MAX_CHARS = 4096
TELEGRAM_ERROR_LINE_LIMIT = 15

# Ufuklar. Hisse ve gümüş: işlem günü. Kripto: takvim günü.
STOCK_HORIZONS = (5, 10, 20)
COMMODITY_HORIZONS = (5, 10, 20)
CRYPTO_HORIZONS = (7, 14, 30)

SILVER_SYMBOL = "XAG_GRAM"
SILVER_FUTURES_SYMBOL = "SI=F"
GOLD_SYMBOL = "XAU_GRAM"
GOLD_FUTURES_SYMBOL = "GC=F"
USDTRY_SYMBOL = "USDTRY=X"
XU100_SYMBOL = "XU100.IS"
DEPOSIT_WITHHOLDING = Decimal("0.175")

# Komisyon: varlık sınıfı başına TEK YÖN oran. Çalışan değer settings tablosunda
# (fee_rate_stock, fee_rate_crypto, fee_rate_commodity); burası yalnız varsayılan.
# Gram gümüşte oran bankanın alış-satış makasıdır.
DEFAULT_FEE_RATES: dict[str, Decimal] = {
    "stock": Decimal("0.002"),
    "crypto": Decimal("0.002"),
    "commodity": Decimal("0.01"),
}

# Ölçüm tanımı sürümü. Değişirse kayıtlı sonuçlar normal işte yeniden hesaplanır.
# 3: öneri ölçeği (src/evaluation/scale.py), kapanmışlar da her koşuda yürünür.
MEASURE_VERSION = 3

BENCHMARK_BY_TYPE = {
    "stock": XU100_SYMBOL,
    "crypto": "BTC/TRY",
    "commodity": USDTRY_SYMBOL,
}

# Sinyal üretilmeyen, yalnızca fiyatı saklanan kıyas serileri.
BENCHMARK_SYMBOLS = frozenset(
    {XU100_SYMBOL, USDTRY_SYMBOL, SILVER_FUTURES_SYMBOL, GOLD_FUTURES_SYMBOL, GOLD_SYMBOL}
)

RULE_NAMES = (
    "trend_up",
    "pullback_sma50",
    "rsi_oversold",
    "rsi_recovery",
    "macd_cross_up",
    "volume_spike",
    "near_52w_low",
)

DEFAULT_RULE_WEIGHTS: dict[str, Decimal] = {
    "trend_up": Decimal("2"),
    "pullback_sma50": Decimal("2"),
    "rsi_oversold": Decimal("2"),
    "rsi_recovery": Decimal("1"),
    "macd_cross_up": Decimal("1"),
    "volume_spike": Decimal("1"),
    "near_52w_low": Decimal("-1"),
}

RULE_LABELS_TR = {
    "trend_up": "Yükselen trend",
    "pullback_sma50": "SMA50'ye geri çekilme",
    "rsi_oversold": "RSI aşırı satım",
    "rsi_recovery": "RSI toparlanması",
    "macd_cross_up": "MACD kesişimi",
    "volume_spike": "Hacim artışı",
    "near_52w_low": "52 haftalık dip cezası",
}

ASSET_TYPES = ("stock", "crypto", "commodity")


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def assets_csv_path() -> Path:
    return project_root() / "data" / "assets.csv"


@dataclass(frozen=True)
class Settings:
    database_url: str
    telegram_token: str
    telegram_chat_id: str
    budget_try: Decimal
    hc_ping_bist: str | None = None
    hc_ping_crypto: str | None = None
    hc_ping_evaluate: str | None = None
    hc_ping_report: str | None = None


def normalize_database_url(url: str) -> str:
    """Neon bağlantı dizesini psycopg 3 sürücüsüne çevirir."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql+psycopg://"):
        return url
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def get_database_url() -> str:
    load_dotenv()
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL tanımlı değil")
    return normalize_database_url(url)


def _optional_env(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None


def get_settings() -> Settings:
    load_dotenv()
    missing = [
        name
        for name in ("DATABASE_URL", "TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID", "BUDGET_TRY")
        if not os.getenv(name, "").strip()
    ]
    if missing:
        raise RuntimeError("Eksik ortam değişkenleri: " + ", ".join(missing))
    return Settings(
        database_url=normalize_database_url(os.environ["DATABASE_URL"].strip()),
        telegram_token=os.environ["TELEGRAM_TOKEN"].strip(),
        telegram_chat_id=os.environ["TELEGRAM_CHAT_ID"].strip(),
        budget_try=Decimal(os.environ["BUDGET_TRY"].strip()),
        hc_ping_bist=_optional_env("HC_PING_BIST"),
        hc_ping_crypto=_optional_env("HC_PING_CRYPTO"),
        hc_ping_evaluate=_optional_env("HC_PING_EVALUATE"),
        hc_ping_report=_optional_env("HC_PING_REPORT"),
    )
