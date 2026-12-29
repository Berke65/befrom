"""Çalışma akışı: fiyat, puan, bütçe, ölçüm ve bildirim."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.exc import PendingRollbackError

from src.config import (
    ASSET_TYPES,
    DEPOSIT_WITHHOLDING,
    MEASURE_VERSION,
    TIMEZONE,
    Settings,
    get_settings,
)
from src.data.candles import closed_candles
from src.data.evds import SERIES as DEPOSIT_SERIES
from src.data.evds import refresh_deposit
from src.data.fx_tcmb import FxSkip, fetch_tcmb_usdtry
from src.data.market import collect_prices
from src.data.seed import seed_assets, seed_rule_weights, seed_settings
from src.data.types import PriceTarget
from src.db.models import Asset, RunLog
from src.db.repository import Repository, asset_type_value, utcnow
from src.db.schema_guard import SCHEMA_SKIP_TEXT, code_revision, schema_matches
from src.db.session import get_session_factory
from src.evaluation.measure import (
    fee_rate_for,
    measure_horizon,
    needs_recalc,
    result_changed,
)
from src.evaluation.outcomes import horizons_for
from src.evaluation.reminders import follow_pending_decisions
from src.evaluation.scale import detect_change, factor_text
from src.jobs.calendar import parse_slot
from src.jobs.selection import DatabaseUnusable, DayInputs, select_day, signal_values
from src.jobs.slots import is_final_attempt
from src.logging_setup import setup_logging
from src.notify.healthchecks import ping_mode
from src.notify.redact import redact
from src.notify.report import build_weekly_report, week_window
from src.notify.stop_alert import (
    build_no_stop_message,
    build_stop_message,
    decide_alert,
    stop_keyboard,
    stop_note,
)
from src.notify.telegram import (
    OutcomeLine,
    Outgoing,
    RestatedLine,
    SignalLine,
    build_correction_message,
    build_outcome_message,
    build_restatement_message,
    build_scan_summary,
    build_signal_message,
    decision_keyboard,
    display_name,
    health_line,
    send_messages,
    send_outgoing,
)
from src.notify.tracking import build_closed_message, build_tracking_block
from src.portfolio.budget import (
    Allocation,
    budget_notice,
)
from src.portfolio.random_book import place_random
from src.portfolio.shadow import signal_candles, sync_random, sync_shadow
from src.validation.fx_check import (
    FX_ISSUE_TYPE,
    SOURCE_TEXT,
    FxResult,
    note_text,
    warning_text,
)
from src.validation.fx_check import compare as compare_fx
from src.validation.quality import PRICE_BREAK, QualityIssue, describe, inspect_candles

logger = logging.getLogger(__name__)


@dataclass
class ScanStats:
    scanned: int = 0
    created: int = 0
    skipped_short: list[str] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    message: str = ""
    outgoing: list[Outgoing] = field(default_factory=list)
    deferred: bool = False
    created_signal_ids: list[int] = field(default_factory=list)
    break_blocked: list[str] = field(default_factory=list)
    """İlk günü geçmiş kırılma engelliler: özette tek kısa satır (bölünme dilimi)."""


@dataclass
class EvalStats:
    reviewed: int = 0
    created: int = 0
    recalculated_fee: int = 0
    recalculated_version: int = 0
    filled_deposit: int = 0
    errors: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    message: str = ""
    outgoing: list[Outgoing] = field(default_factory=list)


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _price(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)


def _pct(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _dedupe(assets: list[Asset]) -> list[Asset]:
    seen: set[int] = set()
    unique: list[Asset] = []
    for asset in assets:
        if asset.id in seen:
            continue
        seen.add(asset.id)
        unique.append(asset)
    return unique


# Tek varlığın veritabanı hatası (savepoint geri alındı, tarama sürer). Sabitler burada:
# src.config'e girerse backtest parametre özeti değişir.
QUALITY_STAGE = "kalite_kayit"
PRICE_STORE_STAGE = "fiyat_kayit"
DELAY_STAGE = "gecikme"
BREAK_NOTICE_STAGE = "kirilma_uyari"
BREAK_SHORT_LABEL = "Kırılma engeli (olası bölünme)"
WAITING_STAGES = frozenset({PRICE_STORE_STAGE, DELAY_STAGE})


def _database_unusable(repo: Repository, exc: BaseException) -> bool:
    """Bağlantı koptu, oturum geri alma bekliyor ya da kullanılamaz: hata varlığın değil."""
    seen: BaseException | None = exc
    while seen is not None:
        if getattr(seen, "connection_invalidated", False) or isinstance(seen, PendingRollbackError):
            return True
        seen = seen.__cause__ or seen.__context__
    return not getattr(repo.session, "is_active", True)


def _isolated_failure(
    repo: Repository, exc: Exception, symbol: str, stage: str, what: str, *, in_chain: bool = False
) -> dict:
    """Savepoint'in DIŞINDA yakalanan hata (flush ve savepoint çıkışı dahil).

    Veritabanı kullanılamıyorsa varlık varlık sürülmez: zincirde (select_day yakalar)
    DatabaseUnusable, dışında asıl hata yükselir; asıl hata zincirde korunur.
    Değilse log ve hata satırı; çağıran devam eder."""
    if _database_unusable(repo, exc):
        if in_chain:
            raise DatabaseUnusable(f"{symbol} {what}: veritabanı kullanılamaz") from exc
        raise exc
    logger.exception("%s %s", symbol, what)
    return {"symbol": symbol, "stage": stage, "message": redact(str(exc))[:500]}


def _known_error(errors: list[dict], symbol: str) -> bool:
    return any(item.get("symbol") == symbol for item in errors)


def _store_prices(
    repo: Repository,
    assets: list[Asset],
    errors: list[dict],
    *,
    now: datetime | None = None,
) -> dict[str, list[QualityIssue]]:
    fetched, fetch_errors, issues = collect_prices(
        [PriceTarget(asset.symbol, asset_type_value(asset.asset_type)) for asset in assets]
    )
    errors.extend(fetch_errors)
    issue_day = (now if now is not None else datetime.now(TIMEZONE)).astimezone(TIMEZONE).date()
    for asset in assets:
        asset_type = asset_type_value(asset.asset_type)
        candles = closed_candles(
            fetched.get(asset.symbol, []),
            asset_type=asset_type,
            now=now,
        )
        if candles:
            # Ölçek kaydı ve üzerine yazma birlikte: biri düşerse ikisi de geri alınır
            # (ölçekleme kanıtı silinmez); varlık errors'a girer, zincir onu atlar.
            try:
                with repo.session.begin_nested():
                    change = _note_scale_change(repo, asset, candles, issue_day)
                    repo.upsert_prices(asset.id, candles)
            except Exception as exc:
                errors.append(
                    _isolated_failure(repo, exc, asset.symbol, PRICE_STORE_STAGE, "fiyatı kaydedilemedi")
                )
                continue
            if change is not None:
                _log_scale_change(asset, change)
            continue
        if not _known_error(errors, asset.symbol):
            errors.append({"symbol": asset.symbol, "stage": "fiyat", "message": "Fiyat gelmedi"})
    return issues


def _note_scale_change(repo: Repository, asset: Asset, candles: list, day: date):
    """Üzerine yazmadan önce Yahoo'nun geriye dönük ölçeklemesini kaydeder (scale.py).
    Log, savepoint başarıyla kapanınca _log_scale_change ile yazılır."""
    change = detect_change(repo.get_prices(asset.id), candles)
    if change is None:
        return None
    repo.add_quality_issue(
        asset_id=asset.id,
        issue_date=day,
        issue_type=change.issue_type,
        details={
            "oran": format(change.factor, "f"),
            "gun": change.days,
            "fark": format(change.spread, "f"),
        },
        excluded_until=None,
    )
    return change


def _log_scale_change(asset: Asset, change) -> None:
    logger.info(
        "%s fiyat geçmişi %s %s (gün %s)",
        asset.symbol,
        change.issue_type,
        change.factor,
        change.days,
    )


SCALE_NOTICE_DAYS = 3


def scale_warnings(repo: Repository, day: date, asset_types: list[str]) -> list[dict]:
    """Gölge, rastgele ya da sonuç satırı olan varlığın ölçek kaydı için bir kez uyarı.

    Son 3 günün kaydına bakılır (kayıt evaluate'te düşmüş olabilir); kayıt başına
    bir kez, o varlık sınıfının bir sonraki taramasında gösterilir."""
    tracked = repo.tracked_asset_ids()
    rows: list[dict] = []
    since = day - timedelta(days=SCALE_NOTICE_DAYS)
    for asset_id, symbol, asset_type, issue_type, issue_day, details in repo.list_scale_issues(
        since
    ):
        if asset_id not in tracked or asset_type not in asset_types:
            continue
        key = f"scale_notice_{asset_id}_{issue_type}"
        if not repo.mark_notice_once(key, issue_day.isoformat()):
            continue
        factor = Decimal(str(details.get("oran", "1")))
        if issue_type == "price_rescale":
            message = (
                f"fiyat geçmişi {factor_text(factor)} düzeltildi (temettü/bölünme); "
                "gölge ve sonuçlar etkilenmedi"
            )
        else:
            message = (
                f"fiyat geçmişi tutarsız düzeltildi ({factor_text(factor)}, Yahoo); "
                "sonuçlar yeniden hesaplanıyor"
            )
        rows.append({"symbol": display_name(symbol, asset_type), "message": message})
    return rows


OPEN_PAPER = frozenset({"waiting_entry", "open"})


def break_warnings(repo: Repository, today: date, asset_types: list[str]) -> list[dict]:
    """Açık pozisyonun varlığında, pozisyondan SONRA kırılma (price_break) varsa bir kez uyarı.

    Gölge ve rastgele: durum waiting_entry/open ve kırılma günü > signal_date. Gerçek
    pozisyon: kırılma günü > dönem başı (stop uyarılarındaki dönem). Gün sınırı yok;
    tekrarını mark_notice_once önler. Ölçüm değişmez (bilinen sınır: sahte stop)."""
    latest: dict[int, tuple[str, str, date, dict]] = {}
    for asset_id, symbol, asset_type, day, details in repo.list_break_issues():
        if asset_type not in asset_types:
            continue
        if asset_id not in latest or day > latest[asset_id][2]:
            latest[asset_id] = (symbol, asset_type, day, details)
    if not latest:
        return []
    holders: list[tuple[str, int, int]] = []
    for book in ("shadow", "random"):
        for state in repo.list_paper(book):
            found = latest.get(state.asset_id)
            if found and state.status in OPEN_PAPER and found[2] > state.signal_date:
                holders.append((book, int(state.position_id), state.asset_id))
    for candidate in repo.stop_candidates(asset_types, today):
        found = latest.get(candidate.asset_id)
        if found and found[2] > candidate.episode_start:
            holders.append(("real", int(candidate.episode_tx_id), candidate.asset_id))
    rows: list[dict] = []
    for book, position_id, asset_id in holders:
        symbol, asset_type, day, details = latest[asset_id]
        if not repo.mark_notice_once(f"break_open_{book}_{position_id}_{day.isoformat()}", day.isoformat()):
            continue
        pct = Decimal(str(details.get("change_pct", "0"))).quantize(Decimal("0.1"))
        rows.append({
            "symbol": display_name(symbol, asset_type),
            "message": (
                f"fiyat {day.strftime('%d.%m.%Y')} günü %{format(pct, 'f').replace('.', ',')} kırıldı "
                "(olası bölünme); açık pozisyonun stopu ve sonucu sahte olabilir, ölçüm değişmedi, "
                "KAP'tan kontrol et"
            ),
        })
    return rows


def _stocks_are_behind(
    repo: Repository, assets: list[Asset], now: datetime, errors: list[dict]
) -> bool:
    """Okunabilen hisselerin yarısından çoğu bayatsa True. Okunamayan hisse sayıma
    girmez (ne bayat ne taze); errors'a gecikme satırı düşer, zincir onu atlar."""
    stocks = [asset for asset in assets if asset_type_value(asset.asset_type) == "stock"]
    if not stocks:
        return False
    stale = 0
    readable = 0
    for asset in stocks:
        try:
            with repo.session.begin_nested():
                prices = repo.get_prices(asset.id)
        except Exception as exc:
            errors.append(
                _isolated_failure(repo, exc, asset.symbol, DELAY_STAGE, "gecikme kontrolünde okunamadı")
            )
            continue
        readable += 1
        candles = closed_candles(prices, asset_type="stock", now=now)
        issues = inspect_candles(candles, asset_type="stock", now=now)
        if any(issue.issue_type == "stale_date" for issue in issues):
            stale += 1
    return stale * 2 > readable


def _scan(
    repo: Repository,
    settings: Settings,
    title: str,
    asset_types: list[str],
    *,
    defer_bist: bool = False,
    manual: bool = False,
) -> ScanStats:
    started = time.monotonic()
    stats = ScanStats()
    now = datetime.now(TIMEZONE)
    today = now.date()
    trade_assets = [asset for asset in repo.list_active(asset_types) if not asset.is_benchmark]
    price_assets = list(trade_assets)
    if "stock" in asset_types or "commodity" in asset_types:
        price_assets.extend(repo.list_benchmarks())
    price_assets = _dedupe(price_assets)
    fetched_issues = _store_prices(repo, price_assets, stats.errors, now=now)
    if defer_bist and _stocks_are_behind(repo, trade_assets, now, stats.errors):
        stats.deferred = True
        logger.info("BIST verisi geride, slot bekliyor")
        return stats

    created: list[tuple[str, date]] = []
    selection = select_day(
        DayInputs(
            assets=trade_assets,
            now=now,
            today=today,
            budget=settings.budget_try,
            fetched_issues=fetched_issues,
            failed_symbols={item.get("symbol") for item in stats.errors},
        ),
        _RepoPort(repo, stats),
    )
    stats.scanned += selection.scanned
    stats.skipped_short.extend(selection.skipped_short)
    stats.errors.extend(selection.errors)
    eligible = selection.eligible
    holdings = selection.holdings

    lines: list[SignalLine] = []
    unsaved: list[str] = []
    for item, packed in selection.funded:
        if item.quantity <= 0 or item.spent_try <= 0:
            logger.info("%s için tam adet çıkmadı, sinyal yazılmadı", item.symbol)
            continue
        saved, error = _save_signal(repo, item, packed)
        if error is not None:
            stats.errors.append(error)
            unsaved.append(display_name(item.symbol, item.asset_type))
            continue
        if saved is None:
            continue
        created.append((item.asset_type, packed[2]))
        stats.created += 1
        stats.created_signal_ids.append(saved.signal_id)
        lines.append(saved)

    place_random(repo, settings.budget_try, created, eligible, holdings)
    stats.warnings.extend(scale_warnings(repo, today, asset_types))
    if stats.break_blocked:
        stats.warnings.append({"symbol": BREAK_SHORT_LABEL, "message": ", ".join(stats.break_blocked)})
    try:
        with repo.session.begin_nested():
            open_breaks = break_warnings(repo, today, asset_types)
        stats.warnings.extend(open_breaks)
    except Exception as exc:
        stats.errors.append(
            _isolated_failure(repo, exc, "-", BREAK_NOTICE_STAGE, "kırılma uyarısı okunamadı")
        )

    elapsed = max(0, round(time.monotonic() - started))
    inconsistent = [
        display_name(symbol, asset_type)
        for symbol, asset_type in repo.portfolio_inconsistencies()
    ]
    notice = ""
    if repo.mark_notice_once("budget_split", "1"):
        notice = "\n" + budget_notice(settings.budget_try)
    summary = build_scan_summary(
        title=title,
        when=now,
        budget=settings.budget_try,
        signal_count=len(lines),
        skipped_short=len(stats.skipped_short),
        errors=stats.errors,
        warnings=stats.warnings,
        scanned=stats.scanned,
        manual=manual,
        unsaved=unsaved,
        inconsistencies=inconsistent,
        health=health_line(
            scanned=stats.scanned,
            warnings=len(stats.warnings),
            errors=len(stats.errors),
            elapsed_seconds=elapsed,
        ),
    )
    stats.outgoing = [Outgoing(text=summary + notice, label="tarama")]
    for line in lines:
        stats.outgoing.append(
            Outgoing(
                text=build_signal_message(line),
                label="sinyal",
                signal_id=line.signal_id,
                markup=decision_keyboard(line.signal_id),
            )
        )
    stats.message = "\n\n".join(item.text for item in stats.outgoing)
    logger.info(
        "%s tarama bitti: incelenen %s, sinyal %s, uyarı %s, hata %s",
        title,
        stats.scanned,
        stats.created,
        len(stats.warnings),
        len(stats.errors),
    )
    return stats


def _remember_issues(
    repo: Repository,
    stats: ScanStats,
    asset: Asset,
    issues: list[QualityIssue],
    today: date,
) -> None:
    """Kayıt ve engel okuması tek savepoint'te. Yazılamazsa (seçenek A) o gün sinyal yine
    yok, "sorun bulundu" uyarısı yine yazılır, ayrıca kalite_kayit hatası; savepoint'te
    okunan engel tarihi geri alınınca kullanılmaz (yalnız hata satırı kalır)."""
    until = None
    breaks = [issue for issue in issues if issue.issue_type == PRICE_BREAK]
    fresh: set[date] = set()
    try:
        with repo.session.begin_nested():
            for issue in issues:
                repo.add_quality_issue(
                    asset_id=asset.id,
                    issue_date=issue.issue_date,
                    issue_type=issue.issue_type,
                    details=issue.details,
                    excluded_until=issue.excluded_until,
                )
            for issue in breaks:
                day = issue.issue_date.isoformat()
                if repo.mark_notice_once(f"break_{asset.id}_{day}", day):
                    fresh.add(issue.issue_date)
            if not issues:
                until = repo.exclusion_until(asset.id, today)
    except Exception as exc:
        stats.errors.append(
            _isolated_failure(
                repo, exc, asset.symbol, QUALITY_STAGE, "veri kalitesi kaydı yazılamadı", in_chain=True
            )
        )
        if not issues:
            return
        fresh = {issue.issue_date for issue in breaks}  # ilk gün mü bilinmiyor: tam satır
    label = display_name(asset.symbol, asset_type_value(asset.asset_type))
    if any(issue.issue_date not in fresh for issue in breaks):
        stats.break_blocked.append(label)
    shown = [issue for issue in issues if issue.issue_type != PRICE_BREAK or issue.issue_date in fresh]
    if issues and not shown:
        logger.info("%s sinyal dışı: kırılma engeli sürüyor", asset.symbol)
        return
    if issues:
        message = "; ".join(describe(issue) for issue in shown)
    else:
        stamp = until.strftime("%d.%m.%Y") if until else ""
        message = f"{stamp} tarihine kadar sinyal yok"
    stats.warnings.append({"symbol": label, "message": message})
    logger.info("%s sinyal dışı: %s", asset.symbol, message)


class _RepoPort:
    """Canlı tarama için SelectionPort: okumalar repository'den, kalite kaydı
    _remember_issues ile (uyarı stats.warnings'e). closed_candles burada now
    almadan çağrılır: bugünkü davranış (bkz. ROADMAP, bilinen tuhaflık 1)."""

    def __init__(self, repo: Repository, stats: ScanStats) -> None:
        self.repo = repo
        self.stats = stats

    def candles(self, asset: Asset, asset_type: str) -> list:
        return closed_candles(self.repo.get_prices(asset.id), asset_type=asset_type)

    def is_blocked(self, asset_id: int, today: date) -> bool:
        return self.repo.is_signal_blocked(asset_id, today)

    def remember_issues(self, asset: Asset, issues: list[QualityIssue], today: date) -> None:
        _remember_issues(self.repo, self.stats, asset, issues, today)

    def weights(self, asset_type: str) -> dict[str, Decimal]:
        return self.repo.get_weights(asset_type)

    def has_recent_signal(self, asset_id: int, since: date) -> bool:
        return self.repo.has_recent_signal(asset_id, since)

    def holdings(self) -> list:
        return self.repo.position_values()


def _save_signal(
    repo: Repository, item: Allocation, packed: tuple
) -> tuple[SignalLine | None, dict | None]:
    asset, result, signal_date, _source = packed
    rules = [hit.rule for hit in result.hits]
    try:
        price, stop, low_confidence = signal_values(item, packed)
        with repo.session.begin_nested():
            signal_id = repo.create_signal(
                asset_id=asset.id,
                signal_date=signal_date,
                price=_price(price),
                total_score=_money(item.score),
                triggered_rules=[
                    {"rule": hit.rule, "weight": float(hit.weight)} for hit in result.hits
                ],
                indicators_snapshot=result.snapshot,
                suggested_amount_try=_money(item.spent_try),
                suggested_quantity=_price(item.quantity),
                suggested_stop_price=_price(stop),
            )
            if signal_id is None:
                logger.info("%s için bu tarihli sinyal zaten var", item.symbol)
                return None, None
            repo.open_pending_decision(signal_id)
    except Exception as exc:
        logger.exception("%s sinyali yazılamadı", item.symbol)
        return None, {"symbol": item.symbol, "stage": "kayit", "message": redact(str(exc))[:500]}
    return (
        SignalLine(
            symbol=item.symbol,
            asset_type=item.asset_type,
            score=item.score,
            price=price,
            quantity=item.quantity,
            spent_try=item.spent_try,
            stop_price=stop,
            rules=rules,
            signal_id=signal_id,
            low_confidence=low_confidence,
        ),
        None,
    )


def _evaluate(
    repo: Repository,
    *,
    manual: bool = False,
    now: datetime | None = None,
) -> EvalStats:
    """Tek ölçüm tanımıyla (src/evaluation/measure.py) signal_results'ı doldurur.

    Bütün sinyallerin bütün ufukları her koşuda öneri ölçeğindeki mumlarla
    (scale.py) yeniden hesaplanır:
      - yeni satır: ufuk doldu ya da öncesinde stop/gap oldu → Sonuç Özeti;
        eski tanımla (signal_outcomes) satırı olan ufuk tek "Ölçüm tanımı
        güncellendi" mesajına girer;
      - komisyon oranı ya da hesap sürümü değişmiş satır sessizce yenilenir,
        sayısı run_logs.notes'a yazılır;
      - aynı sürümde değişen satır (Yahoo veri düzeltmesi): resmi satırsa
        "🔁 Sonuç düzeltildi" bir kez gider, ara satırsa yalnız not düşülür.
    Saf ölçeklemede rakamlar değişmez, bu yüzden bildirim de olmaz.
    """
    stats = EvalStats()
    moment = now if now is not None else datetime.now(TIMEZONE)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=TIMEZONE)
    else:
        moment = moment.astimezone(TIMEZONE)
    today = moment.date()
    if repo.mark_notice_once(CLOSED_BACKFILL_KEY, "1"):
        silent = repo.claim_closed_notices(utcnow())
        if silent:
            stats.notes.append(
                f"takip bitti geriye doldurma: {len(silent)} resmi sonuç sessizce işaretlendi "
                f"{[row.signal_id for row in silent]}"
            )
    stored = repo.list_results()
    fees = {asset_type: fee_rate_for(repo, asset_type) for asset_type in ASSET_TYPES}
    signals = repo.list_signals()
    needed: set[int] = set()
    missing_benchmarks: set[str] = set()
    for signal in signals:
        asset_type = asset_type_value(signal.asset.asset_type)
        needed.add(signal.asset_id)
        benchmark_symbol = _benchmark_symbol(asset_type)
        benchmark = repo.get_by_symbol(benchmark_symbol)
        if benchmark is not None:
            needed.add(benchmark.id)
        elif benchmark_symbol not in missing_benchmarks:
            missing_benchmarks.add(benchmark_symbol)
            stats.errors.append(
                {
                    "symbol": benchmark_symbol,
                    "stage": "kiyas",
                    "message": "Kıyas varlığı bulunamadı",
                }
            )

    if needed:
        _store_prices(repo, repo.get_by_ids(list(needed)), stats.errors, now=moment)
    # Fiyatı bu koşuda yazılamayan varlık eski mumlarla ölçülmez: kendi fiyatı yazılamayan
    # sinyal, kıyası yazılamayan sınıfın bütün sinyalleri (kıyas getirisi çıkış günündeki
    # son saklı kapanışı alır, eski mumla yanlış olur). Sonraki koşuda normal ölçülür.
    unstored = {item["symbol"] for item in stats.errors if item.get("stage") == PRICE_STORE_STAGE}
    skipped_own: list[str] = []
    skipped_class: dict[str, int] = {}

    rates = repo.list_rates(DEPOSIT_SERIES)
    raw_withholding = repo.get_setting("deposit_withholding")
    withholding = Decimal(raw_withholding) if raw_withholding else DEPOSIT_WITHHOLDING
    prices: dict[int, list] = {}
    lines: list[OutcomeLine] = []
    restated: list[RestatedLine] = []
    corrected: list[RestatedLine] = []
    changed_intermediate = 0
    for signal in signals:
        asset_type = asset_type_value(signal.asset.asset_type)
        if unstored:
            if _benchmark_symbol(asset_type) in unstored:
                skipped_class[asset_type] = skipped_class.get(asset_type, 0) + 1
                continue
            if signal.asset.symbol in unstored:
                skipped_own.append(f"#{signal.id} {signal.asset.symbol}")
                continue
        stats.reviewed += 1
        try:
            raw = [
                candle
                for candle in prices.setdefault(signal.asset_id, repo.get_prices(signal.asset_id))
                if candle.date <= today
            ]
            asset_prices, _scale = signal_candles(repo, signal, raw, today)
            benchmark = repo.get_by_symbol(_benchmark_symbol(asset_type))
            benchmark_prices = []
            if benchmark is not None:
                benchmark_prices = prices.setdefault(benchmark.id, repo.get_prices(benchmark.id))
            archived = {outcome.horizon_days: outcome for outcome in signal.outcomes}
            for horizon in horizons_for(asset_type):
                result = measure_horizon(
                    asset_type=asset_type,
                    signal_date=signal.signal_date,
                    stop=Decimal(signal.suggested_stop_price),
                    quantity=Decimal(signal.suggested_quantity),
                    candles=asset_prices,
                    horizon=horizon,
                    benchmark=benchmark_prices,
                    fee=fees[asset_type],
                    rates=rates,
                    withholding=withholding,
                )
                previous = stored.get((signal.id, horizon))
                if result is None:
                    if previous is not None:
                        stats.notes.append(
                            f"#{signal.id} {signal.asset.symbol} {horizon} gün sonucu artık "
                            "hesaplanamıyor, kayıt korundu"
                        )
                    continue
                if previous is not None:
                    if needs_recalc(previous.fee_rate, previous.calc_version, fees[asset_type]):
                        repo.save_result(signal.id, result, utcnow())
                        if previous.calc_version == MEASURE_VERSION:
                            stats.recalculated_fee += 1
                        else:
                            stats.recalculated_version += 1
                        continue
                    if not result_changed(previous, result):
                        # Mevduat geriye doldurma: yalnız NULL olan ve dönemi aynı satır.
                        if (
                            previous.deposit_return_pct is None
                            and result.deposit_return_pct is not None
                            and previous.entry_date == result.entry_date
                            and repo.fill_deposit(signal.id, horizon, result.deposit_return_pct)
                        ):
                            stats.filled_deposit += 1
                        continue
                    repo.save_result(signal.id, result, utcnow())
                    if result.is_final:
                        corrected.append(
                            RestatedLine(
                                symbol=signal.asset.symbol,
                                asset_type=asset_type,
                                horizon_days=horizon,
                                old_return_pct=previous.net_return_pct,
                                new_return_pct=result.net_return_pct,
                                is_final=True,
                            )
                        )
                        stats.notes.append(
                            f"#{signal.id} {signal.asset.symbol} resmi sonuç düzeltildi: "
                            f"{previous.net_return_pct} → {result.net_return_pct}"
                        )
                    else:
                        changed_intermediate += 1
                    continue
                repo.save_result(signal.id, result, utcnow())
                stats.created += 1
                old = archived.get(horizon)
                if old is not None:
                    restated.append(
                        RestatedLine(
                            symbol=signal.asset.symbol,
                            asset_type=asset_type,
                            horizon_days=horizon,
                            old_return_pct=Decimal(old.return_pct),
                            new_return_pct=result.net_return_pct,
                            is_final=result.is_final,
                        )
                    )
                    continue
                lines.append(
                    OutcomeLine(
                        symbol=signal.asset.symbol,
                        asset_type=asset_type,
                        horizon_days=horizon,
                        return_pct=result.net_return_pct,
                        benchmark_return_pct=result.benchmark_return_pct,
                        max_gain_pct=result.max_gain_pct,
                        max_drawdown_pct=result.max_drawdown_pct,
                        is_success=result.is_success,
                        is_final=result.is_final,
                        exit_reason=result.exit_reason,
                        exit_date=result.exit_date,
                        net_pnl_try=result.net_pnl_try,
                        deposit_return_pct=result.deposit_return_pct,
                        signal_id=signal.id,
                    )
                )
        except Exception as exc:
            logger.exception("%s ölçülemedi", signal.asset.symbol)
            stats.errors.append(
                {"symbol": signal.asset.symbol, "stage": "olcum", "message": redact(str(exc))[:500]}
            )

    for asset_type, count in sorted(skipped_class.items()):
        stats.notes.append(
            f"{_benchmark_symbol(asset_type)} fiyatı kaydedilemedi: {asset_type} sınıfı bu koşuda "
            f"ölçülmedi ({count} sinyal)"
        )
    if skipped_own:
        stats.notes.append(f"fiyatı kaydedilemediği için bu koşuda ölçülmedi: {skipped_own}")
    if stats.filled_deposit:
        stats.notes.append(f"mevduat geriye doldurma: {stats.filled_deposit} sonuç")
    if stats.recalculated_fee:
        stats.notes.append(f"{stats.recalculated_fee} sonuç fee_rate değişimiyle yeniden hesaplandı")
    if stats.recalculated_version:
        stats.notes.append(
            f"{stats.recalculated_version} sonuç hesap sürümü değişimiyle yeniden hesaplandı"
        )
    if changed_intermediate:
        stats.notes.append(f"{changed_intermediate} ara sonuç veri düzeltmesiyle değişti")
    orphans = repo.finals_without_shadow()
    if orphans:
        for signal_id, symbol, _asset_type in orphans:
            stats.errors.append(
                {
                    "symbol": symbol,
                    "stage": "takip_bitti",
                    "message": f"#{signal_id} resmi sonuç var, gölge satırı yok; takip bitti gönderilemiyor",
                }
            )
        stats.notes.append(
            f"{len(orphans)} resmi sonucun gölge satırı yok, takip bitti gönderilemedi: "
            f"{[item[0] for item in orphans]}"
        )
    stamp = utcnow()
    closed = [
        replace(row, held=_held_candles(prices, repo, row, today))
        for row in repo.claim_closed_notices(stamp)
    ]
    for note in stats.notes:
        logger.info(note)
    if lines or stats.errors:
        stats.message = build_outcome_message(
            when=moment,
            lines=lines,
            errors=stats.errors,
            manual=manual,
        )
        stats.outgoing.append(Outgoing(text=stats.message, label="sonuç özeti"))
    if restated:
        stats.outgoing.append(Outgoing(text=build_restatement_message(restated), label="yeniden ifade"))
    if corrected:
        stats.outgoing.append(Outgoing(text=build_correction_message(corrected), label="sonuç düzeltildi"))
    if closed:
        stats.outgoing.append(
            Outgoing(
                text=build_closed_message(closed),
                label="takip bitti",
                closed_position_ids=tuple(row.position_id for row in closed),
                closed_stamp=stamp,
            )
        )
    opened = repo.ensure_decisions()
    if opened:
        stats.notes.append(f"{len(opened)} sinyale eksik karar satırı açıldı: {opened}")
        logger.info(stats.notes[-1])
    stats.outgoing.extend(follow_pending_decisions(repo, today))
    logger.info("Ölçüm bitti: incelenen %s, yeni kayıt %s", stats.reviewed, stats.created)
    return stats


