"""v2 paket sürümleri (requirements-backtest-v2.txt; src/backtest/v2/versions.py).

- Kısıt dosyası: yalnız ad==sürüm; doğrudan ve hesabı etkileyen dolaylı paketler; requirements.txt
  aralıklarıyla uyumlu.
- Kurulu sürüm sabitlenenden farklıysa ya da paket yoksa bütün komutlar ve kipler hesap
  başlamadan durur; çıktı yazılmaz. Kilidin hesap yapan işleri (guard, hukum, kayit) RET verir.
- Sürümler ve Python sürümü run_manifest.json'da.
- Üretimde atlatma yolu yok (seçenek, bayrak, ortam değişkeni).

tests/conftest.py kurulu sürüm okuyucusunu oturum boyunca sabitlenen sürümlere bağlar (CI'daki
Test işi bu kısıtla kurmaz); buradaki testler okuyucuyu açıkça değiştirir.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from src.backtest.bundle import BundleError
from src.backtest.v2 import lock_v2, run, versions

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {"numpy": "2.2.6", "pandas": "2.3.3", "holidays": "0.110", "pandas-ta": "0.4.71b0"}
INDIRECT = {"numba", "llvmlite", "python-dateutil", "pytz", "tzdata"}
_RUN_ENV = ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_SHA", "GITHUB_STEP_SUMMARY")


@pytest.fixture(autouse=True)
def _fixed_run_environment(monkeypatch):
    for name in _RUN_ENV:
        monkeypatch.delenv(name, raising=False)


def other_numpy(name: str) -> str | None:
    pins = versions.pinned()
    return "2.3.0" if name == "numpy" else pins.get(versions.normalized(name))


# --- kısıt dosyası -------------------------------------------------------------------------


def test_pin_file_is_at_the_root_and_holds_the_tested_versions():
    assert versions.PIN_FILE == ROOT / "requirements-backtest-v2.txt"
    pins = versions.pinned()
    assert {name: pins[name] for name in EXPECTED} == EXPECTED
    assert INDIRECT <= set(pins)
    assert pins["numba"] == "0.61.2" and pins["llvmlite"] == "0.44.0"


def test_pins_satisfy_the_ranges_in_requirements_txt():
    pins = versions.pinned()
    ranges = {}
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            requirement = Requirement(line)
            ranges[versions.normalized(requirement.name)] = requirement.specifier
    for name, version in pins.items():
        if name in ranges:
            assert ranges[name].contains(version, prereleases=True), (name, version, ranges[name])
    assert {"pandas", "pandas-ta", "holidays"} <= set(ranges)


@pytest.mark.parametrize(("text", "message"), [
    ("numpy>=2.2\n", "satır 1: 'ad==sürüm' biçiminde değil"),
    ("numpy\n", "biçiminde değil"),
    ("numpy==2.2.6 ; python_version>'3'\n", "biçiminde değil"),
    ("numpy==2.2.6\nNumPy==2.2.6\n", "satır 2: numpy iki kez"),
    ("# yalnız yorum\n\n", "boş"),
])
def test_pin_file_accepts_only_exact_pins(tmp_path, text, message):
    path = tmp_path / "pins.txt"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(BundleError, match=message.replace("(", r"\(").replace(")", r"\)")):
        versions.pinned(path)


def test_missing_pin_file_stops(tmp_path):
    with pytest.raises(BundleError, match="yok"):
        versions.pinned(tmp_path / "yok.txt")


def test_names_are_normalized():
    assert versions.normalized("Pandas_TA") == versions.normalized("pandas.ta") == "pandas-ta"


# --- karşılaştırma -------------------------------------------------------------------------


def test_mismatches_lists_every_difference_and_missing_package():
    pins = {"a": "1.0", "b": "2.0", "c": "3.0"}
    found = versions.mismatches(pins, {"a": "1.0", "b": "2.1"}.get)
    assert found == ["b 2.1 kurulu, sabit 2.0", "c kurulu değil (sabit 3.0)"]
    assert versions.mismatches(pins, pins.get) == []


def test_metadata_version_reads_the_installed_distribution():
    import numpy
    import pandas

    assert versions.metadata_version("numpy") == numpy.__version__
    assert versions.metadata_version("pandas") == pandas.__version__
    assert versions.metadata_version("pandas-ta") == versions.metadata_version("pandas_ta") is not None
    assert versions.metadata_version("boyle-bir-paket-yok") is None


def test_require_uses_the_installed_reader(monkeypatch):
    assert versions.require() == versions.pinned()  # conftest: kurulu = sabit
    monkeypatch.setattr(versions, "installed", other_numpy)
    with pytest.raises(BundleError, match="numpy 2.3.0 kurulu, sabit 2.2.6"):
        versions.require()
    monkeypatch.setattr(versions, "installed", lambda name: None)
    with pytest.raises(BundleError, match="pandas kurulu değil"):
        versions.require()


def test_production_reader_is_importlib_metadata():
    """Üretimde tek okuyucu: metadata_version (conftest yalnız testte değiştirir)."""
    source = Path(versions.__file__).read_text(encoding="utf-8")
    assert "\ninstalled: Callable[[str], str | None] = metadata_version\n" in source
    assert source.count("installed =") == 0 and source.count("installed:") == 1


def test_no_switch_skips_the_check():
    """Atlatan seçenek, bayrak ya da ortam değişkeni yok: require() argümansız, versions.py ortam
    okumaz; run.main her komutta, lock_v2 hesap yapan işlerde koşulsuz çağırır."""
    assert inspect.signature(versions.require).parameters == {}
    source = Path(versions.__file__).read_text(encoding="utf-8")
    assert "environ" not in source and "getenv" not in source
    run_source = inspect.getsource(run.main)
    assert "versions.require()" in run_source and "if " not in run_source.split("versions.require()")[0][-120:]
    assert lock_v2.COMPUTING_JOBS == ("guard", "hukum", "kayit")


# --- komutlar hesap başlamadan durur -------------------------------------------------------


@pytest.fixture(scope="module")
def prova_data(tmp_path_factory):
    root = tmp_path_factory.mktemp("surum")
    d = root / "d"
    assert run.main(["prova-data", "--size", "kucuk", "--out", str(d)]) == 0
    h = root / "h"
    assert run.main(["units", "--kind", "prova", "--size", "kucuk", "--data", str(d / "bundle"), "--expect",
                     str(d / "expect.json"), "--out", str(h)]) == 0
    return d, h


def _commands(d: Path, h: Path, out: Path) -> dict[str, list[str]]:
    data = ["--data", str(d / "bundle"), "--expect", str(d / "expect.json")]
    return {
        "prova-data": ["prova-data", "--size", "kucuk", "--out", str(out)],
        "attempt": ["attempt", "--kind", "prova", *data, "--out", str(out)],
        "units": ["units", "--kind", "prova", "--size", "kucuk", *data, "--out", str(out)],
        "verdict": ["verdict", "--kind", "prova", "--size", "kucuk", "--units", str(h / "units"), "--out", str(out)],
        "report": ["report", "--kind", "prova", "--hukum", str(h), "--out", str(out)],
        "report-gercek": ["report", "--kind", "gercek", "--hukum", str(h), "--out", str(out)],
        "units-gercek": ["units", "--kind", "gercek", "--data", str(d / "bundle"), "--out", str(out)],
        "fingerprint": ["fingerprint"],
    }


@pytest.mark.parametrize("command", ["prova-data", "attempt", "units", "verdict", "report", "report-gercek",
                                     "units-gercek", "fingerprint"])
def test_every_command_stops_before_computing_when_a_version_differs(prova_data, tmp_path, monkeypatch, capfd,
                                                                     command):
    d, h = prova_data
    out = tmp_path / "out"
    called = []
    from src.backtest.v2 import engine, synth_v2

    monkeypatch.setattr(engine.Engine, "run", lambda self: called.append("motor"))
    monkeypatch.setattr(synth_v2, "write_prova_bundle", lambda *a, **k: called.append("paket"))
    monkeypatch.setattr(run, "fingerprint", lambda: called.append("parmak izi") or "x")
    monkeypatch.setattr(run, "expected_for", lambda *a: called.append("paket okundu"))
    monkeypatch.setattr(versions, "installed", other_numpy)
    capfd.readouterr()
    assert run.main(_commands(d, h, out)[command]) == 2
    text = capfd.readouterr()
    assert "DURDU" in text.err and "numpy 2.3.0 kurulu, sabit 2.2.6" in text.err
    assert called == [] and not out.exists()


def test_report_with_same_versions_still_works(prova_data, tmp_path):
    d, h = prova_data
    assert run.main(["verdict", "--kind", "prova", "--size", "kucuk", "--units", str(h / "units"),
                     "--out", str(h)]) == 0
    assert run.main(["report", "--kind", "prova", "--hukum", str(h), "--out", str(tmp_path / "r")]) == 0


@pytest.mark.parametrize("job", ["guard", "hukum", "kayit"])
def test_computing_lock_jobs_refuse_before_the_fingerprint(tmp_path, monkeypatch, capsys, job):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(versions, "installed", other_numpy)
    touched = []
    monkeypatch.setattr(run, "fingerprint", lambda: touched.append("parmak izi"))
    monkeypatch.setattr(run, "parameters_sha", lambda: touched.append("parametre"))
    monkeypatch.setattr(lock_v2, "_api", lambda repo, token: touched.append("api"))
    env = {"TUR": "gercek", "ONAY": lock_v2.CONFIRMATION, "GITHUB_RUN_ID": "9", "GITHUB_RUN_ATTEMPT": "1",
           "GITHUB_SHA": "h" * 40}
    args = ["--job", job] + (["--out", str(tmp_path / "frozen.json")] if job == "kayit" else [])
    assert lock_v2.main(args, env=env) == 1
    assert "RET: kurulu paket sürümleri requirements-backtest-v2.txt ile aynı değil" in capsys.readouterr().out
    assert touched == [] and not (tmp_path / "frozen.json").exists()


def test_run_manifest_records_python_and_package_versions(prova_data, tmp_path):
    d, h = prova_data
    from src.backtest.v2.synth_v2 import SIZES

    manifest = run.run_manifest(h / "units", "prova", SIZES["kucuk"], None, d / "bundle")
    assert manifest["packages"] == {name: versions.pinned()[name] for name in sorted(versions.pinned())}
    import platform

    assert manifest["python"] == platform.python_version() and manifest["python"].startswith("3.")
    json.dumps(manifest)
