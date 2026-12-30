"""v2 GERÇEK yolunun başarılı hali, uçtan uca (docs/BACKTEST_V2.md §2.1, §11, §14). Yalnız sentetik veri.

attempt --kind gercek --pre → units --kind gercek → verdict --kind gercek → report --kind gercek,
workflow'daki komutların aynısıyla. Gerçek paket indirilmez ve açılmaz.

Sahtelik yalnız burada, monkeypatch ile:
- lock_v2.BUNDLE_SHA sentetik paketin özetine çevrilir (gerçek kayıt yalnız gerçek paketi kabul eder);
- backtest/v2/frozen.json geçici klasörde, sentetik paketten yazılır (depoda yok, D5'te yazılır);
- "tam" boyut küçük birimlere indirilir (gerçek boyut ~20 dk; komutlar boyut seçeneğini gerçekte
  reddeder, bu yüzden boyutun kendisi değiştirilir);
- ön kayıt (pre.json) kilidin yazdığı biçimde elle yazılır; kilit tests/test_v2_lock.py'de.
Üretim kodunda kontrolleri atlatan seçenek, bayrak ya da ortam değişkeni yoktur.

Paket gerçek koşunun biçimindedir: kip "gercek", evren bugünkü data/assets.csv (100 hisse, 10 kripto,
gümüş, girdiler), her ham seri tam sayı rastgele yürüyüş (synth_v2.walk).
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from src.backtest.bundle import csv_text, expected_document, raw_symbols, write_bundle
from src.backtest.freeze import real_universe
from src.backtest.v2 import lock_v2, report, run, synth_v2

START = date(2016, 6, 1)
END = date(2025, 7, 31)
RUN_ID, ATTEMPT, SHA = 4242, 1, "c" * 40
FINGERPRINT = "f" * 64


def cli(*args) -> int:
    return run.main([str(a) for a in args])


def files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def write_real_shaped_bundle(folder: Path) -> dict:
    universe = real_universe()
    days = synth_v2._sessions(START, END)
    series = {
        symbol: synth_v2.walk(symbol, days, start_units=200_000 + 7_919 * index, drift_bp=index % 5 - 1,
                              sigma_bp=150 + index % 120, tag="gercek-yol")
        for index, symbol in enumerate(raw_symbols(universe))
    }
    quality = csv_text(("symbol", "status"), [(u.symbol, "tamam") for u in universe])
    write_bundle(folder, mode="gercek", cutoff=END, universe=universe, series=series,
                 deposit=synth_v2.weekly_rates(date(2016, 4, 1), END, "gercek-yol"), quality=quality,
                 deposit_label="EVDS test (sentetik)")
    return expected_document(folder, {"kind": lock_v2.RECORD_KIND, "freeze_run_id": lock_v2.SOURCE_RUN_ID,
                                      "artifact": lock_v2.SOURCE_ARTIFACT})


@pytest.fixture(scope="module")
def real_run(tmp_path_factory):
    root = tmp_path_factory.mktemp("gercek")
    with pytest.MonkeyPatch.context() as mp:
        for name in ("GITHUB_STEP_SUMMARY",):
            mp.delenv(name, raising=False)
        mp.setenv("GITHUB_RUN_ID", str(RUN_ID))
        mp.setenv("GITHUB_RUN_ATTEMPT", str(ATTEMPT))
        mp.setenv("GITHUB_SHA", SHA)
        d = root / "data"
        record = write_real_shaped_bundle(d / "bundle")
        mp.setattr(lock_v2, "BUNDLE_SHA", record["bundle_sha256"])
        mp.setitem(synth_v2.SIZES, "tam", replace(synth_v2.SIZES["kucuk"], name="tam", stocks=100))
        (root / "backtest/v2").mkdir(parents=True)
        (root / lock_v2.FROZEN_FILE).write_text(json.dumps(record), encoding="utf-8")
        mp.chdir(root)
        pre = {"kind": "gercek", "run_id": RUN_ID, "run_attempt": ATTEMPT, "commit": SHA,
               "data_sha256": record["bundle_sha256"], "params_sha256": run.parameters_sha(),
               "fingerprint": FINGERPRINT, "freeze_run_id": lock_v2.SOURCE_RUN_ID, "verified": False}
        (root / "attempt").mkdir()
        (root / "attempt/pre.json").write_text(json.dumps(pre), encoding="utf-8")
        # Workflow'un gerçek komutlarıyla aynı (tests/test_workflow_backtest_v2.py).
        assert cli("attempt", "--kind", "gercek", "--data", "data/bundle", "--pre", "attempt/pre.json",
                   "--out", "attempt") == 0
        assert cli("units", "--kind", "gercek", "--data", "data/bundle", "--out", "hukum_out") == 0
        assert cli("verdict", "--kind", "gercek", "--units", "hukum_out/units", "--attempt", "attempt/attempt.json",
                   "--data", "data/bundle", "--out", "hukum_out") == 0
        shutil.copytree(root / "hukum_out", root / "hukum_in" / "backtest-v2-hukum-a1")
        assert cli("report", "--kind", "gercek", "--hukum", "hukum_in", "--out", "rapor_out") == 0
        # Yama ve klasör modül boyunca geçerli: testler komutları aynı ortamda yeniden çağırabilir.
        yield {"root": root, "record": record, "pre": pre,
               "attempt": root / "attempt", "hukum": root / "hukum_out", "rapor": root / "rapor_out"}


def test_real_path_runs_end_to_end(real_run):
    hukum = real_run["hukum"]
    assert sorted(p.name for p in (hukum / "units").iterdir()) == [f"{c}_{p}" for c in ("K1", "K2", "K3")
                                                                  for p in ("hukum", "tekrar")]
    assert {"verdict.json", "run_manifest.json", run.MARKER} <= {p.name for p in hukum.iterdir()}
    assert {p.name for p in real_run["rapor"].iterdir()} == {"report.md", run.MARKER}


def test_real_outputs_never_say_prova(real_run):
    for key in ("attempt", "hukum", "rapor"):
        for name, data in files(real_run[key]).items():
            assert b"PROVA" not in data and b"sentetik veri, ger" not in data, (key, name)
    for folder in (real_run["hukum"], real_run["rapor"]):
        assert (folder / run.MARKER).read_text(encoding="utf-8") == "GERCEK - v2 gerçek koşu\n"
    report_text = (real_run["rapor"] / "report.md").read_text(encoding="utf-8")
    assert report_text.startswith(f"# {report.TITLE}\n")


def test_real_log_lines_all_say_gercek(real_run, tmp_path, capfd):
    """Log satırları (gerçek fd 1/2): her satır GERÇEK, hiçbiri PROVA. Ucuz iki komut yeniden koşar."""
    capfd.readouterr()
    assert cli("attempt", "--kind", "gercek", "--data", "data/bundle", "--pre", "attempt/pre.json",
               "--out", tmp_path / "a") == 0
    assert cli("verdict", "--kind", "gercek", "--units", "hukum_out/units", "--out", tmp_path / "h") == 0
    assert cli("report", "--kind", "gercek", "--hukum", "hukum_in", "--out", tmp_path / "r") == 0
    captured = capfd.readouterr()
    lines = [line for line in (captured.out + captured.err).splitlines() if line.strip()]
    assert len(lines) == 10 and all(line.startswith("GERÇEK · ") for line in lines), lines  # 4 + 3 + 3
    assert not any("PROVA" in line for line in lines)
    assert (tmp_path / "a/attempt.json").read_bytes() == (real_run["attempt"] / "attempt.json").read_bytes()
    assert (tmp_path / "h/verdict.json").read_bytes() == (real_run["hukum"] / "verdict.json").read_bytes()


def test_real_records_carry_the_real_kind_and_the_pre_record(real_run):
    attempt = json.loads((real_run["attempt"] / "attempt.json").read_text(encoding="utf-8"))
    pre = real_run["pre"]
    assert attempt["kind"] == "gercek" and attempt["verified"] is True
    assert (attempt["run_id"], attempt["run_attempt"], attempt["commit"]) == (RUN_ID, ATTEMPT, SHA)
    assert attempt["data_sha256"] == pre["data_sha256"] == real_run["record"]["bundle_sha256"]
    assert attempt["params_sha256"] == pre["params_sha256"] and attempt["fingerprint"] == FINGERPRINT
    assert attempt["freeze_run_id"] == lock_v2.SOURCE_RUN_ID
    verdict = json.loads((real_run["hukum"] / "verdict.json").read_text(encoding="utf-8"))
    assert (verdict["kip"], verdict["boyut"]) == ("GERCEK", "tam")
    manifest = json.loads((real_run["hukum"] / "run_manifest.json").read_text(encoding="utf-8"))
    assert (manifest["kip"], manifest["boyut"], manifest["commit"]) == ("GERCEK", "tam", SHA)
    assert manifest["attempt"] == attempt
    assert manifest["data"]["mode"] == "gercek" and manifest["data"]["bundle_sha256"] == attempt["data_sha256"]
    assert manifest["run_id"] == str(RUN_ID) and manifest["packages"] and manifest["python"]
    for unit in (real_run["hukum"] / "units").iterdir():
        assert json.loads((unit / "manifest.json").read_text(encoding="utf-8"))["kip"] == "GERCEK"


def test_report_verdicts_are_the_verdict_json_verdicts(real_run):
    verdict = json.loads((real_run["hukum"] / "verdict.json").read_text(encoding="utf-8"))
    text = (real_run["rapor"] / "report.md").read_text(encoding="utf-8")
    expected = {c: verdict["candidates"][c]["verdict"] for c in ("K1", "K2", "K3")}
    summary = dict(re.findall(r"^- (K[123]): \*\*(.+?)\*\*:", text, flags=re.M))
    assert summary == expected
    for candidate, value in expected.items():
        section = f"## {report.CANDIDATE_NAMES[candidate]}\n\nHüküm: **"
        assert text.count(section) == 1
        found = text.split(section, 1)[1].split("**", 1)[0]
        assert found == value, candidate
    assert len(re.findall(r"^Hüküm: \*\*", text, flags=re.M)) == 3


def test_report_again_from_the_same_verdict_is_byte_identical(real_run, tmp_path):
    again = tmp_path / "r"
    assert cli("report", "--kind", "gercek", "--hukum", real_run["root"] / "hukum_in", "--out", again) == 0
    assert files(again) == files(real_run["rapor"])