def _held_candles(prices: dict[int, list], repo: Repository, row, today: date) -> int | None:
    """Giriş ve çıkış dahil saklı mum sayısı; ölçüm de bu mumlarla yürür."""
    bars = prices.setdefault(row.asset_id, repo.get_prices(row.asset_id))
    count = sum(1 for candle in bars if row.entry_date <= candle.date <= min(row.exit_date, today))
    return count or None


REPORT_LABEL = "karne"


def weekly_report(
    repo: Repository, *, slot: str | None, now: datetime, manual: bool = False
) -> Outgoing:
    """Haftanın karnesi. Hafta, slotun planlanan gününden (yoksa bugünden) gelir.

    Okuma ya da metin hatası yükselir: yarım karne gönderilmez, koşu düşer.
    """
    reference = parse_slot(slot)[1].date() if slot else now.astimezone(TIMEZONE).date()
    week_start, week_end = week_window(reference)
    data = repo.weekly_report_data(week_start, week_end)
    return Outgoing(text=build_weekly_report(data, week_start, week_end, manual=manual), label=REPORT_LABEL)


CLOSED_BACKFILL_KEY = "tracking_closed_backfill"
TRACKING_FAILED_TEXT = "⚠️ Takip bloğu okunamadı (ayrıntı run_logs'ta)."


