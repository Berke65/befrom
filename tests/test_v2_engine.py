"""v2 motor ve ölçüm (docs/BACKTEST_V2.md §3.3-3.8, §5, §8, §15). Yalnız sentetik veri.

Kararlar bir kez hesaplanır; K1, K2, K3 ayrı ölçülür. Ölçüm canlı measure_horizon, rastgele
canlı pick_random ile yapılır. Beklenen değerler ya elle hesaplandı (sayılar testte yazılı) ya
da tests/v2_reference.py'deki yavaş ikinci hesaptan gelir (motorun yardımcılarını kullanmaz).
"""

from __future__ import annotations

import random
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from src.backtest import randoms as v1_randoms
from src.backtest.positions import Series
from src.backtest.v2 import engine, measure, output, rules
from src.config import STOCK_BREAK_LIMIT
from src.evaluation import measure as live_measure
from src.portfolio import random_book
from tests import v2_reference as ref
from tests.v2_market import (
    INDEX,
    bar,
    flat_history,
    forward_path,
    random_market,
    random_walk,
    sessions_after,
    sessions_between,
    stock,
    weekly_rates,
)

D = date(2024, 6, 3)  # pazartesi, karar günü
FW = sessions_after(D, 60)
HAND = ("AAA.IS", "BBB.IS", "CCC.IS", "DDD.IS", "EEE.IS")


def dec(text: str) -> Decimal:
    return Decimal(text)


# --- elle kurulan piyasa --------------------------------------------------------------------


def _hand_paths(count: int = 60) -> dict[str, list]:
    """Sabit 100 TL geçmiş: ATR tam 1, stop tam 98. İleri mumlar (1 tabanlı seans):
    AAA: giriş 101, 20. kapanış 110 (ufuk), 60. kapanış 112.
    BBB: 3. mum açılış 99, düşük 97,5 → stop 98; K3'te 60. kapanış 105.
    CCC: 5. mum açılış 95 < 98 → gap 95; K3'te 60. kapanış 97.
    DDD: hep 100.  EEE: 20. kapanış 99 (düşük 98,5 > 98); K3'te 60. kapanış 103.
    """
    return {
        "AAA.IS": forward_path(D, {20: lambda d: bar(d, 110, open_=105), 60: lambda d: bar(d, 112, open_=110)},
                               count=count, default=lambda k, d: bar(d, 101 if k < 20 else 110)),
        "BBB.IS": forward_path(D, {3: lambda d: bar(d, "98.5", open_=99, low="97.5"),
                                   60: lambda d: bar(d, 105, open_="98.5")},
                               count=count, default=lambda k, d: bar(d, 100 if k < 3 else "98.5")),
        "CCC.IS": forward_path(D, {5: lambda d: bar(d, 95, open_=95), 60: lambda d: bar(d, 97, open_=95)},
                               count=count, default=lambda k, d: bar(d, 100 if k < 5 else 95)),
        "DDD.IS": forward_path(D, {}, count=count, default=lambda k, d: bar(d, 100)),
        "EEE.IS": forward_path(D, {20: lambda d: bar(d, 99, open_=100), 60: lambda d: bar(d, 103, open_=99)},
                               count=count, default=lambda k, d: bar(d, 100 if k < 20 else 99)),
    }


def _flat_forward(count: int = 60, *, jump_at: int | None = None, to: str | None = None,
                  price: str = "100") -> list:
    """Düz 100; jump_at. seansta kapanış to olur ve öyle kalır."""
    def default(k: int, d: date):
        if jump_at is not None and to is not None and k >= jump_at:
            return bar(d, to, open_=to if k > jump_at else price)
        return bar(d, price)
    return forward_path(D, {}, count=count, default=default)


def hand_units(day: date = D) -> tuple[engine.Unit, ...]:
    return tuple(engine.Unit(f"{c}_el", c, "hukum", day, day) for c in rules.CANDIDATES)


def hand_market(paths: dict[str, list], *, prices: dict[str, str] | None = None):
    prices = prices or {}
    assets = [stock(i, symbol) for i, symbol in enumerate(sorted(paths))]
    series = {s: Series.of(flat_history(D, prices.get(s, "100")) + forward) for s, forward in paths.items()}
    series[INDEX] = Series.of(flat_history(D) + _flat_forward())
    rates = weekly_rates(date(2023, 1, 6), date(2024, 12, 31))
    return assets, series, rates


def run_hand(paths=None, *, draws: int = 20, units=None, prices=None):
    assets, series, rates = hand_market(paths or _hand_paths(), prices=prices)
    return engine.Engine(assets, series, rates, units=units or hand_units(), draws=draws).run()


