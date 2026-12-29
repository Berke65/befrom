"""v2 kuralları (docs/BACKTEST_V2.md §3.1-3.3, §4, §15). Yalnız sentetik veri.

Havuz, 12-1 göreli güç, endeks rejimi ve K1/K2/K3 seçimi saf fonksiyonlardır; ölçüm,
hüküm ve workflow sonraki dilimlerde (D2-D4).
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal

import pytest
from src.backtest.positions import Series
from src.backtest.v2 import rules
from src.data.types import Candle
from src.db.models import Asset, AssetType
from src.validation.calendar import is_session_day

D = date(2024, 6, 3)  # pazartesi, seans günü
_Q = Decimal("0.0001")


def _q(value: float | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(_Q)


def sessions_until(day: date, count: int) -> list[date]:
    days: list[date] = []
    current = day
    while len(days) < count:
        if is_session_day(current):
            days.append(current)
        current -= timedelta(days=1)
    return sorted(days)


def sessions_after(day: date, count: int) -> list[date]:
    days: list[date] = []
    current = day + timedelta(days=1)
    while len(days) < count:
        if is_session_day(current):
            days.append(current)
        current += timedelta(days=1)
    return days


def candle(day: date, close: Decimal) -> Candle:
    return Candle(date=day, open=close, high=_q(close * Decimal("1.005")), low=_q(close * Decimal("0.995")),
                  close=close, volume=Decimal("1000"), source="yahoo")


def series_of(days: list[date], closes: list[Decimal]) -> Series:
    return Series.of([candle(day, close) for day, close in zip(days, closes, strict=True)])


def growth(days: list[date], daily: float, start: float = 100.0) -> list[Decimal]:
    return [_q(start * (1 + daily) ** index) for index in range(len(days))]


def stock(index: int, symbol: str | None = None) -> Asset:
    return Asset(id=index + 1, symbol=symbol or f"S{index:02d}.IS", name=f"S{index}", asset_type=AssetType.stock)


def flat_index(days: list[date], value: str = "100") -> Series:
    return series_of(days, [Decimal(value)] * len(days))


def market(rates: list[float], bars: int = 300, day: date = D) -> tuple[list[Asset], dict[str, Series]]:
    """Hisse i günlük rates[i] büyür; XU100 düz (rejim yükseliş: L = O)."""
    days = sessions_until(day, bars)
    assets = [stock(i) for i in range(len(rates))]
    series = {asset.symbol: series_of(days, growth(days, rate)) for asset, rate in zip(assets, rates, strict=True)}
    series[rules.INDEX_SYMBOL] = flat_index(sessions_until(day, bars))
    return assets, series


def walk(days: list[date], rng: random.Random, start: float = 100.0, sigma: float = 0.01) -> list[Decimal]:
    closes, value = [], start
    for _ in days:
        value *= 1 + rng.gauss(0.0005, sigma)
        closes.append(_q(value))
    return closes


# --- karar günü ---------------------------------------------------------------------------


def test_decision_day_is_first_session_of_iso_week():
    assert rules.is_decision_day(date(2024, 6, 3))
    assert not rules.is_decision_day(date(2024, 6, 4))
    # 01.05.2023 pazartesi tatil: haftanın ilk seansı salı.
    assert not rules.is_decision_day(date(2023, 5, 1))
    assert rules.is_decision_day(date(2023, 5, 2))
    assert not rules.is_decision_day(date(2024, 6, 8))  # cumartesi


def test_decision_days_use_whole_iso_week_not_period_start():
    # Dönem çarşamba başlasa da o haftanın pazartesisi seans olduğu için çarşamba karar günü değil.
    days = rules.decision_days(date(2024, 6, 5), date(2024, 6, 30))
    assert days[0] == date(2024, 6, 10)


def test_decision_day_counts_match_preregistration():
    hukum = rules.decision_days(date(2021, 1, 1), date(2026, 11, 20))
    assert (len(hukum), hukum[0], hukum[-1]) == (307, date(2021, 1, 4), date(2026, 11, 16))
    k3 = rules.decision_days(date(2021, 1, 1), rules.K3_LAST_DAY)
    assert (len(k3), k3[-1]) == (299, date(2026, 9, 21))
    tekrar = rules.decision_days(date(2012, 1, 1), date(2020, 12, 31))
    assert (len(tekrar), tekrar[0], tekrar[-1]) == (470, date(2012, 1, 2), date(2020, 12, 28))


def test_preregistered_constants():
    assert rules.RS_SKIP_BARS == 21
    assert rules.RS_LOOKBACK_BARS == 252
    assert rules.MIN_BARS == 253
    assert rules.TOP_N == 5
    assert rules.REGIME_BARS == 200
    assert rules.BUDGET == Decimal("13000")
    assert rules.HORIZONS == {"K1": 20, "K2": 20, "K3": 60}
    assert rules.K3_LAST_DAY == date(2026, 9, 24)
    assert rules.CANDIDATES == ("K1", "K2", "K3")


# --- göreli güç ---------------------------------------------------------------------------


def _rs_candles(count: int = 300) -> list[Candle]:
    days = sessions_until(D, count)
    closes = [Decimal("100")] * count
    t = count - 1
    closes[t - 252] = Decimal("80")
    closes[t - 21] = Decimal("120")
    return [candle(day, close) for day, close in zip(days, closes, strict=True)]


def test_relative_strength_known_value():
    assert rules.relative_strength(_rs_candles()) == Decimal("0.5")


def test_relative_strength_needs_253_bars():
    assert rules.relative_strength(_rs_candles()[-253:]) == Decimal("0.5")
    assert rules.relative_strength(_rs_candles()[-252:]) is None


def test_relative_strength_skips_last_month():
    candles = _rs_candles()
    changed = candles[:-20] + [candle(c.date, c.close * 3) for c in candles[-20:]]
    assert rules.relative_strength(changed) == rules.relative_strength(candles)


def test_relative_strength_scale_invariant():
    days = sessions_until(D, 300)
    closes = walk(days, random.Random(7))
    base = [candle(day, close) for day, close in zip(days, closes, strict=True)]
    scaled = [candle(day, close * Decimal("0.37")) for day, close in zip(days, closes, strict=True)]
    assert rules.relative_strength(base) == rules.relative_strength(scaled)


# --- havuz --------------------------------------------------------------------------------


def test_pool_requires_253_bars_in_window():
    assets, series = market([0.001, 0.001], bars=300)
    series[assets[1].symbol] = Series.of(series[assets[1].symbol].candles[-252:])
    decision = rules.decide_day(assets, series, D)
    assert [entry.symbol for entry in decision.pool] == [assets[0].symbol]
    assert decision.excluded[assets[1].symbol] == "kisa"


def test_pool_requires_candle_on_decision_day():
    assets, series = market([0.001, 0.001], bars=300)
    series[assets[1].symbol] = Series.of(series[assets[1].symbol].candles[:-1])
    decision = rules.decide_day(assets, series, D)
    assert [entry.symbol for entry in decision.pool] == [assets[0].symbol]
    assert assets[1].symbol in decision.excluded


def test_window_drops_bar_exactly_two_years_back():
    days = sessions_until(D, 600)
    window = rules.stock_window(series_of(days, [Decimal("100")] * len(days)), D)
    assert window[0].date > date(2022, 6, 3)
    assert window[-1].date == D


def _with_break(position_from_end: int, bars: int = 300) -> tuple[list[Asset], dict[str, Series]]:
    """t − k mumunda (k = position_from_end) kapanış yarıya iner: |değişim| %50 > %20."""
    assets, series = market([0.001], bars=bars)
    candles = series[assets[0].symbol].candles
    cut = len(candles) - 1 - position_from_end
    broken = [c if i < cut else candle(c.date, _q(c.close / 2)) for i, c in enumerate(candles)]
    series[assets[0].symbol] = Series.of(broken)
    return assets, series


@pytest.mark.parametrize("k", [0, 1, 13, 20, 21, 22, 150, 230, 231, 251])
def test_break_that_can_touch_rs_window_excludes_asset(k):
    """RS t−252..t−21 kapanışlarını kullanır; t−k kırılma mumu (k ≤ 251) %20/252 engelinde."""
    assets, series = _with_break(k)
    decision = rules.decide_day(assets, series, D)
    assert decision.pool == ()
    assert decision.excluded[assets[0].symbol] == "kalite"


def test_break_before_rs_window_keeps_asset():
    """t−252 mumundaki kırılma (çift t−253, t−252) RS'ye girmez ve engel dışındadır."""
    assets, series = _with_break(252)
    decision = rules.decide_day(assets, series, D)
    assert [entry.symbol for entry in decision.pool] == [assets[0].symbol]
    candles = rules.stock_window(series[assets[0].symbol], D)
    t = len(candles) - 1
    assert decision.pool[0].rs == candles[t - 21].close / candles[t - 252].close - 1