def attach_tracking(repo: Repository, stats: ScanStats, asset_types: list[str]) -> dict | None:
    """Gölge senkronundan SONRA çağrılır: blok o koşunun mark'larını gösterir.

    Blok tarama özetinin (stats.outgoing[0]) altına eklenir. Okuma bir
    savepoint içinde; hata taramayı düşürmez, hata kaydı döner.
    """
    if not stats.outgoing:
        return None
    try:
        with repo.session.begin_nested():
            rows = repo.list_tracking(asset_types, stats.created_signal_ids)
            bought = sorted({row.asset_id for row in rows if row.decision_status in {"bought", "bought_different"}})
            positions = repo.real_positions(bought)
    except Exception as exc:
        logger.exception("Takip bloğu okunamadı")
        summary = stats.outgoing[0]
        stats.outgoing[0] = replace(summary, text=f"{summary.text}\n{TRACKING_FAILED_TEXT}")
        return {"symbol": "-", "stage": "takip", "message": redact(str(exc))[:500]}
    block = build_tracking_block(rows, positions)
    if block:
        summary = stats.outgoing[0]
        stats.outgoing[0] = replace(summary, text=f"{summary.text}\n\n{block}")
    return None


STOP_LOOKBACK_DAYS = 20
STOP_LABELS = {("stock", "commodity"): "Hisse/Gümüş", ("crypto",): "Kripto"}


