"""F3-d geriye dönük test motoru: kanıt testleri (yalnız sentetik veri, gerçek veri YOK).

(a) ileriye bakma yok, (d) aynı tohum aynı sonuç, (e) elle hesaplanmış işlemler;
ayrıca ayarların docs/BACKTEST.md ile eşleşmesi, ölçüm diliminin sonucu
değiştirmediği ve gümüş kesimi karşı-olgusu. (b) bilinen cevap:
tests/test_backtest_known_answer.py; (c) canlı eşdeğerlik:
tests/test_backtest_live_equivalence.py.
"""

from __future__ import annotations

import functools
import random
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from src.backtest import engine as engine_module
from src.backtest.engine import (
    UNITS,
    BacktestConfig,
    Engine,
    Unit,
    decision_days,
    scan_moment,
    shift_years,
    window,
)
from src.backtest.output import write_unit
from src.backtest.positions import UNMEASURABLE, Series, measure_position
from src.backtest.randoms import random_day
from src.data.types import Candle
from src.evaluation.measure import final_horizon, measure_horizon
from src.jobs.selection import DaySelection
from src.portfolio.budget import Allocation
from src.portfolio.random_book import Eligible
from tests.backtest_synth import Market, make_assets

D = Decimal


def _bar(day: date, o: str, h: str, low: str, c: str) -> Candle:
    return Candle(date=day, open=D(o), high=D(h), low=D(low), close=D(c), volume=D("1000"))


def _sessions(start: date, count: int) -> list[date]:
    from src.validation.calendar import is_session_day

    days, day = [], start
    while len(days) < count:
        day += timedelta(days=1)
        if is_session_day(day):
            days.append(day)
    return days


SIGNAL_DAY = date(2024, 3, 1)  # Cuma, seans


def _flat_stock(changes: dict[int, tuple[str, str, str, str]] | None = None) -> Series:
    """D kapanışı 100; sonraki 25 seans o=h=l=c=100, istenen günler değiştirilir."""
    candles = [_bar(SIGNAL_DAY, "100", "100", "100", "100")]
    for index, day in enumerate(_sessions(SIGNAL_DAY, 25), start=1):
        o, h, low, c = (changes or {}).get(index, ("100", "100", "100", "100"))
        candles.append(_bar(day, o, h, low, c))
    return Series.of(candles)


def _measure(series: Series, stop: str = "90", asset_type: str = "stock", rates=None):
    return measure_position(
        asset_type=asset_type, series=series, signal_date=SIGNAL_DAY, stop=D(stop),
        quantity=D("10"), benchmark=None, rates=rates or [], withholding=D("0.175"),
        withholding_alt=D("0"),
    )


# --- (e) elle hesaplanmış işlemler ------------------------------------------------------


def test_manual_horizon_exit() -> None:
    # 20. seansta kapanış 110; en yüksek 111 (20. gün), en düşük 99 (5. gün).
    series = _flat_stock({5: ("100", "100", "99", "100"), 20: ("100", "111", "100", "110")})
    result = _measure(series)
    days = _sessions(SIGNAL_DAY, 20)
    assert result.exit_reason == "horizon"
    assert (result.entry_date, result.entry_price) == (days[0], D("100"))
    assert (result.exit_date, result.exit_price) == (days[19], D("110"))
    # net = (110 × 0,998 / (100 × 1,002) − 1) × 100 = 9,560878… → 9,5609
    assert result.net_return_pct == D("9.5609")
    assert result.max_gain_pct == D("11.0000")
    assert result.max_drawdown_pct == D("-1.0000")
    assert result.max_daily_close_change_pct == D("10.0000")  # 100 → 110


def test_manual_stop_exit() -> None:
    # 3. seansta en düşük 89 ≤ stop 90, açılış 100 stopun üstünde → stop fiyatından çıkış.
    series = _flat_stock({3: ("100", "100", "89", "95")})
    result = _measure(series)
    assert (result.exit_reason, result.exit_price) == ("stop", D("90"))
    assert result.exit_date == _sessions(SIGNAL_DAY, 3)[2]
    # net = (90 × 0,998 / (100 × 1,002) − 1) × 100 = −10,359281… → −10,3593
    assert result.net_return_pct == D("-10.3593")
    # Tutma süresi çıkış gününde biter: 100 → 95 (%5), sonraki günler sayılmaz.
    assert result.max_daily_close_change_pct == D("5.0000")