def by_symbol(unit_result) -> dict[str, engine.SignalRecord]:
    return {row.symbol: row for row in unit_result.signals}


# --- 1. elle hesaplanmış örnek ----------------------------------------------------------------


K1_EXPECTED = {
    # sembol: (çıkış sebebi, çıkış günü, giriş, çıkış, net c=0,002, net c=0,0045, mevduat %17,5, mevduat %0)
    "AAA.IS": ("horizon", FW[19], "101", "110", "8.4761", "7.9351", "2.3716", "2.8041"),
    "BBB.IS": ("stop", FW[2], "100", "98", "-2.3912", "-2.8780", "0.1564", "0.1845"),
    "CCC.IS": ("gap", FW[4], "100", "95", "-5.3792", "-5.8512", "0.4699", "0.5546"),
    "DDD.IS": ("horizon", FW[19], "100", "100", "-0.3992", "-0.8960", "2.3716", "2.8041"),
    "EEE.IS": ("horizon", FW[19], "100", "99", "-1.3952", "-1.8870", "2.3716", "2.8041"),
}
K3_EXPECTED = {
    "AAA.IS": ("101", "112", "10.4484", "9.8975"),
    "BBB.IS": ("100", "105", "4.5808", "4.0592"),
    "CCC.IS": ("100", "97", "-3.3872", "-3.8691"),
    "DDD.IS": ("100", "100", "-0.3992", "-0.8960"),
    "EEE.IS": ("100", "103", "2.5888", "2.0772"),
}
# Havuz 5, sinyal 5: her tekrar beş hisseyi de seçer, R_D = beş net getirinin ortalaması.
K1_RD = dec("-0.21774")      # (8,4761 − 2,3912 − 5,3792 − 0,3992 − 1,3952) / 5
K1_RD_D2 = dec("-0.71542")   # (7,9351 − 2,8780 − 5,8512 − 0,8960 − 1,8870) / 5
K3_RD = dec("2.76632")       # (10,4484 + 4,5808 − 3,3872 − 0,3992 + 2,5888) / 5


def test_hand_example_k1_entry_stop_gap_horizon_fee_deposit():
    result = run_hand()
    rows = by_symbol(result.units["K1_el"])
    assert sorted(rows) == list(HAND)
    for symbol, (reason, exit_day, entry, exit_price, net, slip, dep, dep0) in K1_EXPECTED.items():
        row = rows[symbol]
        m = row.measured
        assert (row.status, row.stop, row.price) == ("sonuc", dec("98"), dec("100"))
        assert (m.entry_date, m.entry_price) == (FW[0], dec(entry))
        assert (m.exit_reason, m.exit_date, m.exit_price) == (reason, exit_day, dec(exit_price))
        assert (m.net, m.net_slip) == (dec(net), dec(slip))
        assert (m.deposit, m.deposit_d1) == (dec(dep), dec(dep0))
        assert m.benchmark == dec("0")
        ana = row.metric("ana")
        assert ana.included and ana.random_mean == K1_RD
        assert ana.random_diff == dec(net) - K1_RD
        assert ana.deposit_diff == dec(net) - dec(dep)
        assert row.metric("D1").deposit_diff == dec(net) - dec(dep0)
        assert row.metric("D1").random_diff == ana.random_diff
        d2 = row.metric("D2")
        assert d2.random_mean == K1_RD_D2 and d2.random_diff == dec(slip) - K1_RD_D2
        assert d2.deposit_diff == dec(slip) - dec(dep)
    # Örnek: AAA rastgele farkı 8,4761 + 0,21774 = 8,69384; mevduat farkı 8,4761 − 2,3716 = 6,1045.
    assert rows["AAA.IS"].metric("ana").random_diff == dec("8.69384")
    assert rows["AAA.IS"].metric("ana").deposit_diff == dec("6.1045")
    assert rows["AAA.IS"].random.count == 5 and rows["AAA.IS"].random.used("ana") == 20


def test_hand_example_k3_sixty_sessions_without_stop():
    rows = by_symbol(run_hand().units["K3_el"])
    for symbol, (entry, exit_price, net, slip) in K3_EXPECTED.items():
        m = rows[symbol].measured
        assert rows[symbol].stop == 0
        assert (m.exit_reason, m.exit_date, m.entry_price, m.exit_price) == ("horizon", FW[59], dec(entry),
                                                                            dec(exit_price))
        assert (m.net, m.net_slip, m.deposit, m.deposit_d1) == (dec(net), dec(slip), dec("7.2849"), dec("8.6505"))
        assert rows[symbol].metric("ana").random_mean == K3_RD
        assert rows[symbol].metric("ana").random_diff == dec(net) - K3_RD