def attach_fx_check(repo: Repository, now: datetime) -> tuple[str, Outgoing | None, dict | None]:
    """Yahoo USDTRY=X ile TCMB döviz alış çapraz kontrolü (BIST taraması; yalnız uyarı).

    EVDS'ye ulaşılamaması, seri doğrulanamaması ya da 40 sn süre sınırı beklenen
    durumdur: yalnız not düşer, errors'a yazılmaz, koşu success kalır. errors yalnız
    beklenmeyen kod hatası için. Ayrışmada data_quality_issues'a excluded_until boş
    kayıt düşer (sinyal engellenmez) ve mum günü başına bir kez uyarı gider.
    """
    from src.config import USDTRY_SYMBOL

    try:
        asset = repo.get_by_symbol(USDTRY_SYMBOL)
        if asset is None:
            result = FxResult.skipped("USDTRY=X varlığı yok")
        else:
            candles = closed_candles(repo.get_prices(asset.id), asset_type="commodity", now=now)
            try:
                observations = fetch_tcmb_usdtry(now.astimezone(TIMEZONE).date())
            except FxSkip as skip:
                result = FxResult.skipped(skip.reason)
            else:
                result = compare_fx(candles, observations, now)
        outgoing = None
        if result.status == "ayrıştı" and asset is not None and result.yahoo_date is not None:
            with repo.session.begin_nested():
                repo.add_quality_issue(
                    asset_id=asset.id,
                    issue_date=result.yahoo_date,
                    issue_type=FX_ISSUE_TYPE,
                    details=result.details(),
                    excluded_until=None,
                )
                first = repo.mark_notice_once(FX_ISSUE_TYPE, result.yahoo_date.isoformat())
            if first:
                outgoing = Outgoing(text=warning_text(result), label="kur uyarısı")
        text = note_text(result)
        logger.info(text)
        return text, outgoing, None
    except Exception as exc:
        logger.exception("USD/TRY kontrolü beklenmeyen hata verdi")
        return (
            f"USD/TRY kontrol: hata · {SOURCE_TEXT}",
            None,
            {"symbol": USDTRY_SYMBOL, "stage": "kur_kontrol", "message": redact(str(exc))[:500]},
        )


