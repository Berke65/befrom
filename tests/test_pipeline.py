"""Puanlamadan Telegram metnine kadar, ağ ve veritabanı olmadan."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

from src.config import DEFAULT_RULE_WEIGHTS, TIMEZONE, Settings
from src.data.types import Candle
from src.db.models import AssetType
from src.jobs.runner import _evaluate, _scan
from src.validation.calendar import session_date
from src.validation.quality import divergence_issue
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


def _evaluation_repo() -> tuple[MemoryRepository, object]:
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
    repo.feed = {stock.symbol: stock_bars, benchmark.symbol: bench_bars}
    return repo, stock


_EVAL_NOW = datetime(2026, 10, 20, 19, 0, tzinfo=TIMEZONE)


def test_evaluate_measures_a_due_horizon_and_writes_the_summary(monkeypatch) -> None:
    repo, _stock = _evaluation_repo()
    _feed(monkeypatch, repo.feed)

    stats = _evaluate(repo, now=_EVAL_NOW)

    assert stats.created == 1
    row = repo.results[(1, 5)]
    assert row.entry_price == Decimal("102")
    assert row.exit_price == Decimal("110")
    assert row.is_final is False
    assert row.is_success is True
    assert row.fee_rate == Decimal("0.002000")
    assert repo.outcomes == []
    assert "AHGAZ" in stats.message
    assert "5 işlem günü" in stats.message
    assert "Komisyon dahil" in stats.message
    assert not any("Ölçüm tanımı" in item.text for item in stats.outgoing)


def test_archived_outcome_is_restated_once_not_reannounced(monkeypatch) -> None:
    repo, _stock = _evaluation_repo()
    _feed(monkeypatch, repo.feed)
    repo.add_outcome(
        signal_id=1,
        horizon_days=5,
        evaluated_at=_EVAL_NOW,
        price_at_horizon=Decimal("110"),
        return_pct=Decimal("10"),
        max_gain_pct=Decimal("11"),
        max_drawdown_pct=Decimal("-1"),
        benchmark_return_pct=Decimal("0.5"),
        is_success=True,
    )

    first = _evaluate(repo, now=_EVAL_NOW)
    second = _evaluate(repo, now=_EVAL_NOW)

    texts = [item.text for item in first.outgoing]
    restated = [text for text in texts if text.startswith("📐 Ölçüm tanımı güncellendi")]
    assert len(restated) == 1
    assert "AHGAZ | 5 işlem günü: eski %10,00 → yeni %7,41" in restated[0]
    assert not any("Sonuç Özeti" in text for text in texts)
    assert (1, 5) in repo.results
    assert second.outgoing == []
    assert len(repo.outcomes) == 1


def test_fee_change_recalculates_silently_and_leaves_a_run_note(monkeypatch) -> None:
    repo, _stock = _evaluation_repo()
    _feed(monkeypatch, repo.feed)
    _evaluate(repo, now=_EVAL_NOW)
    before = repo.results[(1, 5)].net_return_pct
    repo.set_setting("fee_rate_stock", "0.004")

    stats = _evaluate(repo, now=_EVAL_NOW)

    assert stats.created == 0
    assert stats.recalculated_fee == 1
    assert stats.notes == ["1 sonuç fee_rate değişimiyle yeniden hesaplandı"]
    assert stats.outgoing == []
    assert repo.results[(1, 5)].fee_rate == Decimal("0.004000")
    assert repo.results[(1, 5)].net_return_pct < before


def test_signal_without_a_decision_row_gets_one_and_then_the_expiry_rule(monkeypatch) -> None:
    repo, stock = _evaluation_repo()
    _feed(monkeypatch, repo.feed)
    recent = repo.create_signal(
        asset_id=stock.id,
        signal_date=_EVAL_NOW.date(),
        price=Decimal("100"),
        total_score=Decimal("6"),
        triggered_rules=[],
        indicators_snapshot={},
        suggested_amount_try=Decimal("1000"),
        suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("90"),
    )
    assert repo.decisions == []

    first = _evaluate(repo, now=_EVAL_NOW)
    second = _evaluate(repo, now=_EVAL_NOW)

    status = {decision.signal_id: decision.status for decision in repo.decisions}
    assert status == {1: "expired", recent: "pending"}
    assert len(repo.decisions) == 2
    assert f"2 sinyale eksik karar satırı açıldı: [1, {recent}]" in first.notes
    assert not any("eksik karar" in note for note in second.notes)
    assert not any(item.edit_message_id is not None for item in first.outgoing)


def _freeze_scan(monkeypatch, stamp: str) -> None:
    fixed = datetime.fromisoformat(stamp)

    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

    monkeypatch.setattr("src.jobs.runner.datetime", _Clock)


def test_stale_crypto_is_not_scored(monkeypatch) -> None:
    _freeze_scan(monkeypatch, "2026-12-06T02:45:00+03:00")
    repo = MemoryRepository()
    repo.weights["crypto"] = dict(DEFAULT_RULE_WEIGHTS)
    asset = repo.add_asset(symbol="BNB/TRY", name="BNB", asset_type=AssetType.crypto)
    _feed(monkeypatch, {asset.symbol: _rising(date(2026, 12, 3))})

    stats = _scan(repo, _settings(), "Kripto", ["crypto"])

    assert repo.signals == []
    assert "son veri 2026-12-03, beklenen 2026-12-04, atlandı" in stats.message


def test_divergent_crypto_is_not_scored(monkeypatch) -> None:
    _freeze_scan(monkeypatch, "2026-12-06T02:45:00+03:00")
    repo = MemoryRepository()
    repo.weights["crypto"] = dict(DEFAULT_RULE_WEIGHTS)
    asset = repo.add_asset(symbol="DOT/TRY", name="DOT", asset_type=AssetType.crypto)
    issue = divergence_issue(
        issue_date=date(2026, 12, 4),
        left_source="binance",
        right_source="btcturk",
        left_close=Decimal("26"),
        right_close=Decimal("29.4"),
        gap=Decimal("0.115646"),
    )

    def collect(_targets):
        return {asset.symbol: _rising(date(2026, 12, 4))}, [], {asset.symbol: [issue]}

    monkeypatch.setattr("src.jobs.runner.collect_prices", collect)
    stats = _scan(repo, _settings(), "Kripto", ["crypto"])

    assert repo.signals == []
    assert "binance ve btcturk kapanışı %11,56 ayrıştı, atlandı" in stats.message


def _one(day: date, close: str = "10") -> list[Candle]:
    price = Decimal(close)
    return [Candle(date=day, open=price, high=price, low=price, close=price, volume=Decimal("1"))]


def test_bist_defers_when_most_stocks_are_behind(monkeypatch) -> None:
    _freeze_scan(monkeypatch, "2026-12-04T18:40:00+03:00")
    repo = MemoryRepository()
    names = ["AAA.IS", "BBB.IS", "CCC.IS"]
    assets = [repo.add_asset(symbol=name, name=name, asset_type=AssetType.stock) for name in names]
    _feed(
        monkeypatch,
        {
            assets[0].symbol: _one(date(2026, 12, 3)),
            assets[1].symbol: _one(date(2026, 12, 3)),
            assets[2].symbol: _one(date(2026, 12, 4)),
        },
    )

    stats = _scan(repo, _settings(), "BIST", ["stock"], defer_bist=True)

    assert stats.deferred is True
    assert stats.outgoing == []
    assert repo.signals == []


def test_bist_half_stale_still_runs(monkeypatch) -> None:
    _freeze_scan(monkeypatch, "2026-12-04T18:40:00+03:00")
    repo = MemoryRepository()
    stale = repo.add_asset(symbol="AAA.IS", name="A", asset_type=AssetType.stock)
    fresh = repo.add_asset(symbol="BBB.IS", name="B", asset_type=AssetType.stock)
    _feed(
        monkeypatch,
        {
            stale.symbol: _one(date(2026, 12, 3)),
            fresh.symbol: _one(date(2026, 12, 4)),
        },
    )

    stats = _scan(repo, _settings(), "BIST", ["stock"], defer_bist=True)

    assert stats.deferred is False


# --- Öneri ölçeği (fiyat ölçeği dilimi) ---------------------------------------------


def _bars_from(start: date, count: int, *, factor: str = "1", bump_from: int | None = None) -> list[Candle]:
    """Her gün +2 yükselen seri; factor ile Yahoo ölçeklemesi, bump_from'dan sonra +1 revizyon."""
    f = Decimal(factor)
    bars = []
    for offset in range(count):
        price = Decimal("100") + 2 * offset
        if bump_from is not None and offset >= bump_from:
            price += Decimal("1")
        bars.append(
            Candle(
                date=start + timedelta(days=offset),
                open=price * f,
                high=(price + 1) * f,
                low=(price - 1) * f,
                close=price * f,
                volume=Decimal("1000"),
            )
        )
    return bars