def test_jump_blocks_five_sessions():
    days = sessions_until(D, 300)

    def jumped(sessions_ago: int) -> Series:
        closes = [Decimal("100")] * len(days)
        for i in range(len(days) - sessions_ago, len(days)):
            closes[i] = Decimal("112")  # %12 > %10, < %20
        return series_of(days, closes)

    asset = stock(0)
    near = {asset.symbol: jumped(3), rules.INDEX_SYMBOL: flat_index(days)}
    far = {asset.symbol: jumped(8), rules.INDEX_SYMBOL: flat_index(days)}
    assert rules.decide_day([asset], near, D).pool == ()
    assert [e.symbol for e in rules.decide_day([asset], far, D).pool] == [asset.symbol]


def test_pool_entry_fields_follow_live_values():
    assets, series = market([0.002], bars=300)
    entry = rules.decide_day(assets, series, D).pool[0]
    from src.analysis.indicators import compute_indicators

    last = compute_indicators(rules.stock_window(series[assets[0].symbol], D)).iloc[-1]
    assert entry.price == Decimal(str(last["close"]))
    assert entry.atr == Decimal(str(last["atr"]))
    assert entry.eligible.symbol == assets[0].symbol
    assert entry.eligible.signal_date == D
    assert entry.eligible.asset_type == "stock"
    assert (entry.eligible.price, entry.eligible.atr) == (entry.price, entry.atr)