def attach_stop_alerts(
    repo: Repository, stats: ScanStats, asset_types: list[str], today: date
) -> tuple[str, dict | None]:
    """Gerçek pozisyon stop uyarıları; attach_tracking'den sonra, tarama başına.

    Her uyarı gönderimden önce stop_alerts'a yazılır (claim); gönderilemezse
    runner satırı siler. Okuma hatası taramayı düşürmez: hata kaydı döner.
    Not satırı 0 pozisyonda da yazılır (kod yolunun çalıştığının kanıtı).
    """
    label = STOP_LABELS.get(tuple(asset_types), "/".join(asset_types))
    alerts: list[Outgoing] = []
    linked = no_stop = snoozed = 0
    try:
        with repo.session.begin_nested():
            candidates = repo.stop_candidates(asset_types, today - timedelta(days=STOP_LOOKBACK_DAYS))
            for candidate in candidates:
                if not candidate.stops:
                    no_stop += 1
                    if not candidate.no_stop_noticed:
                        claimed = repo.claim_no_stop_notice(candidate, today)
                        if claimed is not None:
                            alerts.append(
                                Outgoing(
                                    text=build_no_stop_message(candidate), label="stop yok",
                                    stop_alert_ids=(claimed,),
                                )
                            )
                    continue
                linked += 1
                decision = decide_alert(candidate, today)
                if decision.snoozed:
                    snoozed += 1
                if not decision.send:
                    continue
                claimed = repo.claim_stop_alert(candidate, decision, today)
                if claimed is None:
                    continue
                alerts.append(
                    Outgoing(
                        text=build_stop_message(candidate, decision),
                        label="stop",
                        markup=stop_keyboard(candidate.asset_id, claimed),
                        stop_alert_ids=(claimed,),
                    )
                )
    except Exception as exc:
        logger.exception("Stop uyarıları okunamadı")
        note = f"stop kontrolü ({label}): okunamadı"
        return note, {"symbol": "-", "stage": "stop_uyari", "message": redact(str(exc))[:500]}
    stop_count = sum(1 for item in alerts if item.markup is not None)
    stats.outgoing.extend(alerts)
    return stop_note(label, len(candidates), linked, no_stop, stop_count, snoozed), None


