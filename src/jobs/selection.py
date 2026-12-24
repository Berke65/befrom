"""Bir günün seçim zinciri: filtre → puan → tekrar kuralı → sıralama → bütçe.

Canlı tarama (runner._scan) ve geriye dönük test (src/backtest) AYNI fonksiyonu çağırır.
Saf: saat okumaz (now/today parametre), veritabanına doğrudan dokunmaz. Okumalar ve
tek yazma (veri kalitesi kaydı) SelectionPort üzerinden, bugünkü anda ve sırayla yapılır:
canlıda port repository'ye, testte belleğe bağlanır. Sinyal kaydı, rastgele portföy
ve mesaj çağıranda kalır.

Log satırları birebir aynı kalsın diye logger adı "src.jobs.runner" (F3-c kararı).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

from src.analysis.indicators import compute_indicators, frame_ready
from src.analysis.scoring import cooldown_since, is_actionable, score_latest
from src.config import COOLDOWN_DAYS, MAX_SIGNAL_COUNT, MIN_HISTORY_BARS
from src.data.types import Candle
from src.db.models import Asset
from src.db.repository import asset_type_value
from src.notify.redact import redact
from src.portfolio.budget import (
    Allocation,
    BudgetCandidate,
    Holding,
    allocate,
    applied_stop,
    available_budget,
    concentrated_symbols,
    max_ratio_for,
)
from src.portfolio.random_book import Eligible
from src.validation.quality import QualityIssue, inspect_candles

logger = logging.getLogger("src.jobs.runner")


class DatabaseUnusable(Exception):
    """Veritabanı bağlantısı koptu ya da oturum kullanılamaz: hata o varlığın değildir.

    Port bunu fırlatırsa zincir varlık varlık sürmez, hata yukarı çıkar. Asıl hata
    __cause__'da korunur. Bu modül veritabanını tanımaz; ayrımı port yapar."""


class SelectionPort(Protocol):
    def candles(self, asset: Asset, asset_type: str) -> list[Candle]:
        """Varlığın kapanmış mumları (canlıda: closed_candles(repo.get_prices(...)))."""

    def is_blocked(self, asset_id: int, today: date) -> bool: ...

    def remember_issues(self, asset: Asset, issues: list[QualityIssue], today: date) -> None:
        """Veri kalitesi kaydı ve uyarı (yazma); bugünkü anda çağrılır."""

    def weights(self, asset_type: str) -> dict[str, Decimal]: ...

    def has_recent_signal(self, asset_id: int, since: date) -> bool: ...

    def holdings(self) -> list[Holding]:
        """Gerçek pozisyonlar; varlık döngüsünden SONRA okunur (bugünkü sıra)."""


@dataclass(frozen=True)
class DayInputs:
    assets: list[Asset]
    now: datetime
    today: date
    budget: Decimal
    fetched_issues: dict[str, list[QualityIssue]]
    failed_symbols: set[str]


@dataclass
class DaySelection:
    funded: list[tuple[Allocation, tuple]] = field(default_factory=list)
    """allocate sırasıyla; adet 0 olanlar da içinde (çağıran "tam adet çıkmadı" der).
    packed = (asset, ScoreResult, bar_day, source)."""
    eligible: list[Eligible] = field(default_factory=list)
    holdings: list[Holding] = field(default_factory=list)
    scanned: int = 0
    skipped_short: list[str] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)

    @property
    def dropped(self) -> list[Allocation]:
        return [item for item, _packed in self.funded if item.quantity <= 0 or item.spent_try <= 0]


def snapshot_price(result: object) -> Decimal:
    """Kayıt fiyatı, bütçe nesnesinde değil gösterge anlık görüntüsündedir."""
    snapshot = result.snapshot
    if "close" not in snapshot:
        raise KeyError("Gösterge anlık görüntüsünde close yok")
    return Decimal(str(snapshot["close"]))


