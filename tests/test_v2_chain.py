"""v2 zincir testi: tek sentetik senaryo motor → diske yazılan signals.csv → gerçek komutların
okuma yolu → hüküm → rapor metninden geçer (yalnız sentetik veri; gerçek paket açılmaz,
frozen.json oluşturulmaz).

Neden: motor (test_v2_engine), hüküm (test_v2_verdict) ve rapor (test_v2_report_e2e) ayrı ayrı
sınanıyordu; bir sütunun CSV'ye yanlış adla yazılması, hükmün B1'i ana yerine okuması, raporun
kırılma sayısını yanlış yazması ya da rastgele seçimde kırılma dışlamasının kapanması her
parçanın kendi testinde görünmeyebilirdi. Burada aynı sayılar zincirin her halkasında aranır.

Yol gerçek komutlarınki: run.run_units (paket okuma yerine sentetik piyasa verilir; motor ve
output.write_result aynı), run.verdict_text (report.read_units + verdict.compute), kayıtlı
verdict.json, run.write_report (CSV'den yeniden hesap, bayt eşitliği, report.md).

Beklenen sayılar motorun çıktısından kopyalanmaz: tests/v2_reference.py'deki yavaş ikinci
hesaptan (motorun ve canlı ölçümün yardımcılarını kullanmaz) ve elle hesaptan gelir. Rapor
sayıları K1 bölümünün ilgili satırında aranır.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest
from src.backtest.output import read_rows
from src.backtest.v2 import engine, run, verdict
from src.backtest.v2.synth_v2 import SIZES, Size
from tests import v2_reference as ref
from tests.test_v2_engine import synth_case

SIZE = SIZES["kucuk"]  # rapor komutu boyutu verdict.json'dan okur: 20 tekrar, 500 bootstrap
UNIT = "K1_hukum"
START, END = date(2024, 3, 1), date(2024, 5, 31)
UNITS = (
    engine.Unit("K1_hukum", "K1", "hukum", START, END),
    engine.Unit("K1_tekrar", "K1", "tekrar", date(2024, 1, 1), date(2024, 2, 29)),
    engine.Unit("K2_hukum", "K2", "hukum", START, END),
    engine.Unit("K2_tekrar", "K2", "tekrar", date(2024, 1, 1), date(2024, 2, 29)),
    engine.Unit("K3_hukum", "K3", "hukum", START, date(2024, 5, 15)),
    engine.Unit("K3_tekrar", "K3", "tekrar", date(2024, 1, 1), date(2024, 2, 29)),
)
D3_ROW = "D3 %10,5 sıçrama dışlaması (veto)"
B1_ROW = "B1 kırılmalar dahil (yalnız bilgi)"
MAIN_ROW = "Ana hesap"


def _num(value: Decimal) -> str:
    """Raporun 3 haneli işaretli gösterimi, elle."""
    return f"{float(value):+.3f}".replace(".", ",")


def _mean(values: list[Decimal]) -> Decimal:
    return sum(values, Decimal(0)) / len(values)


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    assets, series, rates, _units = synth_case()
    hukum = tmp_path_factory.mktemp("zincir") / "hukum"
    captured: dict = {}
    real_run = engine.Engine.run

    def capture(self):
        captured["result"] = real_run(self)
        return captured["result"]

    size = Size(SIZE.name, len(assets), SIZE.draws, SIZE.n_boot, UNITS)
    with pytest.MonkeyPatch.context() as mp:
        # Paket okuma yerine sentetik piyasa; gerisi run_units'in kendisi.
        mp.setattr(run, "load", lambda kind, data, expected: (assets, series, rates, "sentetik"))
        mp.setattr(engine.Engine, "run", capture)
        units_dir = run.run_units(run.PROVA, Path("yok"), {}, size, hukum)
    (hukum / "verdict.json").write_bytes(run.verdict_text(units_dir, run.PROVA, SIZE).encode("utf-8"))
    report_dir = hukum.parent / "rapor"
    run.write_report(hukum, report_dir, expected_kind=run.PROVA, summary=False)

    result = captured["result"]
    unit = next(u for u in UNITS if u.name == UNIT)
    expected = ref.expected(result.decisions, series, rates, unit=UNIT, candidate="K1", start=unit.start,
                            end=unit.end, draws=SIZE.draws, prefix=engine.PREFIX)
    rows = {(date.fromisoformat(r["decision_day"]), r["symbol"]): r for r in read_rows(units_dir / UNIT / "signals.csv")}
    document = json.loads((hukum / "verdict.json").read_text(encoding="utf-8"))
    stats, decisions = run.computed_verdict(units_dir, run.PROVA, SIZE)[1:3]
    text = (report_dir / "report.md").read_text(encoding="utf-8")
    return {"result": result, "expected": expected, "rows": rows, "document": document, "stats": stats,
            "decisions": decisions, "text": text, "units": units_dir}


def _section(text: str, candidate: str) -> list[str]:
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith(f"## {candidate}:"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return lines[start:end]


def _table_row(section: list[str], label: str) -> list[str]:
    found = [line for line in section if line.startswith(f"| {label} |")]
    assert len(found) == 1, label
    return [cell.strip() for cell in found[0].strip("|").split("|")]


def _only(section: list[str], prefix: str) -> str:
    found = [line for line in section if line.startswith(prefix)]
    assert len(found) == 1, prefix
    return found[0]


# --- beklenen (yavaş referans ve elle) -----------------------------------------------------------


def _expected_counts(expected: dict) -> dict:
    status = [w["status"] for w in expected.values()]
    broken, results = status.count("kirilma"), status.count("sonuc")
    return {"broken": broken, "measurable": broken + results, "unmeasurable": status.count("olculemez"),
            "dropped": status.count("dusen"), "results": results}


def _expected_variant(expected: dict, variant: str) -> tuple[int, Decimal]:
    """(dahil, rastgele farkı nokta tahmini) yavaş referanstan."""
    included = [w for w in expected.values() if w["status"] != "dusen" and w[variant]["included"]]
    diffs = [w[variant]["random_diff"] for w in included if w[variant]["random_diff"] is not None]
    return len(included), _mean(diffs)


# --- a) tutma kırılması ---------------------------------------------------------------------------


def test_a_break_count_and_share_same_in_engine_csv_verdict_report(chain):
    want = _expected_counts(chain["expected"])
    broken, measurable = want["broken"], want["measurable"]
    assert broken > 0 and measurable > 0
    share = Fraction(broken, measurable)

    # motor
    counts = chain["result"].units[UNIT].counts
    assert (counts["kirilma"], counts["olculebilir"]) == (broken, measurable)
    assert Decimal(counts["kirilma_payi"]) == Decimal(broken) / Decimal(measurable)
    # diske yazılan CSV ve manifest
    csv_status = [r["status"] for r in chain["rows"].values()]
    assert csv_status.count("kirilma") == broken
    assert csv_status.count("kirilma") + csv_status.count("sonuc") == measurable
    for key, w in chain["expected"].items():
        assert chain["rows"][key]["status"] == w["status"], key
    manifest = json.loads((chain["units"] / UNIT / "manifest.json").read_text(encoding="utf-8"))
    assert (manifest["counts"]["kirilma"], manifest["counts"]["olculebilir"]) == (broken, measurable)
    # hüküm (bellek ve verdict.json)
    c = chain["stats"]["K1"].counts
    assert (c.broken, c.measurable, c.break_share) == (broken, measurable, share)
    doc = chain["document"]["candidates"]["K1"]["counts"]
    assert (doc["kirilma"], doc["olculebilir"]) == (broken, measurable)
    assert doc["kirilma_payi"] == f"{float(share):.6f}"
    # rapor: K1 bölümünün sayım satırları
    section = _section(chain["text"], "K1")
    assert _only(section, "- Ölçülemeyen ") == (
        f"- Ölçülemeyen {want['unmeasurable']}; ölçülebilir {measurable}; tutma kırılmasıyla çıkan {broken}.")
    pct = f"{float(share * 100):.1f}".replace(".", ",")
    flag = "AŞIYOR" if share > Fraction(5, 100) else "aşmıyor"
    assert _only(section, "- Kırılma payı ") == f"- Kırılma payı %{pct} ({broken}/{measurable}; sınır %5, {flag})."


# --- b) D3, c) B1 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("variant", "label"), [("D3", D3_ROW), ("B1", B1_ROW)])
def test_bc_variant_differs_from_main_in_csv_verdict_and_report(chain, variant, label):
    main_n, main_mean = _expected_variant(chain["expected"], "ana")
    n, mean = _expected_variant(chain["expected"], variant)
    assert n > 0 and main_n > 0 and n != main_n
    assert _num(mean) != _num(main_mean)

    # CSV: her satırda varyant sütunları referansla aynı
    for key, w in chain["expected"].items():
        row = chain["rows"][key]
        if w["status"] == "dusen":
            continue
        assert row[f"{variant}_included"] == ("1" if w[variant]["included"] else "0"), key
        diff = w[variant]["random_diff"]
        assert row[f"{variant}_random_diff"] == ("" if diff is None else format(diff, "f")), key
    # hüküm
    v = chain["stats"]["K1"].variants[variant]
    assert v.included == n
    assert abs(Decimal(repr(v.random.mean)) - mean) < Decimal("1e-9")
    d = chain["document"]["candidates"]["K1"]["variants"][variant]
    assert d["included"] == n and d["random"]["mean"] == f"{float(mean):.6f}"
    # rapor: duyarlılık tablosunun kendi satırı
    section = _section(chain["text"], "K1")
    cells = _table_row(section, label)
    assert cells[1] == str(n) and cells[2] == _num(mean)
    main_cells = _table_row(section, MAIN_ROW)
    assert main_cells[1] == str(main_n) and main_cells[2] == _num(main_mean)


# --- d) rastgele seçimde kırılma ------------------------------------------------------------------


def test_d_random_break_separates_main_and_b1_random_means_in_csv(chain):
    differing = 0
    for key, w in chain["expected"].items():
        if w["status"] != "sonuc":
            continue
        ana, b1 = w["ana"], w["B1"]
        if ana["random_mean"] is None or b1["random_mean"] is None or ana["random_mean"] == b1["random_mean"]:
            continue
        differing += 1
        row = chain["rows"][key]
        net = w["result"]["net"]
        assert row["ana_random_mean_pct"] == format(ana["random_mean"], "f"), key
        assert row["B1_random_mean_pct"] == format(b1["random_mean"], "f"), key
        assert row["ana_random_mean_pct"] != row["B1_random_mean_pct"]
        assert Decimal(row["ana_random_diff"]) == net - ana["random_mean"], key
        assert Decimal(row["B1_random_diff"]) == net - b1["random_mean"], key
    assert differing > 0
    # Farkın sebebi rastgele havuzda %20'yi aşan pozisyon (yavaş referansla, elle): o günlerde
    # rastgelenin seçtiği en az bir pozisyon kırılmayla çıkar.
    days = {day for (day, _s), w in chain["expected"].items()
            if w["status"] == "sonuc" and w["ana"]["random_mean"] != w["B1"]["random_mean"]}
    randoms = read_rows(chain["units"] / UNIT / "randoms.csv")
    broken_picked = {date.fromisoformat(r["day"]) for r in randoms
                     if r["max_daily_close_change_pct"] and Decimal(r["max_daily_close_change_pct"]) > 20
                     and int(r["times_picked"]) > 0}
    assert days <= broken_picked


# --- 3) kırılma payı > %5 → KARARSIZ (veri) -------------------------------------------------------


def test_break_share_over_five_percent_gives_inconclusive_data_with_reason(chain):
    want = _expected_counts(chain["expected"])
    broken, measurable = want["broken"], want["measurable"]
    assert broken * 100 > 5 * measurable  # senaryo %5'i aşıyor (elle)
    reason = f"kırılma payı %5'i aşıyor ({broken}/{measurable})"

    decision = chain["decisions"][0]
    assert decision.candidate == "K1" and decision.verdict == verdict.KARARSIZ_VERI
    assert reason in decision.reasons
    doc = chain["document"]["candidates"]["K1"]
    assert doc["verdict"] == "KARARSIZ (veri)" and reason in doc["reasons"]
    assert doc["counts"]["kirilma_payi_asar"] is True

    section = _section(chain["text"], "K1")
    assert _only(section, "Hüküm: ").startswith("Hüküm: **KARARSIZ (veri)**")
    assert f"- {reason}" in section
    summary = [line for line in chain["text"].split("\n") if line.startswith("- K1: ")]
    assert len(summary) == 1 and summary[0].startswith("- K1: **KARARSIZ (veri)**")