def test_hand_example_k2_equals_k1_in_up_regime():
    result = run_hand()
    k1, k2 = result.units["K1_el"], result.units["K2_el"]
    assert [(r.symbol, r.measured, r.metric("ana")) for r in k1.signals] == \
           [(r.symbol, r.measured, r.metric("ana")) for r in k2.signals]


def test_dropped_pick_is_not_replaced_and_random_drops_too():
    """AAA 4000 TL: eşit pay 1560 TL'de adet 0, düşer; yerine FFF alınmaz. Rastgele 4 seçer;
    AAA'yı seçen tekrarda AAA düşer (rastgele ortalama yalnız kalanlarla)."""
    paths = {s: _flat_forward() for s in ("BBB.IS", "CCC.IS", "DDD.IS", "EEE.IS", "FFF.IS")}
    # AAA ölçülseydi +%10 civarı getirirdi (4000 → 4400); düştüğü için hiçbir ortalamaya girmez.
    paths["AAA.IS"] = forward_path(D, {}, count=60, default=lambda k, d: bar(d, 4000 if k < 5 else 4400))
    result = run_hand(paths, prices={"AAA.IS": "4000"}, draws=30)
    unit = result.units["K1_el"]
    rows = by_symbol(unit)
    assert rows["AAA.IS"].status == "dusen" and rows["AAA.IS"].measured is None
    assert rows["AAA.IS"].random is None and not rows["AAA.IS"].metric("ana").included
    assert "FFF.IS" not in rows
    assert rows["BBB.IS"].random.count == 4
    assert unit.counts["dusen"] == 1 and unit.counts["sinyal"] == 4
    # Kalan hisselerin hepsi düz 100: her tekrarın ortalaması −0,3992 (AAA seçilse de düşer).
    assert rows["BBB.IS"].metric("ana").random_mean == dec("-0.3992")
    assert rows["BBB.IS"].random.used("ana") == 30
    aaa = [p for p in unit.randoms if p.symbol == "AAA.IS"]
    assert len(aaa) == 1 and aaa[0].dropped and aaa[0].times_picked > 0 and aaa[0].measured is None
    assert all(not p.dropped for p in unit.randoms if p.symbol != "AAA.IS")


# --- 2. yavaş ikinci hesapla eşitlik -----------------------------------------------------------

SYNTH_START, SYNTH_END = date(2024, 3, 1), date(2024, 5, 31)


def synth_case(seed: int = 7):
    # Sıçramalar tutma süresine düşsün diye dağıtıldı (> %20 kırılma, %10,5-%20 yalnız D3).
    jumps = {
        "S00.IS": {date(2024, 4, 2): 1.25}, "S01.IS": {date(2024, 4, 17): 1.3},
        "S02.IS": {date(2024, 4, 22): 1.14}, "S03.IS": {date(2024, 5, 8): 0.75},
        "S04.IS": {date(2024, 3, 27): 1.12}, "S05.IS": {date(2024, 3, 20): 1.12},
        "S06.IS": {date(2024, 5, 22): 1.22}, "S07.IS": {date(2024, 4, 24): 0.86},
        "S08.IS": {date(2024, 3, 20): 1.13, date(2024, 6, 5): 1.25},
    }
    # Veri 2024-08-05'te biter: K3'ün son haftalarında 60. seans yok (ölçülemez).
    assets, series = random_market(seed, 9, date(2022, 1, 3), date(2024, 8, 5), jumps=jumps,
                                   index_drift=0.0015)
    rates = weekly_rates(date(2021, 12, 3), date(2024, 8, 30), "45",
                         skip=[(date(2024, 4, 1), date(2024, 4, 30))])  # 4 hafta yayın yok
    units = (
        engine.Unit("K1_s", "K1", "hukum", SYNTH_START, SYNTH_END),
        engine.Unit("K2_s", "K2", "hukum", SYNTH_START, SYNTH_END),
        engine.Unit("K3_s", "K3", "hukum", SYNTH_START, date(2024, 5, 15)),
        engine.Unit("K1_t", "K1", "tekrar", date(2024, 1, 1), date(2024, 2, 29)),
    )
    return assets, series, rates, units


@pytest.fixture(scope="module")
def synth():
    assets, series, rates, units = synth_case()
    result = engine.Engine(assets, series, rates, units=units, draws=40).run()
    return assets, series, rates, units, result