def unsent_stop_alerts(messages: list[Outgoing], sent: list[Outgoing]) -> list[int]:
    delivered = {id(item) for item in sent}
    return [
        alert_id
        for item in messages
        if item.stop_alert_ids and id(item) not in delivered
        for alert_id in item.stop_alert_ids
    ]


def _release_stop_alerts(alert_ids: list[int]) -> None:
    session = get_session_factory()()
    try:
        released = Repository(session).release_stop_alerts(alert_ids)
        session.commit()
        logger.info("Gönderilemeyen stop uyarısı iddiası silindi: %s satır", released)
    except Exception:
        session.rollback()
        logger.exception("Stop uyarısı iddiası silinemedi; bu uyarılar bugün gönderilmeyecek")
    finally:
        session.close()


def unsent_claims(messages: list[Outgoing], sent: list[Outgoing]) -> list[tuple[datetime, list[int]]]:
    """Gönderilemeyen "takip bitti" mesajlarının iddiaları (damga, satır id'leri)."""
    delivered = {id(item) for item in sent}
    return [
        (item.closed_stamp, list(item.closed_position_ids))
        for item in messages
        if item.closed_position_ids and item.closed_stamp is not None and id(item) not in delivered
    ]


def _release_claims(claims: list[tuple[datetime, list[int]]]) -> None:
    session = get_session_factory()()
    try:
        repo = Repository(session)
        released = sum(repo.release_closed_notices(ids, stamp) for stamp, ids in claims)
        session.commit()
        logger.info("Gönderilemeyen takip bitti iddiası geri alındı: %s satır", released)
    except Exception:
        session.rollback()
        logger.exception("Takip bitti iddiası geri alınamadı; bu satırlar gönderilmeyecek")
    finally:
        session.close()


