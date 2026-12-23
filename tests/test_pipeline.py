"""Puanlamadan Telegram metnine kadar, ağ ve veritabanı olmadan."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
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
    _add_shadow(repo, 1)
    return repo, stock, bench


def _add_shadow(repo: MemoryRepository, signal_id: int) -> int:
    """Canlıda her sinyalin gölge satırı ilk senkronda açılır; evaluate testleri için."""
    from src.portfolio.shadow import PaperState

    signal = next(item for item in repo.signals if item.id == signal_id)
    asset = next(item for item in repo.assets if item.id == signal.asset_id)
    return repo.save_paper(
        PaperState(
            signal_id=signal_id,
            asset_id=asset.id,
            asset_type=asset.asset_type.value,
            symbol=asset.symbol,
            quantity=Decimal(signal.suggested_quantity),
            stop_price=Decimal(signal.suggested_stop_price),
            signal_date=signal.signal_date,
            status="waiting_entry",
        )
    )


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


# --- Takip bloğu ve "takip bitti" (b dilimi) ----------------------------------------


def _closed_texts(stats) -> list[str]:
    return [item.text for item in stats.outgoing if item.text.startswith("🏁 Takip bitti")]


def test_tracking_closed_is_sent_once_and_says_oneriyle_when_bought(monkeypatch) -> None:
    repo, stock, bench = _scale_repo()
    repo.open_pending_decision(1)
    repo.decisions[0].status = "bought"
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))

    first = _evaluate(repo, now=_SCALE_NOW)
    second = _evaluate(repo, now=_SCALE_NOW)

    closed = _closed_texts(first)
    assert len(closed) == 1
    # 20 işlem günü ufku: mum sayısıyla (test mumları hafta sonunu da içerir).
    assert closed[0].split("\n")[1].startswith("#1 AHGAZ: vade doldu (29.10), 20 işlem gününde %")
    assert "öneriyle +" in closed[0] and "· aldın" in closed[0]
    assert "alsaydın" not in closed[0]
    message = next(item for item in first.outgoing if item.text.startswith("🏁"))
    assert message.closed_position_ids == (1,)
    assert message.closed_stamp is not None
    assert _closed_texts(second) == []
    assert not any("geriye doldurma" in note for note in first.notes)


def test_tracking_closed_says_alsaydin_when_not_bought(monkeypatch) -> None:
    repo, stock, bench = _scale_repo()
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))
    closed = _closed_texts(_evaluate(repo, now=_SCALE_NOW))
    assert "alsaydın +" in closed[0] and "· karar yok" in closed[0]


def test_first_run_backfills_old_finals_silently_but_sends_new_ones(monkeypatch) -> None:
    earlier, stock, bench = _scale_repo()
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))
    _evaluate(earlier, now=_SCALE_NOW)

    repo, stock, bench = _scale_repo()
    repo.results = dict(earlier.results)  # #1'in resmi sonucu deploy'dan önce vardı
    second = repo.create_signal(
        asset_id=stock.id,
        signal_date=_SCALE_SIGNAL + timedelta(days=1),
        price=Decimal("118"),
        total_score=Decimal("6"),
        triggered_rules=[],
        indicators_snapshot={},
        suggested_amount_try=Decimal("1180"),
        suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("105"),
    )
    _add_shadow(repo, second)
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))

    stats = _evaluate(repo, now=_SCALE_NOW)

    assert "takip bitti geriye doldurma: 1 resmi sonuç sessizce işaretlendi [1]" in stats.notes
    closed = _closed_texts(stats)
    assert len(closed) == 1
    assert f"#{second} AHGAZ" in closed[0]
    assert "#1 AHGAZ" not in closed[0]
    assert _closed_texts(_evaluate(repo, now=_SCALE_NOW)) == []


def test_released_claim_is_sent_again(monkeypatch) -> None:
    from src.jobs.runner import unsent_claims

    repo, stock, bench = _scale_repo()
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))
    first = _evaluate(repo, now=_SCALE_NOW)
    message = next(item for item in first.outgoing if item.text.startswith("🏁"))

    # Telegram bu mesajı gönderemedi: yalnız gitmeyenin iddiası geri alınır.
    others = [item for item in first.outgoing if item is not message]
    claims = unsent_claims(first.outgoing, sent=others)
    assert claims == [(message.closed_stamp, [1])]
    assert unsent_claims(first.outgoing, sent=list(first.outgoing)) == []
    assert repo.release_closed_notices([1], datetime(2000, 1, 1, tzinfo=TIMEZONE)) == 0
    for stamp, ids in claims:
        assert repo.release_closed_notices(ids, stamp) == 1

    again = _closed_texts(_evaluate(repo, now=_SCALE_NOW))
    assert len(again) == 1 and "#1 AHGAZ" in again[0]


def test_final_without_shadow_row_is_made_visible_not_invented(monkeypatch) -> None:
    repo, stock, bench = _scale_repo()
    repo.paper = []  # gölge satırı yok
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))

    stats = _evaluate(repo, now=_SCALE_NOW)

    assert _closed_texts(stats) == []
    assert {
        "symbol": "AHGAZ.IS",
        "stage": "takip_bitti",
        "message": "#1 resmi sonuç var, gölge satırı yok; takip bitti gönderilemiyor",
    } in stats.errors
    assert "1 resmi sonucun gölge satırı yok, takip bitti gönderilemedi: [1]" in stats.notes
    assert repo.paper == []


def _tracking_repo():
    repo, stock, bench = _scale_repo()
    repo.open_pending_decision(1)
    return repo, stock, bench


def test_tracking_block_reads_marks_at_call_time_after_the_shadow_sync() -> None:
    from src.jobs.runner import ScanStats, attach_tracking
    from src.notify.telegram import Outgoing
    from src.portfolio.shadow import sync_shadow

    repo, stock, _bench = _tracking_repo()
    bars = _bars_from(_SCALE_START, 40)
    repo.upsert_prices(stock.id, bars[:14])
    sync_shadow(repo, bars[13].date)
    stats = ScanStats(outgoing=[Outgoing(text="📊 Günlük Tarama (BIST)")])
    assert attach_tracking(repo, stats, ["stock", "commodity"]) is None
    text = stats.outgoing[0].text
    assert text.startswith("📊 Günlük Tarama (BIST)\n\n🔎 Takip")
    assert "#1 AHGAZ · 09.10 · karar yok" in text
    assert "(14.10 kapanışı)" in text

    # Sonraki koşu: yeni mum, senkron, blok yeni mark'ı gösterir.
    repo.upsert_prices(stock.id, bars[:16])
    sync_shadow(repo, bars[15].date)
    later = ScanStats(outgoing=[Outgoing(text="özet")])
    attach_tracking(repo, later, ["stock"])
    assert "(16.10 kapanışı)" in later.outgoing[0].text
    assert "Öneri 116,00 TL · Giriş 118,00 TL (10.10 açılışı) · Stop 105,00 TL" in later.outgoing[0].text


def test_tracking_block_skips_new_signals_other_classes_and_survives_errors() -> None:
    from src.jobs.runner import TRACKING_FAILED_TEXT, ScanStats, attach_tracking
    from src.notify.telegram import Outgoing

    repo, _stock, _bench = _tracking_repo()
    fresh = ScanStats(outgoing=[Outgoing(text="özet")], created_signal_ids=[1])
    attach_tracking(repo, fresh, ["stock"])
    assert fresh.outgoing[0].text == "özet"

    crypto = ScanStats(outgoing=[Outgoing(text="özet")])
    attach_tracking(repo, crypto, ["crypto"])
    assert crypto.outgoing[0].text == "özet"

    assert attach_tracking(repo, ScanStats(), ["stock"]) is None  # ertelenen BIST: mesaj yok

    repo.fail_tracking = True
    broken = ScanStats(outgoing=[Outgoing(text="özet")])
    error = attach_tracking(repo, broken, ["stock"])
    assert error == {"symbol": "-", "stage": "takip", "message": "v_signal_tracking okunamadı"}
    assert broken.outgoing[0].text == f"özet\n{TRACKING_FAILED_TEXT}"


def test_tracking_block_real_line_uses_v_positions_not_the_shadow_mark() -> None:
    from src.jobs.runner import ScanStats, attach_tracking
    from src.notify.telegram import Outgoing
    from src.notify.tracking import REAL_LABEL, RealPosition
    from src.portfolio.shadow import sync_shadow

    repo, stock, _bench = _tracking_repo()
    repo.decisions[0].status = "bought"
    bars = _bars_from(_SCALE_START, 40)
    repo.upsert_prices(stock.id, bars[:14])
    sync_shadow(repo, bars[13].date)
    repo.real[stock.id] = RealPosition(
        asset_id=stock.id, quantity=Decimal("5"), avg_cost=Decimal("117"),
        last_close=Decimal("99.99"), last_close_date=bars[13].date,
        unrealized_pnl=Decimal("-85.05"), unrealized_pnl_pct=Decimal("-14.54"),
    )
    stats = ScanStats(outgoing=[Outgoing(text="özet")])
    attach_tracking(repo, stats, ["stock"])
    text = stats.outgoing[0].text
    assert f"{REAL_LABEL}: 5 lot, maliyet 117,00 TL → 99,99 TL (14.10): -85,05 TL (-%14,54)" in text
    assert "öneriyle" in text and "alsaydın" not in text


# --- Haftalık karne (e dilimi) -------------------------------------------------------


class _RunRepo(MemoryRepository):
    """run() için slot ve çalışma kaydı yüzeyi."""

    def __init__(self) -> None:
        super().__init__()
        self.claimed: set[str] = set()
        self.slot_status: dict[str, str] = {}
        self.finished: list[dict] = []

    def alembic_revision(self) -> str | None:
        from src.db.schema_guard import code_revision

        return code_revision()

    def claim_slot(self, slot: str) -> bool:
        # repository.claim_slot gibi: yalnız yeni, dispatched, waiting ya da failed alınır.
        if slot in self.claimed and self.slot_status.get(slot) not in {"dispatched", "waiting", "failed"}:
            return False
        self.claimed.add(slot)
        self.slot_status[slot] = "running"
        return True

    def set_slot_status(self, slot: str, status: str) -> None:
        self.slot_status[slot] = status

    def start_run(self, run_type: str):
        from types import SimpleNamespace

        return SimpleNamespace(id=1, run_type=run_type)

    def finish_run(self, run, **kwargs) -> None:
        self.finished.append({"run_type": run.run_type, **kwargs})


class _FakeSession:
    def get(self, _model, run_id):
        # _note_late_error çalışma kaydını yeniden okur (karne testleri "report" koşturur).
        from types import SimpleNamespace

        return SimpleNamespace(id=run_id, run_type="report")

    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def close(self) -> None: ...


def _report_run(monkeypatch, repo: _RunRepo) -> tuple[list, list]:
    import src.jobs.runner as runner

    sent: list = []
    pings: list = []

    def forbidden(*_args, **_kwargs):
        raise AssertionError("karne koşusu tarama/ölçüm/senkron çağırmamalı")

    monkeypatch.setattr(runner, "get_session_factory", lambda: _FakeSession)
    monkeypatch.setattr(runner, "Repository", lambda _session: repo)
    monkeypatch.setattr(runner, "get_settings", _settings)
    monkeypatch.setattr(runner, "setup_logging", lambda: None)
    for name in ("seed_assets", "seed_rule_weights", "seed_settings"):
        monkeypatch.setattr(runner, name, lambda _repo: None)
    for name in ("_scan", "_evaluate", "sync_shadow", "sync_random", "refresh_deposit", "collect_prices"):
        monkeypatch.setattr(runner, name, forbidden)

    def send(_token, _chat, items, *, sent=None):
        for item in items:
            sent_items.append(item)
            if sent is not None:
                sent.append(item)
        return [], []

    sent_items = sent
    if not hasattr(repo, "send"):
        repo.send = send
    monkeypatch.setattr(runner, "send_outgoing", lambda *args, **kwargs: repo.send(*args, **kwargs))
    monkeypatch.setattr(runner, "ping_mode", lambda mode, event, _urls: pings.append((mode, event)))
    return sent, pings


def test_report_run_only_reads_sends_once_per_slot_and_pings_report(monkeypatch) -> None:
    from src.jobs.runner import run

    repo = _RunRepo()
    stock = repo.add_asset(symbol="AHGAZ.IS", name="Ahlatcı", asset_type=AssetType.stock)
    repo.create_signal(
        asset_id=stock.id,
        signal_date=date(2026, 12, 22),
        price=Decimal("40"),
        total_score=Decimal("6"),
        triggered_rules=[],
        indicators_snapshot={},
        suggested_amount_try=Decimal("400"),
        suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("36"),
    )
    sent, pings = _report_run(monkeypatch, repo)

    first = run("report", slot="report 2026-12-27 20:00")
    second = run("report", slot="report 2026-12-27 20:00")  # yedek cron aynı slotu getirdi

    assert (first, second) == ("success", "success")
    assert len(sent) == 1
    text = sent[0].text
    assert text.startswith("📒 Haftalık Karne | 21.12–27.12.2026\n")
    assert "Yeni sinyal: 1 · Aldın 0 · Almadın 0 · Süresi doldu 0 · Cevapsız 1" in text
    assert "Resmi sonuç henüz yok" in text
    assert repo.slot_status == {"report 2026-12-27 20:00": "done"}
    assert [item["run_type"] for item in repo.finished] == ["report"]
    assert pings == [("report", "success"), ("report", "success")]


def test_report_run_fails_whole_instead_of_sending_half_a_report(monkeypatch) -> None:
    import pytest
    from src.jobs.runner import run

    repo = _RunRepo()

    def broken(*_args):
        raise RuntimeError("v_signal_tracking okunamadı")

    repo.weekly_report_data = broken
    sent, pings = _report_run(monkeypatch, repo)

    with pytest.raises(RuntimeError):
        run("report", slot="report 2026-12-27 20:00")

    assert sent == []
    assert pings == [("report", "fail")]
    assert repo.slot_status == {"report 2026-12-27 20:00": "failed"}


# --- Stop uyarısı (d dilimi) -------------------------------------------------------


def _stop_base(**overrides):
    from src.notify.stop_alert import AlertCandle, LinkedStop, StopCandidate

    base = StopCandidate(
        asset_id=3, symbol="ALARK.IS", asset_type="stock", quantity=Decimal("15"),
        avg_cost=Decimal("44"), last_close=Decimal("40.05"), last_close_date=date(2026, 12, 21),
        unrealized_pnl=Decimal("-59.25"), unrealized_pnl_pct=Decimal("-8.98"),
        episode_tx_id=100, episode_start=date(2026, 12, 1),
        stops=(LinkedStop(signal_id=12, suggested_stop=Decimal("41.20"), scale_factor=None),),
        candles=(
            AlertCandle(day=date(2026, 12, 18), open=Decimal("40.10"), low=Decimal("39.80")),
            AlertCandle(day=date(2026, 12, 21), open=Decimal("42"), low=Decimal("42")),
        ),
        last_alert=None,
    )
    return replace(base, **overrides)


def _stop_run(repo, types, today):
    from src.jobs.runner import ScanStats, attach_stop_alerts
    from src.notify.telegram import Outgoing

    stats = ScanStats(outgoing=[Outgoing(text="📊 Günlük Tarama (BIST)")])
    note, error = attach_stop_alerts(repo, stats, types, today)
    return stats.outgoing, note, error


def test_stop_alert_follows_the_scan_summary_with_buttons_once_a_day() -> None:
    repo = MemoryRepository()
    repo.stop_positions = [_stop_base()]
    today = date(2026, 12, 21)
    messages, note, error = _stop_run(repo, ["stock", "commodity"], today)
    assert error is None
    assert messages[0].text == "📊 Günlük Tarama (BIST)"
    alert = messages[1]
    assert alert.text.startswith("🛑 Stop uyarısı: ALARK\n18.12'de en düşük 39,80 TL")
    assert "(tarama kaçmış olabilir)" in alert.text
    assert alert.markup["inline_keyboard"][0][1]["callback_data"] == f"h:{alert.stop_alert_ids[0]}"
    assert note == (
        "stop kontrolü (Hisse/Gümüş): 1 gerçek pozisyon, 1 bağlı stop, 0 stopsuz, 1 uyarı, 0 susturulmuş"
    )
    # İkinci koşu aynı gün: yeni uyarı yok.
    again, _note, _error = _stop_run(repo, ["stock", "commodity"], today)
    assert len(again) == 1
    # Kripto taraması hisse pozisyonuna bakmaz.
    crypto, crypto_note, _ = _stop_run(repo, ["crypto"], today)
    assert len(crypto) == 1 and crypto_note.startswith("stop kontrolü (Kripto): 0 gerçek pozisyon")


def test_same_crypto_candle_is_alerted_once_across_the_evening_and_morning_runs() -> None:
    from src.notify.stop_alert import AlertCandle, decide_alert

    repo = MemoryRepository()
    repo.stop_positions = [_stop_base(
        asset_id=8, symbol="BTC/TRY", asset_type="crypto", quantity=Decimal("0.01"),
        candles=(AlertCandle(day=date(2026, 12, 20), open=Decimal("41"), low=Decimal("39")),),
    )]
    evening, _note, _error = _stop_run(repo, ["crypto"], date(2026, 12, 20))
    morning, _note, _error = _stop_run(repo, ["crypto"], date(2026, 12, 21))
    assert len(evening) == 2 and len(morning) == 1
    # Veritabanı da aynı mumu ikinci kez kabul etmez (unique asset_id, candle_date).
    base = repo.stop_candidates(["crypto"], date(2026, 12, 1))[0]
    decision = decide_alert(replace(base, last_alert=None), date(2026, 12, 21))
    assert repo.claim_stop_alert(base, decision, date(2026, 12, 21)) is None


def test_unsent_stop_alert_is_released_and_sent_again() -> None:
    from src.jobs.runner import unsent_stop_alerts

    repo = MemoryRepository()
    repo.stop_positions = [_stop_base()]
    today = date(2026, 12, 21)
    messages, _note, _error = _stop_run(repo, ["stock"], today)
    ids = unsent_stop_alerts(messages, sent=messages[:1])
    assert ids == list(messages[1].stop_alert_ids)
    assert unsent_stop_alerts(messages, sent=list(messages)) == []
    assert repo.release_stop_alerts(ids) == 1
    again, _note, _error = _stop_run(repo, ["stock"], today)
    assert len(again) == 2


def test_stop_read_failure_keeps_the_scan_and_names_the_stage() -> None:
    repo = MemoryRepository()
    repo.stop_positions = [_stop_base()]
    repo.fail_stop = True
    messages, note, error = _stop_run(repo, ["stock", "commodity"], date(2026, 12, 21))
    assert [item.text for item in messages] == ["📊 Günlük Tarama (BIST)"]
    assert error == {"symbol": "-", "stage": "stop_uyari", "message": "stop adayları okunamadı"}
    assert note == "stop kontrolü (Hisse/Gümüş): okunamadı"


def test_manual_buy_without_a_signal_says_no_stop_once_per_episode() -> None:
    repo = MemoryRepository()
    repo.stop_positions = [_stop_base(symbol="ASELS.IS", stops=())]
    first, note, _error = _stop_run(repo, ["stock"], date(2026, 12, 21))
    assert first[1].text.startswith("ℹ️ ASELS için stop yok") and first[1].markup is None
    assert note.endswith("0 bağlı stop, 1 stopsuz, 0 uyarı, 0 susturulmuş")
    second, _note, _error = _stop_run(repo, ["stock"], date(2026, 12, 22))
    assert len(second) == 1
    # Yeni dönem (sat → yeniden al): bir kez daha söylenir.
    repo.stop_positions = [_stop_base(symbol="ASELS.IS", stops=(), episode_tx_id=200)]
    third, _note, _error = _stop_run(repo, ["stock"], date(2026, 12, 23))
    assert len(third) == 2


def test_previous_episode_alert_does_not_count_and_zero_positions_still_note() -> None:
    repo = MemoryRepository()
    repo.stop_alerts = [{
        "id": 1, "asset_id": 3, "episode_tx_id": 50, "kind": "stop", "alert_date": date(2026, 12, 19),
        "candle_date": date(2026, 12, 19), "low": Decimal("30"), "snoozed_on": date(2026, 12, 19),
    }]
    repo.stop_positions = [_stop_base()]
    messages, _note, _error = _stop_run(repo, ["stock"], date(2026, 12, 21))
    assert len(messages) == 2
    empty = MemoryRepository()
    _messages, note, error = _stop_run(empty, ["stock", "commodity"], date(2026, 12, 21))
    assert error is None
    assert note == (
        "stop kontrolü (Hisse/Gümüş): 0 gerçek pozisyon, 0 bağlı stop, 0 stopsuz, 0 uyarı, 0 susturulmuş"
    )


# --- Mevduat geriye doldurma (g3) -----------------------------------------------------


def _weekly_rates(first: date, last: date) -> list[tuple[date, Decimal]]:
    rows, day = [], first
    while day <= last:
        rows.append((day, Decimal("40")))
        day += timedelta(days=7)
    return rows


def _fixed_fields(repo) -> dict:
    return {
        key: (row.net_return_pct, row.benchmark_return_pct, row.is_success, row.exit_reason,
              row.exit_date, row.is_final, row.calc_version)
        for key, row in repo.results.items()
    }


def _messages(stats) -> list[str]:
    return [item.text for item in stats.outgoing]


def test_null_deposit_is_backfilled_once_without_touching_anything_else(monkeypatch) -> None:
    from src.data.evds import SERIES

    repo, stock, bench = _scale_repo()
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))
    _evaluate(repo, now=_SCALE_NOW)
    assert repo.results[(1, 20)].is_final and repo.results[(1, 20)].deposit_return_pct is None
    before = _fixed_fields(repo)
    closed_before = [row.closed_notified_at for row in repo.paper]

    repo.replace_rates(SERIES, _weekly_rates(date(2026, 9, 25), date(2026, 11, 13)))
    filled = _evaluate(repo, now=_SCALE_NOW)
    assert all(row.deposit_return_pct is not None for row in repo.results.values())
    assert f"mevduat geriye doldurma: {len(repo.results)} sonuç" in filled.notes
    assert _fixed_fields(repo) == before
    assert [row.closed_notified_at for row in repo.paper] == closed_before
    assert _messages(filled) == []  # Sonuç Özeti, düzeltme, takip bitti yok

    again = _evaluate(repo, now=_SCALE_NOW)
    assert not any(note.startswith("mevduat geriye doldurma") for note in again.notes)
    assert _messages(again) == []


def test_deposit_stays_null_when_rates_start_after_entry(monkeypatch) -> None:
    from src.data.evds import SERIES

    repo, stock, bench = _scale_repo()
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))
    _evaluate(repo, now=_SCALE_NOW)
    repo.replace_rates(SERIES, _weekly_rates(date(2026, 10, 20), date(2026, 11, 13)))  # giriş 10.10
    stats = _evaluate(repo, now=_SCALE_NOW)
    assert all(row.deposit_return_pct is None for row in repo.results.values())
    assert not any(note.startswith("mevduat geriye doldurma") for note in stats.notes)


def test_rewrite_keeps_deposit_only_for_the_same_period(monkeypatch) -> None:
    from src.data.evds import SERIES

    repo, stock, bench = _scale_repo()
    repo.replace_rates(SERIES, _weekly_rates(date(2026, 9, 25), date(2026, 11, 13)))
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40))
    _evaluate(repo, now=_SCALE_NOW)
    kept = repo.results[(1, 20)].deposit_return_pct
    assert kept is not None

    # EVDS bu koşuda yok; yalnız net getiri değişir (veri düzeltmesi), dönem aynı → korunur.
    repo.rates = []
    _scale_feed(monkeypatch, stock, bench, _bars_from(_SCALE_START, 40, bump_from=20))
    _evaluate(repo, now=_SCALE_NOW)
    assert repo.results[(1, 20)].deposit_return_pct == kept

    # Çıkış tarihi değişir (stop), oran yok → eski dönemin değeri yazılmaz: NULL.
    bars = _bars_from(_SCALE_START, 40, bump_from=20)
    bars[15] = replace(bars[15], low=Decimal("100"))
    _scale_feed(monkeypatch, stock, bench, bars)
    _evaluate(repo, now=_SCALE_NOW)
    stopped = repo.results[(1, 20)]
    assert stopped.exit_reason == "stop" and stopped.deposit_return_pct is None

    # Oran gelince fill_deposit doldurur.
    repo.replace_rates(SERIES, _weekly_rates(date(2026, 9, 25), date(2026, 11, 13)))
    stats = _evaluate(repo, now=_SCALE_NOW)
    assert repo.results[(1, 20)].deposit_return_pct is not None
    assert any(note.startswith("mevduat geriye doldurma") for note in stats.notes)


# --- g4: karne gönderilemezse başarısız, slot gönderim bitene kadar alınmış ---------------


def test_report_send_failure_fails_the_run_marks_the_slot_failed_and_retries(monkeypatch) -> None:
    from src.jobs.runner import run
    from src.notify.telegram import TelegramError

    repo = _RunRepo()

    def broken(_token, _chat, _items, *, sent=None):
        raise TelegramError("sendMessage", "HTTP 502: Bad Gateway")

    repo.send = broken
    sent, pings = _report_run(monkeypatch, repo)
    slot = "report 2026-12-27 20:00"
    assert run("report", slot=slot) == "failed"
    assert pings == [("report", "fail")]
    assert repo.slot_status[slot] == "failed"
    assert repo.finished[-1]["status"] == "failed"

    del repo.send  # Telegram düzeldi; Worker ya da yedek cron aynı slotu yeniden getirir.
    sent2, pings2 = _report_run(monkeypatch, repo)
    assert run("report", slot=slot) == "success"
    assert len(sent2) == 1 and sent2[0].label == "karne"
    assert repo.slot_status[slot] == "done"
    assert pings2[-1] == ("report", "success")


def test_report_not_in_the_sent_list_is_a_failure(monkeypatch) -> None:
    from src.jobs.runner import run

    repo = _RunRepo()

    def silent(_token, _chat, _items, *, sent=None):
        return [], []  # hata yok ama karne gönderilenlerde değil

    repo.send = silent
    _sent, pings = _report_run(monkeypatch, repo)
    assert run("report", slot="report 2026-12-27 20:00") == "failed"
    assert pings == [("report", "fail")]
    assert repo.slot_status["report 2026-12-27 20:00"] == "failed"


def test_report_slot_stays_taken_while_sending(monkeypatch, caplog) -> None:
    import logging

    from src.jobs.runner import run

    repo = _RunRepo()
    slot = "report 2026-12-27 20:00"
    seen: dict = {}

    def sending(_token, _chat, items, *, sent=None):
        # Gönderim sürerken yedek cron aynı slotla gelir: slot hâlâ "running".
        seen["status_during_send"] = repo.slot_status[slot]
        with caplog.at_level(logging.INFO, logger="src.jobs.runner"):
            seen["second"] = run("report", slot=slot)
        for item in items:
            if sent is not None:
                sent.append(item)
        return [], []

    repo.send = sending
    _sent, pings = _report_run(monkeypatch, repo)
    assert run("report", slot=slot) == "success"
    assert seen["status_during_send"] == "running"
    assert seen["second"] == "success"  # bilerek atlandı
    assert f"slot zaten alınmış: {slot}, iş atlandı" in caplog.text
    assert [item["run_type"] for item in repo.finished] == ["report"]  # tek karne
    assert repo.slot_status[slot] == "done"


def _bist_run(monkeypatch, repo: _RunRepo, fetch) -> tuple[list, list]:
    """run('bist') yüzeyi: tarama boş, senkronlar no-op; yalnız kur kontrolü gerçek."""
    import src.jobs.runner as runner
    from src.jobs.runner import ScanStats

    sent: list = []
    pings: list = []
    monkeypatch.setattr(runner, "get_session_factory", lambda: _FakeSession)
    monkeypatch.setattr(runner, "Repository", lambda _session: repo)
    monkeypatch.setattr(runner, "get_settings", _settings)
    monkeypatch.setattr(runner, "setup_logging", lambda: None)
    for name in ("seed_assets", "seed_rule_weights", "seed_settings"):
        monkeypatch.setattr(runner, name, lambda _repo: None)
    monkeypatch.setattr(runner, "_scan", lambda *_a, **_k: ScanStats())
    monkeypatch.setattr(runner, "refresh_deposit", lambda _repo, _today: None)
    monkeypatch.setattr(runner, "sync_shadow", lambda *_a: None)
    monkeypatch.setattr(runner, "sync_random", lambda *_a: None)
    monkeypatch.setattr(runner, "attach_tracking", lambda *_a: None)
    monkeypatch.setattr(runner, "attach_stop_alerts", lambda *_a: ("stop kontrolü: 0", None))
    monkeypatch.setattr(runner, "fetch_tcmb_usdtry", fetch)

    def send(_token, _chat, items, *, sent=None):
        for item in items:
            sent_items.append(item)
            if sent is not None:
                sent.append(item)
        return [], []

    sent_items = sent
    monkeypatch.setattr(runner, "send_outgoing", send)
    monkeypatch.setattr(runner, "ping_mode", lambda mode, event, _urls: pings.append((mode, event)))
    return sent, pings


@pytest.mark.parametrize("reason", ["EVDS erişilemedi: URLError", "seri doğrulanamadı (ad=-, frekans=-)", "süre"])
def test_bist_run_stays_success_when_evds_is_unreachable(monkeypatch, reason) -> None:
    from src.data.fx_tcmb import FxSkip
    from src.jobs.runner import run

    def skip(_today):
        raise FxSkip(reason)

    repo = _RunRepo()
    repo.add_asset(symbol="USDTRY=X", name="Dolar/TL", asset_type=AssetType.commodity, is_benchmark=True)
    sent, pings = _bist_run(monkeypatch, repo, skip)

    status = run("bist", slot="bist 2026-12-28 18:30")

    assert status == "success"
    assert pings == [("bist", "success")]
    finished = repo.finished[-1]
    assert finished["status"] == "success" and finished["errors"] == []
    assert f"USD/TRY kontrol: atlandı ({reason}) · fiyat kaynağı Yahoo" in finished["notes"]
    assert all(item.label != "kur uyarısı" for item in sent)


def test_bist_run_unexpected_fx_bug_is_an_error(monkeypatch) -> None:
    from src.jobs.runner import run

    def broken(_today):
        raise ZeroDivisionError("hata")

    repo = _RunRepo()
    repo.add_asset(symbol="USDTRY=X", name="Dolar/TL", asset_type=AssetType.commodity, is_benchmark=True)
    _sent, pings = _bist_run(monkeypatch, repo, broken)

    status = run("bist", slot="bist 2026-12-28 18:30")

    assert status == "partial"
    assert [item["stage"] for item in repo.finished[-1]["errors"]] == ["kur_kontrol"]
    assert pings == [("bist", "fail")]