def signal_values(item: Allocation, packed: tuple) -> tuple[Decimal, Decimal, bool]:
    """Kaydedilecek fiyat, uygulanan stop ve düşük güven bayrağı."""
    _asset, result, _signal_date, source = packed
    price = snapshot_price(result)
    stop, low_confidence = applied_stop(price, item.stop_price, source)
    return price, stop, low_confidence


def _bar_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def select_day(inputs: DayInputs, port: SelectionPort) -> DaySelection:
    out = DaySelection()
    now, today = inputs.now, inputs.today
    since = cooldown_since(today)
    weights_cache: dict[str, dict[str, Decimal]] = {}
    candidates: list[BudgetCandidate] = []
    scored: dict[str, tuple] = {}

    for asset in inputs.assets:
        out.scanned += 1
        if asset.symbol in inputs.failed_symbols:
            continue
        asset_type = asset_type_value(asset.asset_type)
        try:
            candles = port.candles(asset, asset_type)
            if len(candles) < MIN_HISTORY_BARS:
                out.skipped_short.append(asset.symbol)
                logger.warning(
                    "%s atlandı: %s gün veri var, en az %s gerekli",
                    asset.symbol,
                    len(candles),
                    MIN_HISTORY_BARS,
                )
                continue
            issues = list(inputs.fetched_issues.get(asset.symbol, []))
            issues.extend(inspect_candles(candles, asset_type=asset_type, now=now))
            blocked = port.is_blocked(asset.id, today)
            if issues or blocked:
                port.remember_issues(asset, issues, today)
                continue
            frame = compute_indicators(candles)
            if not frame.attrs.get("volume_known", True):
                logger.info("%s hacim verisi yok, volume_spike atlandı", asset.symbol)
            if not frame_ready(frame):
                out.skipped_short.append(asset.symbol)
                logger.warning("%s atlandı: göstergeler hazır değil", asset.symbol)
                continue
            last = frame.iloc[-1]
            price = Decimal(str(last["close"]))
            atr = Decimal(str(last["atr"]))
            bar_day = _bar_date(last["date"])
            if price > 0 and atr.is_finite() and atr >= 0:
                out.eligible.append(
                    Eligible(
                        symbol=asset.symbol,
                        asset_id=asset.id,
                        asset_type=asset_type,
                        signal_date=bar_day,
                        price=price,
                        atr=atr,
                        source=candles[-1].source,
                    )
                )
            if asset_type not in weights_cache:
                weights_cache[asset_type] = port.weights(asset_type)
            result = score_latest(frame, weights_cache[asset_type])
            if not is_actionable(result.total):
                logger.info("%s puan %s, eşik altında", asset.symbol, result.total)
                continue
            if port.has_recent_signal(asset.id, since):
                logger.info("%s atlandı: son %s günde sinyal var", asset.symbol, COOLDOWN_DAYS)
                continue
            candidates.append(
                BudgetCandidate(
                    symbol=asset.symbol,
                    asset_type=asset_type,
                    score=result.total,
                    price=price,
                    atr=atr,
                )
            )
            scored[asset.symbol] = (asset, result, bar_day, candles[-1].source)
        except DatabaseUnusable:
            raise
        except Exception as exc:
            logger.exception("%s puanlanamadı", asset.symbol)
            out.errors.append({"symbol": asset.symbol, "stage": "puan", "message": redact(str(exc))[:500]})

    holdings = port.holdings()
    out.holdings = holdings
    blocked_symbols = concentrated_symbols(holdings)
    ranked = sorted(
        (item for item in candidates if item.symbol not in blocked_symbols),
        key=lambda item: (-item.score, item.symbol),
    )[:MAX_SIGNAL_COUNT]
    for asset_type in sorted({item.asset_type for item in ranked}):
        group = [item for item in ranked if item.asset_type == asset_type]
        class_budget = available_budget(inputs.budget, asset_type, holdings)
        for allocation in allocate(
            group,
            class_budget,
            max_count=len(group),
            max_ratio=max_ratio_for(inputs.budget, class_budget),
        ):
            out.funded.append((allocation, scored[allocation.symbol]))
    return out
