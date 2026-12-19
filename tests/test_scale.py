"""Öneri ölçeği (src/evaluation/scale.py): Yahoo'nun geriye dönük ölçeklemesi
gölgeyi, sonuçları ve stopu oynatmamalı."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from src.data.types import Candle
from src.db.models import AssetType
from src.evaluation.measure import measure_horizon
from src.evaluation.scale import (
    ONE_SCALE,
    anchor_for,
    anchor_from,
    detect_change,
    factor_text,
    scale_of,
    to_signal_scale,
)
from src.portfolio.shadow import signal_candles, sync_shadow
from tests.memory_repository import MemoryRepository

FEE = Decimal("0.002")
SIGNAL_DAY = date(2026, 12, 15)
START = SIGNAL_DAY - timedelta(days=12)


def _c(day: date, o: str, h: str, lo: str, c: str) -> Candle:
    return Candle(
        date=day,
        open=Decimal(o),
        high=Decimal(h),
        low=Decimal(lo),
        close=Decimal(c),
        volume=Decimal("100"),
    )


def _history() -> list[Candle]:
    """12 gün 100 civarı, sinyal günü 100, sonra 95'e iniş (stop 92 değmez)."""
    before = [_c(START + timedelta(days=i), "100", "101", "99", str(100 + i % 3)) for i in range(12)]
    after = [
        _c(SIGNAL_DAY, "100", "101", "99", "100"),
        _c(SIGNAL_DAY + timedelta(days=1), "100", "101", "98", "99"),
        _c(SIGNAL_DAY + timedelta(days=2), "99", "99", "94", "95"),
        _c(SIGNAL_DAY + timedelta(days=3), "95", "97", "94.50", "96"),
        _c(SIGNAL_DAY + timedelta(days=4), "96", "98", "95", "97"),
        _c(SIGNAL_DAY + timedelta(days=5), "97", "99", "96", "98"),
        _c(SIGNAL_DAY + timedelta(days=6), "98", "99", "96", "97"),
    ]
    return before + after


def _scaled(candles: list[Candle], factor: str, *, before: date | None = None) -> list[Candle]:
    """Yahoo gibi: hak düşümünden (before) önceki günleri oranla çarpar."""
    f = Decimal(factor)
    return [
        c
        if before is not None and c.date >= before
        else Candle(
            date=c.date,
            open=c.open * f,
            high=c.high * f,
            low=c.low * f,
            close=c.close * f,
            volume=c.volume,
        )
        for c in candles
    ]


def _measure(candles: list[Candle]):
    return measure_horizon(
        asset_type="stock",
        signal_date=SIGNAL_DAY,
        stop=Decimal("92"),
        quantity=Decimal("10"),
        candles=candles,
        horizon=5,
        benchmark=[],
        fee=FEE,
        rates=[],
        withholding=Decimal("0.175"),
    )


def _repo_with_signal(candles: list[Candle], price: str = "100") -> tuple[MemoryRepository, int]:
    repo = MemoryRepository()
    asset = repo.add_asset(symbol="SCAL.IS", name="SCAL", asset_type=AssetType.stock)
    repo.add_asset(
        symbol="XU100.IS", name="BIST 100", asset_type=AssetType.stock,
        is_active=False, is_benchmark=True,
    )
    repo.upsert_prices(asset.id, candles)
    repo.create_signal(
        asset_id=asset.id,
        signal_date=SIGNAL_DAY,
        price=Decimal(price),
        total_score=Decimal("6"),
        triggered_rules=[],
        indicators_snapshot={},
        suggested_amount_try=Decimal("1000"),
        suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("92"),
    )
    return repo, asset.id


def test_anchor_uses_settled_days_well_before_the_signal() -> None:
    anchor = anchor_from(_history(), SIGNAL_DAY, "stock")
    # 12 önceki günün son 4'ü kesinleşmemiş sayılır; ondan önceki son 3 gün.
    assert [item["date"] for item in anchor] == [
        (START + timedelta(days=i)).isoformat() for i in (5, 6, 7)
    ]
    crypto = anchor_from(_history(), SIGNAL_DAY, "crypto")
    assert [item["date"] for item in crypto] == [
        (SIGNAL_DAY - timedelta(days=d)).isoformat() for d in (7, 6, 5)
    ]
    assert anchor_from(_history()[:3], SIGNAL_DAY, "stock") == []


def test_backfill_corrects_the_anchor_only_above_one_percent_drift() -> None:
    candles = _history()
    plain = anchor_from(candles, SIGNAL_DAY, "stock")
    assert anchor_for(candles, SIGNAL_DAY, "stock", Decimal("100.80")) == plain
    drifted = anchor_for(_scaled(candles, "0.97"), SIGNAL_DAY, "stock", Decimal("100"))
    assert [Decimal(item["close"]) for item in drifted] == [Decimal(item["close"]) for item in plain]


def test_pure_rescale_leaves_entry_exit_and_result_unchanged() -> None:
    candles = _history()
    anchor = anchor_from(candles, SIGNAL_DAY, "stock")
    before = _measure(candles)
    rescaled = _scaled(candles, "0.97")
    scale = scale_of(anchor, rescaled)
    assert scale.factor == Decimal("0.97") and scale.consistent
    after = _measure(to_signal_scale(rescaled, scale.factor))
    assert before is not None and after is not None
    assert (after.entry_price, after.exit_price, after.exit_reason) == (
        before.entry_price,
        before.exit_price,
        before.exit_reason,
    )
    assert after.net_return_pct == before.net_return_pct
    assert after.net_pnl_try == before.net_pnl_try


