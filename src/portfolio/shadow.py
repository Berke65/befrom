"""Gölge pozisyon. Kullanıcı kararları bu hesabı açmaz ve kapatmaz.

Giriş, sinyal mumundan sonraki ilk mumun açılışıdır. O mum yoksa pozisyon
giriş bekler. signal.price saklanır, burada giriş fiyatı olarak kullanılmaz.
Yürüyüş kuralı src/evaluation/measure.py'dedir (tek ölçüm tanımı); gölge,
sonuç ölçümü ve rastgele portföy aynı fonksiyonu kullanır.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from src.config import BENCHMARK_BY_TYPE, CRYPTO_HORIZONS, STOCK_HORIZONS
from src.data.types import Candle
from src.db.repository import asset_type_value
from src.evaluation.measure import (
    fee_rate_for,
    final_horizon,
    forward_candles,
    horizon_bound,
    mark_position,
    needs_recalc,
    walk,
)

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
    position_id: int | None = None
    fee_rate: Decimal | None = None
    calc_version: int | None = None


def _forward(candles: list[Candle], signal_date: date) -> list[Candle]:
    return forward_candles(candles, signal_date)


def horizon_candle(asset_type: str, signal_date: date, candles: list[Candle]) -> Candle | None:
    """Hisse ve gümüşte 20. sonraki mum. Kriptoda 30 takvim günü sonraki mum."""
    return horizon_bound(asset_type, signal_date, candles, final_horizon(asset_type)).end


def advance(state: PaperState, candles: list[Candle]) -> PaperState:
    """Saklanan mumlarla pozisyonu baştan yürütür. Kapanmış pozisyona dokunmaz."""
    if state.status == "closed":
        return state
    bound = horizon_bound(
        state.asset_type, state.signal_date, candles, final_horizon(state.asset_type)
    )
    path = walk(candles, state.signal_date, state.stop_price, bound)
    if path.entry is None:
        return replace(
            state,
            status="waiting_entry",
            entry_date=None,
            entry_price=None,
            exit_date=None,
            exit_price=None,
            exit_reason=None,
        )
    return replace(
        state,
        status="open" if path.exit_reason is None else "closed",
        entry_date=path.entry.date,
        entry_price=path.entry.open,
        exit_date=path.exit_date,
        exit_price=path.exit_price,
        exit_reason=path.exit_reason,
    )


def mark_close(candles: list[Candle], today: date) -> Decimal | None:
    prior = [candle.close for candle in candles if candle.date <= today]
    if not prior:
        return None
    return prior[-1]


class _Prices:
    """Bir senkron boyunca aynı varlığın mumlarını bir kez okur."""

    def __init__(self, repo) -> None:
        self.repo = repo
        self.cache: dict[int, list[Candle]] = {}
        self.benchmark_ids: dict[str, int | None] = {}

    def of(self, asset_id: int) -> list[Candle]:
        if asset_id not in self.cache:
            self.cache[asset_id] = self.repo.get_prices(asset_id)
        return self.cache[asset_id]

    def benchmark(self, asset_type: str) -> list[Candle]:
        symbol = BENCHMARK_BY_TYPE[asset_type]
        if symbol not in self.benchmark_ids:
            asset = self.repo.get_by_symbol(symbol)
            self.benchmark_ids[symbol] = None if asset is None else int(asset.id)
        asset_id = self.benchmark_ids[symbol]
        return [] if asset_id is None else self.of(asset_id)


def _write_mark(repo, prices: _Prices, state: PaperState, position_id: int, today: date) -> None:
    fee = fee_rate_for(repo, state.asset_type)
    mark = mark_position(
        status=state.status,
        entry_date=state.entry_date,
        entry_price=state.entry_price,
        exit_date=state.exit_date,
        exit_price=state.exit_price,
        quantity=state.quantity,
        candles=prices.of(state.asset_id),
        benchmark=prices.benchmark(state.asset_type),
        fee=fee,
        today=today,
    )
    if mark is not None:
        repo.save_paper_marks(position_id, mark)


def _refresh_closed(repo, prices: _Prices, state: PaperState, today: date) -> None:
    """Kapanmış satırın yürüyüşüne dokunmaz; yalnız türetilmiş alanları tazeler."""
    if state.position_id is None:
        return
    fee = fee_rate_for(repo, state.asset_type)
    if needs_recalc(state.fee_rate, state.calc_version, fee):
        _write_mark(repo, prices, state, state.position_id, today)


def sync_shadow(repo, today: date) -> list[PaperState]:
    """Her sinyal için bir gölge satırı. İkinci çağrı satır çoğaltmaz."""
    existing = {
        row.signal_id: row for row in repo.list_paper("shadow") if row.signal_id is not None
    }
    prices = _Prices(repo)
    done: list[PaperState] = []
    for signal in repo.list_signals():
        asset_type = asset_type_value(signal.asset.asset_type)
        current = existing.get(signal.id)
        if current is not None and current.status == "closed":
            _refresh_closed(repo, prices, current, today)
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
        candles = prices.of(signal.asset_id)
        updated = advance(current, candles)
        position_id = repo.save_paper(updated)
        if updated.status == "open":
            mark = mark_close(candles, today)
            if mark is not None:
                repo.save_paper_snapshot(position_id, today, mark)
        _write_mark(repo, prices, updated, position_id, today)
        done.append(updated)
    return done


def sync_random(repo, today: date) -> list[PaperState]:
    """Rastgele pozisyonları gölge ile aynı yürüyüşten ve aynı komisyondan geçirir."""
    prices = _Prices(repo)
    done: list[PaperState] = []
    for current in repo.list_paper("random"):
        if current.status == "closed":
            _refresh_closed(repo, prices, current, today)
            done.append(current)
            continue
        candles = prices.of(current.asset_id)
        updated = advance(current, candles)
        position_id = repo.save_paper(updated)
        if updated.status == "open":
            mark = mark_close(candles, today)
            if mark is not None:
                repo.save_paper_snapshot(position_id, today, mark)
        _write_mark(repo, prices, updated, position_id, today)
        done.append(updated)
    return done
