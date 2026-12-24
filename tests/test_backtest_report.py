"""F3-e rapor: 10 satırlık düz özet, tablolar, bilinen yanlılıklar; kural bazında başarı yok."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from src.backtest import report as r
from src.backtest import verdict as v
from src.backtest.bundle import BundleError
from src.config import DEFAULT_RULE_WEIGHTS, RULE_LABELS_TR
from tests.test_backtest_verdict import SIX_YEARS, S, days, good, write_units


def _units(tmp_path: Path, stock: list[S], crypto: list[S]) -> Path:
    folder = write_units(tmp_path, stock, crypto)
    _verdicts, text = v.compute(folder)
    (folder / "verdict.json").write_bytes(text.encode("utf-8"))
    return folder


def _crypto(rows: list[S]) -> list[S]:
    for row in rows:
        row.asset_type = "crypto"
    return rows


CASES = {
    "basarili/acikca_kotu": (good(SIX_YEARS), _crypto(good(SIX_YEARS, net="0", rnd="1", dep="-1"))),
    "kararsiz/yetersiz": (good(SIX_YEARS, net="1", rnd="1", dep="0"), _crypto(good(SIX_YEARS[:20]))),
}


@pytest.mark.parametrize("case", list(CASES))
def test_summary_is_ten_plain_lines_in_points(tmp_path: Path, case: str) -> None:
    stock, crypto = CASES[case]
    folder = _units(tmp_path, stock, crypto)
    verdicts = {x.asset_type: x for x in r.check_verdict(folder)}
    lines = r.plain_summary(verdicts)
    assert len(lines) == 10
    assert all("%" not in line for line in lines)  # farklar puanla
    assert all(term not in " ".join(lines).lower() for term in ("bootstrap", "güven aralığı", "küme", "percentile"))
    assert lines[7] == f"Hisse için şimdi ne olacak: {r.ACTION[verdicts['stock'].verdict]}."
    assert lines[8] == f"Kripto için şimdi ne olacak: {r.ACTION[verdicts['crypto'].verdict]}."


def test_each_verdict_has_its_own_action_line() -> None:
    assert set(r.ACTION) == {v.YETERSIZ, v.ACIKCA_KOTU, v.BASARILI, v.KARARSIZ}
    assert "gerçek para yok" in r.ACTION[v.ACIKCA_KOTU]
    assert "50 canlı resmi sonuç" in r.ACTION[v.BASARILI]


def test_yetersiz_says_no_sufficient_result_instead_of_a_range(tmp_path: Path) -> None:
    stock, crypto = CASES["kararsiz/yetersiz"]
    verdicts = {x.asset_type: x for x in r.check_verdict(_units(tmp_path, stock, crypto))}
    lines = r.plain_summary(verdicts)
    assert verdicts["crypto"].verdict == v.YETERSIZ
    for line in lines[4:7]:
        assert "yeterli sonuç yok" in line or "yetersiz" in line
        assert "arasında" not in line
    assert "arasında" in lines[2] and "puan" in lines[2]


def test_insufficient_deposit_line(tmp_path: Path) -> None:
    rows = good(SIX_YEARS + days(date(2026, 1, 6), 5))
    for row in rows[49:]:
        row.dep = None
    verdicts = {x.asset_type: x for x in r.check_verdict(_units(tmp_path, rows, []))}
    line = r.plain_summary(verdicts)[3]
    assert "yeterli sonuç yok (mevduatı hesaplanabilen 49 sonuç" in line


def test_report_order_tables_biases_and_no_rule_names(tmp_path: Path) -> None:
    stock, crypto = CASES["basarili/acikca_kotu"]
    stock = [*stock, S(date(2025, 3, 3), rnd=None, net="1")]
    folder = _units(tmp_path, stock, crypto)
    text = r.write_report(folder, None, tmp_path / "out", summary=False)
    order = [text.index(h) for h in ("## Özet", "## Hüküm", "## Tablolar", "## Yalnız bilgi",
                                       "## Bilinen yanlılıklar")]
    assert order == sorted(order)
    assert text.endswith(r.known_biases())
    assert r.known_biases().startswith("## 11. Bilinen yanlılıklar")
    assert "Hayatta kalma yanlılığı" in text
    assert "rastgele ölçütünden düşen 1" in text  # rastgele ortalaması olmayan düşer, sayılır
    assert "Bilgi birimi çalışmadı" in text
    for name in list(DEFAULT_RULE_WEIGHTS) + list(RULE_LABELS_TR.values()):
        assert name not in text
    assert (tmp_path / "out" / "report.md").read_bytes() == text.encode("utf-8")


def test_report_refuses_when_verdict_json_differs(tmp_path: Path) -> None:
    stock, crypto = CASES["basarili/acikca_kotu"]
    folder = _units(tmp_path, stock, crypto)
    stored = folder / "verdict.json"
    stored.write_bytes(stored.read_bytes().replace(b'"basarili"', b'"kararsiz"', 1))
    with pytest.raises(BundleError, match="bayt bayt"):
        r.write_report(folder, None, tmp_path / "out", summary=False)
    assert not (tmp_path / "out" / "report.md").exists()


def test_step_summary_gets_the_report(tmp_path: Path, monkeypatch) -> None:
    stock, crypto = CASES["kararsiz/yetersiz"]
    folder = _units(tmp_path, stock, crypto)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    text = r.write_report(folder, None, tmp_path / "out", summary=True)
    assert summary.read_text(encoding="utf-8") == text


def test_beat_index_follows_live_success_definition() -> None:
    rows = [
        {"measurable": "1", "net_return_pct": "2", "random_mean_net_pct": "1", "benchmark_return_pct": "1",
         "deposit_return_pct": "1", "max_drawdown_pct": "-1", "exit_reason": "horizon"},
        {"measurable": "1", "net_return_pct": "-1", "random_mean_net_pct": "", "benchmark_return_pct": "-3",
         "deposit_return_pct": "", "max_drawdown_pct": "-4", "exit_reason": "stop"},
        {"measurable": "1", "net_return_pct": "3", "random_mean_net_pct": "4", "benchmark_return_pct": "",
         "deposit_return_pct": "1", "max_drawdown_pct": "-2", "exit_reason": "gap"},
        {"measurable": "0", "net_return_pct": "", "random_mean_net_pct": "", "benchmark_return_pct": "",
         "deposit_return_pct": "", "max_drawdown_pct": "", "exit_reason": ""},
    ]
    stats = r.stats(rows, dropped=2)
    assert (stats.signals, stats.unmeasurable, stats.dropped) == (4, 1, 2)
    assert stats.beat_index == "33,3"  # yalnız ilki: net > 0 ve net > kıyas; kıyassız başarısız
    assert stats.beat_random == "50,0" and stats.random_missing == 1
    assert stats.stop_rate == "66,7"
    assert str(stats.worst_drawdown) == "-4"
