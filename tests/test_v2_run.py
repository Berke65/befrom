"""v2 koşu komutları (src/backtest/v2/run.py; docs/BACKTEST_V2.md §11, §14). Yalnız sentetik veri.

- PROVA uçtan uca: sentetik paket → doğrulama → motor → bootstrap → hüküm → rapor; aynı girdiyle
  iki koşu bayt bayt aynı çıktı; her çıktıda PROVA yazar.
- PROVA gerçek pakete, gerçek kayda ve kilide hiç dokunmaz (dosya açılışları denetlenir).
- GERÇEK yolu yanlış girdiyle başlamaz (ön kayıt, kip, boyut, beklenen belge).
- Rapor: hüküm CSV'lerden yeniden hesaplanır, kayıtlı verdict.json ile bayt bayt aynı olmalı.
- Yarıda düşen koşu: logda yalnız aşama, sınıf ve konum; sayı, sembol ve getiri yok; çıktı yok.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from src.backtest.v2 import lock_v2, run

ROOT = Path(__file__).resolve().parents[1]

# Kodun okuduğu koşu ortamı. CI'da doludur, yerelde boş: testler ikisinde de aynı sonucu vermeli.
_RUN_ENV = ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_SHA", "GITHUB_STEP_SUMMARY")


@pytest.fixture(autouse=True, scope="module")
def _fixed_run_environment():
    """Modül boyunca GITHUB_* boş: CI'daki gerçek koşu bilgisi kayıtlara ve beklentilere sızmaz."""
    with pytest.MonkeyPatch.context() as mp:
        for name in _RUN_ENV:
            mp.delenv(name, raising=False)
        yield


def cli(*args: str) -> int:
    return run.main([str(a) for a in args])


def files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def prova(root: Path) -> dict[str, Path]:
    d, a, h, r = root / "data", root / "attempt", root / "hukum_out", root / "rapor_out"
    assert cli("prova-data", "--size", "kucuk", "--out", d) == 0
    assert cli("attempt", "--kind", "prova", "--data", d / "bundle", "--expect", d / "expect.json", "--out", a) == 0
    assert cli("units", "--kind", "prova", "--size", "kucuk", "--data", d / "bundle", "--expect",
               d / "expect.json", "--out", h) == 0
    assert cli("verdict", "--kind", "prova", "--size", "kucuk", "--units", h / "units", "--attempt",
               a / "attempt.json", "--data", d / "bundle", "--out", h) == 0
    hukum_in = root / "hukum_in" / "prova-v2-hukum-a1"  # download-artifact düzeni: tek alt klasör
    shutil.copytree(h, hukum_in)
    assert cli("report", "--kind", "prova", "--hukum", root / "hukum_in", "--out", r) == 0
    return {"data": d, "attempt": a, "hukum": h, "rapor": r}


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    first = prova(tmp_path_factory.mktemp("bir"))
    second = prova(tmp_path_factory.mktemp("iki"))
    return first, second


def test_prova_end_to_end_twice_gives_byte_identical_outputs(two_runs):
    first, second = two_runs
    for key in first:
        assert files(first[key]) == files(second[key]), key
    units = first["hukum"] / "units"
    assert sorted(p.name for p in units.iterdir()) == [f"{c}_{p}" for c in ("K1", "K2", "K3")
                                                      for p in ("hukum", "tekrar")]
    verdict = json.loads((first["hukum"] / "verdict.json").read_text(encoding="utf-8"))
    assert set(verdict["candidates"]) == {"K1", "K2", "K3"}
    assert verdict["candidates"]["K1"]["verdict"] == "KARARSIZ (veri)"  # kısa birim: n < 300


