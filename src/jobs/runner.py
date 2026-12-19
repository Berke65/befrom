"""Çalışma akışı: fiyat, puan, bütçe, ölçüm ve bildirim."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from src.analysis.indicators import compute_indicators, frame_ready
from src.analysis.scoring import cooldown_since, is_actionable, score_latest
from src.config import (
    ASSET_TYPES,
    COOLDOWN_DAYS,
    DEPOSIT_WITHHOLDING,
    MAX_SIGNAL_COUNT,
    MEASURE_VERSION,
    MIN_HISTORY_BARS,
    TIMEZONE,
    Settings,
    get_settings,
)
from src.data.candles import closed_candles
from src.data.evds import SERIES as DEPOSIT_SERIES
from src.data.evds import refresh_deposit
from src.data.market import collect_prices
from src.data.seed import seed_assets, seed_rule_weights, seed_settings
from src.data.types import PriceTarget
from src.db.models import Asset, RunLog
from src.db.repository import Repository, asset_type_value, utcnow
from src.db.schema_guard import SCHEMA_SKIP_TEXT, code_revision, schema_matches
from src.db.session import get_session_factory
from src.evaluation.measure import fee_rate_for, measure_horizon, needs_recalc
from src.evaluation.outcomes import horizons_for
from src.evaluation.reminders import follow_pending_decisions
from src.jobs.slots import is_final_attempt
from src.logging_setup import setup_logging
from src.notify.healthchecks import ping_mode
from src.notify.telegram import (
    OutcomeLine,
    Outgoing,
    RestatedLine,
    SignalLine,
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
from src.portfolio.budget import (
    Allocation,
    BudgetCandidate,
    allocate,
    applied_stop,
    available_budget,
    budget_notice,
    concentrated_symbols,
    max_ratio_for,
)
from src.portfolio.random_book import Eligible, place_random
from src.portfolio.shadow import sync_random, sync_shadow
from src.validation.quality import QualityIssue, describe, inspect_candles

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


@dataclass
class EvalStats:
    reviewed: int = 0
    created: int = 0
    recalculated_fee: int = 0
    recalculated_version: int = 0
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


def _bar_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value)[:10]
    return date.fromisoformat(text)


def _dedupe(assets: list[Asset]) -> list[Asset]:
    seen: set[int] = set()
    unique: list[Asset] = []
    for asset in assets:
        if asset.id in seen:
            continue
        seen.add(asset.id)
        unique.append(asset)
    return unique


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
    for asset in assets:
        asset_type = asset_type_value(asset.asset_type)
        candles = closed_candles(
            fetched.get(asset.symbol, []),
            asset_type=asset_type,
            now=now,
        )
        if candles:
            repo.upsert_prices(asset.id, candles)
            continue
        if not _known_error(errors, asset.symbol):
            errors.append({"symbol": asset.symbol, "stage": "fiyat", "message": "Fiyat gelmedi"})
    return issues


def _stocks_are_behind(repo: Repository, assets: list[Asset], now: datetime) -> bool:
    stocks = [asset for asset in assets if asset_type_value(asset.asset_type) == "stock"]
    if not stocks:
        return False
    stale = 0
    for asset in stocks:
        candles = closed_candles(repo.get_prices(asset.id), asset_type="stock", now=now)
        issues = inspect_candles(candles, asset_type="stock", now=now)
        if any(issue.issue_type == "stale_date" for issue in issues):
            stale += 1
    return stale * 2 > len(stocks)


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
    if defer_bist and _stocks_are_behind(repo, trade_assets, now):
        stats.deferred = True
        logger.info("BIST verisi geride, slot bekliyor")
        return stats

    since = cooldown_since(today)
    weights_cache: dict[str, dict[str, Decimal]] = {}
    candidates: list[BudgetCandidate] = []
    eligible: list[Eligible] = []
    created: list[tuple[str, date]] = []
    scored: dict[str, tuple[Asset, object, date]] = {}
    failed_symbols = {item.get("symbol") for item in stats.errors}

    for asset in trade_assets:
        stats.scanned += 1
        if asset.symbol in failed_symbols:
            continue
        asset_type = asset_type_value(asset.asset_type)
        try:
            candles = closed_candles(repo.get_prices(asset.id), asset_type=asset_type)
            if len(candles) < MIN_HISTORY_BARS:
                stats.skipped_short.append(asset.symbol)
                logger.warning(
                    "%s atlandı: %s gün veri var, en az %s gerekli",
                    asset.symbol,
                    len(candles),
                    MIN_HISTORY_BARS,
                )
                continue
            issues = list(fetched_issues.get(asset.symbol, []))
            issues.extend(inspect_candles(candles, asset_type=asset_type, now=now))
            blocked = repo.is_signal_blocked(asset.id, today)
            if issues or blocked:
                _remember_issues(repo, stats, asset, issues, today)
                continue
            frame = compute_indicators(candles)
            if not frame.attrs.get("volume_known", True):
                logger.info("%s hacim verisi yok, volume_spike atlandı", asset.symbol)
            if not frame_ready(frame):
                stats.skipped_short.append(asset.symbol)
                logger.warning("%s atlandı: göstergeler hazır değil", asset.symbol)
                continue
            last = frame.iloc[-1]
            price = Decimal(str(last["close"]))
            atr = Decimal(str(last["atr"]))
            bar_day = _bar_date(last["date"])
            if price > 0 and atr.is_finite() and atr >= 0:
                eligible.append(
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
                weights_cache[asset_type] = repo.get_weights(asset_type)
            result = score_latest(frame, weights_cache[asset_type])
            if not is_actionable(result.total):
                logger.info("%s puan %s, eşik altında", asset.symbol, result.total)
                continue
            if repo.has_recent_signal(asset.id, since):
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
            scored[asset.symbol] = (
                asset,
                result,
                bar_day,
                candles[-1].source,
            )
        except Exception as exc:
            logger.exception("%s puanlanamadı", asset.symbol)
            stats.errors.append({"symbol": asset.symbol, "stage": "puan", "message": str(exc)[:500]})

    lines: list[SignalLine] = []
    unsaved: list[str] = []
    holdings = repo.position_values()
    blocked = concentrated_symbols(holdings)
    ranked = sorted(
        (item for item in candidates if item.symbol not in blocked),
        key=lambda item: (-item.score, item.symbol),
    )[:MAX_SIGNAL_COUNT]
    funded: list[Allocation] = []
    for asset_type in sorted({item.asset_type for item in ranked}):
        group = [item for item in ranked if item.asset_type == asset_type]
        class_budget = available_budget(settings.budget_try, asset_type, holdings)
        funded.extend(
            allocate(
                group,
                class_budget,
                max_count=len(group),
                max_ratio=max_ratio_for(settings.budget_try, class_budget),
            )
        )
    for item in funded:
        if item.quantity <= 0 or item.spent_try <= 0:
            logger.info("%s için tam adet çıkmadı, sinyal yazılmadı", item.symbol)
            continue
        saved, error = _save_signal(repo, item, scored[item.symbol])
        if error is not None:
            stats.errors.append(error)
            unsaved.append(display_name(item.symbol, item.asset_type))
            continue
        if saved is None:
            continue
        created.append((item.asset_type, scored[item.symbol][2]))
        stats.created += 1
        lines.append(saved)

    place_random(repo, settings.budget_try, created, eligible, holdings)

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
    stats.outgoing = [Outgoing(text=summary + notice)]
    for line in lines:
        stats.outgoing.append(
            Outgoing(
                text=build_signal_message(line),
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
    for issue in issues:
        repo.add_quality_issue(
            asset_id=asset.id,
            issue_date=issue.issue_date,
            issue_type=issue.issue_type,
            details=issue.details,
            excluded_until=issue.excluded_until,
        )
    label = display_name(asset.symbol, asset_type_value(asset.asset_type))
    if issues:
        message = "; ".join(describe(issue) for issue in issues)
    else:
        until = repo.exclusion_until(asset.id, today)
        stamp = until.strftime("%d.%m.%Y") if until else ""
        message = f"{stamp} tarihine kadar sinyal yok"
    stats.warnings.append({"symbol": label, "message": message})
    logger.info("%s sinyal dışı: %s", asset.symbol, message)


def _snapshot_price(result: object) -> Decimal:
    """Kayıt fiyatı, bütçe nesnesinde değil gösterge anlık görüntüsündedir."""
    snapshot = result.snapshot
    if "close" not in snapshot:
        raise KeyError("Gösterge anlık görüntüsünde close yok")
    return Decimal(str(snapshot["close"]))


def _save_signal(
    repo: Repository, item: Allocation, packed: tuple
) -> tuple[SignalLine | None, dict | None]:
    asset, result, signal_date, source = packed
    rules = [hit.rule for hit in result.hits]
    try:
        price = _snapshot_price(result)
        stop, low_confidence = applied_stop(price, item.stop_price, source)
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
        return None, {"symbol": item.symbol, "stage": "kayit", "message": str(exc)[:500]}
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

    Yeni satır: ufuk doldu ya da öncesinde stop/gap oldu. Komisyon oranı veya
    hesap sürümü değişmiş satır sessizce yeniden hesaplanır, sayısı run_logs'a
    not düşülür. signal_outcomes (eski tanım) yazılmaz; eski satırı olan ufuk
    yeni tanımla ilk kez yazılınca tek "Ölçüm tanımı güncellendi" mesajında
    eski → yeni gösterilir.
    """
    stats = EvalStats()
    moment = now if now is not None else datetime.now(TIMEZONE)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=TIMEZONE)
    else:
        moment = moment.astimezone(TIMEZONE)
    today = moment.date()
    stored = repo.list_results()
    fees = {asset_type: fee_rate_for(repo, asset_type) for asset_type in ASSET_TYPES}
    pending: list[tuple] = []
    needed: set[int] = set()
    missing_benchmarks: set[str] = set()
    for signal in repo.list_signals():
        asset_type = asset_type_value(signal.asset.asset_type)
        todo: list[tuple[int, str]] = []
        for horizon in horizons_for(asset_type):
            row = stored.get((signal.id, horizon))
            if row is None:
                todo.append((horizon, "new"))
            elif needs_recalc(row[0], row[1], fees[asset_type]):
                reason = "fee" if row[1] == MEASURE_VERSION else "version"
                todo.append((horizon, reason))
        if not todo:
            continue
        pending.append((signal, asset_type, todo))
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

    rates = repo.list_rates(DEPOSIT_SERIES)
    raw_withholding = repo.get_setting("deposit_withholding")
    withholding = Decimal(raw_withholding) if raw_withholding else DEPOSIT_WITHHOLDING
    prices: dict[int, list] = {}
    lines: list[OutcomeLine] = []
    restated: list[RestatedLine] = []
    for signal, asset_type, todo in pending:
        stats.reviewed += 1
        try:
            asset_prices = [
                candle
                for candle in prices.setdefault(signal.asset_id, repo.get_prices(signal.asset_id))
                if candle.date <= today
            ]
            benchmark = repo.get_by_symbol(_benchmark_symbol(asset_type))
            benchmark_prices = []
            if benchmark is not None:
                benchmark_prices = prices.setdefault(benchmark.id, repo.get_prices(benchmark.id))
            archived = {outcome.horizon_days: outcome for outcome in signal.outcomes}
            for horizon, reason in todo:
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
                if result is None:
                    continue
                repo.save_result(signal.id, result, utcnow())
                if reason == "fee":
                    stats.recalculated_fee += 1
                    continue
                if reason == "version":
                    stats.recalculated_version += 1
                    continue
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
                {"symbol": signal.asset.symbol, "stage": "olcum", "message": str(exc)[:500]}
            )

    if stats.recalculated_fee:
        stats.notes.append(f"{stats.recalculated_fee} sonuç fee_rate değişimiyle yeniden hesaplandı")
    if stats.recalculated_version:
        stats.notes.append(
            f"{stats.recalculated_version} sonuç hesap sürümü değişimiyle yeniden hesaplandı"
        )
    for note in stats.notes:
        logger.info(note)
    if lines or stats.errors:
        stats.message = build_outcome_message(
            when=moment,
            lines=lines,
            errors=stats.errors,
            manual=manual,
        )
        stats.outgoing.append(Outgoing(text=stats.message))
    if restated:
        stats.outgoing.append(Outgoing(text=build_restatement_message(restated)))
    opened = repo.ensure_decisions()
    if opened:
        stats.notes.append(f"{len(opened)} sinyale eksik karar satırı açıldı: {opened}")
        logger.info(stats.notes[-1])
    stats.outgoing.extend(follow_pending_decisions(repo, today))
    logger.info("Ölçüm bitti: incelenen %s, yeni kayıt %s", stats.reviewed, stats.created)
    return stats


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
                    if slot:
                        repo.set_slot_status(slot, "waiting")
                    if run_log is not None:
                        _finish(repo, run_log, "waiting", 0, 0, [])
                    session.commit()
                    status = "success"
                    hc_event = None
                else:
                    scanned += stats.scanned
                    created += stats.created
                    errors.extend(stats.errors)
                    messages.extend(stats.outgoing)
            if not deferred and mode in {"crypto", "all"}:
                stats = _scan(repo, settings, "Kripto", ["crypto"], manual=manual)
                scanned += stats.scanned
                created += stats.created
                errors.extend(stats.errors)
                messages.extend(stats.outgoing)
            if not deferred and mode in {"evaluate", "all"}:
                evaluated = _evaluate(repo, manual=manual)
                errors.extend(evaluated.errors)
                notes.extend(evaluated.notes)
                messages.extend(evaluated.outgoing)
                logger.info("Tamamlanan ölçüm sayısı: %s", evaluated.created)
            if not deferred:
                notice = refresh_deposit(repo, now.date())
                if notice and repo.mark_notice_once("evds", now.date().isoformat()):
                    messages.append(Outgoing(text=notice))
                sync_shadow(repo, now.date())
                sync_random(repo, now.date())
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
        errors.append({"symbol": "-", "stage": "sistem", "message": str(exc)[:500]})
        _write_failed_run(mode, errors, scanned, created)
    else:
        if messages and run_log is not None and hc_event is not None:
            try:
                delivered, cleared = send_outgoing(
                    settings.telegram_token,
                    settings.telegram_chat_id,
                    messages,
                )
                for signal_id, message_id in delivered:
                    repo.set_decision_message(signal_id, message_id)
                for signal_id in cleared:
                    repo.clear_decision_message(signal_id)
                if delivered or cleared:
                    session.commit()
            except Exception as exc:
                logger.exception("Telegram gönderilemedi")
                errors.append({"symbol": "-", "stage": "telegram", "message": str(exc)[:500]})
                status = "partial"
                hc_event = "fail"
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
