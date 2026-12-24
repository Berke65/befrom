"""F3-e hüküm: her hüküm sentetik signals.csv ile, sınır değerleri dahil (docs/BACKTEST.md §5-§8).

Sentetik satırlarda ölçüt değerleri sabit seçilir: hepsi aynıysa bootstrap aralığı tam o
değerdir (ör. hepsi 0 → [0, 0]), böylece "tam 0" sınırları kesin sınanır.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pytest
from src.backtest import verdict as v
from src.backtest.output import DAY_COLUMNS, SIGNAL_COLUMNS, _write


@dataclass
class S:
    """Tek sentetik sinyal: net, rastgele ortalaması ve mevduat (yüzde)."""

    day: date
    net: str = "1"
    rnd: str | None = "0"
    dep: str | None = "0"
    dep_alt: str | None = None
    rnd_ex: str | None = None
    change: str | None = "1"
    asset_type: str = "stock"
    period: str = "hukum"
    measurable: bool = True

    def row(self) -> dict:
        return {
            "unit": "bist_hukum", "period": self.period, "asset_type": self.asset_type, "symbol": "X",
            "decision_day": self.day.isoformat(), "signal_date": self.day.isoformat(),
            "measurable": "1" if self.measurable else "0",
            "net_return_pct": self.net if self.measurable else "",
            "random_mean_net_pct": self.rnd, "deposit_return_pct": self.dep,
            "deposit_return_pct_alt": self.dep if self.dep_alt is None else self.dep_alt,
            "random_mean_net_pct_ex_jump": self.rnd if self.rnd_ex is None else self.rnd_ex,
            "max_daily_close_change_pct": self.change,
        }


def days(start: date, count: int) -> list[date]:
    """Her sinyal ayrı hafta (7 gün arayla)."""
    return [start + timedelta(days=7 * index) for index in range(count)]


def spread(count: int, start: date = date(2021, 1, 4)) -> list[date]:
    """2021-2026 arasına yayılmış, her yıl ≥ 10 olacak kadar."""
    return days(start, count) if count <= 52 else [start + timedelta(days=(7 * 6 * 52 // count) * i) for i in range(count)]


def by_year(spec: dict[int, int]) -> list[date]:
    out = []
    for year, count in spec.items():
        out += days(date(year, 1, 5), count)
    return out


def write_units(root: Path, stock: list[S], crypto: list[S] | None = None,
                stock_days: list[dict] | None = None) -> Path:
    for name, rows, day_rows in (("bist_hukum", stock, stock_days or []), ("kripto_hukum", crypto or [], [])):
        folder = root / name
        folder.mkdir(parents=True, exist_ok=True)
        _write(folder / "signals.csv", SIGNAL_COLUMNS, [r.row() for r in rows])
        _write(folder / "days.csv", DAY_COLUMNS, day_rows)
    return root


def stock_verdict(tmp_path: Path, rows: list[S], stock_days: list[dict] | None = None) -> v.ClassVerdict:
    verdicts, _text = v.compute(write_units(tmp_path, rows, stock_days=stock_days))
    return next(x for x in verdicts if x.asset_type == "stock")


def good(dates: list[date], **kw) -> list[S]:
    """Rastgele farkı +1, mevduat farkı +1 (net 2, rastgele 1, mevduat 1)."""
    base = {"net": "2", "rnd": "1", "dep": "1"}
    base.update(kw)
    return [S(day, **base) for day in dates]


SIX_YEARS = by_year({2021: 10, 2022: 10, 2023: 10, 2024: 10, 2025: 10})


# --- 1. yetersiz -------------------------------------------------------------------------


def test_49_results_is_yetersiz_50_is_not(tmp_path: Path) -> None:
    assert stock_verdict(tmp_path / "a", good(SIX_YEARS[:49])).verdict == v.YETERSIZ
    assert stock_verdict(tmp_path / "b", good(SIX_YEARS)).verdict == v.BASARILI


def test_count_uses_measurable_signals_not_random_n(tmp_path: Path) -> None:
    """Yanıt 1(a): 50 sayımı resmi sonuçla; rastgele ortalaması olmayan ölçütten düşer, sayılır."""
    rows = good(SIX_YEARS)
    rows[0].rnd = None
    rows[1].rnd = None
    result = stock_verdict(tmp_path, rows)
    assert result.main.results == 50
    assert result.main.random.n == 48
    assert result.main.random_dropped == 2
    assert result.verdict != v.YETERSIZ


def test_unmeasurable_and_info_rows_are_not_results(tmp_path: Path) -> None:
    rows = good(SIX_YEARS[:49]) + [S(date(2025, 6, 2), measurable=False), S(date(2019, 6, 3), period="bilgi")]
    assert stock_verdict(tmp_path, rows).main.results == 49


# --- 2. açıkça kötü ----------------------------------------------------------------------


def test_random_upper_below_zero_is_acikca_kotu(tmp_path: Path) -> None:
    result = stock_verdict(tmp_path, good(SIX_YEARS, net="0", rnd="1", dep="-1"))
    assert result.verdict == v.ACIKCA_KOTU
    assert result.main.random.used.high == -1.0


def test_deposit_upper_below_zero_is_acikca_kotu(tmp_path: Path) -> None:
    assert stock_verdict(tmp_path, good(SIX_YEARS, net="0", rnd="-1", dep="1")).verdict == v.ACIKCA_KOTU


def test_upper_exactly_zero_is_not_acikca_kotu(tmp_path: Path) -> None:
    """Rastgele farkı hep 0 → aralık [0, 0]: üst sınır 0 kötü değil, alt sınır 0 başarılı değil."""
    result = stock_verdict(tmp_path, good(SIX_YEARS, net="1", rnd="1", dep="0"))
    assert (result.main.random.used.low, result.main.random.used.high) == (0.0, 0.0)
    assert result.verdict == v.KARARSIZ


def test_decision_uses_unrounded_bounds(tmp_path: Path) -> None:
    """Fark −0,000000001 puan: dosyada -0.000000 yazar ama hüküm açıkça kötü."""
    result = stock_verdict(tmp_path, good(SIX_YEARS, net="0.999999999", rnd="1", dep="0"))
    assert result.verdict == v.ACIKCA_KOTU
    text = (tmp_path / "verdict.json")
    _verdicts, document = v.compute(tmp_path)
    assert json.loads(document)["classes"]["stock"]["main"]["random"]["used_interval"]["high"] == "-0.000000"
    assert not text.exists()  # compute dosya yazmaz


# --- 3. başarılı ve yıl kararlılığı ------------------------------------------------------


def test_all_three_conditions_give_basarili(tmp_path: Path) -> None:
    result = stock_verdict(tmp_path, good(SIX_YEARS))
    assert result.verdict == v.BASARILI
    assert [s.verdict for s in result.sensitivities] == [v.BASARILI, v.BASARILI]


def test_deposit_lower_exactly_zero_is_not_basarili(tmp_path: Path) -> None:
    assert stock_verdict(tmp_path, good(SIX_YEARS, net="2", rnd="1", dep="2")).verdict == v.KARARSIZ


def _mixed(spec: dict[int, tuple[int, str]]) -> list[S]:
    rows = []
    for year, (count, diff) in spec.items():
        rows += [S(day, net=diff, rnd="0", dep="-5") for day in days(date(year, 1, 5), count)]
    return rows


def test_year_with_10_results_counts_9_does_not(tmp_path: Path) -> None:
    """A,B,E pozitif; C,D negatif. E 10 sonuçla sayılır (3/5 > yarı) → başarılı;
    E 9 sonuçla sayılmaz (2/4 = yarı, fazlası değil) → kararsız."""
    ten = _mixed({2021: (10, "1"), 2022: (10, "1"), 2023: (10, "-0.1"), 2024: (11, "-0.1"), 2025: (10, "1")})
    nine = _mixed({2021: (10, "1"), 2022: (10, "1"), 2023: (10, "-0.1"), 2024: (11, "-0.1"), 2025: (9, "1")})
    with_ten = stock_verdict(tmp_path / "a", ten)
    with_nine = stock_verdict(tmp_path / "b", nine)
    assert with_ten.main.random.used.low > 0 and with_nine.main.random.used.low > 0
    assert [y.counted for y in with_ten.main.years] == [True] * 5
    assert with_ten.verdict == v.BASARILI
    assert [y.counted for y in with_nine.main.years] == [True, True, True, True, False]
    assert with_nine.verdict == v.KARARSIZ


def test_no_counted_year_cannot_be_basarili(tmp_path: Path) -> None:
    rows = good(by_year({2021: 9, 2022: 9, 2023: 9, 2024: 9, 2025: 9, 2026: 9}))
    result = stock_verdict(tmp_path, rows)
    assert result.main.results == 54 and not any(y.counted for y in result.main.years)
    assert result.verdict == v.KARARSIZ


# --- mevduat eksik -----------------------------------------------------------------------


def test_deposit_49_blocks_basarili(tmp_path: Path) -> None:
    rows = good(SIX_YEARS + days(date(2026, 1, 6), 5))
    for row in rows[49:]:
        row.dep = None
    result = stock_verdict(tmp_path, rows)
    assert (result.main.results, result.main.deposit.n, result.main.deposit_sufficient) == (55, 49, False)
    assert result.verdict == v.KARARSIZ


def test_deposit_insufficient_still_allows_acikca_kotu_by_random(tmp_path: Path) -> None:
    rows = good(SIX_YEARS + days(date(2026, 1, 6), 5), net="0", rnd="1", dep="-1")
    for row in rows[49:]:
        row.dep = None
    assert stock_verdict(tmp_path, rows).verdict == v.ACIKCA_KOTU


def test_insufficient_deposit_does_not_make_acikca_kotu(tmp_path: Path) -> None:
    """Mevduat ölçütü yetersizken onun üst sınırı < 0 olsa da açıkça kötü verilmez."""
    rows = good(SIX_YEARS + days(date(2026, 1, 6), 5), net="2", rnd="1", dep="5")
    for row in rows[49:]:
        row.dep = None
    assert stock_verdict(tmp_path, rows).verdict == v.KARARSIZ


# --- duyarlılık --------------------------------------------------------------------------


def test_withholding_sensitivity_changing_verdict_gives_kararsiz(tmp_path: Path) -> None:
    result = stock_verdict(tmp_path, good(SIX_YEARS, dep_alt="3"))
    assert result.main.verdict == v.BASARILI
    assert result.sensitivities[0].verdict == v.ACIKCA_KOTU
    assert result.verdict == v.KARARSIZ


def test_sensitivity_yetersiz_gives_kararsiz(tmp_path: Path) -> None:
    """Yanıt 3: sıçrama çıkarılınca 49 kalırsa duyarlılık 'yetersiz' → ana hükümden farklı → kararsız."""
    rows = good(SIX_YEARS)
    rows[0].change = "11"
    result = stock_verdict(tmp_path, rows)
    assert result.sensitivities[1].verdict == v.YETERSIZ
    assert result.verdict == v.KARARSIZ


def test_main_yetersiz_stays_yetersiz(tmp_path: Path) -> None:
    rows = good(SIX_YEARS[:40], dep_alt="3")
    assert stock_verdict(tmp_path, rows).verdict == v.YETERSIZ


@pytest.mark.parametrize(("change", "kept"), [("10.5", True), ("10.5001", False), ("-10.5", True),
                                              ("-11", False), (None, True)])
def test_jump_limit_is_absolute_and_inclusive(change: str | None, kept: bool) -> None:
    row = v.Row(date(2024, 1, 2), net=v.Decimal("1"), random_mean=None, random_mean_ex_jump=None,
                deposit=None, deposit_alt=None, max_change=None if change is None else v.Decimal(change))
    assert (v.without_jumps([row]) == [row]) is kept


def test_jump_sensitivity_uses_ex_jump_random_mean(tmp_path: Path) -> None:
    rows = good(SIX_YEARS + days(date(2026, 1, 6), 2), rnd_ex="5")
    rows[-1].change = "-12"  # aşağı yönlü sıçrama da çıkar (değer mutlak)
    result = stock_verdict(tmp_path, rows)
    jump = result.sensitivities[1]
    assert jump.results == 51
    assert jump.verdict == v.ACIKCA_KOTU  # net 2 − 5 = −3
    assert result.verdict == v.KARARSIZ


def test_crypto_has_no_jump_sensitivity(tmp_path: Path) -> None:
    crypto = [S(day, net="2", rnd="1", dep="1", asset_type="crypto", change="40") for day in SIX_YEARS]
    verdicts, _ = v.compute(write_units(tmp_path, [], crypto))
    result = next(x for x in verdicts if x.asset_type == "crypto")
    assert [s.name for s in result.sensitivities] == ["stopaj_0"]
    assert result.verdict == v.BASARILI and result.silver is None


# --- gümüş %5 ----------------------------------------------------------------------------


def _days(signal_days: int, changed: int, changed_without_signal: int = 0) -> list[dict]:
    rows = []
    start = date(2021, 1, 4)
    for index in range(signal_days + changed_without_signal):
        rows.append({"unit": "bist_hukum", "decision_day": (start + timedelta(days=index)).isoformat(),
                     "asset_type": "stock", "signals": 1 if index < signal_days else 0,
                     "silver_cut_changed": index < changed or index >= signal_days, "dropped": 0})
    return rows


def test_silver_exactly_5_percent_does_not_change(tmp_path: Path) -> None:
    result = stock_verdict(tmp_path, good(SIX_YEARS), _days(100, 5))
    assert (result.silver.changed_days, result.silver.stock_signal_days, result.silver.exceeds) == (5, 100, False)
    assert result.verdict == v.BASARILI


def test_silver_above_5_percent_gives_kararsiz(tmp_path: Path) -> None:
    result = stock_verdict(tmp_path, good(SIX_YEARS), _days(100, 5, changed_without_signal=1))
    assert (result.silver.changed_days, result.silver.exceeds) == (6, True)
    assert result.verdict == v.KARARSIZ


def test_silver_rule_keeps_yetersiz(tmp_path: Path) -> None:
    assert stock_verdict(tmp_path, good(SIX_YEARS[:10]), _days(10, 10)).verdict == v.YETERSIZ


# --- dosya -------------------------------------------------------------------------------


def test_verdict_json_is_deterministic_lf_and_has_parameters(tmp_path: Path) -> None:
    write_units(tmp_path, good(SIX_YEARS))
    _a, first = v.compute(tmp_path)
    _b, second = v.compute(tmp_path)
    assert first == second and "\r" not in first and first.endswith("\n")
    document = json.loads(first)
    assert document["parameters"]["bootstrap_seed"] == 20261224
    assert document["parameters"]["min_results"] == 50
    assert document["classes"]["stock"]["verdict"] == v.BASARILI