def _benchmark_symbol(asset_type: str) -> str:
    from src.config import BENCHMARK_BY_TYPE

    return BENCHMARK_BY_TYPE[asset_type]


def _finish(
    repo: Repository,
    run_log: RunLog,
    status: str,
    scanned: int,
    created: int,
    errors: list[dict],
    notes: list[str] | None = None,
) -> None:
    repo.finish_run(
        run_log,
        status=status,
        assets_scanned=scanned,
        signals_created=created,
        errors=errors,
        notes=notes,
    )


def _hc_urls(settings: Settings) -> dict[str, str | None]:
    return {
        "bist": settings.hc_ping_bist,
        "crypto": settings.hc_ping_crypto,
        "evaluate": settings.hc_ping_evaluate,
        "report": settings.hc_ping_report,
    }


def _write_failed_run(mode: str, errors: list[dict], scanned: int, created: int) -> None:
    session = get_session_factory()()
    try:
        repo = Repository(session)
        run_log = repo.start_run(mode)
        _finish(repo, run_log, "failed", scanned, created, errors)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Hata kaydı yazılamadı")
    finally:
        session.close()


def _mark_slot(slot: str, status: str) -> None:
    session = get_session_factory()()
    try:
        Repository(session).set_slot_status(slot, status)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Slot durumu yazılamadı: %s", slot)
    finally:
        session.close()


def _note_late_error(run_id: int, status: str, scanned: int, created: int, errors: list[dict]) -> None:
    session = get_session_factory()()
    try:
        repo = Repository(session)
        run_log = session.get(RunLog, run_id)
        if run_log is None:
            return
        _finish(repo, run_log, status, scanned, created, errors)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Telegram hatası çalışma kaydına yazılamadı")
    finally:
        session.close()


