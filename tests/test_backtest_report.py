"""F3-e rapor: 10 satırlık düz özet, tablolar, bilinen yanlılıklar; kural bazında başarı yok."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from src.backtest import report as r
from src.backtest import verdict as v
from src.backtest.bundle import BundleError
from src.config import DEFAULT_RULE_WEIGHTS, RULE_LABELS_TR
from tests.test_backtest_verdict import SIX_YEARS, S, by_year, days, good, write_units


@pytest.fixture(autouse=True)
def _no_run_kind(monkeypatch) -> None:
    monkeypatch.delenv("TUR", raising=False)


def _manifest(folder: Path, mode: str | None) -> None:
    data = None if mode is None else {"mode": mode}
    (folder / "run_manifest.json").write_text(json.dumps({"data": data}), encoding="utf-8")


def _units(tmp_path: Path, stock: list[S], crypto: list[S], mode: str | None = "gercek",
           stock_days: list[dict] | None = None) -> Path:
    folder = write_units(tmp_path, stock, crypto, stock_days=stock_days)
    _verdicts, text = v.compute(folder)
    (folder / "verdict.json").write_bytes(text.encode("utf-8"))
    _manifest(folder, mode)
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


# --- F3-e2: rapor türü (prova / gerçek) ----------------------------------------------------


def _write(folder: Path, out: Path) -> str:
    return r.write_report(folder, None, out, summary=False)


def test_prova_report_says_so_in_the_title_and_right_above_the_summary(tmp_path: Path) -> None:
    stock, crypto = CASES["kararsiz/yetersiz"]
    text = _write(_units(tmp_path, stock, crypto, mode="prova"), tmp_path / "out")
    lines = text.split("\n")
    assert lines[0] == f"# {r.PROVA_BANNER} · {r.TITLE}"
    assert r.PROVA_BANNER == "PROVA - sentetik veri, sonuçların anlamı yok"
    first = lines.index("1. " + r.plain_summary({x.asset_type: x for x in r.check_verdict(tmp_path)})[0])
    assert lines[first - 2] == f"**{r.PROVA_BANNER}**" and lines[first - 1] == ""
    assert sum(1 for line in lines[first:first + 10] if line[:3].rstrip(". ").isdigit()) == 10


def test_real_report_has_no_prova_text(tmp_path: Path) -> None:
    stock, crypto = CASES["kararsiz/yetersiz"]
    text = _write(_units(tmp_path, stock, crypto, mode="gercek"), tmp_path / "out")
    assert text.startswith(f"# {r.TITLE}\n\n## Özet\n\n1. ")
    assert "PROVA" not in text and "sentetik" not in text


@pytest.mark.parametrize("manifest", [None, "no-data", "bozuk", "bilinmeyen"])
def test_undetermined_kind_writes_no_report(tmp_path: Path, manifest: str | None) -> None:
    stock, crypto = CASES["kararsiz/yetersiz"]
    folder = _units(tmp_path, stock, crypto)
    path = folder / "run_manifest.json"
    if manifest is None:
        path.unlink()
    elif manifest == "no-data":
        _manifest(folder, None)
    elif manifest == "bozuk":
        path.write_text("{", encoding="utf-8")
    else:
        _manifest(folder, "deneme")
    with pytest.raises(BundleError, match="belirlenemedi"):
        _write(folder, tmp_path / "out")
    assert not (tmp_path / "out" / "report.md").exists()
    with pytest.raises(BundleError, match="belirlenemedi"):
        r.render(folder, None, r.check_verdict(folder), "")


@pytest.mark.parametrize(("tur", "mode", "ok"), [
    ("prova", "prova", True), ("gercek", "gercek", True), ("rapor", "gercek", True),
    ("prova", "gercek", False), ("gercek", "prova", False), ("rapor", "prova", False), ("baska", "gercek", False),
])
def test_report_kind_must_match_the_run_kind(tmp_path: Path, monkeypatch, tur: str, mode: str, ok: bool) -> None:
    stock, crypto = CASES["kararsiz/yetersiz"]
    folder = _units(tmp_path, stock, crypto, mode=mode)
    monkeypatch.setenv("TUR", tur)
    if ok:
        assert ("PROVA" in _write(folder, tmp_path / "out")) == (mode == "prova")
    else:
        with pytest.raises(BundleError, match="uyuşmuyor"):
            _write(folder, tmp_path / "out")
        assert not (tmp_path / "out" / "report.md").exists()


# --- F3-e2: açıkça kötü hangi ölçütten ----------------------------------------------------


@pytest.mark.parametrize(("rnd", "dep", "expected"), [
    ("1", "-1", "kurallar geçmişte rastgele seçimden açıkça kötüydü"),
    ("-1", "1", "kurallar geçmişte mevduattan açıkça kötüydü"),
    ("1", "1", "kurallar geçmişte hem rastgele seçimden hem mevduattan açıkça kötüydü"),
])
def test_acikca_kotu_names_its_measure(tmp_path: Path, rnd: str, dep: str, expected: str) -> None:
    folder = _units(tmp_path, good(SIX_YEARS, net="0", rnd=rnd, dep=dep), [])
    verdicts = {x.asset_type: x for x in r.check_verdict(folder)}
    assert verdicts["stock"].verdict == v.ACIKCA_KOTU
    line = r.plain_summary(verdicts)[1]
    assert line == f"Hisse sonucu: açıkça kötü ({expected})."
    assert "%" not in line


# --- F3-e2: okunur adlar ------------------------------------------------------------------


def test_tables_use_readable_names_and_verdict_json_keeps_internal_ones(tmp_path: Path) -> None:
    stock = good(SIX_YEARS, dep_alt="2")  # ana başarılı; stopaj %0'da mevduat farkı 0 → kararsız
    folder = _units(tmp_path, stock, [])
    verdict = next(x for x in r.check_verdict(folder) if x.asset_type == "stock")
    assert verdict.main.verdict == v.BASARILI and verdict.verdict == v.KARARSIZ
    assert "ana hükümden farklı hüküm veren duyarlılık: stopaj_0" in verdict.reasons
    text = _write(folder, tmp_path / "out")
    assert "- ana hükümden farklı hüküm veren duyarlılık: mevduat stopajı %0" in text
    body = text[: text.index("## Bilinen yanlılıklar")]
    for internal in ("stopaj_0", "sicrama_10_5", "haftalik", "aylik", "| ana |"):
        assert internal not in body
    assert "| Ana hesap |" in body
    assert "| Duyarlılık: mevduat stopajı %0 |" in body
    assert "| Duyarlılık: %10,5 üstü günlük sıçrama çıkarıldı |" in body
    assert "haftalık |" in body or "aylık |" in body
    stored = (folder / "verdict.json").read_text(encoding="utf-8")
    assert '"stopaj_0"' in stored and '"sicrama_10_5"' in stored
    assert '"haftalik"' in stored or '"aylik"' in stored


# --- F3-e2: gümüşte rastgele kıyası -------------------------------------------------------


def _silver(dates: list[date]) -> list[S]:
    return [S(day, net="1", rnd="1", dep="0", asset_type="commodity", period="bilgi") for day in dates]


def test_silver_tables_say_random_comparison_does_not_apply(tmp_path: Path) -> None:
    stock = good(SIX_YEARS) + _silver(SIX_YEARS[:12])
    text = _write(_units(tmp_path, stock, []), tmp_path / "out")
    silver = text[text.index("### Gümüş"): text.index("### BIST bilgi birimi")]
    rows = [line for line in silver.split("\n") if line.startswith("| 20") or line.startswith("| Toplam")]
    assert rows and all(line.split(" | ")[6] == "uygulanmaz" for line in rows)
    assert r.SILVER_RANDOM_NOTE in silver
    stock_table = text[text.index("### Hisse, hüküm dönemi"): text.index("### Kripto, hüküm dönemi")]
    assert "uygulanmaz" not in stock_table


# --- F3-e2: provada hep 0 kalan yollar, sıfırdan büyük örnekle uçtan uca ------------------


def test_nonzero_paths_flow_from_csv_through_verdict_into_the_report(tmp_path: Path) -> None:
    """Sıçrama, bütçe/lot düşen, ölçülemeyen, rastgele ortalaması olmayan, gümüş kesim payı."""
    dates = by_year({2021: 12, 2022: 12, 2023: 12, 2024: 12, 2025: 12})  # 60 resmi sonuç
    stock = good(dates)
    stock[0].change, stock[1].change, stock[2].change = "12", "11.0001", "10.5"  # 2 çıkar, tam 10,5 kalır
    stock[10].rnd = None  # rastgele ortalaması yok
    stock[11].rnd = None
    stock += [S(date(2023, 6, 6), measurable=False), S(date(2024, 6, 4), measurable=False)]  # ölçülemeyen
    stock += _silver(dates[:12])
    day_rows = [{"unit": "bist_hukum", "decision_day": d.isoformat(), "asset_type": "stock", "signals": "1",
                 "dropped": "0", "silver_cut_changed": "0"} for d in dates]
    day_rows[3]["dropped"] = "3"
    day_rows[40]["dropped"] = "1"
    day_rows[5]["silver_cut_changed"] = "1"
    day_rows[50]["silver_cut_changed"] = "1"
    folder = _units(tmp_path, stock, [], stock_days=day_rows)

    verdict = next(x for x in r.check_verdict(folder) if x.asset_type == "stock")
    jumps = next(s for s in verdict.sensitivities if s.name == "sicrama_10_5")
    assert verdict.main.results == 60 and verdict.main.random.n == 58 and verdict.main.random_dropped == 2
    assert jumps.results == 58 and jumps.random.n == 56
    assert (verdict.silver.changed_days, verdict.silver.stock_signal_days) == (2, 60)
    assert not verdict.silver.exceeds

    text = _write(folder, tmp_path / "out")
    assert "Resmi sonuç 60; rastgele ortalaması olmadığı için rastgele ölçütünden düşen 2" in text
    assert "Sıçrama duyarlılığında çıkarılan resmi sonuç: 2 (kalan 58)." in text
    assert "| Duyarlılık: %10,5 üstü günlük sıçrama çıkarıldı | başarılı | rastgele | 56 |" in text
    assert "değiştirdiği gün: 2; hisse sinyali çıkan gün: 60; pay %3,33 (%5 sınırını aşmıyor)" in text
    table = text[text.index("### Hisse, hüküm dönemi"): text.index("### Kripto, hüküm dönemi")]
    total = next(line for line in table.split("\n") if line.startswith("| Toplam |")).split(" | ")
    # sinyal, bütçe/lot düşen, ölçülemeyen ... rastgele ölçütü n, rastgele ortalaması yok
    assert total[1:4] == ["62", "4", "2"]
    assert total[-2:] == ["58", "2 |"]
    row_2021 = next(line for line in table.split("\n") if line.startswith("| 2021 |")).split(" | ")
    assert row_2021[2] == "3"
