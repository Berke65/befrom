"""Gölge pozisyon. Kullanıcı kararları bu hesabı açmaz ve kapatmaz.

Giriş, sinyal mumundan sonraki ilk mumun açılışıdır. O mum yoksa pozisyon
giriş bekler. signal.price saklanır, burada giriş fiyatı olarak kullanılmaz.
Yürüyüş kuralı src/evaluation/measure.py'dedir (tek ölçüm tanımı); gölge,
sonuç ölçümü ve rastgele portföy aynı fonksiyonu kullanır.

Ölçek (src/evaluation/scale.py): yürüyüş, mumlar öneri ölçeğine çevrildikten
sonra yapılır; stop ve lot değişmez. Kapanmış pozisyonlar da her koşuda
yeniden yürünür; saf ölçeklemede sonuç değişmez, Yahoo veri düzeltmesinde
değişebilir (çıkış değişirse run_logs.notes'a yazılır).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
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
    walk,
)
from src.evaluation.scale import Scale, anchor_for, scale_of, to_signal_scale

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
    scale_anchor: list | None = field(default=None, compare=False)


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


def rewalk(state: PaperState, candles: list[Candle]) -> PaperState:
    """Kapanmış olsa bile pozisyonu saklanan (öneri ölçeğindeki) mumlarla baştan yürütür."""
    return advance(replace(state, status="waiting_entry"), candles)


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


def _note_revision(repo, asset_id: int, scale: Scale, today: date) -> None:
    if scale.consistent:
        return
    repo.add_quality_issue(
        asset_id=asset_id,
        issue_date=today,
        issue_type="price_revision",
        details={
            "kaynak": "çapa",
            "oran": format(scale.raw, "f"),
            "fark": format(scale.spread, "f"),
        },
        excluded_until=None,
    )


def signal_candles(repo, signal, raw: list[Candle], today: date) -> tuple[list[Candle], Scale]:
    """Sinyalin mumları öneri ölçeğinde. Çapa yoksa ilk kez yazılır (yeni sinyalde
    aynı koşu, eski sinyalde geriye doldurma; sapma kontrolü signals.price ile)."""
    asset_type = asset_type_value(signal.asset.asset_type)
    anchor = signal.scale_anchor
    if not anchor:
        anchor = anchor_for(raw, signal.signal_date, asset_type, Decimal(signal.price))
        if anchor:
            repo.set_signal_anchor(signal.id, anchor)
    scale = scale_of(anchor, raw)
    _note_revision(repo, signal.asset_id, scale, today)
    return to_signal_scale(raw, scale.factor), scale


def _random_candles(repo, state: PaperState, raw: list[Candle], today: date) -> tuple[list[Candle], Scale]:
    anchor = state.scale_anchor
    if not anchor and state.position_id is not None:
        reference = repo.first_seen_close(state.asset_id, state.signal_date)
        anchor = anchor_for(raw, state.signal_date, state.asset_type, reference)
        if anchor:
            repo.set_paper_anchor(state.position_id, anchor)
    scale = scale_of(anchor, raw)
    _note_revision(repo, state.asset_id, scale, today)
    return to_signal_scale(raw, scale.factor), scale


def _write_mark(
    repo,
    prices: _Prices,
    state: PaperState,
    position_id: int,
    candles: list[Candle],
    scale: Scale,
    today: date,
) -> None:
    mark = mark_position(
        status=state.status,
        entry_date=state.entry_date,
        entry_price=state.entry_price,
        exit_date=state.exit_date,
        exit_price=state.exit_price,
        quantity=state.quantity,
        candles=candles,
        benchmark=prices.benchmark(state.asset_type),
        fee=fee_rate_for(repo, state.asset_type),
        today=today,
    )
    if mark is not None:
        repo.save_paper_marks(position_id, replace(mark, scale_factor=scale.factor))


def _exit_note(before: PaperState | None, after: PaperState, label: str) -> str | None:
    if before is None or before.status != "closed":
        return None
    if (before.exit_reason, before.exit_date) == (after.exit_reason, after.exit_date):
        return None
    return (
        f"{label} çıkışı değişti: {before.exit_reason} {before.exit_date} → "
        f"{after.exit_reason} {after.exit_date}"
    )


def _step(
    repo,
    prices: _Prices,
    state: PaperState,
    candles: list[Candle],
    scale: Scale,
    today: date,
    label: str,
    before: PaperState | None,
    notes: list[str] | None,
) -> PaperState:
    updated = rewalk(state, candles)
    position_id = repo.save_paper(updated)
    if updated.status == "open":
        mark = mark_close(candles, today)
        if mark is not None:
            repo.save_paper_snapshot(position_id, today, mark)
    _write_mark(repo, prices, updated, position_id, candles, scale, today)
    note = _exit_note(before, updated, label)
    if note is not None and notes is not None:
        notes.append(note)
    return updated


def sync_shadow(repo, today: date, notes: list[str] | None = None) -> list[PaperState]:
    """Her sinyal için bir gölge satırı. İkinci çağrı satır çoğaltmaz."""
    existing = {
        row.signal_id: row for row in repo.list_paper("shadow") if row.signal_id is not None
    }
    prices = _Prices(repo)
    done: list[PaperState] = []
    for signal in repo.list_signals():
        asset_type = asset_type_value(signal.asset.asset_type)
        before = existing.get(signal.id)
        base = before or PaperState(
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
        current = replace(
            base,
            symbol=signal.asset.symbol,
            asset_type=asset_type,
            quantity=Decimal(signal.suggested_quantity),
            stop_price=Decimal(signal.suggested_stop_price),
        )
        candles, scale = signal_candles(repo, signal, prices.of(signal.asset_id), today)
        label = f"gölge #{signal.id} {signal.asset.symbol}"
        done.append(_step(repo, prices, current, candles, scale, today, label, before, notes))
    return done


def sync_random(repo, today: date, notes: list[str] | None = None) -> list[PaperState]:
    """Rastgele pozisyonları gölge ile aynı yürüyüşten, ölçekten ve komisyondan geçirir."""
    prices = _Prices(repo)
    done: list[PaperState] = []
    for current in repo.list_paper("random"):
        candles, scale = _random_candles(repo, current, prices.of(current.asset_id), today)
        label = f"rastgele {current.symbol} {current.signal_date}"
        done.append(_step(repo, prices, current, candles, scale, today, label, current, notes))
    return done