def test_prova_is_written_everywhere(two_runs):
    out, _ = two_runs
    for folder in out.values():
        if folder.name != "attempt":
            assert (folder / run.MARKER).read_text(encoding="utf-8").startswith("PROVA")
    assert json.loads((out["attempt"] / "attempt.json").read_text(encoding="utf-8"))["kind"] == "prova"
    assert json.loads((out["hukum"] / "verdict.json").read_text(encoding="utf-8"))["kip"] == "PROVA"
    manifest = json.loads((out["hukum"] / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["kip"] == "PROVA" and manifest["data"]["mode"] == "prova"
    for unit in (out["hukum"] / "units").iterdir():
        assert json.loads((unit / "manifest.json").read_text(encoding="utf-8"))["kip"] == "PROVA"
    report = (out["rapor"] / "report.md").read_text(encoding="utf-8")
    assert report.startswith("# PROVA - sentetik veri, gerçek sonuç değil · ")
    assert "**PROVA - sentetik veri, gerçek sonuç değil**" in report
    expect = json.loads((out["data"] / "expect.json").read_text(encoding="utf-8"))
    assert expect["mode"] == "prova" and expect["bundle_sha256"] != lock_v2.BUNDLE_SHA


def test_prova_log_lines_all_say_prova(tmp_path, capfd):
    d = tmp_path / "d"
    assert cli("prova-data", "--size", "kucuk", "--out", d) == 0
    assert cli("attempt", "--kind", "prova", "--data", d / "bundle", "--expect", d / "expect.json",
               "--out", tmp_path / "a") == 0
    captured = capfd.readouterr()
    lines = [line for line in (captured.out + captured.err).splitlines() if line.strip()]
    assert lines and all(line.startswith("PROVA · ") for line in lines), lines


def test_prova_attempt_record_carries_the_fingerprint(two_runs):
    out, _ = two_runs
    record = json.loads((out["attempt"] / "attempt.json").read_text(encoding="utf-8"))
    assert record["fingerprint"] == run.fingerprint()
    assert record["params_sha256"] == run.parameters_sha()


# --- PROVA gerçeğe dokunmaz ----------------------------------------------------------------


_REAL = ("backtest/v2/frozen.json", "backtest/v2/LOCK.json", "backtest/v2/fixes.json", "backtest/frozen.json",
         "backtest/LOCK.json", "backtest-frozen")


def test_prova_never_opens_the_real_package_record_or_lock(tmp_path, monkeypatch):
    """Sahte gerçek kayıt, kilit ve v1 dosyaları VARKEN prova hiçbirini açmaz ve değiştirmez.
    (Depoda backtest/v2/frozen.json henüz yok; açma denemesi ancak dosya varken görünür.)"""
    here = tmp_path / "repo"
    for name in ("backtest/v2/frozen.json", "backtest/v2/LOCK.json", "backtest/v2/fixes.json"):
        (here / name).parent.mkdir(parents=True, exist_ok=True)
        (here / name).write_text('{"sahte": true}', encoding="utf-8")
    for name in ("backtest/frozen.json", "backtest/LOCK.json"):
        shutil.copy(ROOT / name, here / name)
    (here / "data/bundle").mkdir(parents=True)
    (here / "data/bundle/data_manifest.json").write_text('{"mode": "gercek"}', encoding="utf-8")  # sahte gerçek paket
    before = files(here)
    opened: list[str] = []
    watching = [True]

    def hook(event, args):
        if watching[0] and event == "open" and isinstance(args[0], (str, bytes, Path)):
            opened.append(str(args[0]).replace("\\", "/"))

    monkeypatch.chdir(here)
    sys.addaudithook(hook)
    try:
        prova(tmp_path / "out")
    finally:
        watching[0] = False
    touched = [p for p in opened if any(name in p for name in _REAL) or "repo/data/" in p
               or p.startswith("data/") or p.startswith("backtest")]
    assert touched == []
    assert files(here) == before


def test_prova_refuses_the_real_record_or_a_real_bundle(tmp_path, monkeypatch, capfd):
    d = tmp_path / "d"
    assert cli("prova-data", "--size", "kucuk", "--out", d) == 0
    monkeypatch.chdir(tmp_path)
    (tmp_path / "backtest/v2").mkdir(parents=True)
    real = lock_v2.build_record(json.loads((ROOT / lock_v2.V1_FROZEN_FILE).read_text(encoding="utf-8")),
                                doc_blob="d" * 40, params_sha256="p" * 64, fingerprint="r" * 64)
    (tmp_path / lock_v2.FROZEN_FILE).write_text(json.dumps(real), encoding="utf-8")
    assert cli("attempt", "--kind", "prova", "--data", d / "bundle", "--expect", lock_v2.FROZEN_FILE,
               "--out", tmp_path / "a") == 2
    assert "prova gerçek kayda (backtest/v2/frozen.json) bakmaz" in capfd.readouterr().err
    other = tmp_path / "gercek.json"
    other.write_text(json.dumps(real), encoding="utf-8")
    assert cli("units", "--kind", "prova", "--data", d / "bundle", "--expect", other, "--out", tmp_path / "h") == 2
    assert "prova yalnız sentetik paketle çalışır" in capfd.readouterr().err
    assert not (tmp_path / "h").exists() and not (tmp_path / "a").exists()


# --- GERÇEK yolu yanlış girdiyle başlamaz ---------------------------------------------------


@pytest.fixture
def real_record_here(tmp_path, monkeypatch):
    d = tmp_path / "d"
    assert cli("prova-data", "--size", "kucuk", "--out", d) == 0
    monkeypatch.chdir(tmp_path)
    (tmp_path / "backtest/v2").mkdir(parents=True)
    real = lock_v2.build_record(json.loads((ROOT / lock_v2.V1_FROZEN_FILE).read_text(encoding="utf-8")),
                                doc_blob="d" * 40, params_sha256="p" * 64, fingerprint="r" * 64)
    (tmp_path / lock_v2.FROZEN_FILE).write_text(json.dumps(real), encoding="utf-8")
    return d


def test_real_attempt_needs_the_lock_pre_record(real_record_here, tmp_path, capfd):
    d = real_record_here
    assert cli("attempt", "--kind", "gercek", "--data", d / "bundle", "--out", tmp_path / "a") == 2
    assert "ön kaydı (--pre) gerekli" in capfd.readouterr().err


def test_real_path_refuses_a_synthetic_bundle(real_record_here, tmp_path, capfd):
    d = real_record_here
    pre = tmp_path / "pre.json"
    pre.write_text("{}", encoding="utf-8")
    assert cli("attempt", "--kind", "gercek", "--data", d / "bundle", "--pre", pre, "--out", tmp_path / "a") == 2
    assert "paket kipi (prova) koşu kipiyle (gercek) aynı değil" in capfd.readouterr().err
    assert cli("units", "--kind", "gercek", "--data", d / "bundle", "--out", tmp_path / "h") == 2
    assert not (tmp_path / "h").exists()


@pytest.mark.parametrize(("args", "message"), [
    (("--size", "kucuk"), "gerçek koşunun boyutu değiştirilemez"),
    (("--expect", "baska.json"), "yalnız backtest/v2/frozen.json ile doğrulanır"),
])
def test_real_units_refuse_another_size_or_record(real_record_here, tmp_path, capfd, args, message):
    d = real_record_here
    assert cli("units", "--kind", "gercek", *args, "--data", d / "bundle", "--out", tmp_path / "h") == 2
    assert message in capfd.readouterr().err


def test_real_record_missing_stops_before_the_package(tmp_path, monkeypatch, capfd):
    monkeypatch.chdir(tmp_path)
    assert cli("units", "--kind", "gercek", "--data", tmp_path / "yok", "--out", tmp_path / "h") == 2
    assert "backtest/v2/frozen.json yok" in capfd.readouterr().err


def test_real_record_bad_bundle_digest_is_refused(real_record_here, capfd):
    real = json.loads(Path(lock_v2.FROZEN_FILE).read_text(encoding="utf-8"))
    real["bundle_sha256"] = "0" * 64
    Path(lock_v2.FROZEN_FILE).write_text(json.dumps(real), encoding="utf-8")
    assert cli("units", "--kind", "gercek", "--data", "x", "--out", "h") == 2
    assert "frozen.json gerçek v2 kaydı değil" in capfd.readouterr().err


def test_attempt_refuses_a_pre_record_that_does_not_match(tmp_path, capfd):
    d = tmp_path / "d"
    assert cli("prova-data", "--size", "kucuk", "--out", d) == 0
    pre = tmp_path / "pre.json"
    pre.write_text(json.dumps({"kind": "prova", "run_id": None, "run_attempt": None, "commit": run.commit(),
                               "data_sha256": "0" * 64, "params_sha256": run.parameters_sha()}), encoding="utf-8")
    assert cli("attempt", "--kind", "prova", "--data", d / "bundle", "--expect", d / "expect.json", "--pre", pre,
               "--out", tmp_path / "a") == 2
    assert "ön kayıt ile doğrulanan paket uyuşmuyor (data_sha256)" in capfd.readouterr().err


def test_attempt_refuses_a_pre_record_from_another_run(tmp_path, monkeypatch, capfd):
    """Paket aynı, koşu başka: ön kayıt bu koşunun GITHUB_RUN_ID'sini taşımalı."""
    d = tmp_path / "d"
    assert cli("prova-data", "--size", "kucuk", "--out", d) == 0
    monkeypatch.setenv("GITHUB_RUN_ID", "111")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    assert cli("attempt", "--kind", "prova", "--data", d / "bundle", "--expect", d / "expect.json",
               "--out", tmp_path / "a") == 0
    record = json.loads((tmp_path / "a" / "attempt.json").read_text(encoding="utf-8"))
    assert (record["run_id"], record["run_attempt"]) == (111, 1)
    pre = tmp_path / "pre.json"
    pre.write_text(json.dumps(record), encoding="utf-8")
    assert cli("attempt", "--kind", "prova", "--data", d / "bundle", "--expect", d / "expect.json", "--pre", pre,
               "--out", tmp_path / "b") == 0
    pre.write_text(json.dumps({**record, "run_id": 222}), encoding="utf-8")
    capfd.readouterr()
    assert cli("attempt", "--kind", "prova", "--data", d / "bundle", "--expect", d / "expect.json", "--pre", pre,
               "--out", tmp_path / "c") == 2
    assert "ön kayıt ile doğrulanan paket uyuşmuyor (run_id)" in capfd.readouterr().err


def test_tampered_bundle_file_is_refused_before_the_engine(tmp_path, capfd):
    d = tmp_path / "d"
    assert cli("prova-data", "--size", "kucuk", "--out", d) == 0
    target = d / "bundle/series/V003.IS.csv"
    target.write_bytes(target.read_bytes() + b"\n")
    assert cli("units", "--kind", "prova", "--size", "kucuk", "--data", d / "bundle", "--expect",
               d / "expect.json", "--out", tmp_path / "h") == 2
    assert "dosya özeti uyuşmuyor: series/V003.IS.csv" in capfd.readouterr().err
    assert not (tmp_path / "h").exists()


# --- rapor ---------------------------------------------------------------------------------


def test_report_refuses_a_verdict_that_does_not_recompute(two_runs, tmp_path, capfd):
    source = two_runs[0]["hukum"]
    copy = tmp_path / "h"
    shutil.copytree(source, copy)
    text = (copy / "verdict.json").read_text(encoding="utf-8")
    (copy / "verdict.json").write_bytes(text.replace('"KARARSIZ (veri)"', '"GEÇTİ"', 1).encode("utf-8"))
    assert cli("report", "--kind", "prova", "--hukum", copy, "--out", tmp_path / "r") == 2
    assert "kayıtlı verdict.json ile aynı değil" in capfd.readouterr().err
    assert not (tmp_path / "r" / "report.md").exists()


def test_report_refuses_a_signal_row_changed_after_the_verdict(two_runs, tmp_path, capfd):
    copy = tmp_path / "h"
    shutil.copytree(two_runs[0]["hukum"], copy)
    path = copy / "units/K1_hukum/signals.csv"
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    row = next(i for i, line in enumerate(lines) if ",sonuc," in line)
    lines.pop(row)
    path.write_text("".join(lines), encoding="utf-8")
    assert cli("report", "--kind", "prova", "--hukum", copy, "--out", tmp_path / "r") == 2
    assert "aynı değil" in capfd.readouterr().err


@pytest.mark.parametrize("kind", ["gercek", "rapor"])
def test_report_refuses_a_prova_verdict_in_a_real_run(two_runs, tmp_path, capfd, kind):
    assert cli("report", "--kind", kind, "--hukum", two_runs[0]["hukum"], "--out", tmp_path / "r") == 2
    assert "verdict.json kipi koşu kipiyle aynı değil" in capfd.readouterr().err


# --- parmak izi ve parametreler ------------------------------------------------------------


def test_fingerprint_is_stable_and_follows_the_rules(monkeypatch):
    from src.backtest.v2 import rules

    first = run.fingerprint()
    assert first == run.fingerprint() and re.fullmatch(r"[0-9a-f]{64}", first)
    monkeypatch.setattr(rules, "TOP_N", rules.TOP_N - 1)
    assert run.fingerprint() != first


def test_parameters_follow_the_preregistered_values(monkeypatch):
    from src.backtest.v2 import engine

    params = run.parameters()
    assert params["engine"]["draws"] == 1000 and params["engine"]["prefix"] == "befrom-v2-20261229"
    assert params["verdict"]["bootstrap_draws"] == 10000 and params["verdict"]["bootstrap_seed"] == 20261224
    assert params["data"] == {"source_run": 51931110484, "bundle_sha256": lock_v2.BUNDLE_SHA,
                              "cutoff": "2026-12-22", "files": 115}
    before = run.parameters_sha()
    monkeypatch.setattr(engine, "DRAWS", 999)
    assert run.parameters_sha() != before


# --- yarıda düşen koşu: sızıntı yok ---------------------------------------------------------


SECRET = "73.9141"


def _crash(tmp_path: Path, stage: str) -> tuple[subprocess.CompletedProcess, Path]:
    d = tmp_path / "d"
    if not d.exists():
        assert cli("prova-data", "--size", "kucuk", "--out", d) == 0
    h = tmp_path / "h"
    if stage == "units":
        patch = ("from src.backtest.v2 import measure\n"
                 "def boom(**kw):\n"
                 f"    print('V001.IS getiri {SECRET}'); import sys; print('{SECRET}', file=sys.stderr)\n"
                 f"    raise ValueError('V001.IS getiri {SECRET} aralık 1.25 2.50')\n"
                 "measure.measure_horizon = boom\n")
        args = ["units", "--kind", "prova", "--size", "kucuk", "--data", str(d / "bundle"), "--expect",
                str(d / "expect.json"), "--out", str(h)]
    elif stage == "verdict":
        assert cli("units", "--kind", "prova", "--size", "kucuk", "--data", d / "bundle", "--expect",
                   d / "expect.json", "--out", h) == 0
        patch = ("from src.backtest.v2 import bootstrap_v2\n"
                 "def boom(*a, **kw):\n"
                 f"    print('alt uç {SECRET}')\n"
                 f"    raise ZeroDivisionError('rastgele farkı {SECRET}')\n"
                 "bootstrap_v2.interval = boom\n")
        args = ["verdict", "--kind", "prova", "--size", "kucuk", "--units", str(h / "units"), "--out", str(h)]
    else:
        raise AssertionError(stage)
    # Ayrı süreç conftest'in sürüm sabitlemesini görmez: aynısı burada (CI kurulumu farklı olabilir).
    pins = ("from src.backtest.v2 import versions\n"
            "_pins = versions.pinned()\n"
            "versions.installed = lambda name: _pins.get(versions.normalized(name))\n")
    code = pins + patch + "from src.backtest.v2 import run\n" + f"raise SystemExit(run.main({args!r}))\n"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=600, cwd=ROOT)
    return result, h


@pytest.mark.parametrize(("stage", "error"), [("units", "ValueError"), ("verdict", "ZeroDivisionError")])
def test_crash_mid_run_leaks_no_number_and_writes_no_output(tmp_path, stage, error):
    result, h = _crash(tmp_path, stage)
    text = (result.stdout + result.stderr).decode("utf-8", errors="replace")
    assert result.returncode == 1, text
    assert SECRET not in text and "V001" not in text and "Traceback" not in text
    lines = [line for line in text.splitlines() if line.strip()]
    assert lines[0] == f"PROVA · aşama {stage}: başladı"
    assert re.fullmatch(rf"PROVA · DÜŞTÜ \(aşama {stage}\): HATA: {error} · \S+:\d+ \(\w+\)", lines[-1]), lines
    assert len(lines) == 2, lines
    without_place = re.sub(r"\S+:\d+ \(\w+\)", "", "\n".join(lines))
    assert not re.search(r"\d", without_place), without_place
    if stage == "units":
        assert not h.exists()
    else:
        assert not (h / "verdict.json").exists() and not (h / "run_manifest.json").exists()


# --- sonlu olmayan fiyat: motor çağrılmadan durur (D4b) ------------------------------------


def _bundle_with(tmp_path: Path, symbol: str, field: str, value: str) -> Path:
    """kucuk prova paketi; symbol'ün bir mumunda field = value. Özetler yeniden yazılır (doğrulama
    geçer), yalnız değer bozuk."""
    import dataclasses
    from decimal import Decimal

    from src.backtest.bundle import csv_text, expected_document, write_bundle
    from src.backtest.v2 import synth_v2

    size = synth_v2.SIZES["kucuk"]
    universe, series, rates = synth_v2.market(size.stocks, size.start, size.end)
    candles = series[symbol]
    candles[len(candles) // 2] = dataclasses.replace(candles[len(candles) // 2], **{field: Decimal(value)})
    d = tmp_path / "d"
    write_bundle(d / "bundle", mode="prova", cutoff=size.end, universe=universe, series=series, deposit=rates,
                 quality=csv_text(("symbol", "status"), [(u.symbol, "tamam") for u in universe]),
                 deposit_label="PROVA sentetik mevduat")
    (d / "expect.json").write_text(json.dumps(expected_document(d / "bundle", {"artifact": None, "size": "kucuk"})),
                                   encoding="utf-8")
    return d


@pytest.mark.parametrize(("symbol", "field", "value"), [
    ("V003.IS", "close", "NaN"), ("V003.IS", "open", "NaN"), ("V007.IS", "low", "NaN"),
    ("V001.IS", "high", "Infinity"), ("XU100.IS", "close", "NaN"), ("XU100.IS", "open", "-Infinity"),
])
def test_non_finite_price_stops_before_the_engine(tmp_path, monkeypatch, capfd, symbol, field, value):
    from src.backtest.v2 import engine

    d = _bundle_with(tmp_path, symbol, field, value)
    called = []
    monkeypatch.setattr(engine.Engine, "run", lambda self: called.append("motor"))
    capfd.readouterr()
    data = ["--data", d / "bundle", "--expect", d / "expect.json"]
    assert cli("attempt", "--kind", "prova", *data, "--out", tmp_path / "a") == 2
    assert cli("units", "--kind", "prova", "--size", "kucuk", *data, "--out", tmp_path / "h") == 2
    err = capfd.readouterr().err
    assert err.count(f"pakette sayı olmayan ya da sonsuz fiyat var: {symbol}") == 2
    assert called == [] and not (tmp_path / "a").exists() and not (tmp_path / "h").exists()


def test_non_finite_volume_is_not_a_stop(tmp_path):
    """Hacim hiçbir kuralda yok (test_v2_irregular_data.test_nan_volume_changes_nothing)."""
    d = _bundle_with(tmp_path, "V003.IS", "volume", "NaN")
    assert cli("attempt", "--kind", "prova", "--data", d / "bundle", "--expect", d / "expect.json",
               "--out", tmp_path / "a") == 0


def test_only_the_series_the_engine_reads_are_checked():
    """Hisseler ve XU100; paketteki kripto, gümüş ve kur serileri v2'de okunmaz."""
    from datetime import date
    from decimal import Decimal

    from src.data.types import Candle

    good = Candle(date(2024, 1, 2), Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"), "yahoo")
    bad = Candle(date(2024, 1, 3), Decimal("NaN"), Decimal("1"), Decimal("1"), Decimal("1"), Decimal("NaN"), "x")
    run.check_finite_prices({"A.IS": [good], "XU100.IS": [good], "BTCUSDT": [bad]}, ["A.IS", "XU100.IS"])
    with pytest.raises(run.BundleError, match="A.IS 2024-01-03"):
        run.check_finite_prices({"A.IS": [good, bad], "XU100.IS": [good]}, ["A.IS", "XU100.IS"])
