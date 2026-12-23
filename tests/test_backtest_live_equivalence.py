"""F3-d kanıt testi (c): motorun günlük kararı canlı taramanınkiyle aynı (sentetik veri).

Canlı taraf: runner._scan, bellek repository'si ve yamalı saatle (tests/test_scan_freeze.py
düzeneği). Her gün veri kaynağı o güne kadarki mumları verir; canlı tarama bunları saklar ve
kendi okur. Motor aynı mumları tek seride görür ve aynı günleri karar verir. Ardışık günler
tekrar kuralını (10 gün) ve kalite engelini de kapsar. Seri 2 yıldan / 500 mumdan kısa:
canlıdaki "saklanan her şey" ile motorun penceresi aynı mumlar olur.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from src.backtest.engine import BacktestConfig, Engine, Unit, decision_days, quiet_logs, scan_moment
from src.config import DEFAULT_RULE_WEIGHTS
from src.portfolio.random_book import pick_random
from tests.backtest_synth import Market, make_assets
from tests.test_scan_freeze import _feed, _freeze, _FreezeRepo, _settings

LIVE_SEED = "esdegerlik-tohumu"


def _world(crypto: bool):
    synthetic = make_assets(crypto=8) if crypto else make_assets(stocks=16, silver=True)
    market = Market(synthetic, seed=21)
    market.history(date(2023, 6, 1), date(2024, 8, 20))
    repo = _FreezeRepo()
    repo.settings["random_seed"] = LIVE_SEED
    for kind in ("stock", "commodity", "crypto"):
        repo.weights[kind] = dict(DEFAULT_RULE_WEIGHTS)
    assets = [repo.add_asset(symbol=a.symbol, name=a.name, asset_type=a.asset_type) for a in synthetic]
    return market, repo, assets


@pytest.mark.parametrize("crypto", [False, True])
def test_engine_days_equal_live_scan_days(monkeypatch, crypto: bool) -> None:
    from src.jobs.runner import _scan

    market, repo, assets = _world(crypto)
    unit = Unit("esdeger", "crypto" if crypto else "bist", "hukum", date(2024, 7, 1),
                date(2024, 7, 24) if crypto else date(2024, 8, 9))
    budget = _settings().budget_try
    engine = Engine(unit, assets, market.data, BacktestConfig(budget=budget))
    types = ["crypto"] if crypto else ["stock", "commodity"]
    by_id = {asset.id: asset.symbol for asset in assets}
    live_days: list[list[tuple]] = []
    engine_days: list[list[tuple]] = []
    with quiet_logs():
        for day in decision_days(unit):
            moment: datetime = scan_moment(unit.scan, day)
            local = moment.date()
            _freeze(monkeypatch, moment.isoformat())
            _feed(monkeypatch, {
                asset.symbol: [c for c in market.data.series[asset.symbol].candles if c.date <= local]
                for asset in assets
            })
            before = len(repo.signals)
            _scan(repo, _settings(), "eşdeğerlik", types)
            live_days.append(sorted(
                (by_id[s.asset_id], s.signal_date, s.price, s.suggested_stop_price,
                 s.suggested_quantity, s.total_score)
                for s in repo.signals[before:]
            ))
            engine_days.append(sorted(
                (row.symbol, row.signal_date, row.price, row.stop, row.quantity, row.score)
                for row in engine.decide(day)
            ))
    assert engine_days == live_days
    assert sum(len(day) for day in live_days) >= 3, "sinyal yok; eşdeğerlik bir şey kanıtlamıyor"
    # Havuz da aynı: canlının rastgele seçimi, motorun havuzuyla aynı tohumda yeniden üretilir.
    live_random = sorted((by_id[row.state.asset_id], row.state.signal_date, row.state.stop_price)
                         for row in repo.paper if row.book == "random")
    ours = sorted(
        (state.symbol, state.signal_date, state.stop_price)
        for (asset_type, day), count in engine.counts.items()
        for state in pick_random(LIVE_SEED, budget, {(asset_type, day): count}, set(),
                                 engine.eligible[(asset_type, day)], [])
    )
    assert ours == live_random
    assert Decimal(len(ours)) > 0


def test_live_window_equals_engine_window_in_this_world() -> None:
    # Ön koşul: seri 2 yıldan ve 500 mumdan kısa (yoksa canlı "saklanan her şey" farklı olurdu).
    market, _repo, _assets = _world(True)
    for series in market.data.series.values():
        assert len(series.candles) < 500
        assert series.dates[0] > date(2024, 8, 9) - timedelta(days=730)