def test_manual_gap_exit() -> None:
    # 4. seans 85'ten açılıyor (stop 90'ın altında) → o mumun açılışından çıkış.
    series = _flat_stock({4: ("85", "88", "84", "87")})
    result = _measure(series)
    assert (result.exit_reason, result.exit_price) == ("gap", D("85"))
    # net = (85 × 0,998 / (100 × 1,002) − 1) × 100 = −15,339321… → −15,3393
    assert result.net_return_pct == D("-15.3393")


def test_manual_unmeasurable() -> None:
    # Hisse: 20 seans dolmadı, stop yok.
    short = Series.of(_flat_stock().candles[:15])
    assert _measure(short) is UNMEASURABLE
    # Kripto: D+30 mumu yok, stop yok → ölçülemez (canlıda da).
    crypto = [_bar(SIGNAL_DAY + timedelta(days=offset), "100", "100", "100", "100")
              for offset in range(0, 40) if offset != 30]
    assert _measure(Series.of(crypto), asset_type="crypto") is UNMEASURABLE
    # Kripto D+30 varsa ölçülür.
    full = [_bar(SIGNAL_DAY + timedelta(days=offset), "100", "100", "100", "100") for offset in range(40)]
    result = _measure(Series.of(full), asset_type="crypto")
    assert (result.exit_reason, result.exit_date) == ("horizon", SIGNAL_DAY + timedelta(days=30))


def test_manual_deposit_with_both_withholdings() -> None:
    # Haftalık oran %36 (Cuma 23.02, girişten önce yayınlanmış); 20 seans = 27 takvim günü
    # (giriş 04.03, çıkış 29.03 → 25 gün bileşiklenir).
    series = _flat_stock({20: ("100", "100", "100", "100")})
    rates = [(date(2024, 2, 23), D("36")), (date(2024, 3, 1), D("36")), (date(2024, 3, 8), D("36")),
             (date(2024, 3, 15), D("36")), (date(2024, 3, 22), D("36"))]
    result = _measure(series, rates=rates)
    days = (result.exit_date - result.entry_date).days
    assert days == 25

    def expected(withholding: str) -> Decimal:
        net = D("36") * (1 - D(withholding)) / 100
        factor = (1 + net) ** (D(1) / D(365)) - 1
        return (((1 + factor) ** days) - 1) * 100

    assert result.deposit_return_pct == expected("0.175").quantize(D("0.0001"))
    assert result.deposit_return_pct_alt == expected("0").quantize(D("0.0001"))
    assert result.deposit_return_pct_alt > result.deposit_return_pct


def test_slicing_does_not_change_the_live_measurement() -> None:
    rng = random.Random(5)
    for asset_type in ("stock", "crypto"):
        candles, price, day = [], 100.0, date(2023, 1, 2)
        while len(candles) < 200:
            if asset_type == "crypto" or day.weekday() < 5:
                o = price * (1 + rng.gauss(0, 0.01))
                c = o * (1 + rng.gauss(0, 0.02))
                candles.append(Candle(date=day, open=D(f"{o:.4f}"), high=D(f"{max(o, c) * 1.01:.4f}"),
                                      low=D(f"{min(o, c) * 0.99:.4f}"), close=D(f"{c:.4f}"),
                                      volume=D("1")))
                price = c
            day += timedelta(days=1)
        series = Series.of(candles)
        bench = Series.of([replace(candle, open=candle.open * 2, close=candle.close * 2)
                           for index, candle in enumerate(candles) if index % 7])
        rates = [(candle.date, D("40")) for candle in candles if candle.date.weekday() == 4]
        for index in range(0, 150, 7):
            signal = candles[index]
            stop = signal.close * D("0.93")
            ours = measure_position(asset_type=asset_type, series=series, signal_date=signal.date,
                                    stop=stop, quantity=D("3"), benchmark=bench, rates=rates,
                                    withholding=D("0.175"), withholding_alt=D("0"))
            live = measure_horizon(asset_type=asset_type, signal_date=signal.date, stop=stop,
                                   quantity=D("3"), candles=candles,
                                   horizon=final_horizon(asset_type), benchmark=bench.candles,
                                   fee=D("0.002"), rates=rates, withholding=D("0.175"))
            if live is None:
                assert ours is UNMEASURABLE
                continue
            assert (ours.entry_date, ours.exit_date, ours.exit_price, ours.exit_reason) == (
                live.entry_date, live.exit_date, live.exit_price, live.exit_reason)
            assert (ours.net_return_pct, ours.benchmark_return_pct, ours.deposit_return_pct,
                    ours.max_gain_pct, ours.max_drawdown_pct) == (
                live.net_return_pct, live.benchmark_return_pct, live.deposit_return_pct,
                live.max_gain_pct, live.max_drawdown_pct)


