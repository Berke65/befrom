"""Puanlamadan önce fiyat, tarih ve sıçrama kontrolü."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from src.config import (
    BREAK_EXCLUSION_BARS,
    CRYPTO_JUMP_LIMIT,
    SILVER_JUMP_LIMIT,
    STOCK_BREAK_LIMIT,
    STOCK_JUMP_LIMIT,
    SUSPICIOUS_EXCLUSION_SESSIONS,
    TIMEZONE,
)
from src.data.types import Candle
from src.validation.calendar import add_sessions, session_date

logger = logging.getLogger(__name__)

PRICE_BREAK = "price_break"


@dataclass(frozen=True)
class QualityIssue:
    issue_type: str
    issue_date: date
    details: dict
    excluded_until: date | None


def _jump_limit(asset_type: str) -> Decimal:
    if asset_type == "crypto":
        return CRYPTO_JUMP_LIMIT
    if asset_type == "commodity":
        return SILVER_JUMP_LIMIT
    return STOCK_JUMP_LIMIT


def silver_jump_limit(candles: list[Candle], index: int) -> Decimal:
    """Ardışık seansta sınır %8'dir. Tatil boşluğunda 20 günlük oynaklık gün sayısıyla büyür.

    Boşlukta sınır = max(%8, std × √takvim günü); std hesaplanamazsa %8. Sınır %8'in
    altına hiç düşmez (27.11.2026'da std × √2 = %4,96 idi).
    """
    previous = candles[index - 1]
    current = candles[index]
    if current.date <= add_sessions(previous.date, 1):
        return SILVER_JUMP_LIMIT
    gap_days = Decimal((current.date - previous.date).days)
    volatility = _return_stdev(candles[:index])
    if volatility is None or gap_days <= 0:
        return SILVER_JUMP_LIMIT
    return max(SILVER_JUMP_LIMIT, volatility * gap_days.sqrt())


def _return_stdev(candles: list[Candle]) -> Decimal | None:
    window = candles[-21:]
    returns: list[Decimal] = []
    for left, right in zip(window, window[1:], strict=False):
        if left.close <= 0 or right.close <= 0:
            continue
        returns.append(right.close / left.close - 1)
    if len(returns) < 2:
        return None
    mean = sum(returns, Decimal(0)) / Decimal(len(returns))
    variance = sum((item - mean) ** 2 for item in returns) / Decimal(len(returns) - 1)
    return variance.sqrt()


def exclusion_until(issue_date: date, asset_type: str) -> date:
    """Şüpheli gün ve sonraki 5 işlem günü. Kripto için 5 takvim günü."""
    if asset_type == "crypto":
        return issue_date + timedelta(days=SUSPICIOUS_EXCLUSION_SESSIONS)
    return add_sessions(issue_date, SUSPICIOUS_EXCLUSION_SESSIONS)


def _bad_price(value: Decimal) -> bool:
    if value.is_nan():
        return True
    return value <= 0


def _change(previous: Candle, current: Candle) -> Decimal | None:
    """Ardışık kapanış değişimi (işaretli); hesaplanamazsa None."""
    if previous.close <= 0 or current.close <= 0 or previous.close.is_nan() or current.close.is_nan():
        return None
    return current.close / previous.close - 1


def _is_break(previous: Candle, current: Candle) -> bool:
    change = _change(previous, current)
    return change is not None and abs(change) > STOCK_BREAK_LIMIT


def price_break(candles: list[Candle]) -> QualityIssue | None:
    """Hissede en yeni kırılma (|değişim| > STOCK_BREAK_LIMIT), kırılma mumu dahil son
    BREAK_EXCLUSION_BARS mumun içindeyse kayıt; değilse None.

    Sayım varlığın kendi mumlarıyla yapılır, takvime bakılmaz. Engel her taramada bu
    hesapla yeniden üretilir; kayıt excluded_until=None ile yazılır (veritabanında tarihli
    engel kalmaz; Yahoo kırılmayı düzeltirse engel kendiliğinden kalkar). Tahmini bitiş
    yalnız mesaj içindir: takvim hesaplayamazsa None, tarama düşmez."""
    for index in range(len(candles) - 1, 0, -1):
        previous, current = candles[index - 1], candles[index]
        if not _is_break(previous, current):
            continue
        bars = len(candles) - index
        if bars > BREAK_EXCLUSION_BARS:
            return None
        remaining = BREAK_EXCLUSION_BARS - bars
        try:
            estimate: str | None = add_sessions(candles[-1].date, remaining).isoformat()
        except Exception:  # noqa: BLE001 - tahmin yalnız mesaj içindir
            logger.warning("Kırılma engelinin tahmini bitişi hesaplanamadı", exc_info=True)
            estimate = None
        change = _change(previous, current)
        return QualityIssue(
            issue_type=PRICE_BREAK,
            issue_date=current.date,
            details={
                "previous_close": format(previous.close, "f"),
                "close": format(current.close, "f"),
                "change_pct": format((change * Decimal("100")).quantize(Decimal("0.0001")), "f"),
                "kalan_mum": remaining,
                "tahmini_bitis": estimate,
            },
            excluded_until=None,
        )
    return None


def _local_today(now: datetime) -> date:
    if now.tzinfo is None:
        return now.replace(tzinfo=TIMEZONE).date()
    return now.astimezone(TIMEZONE).date()


def expected_crypto_close(now: datetime) -> date:
    """Son kapanmış Binance mumu. Mum 00:00 UTC'de kapanır, kayıt tarihi açılış günüdür.

    6 Aralık 02:45 TR (5 Aralık 23:45 UTC) için beklenen gün 4 Aralık'tır:
    5 Aralık mumu henüz kapanmamıştır.
    """
    moment = now if now.tzinfo is not None else now.replace(tzinfo=TIMEZONE)
    return moment.astimezone(UTC).date() - timedelta(days=1)


def inspect_candles(
    candles: list[Candle],
    *,
    asset_type: str,
    now: datetime,
) -> list[QualityIssue]:
    """Son kapanmış seri puanlanabilir mi? Boş liste sorun yok demek değildir."""
    today = _local_today(now)
    issues: list[QualityIssue] = []
    for candle in candles:
        if any(_bad_price(value) for value in (candle.open, candle.high, candle.low, candle.close)):
            issues.append(
                QualityIssue(
                    issue_type="invalid_price",
                    issue_date=candle.date,
                    details={"date": candle.date.isoformat()},
                    excluded_until=today,
                )
            )
            break

    if not candles:
        issues.append(
            QualityIssue(
                issue_type="stale_date",
                issue_date=today,
                details={"last": None, "expected": None},
                excluded_until=today,
            )
        )
        return issues

    last = candles[-1].date
    if asset_type == "crypto":
        expected = expected_crypto_close(now)
        oldest = expected
        newest = expected
    else:
        oldest = session_date(now)
        newest = oldest
    if last < oldest or last > newest:
        issues.append(
            QualityIssue(
                issue_type="stale_date",
                issue_date=last,
                details={"last": last.isoformat(), "expected": newest.isoformat()},
                excluded_until=today,
            )
        )

    if asset_type == "stock":
        found = price_break(candles)
        if found is not None:
            issues.append(found)

    limit = _jump_limit(asset_type)
    for index, (previous, current) in enumerate(zip(candles, candles[1:], strict=False), start=1):
        pair_limit = limit
        if asset_type == "commodity":
            pair_limit = silver_jump_limit(candles, index)
        if previous.close <= 0 or current.close <= 0 or previous.close.is_nan() or current.close.is_nan():
            continue
        if asset_type == "stock" and _is_break(previous, current):
            continue  # kırılma: price_break kuralı (tek kayıt, en yenisi)
        change = abs(current.close / previous.close - 1)
        if change <= pair_limit:
            continue
        until = exclusion_until(current.date, asset_type)
        if until < today:
            continue
        change_pct = change * Decimal("100")
        logger.info(
            "Şüpheli sıçrama %s %s: %s -> %s, değişim %s%%, sınır %s%%",
            asset_type,
            current.date.isoformat(),
            previous.close,
            current.close,
            format(change_pct, "f"),
            format(pair_limit * Decimal("100"), "f"),
        )
        issues.append(
            QualityIssue(
                issue_type="suspicious_move",
                issue_date=current.date,
                details={
                    "previous_close": format(previous.close, "f"),
                    "close": format(current.close, "f"),
                    "change_pct": format(change_pct, "f"),
                },
                excluded_until=until,
            )
        )
    return issues


def divergence_issue(
    *,
    issue_date: date,
    left_source: str,
    right_source: str,
    left_close: Decimal,
    right_close: Decimal,
    gap: Decimal,
) -> QualityIssue:
    return QualityIssue(
        issue_type="price_divergence",
        issue_date=issue_date,
        details={
            "left_source": left_source,
            "right_source": right_source,
            "left_close": format(left_close, "f"),
            "right_close": format(right_close, "f"),
            "gap_pct": format(gap * Decimal("100"), "f"),
        },
        excluded_until=None,
    )


def _pct_text(value: object, places: str = "0.01") -> str:
    number = Decimal(str(value)).quantize(Decimal(places))
    return f"{number}".replace(".", ",")


def describe(issue: QualityIssue) -> str:
    if issue.issue_type == "invalid_price":
        return "fiyat sıfır, boş veya negatif"
    if issue.issue_type == "stale_date":
        last = issue.details.get("last") or "yok"
        expected = issue.details.get("expected") or "yok"
        return f"son veri {last}, beklenen {expected}, atlandı"
    if issue.issue_type == "suspicious_move":
        until = issue.excluded_until.strftime("%d.%m.%Y") if issue.excluded_until else ""
        return (
            f"kapanış %{_pct_text(issue.details['change_pct'], '0.0001')} değişti, "
            f"{until} tarihine kadar sinyal yok"
        )
    if issue.issue_type == PRICE_BREAK:
        estimate = issue.details.get("tahmini_bitis")
        end = (
            "tahmini bitiş ~" + date.fromisoformat(estimate).strftime("%d.%m.%Y")
            if estimate
            else "tahmini bitiş hesaplanamadı"
        )
        return (
            f"kapanış %{_pct_text(issue.details['change_pct'], '0.1')} değişti "
            f"(olası bölünme/bedelsiz ya da veri hatası); "
            f"{BREAK_EXCLUSION_BARS} mum boyunca sinyal yok, {end}"
        )
    if issue.issue_type == "price_divergence":
        left = issue.details.get("left_source") or "Binance"
        right = issue.details.get("right_source") or "BtcTurk"
        return f"{left} ve {right} kapanışı %{_pct_text(issue.details['gap_pct'])} ayrıştı, atlandı"
    if issue.issue_type == "fx_divergence":
        return f"Yahoo ve TCMB dolar kuru %{_pct_text(issue.details['gap_pct'])} ayrıştı, sinyal engellenmedi"
    return issue.issue_type
