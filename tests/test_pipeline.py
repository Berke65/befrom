"""Puanlamadan Telegram metnine kadar, ağ ve veritabanı olmadan."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from src.config import DEFAULT_RULE_WEIGHTS, TIMEZONE, Settings
from src.data.types import Candle
from src.db.models import AssetType
from src.jobs.runner import _evaluate, _scan
from src.validation.calendar import session_date
from tests.memory_repository import MemoryRepository


def _settings() -> Settings:
    return Settings(
        database_url="postgresql://yerel/yok",
        telegram_token="token",
        telegram_chat_id="1",
        budget_try=Decimal("50000"),
    )


def _rising(end) -> list[Candle]:
    price = Decimal("100")
    candles: list[Candle] = []
    day = end - timedelta(days=259)
    while day <= end:
        price = (price * Decimal("1.001")).quantize(Decimal("0.0001"))
        volume = Decimal("5000") if day == end else Decimal("1000")
        candles.append(
            Candle(
                date=day,
                open=price,
                high=price + Decimal("0.5"),
                low=price - Decimal("0.5"),
                close=price,
                volume=volume,
            )
        )
        day += timedelta(days=1)
    return candles


def _repo_with_ahgaz() -> tuple[MemoryRepository, object]:
    repo = MemoryRepository()
    weights = dict(DEFAULT_RULE_WEIGHTS)
    weights["trend_up"] = Decimal("5")
    repo.weights["stock"] = weights
    asset = repo.add_asset(symbol="AHGAZ.IS", name="Ahlatcı Doğalgaz", asset_type=AssetType.stock)
    return repo, asset


def _feed(monkeypatch, series: dict[str, list[Candle]]) -> None:
    def collect(_targets):
        return dict(series), [], {}

    monkeypatch.setattr("src.jobs.runner.collect_prices", collect)


def test_threshold_asset_is_scored_budgeted_saved_and_named(monkeypatch) -> None:
    repo, asset = _repo_with_ahgaz()
    end = session_date(datetime.now(TIMEZONE))
    _feed(monkeypatch, {asset.symbol: _rising(end)})

    stats = _scan(repo, _settings(), "BIST", ["stock"])

    assert len(repo.signals) == 1
    stored = repo.signals[0]
    assert stored.price == Decimal(str(stored.indicators_snapshot["close"])).quantize(Decimal("0.00000001"))
    assert stored.suggested_quantity > 0
    assert "AHGAZ" in stats.message
    assert f"#{stored.id} AHGAZ" in stats.message
    assert "fırsat yok" not in stats.message
    assert "kaydedilemedi" not in stats.message
    assert repo.decisions[0].status == "pending"
    assert repo.decisions[0].signal_id == stored.id
    signal_message = next(item for item in stats.outgoing if item.signal_id == stored.id)
    assert signal_message.markup["inline_keyboard"][0][0]["callback_data"] == f"d:{stored.id}:b"


def test_failed_save_is_named_instead_of_no_opportunity(monkeypatch) -> None:
    repo, asset = _repo_with_ahgaz()
    end = session_date(datetime.now(TIMEZONE))
    _feed(monkeypatch, {asset.symbol: _rising(end)})

    def explode(**_kwargs):
        raise RuntimeError("yazılamadı")

    repo.create_signal = explode
    stats = _scan(repo, _settings(), "BIST", ["stock"])

    assert "⚠️ 1 sinyal bulundu ama kaydedilemedi: AHGAZ" in stats.message
    assert "fırsat yok" not in stats.message


def test_evaluate_measures_a_due_horizon_and_writes_the_summary(monkeypatch) -> None:
    repo = MemoryRepository()
    stock = repo.add_asset(symbol="AHGAZ.IS", name="Ahlatcı Doğalgaz", asset_type=AssetType.stock)
    benchmark = repo.add_asset(
        symbol="XU100.IS",
        name="BIST 100",
        asset_type=AssetType.stock,
        is_active=False,
        is_benchmark=True,
    )
    start = datetime(2026, 10, 1).date()
    stock_price = Decimal("100")
    bench_price = Decimal("1000")
    stock_bars: list[Candle] = []
    bench_bars: list[Candle] = []
    for offset in range(8):
        day = start + timedelta(days=offset)
        stock_bars.append(
            Candle(
                date=day,
                open=stock_price,
                high=stock_price + Decimal("1"),
                low=stock_price - Decimal("1"),
                close=stock_price,
                volume=Decimal("1000"),
            )
        )
        bench_bars.append(
            Candle(
                date=day,
                open=bench_price,
                high=bench_price,
                low=bench_price,
                close=bench_price,
                volume=Decimal("1"),
            )
        )
        stock_price += Decimal("2")
        bench_price += Decimal("1")
    repo.create_signal(
        asset_id=stock.id,
        signal_date=start,
        price=Decimal("100"),
        total_score=Decimal("6"),
        triggered_rules=[{"rule": "trend_up", "weight": 2}],
        indicators_snapshot={"close": 100},
        suggested_amount_try=Decimal("1000"),
        suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("90"),
    )
    _feed(monkeypatch, {stock.symbol: stock_bars, benchmark.symbol: bench_bars})

    stats = _evaluate(repo)

    assert stats.created == 1
    assert repo.outcomes[0].horizon_days == 5
    assert repo.outcomes[0].is_success is True
    assert "AHGAZ" in stats.message
    assert "5 işlem günü" in stats.message