# --- ayarlar BACKTEST.md ile aynı -------------------------------------------------------


def test_config_matches_the_preregistration() -> None:
    config = BacktestConfig()
    assert config.budget == D("13000")
    assert config.draws == 1000
    assert config.random_prefix == "befrom-f3-20261223"
    assert (config.withholding, config.withholding_alt) == (D("0.175"), D("0"))
    assert config.jump_limit_pct == D("10.5")
    assert [(u.name, u.scan, u.period, u.start, u.end) for u in UNITS] == [
        ("bist_hukum", "bist", "hukum", date(2021, 1, 1), date(2026, 11, 20)),
        ("bist_bilgi", "bist", "bilgi", date(2012, 1, 1), date(2020, 12, 31)),
        ("kripto_hukum", "crypto", "hukum", date(2022, 3, 1), date(2026, 11, 20)),
    ]
    assert final_horizon("stock") == 20 and final_horizon("crypto") == 30


def test_scan_moments_and_decision_days() -> None:
    assert scan_moment("bist", date(2024, 3, 1)).isoformat() == "2024-03-01T18:30:00+03:00"
    assert scan_moment("crypto", date(2024, 3, 1)).isoformat() == "2024-03-02T09:00:00+03:00"
    bist = decision_days(Unit("x", "bist", "hukum", date(2024, 4, 8), date(2024, 4, 16)))
    # 09.04 arife (tam seans sayılır), 10-12.04 Ramazan Bayramı, hafta sonu yok.
    assert bist == [date(2024, 4, 8), date(2024, 4, 9), date(2024, 4, 15), date(2024, 4, 16)]
    crypto = decision_days(Unit("x", "crypto", "hukum", date(2024, 4, 8), date(2024, 4, 10)))
    assert crypto == [date(2024, 4, 8), date(2024, 4, 9), date(2024, 4, 10)]


def test_windows_two_calendar_years_and_500_crypto_bars() -> None:
    assert shift_years(date(2024, 2, 29), -2) == date(2022, 2, 28)
    day = date(2024, 3, 1)
    stock = Series.of([_bar(day - timedelta(days=offset), "1", "1", "1", "1") for offset in range(900)])
    got = window(stock, "stock", scan_moment("bist", day), day)
    assert got[0].date == date(2022, 3, 2) and got[-1].date == day  # D − 2 yıl hariç
    later = Series.of([*stock.candles, _bar(day + timedelta(days=1), "1", "1", "1", "1")])
    assert window(later, "stock", scan_moment("bist", day), day)[-1].date == day
    crypto = Series.of([_bar(day - timedelta(days=offset), "1", "1", "1", "1") for offset in range(-1, 900)])
    got = window(crypto, "crypto", scan_moment("crypto", day), day)
    # D+1 09:00: D+1 mumu açık → atılır; son 500 kapanmış mum.
    assert len(got) == 500 and got[-1].date == day and got[0].date == day - timedelta(days=499)


# --- motor yardımcıları -----------------------------------------------------------------


@functools.cache
def _run_engine(seed: int, prefix: str = "befrom-f3-20261223", draws: int = 30,
                change_after: date | None = None, crypto: bool = False) -> Engine:
    assets = make_assets(crypto=5) if crypto else make_assets(stocks=6, silver=True)
    market = Market(assets, seed=seed)
    start, decide_from, decide_to = date(2023, 1, 2), date(2024, 3, 1), date(2024, 4, 12)
    market.history(start, decide_to + timedelta(days=60))
    if change_after is not None:
        noise = Market(assets, seed=seed + 1000)
        for symbol, series in market.data.series.items():
            kept = [c for c in series.candles if c.date <= change_after]
            fresh = [noise.candle(symbol, c.date) for c in series.candles if c.date > change_after]
            market.data.series[symbol] = Series.of([*kept, *fresh])
    unit = Unit("t", "crypto" if crypto else "bist", "hukum", decide_from, decide_to)
    engine = Engine(unit, assets, market.data, BacktestConfig(draws=draws, random_prefix=prefix))
    engine.run_decisions()
    return engine


def _decisions(engine: Engine, until: date) -> tuple:
    return (
        [row for row in engine.signals if row.decision_day <= until],
        [(r.decision_day, r.asset_type, r.scanned, r.eligible, r.skipped_short, r.blocked,
          r.issues, r.funded, r.signals, r.dropped, r.errors, r.silver_cut_changed)
         for r in engine.days if r.decision_day <= until],
        {key: value for key, value in engine.eligible.items() if key[1] <= until},
        {key: value for key, value in engine.counts.items() if key[1] <= until},
    )