def test_engine_matches_slow_reference(synth):
    _assets, series, rates, units, result = synth
    statuses: dict[str, int] = {}
    for unit in units:
        expected = ref.expected(result.decisions, series, rates, unit=unit.name, candidate=unit.candidate,
                                start=unit.start, end=unit.end, draws=40, prefix=engine.PREFIX)
        got = {(row.decision_day, row.symbol): row for row in result.units[unit.name].signals}
        assert set(got) == set(expected), unit.name
        assert expected, unit.name
        for key, want in expected.items():
            row = got[key]
            assert row.status == want["status"], (unit.name, key)
            statuses[want["status"]] = statuses.get(want["status"], 0) + 1
            if want["status"] == "dusen":
                continue
            r = want["result"]
            m = row.measured
            if r is None:
                assert not m.measurable
            else:
                assert (m.entry_date, m.entry_price, m.exit_date, m.exit_price, m.exit_reason) == (
                    r["entry_date"], r["entry_price"], r["exit_date"], r["exit_price"], r["exit_reason"])
                assert (m.net, m.net_slip, m.deposit, m.deposit_d1, m.max_change) == (
                    r["net"], r["net_slip"], r["deposit"], r["deposit_d1"], r["max_change"]), (unit.name, key)
            for v in ref.VARIANTS:
                metric = row.metric(v)
                w = want[v]
                assert metric.included == w["included"], (unit.name, key, v)
                assert row.random.used(v) == w["draws_used"], (unit.name, key, v)
                assert metric.random_mean == w["random_mean"], (unit.name, key, v)
                assert metric.random_diff == w["random_diff"], (unit.name, key, v)
                assert metric.deposit_diff == w["deposit_diff"], (unit.name, key, v)
    # Senaryo bütün yolları gerçekten geziyor.
    assert statuses.get("sonuc", 0) > 20 and statuses.get("kirilma", 0) >= 1 and statuses.get("olculemez", 0) >= 1


def test_synthetic_case_covers_stops_gaps_missing_deposit_and_d3(synth):
    *_rest, result = synth
    reasons, no_deposit, d3_only = set(), 0, 0
    for unit in result.units.values():
        for row in unit.signals:
            if row.measured is None or not row.measured.measurable:
                continue
            reasons.add(row.measured.exit_reason)
            no_deposit += row.measured.deposit is None
            d3_only += row.metric("ana").included and not row.metric("D3").included
    assert {"stop", "horizon"} <= reasons
    assert no_deposit > 0 and d3_only > 0


def test_counts_are_separate_and_add_up(synth):
    *_rest, result = synth
    for unit in result.units.values():
        c = unit.counts
        rows = unit.signals
        assert c["secim"] == len(rows) == c["dusen"] + c["sinyal"]
        assert c["sinyal"] == c["olculemez"] + c["olculebilir"]
        assert c["olculebilir"] == c["kirilma"] + c["variants"]["ana"]["dahil"]
        assert c["kirilma"] == sum(r.status == "kirilma" for r in rows)
        assert c["olculemez"] == sum(r.status == "olculemez" for r in rows)
        assert c["kirilma_payi"] == (None if c["olculebilir"] == 0
                                     else format(Decimal(c["kirilma"]) / Decimal(c["olculebilir"]), "f"))
        for v, vc in c["variants"].items():
            included = [r for r in rows if r.metric(v).included]
            assert vc["dahil"] == len(included)
            assert vc["rastgele_disi"] == sum(r.metric(v).random_mean is None for r in included)
            assert vc["mevduat_disi"] == sum(r.metric(v).deposit_diff is None for r in included)
        assert c["variants"]["B1"]["dahil"] == c["olculebilir"]


def test_decisions_are_computed_once_for_all_candidates_and_units(monkeypatch):
    assets, series, rates, units = synth_case()
    calls: list[date] = []
    original = rules.decide_day

    def counting(a, s, day):
        calls.append(day)
        return original(a, s, day)

    monkeypatch.setattr(engine.rules, "decide_day", counting)
    engine.Engine(assets, series, rates, units=units, draws=3).run()
    expected = sorted({d for u in units for d in rules.decision_days(u.start, u.end)})
    assert calls == expected


def test_live_functions_are_imported_not_copied():
    assert measure.measure_horizon is live_measure.measure_horizon
    assert measure.deposit_return_pct is live_measure.deposit_return_pct
    assert engine.pick_random is random_book.pick_random
    assert engine.draw_seed is v1_randoms.draw_seed
    assert engine.draw_seed(engine.PREFIX, 7) == "befrom-v2-20261229-7"


