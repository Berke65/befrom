"""Gölge pozisyon giriş, stop ve vade kuralları."""

from datetime import date, timedelta
from decimal import Decimal

from src.data.types import Candle
from src.db.models import AssetType
from src.portfolio.shadow import PaperState, advance, sync_shadow
from tests.memory_repository import MemoryRepository


def _candle(day: date, open_: str, low: str, close: str, high: str | None = None) -> Candle:
    return Candle(
        date=day,
        open=Decimal(open_),
        high=Decimal(high or open_),
        low=Decimal(low),
        close=Decimal(close),
        volume=Decimal("100"),
    )


def _state(**overrides: object) -> PaperState:
    base = dict(
        signal_id=1,
        asset_id=1,
        asset_type="stock",
        symbol="AHGAZ.IS",
        quantity=Decimal("10"),
        stop_price=Decimal("10"),
        signal_date=date(2026, 1, 1),
        status="waiting_entry",
    )
    base.update(overrides)
    return PaperState(**base)


def _forward(count: int, *, open_: str = "12", low: str = "11", close: str = "13") -> list[Candle]:
    start = date(2026, 1, 2)
    return [
        _candle(start + timedelta(days=offset), open_, low, close) for offset in range(count)
    ]


def test_entry_is_the_next_open_not_the_signal_price() -> None:
    updated = advance(_state(), _forward(1))
    assert updated.status == "open"
    assert updated.entry_price == Decimal("12")
    assert updated.entry_date == date(2026, 1, 2)


def test_position_waits_until_the_next_candle_exists() -> None:
    updated = advance(_state(), [_candle(date(2026, 1, 1), "9", "8", "10")])
    assert updated.status == "waiting_entry"
    assert updated.entry_price is None


def test_gap_open_exits_at_the_open() -> None:
    candles = _forward(3)
    candles[0] = _candle(date(2026, 1, 2), "9", "8", "9.5")
    updated = advance(_state(), candles)
    assert updated.status == "closed"
    assert updated.exit_reason == "gap"
    assert updated.exit_price == Decimal("9")
    assert updated.entry_price == Decimal("9")


def test_low_at_the_stop_exits_at_the_stop() -> None:
    candles = _forward(3)
    candles[1] = _candle(date(2026, 1, 3), "12", "10", "11")
    updated = advance(_state(), candles)
    assert updated.exit_reason == "stop"
    assert updated.exit_price == Decimal("10")
    assert updated.exit_date == date(2026, 1, 3)


def test_horizon_exits_at_the_twentieth_close() -> None:
    candles = _forward(20, close="15")
    updated = advance(_state(), candles)
    assert updated.exit_reason == "horizon"
    assert updated.exit_date == date(2026, 1, 21)
    assert updated.exit_price == Decimal("15")


def test_stop_wins_when_the_horizon_candle_also_breaks_the_stop() -> None:
    candles = _forward(20, close="15")
    candles[-1] = _candle(date(2026, 1, 21), "12", "9", "15")
    updated = advance(_state(), candles)
    assert updated.exit_reason == "stop"
    assert updated.exit_price == Decimal("10")


def test_a_short_history_stays_open() -> None:
    updated = advance(_state(), _forward(5))
    assert updated.status == "open"
    assert updated.exit_reason is None


def test_crypto_horizon_is_thirty_calendar_days() -> None:
    signal = date(2026, 1, 1)
    target = date(2026, 1, 31)
    candles = [_candle(signal + timedelta(days=offset), "12", "11", "13") for offset in range(1, 30)]
    updated = advance(_state(asset_type="crypto", signal_date=signal), candles)
    assert updated.status == "open"
    candles.append(_candle(target, "12", "11", "16"))
    closed = advance(_state(asset_type="crypto", signal_date=signal), candles)
    assert closed.exit_reason == "horizon"
    assert closed.exit_price == Decimal("16")
    assert closed.exit_date == target


def test_a_missing_crypto_horizon_candle_stays_open() -> None:
    signal = date(2026, 1, 1)
    candles = [_candle(signal + timedelta(days=offset), "12", "11", "13") for offset in range(1, 30)]
    updated = advance(_state(asset_type="crypto", signal_date=signal), candles)
    assert updated.status == "open"