def _picks(engine: Engine, until: date) -> dict:
    """Rastgele seçimler (ölçümsüz): yalnız D ve öncesine bağlı olmalı."""
    out = {}
    for (asset_type, day), count in sorted(engine.counts.items()):
        if day > until:
            continue
        seen: list = []

        def record(symbol, signal_date, stop, quantity, seen=seen):
            seen.append((symbol, signal_date, stop, quantity))
            return UNMEASURABLE

        random_day(asset_type=asset_type, day=day, count=count,
                   eligible=engine.eligible[(asset_type, day)], budget=engine.config.budget,
                   draws=engine.config.draws, prefix=engine.config.random_prefix,
                   measure=record, jump_limit_pct=None)
        out[(asset_type, day)] = seen
    return out


# --- (a) ileriye bakma ------------------------------------------------------------------


@pytest.mark.parametrize("crypto", [False, True])
def test_future_candles_do_not_change_past_decisions(crypto: bool) -> None:
    cut = date(2024, 3, 22)
    base = _run_engine(7, crypto=crypto)
    changed = _run_engine(7, crypto=crypto, change_after=cut)
    # Kriptoda D kararı D+1 09:00'da: D+1 mumu (açık) değişse bile D kararı aynı.
    assert _decisions(base, cut) == _decisions(changed, cut)
    assert _picks(base, cut) == _picks(changed, cut)
    assert base.signals, "sentetik veride sinyal yok; test bir şey kanıtlamıyor"
    # Değişiklik gerçekten etkili: sonraki günler farklı.
    assert _decisions(base, date(2024, 4, 12)) != _decisions(changed, date(2024, 4, 12))


# --- (d) aynı tohum aynı sonuç ----------------------------------------------------------


def _files(engine: Engine, folder) -> dict[str, bytes]:
    out = write_unit(folder, engine.measure())
    return {path.name: path.read_bytes() for path in sorted(out.iterdir())}


def test_same_seed_gives_byte_identical_outputs(tmp_path) -> None:
    first = _files(_run_engine(3), tmp_path / "a")
    second = _files(_run_engine(3), tmp_path / "b")
    assert first == second
    assert set(first) == {"days.csv", "manifest.json", "randoms.csv", "signals.csv"}


def test_another_random_prefix_changes_only_random_columns(tmp_path) -> None:
    import csv
    import io

    def rows(files):
        return list(csv.DictReader(io.StringIO(files["signals.csv"].decode("utf-8"))))

    same = rows(_files(_run_engine(3), tmp_path / "a"))
    other = rows(_files(_run_engine(3, prefix="baska-tohum"), tmp_path / "b"))
    assert len(same) == len(other) > 0
    random_cols = {c for c in same[0] if c.startswith("random_")}
    for left, right in zip(same, other, strict=True):
        assert {k: v for k, v in left.items() if k not in random_cols} == {
            k: v for k, v in right.items() if k not in random_cols}
    assert any(left["random_mean_net_pct"] != right["random_mean_net_pct"]
               for left, right in zip(same, other, strict=True))


# --- rastgele: duyarlılık 2 -------------------------------------------------------------


def test_random_day_excludes_only_moves_above_the_limit() -> None:
    from src.backtest.positions import PositionResult

    day = date(2024, 3, 1)
    eligible = [Eligible(symbol=s, asset_id=i, asset_type="stock", signal_date=day, price=D("10"),
                         atr=D("0.2"), source="yahoo") for i, s in enumerate(["A", "B"], start=1)]
    results = {
        "A": PositionResult(measurable=True, net_return_pct=D("4"), max_daily_close_change_pct=D("10.5")),
        "B": PositionResult(measurable=True, net_return_pct=D("-2"), max_daily_close_change_pct=D("10.5001")),
    }
    summary, pool = random_day(asset_type="stock", day=day, count=2, eligible=eligible,
                               budget=D("13000"), draws=3, prefix="p",
                               measure=lambda symbol, *_: results[symbol], jump_limit_pct=D("10.5"))
    assert summary.mean_net_pct == D("1")  # (4 + −2) / 2, her tekrarda ikisi de seçilir
    assert summary.mean_net_pct_ex_jump == D("4")  # 10,5 tam sınırda kalır, 10,5001 çıkar
    assert (summary.draws_used, summary.draws_used_ex_jump) == (3, 3)
    assert [(symbol, times) for symbol, _stop, _result, times in pool] == [("A", 3), ("B", 3)]


