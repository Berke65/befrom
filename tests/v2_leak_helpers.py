"""tests/test_v2_leak.py için: v2 motoru sonuç sızdırarak düşer (alt süreçte koşar).

SECRET_SYMBOL bir sinyal sembolü, SECRET_VALUE bir getiri gibi davranır; hiçbir çıktıda
görünmemeli. Sahte işler gerçek Engine.run ve output.write_result yolunu kullanır.
"""

from __future__ import annotations

import logging
import sys
import warnings
from datetime import date
from pathlib import Path

from src.backtest.positions import Series
from tests.v2_market import INDEX, bar, flat_history, sessions_after, stock, weekly_rates

SECRET_SYMBOL = "ZZSIR.IS"
SECRET_VALUE = "12.34"
D = date(2024, 6, 3)


def tiny():
    symbols = [SECRET_SYMBOL, "ZZB.IS", "ZZC.IS"]
    forward = [bar(d, "112.34") for d in sessions_after(D, 30)]
    assets = [stock(i, s) for i, s in enumerate(symbols)]
    series = {s: Series.of(flat_history(D, "100") + forward) for s in symbols}
    series[INDEX] = Series.of(flat_history(D, "100") + forward)
    return assets, series, weekly_rates(date(2023, 1, 6), date(2024, 12, 31))


def _noise(text: str) -> None:
    print(text)
    print(text, file=sys.stderr)
    logging.getLogger("src.backtest.v2.engine").error("sinyal %s", text)
    warnings.warn(text, RuntimeWarning, stacklevel=1)


def _run(out: str) -> None:
    from src.backtest.v2 import engine, output

    assets, series, rates = tiny()
    units = (engine.Unit("K1_s", "K1", "hukum", D, D),)
    result = engine.Engine(assets, series, rates, units=units, draws=5).run()
    output.write_result(Path(out), result)


def crash_in_measure(out: str) -> None:
    from src.backtest.v2 import measure

    def boom(**kwargs):
        text = f"{SECRET_SYMBOL} getiri {SECRET_VALUE}"
        _noise(text)
        raise ValueError(text)

    measure.measure_horizon = boom
    _run(out)


def crash_in_random(out: str) -> None:
    from src.backtest.v2 import engine

    def boom(seed, budget, counts, existing, eligible, holdings):
        text = f"{[item.symbol for item in eligible]} {SECRET_VALUE}"
        _noise(text)
        raise KeyError(text)

    engine.pick_random = boom
    _run(out)


def crash_while_writing(out: str) -> None:
    """İlk dosyalar (sembol ve getiri içeren signals.csv) yazıldıktan sonra düşer."""
    from src.backtest.v2 import output

    original = output._write_csv
    calls = {"n": 0}

    def flaky(path, columns, rows):
        original(path, columns, rows)
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(f"disk dolu {SECRET_SYMBOL} {SECRET_VALUE}")

    output._write_csv = flaky
    _run(out)