def test_sync_does_not_duplicate_and_ignores_the_decision() -> None:
    repo = MemoryRepository()
    asset = repo.add_asset(symbol="AHGAZ.IS", name="AHGAZ", asset_type=AssetType.stock)
    repo.upsert_prices(asset.id, _forward(2))
    signal_id = repo.create_signal(
        asset_id=asset.id,
        signal_date=date(2026, 1, 1),
        price=Decimal("99"),
        total_score=Decimal("1"),
        triggered_rules=[],
        indicators_snapshot={},
        suggested_amount_try=Decimal("100"),
        suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("10"),
    )
    repo.open_pending_decision(signal_id)
    repo.expire_decision(signal_id)
    first = sync_shadow(repo, date(2026, 1, 3))
    second = sync_shadow(repo, date(2026, 1, 3))
    assert len(repo.paper) == 1
    assert [row.status for row in first] == ["open"]
    assert [row.status for row in second] == ["open"]
    assert first[0].entry_price == Decimal("12")
    assert repo.signals[0].price == Decimal("99")


def test_first_seen_close_and_volume_stay_on_update() -> None:
    repo = MemoryRepository()
    asset = repo.add_asset(symbol="AKBNK.IS", name="AKBNK", asset_type=AssetType.stock)
    day = date(2026, 12, 7)
    repo.upsert_prices(asset.id, [_candle(day, "10", "9", "11", "12")])
    repo.upsert_prices(asset.id, [_candle(day, "10", "8", "14", "15")])
    assert repo.first_seen[(asset.id, day)] == (Decimal("11"), Decimal("100"))
    assert repo.get_prices(asset.id)[0].close == Decimal("14")


def _ahgaz_candles() -> list[Candle]:
    """AHGAZ benzeri: 03.12 sinyal günü kapanışı 46,24; 04.12 açılışı farklı."""
    return [
        _candle(date(2026, 12, 2), "45.90", "45.50", "46.00", "46.30"),
        _candle(date(2026, 12, 3), "46.00", "45.80", "46.24", "46.50"),
        _candle(date(2026, 12, 4), "46.80", "46.40", "47.10", "47.30"),
        _candle(date(2026, 12, 7), "47.20", "46.90", "47.50", "47.80"),
    ]


def test_entry_is_the_next_candles_open_not_the_signal_days_close() -> None:
    state = _state(signal_date=date(2026, 12, 3), stop_price=Decimal("44"))
    updated = advance(state, _ahgaz_candles())
    assert updated.entry_date == date(2026, 12, 4)
    assert updated.entry_price == Decimal("46.80")
    assert updated.entry_price != Decimal("46.24")
    reordered = advance(state, list(reversed(_ahgaz_candles())))
    assert reordered.entry_price == Decimal("46.80")


def test_sync_stores_the_next_open_as_the_shadow_entry() -> None:
    repo = MemoryRepository()
    asset = repo.add_asset(symbol="AHGAZ.IS", name="AHGAZ", asset_type=AssetType.stock)
    repo.upsert_prices(asset.id, _ahgaz_candles()[:2])
    repo.create_signal(
        asset_id=asset.id,
        signal_date=date(2026, 12, 3),
        price=Decimal("46.24"),
        total_score=Decimal("1"),
        triggered_rules=[],
        indicators_snapshot={},
        suggested_amount_try=Decimal("3236.80"),
        suggested_quantity=Decimal("70"),
        suggested_stop_price=Decimal("44"),
    )
    waiting = sync_shadow(repo, date(2026, 12, 3))
    assert waiting[0].status == "waiting_entry"
    assert waiting[0].entry_price is None
    repo.upsert_prices(asset.id, _ahgaz_candles()[2:])
    opened = sync_shadow(repo, date(2026, 12, 7))
    assert opened[0].status == "open"
    assert opened[0].entry_date == date(2026, 12, 4)
    assert opened[0].entry_price == Decimal("46.80")
