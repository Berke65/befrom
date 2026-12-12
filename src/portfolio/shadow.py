"""Gölge pozisyon. Kullanıcı kararları bu hesabı açmaz ve kapatmaz.

Giriş, sinyal mumundan sonraki ilk mumun açılışıdır. O mum yoksa pozisyon
giriş bekler. signal.price saklanır, burada giriş fiyatı olarak kullanılmaz.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from src.config import CRYPTO_HORIZONS, STOCK_HORIZONS
from src.data.types import Candle
from src.db.repository import asset_type_value

HORIZON_SESSIONS = max(STOCK_HORIZONS)
HORIZON_CALENDAR_DAYS = max(CRYPTO_HORIZONS)


@dataclass(frozen=True)
class PaperState:
    signal_id: int | None
    asset_id: int
    asset_type: str
    symbol: str
    quantity: Decimal
    stop_price: Decimal
    signal_date: date
    status: str
    book: str = "shadow"
    entry_date: date | None = None
    entry_price: Decimal | None = None
    exit_date: date | None = None
    exit_price: Decimal | None = None
    exit_reason: str | None = None


def _forward(candles: list[Candle], signal_date: date) -> list[Candle]:
    return sorted(
        (candle for candle in candles if candle.date > signal_date),
        key=lambda candle: candle.date,
    )


def horizon_candle(asset_type: str, signal_date: date, candles: list[Candle]) -> Candle | None:
    """Hisse ve gümüşte 20. sonraki mum. Kriptoda 30 takvim günü sonraki mum."""
    forward = _forward(candles, signal_date)
    if asset_type == "crypto":
        target = signal_date + timedelta(days=HORIZON_CALENDAR_DAYS)
        return next((candle for candle in forward if candle.date == target), None)
    if len(forward) < HORIZON_SESSIONS:
        return None
    return forward[HORIZON_SESSIONS - 1]


def advance(state: PaperState, candles: list[Candle]) -> PaperState:
    """Saklanan mumlarla pozisyonu baştan yürütür. Kapanmış pozisyona dokunmaz."""
    if state.status == "closed":
        return state
    forward = _forward(candles, state.signal_date)
    if not forward:
        return replace(
            state,
            status="waiting_entry",
            entry_date=None,
            entry_price=None,
            exit_date=None,
            exit_price=None,
            exit_reason=None,
        )
    entry = forward[0]
    horizon = horizon_candle(state.asset_type, state.signal_date, candles)
    status = "open"
    exit_date: date | None = None
    exit_price: Decimal | None = None
    exit_reason: str | None = None
    for candle in forward:
        if horizon is not None and candle.date > horizon.date:
            break
        if candle.open < state.stop_price:
            exit_date, exit_price, exit_reason = candle.date, candle.open, "gap"
            status = "closed"
            break
        if candle.low <= state.stop_price:
            exit_date, exit_price, exit_reason = candle.date, state.stop_price, "stop"
            status = "closed"
            break
        if horizon is not None and candle.date == horizon.date:
            exit_date, exit_price, exit_reason = candle.date, candle.close, "horizon"
            status = "closed"
            break
    return replace(
        state,
        status=status,
        entry_date=entry.date,
        entry_price=entry.open,
        exit_date=exit_date,
        exit_price=exit_price,
        exit_reason=exit_reason,
    )


def mark_close(candles: list[Candle], today: date) -> Decimal | None:
    prior = [candle.close for candle in candles if candle.date <= today]
    if not prior:
        return None
    return prior[-1]


def sync_shadow(repo, today: date) -> list[PaperState]:
    """Her sinyal için bir gölge satırı. İkinci çağrı satır çoğaltmaz."""
    existing = {
        row.signal_id: row for row in repo.list_paper("shadow") if row.signal_id is not None
    }
    done: list[PaperState] = []
    for signal in repo.list_signals():
        asset_type = asset_type_value(signal.asset.asset_type)
        current = existing.get(signal.id)
        if current is not None and current.status == "closed":
            done.append(current)
            continue
        if current is None:
            current = PaperState(
                book="shadow",
                signal_id=signal.id,
                asset_id=signal.asset_id,
                asset_type=asset_type,
                symbol=signal.asset.symbol,
                quantity=Decimal(signal.suggested_quantity),
                stop_price=Decimal(signal.suggested_stop_price),
                signal_date=signal.signal_date,
                status="waiting_entry",
            )
        else:
            current = replace(
                current,
                symbol=signal.asset.symbol,
                asset_type=asset_type,
                quantity=Decimal(signal.suggested_quantity),
                stop_price=Decimal(signal.suggested_stop_price),
            )
        updated = advance(current, repo.get_prices(signal.asset_id))
        position_id = repo.save_paper(updated)
        if updated.status == "open":
            mark = mark_close(repo.get_prices(signal.asset_id), today)
            if mark is not None:
                repo.save_paper_snapshot(position_id, today, mark)
        done.append(updated)
    return done


def sync_random(repo, today: date) -> list[PaperState]:
    """Rastgele pozisyonları gölge ile aynı yürüyüşten geçirir."""
    done: list[PaperState] = []
    for current in repo.list_paper("random"):
        if current.status == "closed":
            done.append(current)
            continue
        updated = advance(current, repo.get_prices(current.asset_id))
        position_id = repo.save_paper(updated)
        if updated.status == "open":
            mark = mark_close(repo.get_prices(current.asset_id), today)
            if mark is not None:
                repo.save_paper_snapshot(position_id, today, mark)
        done.append(updated)
    return done