def test_preregistered_parameters():
    assert engine.PREFIX == "befrom-v2-20261229" and engine.DRAWS == 1000
    assert measure.FEE == Decimal("0.002") == live_measure.rate6(Decimal("0.002"))
    assert measure.SLIP_FEE == Decimal("0.0045")
    assert measure.WITHHOLDING == Decimal("0.175") and measure.WITHHOLDING_D1 == Decimal("0")
    assert measure.BREAK_LIMIT == STOCK_BREAK_LIMIT == Decimal("0.20")
    assert measure.D3_LIMIT == Decimal("0.105")
    assert [v.name for v in measure.VARIANTS] == ["ana", "D1", "D2", "D3", "B1"]
    assert engine.MODES == {"K1": (True, 20), "K2": (True, 20), "K3": (False, 60)}
    units = {(u.name, u.candidate, u.period, u.start, u.end) for u in engine.UNITS}
    assert units == {
        ("K1_hukum", "K1", "hukum", date(2021, 1, 1), date(2026, 11, 20)),
        ("K2_hukum", "K2", "hukum", date(2021, 1, 1), date(2026, 11, 20)),
        ("K3_hukum", "K3", "hukum", date(2021, 1, 1), date(2026, 9, 24)),
        ("K1_tekrar", "K1", "tekrar", date(2012, 1, 1), date(2020, 12, 31)),
        ("K2_tekrar", "K2", "tekrar", date(2012, 1, 1), date(2020, 12, 31)),
        ("K3_tekrar", "K3", "tekrar", date(2012, 1, 1), date(2020, 12, 31)),
    }
    assert len({d for u in engine.UNITS for d in rules.decision_days(u.start, u.end)}) == 307 + 470


def test_rate_window_gives_the_same_deposit_as_the_full_list():
    """Mevduat oranları hızlandırma için dilimlenir; sonuç tam listeyle aynı (canlı fonksiyon)."""
    rates = weekly_rates(date(2023, 1, 6), date(2024, 12, 31), "40", skip=[(date(2024, 5, 10), date(2024, 6, 7))])
    book = measure.RateBook.of(rates)
    for start in sessions_between(date(2024, 4, 1), date(2024, 7, 31)):
        for days in (0, 1, 13, 22, 30, 90):
            end = date.fromordinal(start.toordinal() + days)
            full = live_measure.deposit_return_pct(rates, Decimal("0.175"), start, end)
            assert live_measure.deposit_return_pct(book.between(start, end), Decimal("0.175"), start, end) == full


# --- 3. K3 stopsuz, K2 kapalı hafta ------------------------------------------------------------


def test_k3_always_exits_at_sixtieth_session_and_k1_does_not(synth):
    _assets, _series, _rates, _units, result = synth
    k3 = [r for r in result.units["K3_s"].signals if r.measured is not None and r.measured.measurable]
    assert len(k3) > 20
    for row in k3:
        assert row.stop == 0
        assert row.measured.exit_reason == "horizon"
        assert row.measured.exit_date == sessions_after(row.decision_day, 60)[-1]
    assert {p.exit_reason for p in result.units["K3_s"].randoms if p.measurable} == {"horizon"}
    assert {p.stop for p in result.units["K3_s"].randoms} == {Decimal(0)}
    k1_reasons = {r.measured.exit_reason for r in result.units["K1_s"].signals if r.measured and r.measured.measurable}
    assert {"stop", "gap"} & k1_reasons


def _regime_switch_market():
    """XU100 yükselir, 2024-04-10'da yarıya iner: o tarihten sonraki haftalar düşüş rejimi."""
    assets, series = random_market(11, 8, date(2022, 1, 3), date(2024, 9, 30))
    days = sessions_between(date(2022, 1, 3), date(2024, 9, 30))
    closes = [Decimal(1000) + Decimal(i) for i in range(len(days))]
    closes = [c / 2 if d >= date(2024, 4, 10) else c for c, d in zip(closes, days, strict=True)]
    series[INDEX] = Series.of([bar(d, c) for d, c in zip(days, closes, strict=True)])
    rates = weekly_rates(date(2021, 12, 3), date(2024, 9, 30))
    units = tuple(engine.Unit(f"{c}_r", c, "hukum", date(2024, 3, 1), date(2024, 5, 31)) for c in rules.CANDIDATES)
    return assets, series, rates, units


