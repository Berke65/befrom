"""v2 motoru düzensiz veride (docs/BACKTEST_V2.md §3.1, §3.2, §3.4, §4 K2, §5). Yalnız sentetik veri.

Motor çökmez ve belgedeki kurala göre davranır. Zaten sınanan durumlar burada yeniden yazılmadı:
- D mumu olmayan hisse havuzda yok: test_v2_rules.py::test_pool_requires_candle_on_decision_day
- 253 mumdan kısa pencere (252): test_v2_rules.py::test_pool_requires_253_bars_in_window,
  test_v2_rules.py::test_relative_strength_needs_253_bars
- Dönem sonunda tamamlanmayan tutma: test_v2_engine.py::test_horizon_needs_full_window_of_sessions,
  test_v2_engine.py::test_stop_before_data_end_is_measurable_even_without_full_horizon,
  test_v2_engine.py::test_preregistered_period_end_days_with_data_cut_on_2026_12_22
- XU100'de 200'den az mum: test_v2_rules.py::test_regime_needs_200_observations

NaN kapanış (pencerede) ve tutma süresinde NaN fiyat motora hiç gelmez: canlı koddan çökertir
(quality._change, evaluation.measure.walk), bu yüzden paket yüklenirken sonlu olmayan fiyat varsa
motor çağrılmadan durulur (kullanıcı kararı, 30.12.2026; ROADMAP D4b):
test_v2_run.py::test_non_finite_price_stops_before_the_engine.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from decimal import Decimal

import pytest
from src.backtest.positions import Series
from src.backtest.v2 import engine, output, rules
from tests.test_v2_engine import FW, HAND, D, _hand_paths, by_symbol, hand_market, hand_units
from tests.v2_market import INDEX, bar, flat_history, forward_path, sessions_until, stock

D2 = date(2024, 6, 10)  # D'den sonraki karar günü
NAN = Decimal("NaN")


def two_weeks(candidate: str = "K1") -> tuple[engine.Unit, ...]:
    return (engine.Unit(f"{candidate}_iki", candidate, "hukum", D, D2),)


def flat_forward(count: int = 70) -> list:
    return forward_path(D, {}, count=count, default=lambda k, d: bar(d, 100))


def market_with(extra: dict[str, list], *, index: list | None = None):
    """Elle kurulan beş hisse (AAA..EEE, düz 100) + ek seriler; XU100 düz ya da verilen."""
    paths = {s: flat_forward() for s in HAND}
    assets = [stock(i, s) for i, s in enumerate(sorted([*paths, *extra]))]
    series = {s: Series.of(flat_history(D) + forward) for s, forward in paths.items()}
    series.update({s: Series.of(candles) for s, candles in extra.items()})
    series[INDEX] = Series.of(index if index is not None else flat_history(D) + flat_forward())
    _assets, _series, rates = hand_market(_hand_paths())
    return assets, series, rates


def run(assets, series, rates, units, draws: int = 5):
    built = engine.Engine(assets, series, rates, units=units, draws=draws)
    return built.decide(), built.run()


def replaced(candles: list, day: date, **fields) -> list:
    return [dataclasses.replace(c, **fields) if c.date == day else c for c in candles]


def without(candles: list, *days: date) -> list:
    return [c for c in candles if c.date not in days]


def rows(result) -> dict[str, list[dict]]:
    return {name: [output.signal_record(r) for r in unit.signals] for name, unit in result.units.items()}


# --- eksik günler --------------------------------------------------------------------------


def test_missing_session_inside_the_window_keeps_the_stock_and_rs_counts_candles():
    """§3.1-3.2, §4 K1: pencere ve RS mum sayar (close[t − n] = D'den n mum önceki), takvim değil;
    aradaki eksik seans havuzdan çıkarmaz."""
    days = sessions_until(D, 300)
    rising = [bar(d, 100 + i) for i, d in enumerate(days)]
    gap = days[-100]  # t − 252 ile t − 21 arasında
    candles = without(rising, gap) + flat_forward()
    decisions, result = run(*market_with({"GAP.IS": candles}), two_weeks())
    entry = next(e for e in decisions[D].pool if e.symbol == "GAP.IS")
    window = [c for c in candles if c.date <= D]
    t = len(window) - 1
    assert entry.rs == window[t - 21].close / window[t - 252].close - 1
    by_session = rising[len(rising) - 1 - 21].close / rising[len(rising) - 1 - 252].close - 1
    assert entry.rs != by_session
    assert "GAP.IS" in {s.symbol for s in decisions[D].selections["K1"].signals}
    assert result.units["K1_iki"].signals


def test_missing_forward_session_exits_on_the_twentieth_candle_not_session():
    """§3.4: ileri mumlar sırayla, en çok ufuk kadar MUM yürünür; §5: ufku dolmayan ölçülemez.
    AAA'nın 5. ileri mumu yok: K1 çıkışı 20. mumda (21. seans); 59 mumla K3 ölçülemez."""
    paths = _hand_paths()
    paths["AAA.IS"] = without(paths["AAA.IS"], FW[4])
    assets, series, rates = hand_market(paths)
    result = engine.Engine(assets, series, rates, units=hand_units(), draws=5).run()
    aaa = by_symbol(result.units["K1_el"])["AAA.IS"]
    assert (aaa.status, aaa.measured.exit_reason, aaa.measured.exit_date) == ("sonuc", "horizon", FW[20])
    assert aaa.measured.exit_price == Decimal("110")
    assert by_symbol(result.units["K3_el"])["AAA.IS"].status == "olculemez"
    assert by_symbol(result.units["K3_el"])["BBB.IS"].status == "sonuc"


# --- geçersiz fiyat ve hacim ---------------------------------------------------------------


@pytest.mark.parametrize(("field", "value"), [("open", NAN), ("high", NAN), ("low", NAN), ("close", Decimal("0")),
                                              ("open", Decimal("-1")), ("low", Decimal("0"))])
def test_invalid_price_in_the_window_excludes_the_stock(field, value):
    """§3.2.1: pencerede herhangi bir mumda açılış, yüksek, düşük ya da kapanış ≤ 0 veya sayı değil."""
    candles = replaced(flat_history(D) + flat_forward(), sessions_until(D, 11)[0], **{field: value})
    decisions, result = run(*market_with({"BAD.IS": candles}), two_weeks())
    for day in (D, D2):
        assert decisions[day].excluded["BAD.IS"] == "kalite"
        assert "BAD.IS" not in {e.symbol for e in decisions[day].pool}
    assert all(r.symbol != "BAD.IS" for r in result.units["K1_iki"].signals)


@pytest.mark.parametrize("where", ["pencere", "D", "ileri", "hepsi"])
def test_nan_volume_changes_nothing(where):
    """Hacim hiçbir kuralda yok (§3.2 şartları tam liste): NaN hacim havuzu, seçimi, ölçümü ve
    rastgeleyi değiştirmez. (Gerçek pakette NaN hacim 0 yazılır: src/data/stocks.py.)"""
    base = run(*market_with({}), two_weeks() + hand_units())
    days = {"pencere": [sessions_until(D, 11)[0]], "D": [D], "ileri": [FW[3]]}
    chosen = [d for key in days for d in days[key]] if where == "hepsi" else days[where]
    assets, series, rates = market_with({})
    for symbol in HAND:
        candles = series[symbol].candles
        for day in chosen:
            candles = replaced(candles, day, volume=NAN)
        series[symbol] = Series.of(candles)
    changed = run(assets, series, rates, two_weeks() + hand_units())
    assert rows(changed[1]) == rows(base[1])
    assert {d: [e.symbol for e in x.pool] for d, x in changed[0].items()} == \
           {d: [e.symbol for e in x.pool] for d, x in base[0].items()}


# --- geç başlayan ve erken biten seri ------------------------------------------------------


def test_late_starting_series_enters_only_with_253_candles_and_never_crashes():
    """§3.2.3: pencerede en az 253 mum. LATE D'de 250, D2'de 255 mumlu; NEW ilk mumunu D'den sonra
    alır (D'de penceresi boş)."""
    late = [bar(d, 100) for d in sessions_until(D, 250)] + flat_forward()
    new = flat_forward()[2:]
    decisions, result = run(*market_with({"LATE.IS": late, "NEW.IS": new}), two_weeks())
    assert decisions[D].excluded["LATE.IS"] == "kisa"
    assert "LATE.IS" in {e.symbol for e in decisions[D2].pool}
    assert len([c for c in late if c.date <= D2]) == 255
    assert decisions[D].excluded["NEW.IS"] == "kalite"  # boş pencere: canlı inspect_candles "bayat"
    assert decisions[D2].excluded["NEW.IS"] in ("kalite", "kisa")
    assert all(r.symbol != "NEW.IS" for r in result.units["K1_iki"].signals)


def test_early_ending_series_leaves_the_pool_and_its_open_position_is_unmeasurable():
    """§3.2.1-2: son mum D değilse havuzda yok (bayat mum); §3.4: ufuk dolmadan mumlar biterse (stop
    ya da gap yoksa) pozisyon ölçülemez. ABC D'de seçilir, D'den sonra 3 mumla biter."""
    abc = flat_history(D) + flat_forward(3)
    decisions, result = run(*market_with({"ABC.IS": abc}), two_weeks())
    assert "ABC.IS" in {p.symbol for p in decisions[D].selections["K1"].signals}
    assert decisions[D2].excluded["ABC.IS"] == "kalite"
    assert "ABC.IS" not in {e.symbol for e in decisions[D2].pool}
    signals = result.units["K1_iki"].signals
    abc_rows = [r for r in signals if r.symbol == "ABC.IS"]
    assert [(r.decision_day, r.status) for r in abc_rows] == [(D, "olculemez")]
    others = [r for r in signals if r.symbol != "ABC.IS"]
    assert others and all(r.status == "sonuc" for r in others)
    assert result.units["K1_iki"].counts["olculemez"] == 1


def test_series_ending_after_a_stop_is_still_measured():
    """§3.4: stop mumları bitmeden gelirse pozisyon ölçülür (ufuk dolmasa da)."""
    abc = flat_history(D) + forward_path(D, {2: lambda d: bar(d, "98.5", open_=99, low="97")}, count=3,
                                         default=lambda k, d: bar(d, 100 if k < 2 else "98.5"))
    _decisions, result = run(*market_with({"ABC.IS": abc}), two_weeks())
    row = next(r for r in result.units["K1_iki"].signals if r.symbol == "ABC.IS")
    assert (row.status, row.measured.exit_reason, row.measured.exit_date) == ("sonuc", "stop", FW[1])


# --- XU100'de eksik gün --------------------------------------------------------------------


def test_missing_index_days_before_d_shrink_the_regime_window_only():
    """§4 K2: XU100 kapanışları yalnız tarihi D'den küçük mumlardan; O = son 200 mumun ortalaması.
    Eksik günler yalnız gözlem sayısını azaltır; L = D'den önceki en yeni mum."""
    full = flat_history(D) + flat_forward()
    gone = sessions_until(D, 40)[:5]
    base, _ = run(*market_with({}, index=full), two_weeks("K2"))
    decisions, result = run(*market_with({}, index=without(full, *gone)), two_weeks("K2"))
    assert decisions[D].regime.available == base[D].regime.available - 5
    assert decisions[D].regime.observations == base[D].regime.observations == rules.REGIME_BARS
    assert decisions[D].regime.blocks is False
    assert decisions[D].selections["K2"].signals == decisions[D].selections["K1"].signals
    assert result.units["K2_iki"].signals


def test_missing_index_candle_on_d_changes_no_regime():
    """§4 K2: D günü XU100 mumu kullanılmaz; yoksa da rejim aynıdır."""
    full = flat_history(D) + flat_forward()
    base, _ = run(*market_with({}, index=full), two_weeks("K2"))
    decisions, _ = run(*market_with({}, index=without(full, D)), two_weeks("K2"))
    assert decisions[D].regime == base[D].regime


def _index_path():
    """XU100: D'ye kadar 100; giriş günü (FW[0]) açılış 101 kapanış 102; 19. ileri kapanış 108;
    20. ileri (K1 çıkışı) kapanış 110."""
    spec = {1: lambda d: bar(d, 102, open_=101), 19: lambda d: bar(d, 108), 20: lambda d: bar(d, 110)}
    return flat_history(D) + forward_path(D, spec, count=70, default=lambda k, d: bar(d, 102 if k < 19 else 110))


@pytest.mark.parametrize(("missing", "expected"), [
    ((), "8.9109"),                # (110 / 101 − 1) × 100: giriş günü açılışı → çıkış günü kapanışı
    ((FW[0],), "10.0000"),         # giriş günü yok: önceki kapanış (D, 100) → 110   (§3.4 "yoksa önceki kapanış")
    ((FW[19],), "6.9307"),         # çıkış günü yok: çıkıştan önceki son kapanış 108 (canlı measure_horizon)
])
def test_index_comparison_with_missing_index_days(missing, expected):
    """§3.4 endeks kıyası (yalnız bilgi): komisyonsuz, giriş günü açılışından (yoksa önceki kapanış)
    çıkış günü kapanışına. Hisse AAA K1: çıkış FW[19] (horizon)."""
    _decisions, result = run(*market_with({}, index=without(_index_path(), *missing)), two_weeks())
    aaa = next(r for r in result.units["K1_iki"].signals if r.symbol == "AAA.IS" and r.decision_day == D)
    assert aaa.measured.exit_date == FW[19] and aaa.measured.entry_date == FW[0]
    assert aaa.measured.benchmark == Decimal(expected)


def test_index_missing_after_d_never_crashes():
    """XU100 D'den sonra hiç yok: endeks kıyası giriş öncesi son kapanıştan (getiri 0), K2 rejimi
    D'den önceki mumlardan; motor çökmez, hisse ölçümü değişmez."""
    base = run(*market_with({}), two_weeks("K2"))[1]
    decisions, result = run(*market_with({}, index=flat_history(D)), two_weeks("K2"))
    assert decisions[D2].regime.observations == decisions[D].regime.observations
    assert decisions[D2].selections["K2"].signals
    for old, new in zip(base.units["K2_iki"].signals, result.units["K2_iki"].signals, strict=True):
        assert (old.symbol, old.status, old.measured.net) == (new.symbol, new.status, new.measured.net)
        assert new.measured.benchmark == Decimal("0.0000")