_SCALE_START = date(2026, 10, 1)
_SCALE_SIGNAL = _SCALE_START + timedelta(days=8)
_SCALE_NOW = datetime(2026, 11, 10, 19, 0, tzinfo=TIMEZONE)


def _scale_repo() -> tuple[MemoryRepository, object, object]:
    repo = MemoryRepository()
    stock = repo.add_asset(symbol="AHGAZ.IS", name="Ahlatcı Doğalgaz", asset_type=AssetType.stock)
    bench = repo.add_asset(
        symbol="XU100.IS", name="BIST 100", asset_type=AssetType.stock,
        is_active=False, is_benchmark=True,
    )
    repo.create_signal(
        asset_id=stock.id,
        signal_date=_SCALE_SIGNAL,
        price=Decimal("116"),
        total_score=Decimal("6"),
        triggered_rules=[],
        indicators_snapshot={},
        suggested_amount_try=Decimal("1160"),
        suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("105"),
    )
    return repo, stock, bench


def _scale_feed(monkeypatch, stock, bench, bars: list[Candle]) -> None:
    _feed(monkeypatch, {stock.symbol: bars, bench.symbol: _bars_from(_SCALE_START, 40)})


def test_yahoo_rescale_changes_no_result_and_warns_once_in_the_scan(monkeypatch) -> None:
    from src.jobs.runner import scale_warnings

    repo, stock, bench = _scale_repo()
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))
    _evaluate(repo, now=_SCALE_NOW)
    before = {key: (row.entry_price, row.exit_price, row.net_return_pct) for key, row in repo.results.items()}
    assert (1, 20) in repo.results and repo.results[(1, 20)].is_final

    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40, factor="0.97"))
    stats = _evaluate(repo, now=_SCALE_NOW)

    after = {key: (row.entry_price, row.exit_price, row.net_return_pct) for key, row in repo.results.items()}
    assert after == before
    assert stats.outgoing == []
    assert [issue["issue_type"] for issue in repo.issues] == ["price_rescale"]
    first = scale_warnings(repo, _SCALE_NOW.date(), ["stock"])
    assert first == [{
        "symbol": "AHGAZ",
        "message": "fiyat geçmişi ×0,970 düzeltildi (temettü/bölünme); gölge ve sonuçlar etkilenmedi",
    }]
    assert scale_warnings(repo, _SCALE_NOW.date(), ["stock"]) == []
    assert scale_warnings(repo, _SCALE_NOW.date(), ["crypto"]) == []