def test_k2_closed_week_has_neither_signal_nor_random():
    assets, series, rates, units = _regime_switch_market()
    result = engine.Engine(assets, series, rates, units=units, draws=10).run()
    k1, k2 = result.units["K1_r"], result.units["K2_r"]
    closed = {d.decision_day for d in k2.days if d.regime_blocked}
    opened = {d.decision_day for d in k2.days if not d.regime_blocked}
    assert closed and opened and min(closed) > max(opened)
    assert all(d > date(2024, 4, 10) for d in closed)
    assert {r.decision_day for r in k2.signals} == opened
    assert {p.day for p in k2.randoms} <= opened
    assert {r.decision_day for r in k1.signals} >= closed
    assert {p.day for p in k1.randoms} >= closed
    assert k2.counts["rejim_kapali_hafta"] == len(closed)
    assert k1.counts["rejim_kapali_hafta"] is None
    for row in k2.days:
        if row.regime_blocked:
            assert (row.picks, row.signals, row.random_count) == (0, 0, 0)


# --- 4. tutma süresinde kırılma sınırları --------------------------------------------------------


SIX = ("AAA.IS", "BBB.IS", "CCC.IS", "DDD.IS", "EEE.IS", "FFF.IS")


def _six(jumper: str, to: str):
    """Altı düz hisse; RS eşit, sinyal alfabe sırasıyla ilk beş (FFF yalnız rastgele havuzda)."""
    return {s: _flat_forward(jump_at=5, to=to) if s == jumper else _flat_forward() for s in SIX}


def _reference_rd(result, paths, symbol_day=D, candidate="K1", draws=30):
    assets, series, rates = hand_market(paths)
    return ref.random_means(result.decisions[symbol_day], 5, candidate=candidate, series=series, rates=rates,
                            draws=draws, prefix=engine.PREFIX, cache={})


@pytest.mark.parametrize(("to", "ana_kept"), [("120", True), ("120.01", False), ("80", True), ("79.99", False)])
def test_signal_break_boundary_twenty_percent(to, ana_kept):
    paths = _six("AAA.IS", to)
    result = run_hand(paths, draws=30)
    row = by_symbol(result.units["K1_el"])["AAA.IS"]
    assert row.status == ("sonuc" if ana_kept else "kirilma")
    assert row.metric("ana").included is ana_kept
    assert row.metric("D1").included is ana_kept and row.metric("D2").included is ana_kept
    assert row.metric("B1").included is True
    assert row.metric("D3").included is False  # %20 civarı %10,5'i de aşar
    assert (row.metric("ana").random_diff is not None) is ana_kept
    want = _reference_rd(result, paths)
    other = by_symbol(result.units["K1_el"])["BBB.IS"]
    for v in ref.VARIANTS:
        assert other.metric(v).random_mean == want[v][1]
    if not ana_kept:
        # AAA'lı tekrarlarda AAA düşer; kalan hepsi düz 100 → her tekrar −0,3992.
        assert other.metric("ana").random_mean == dec("-0.3992")
        assert other.metric("B1").random_mean != dec("-0.3992")


@pytest.mark.parametrize(("to", "ana_kept"), [("120", True), ("120.01", False)])
def test_random_only_break_boundary_twenty_percent(to, ana_kept):
    """Kırılma yalnız rastgele havuzundaki FFF'de: sinyaller etkilenmez, rastgele ayrı dışlar."""
    paths = _six("FFF.IS", to)
    result = run_hand(paths, draws=30)
    rows = by_symbol(result.units["K1_el"])
    assert "FFF.IS" not in rows
    assert all(r.status == "sonuc" for r in rows.values())
    rd = {v: rows["AAA.IS"].metric(v).random_mean for v in ref.VARIANTS}
    want = _reference_rd(result, paths)
    assert rd == {v: want[v][1] for v in ref.VARIANTS}
    if ana_kept:
        assert rd["ana"] == rd["B1"] != dec("-0.3992")
    else:
        assert rd["ana"] == dec("-0.3992") != rd["B1"]
    fff = [p for p in result.units["K1_el"].randoms if p.symbol == "FFF.IS"]
    assert len(fff) == 1 and fff[0].times_picked > 0


@pytest.mark.parametrize(("to", "d3_kept"), [("110.5", True), ("110.51", False), ("89.5", True), ("89.49", False)])
def test_d3_boundary_ten_and_a_half_percent_signal(to, d3_kept):
    result = run_hand(_six("AAA.IS", to), draws=30)
    row = by_symbol(result.units["K1_el"])["AAA.IS"]
    assert row.status == "sonuc" and row.metric("ana").included
    assert row.metric("D3").included is d3_kept