# --- rejim --------------------------------------------------------------------------------


def _index_market(index_closes: list[Decimal], index_days: list[date]) -> tuple[list[Asset], dict[str, Series]]:
    assets, series = market([0.001, 0.002], bars=300)
    series[rules.INDEX_SYMBOL] = series_of(index_days, index_closes)
    return assets, series


def test_regime_down_blocks_k2_only():
    days = sessions_until(D, 260)[:-1]  # D'den önceki 259 mum
    closes = [Decimal("100")] * (len(days) - 1) + [Decimal("99")]
    assets, series = _index_market(closes, days)
    decision = rules.decide_day(assets, series, D)
    assert decision.regime.down is True
    assert decision.regime.observations == 200
    assert decision.regime.last == Decimal("99")
    assert decision.regime.mean == (Decimal("100") * 199 + Decimal("99")) / 200
    assert decision.selections["K2"].picks == ()
    assert len(decision.selections["K1"].signals) == 2
    assert len(decision.selections["K3"].signals) == 2


def test_regime_equal_is_not_down():
    days = sessions_until(D, 260)[:-1]
    assets, series = _index_market([Decimal("100")] * len(days), days)
    decision = rules.decide_day(assets, series, D)
    assert decision.regime.down is False
    assert decision.selections["K2"].signals == decision.selections["K1"].signals


def test_regime_needs_200_observations():
    days = sessions_until(D, 200)[:-1]  # 199 mum
    assets, series = _index_market([Decimal("100")] * len(days), days)
    decision = rules.decide_day(assets, series, D)
    assert decision.regime.observations == 199
    assert decision.regime.blocks is True
    assert decision.selections["K2"].picks == ()


def test_regime_ignores_decision_day_candle():
    days = sessions_until(D, 260)
    closes = [Decimal("100")] * len(days)
    assets, series = _index_market(closes, days)
    base = rules.decide_day(assets, series, D)
    crashed = closes[:-1] + [Decimal("1")]
    assets, series = _index_market(crashed, days)
    assert rules.decide_day(assets, series, D).regime == base.regime


def test_regime_window_is_two_years():
    days = sessions_until(D, 700)[:-1]
    closes = [Decimal("100")] * len(days)
    regime = rules.regime(series_of(days, closes), D)
    assert regime.observations == 200
    inside = [day for day in days if day > date(2022, 6, 3)]
    assert rules.regime_window(series_of(days, closes), D)[0].date == inside[0]


# --- seçim --------------------------------------------------------------------------------


def test_k1_takes_top_five_by_rs():
    rates = [0.0001, 0.003, 0.002, 0.0005, 0.004, 0.001, 0.0025]
    assets, series = market(rates)
    picks = rules.decide_day(assets, series, D).selections["K1"].picks
    expected = [assets[i].symbol for i in sorted(range(len(rates)), key=lambda i: -rates[i])[:5]]
    assert [pick.symbol for pick in picks] == expected


def test_tie_breaks_by_symbol():
    days = sessions_until(D, 300)
    assets = [stock(0, "BBB.IS"), stock(1, "AAA.IS"), stock(2, "CCC.IS")]
    series = {asset.symbol: series_of(days, growth(days, 0.001)) for asset in assets}
    series[rules.INDEX_SYMBOL] = flat_index(days)
    ranked = rules.decide_day(assets, series, D).selections["K1"].picks
    assert [pick.symbol for pick in ranked] == ["AAA.IS", "BBB.IS", "CCC.IS"]