def test_split_keeps_the_try_result() -> None:
    candles = _history()
    anchor = anchor_from(candles, SIGNAL_DAY, "stock")
    split = _scaled(candles, "0.5")
    scale = scale_of(anchor, split)
    assert scale.factor == Decimal("0.5")
    assert _measure(to_signal_scale(split, scale.factor)).net_pnl_try == _measure(candles).net_pnl_try


def test_rescaled_history_does_not_produce_a_fake_stop() -> None:
    candles = _history()
    repo, asset_id = _repo_with_signal(candles)
    sync_shadow(repo, SIGNAL_DAY + timedelta(days=3))
    assert repo.paper[0].state.status == "open"
    assert repo.signals[0].scale_anchor
    # Yahoo tüm geçmişi ×0,97 ölçekler: ham low 94 × 0,97 = 91,18 < stop 92.
    repo.upsert_prices(asset_id, _scaled(candles, "0.97"))
    sync_shadow(repo, SIGNAL_DAY + timedelta(days=3))
    row = repo.paper[0]
    assert row.state.status == "open"
    assert row.state.entry_price == Decimal("100")
    mark = repo.marks[row.position_id]
    assert mark.scale_factor == Decimal("0.97")
    assert mark.mark_price == Decimal("96")


def test_noise_below_the_tolerance_is_ignored() -> None:
    candles = _history()
    anchor = anchor_from(candles, SIGNAL_DAY, "stock")
    assert scale_of(anchor, _scaled(candles, "0.996")).factor == Decimal("1")
    assert scale_of(None, candles) == ONE_SCALE


def test_inconsistent_anchor_uses_the_median_and_records_a_revision() -> None:
    candles = _history()
    anchor = anchor_from(candles, SIGNAL_DAY, "stock")
    changed = {
        date.fromisoformat(anchor[0]["date"]): "0.95",
        date.fromisoformat(anchor[1]["date"]): "0.97",
        date.fromisoformat(anchor[2]["date"]): "0.99",
    }
    revised = [
        _scaled([c], changed[c.date])[0] if c.date in changed else c for c in candles
    ]
    scale = scale_of(anchor, revised)
    assert scale.factor == Decimal("0.97")
    assert not scale.consistent
    repo, asset_id = _repo_with_signal(candles)
    sync_shadow(repo, SIGNAL_DAY + timedelta(days=3))
    repo.upsert_prices(asset_id, revised)
    sync_shadow(repo, SIGNAL_DAY + timedelta(days=3))
    assert [issue["issue_type"] for issue in repo.issues] == ["price_revision"]


def test_detect_change_classifies_rescale_revision_and_noise() -> None:
    stored = _history()
    assert detect_change(stored, _scaled(stored, "0.97")).issue_type == "price_rescale"
    ex_date = SIGNAL_DAY - timedelta(days=2)
    partial = detect_change(stored, _scaled(stored, "0.97", before=ex_date))
    assert partial is not None and partial.issue_type == "price_rescale"
    assert partial.factor == Decimal("0.97")
    assert detect_change(stored, _scaled(stored, "0.997")) is None
    assert detect_change([], stored) is None
    # Yalnız son 5 (kesinleşmemiş) mum değiştiyse karşılaştırılmaz.
    recent = stored[:-5] + _scaled(stored[-5:], "0.9")
    assert detect_change(stored, recent) is None
    # Ortadaki bir blok değiştiyse (önek değil) tutarsız düzeltme.
    middle = stored[:2] + _scaled(stored[2:9], "0.97") + stored[9:]
    assert detect_change(stored, middle).issue_type == "price_revision"
    assert factor_text(Decimal("0.97")) == "×0,970"


def test_known_limit_ex_date_between_anchor_and_signal() -> None:
    """BİLİNEN SINIR (scale.py docstring): hak düşümü çapa ile sinyal günü arasında,
    Yahoo düzeltmeyi sinyalden SONRA uygular. Çapa ölçeklenir ama signals.price
    zaten hak düşümü sonrası fiyattır; sahte ölçek oluşur. Otomatik çözülmez:
    ölçek kaydedilir ve price_rescale kaydı görünür kalır (Detay notu bunu okur)."""
    ex_date = SIGNAL_DAY - timedelta(days=2)
    raw = _history()
    repo, asset_id = _repo_with_signal(raw)
    signal = repo.signals[0]
    _first, first_scale = signal_candles(repo, signal, raw, SIGNAL_DAY + timedelta(days=1))
    assert first_scale.factor == Decimal("1")
    adjusted = _scaled(raw, "0.97", before=ex_date)
    change = detect_change(repo.get_prices(asset_id), adjusted)
    assert change is not None and change.issue_type == "price_rescale"
    repo.upsert_prices(asset_id, adjusted)
    walked, scale = signal_candles(repo, signal, repo.get_prices(asset_id), SIGNAL_DAY + timedelta(days=3))
    assert scale.factor == Decimal("0.97")
    entry = next(c for c in walked if c.date == SIGNAL_DAY + timedelta(days=1))
    # Gerçek ertesi açılış 100; sahte ölçek onu ~103,09'a şişirir.
    assert entry.open == Decimal("103.09278351")