@pytest.mark.parametrize(("to", "d3_kept"), [("110.5", True), ("110.51", False)])
def test_d3_boundary_ten_and_a_half_percent_random(to, d3_kept):
    paths = _six("FFF.IS", to)
    result = run_hand(paths, draws=30)
    row = by_symbol(result.units["K1_el"])["AAA.IS"]
    rd = {v: row.metric(v).random_mean for v in ref.VARIANTS}
    want = _reference_rd(result, paths)
    assert rd == {v: want[v][1] for v in ref.VARIANTS}
    assert (rd["D3"] == rd["ana"]) is d3_kept
    if not d3_kept:
        assert rd["D3"] == dec("-0.3992")


def test_break_measure_uses_unrounded_change():
    """|değişim| %20'yi en küçük farkla aşarsa da çıkar (yuvarlama yok)."""
    result = run_hand(_six("AAA.IS", "120.00001"), draws=5)
    assert by_symbol(result.units["K1_el"])["AAA.IS"].status == "kirilma"


def test_break_from_decision_close_to_first_close_counts():
    """D kapanışı → giriş günü kapanışı da tutma süresine dahil."""
    result = run_hand(_six("AAA.IS", "120.01") | {"AAA.IS": _flat_forward(jump_at=1, to="120.01")}, draws=5)
    assert by_symbol(result.units["K1_el"])["AAA.IS"].status == "kirilma"


# --- 5. dönem sonu ve ufuk sınırı ----------------------------------------------------------------


@pytest.mark.parametrize(("candidate", "bars", "measurable"),
                         [("K1", 20, True), ("K1", 19, False), ("K3", 60, True), ("K3", 59, False)])
def test_horizon_needs_full_window_of_sessions(candidate, bars, measurable):
    paths = {s: _flat_forward(count=bars) for s in HAND}
    result = run_hand(paths, draws=5)
    for row in result.units[f"{candidate}_el"].signals:
        assert row.status == ("sonuc" if measurable else "olculemez")
        if measurable:
            assert row.measured.exit_date == FW[bars - 1]
        else:
            assert row.random.used("ana") == 0 and row.metric("ana").random_mean is None
    counts = result.units[f"{candidate}_el"].counts
    assert counts["olculemez"] == (0 if measurable else 5)


def test_stop_before_data_end_is_measurable_even_without_full_horizon():
    paths = _hand_paths(count=19)
    rows = by_symbol(run_hand(paths, draws=5).units["K1_el"])
    assert (rows["BBB.IS"].status, rows["BBB.IS"].measured.exit_reason) == ("sonuc", "stop")
    assert (rows["CCC.IS"].status, rows["CCC.IS"].measured.exit_reason) == ("sonuc", "gap")
    assert rows["AAA.IS"].status == "olculemez"


def test_preregistered_period_end_days_with_data_cut_on_2026_12_22():
    """§5: K1/K2 son karar günü 2026-11-16 (20. seans 2026-12-14), K3 2026-09-21 (60. seans
    2026-12-15); 2026-11-20'nin 20. ve 2026-09-24'ün 60. seansı 2026-12-18. Veri 2026-12-22'de
    kesilir: ufku kesimi aşan karar günü (11-30 için 20., 10-05 için 60. seans) ölçülemez.
    Dönem sonu ölçülebilirlikten değil ön kayıttaki 18.12 kuralından gelir: 11-23 ve 09-28
    verinin içinde ölçülebilir, ama birimlerin dışındadır."""
    assert sessions_after(date(2026, 11, 20), 20)[-1] == date(2026, 12, 18)
    assert sessions_after(date(2026, 9, 24), 60)[-1] == date(2026, 12, 18)
    by_name = {u.name: u for u in engine.UNITS}
    assert rules.decision_days(by_name["K1_hukum"].start, by_name["K1_hukum"].end)[-1] == date(2026, 11, 16)
    assert rules.decision_days(by_name["K3_hukum"].start, by_name["K3_hukum"].end)[-1] == date(2026, 9, 21)
    days = sessions_between(date(2024, 6, 3), date(2026, 12, 22))
    assets = [stock(i, s) for i, s in enumerate(HAND)]
    series = {s: Series.of([bar(d, 100) for d in days]) for s in HAND}
    series[INDEX] = Series.of([bar(d, 100) for d in days])
    rates = weekly_rates(date(2024, 5, 3), date(2026, 12, 25))
    units = (
        engine.Unit("K1_son", "K1", "hukum", date(2026, 11, 1), date(2026, 11, 20)),
        engine.Unit("K3_son", "K3", "hukum", date(2026, 9, 1), date(2026, 9, 24)),
        engine.Unit("K1_disari", "K1", "hukum", date(2026, 11, 23), date(2026, 11, 23)),
        engine.Unit("K3_disari", "K3", "hukum", date(2026, 9, 28), date(2026, 9, 28)),
        engine.Unit("K1_kesim", "K1", "hukum", date(2026, 11, 30), date(2026, 11, 30)),
        engine.Unit("K3_kesim", "K3", "hukum", date(2026, 10, 5), date(2026, 10, 5)),
    )
    result = engine.Engine(assets, series, rates, units=units, draws=3).run()
    k1 = result.units["K1_son"].signals
    assert max(r.decision_day for r in k1) == date(2026, 11, 16)
    assert all(r.status == "sonuc" for r in k1)
    assert {r.measured.exit_date for r in k1 if r.decision_day == date(2026, 11, 16)} == {date(2026, 12, 14)}
    k3 = result.units["K3_son"].signals
    assert max(r.decision_day for r in k3) == date(2026, 9, 21)
    assert all(r.status == "sonuc" for r in k3)
    assert {r.measured.exit_date for r in k3 if r.decision_day == date(2026, 9, 21)} == {date(2026, 12, 15)}
    assert {r.measured.exit_date for r in result.units["K1_disari"].signals} == {date(2026, 12, 21)}
    assert {r.measured.exit_date for r in result.units["K3_disari"].signals} == {date(2026, 12, 22)}
    for name in ("K1_kesim", "K3_kesim"):
        rows = result.units[name].signals
        assert rows and all(r.status == "olculemez" for r in rows)
        assert result.units[name].counts["olculemez"] == len(rows)


