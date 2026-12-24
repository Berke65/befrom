"""F3-e veri dondurma ve donmuş paket doğrulaması (yalnız sentetik veri, ağ yok).

- Kesim sabit: indirme günü değişse de paket bayt bayt aynı.
- Bir seri eksikse ya da ufuk tamamlanmıyorsa paket yazılmaz.
- Dondurma hesap kodunu (motor, ölçüm, seçim, puan) içe aktarmaz.
- Doğrulama hesap başlamadan durur: özet, dosya listesi, evren, kip, kesim.
- Prova paketi her platformda aynı baytlar (backtest/prova_frozen.json; CI Linux, yerel Windows).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from src.backtest import freeze as fz
from src.backtest import run as run_module
from src.backtest.bundle import (
    DATA_MANIFEST,
    BundleError,
    check_bundle,
    expected_document,
    verify_bundle,
)
from src.backtest.synth import prova_sources, prova_universe

PROVA_EXPECT = Path("backtest/prova_frozen.json")


def _freeze(out: Path, end: date | None = None, **kw) -> dict:
    return fz.freeze(out, prova_sources(end), mode="prova", check_fresh=False, **kw)


@pytest.fixture(scope="module")
def frozen(tmp_path_factory) -> tuple[Path, dict]:
    out = tmp_path_factory.mktemp("frozen")
    return out / "bundle", _freeze(out)


def test_prova_bundle_matches_committed_digest_on_every_platform(frozen) -> None:
    """(d) LF, UTF-8, sabit ondalık: Windows ve Linux'ta aynı özet."""
    folder, document = frozen
    expected = json.loads(PROVA_EXPECT.read_text(encoding="utf-8"))
    assert (document["bundle_sha256"], document["files"]) == (expected["bundle_sha256"], expected["files"])
    for path in folder.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert b"\r" not in data, path
            data.decode("utf-8")


def test_cutoff_is_independent_of_download_day(tmp_path: Path) -> None:
    early = _freeze(tmp_path / "a", end=fz.CUTOFF + timedelta(days=3))
    late = _freeze(tmp_path / "b", end=fz.CUTOFF + timedelta(days=60))
    assert early == late
    for name in early["files"]:
        assert (tmp_path / "a" / "bundle" / name).read_bytes() == (tmp_path / "b" / "bundle" / name).read_bytes()


def test_truncate_keeps_cutoff_day_and_drops_later() -> None:
    from src.backtest.synth import candles

    bars = fz.truncate(candles("P01.IS", fz.CUTOFF + timedelta(days=10)))
    assert bars[-1].date == fz.CUTOFF  # 22.12.2026 salı, seans
    rates = fz.truncate_rates([(fz.CUTOFF, 1), (fz.CUTOFF + timedelta(days=1), 2)])
    assert rates == [(fz.CUTOFF, 1)]


def test_missing_series_writes_no_bundle(tmp_path: Path) -> None:
    sources = prova_sources()

    def broken(symbol: str):
        if symbol == "P03.IS":
            raise ConnectionError("yok")
        return sources.yahoo(symbol)

    sources.yahoo = broken
    with pytest.raises(fz.FreezeError, match="P03.IS"):
        fz.freeze(tmp_path, sources, mode="prova", check_fresh=False)
    assert not (tmp_path / "bundle").exists()


def test_incomplete_horizon_stops(tmp_path: Path) -> None:
    """Kaynak 2026-12-10'da biterse son karar gününün (20.11) 20 seansı tamamlanmaz."""
    with pytest.raises(BundleError, match="ufuk"):
        _freeze(tmp_path, end=date(2026, 12, 10))


def test_real_freeze_requires_bars_two_days_after_cutoff(tmp_path: Path) -> None:
    with pytest.raises(fz.FreezeError, match="kesimden 2 gün sonrası"):
        fz.freeze(tmp_path, prova_sources(fz.CUTOFF + timedelta(days=1)), mode="prova", check_fresh=True)


def test_horizon_dates_for_the_real_cutoff() -> None:
    """Son karar günü 2026-11-20: hissede 20. seans 2026-12-18, kriptoda 2026-12-20 (kesim 12-22)."""
    from src.validation.calendar import is_session_day

    sessions = [fz.LAST_DECISION_DAY + timedelta(days=i) for i in range(1, 40)]
    sessions = [d for d in sessions if is_session_day(d)]
    assert sessions[19] == date(2026, 12, 18)
    assert fz.LAST_DECISION_DAY + timedelta(days=30) == date(2026, 12, 20) <= fz.CUTOFF


