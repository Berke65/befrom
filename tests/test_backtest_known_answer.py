"""F3-d kanıt testi (b): bilinen cevap (yalnız sentetik veri).

Motor gün gün ilerletilir: D kararı yalnız D'ye kadarki mumlarla verilir, sonra D'den
sonraki mum üretilir. Sinyal verilen varlığa sonraki 20 seans boyunca günlük kayma
eklenir (avantaj +%1, zarar −%1); saf rastgelede kayma yok.

Ölçülen: sinyal net getirisi − aynı gün eşleşen rastgele ortalaması (BACKTEST.md §5).
Eşikler koşudan ÖNCE sabitlendi (23.12.2026): saf rastgele |t| < 3; avantaj t > 3;
zarar t < −3; her senaryoda en az 5 ölçülmüş sinyal. t = ortalama / (sd / √n).

CI'da tek tohum (101) koşar; ağır deneme (5 tohum, daha uzun dönem) yalnız
BACKTEST_HEAVY=1 ile yerelde koşar ve sonuçları ROADMAP'e yazılır.
"""

from __future__ import annotations

import math
import os
from datetime import date, timedelta

import pytest
from src.backtest.engine import BacktestConfig, Engine, Unit, quiet_logs
from src.validation.calendar import is_session_day
from tests.backtest_synth import Market, make_assets

DRIFT_SESSIONS = 20
SCENARIOS = {"rastgele": 0.0, "avantaj": 0.01, "zarar": -0.01}
CI_SEEDS = (101,)
HEAVY_SEEDS = (101, 102, 103, 104, 105)
HEAVY = os.environ.get("BACKTEST_HEAVY") == "1"


def scenario(seed: int, drift: float, *, stocks: int, start: date, end: date, draws: int):
    assets = make_assets(stocks=stocks)
    market = Market(assets, seed=seed)
    market.history(date(2023, 1, 2), start - timedelta(days=1))
    engine = Engine(Unit("bilinen", "bist", "hukum", start, end), assets, market.data,
                    BacktestConfig(draws=draws))
    active: dict[str, int] = {}
    day = start
    with quiet_logs():
        while day <= end + timedelta(days=45):
            if day <= end and is_session_day(day):
                for row in engine.decide(day):
                    active[row.symbol] = DRIFT_SESSIONS
            following = day + timedelta(days=1)
            market.grow(following, {symbol: drift for symbol in active})
            if is_session_day(following):
                active = {s: left - 1 for s, left in active.items() if left > 1}
            day = following
        result = engine.measure()
    diffs = [
        float(measured.net_return_pct - random.mean_net_pct)
        for _row, measured, random in result.signals
        if measured.measurable and random is not None and random.mean_net_pct is not None
    ]
    return diffs


def summary(diffs: list[float]) -> tuple[int, float, float]:
    n = len(diffs)
    mean = sum(diffs) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in diffs) / (n - 1)) if n > 1 else float("inf")
    return n, mean, mean / (sd / math.sqrt(n)) if sd > 0 else float("inf")


def _check(name: str, diffs: list[float]) -> None:
    n, mean, t = summary(diffs)
    assert n >= 5, f"{name}: yalnız {n} ölçülmüş sinyal"
    if name == "rastgele":
        assert abs(t) < 3, f"{name}: ortalama {mean:.3f}, t {t:.2f}"
    elif name == "avantaj":
        assert t > 3, f"{name}: ortalama {mean:.3f}, t {t:.2f}"
    else:
        assert t < -3, f"{name}: ortalama {mean:.3f}, t {t:.2f}"


@pytest.mark.parametrize("name", list(SCENARIOS))
@pytest.mark.parametrize("seed", CI_SEEDS)
def test_known_answer(seed: int, name: str) -> None:
    # Boy (23.12): ilk deneme 8 hisse × 3 ayda avantajda yalnız 3 sinyal verdi (yukarı kayan
    # varlık sinyal vermeyi keser); eşik ve tohum değişmeden boy 12 hisse × 4 aya çıkarıldı.
    diffs = scenario(seed, SCENARIOS[name], stocks=12, start=date(2024, 3, 1),
                     end=date(2024, 6, 28), draws=50)
    _check(name, diffs)


@pytest.mark.skipif(not HEAVY, reason="ağır deneme: BACKTEST_HEAVY=1 ile yerelde")
@pytest.mark.parametrize("name", list(SCENARIOS))
@pytest.mark.parametrize("seed", HEAVY_SEEDS)
def test_known_answer_heavy(seed: int, name: str) -> None:
    diffs = scenario(seed, SCENARIOS[name], stocks=12, start=date(2024, 3, 1),
                     end=date(2024, 12, 31), draws=200)
    n, mean, t = summary(diffs)
    print(f"\nAĞIR tohum={seed} senaryo={name} n={n} ortalama={mean:.3f} t={t:.2f}")
    _check(name, diffs)