# --- gümüş kesimi -----------------------------------------------------------------------


def _alloc(symbol: str, asset_type: str) -> tuple:
    item = Allocation(symbol=symbol, asset_type=asset_type, score=D("6"), ratio=D("0.2"),
                      amount_try=D("1000"), quantity=D("100"), spent_try=D("1000"),
                      stop_price=D("9"))
    return item, (type("A", (), {"id": hash(symbol) % 1000})(),
                  type("R", (), {"snapshot": {"close": 10.0}, "total": D("6")})(),
                  date(2024, 3, 1), "yahoo")


@pytest.mark.parametrize(
    ("full", "dry", "calls", "changed"),
    [
        # Gümüş ilk 5'te; gümüşsüz günde S2 de sinyal olur → kesim değişti.
        (["S1:stock", "XAG_GRAM:commodity"], ["S1:stock", "S2:stock"], 2, True),
        (["S1:stock", "XAG_GRAM:commodity"], ["S1:stock"], 2, False),
        (["S1:stock", "S3:stock"], None, 1, False),
    ],
)
def test_silver_counterfactual_runs_only_when_silver_is_in_the_top5(
    monkeypatch, full, dry, calls, changed
) -> None:
    seen: list[list[str]] = []

    def fake_select(inputs, port):
        seen.append(sorted(asset.symbol for asset in inputs.assets))
        chosen = full if len(seen) == 1 else dry
        return DaySelection(funded=[_alloc(*entry.split(":")) for entry in chosen])

    monkeypatch.setattr(engine_module, "select_day", fake_select)
    assets = make_assets(stocks=2, silver=True)
    engine = Engine(Unit("t", "bist", "hukum", date(2024, 3, 1), date(2024, 3, 1)), assets,
                    Market(assets, seed=1).data, BacktestConfig())
    engine.decide(date(2024, 3, 1))
    assert len(seen) == calls
    if calls == 2:
        assert "XAG_GRAM" not in seen[1]
    stock_row = next(row for row in engine.days if row.asset_type == "stock")
    assert stock_row.silver_cut_changed is changed
    assert all(not row.silver_cut_changed for row in engine.days if row.asset_type != "stock")


def test_naive_scan_moment_is_never_used() -> None:
    # Port her zaman tz'li tarama anı verir; closed_candles gerçek saate düşmez.
    assert scan_moment("bist", date(2024, 3, 1)).tzinfo is not None
    assert scan_moment("crypto", date(2024, 3, 1)).astimezone(UTC) == datetime(2024, 3, 2, 6, 0, tzinfo=UTC)


# --- F3-e: sıçrama ölçüsü mutlak değer (aşağı yönlü hareket de çıkar) ---------------------


@pytest.mark.parametrize(
    ("close", "expected"),
    [("89", "11.0000"), ("89.5", "10.5000"), ("89.4999", "10.5001")],
)
def test_jump_down_is_absolute(close: str, expected: str) -> None:
    """100 → 89 düşüş 11,0000 yazılır (negatif değil); stop çok aşağıda, pozisyon açık kalır."""
    # 2. seansta düşer ve öyle kalır (geri dönüş büyük bir yukarı hareket yaratmasın).
    series = _flat_stock({2: ("100", "100", close, close)} | {i: (close,) * 4 for i in range(3, 26)})
    result = _measure(series, stop="50")
    assert result.max_daily_close_change_pct == D(expected)
    assert result.max_daily_close_change_pct > 0


def test_random_side_drops_downward_jumps_too() -> None:
    """Rastgele tarafı aynı (mutlak) değeri okur: gerçek ölçülmüş düşüşlü pozisyon çıkar."""
    down = _measure(_flat_stock({2: ("100", "100", "89", "89")} | {i: ("89",) * 4 for i in range(3, 26)}),
                    stop="50")
    flat = _measure(_flat_stock(), stop="50")
    results = {"A": flat, "B": down}
    eligible = [Eligible(symbol=s, asset_id=i, asset_type="stock", signal_date=SIGNAL_DAY, price=D("10"),
                         atr=D("0.2"), source="yahoo") for i, s in enumerate(["A", "B"], start=1)]
    summary, _ = random_day(asset_type="stock", day=SIGNAL_DAY, count=2, eligible=eligible,
                            budget=D("13000"), draws=3, prefix="t",
                            measure=lambda symbol, *_: results[symbol], jump_limit_pct=D("10.5"))
    assert down.max_daily_close_change_pct == D("11.0000")  # 100 → 89, mutlak
    assert summary.mean_net_pct_ex_jump == flat.net_return_pct
