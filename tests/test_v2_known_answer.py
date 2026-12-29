"""v2 bilinen cevap testleri (docs/BACKTEST_V2.md §15). Yalnız sentetik veri.

Piyasa gün gün üretilir: D kararı yalnız D'ye kadarki mumlarla verilir (rules.decide_day),
sonra D'den sonraki mum üretilir. K1'in seçtiği hisselere sonraki 20 seans boyunca günlük
kayma eklenir (+%1 ya da −%1); saf rastgelede kayma yok. Motor tüm veri üretildikten sonra
koşar (kararlar gelecek mumlardan bağımsız; test_v2_engine.py).

Ölçülen: K1 sinyallerinin rastgele farkı (ana hesap). t = ortalama / (sd / √n).
Eşikler (§15): saf rastgele |t| < 3; +%1 kaymada t > 3; −%1 kaymada t < −3. Ekilmiş düşüş
rejiminde (XU100 her gün −%1) K2 sinyal vermez. Boy ve tohum koşudan önce sabitlendi.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

import pytest
from src.backtest.engine import quiet_logs
from src.backtest.v2 import engine, rules
from src.validation.calendar import is_session_day
from tests.backtest_synth import Market, make_assets

DRIFT_SESSIONS = 20
SCENARIOS = {"rastgele": 0.0, "avantaj": 0.01, "zarar": -0.01}
SEED = 101
START, END = date(2024, 3, 1), date(2024, 8, 30)
STOCKS = 14
DRAWS = 50


def build(seed: int, drift: float, *, index_drift: float = 0.0):
    assets = make_assets(stocks=STOCKS)
    market = Market(assets, seed=seed)
    market.history(date(2023, 1, 2), START - timedelta(days=1))
    active: dict[str, int] = {}
    day = START
    with quiet_logs():
        while day <= END + timedelta(days=45):
            if day <= END and rules.is_decision_day(day):
                decision = rules.decide_day(assets, market.data.series, day)
                for pick in decision.selections["K1"].signals:
                    active[pick.symbol] = DRIFT_SESSIONS
            following = day + timedelta(days=1)
            drifts = {symbol: drift for symbol in active}
            if index_drift:
                drifts["XU100.IS"] = index_drift
            market.grow(following, drifts)
            if is_session_day(following):
                active = {s: left - 1 for s, left in active.items() if left > 1}
            day = following
    units = tuple(engine.Unit(f"{c}_b", c, "hukum", START, END) for c in rules.CANDIDATES)
    return engine.Engine(assets, market.data.series, market.data.rates, units=units, draws=DRAWS).run()


def summary(values: list[float]) -> tuple[int, float, float]:
    n = len(values)
    mean = sum(values) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in values) / (n - 1)) if n > 1 else float("inf")
    return n, mean, mean / (sd / math.sqrt(n)) if sd > 0 else float("inf")


def diffs(result, unit: str = "K1_b") -> list[float]:
    return [float(row.metric("ana").random_diff) for row in result.units[unit].signals
            if row.metric("ana").random_diff is not None]


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_known_answer(name: str) -> None:
    result = build(SEED, SCENARIOS[name])
    n, mean, t = summary(diffs(result))
    assert n >= 50, f"{name}: yalnız {n} ölçülmüş sinyal"
    if name == "rastgele":
        assert abs(t) < 3, f"{name}: ortalama {mean:.3f}, t {t:.2f}"
    elif name == "avantaj":
        assert t > 3, f"{name}: ortalama {mean:.3f}, t {t:.2f}"
    else:
        assert t < -3, f"{name}: ortalama {mean:.3f}, t {t:.2f}"


def test_seeded_down_regime_gives_no_k2_signal() -> None:
    result = build(SEED, 0.0, index_drift=-0.01)
    k1, k2 = result.units["K1_b"], result.units["K2_b"]
    assert len(k1.signals) >= 50
    assert k2.signals == [] and k2.randoms == []
    assert k2.counts["rejim_kapali_hafta"] == k2.counts["karar_gunu"] > 0