def test_asset_order_does_not_change_decision():
    rng = random.Random(11)
    days = sessions_until(D, 320)
    assets = [stock(i) for i in range(12)]
    series = {asset.symbol: series_of(days, walk(days, rng, start=20 + 10 * i)) for i, asset in enumerate(assets)}
    series[rules.INDEX_SYMBOL] = series_of(days, walk(days, rng))
    base = rules.decide_day(assets, series, D)
    shuffled = list(reversed(assets))
    reordered = {symbol: series[symbol] for symbol in reversed(list(series))}
    assert rules.decide_day(shuffled, reordered, D) == base


def test_k3_same_picks_with_zero_stop():
    assets, series = market([0.001, 0.002, 0.003])
    decision = rules.decide_day(assets, series, D)
    k1, k3 = decision.selections["K1"], decision.selections["K3"]
    assert [(p.symbol, p.quantity, p.price) for p in k3.picks] == [(p.symbol, p.quantity, p.price) for p in k1.picks]
    assert all(pick.stop == Decimal("0") for pick in k3.picks)
    assert all(pick.stop > 0 for pick in k1.picks)


def test_stop_is_two_atr_rounded_to_eight_places():
    assets, series = market([0.002])
    decision = rules.decide_day(assets, series, D)
    entry, pick = decision.pool[0], decision.selections["K1"].picks[0]
    expected = max(Decimal("0"), entry.price - 2 * entry.atr).quantize(Decimal("0.00000001"), rounding="ROUND_HALF_UP")
    assert pick.stop == expected
    assert pick.price == entry.price.quantize(Decimal("0.00000001"), rounding="ROUND_HALF_UP")


def test_equal_weight_allocation_and_drop_without_replacement():
    rates = [0.001, 0.0015, 0.002, 0.0025, 0.003, 0.0005]
    assets, series = market(rates)
    # En güçlü hisse (S04) 1.560 TL'den pahalı: adedi 0, düşer; 6. sıradaki yerine girmez.
    days = [c.date for c in series[assets[4].symbol].candles]
    series[assets[4].symbol] = series_of(days, growth(days, 0.003, start=1000.0))
    selection = rules.decide_day(assets, series, D).selections["K1"]
    assert len(selection.picks) == 5
    assert all(pick.amount == Decimal("1560.00") for pick in selection.picks)
    dropped = [pick for pick in selection.picks if pick.dropped]
    assert [pick.symbol for pick in dropped] == [assets[4].symbol]
    assert dropped[0].quantity == 0
    assert assets[5].symbol not in [pick.symbol for pick in selection.picks]
    assert len(selection.signals) == 4
    for pick in selection.signals:
        assert pick.quantity == (Decimal("1560.00") / pick.price).to_integral_value(rounding="ROUND_DOWN")


def test_fewer_picks_respect_position_cap():
    assets, series = market([0.001])
    pick = rules.decide_day(assets, series, D).selections["K1"].picks[0]
    assert pick.amount == Decimal("3250.00")  # havuzun %25'i (7.800 TL'nin tamamı değil)


# --- ileriye bakma -------------------------------------------------------------------------


def _future_market(seed: int, future: int) -> tuple[list[Asset], dict[str, Series]]:
    rng = random.Random(seed)
    days = sessions_until(D, 320) + sessions_after(D, future)
    assets = [stock(i) for i in range(10)]
    series = {asset.symbol: series_of(days, walk(days, rng, start=30 + 7 * i)) for i, asset in enumerate(assets)}
    series[rules.INDEX_SYMBOL] = series_of(days, walk(days, rng))
    return assets, series


def test_future_candles_do_not_change_decision():
    assets, series = _future_market(3, future=40)
    base = rules.decide_day(assets, series, D)
    cut = {symbol: Series.of([c for c in s.candles if c.date <= D]) for symbol, s in series.items()}
    assert rules.decide_day(assets, cut, D) == base
    rng = random.Random(99)
    altered = {
        symbol: Series.of([c if c.date <= D else candle(c.date, _q(c.close * Decimal(str(0.5 + rng.random()))))
                           for c in s.candles])
        for symbol, s in series.items()
    }
    assert rules.decide_day(assets, altered, D) == base
    assert base.pool  # boş karşılaştırma değil


def test_earlier_decisions_unchanged_when_later_data_changes():
    assets, series = _future_market(5, future=60)
    days = [day for day in rules.decision_days(D - timedelta(days=28), D)]
    before = [rules.decide_day(assets, series, day) for day in days]
    later = {symbol: Series.of([c if c.date <= D else candle(c.date, _q(c.close * 2)) for c in s.candles])
             for symbol, s in series.items()}
    assert [rules.decide_day(assets, later, day) for day in days] == before