# --- 6. ileriye bakma ve sıra -----------------------------------------------------------------


def _perturbed_future(series: dict[str, Series], after: date, seed: int) -> dict[str, Series]:
    rng = random.Random(seed)
    out = {}
    for symbol, s in series.items():
        head = [c for c in s.candles if c.date <= after]
        tail_days = [c.date for c in s.candles if c.date > after]
        tail = random_walk(rng, tail_days, start=float(head[-1].close) * 3, sigma=0.05)
        out[symbol] = Series.of(head + tail)
    return out


def test_future_candles_do_not_change_decisions_or_random_picks(synth):
    assets, series, rates, units, result = synth
    cut = date(2024, 4, 15)
    other = engine.Engine(assets, _perturbed_future(series, cut, 99), rates, units=units, draws=40).run()
    days = [d for d in result.decisions if d <= cut]
    assert days
    for day in days:
        a, b = result.decisions[day], other.decisions[day]
        assert a.pool == b.pool and a.excluded == b.excluded and a.regime == b.regime
        assert a.selections == b.selections
    for name in result.units:
        picks = lambda r: [(p.day, p.symbol, p.stop, p.quantity, p.times_picked)  # noqa: E731
                           for p in r.randoms if p.day <= cut]
        assert picks(result.units[name]) == picks(other.units[name])


def test_asset_order_does_not_change_output_bytes(synth, tmp_path: Path):
    assets, series, rates, units, result = synth
    first = tmp_path / "a"
    output.write_result(first, result)
    shuffled = list(assets)
    random.Random(3).shuffle(shuffled)
    keys = list(series)
    random.Random(4).shuffle(keys)
    again = engine.Engine(shuffled, {k: series[k] for k in keys}, list(reversed(rates)), units=units, draws=40).run()
    second = tmp_path / "b"
    output.write_result(second, again)
    files = sorted(p.relative_to(first).as_posix() for p in first.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(second).as_posix() for p in second.rglob("*") if p.is_file())
    assert {f.split("/")[-1] for f in files} == {"signals.csv", "days.csv", "randoms.csv", "manifest.json"}
    for name in files:
        assert (first / name).read_bytes() == (second / name).read_bytes(), name


def test_output_columns_and_lf(synth, tmp_path: Path):
    *_rest, result = synth
    output.write_result(tmp_path / "o", result)
    text = (tmp_path / "o" / "K1_s" / "signals.csv").read_bytes()
    assert b"\r\n" not in text
    header = text.split(b"\n")[0].decode().split(",")
    assert header[:4] == ["unit", "candidate", "period", "decision_day"]
    for v in ("ana", "D1", "D2", "D3", "B1"):
        assert f"{v}_random_diff" in header and f"{v}_deposit_diff" in header and f"{v}_included" in header
    assert not (tmp_path / "o.yaziliyor").exists()