def test_freeze_does_not_import_calculation_code() -> None:
    code = (
        "import sys, src.backtest.freeze, src.backtest.synth, src.backtest.bundle;"
        "bad=[m for m in sys.modules if m.startswith('src.') and m.split('.')[-1] in "
        "('engine','measure','selection','scoring','positions','randoms','indicators','verdict')];"
        "print(','.join(bad))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == ""


def test_real_freeze_needs_the_confirmation_text(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ONAY", "GERÇEK DONDURMA")  # Türkçe karakterli yanlış metin
    assert fz.main(["--mode", "gercek", "--out", str(tmp_path)]) == 1
    assert not any(tmp_path.iterdir())


# --- doğrulama ---------------------------------------------------------------------------


def _copy(frozen, tmp_path: Path) -> tuple[Path, dict]:
    folder, document = frozen
    target = tmp_path / "bundle"
    shutil.copytree(folder, target)
    return target, dict(document)


def test_verify_accepts_the_intact_bundle(frozen) -> None:
    folder, document = frozen
    bundle = verify_bundle(folder, document, universe=prova_universe(),
                           horizon_check=lambda view, cut: fz.horizon_problems(view, cut))
    assert [a.symbol for a in bundle.assets][:2] == ["P01.IS", "P02.IS"]
    assert "XAG_GRAM" in bundle.data.series


@pytest.mark.parametrize("damage", ["byte", "missing", "extra", "manifest"])
def test_damaged_bundle_stops(frozen, tmp_path: Path, damage: str) -> None:
    folder, document = _copy(frozen, tmp_path)
    target = folder / "series" / "P02.IS.csv"
    if damage == "byte":
        data = bytearray(target.read_bytes())
        data[-3] = ord("9") if data[-3] != ord("9") else ord("8")
        target.write_bytes(bytes(data))
    elif damage == "missing":
        target.unlink()
    elif damage == "extra":
        (folder / "series" / "X.csv").write_bytes(b"date\n")
    else:
        (folder / DATA_MANIFEST).write_bytes((folder / DATA_MANIFEST).read_bytes() + b" ")
    with pytest.raises(BundleError):
        check_bundle(folder, document, universe=prova_universe())


def test_universe_mode_and_cutoff_must_match(frozen) -> None:
    folder, document = frozen
    with pytest.raises(BundleError, match="evren"):
        check_bundle(folder, document, universe=prova_universe()[1:])
    with pytest.raises(BundleError, match="kip"):
        check_bundle(folder, {**document, "mode": "gercek"})
    with pytest.raises(BundleError, match="kesim"):
        check_bundle(folder, {**document, "cutoff": "2026-12-21"})


def test_prova_never_uses_a_real_bundle(frozen, tmp_path: Path) -> None:
    folder, document = frozen
    expect = tmp_path / "expect.json"
    expect.write_text(json.dumps({**document, "artifact": "backtest-frozen"}), encoding="utf-8")
    with pytest.raises(BundleError, match="prova yalnız sentetik"):
        run_module.load("prova", folder, expect)
    expect.write_text(json.dumps({**document, "artifact": "prova-frozen"}), encoding="utf-8")
    with pytest.raises(BundleError, match="gerçek değil"):
        run_module.load("gercek", folder, expect)


def test_damaged_bundle_stops_before_the_engine(frozen, tmp_path: Path, monkeypatch) -> None:
    folder, document = _copy(frozen, tmp_path)
    (folder / "deposit.csv").write_bytes(b"date,rate\n")
    expect = tmp_path / "expect.json"
    expect.write_text(json.dumps(document), encoding="utf-8")
    from src.backtest import engine

    def never(*_args, **_kwargs):
        raise AssertionError("motor çağrıldı")

    monkeypatch.setattr(engine.Engine, "run", never)
    with pytest.raises(BundleError):
        run_module.run_unit("prova", str(folder), str(expect), engine.UNITS[0], str(tmp_path / "out"))
    assert not (tmp_path / "out").exists()


def test_expected_document_is_what_frozen_json_carries(frozen) -> None:
    folder, document = frozen
    assert expected_document(folder) == document
    assert set(document) == {"mode", "cutoff", "bundle_sha256", "files"}