def run(mode: str, *, slot: str | None = None, manual: bool = False) -> str:
    setup_logging()
    settings = get_settings()
    logger.info("%s çalışması başlıyor slot=%s", mode, slot or "-")
    session = None
    run_log = None
    scanned = 0
    created = 0
    errors: list[dict] = []
    notes: list[str] = []
    messages: list[Outgoing] = []
    caught: Exception | None = None
    status = "failed"
    hc_event: str | None = "fail"
    claimed = False
    try:
        session = get_session_factory()()
        repo = Repository(session)
        if not schema_matches(repo.alembic_revision(), code_revision()):
            logger.info(SCHEMA_SKIP_TEXT)
            if mode == "report":
                logger.info("karne gönderilmedi (şema)")
            try:
                send_messages(
                    settings.telegram_token,
                    settings.telegram_chat_id,
                    [SCHEMA_SKIP_TEXT],
                )
            except Exception:
                logger.exception("Şema uyarısı gönderilemedi")
            status = "success"
            hc_event = None
        elif slot and not manual and not repo.claim_slot(slot):
            logger.info("slot zaten alınmış: %s, iş atlandı", slot)
            session.commit()
            status = "success"
            hc_event = "success"
        else:
            claimed = bool(slot) and not manual
            run_log = repo.start_run(mode)
            seed_assets(repo)
            seed_rule_weights(repo)
            seed_settings(repo)
            now = datetime.now(TIMEZONE)
            if mode == "report":
                # Karne yalnız okur: tarama, evaluate, EVDS ve gölge senkronu yok.
                messages.append(weekly_report(repo, slot=slot, now=now, manual=manual))
                status = "success"
                # Slot "done" gönderimden SONRA: gönderim sürerken slot "running"
                # kalır, yedek cron ya da Worker ikinci karneyi başlatamaz.
                _finish(repo, run_log, status, 0, 0, [], notes)
                session.commit()
                hc_event = "success"
            else:
                scans: list[tuple[ScanStats, list[str]]] = []
                evaluated_outgoing: list[Outgoing] = []
                defer_bist = bool(slot) and not manual and mode == "bist" and not is_final_attempt(slot, now)
                deferred = False
                if mode in {"bist", "all"}:
                    stats = _scan(
                        repo,
                        settings,
                        "BIST",
                        ["stock", "commodity"],
                        defer_bist=defer_bist,
                        manual=manual,
                    )
                    if stats.deferred:
                        deferred = True
                        # Yalnız yeni veritabanı hataları: Yahoo "fiyat" hataları bugünkü
                        # gibi yazılmaz. Varsa koşu success görünmez, slot yine bekler.
                        waiting_errors = [
                            item for item in stats.errors if item.get("stage") in WAITING_STAGES
                        ]
                        if slot:
                            repo.set_slot_status(slot, "waiting")
                        if run_log is not None:
                            _finish(repo, run_log, "waiting", 0, 0, waiting_errors)
                        session.commit()
                        status = "partial" if waiting_errors else "success"
                        hc_event = "fail" if waiting_errors else None
                    else:
                        scanned += stats.scanned
                        created += stats.created
                        errors.extend(stats.errors)
                        scans.append((stats, ["stock", "commodity"]))
                if not deferred and mode in {"crypto", "all"}:
                    stats = _scan(repo, settings, "Kripto", ["crypto"], manual=manual)
                    scanned += stats.scanned
                    created += stats.created
                    errors.extend(stats.errors)
                    scans.append((stats, ["crypto"]))
                if not deferred and mode in {"evaluate", "all"}:
                    evaluated = _evaluate(repo, manual=manual)
                    errors.extend(evaluated.errors)
                    notes.extend(evaluated.notes)
                    evaluated_outgoing = evaluated.outgoing
                    logger.info("Tamamlanan ölçüm sayısı: %s", evaluated.created)
                if not deferred:
                    notice = refresh_deposit(repo, now.date())
                    sync_shadow(repo, now.date(), notes)
                    sync_random(repo, now.date(), notes)
                    # Takip bloğu gölge senkronundan sonra kurulur (güncel mark'lar).
                    for scan_stats, scan_types in scans:
                        failure = attach_tracking(repo, scan_stats, scan_types)
                        if failure is not None:
                            errors.append(failure)
                        stop_text, stop_failure = attach_stop_alerts(
                            repo, scan_stats, scan_types, now.date()
                        )
                        notes.append(stop_text)
                        if stop_failure is not None:
                            errors.append(stop_failure)
                        messages.extend(scan_stats.outgoing)
                        if scan_types == ["stock", "commodity"]:
                            fx_text, fx_outgoing, fx_failure = attach_fx_check(repo, now)
                            notes.append(fx_text)
                            if fx_outgoing is not None:
                                messages.append(fx_outgoing)
                            if fx_failure is not None:
                                errors.append(fx_failure)
                    messages.extend(evaluated_outgoing)
                    if notice and repo.mark_notice_once("evds", now.date().isoformat()):
                        messages.append(Outgoing(text=notice, label="evds uyarısı"))
                    status = "partial" if errors else "success"
                    if claimed and slot:
                        repo.set_slot_status(slot, "done")
                    _finish(repo, run_log, status, scanned, created, errors, notes)
                    session.commit()
                    hc_event = "success" if status == "success" else "fail"
    except Exception as exc:
        caught = exc
        status = "failed"
        hc_event = "fail"
        if session is not None:
            session.rollback()
            if claimed and slot:
                try:
                    repo.set_slot_status(slot, "failed")
                    session.commit()
                except Exception:
                    session.rollback()
        logger.exception("Çalışma başarısız")
        errors.append({"symbol": "-", "stage": "sistem", "message": redact(str(exc))[:500]})
        _write_failed_run(mode, errors, scanned, created)
    else:
        if messages and run_log is not None and hc_event is not None:
            sent: list[Outgoing] = []
            try:
                delivered, cleared = send_outgoing(
                    settings.telegram_token,
                    settings.telegram_chat_id,
                    messages,
                    sent=sent,
                )
                for signal_id, message_id in delivered:
                    repo.set_decision_message(signal_id, message_id)
                for signal_id in cleared:
                    repo.clear_decision_message(signal_id)
                if delivered or cleared:
                    session.commit()
                if mode == "report":
                    if not any(item.label == REPORT_LABEL for item in sent):
                        raise RuntimeError("karne Telegram'a gönderilmedi")
                    if claimed and slot:
                        repo.set_slot_status(slot, "done")
                        session.commit()
            except Exception as exc:
                logger.exception("Telegram gönderilemedi")
                claims = unsent_claims(messages, sent)
                if claims:
                    _release_claims(claims)
                stop_ids = unsent_stop_alerts(messages, sent)
                if stop_ids:
                    _release_stop_alerts(stop_ids)
                errors.append({"symbol": "-", "stage": "telegram", "message": redact(str(exc))[:500]})
                status = "partial"
                hc_event = "fail"
                if mode == "report":
                    # Karne gönderilemezse koşu başarısız; slot yeniden denenebilir.
                    status = "failed"
                    if claimed and slot:
                        _mark_slot(slot, "failed")
                _note_late_error(run_log.id, status, scanned, created, errors)
    finally:
        if session is not None:
            session.close()
    if hc_event is not None:
        ping_mode(mode, hc_event, _hc_urls(settings))
    if caught is not None:
        raise caught
    logger.info("%s çalışması bitti: %s", mode, status)
    return status