def test_revised_final_result_is_announced_once(monkeypatch) -> None:
    repo, stock, bench = _scale_repo()
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))
    _evaluate(repo, now=_SCALE_NOW)
    old_final = repo.results[(1, 20)].net_return_pct
    old_mid = repo.results[(1, 5)].net_return_pct

    # Yahoo sinyalden sonraki günleri (çapa değil) +1 TL revize eder.
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40, bump_from=20))
    first = _evaluate(repo, now=_SCALE_NOW)
    second = _evaluate(repo, now=_SCALE_NOW)

    texts = [item.text for item in first.outgoing]
    corrections = [text for text in texts if text.startswith("🔁 Sonuç düzeltildi")]
    assert len(corrections) == 1
    assert repo.results[(1, 20)].net_return_pct != old_final
    assert repo.results[(1, 5)].net_return_pct == old_mid
    assert "AHGAZ resmi sonuç:" in corrections[0]
    assert any("resmi sonuç düzeltildi" in note for note in first.notes)
    assert second.outgoing == []


def test_measure_version_bump_recalculates_silently(monkeypatch) -> None:
    repo, stock, bench = _scale_repo()
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))
    _evaluate(repo, now=_SCALE_NOW)
    for key, row in list(repo.results.items()):
        repo.results[key] = replace(row, calc_version=row.calc_version - 1)

    stats = _evaluate(repo, now=_SCALE_NOW)

    assert stats.outgoing == []
    assert stats.recalculated_version == len(repo.results)
    assert f"{len(repo.results)} sonuç hesap sürümü değişimiyle yeniden hesaplandı" in stats.notes
