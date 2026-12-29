"""Tek ölçüm tanımı: giriş ertesi açılış, stop/gap, komisyon, kıyas, mevduat, resmi sonuç."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from src.config import MEASURE_VERSION
from src.data.evds import daily_factor
from src.data.types import Candle
from src.db.models import AssetType
from src.evaluation.measure import (
    benchmark_return_pct,
    deposit_return_pct,
    fee_rate_for,
    mark_position,
    measure_horizon,
    needs_recalc,
    net_pnl_try,
    net_return_pct,
)
from src.portfolio.shadow import PaperState, advance, sync_random, sync_shadow
from tests.memory_repository import MemoryRepository

FEE = Decimal("0.002")
SIGNAL_DAY = date(2026, 12, 3)


def _c(day: date, open_: str, high: str, low: str, close: str) -> Candle:
    return Candle(
        date=day,
        open=Decimal(open_),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=Decimal("100"),
    )


def _flat(start: date, count: int, *, price: str = "100", step: int = 1) -> list[Candle]:
    return [
        _c(start + timedelta(days=offset * step), price, price, price, price)
        for offset in range(count)
    ]


def _measure(candles: list[Candle], horizon: int, **overrides: object):
    args: dict[str, object] = dict(
        asset_type="stock",
        signal_date=SIGNAL_DAY,
        stop=Decimal("90"),
        quantity=Decimal("10"),
        candles=candles,
        horizon=horizon,
        benchmark=[],
        fee=FEE,
        rates=[],
        withholding=Decimal("0.175"),
    )
    args.update(overrides)
    return measure_horizon(**args)


def _alark() -> list[Candle]:
    """ALARK benzeri: sinyal günü kapanışı 103,80, ertesi açılış 103,40."""
    days = [SIGNAL_DAY + timedelta(days=offset) for offset in range(6)]
    return [
        _c(days[0], "103.00", "104.00", "102.50", "103.80"),
        _c(days[1], "103.40", "104.00", "103.00", "103.50"),
        _c(days[2], "103.50", "104.20", "103.10", "103.90"),
        _c(days[3], "103.90", "104.10", "102.90", "103.00"),
        _c(days[4], "103.00", "103.60", "102.40", "102.80"),
        _c(days[5], "102.80", "103.10", "102.30", "102.6038"),
    ]


def test_entry_is_the_next_open_and_commission_is_taken_twice() -> None:
    result = _measure(_alark(), 5, stop=Decimal("95"))
    assert result is not None
    assert result.entry_date == SIGNAL_DAY + timedelta(days=1)
    assert result.entry_price == Decimal("103.40")
    assert result.exit_reason == "horizon"
    assert result.exit_price == Decimal("102.6038")
    assert result.gross_return_pct == Decimal("-0.7700")
    expected = (
        Decimal("102.6038") * Decimal("0.998") / (Decimal("103.40") * Decimal("1.002")) - 1
    ) * 100
    assert result.net_return_pct == expected.quantize(Decimal("0.0001"))
    assert Decimal("-1.18") < result.net_return_pct < Decimal("-1.16")
    assert result.net_pnl_try == (
        Decimal("10")
        * (Decimal("102.6038") * Decimal("0.998") - Decimal("103.40") * Decimal("1.002"))
    ).quantize(Decimal("0.01"))
    assert result.is_final is False
    assert result.fee_rate == FEE


def test_net_formula_is_symmetric_one_way_fee() -> None:
    assert net_return_pct(Decimal("100"), Decimal("100"), Decimal("0")) == Decimal("0")
    flat = net_return_pct(Decimal("100"), Decimal("100"), Decimal("0.01"))
    assert flat == (Decimal("0.99") / Decimal("1.01") - 1) * 100
    assert net_pnl_try(Decimal("2"), Decimal("100"), Decimal("110"), Decimal("0.01")) == Decimal(
        "2"
    ) * (Decimal("108.9") - Decimal("101"))


def test_gap_open_below_the_stop_exits_at_the_open_and_closes_every_horizon() -> None:
    candles = [_c(SIGNAL_DAY, "100", "100", "100", "100")]
    candles += [_c(SIGNAL_DAY + timedelta(days=1), "100", "101", "99", "100")]
    candles += [_c(SIGNAL_DAY + timedelta(days=2), "85", "86", "84", "85")]
    rows = [_measure(candles, horizon) for horizon in (5, 10, 20)]
    assert all(row is not None for row in rows)
    assert {row.exit_reason for row in rows} == {"gap"}
    assert {row.exit_price for row in rows} == {Decimal("85")}
    assert [row.is_final for row in rows] == [False, False, True]


def test_low_touching_the_stop_exits_at_the_stop() -> None:
    candles = [_c(SIGNAL_DAY, "100", "100", "100", "100")]
    candles += [_c(SIGNAL_DAY + timedelta(days=1), "100", "102", "90", "95")]
    result = _measure(candles, 20)
    assert result is not None
    assert result.exit_reason == "stop"
    assert result.exit_price == Decimal("90")
    assert result.is_final is True
    assert result.max_drawdown_pct == Decimal("-10.0000")


def test_horizon_not_reached_without_a_stop_is_not_measured() -> None:
    candles = _flat(SIGNAL_DAY, 5)
    assert _measure(candles, 5) is None
    assert _measure(_flat(SIGNAL_DAY, 6), 5) is not None


def test_success_needs_positive_net_and_beating_the_benchmark() -> None:
    candles = [_c(SIGNAL_DAY, "100", "100", "100", "100")]
    candles += [_c(SIGNAL_DAY + timedelta(days=1), "100", "100.3", "99.9", "100.3")]
    bench = [_c(SIGNAL_DAY + timedelta(days=1), "1000", "1000", "1000", "1000")]
    result = _measure(candles, 1, benchmark=bench)
    assert result is not None
    assert result.gross_return_pct > 0
    assert result.net_return_pct < 0
    assert result.is_success is False


def test_missing_or_higher_benchmark_is_not_success() -> None:
    candles = [_c(SIGNAL_DAY, "100", "100", "100", "100")]
    candles += [_c(SIGNAL_DAY + timedelta(days=1), "100", "120", "100", "120")]
    assert _measure(candles, 1).is_success is False
    beaten = [_c(SIGNAL_DAY + timedelta(days=1), "100", "105", "100", "105")]
    assert _measure(candles, 1, benchmark=beaten).is_success is True
    racing = [_c(SIGNAL_DAY + timedelta(days=1), "100", "130", "100", "130")]
    assert _measure(candles, 1, benchmark=racing).is_success is False


def test_benchmark_starts_at_the_entry_day_open_and_ends_at_the_exit_close() -> None:
    entry = SIGNAL_DAY + timedelta(days=1)
    bench = [
        _c(SIGNAL_DAY, "190", "200", "190", "200"),
        _c(entry, "210", "215", "205", "212"),
        _c(entry + timedelta(days=1), "212", "231", "212", "231"),
    ]
    assert benchmark_return_pct(bench, entry, entry + timedelta(days=1)) == Decimal("10")
    without_entry_day = [bench[0], bench[2]]
    assert benchmark_return_pct(without_entry_day, entry, entry + timedelta(days=1)) == Decimal(
        "15.5"
    )
    assert benchmark_return_pct([], entry, entry) is None


def test_benchmark_is_measured_to_the_stop_day_not_the_horizon() -> None:
    entry = SIGNAL_DAY + timedelta(days=1)
    candles = [_c(SIGNAL_DAY, "100", "100", "100", "100")]
    candles += [_c(entry, "100", "100", "100", "100")]
    candles += [_c(entry + timedelta(days=1), "95", "96", "89", "90")]
    bench = [
        _c(entry, "100", "100", "100", "100"),
        _c(entry + timedelta(days=1), "102", "102", "102", "102"),
        _c(entry + timedelta(days=9), "150", "150", "150", "150"),
    ]
    result = _measure(candles, 20, benchmark=bench)
    assert result.exit_date == entry + timedelta(days=1)
    assert result.benchmark_return_pct == Decimal("2.0000")


def test_crypto_uses_calendar_days_and_produces_an_explicit_thirty_day_final_row() -> None:
    candles = _flat(SIGNAL_DAY, 32)
    kwargs = dict(asset_type="crypto")
    week = _measure(candles, 7, **kwargs)
    final = _measure(candles, 30, **kwargs)
    assert week.exit_date == SIGNAL_DAY + timedelta(days=7)
    assert week.is_final is False
    assert final.exit_date == SIGNAL_DAY + timedelta(days=30)
    assert final.is_final is True
    assert final.exit_reason == "horizon"


def test_crypto_without_the_target_candle_waits_and_ignores_later_stops() -> None:
    target = SIGNAL_DAY + timedelta(days=7)
    later = target + timedelta(days=2)
    candles = [candle for candle in _flat(SIGNAL_DAY, 12) if candle.date not in {target, later}]
    candles.append(_c(later, "80", "80", "80", "80"))
    candles.sort(key=lambda candle: candle.date)
    assert _measure(candles, 7, asset_type="crypto") is None


def test_deposit_compounds_the_net_daily_rate_over_calendar_days() -> None:
    rates = [(date(2026, 11, 27), Decimal("40")), (date(2026, 12, 6), Decimal("38"))]
    start, end = date(2026, 12, 4), date(2026, 12, 8)
    got = deposit_return_pct(rates, Decimal("0.175"), start, end)
    first = 1 + daily_factor(Decimal("40"), Decimal("0.175"))
    second = 1 + daily_factor(Decimal("38"), Decimal("0.175"))
    assert got == (first * first * second * second - 1) * 100
    assert deposit_return_pct([], Decimal("0.175"), start, end) is None
    assert deposit_return_pct(rates, Decimal("0.175"), start, start) == Decimal("0")
    late = [(date(2026, 12, 6), Decimal("38"))]
    assert deposit_return_pct(late, Decimal("0.175"), start, end) is None


def test_deposit_is_stored_but_does_not_decide_success() -> None:
    candles = [_c(SIGNAL_DAY, "100", "100", "100", "100")]
    candles += [
        _c(SIGNAL_DAY + timedelta(days=offset), "100", "101", "100", "101") for offset in (1, 2)
    ]
    # 21 günlük yaş sınırı içinde bir oran (eskiden 01.01 oranı ~11 ay taşınıyordu).
    rates = [(SIGNAL_DAY - timedelta(days=7), Decimal("4000"))]
    bench = [_c(SIGNAL_DAY + timedelta(days=1), "100", "100", "100", "100")]
    result = _measure(candles, 2, rates=rates, benchmark=bench)
    assert result.deposit_return_pct is not None
    assert result.deposit_return_pct > result.net_return_pct
    assert result.is_success is True
    missing = _measure(candles, 2, benchmark=bench)
    assert missing.deposit_return_pct is None


def _walks() -> list[list[Candle]]:
    base = [_c(SIGNAL_DAY, "100", "100", "100", "100")]
    rising = base + [
        _c(
            SIGNAL_DAY + timedelta(days=offset),
            str(100 + offset),
            str(101 + offset),
            str(99 + offset),
            str(100 + offset),
        )
        for offset in range(1, 25)
    ]
    stopped = base + [
        _c(SIGNAL_DAY + timedelta(days=offset), "100", "101", "99" if offset != 7 else "89", "100")
        for offset in range(1, 25)
    ]
    gapped = base + [
        _c(
            SIGNAL_DAY + timedelta(days=offset),
            "100" if offset != 12 else "80",
            "101",
            "99" if offset != 12 else "79",
            "100",
        )
        for offset in range(1, 25)
    ]
    short = base + [
        _c(SIGNAL_DAY + timedelta(days=offset), "100", "101", "99", "100") for offset in range(1, 6)
    ]
    return [rising, stopped, gapped, short]


@pytest.mark.parametrize("asset_type", ["stock", "commodity", "crypto"])
def test_final_row_matches_the_shadow_walk_exactly(asset_type: str) -> None:
    horizon = 30 if asset_type == "crypto" else 20
    for candles in _walks() + [_flat(SIGNAL_DAY, 40)]:
        state = PaperState(
            signal_id=1,
            asset_id=1,
            asset_type=asset_type,
            symbol="X",
            quantity=Decimal("10"),
            stop_price=Decimal("90"),
            signal_date=SIGNAL_DAY,
            status="waiting_entry",
        )
        shadow = advance(state, candles)
        result = _measure(candles, horizon, asset_type=asset_type)
        if shadow.status != "closed":
            assert result is None
            continue
        assert result is not None and result.is_final
        assert result.entry_date == shadow.entry_date
        assert result.entry_price == shadow.entry_price
        assert result.exit_date == shadow.exit_date
        assert result.exit_price == shadow.exit_price
        assert result.exit_reason == shadow.exit_reason


def test_fee_rate_comes_from_settings_with_defaults() -> None:
    repo = MemoryRepository()
    assert fee_rate_for(repo, "stock") == Decimal("0.002000")
    assert fee_rate_for(repo, "crypto") == Decimal("0.002000")
    assert fee_rate_for(repo, "commodity") == Decimal("0.010000")
    repo.set_setting("fee_rate_stock", "0.0015")
    assert fee_rate_for(repo, "stock") == Decimal("0.001500")


def test_recalc_is_needed_when_fee_or_version_changes() -> None:
    assert needs_recalc(None, None, FEE) is True
    assert needs_recalc(Decimal("0.002"), MEASURE_VERSION, FEE) is False
    assert needs_recalc(Decimal("0.0020000"), MEASURE_VERSION, FEE) is False
    assert needs_recalc(Decimal("0.003"), MEASURE_VERSION, FEE) is True
    assert needs_recalc(Decimal("0.002"), MEASURE_VERSION - 1, FEE) is True


def test_open_mark_uses_the_last_close_up_to_today() -> None:
    entry = SIGNAL_DAY + timedelta(days=1)
    candles = [
        _c(entry, "100", "104", "98", "102"),
        _c(entry + timedelta(days=1), "102", "106", "101", "105"),
        _c(entry + timedelta(days=2), "105", "120", "70", "110"),
    ]
    mark = mark_position(
        status="open",
        entry_date=entry,
        entry_price=Decimal("100"),
        exit_date=None,
        exit_price=None,
        quantity=Decimal("10"),
        candles=candles,
        benchmark=[],
        fee=FEE,
        today=entry + timedelta(days=1),
    )
    assert mark.mark_date == entry + timedelta(days=1)
    assert mark.mark_price == Decimal("105")
    assert mark.max_high == Decimal("106")
    assert mark.min_low == Decimal("98")
    assert mark.net_return_pct == net_return_pct(Decimal("100"), Decimal("105"), FEE).quantize(
        Decimal("0.0001")
    )
    assert mark.benchmark_return_pct is None


def test_closed_mark_is_the_exit() -> None:
    entry = SIGNAL_DAY + timedelta(days=1)
    candles = _flat(entry, 5)
    mark = mark_position(
        status="closed",
        entry_date=entry,
        entry_price=Decimal("100"),
        exit_date=entry + timedelta(days=2),
        exit_price=Decimal("90"),
        quantity=Decimal("10"),
        candles=candles,
        benchmark=[],
        fee=FEE,
        today=entry + timedelta(days=4),
    )
    assert mark.mark_date == entry + timedelta(days=2)
    assert mark.mark_price == Decimal("90")


def _signal(repo: MemoryRepository, asset_id: int) -> int:
    return repo.create_signal(
        asset_id=asset_id,
        signal_date=SIGNAL_DAY,
        price=Decimal("103.80"),
        total_score=Decimal("6"),
        triggered_rules=[],
        indicators_snapshot={},
        suggested_amount_try=Decimal("1034"),
        suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("95"),
    )


def test_sync_rewalks_closed_rows_and_keeps_the_same_mark() -> None:
    repo = MemoryRepository()
    asset = repo.add_asset(symbol="ALARK.IS", name="ALARK", asset_type=AssetType.stock)
    bench = repo.add_asset(
        symbol="XU100.IS",
        name="BIST 100",
        asset_type=AssetType.stock,
        is_active=False,
        is_benchmark=True,
    )
    candles = _alark() + [_c(SIGNAL_DAY + timedelta(days=6), "96", "96", "94", "94")]
    repo.upsert_prices(asset.id, candles)
    repo.upsert_prices(bench.id, _flat(SIGNAL_DAY, 8, price="1000"))
    _signal(repo, asset.id)
    rows = sync_shadow(repo, SIGNAL_DAY + timedelta(days=6))
    assert rows[0].status == "closed" and rows[0].exit_reason == "stop"
    mark = repo.marks[repo.paper[0].position_id]
    assert mark.mark_price == Decimal("95")
    assert mark.fee_rate == Decimal("0.002000")
    assert mark.benchmark_return_pct == Decimal("0.0000")
    sync_shadow(repo, SIGNAL_DAY + timedelta(days=7))
    # Kapanmışlar her koşuda yeniden yürünür (öneri ölçeği); veri değişmediyse mark aynı.
    assert repo.marks[repo.paper[0].position_id] == mark
    repo.set_setting("fee_rate_stock", "0.003")
    sync_shadow(repo, SIGNAL_DAY + timedelta(days=7))
    assert repo.marks[repo.paper[0].position_id].fee_rate == Decimal("0.003000")


def test_random_book_gets_the_same_commission() -> None:
    repo = MemoryRepository()
    asset = repo.add_asset(symbol="ALARK.IS", name="ALARK", asset_type=AssetType.stock)
    repo.upsert_prices(asset.id, _alark())
    repo.save_paper(
        PaperState(
            book="random",
            signal_id=None,
            asset_id=asset.id,
            asset_type="stock",
            symbol="ALARK.IS",
            quantity=Decimal("10"),
            stop_price=Decimal("90"),
            signal_date=SIGNAL_DAY,
            status="waiting_entry",
        )
    )
    sync_random(repo, SIGNAL_DAY + timedelta(days=5))
    mark = repo.marks[repo.paper[0].position_id]
    assert mark.fee_rate == Decimal("0.002000")
    assert mark.net_return_pct == net_return_pct(
        Decimal("103.40"), Decimal("102.6038"), FEE
    ).quantize(Decimal("0.0001"))


def test_deposit_rate_may_be_at_most_21_days_old() -> None:
    from src.evaluation.measure import DEPOSIT_RATE_MAX_AGE_DAYS, deposit_return_pct

    assert DEPOSIT_RATE_MAX_AGE_DAYS == 21
    start, end = date(2026, 12, 1), date(2026, 12, 11)
    withholding = Decimal("0.15")
    # Dönemin son günü (10.12) için oran 19.11'den: 21 gün → hesaplanır.
    ok = deposit_return_pct([(date(2026, 11, 19), Decimal("40"))], withholding, start, end)
    assert ok is not None and ok > 0
    # 18.11: 22 gün → NULL (eski oranla dolu görünmez).
    assert deposit_return_pct([(date(2026, 11, 18), Decimal("40"))], withholding, start, end) is None
    # Güncel oran gelince hesaplanır.
    fresh = [(date(2026, 11, 18), Decimal("40")), (date(2026, 12, 4), Decimal("40"))]
    assert deposit_return_pct(fresh, withholding, start, end) is not None


def test_unadjusted_split_while_holding_gives_a_false_gap_exit() -> None:
    """BİLİNEN SINIR (bölünme dilimi, düzeltilmedi): tutma sırasında Yahoo'nun düzeltmediği
    bölünme (-%61,9) yürüyüşte "gap" çıkışı yazar; sonuç ~-%62 sahte zarardır. Ölçüm tanımı
    bu dilimde değişmez; yalnız açık pozisyon uyarısı gider (runner.break_warnings)."""
    from src.evaluation.measure import horizon_bound, walk

    candles = [_c(SIGNAL_DAY, "100", "101", "99", "100")]
    for offset in range(1, 21):
        level = "100" if offset < 6 else "38.10"
        candles.append(_c(SIGNAL_DAY + timedelta(days=offset), level, level, level, level))
    path = walk(candles, SIGNAL_DAY, Decimal("90"), horizon_bound("stock", SIGNAL_DAY, candles, 20))
    assert path.exit_reason == "gap"
    assert path.exit_date == SIGNAL_DAY + timedelta(days=6)
    assert net_return_pct(path.entry.open, path.exit_price, FEE) < Decimal("-61")
