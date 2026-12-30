"""v2 uçtan uca: sentetik piyasa → motor → signals.csv → hüküm → rapor (yalnız sentetik veri).

Küçük birimlerde n < 300 olduğu için K1 KARARSIZ (veri), sıra K1'de kırılır (§7, §9).
Hüküm yazılı CSV'lerden yeniden hesaplanınca bellekteki satırlarla aynıdır (§14 rapor koşusu).
"""

from __future__ import annotations

from datetime import date

from src.backtest.v2 import engine, report, verdict
from src.backtest.v2.output import signal_record, write_result
from tests.v2_market import random_market, weekly_rates


def _units():
    return tuple(
        engine.Unit(f"{c}_{p}", c, p, start, end)
        for c in ("K1", "K2", "K3")
        for p, start, end in (("hukum", date(2024, 3, 1), date(2024, 4, 30)),
                              ("tekrar", date(2024, 1, 1), date(2024, 2, 29)))
    )


def test_engine_to_report(tmp_path):
    assets, series = random_market(11, 8, date(2022, 1, 3), date(2024, 9, 30), index_drift=0.0015)
    rates = weekly_rates(date(2021, 12, 3), date(2024, 9, 30), "45")
    result = engine.Engine(assets, series, rates, units=_units(), draws=10).run()
    write_result(tmp_path / "units", result)
    rows, days = report.read_units(tmp_path / "units")
    stats, decisions = verdict.compute(rows, n_boot=300)
    assert [d.verdict for d in decisions] == [verdict.KARARSIZ_VERI, verdict.SINANMADI, verdict.SINANMADI]
    assert stats["K1"].n == sum(r.status == "sonuc" for r in result.units["K1_hukum"].signals) > 0
    assert stats["K1"].counts.selections == len(result.units["K1_hukum"].signals)

    memory = {name: [{k: "" if v is None else str(v) for k, v in _cells(signal_record(r)).items()}
                     for r in sorted(u.signals, key=lambda r: (r.decision_day, r.symbol))]
              for name, u in result.units.items()}
    again = verdict.verdict_document(*verdict.compute(memory, n_boot=300))
    assert verdict.dumps(again) == verdict.dumps(verdict.verdict_document(stats, decisions))

    text = report.render(stats, decisions, rows, days)
    assert "Hüküm: **KARARSIZ (veri)**" in text and text.count("Hüküm: **SINANMADI**") == 2
    assert "XU100 filtresinin kapattığı hafta" in text


def _cells(record):
    from src.backtest.output import cell
    return {k: cell(v) for k, v in record.items()}
