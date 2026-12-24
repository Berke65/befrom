"""F3-e uçtan uca prova: yalnız sentetik veri (gerçek veri YOK, ağ YOK).

Sentetik paket → doğrulama → birimler (canlı select_day/measure ile) → hüküm → rapor.
Ayrıca: son karar gününden sonraki fazladan mumlar sonucu değiştirmez (yanıt 1); kural
parmak izi her platformda aynı (d); komut satırı ve manifest; parametreler BACKTEST.md ile.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from src.backtest import freeze as fz
from src.backtest import run
from src.backtest.bundle import verify_bundle
from src.backtest.engine import BacktestConfig, Engine
from src.backtest.output import write_unit
from src.backtest.synth import prova_sources, prova_universe
from src.backtest.verdict import compute

PROVA_EXPECT = Path("backtest/prova_frozen.json")


def _units_from(folder: Path, document: dict, out: Path) -> Path:
    bundle = verify_bundle(folder, document, universe=prova_universe())
    for unit in run.fingerprint_units():
        result = Engine(unit, bundle.assets, bundle.data, replace(BacktestConfig(), draws=run.FINGERPRINT_DRAWS)).run()
        write_unit(out, result)
    return out


def test_extra_bars_after_the_last_horizon_change_nothing(tmp_path: Path) -> None:
    """Kesim son ufkun hemen sonrası (2024-07-15) ya da 2026-12-22: bütün çıktılar bayt bayt aynı."""
    last_day = max(unit.end for unit in run.fingerprint_units())
    short = fz.freeze(tmp_path / "short", prova_sources(), mode="prova", check_fresh=False,
                      cutoff=date(2024, 7, 15), last_day=last_day)
    full = fz.freeze(tmp_path / "full", prova_sources(), mode="prova", check_fresh=False)
    assert short["bundle_sha256"] != full["bundle_sha256"]  # paketler gerçekten farklı
    a = _units_from(tmp_path / "short" / "bundle", short, tmp_path / "a")
    b = _units_from(tmp_path / "full" / "bundle", full, tmp_path / "b")
    names = sorted(p.relative_to(a).as_posix() for p in a.rglob("*") if p.is_file())
    assert names == sorted(p.relative_to(b).as_posix() for p in b.rglob("*") if p.is_file())
    assert len(names) == 8
    for name in names:
        assert (a / name).read_bytes() == (b / name).read_bytes(), name
    assert compute(a)[1] == compute(b)[1]
    assert sum(1 for _ in (a / "bist_hukum" / "signals.csv").open(encoding="utf-8")) > 1  # sinyal var


def test_fingerprint_is_the_same_on_every_platform() -> None:
    """(d) Windows'ta hesaplanıp commit edildi; CI (Linux) aynı değeri bulmalı."""
    assert run.fingerprint() == json.loads(PROVA_EXPECT.read_text(encoding="utf-8"))["fingerprint"]


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("e2e")
    document = fz.freeze(root / "frozen", prova_sources(), mode="prova", check_fresh=False)
    expect = root / "expect.json"
    expect.write_text(json.dumps({**document, "artifact": "prova-frozen"}), encoding="utf-8")
    data = root / "frozen" / "bundle"
    assert run.main(["attempt", "--kind", "prova", "--data", str(data), "--expect", str(expect),
                     "--out", str(root / "attempt"), "--no-fingerprint"]) == 0
    units = root / "hukum"
    for unit in run.fingerprint_units():
        run.run_unit("prova", str(data), str(expect), unit, str(units), run.FINGERPRINT_DRAWS)
    (data / "freeze_run.json").write_text('{"started_utc": "2026-12-24T10:00:00+00:00"}\n', encoding="utf-8")
    assert run.main(["verdict", "--units", str(units), "--attempt", str(root / "attempt" / "attempt.json"),
                     "--data", str(data), "--out", str(units)]) == 0
    assert run.main(["report", "--hukum", str(units), "--bilgi", str(root / "yok"), "--out", str(root / "rapor")]) == 0
    return root


def test_pipeline_writes_verdict_report_and_manifest(pipeline: Path) -> None:
    units = pipeline / "hukum"
    attempt = json.loads((pipeline / "attempt" / "attempt.json").read_text(encoding="utf-8"))
    assert attempt["kind"] == "prova" and attempt["params_sha256"] == run.parameters_sha()
    assert attempt["fingerprint"] is None and attempt["data_sha256"]
    verdict = json.loads((units / "verdict.json").read_text(encoding="utf-8"))
    assert set(verdict["classes"]) == {"stock", "crypto"}
    manifest = json.loads((units / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["seeds"] == {"random_prefix": "befrom-f3-20261223", "random_draws": 1000,
                                 "bootstrap_seed": 20261224, "bootstrap_draws": 10000}
    assert manifest["attempt"] == attempt and manifest["measure_version"] == 3
    assert manifest["parameters_sha256"] == run.parameters_sha() and manifest["commit"]
    assert set(manifest["units"]) == {"bist_hukum", "kripto_hukum"}
    assert manifest["data"]["freeze_run"]["started_utc"] == "2026-12-24T10:00:00+00:00"  # indirme zamanı
    assert manifest["data"]["files"] and manifest["data"]["bundle_sha256"] == attempt["data_sha256"]
    report = (pipeline / "rapor" / "report.md").read_text(encoding="utf-8")
    banner = "PROVA - sentetik veri, sonuçların anlamı yok"
    assert report.startswith(f"# {banner} · Geriye dönük test sonucu (F3)\n\n## Özet\n\n**{banner}**\n\n1. ")
    assert "Bilgi birimi çalışmadı" in report


def test_report_command_refuses_a_changed_verdict(pipeline: Path, tmp_path: Path) -> None:
    import shutil

    copy = tmp_path / "hukum"
    shutil.copytree(pipeline / "hukum", copy)
    path = copy / "verdict.json"
    path.write_bytes(path.read_bytes().replace(b'"min_results": 50', b'"min_results": 49'))
    assert run.main(["report", "--hukum", str(copy), "--out", str(tmp_path / "r")]) == 2
    assert not (tmp_path / "r").exists()


def test_parameters_match_backtest_md() -> None:
    config = BacktestConfig()
    assert (config.budget, config.draws, config.random_prefix) == (Decimal("13000"), 1000, "befrom-f3-20261223")
    assert (config.withholding, config.withholding_alt, config.jump_limit_pct) == (
        Decimal("0.175"), Decimal("0"), Decimal("10.5"))
    assert fz.CUTOFF == date(2026, 12, 22) and fz.LAST_DECISION_DAY == date(2026, 11, 20)
    params = run.parameters()
    assert params["verdict"]["min_results"] == 50 and params["verdict"]["min_year_results"] == 10
    assert params["verdict"]["silver_share_limit_pct"] == "5"
    assert params["bootstrap"] == {"seed": 20261224, "draws": 10000, "percentiles": [2.5, 97.5],
                                   "method": "linear", "digits": 10}


def test_parameters_sha_changes_when_a_parameter_changes(monkeypatch) -> None:
    before = run.parameters_sha()
    monkeypatch.setattr(fz, "CUTOFF", fz.CUTOFF + timedelta(days=1))
    assert run.parameters_sha() != before


def test_network_is_blocked_inside_commands() -> None:
    import socket

    saved = (socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo)
    try:
        run.block_network()
        with pytest.raises(OSError, match="ağ kapalı"):
            socket.create_connection(("example.invalid", 443))
    finally:
        socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo = saved
