"""F3-e workflow'ları: veri dondur ve koşu (yapı denetimi; workflow koşturulmaz).

- Yalnız elle; varsayılan PROVA; gerçek için ASCII onay metni.
- Koşu adı PROVA / GERÇEK / RAPOR; gerçek artifact okuyan hiçbir koşu PROVA adını almaz (c).
- Secret: dondurmada yalnız gerçek adımda EVDS_API_KEY; koşuda hiç yok; DATABASE_URL yok.
- Yetki en dar: dondurma contents:read; koşu contents:read + actions:read.
- Sıra (B): bilgi yalnız hukum başarılıysa; rapor hukum başarılıysa (bilgi düşse de).
- Hukum ve bilgide yükleme son adım, always()/failure()/continue-on-error yok.
- Artifact adlarında deneme numarası (C); saklama 90 gün; süre sınırları.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from src.backtest import lock, wf

WORKFLOWS = Path(".github/workflows")
FREEZE = "backtest_freeze.yml"
RUN = "backtest_run.yml"


def _load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _evaluate(expression: str, tur: str) -> str:
    """`inputs.tur == 'x' && 'X' || ... || 'Z'` biçimini değerlendirir (yalnız bu biçim)."""
    body = expression.strip()
    body = body[3:-2].strip() if body.startswith("${{") else body
    pairs = re.findall(r"inputs\.tur == '(\w+)' && '([^']+)'", body)
    default = re.findall(r"\|\| '([^']+)'\s*$", body)
    assert pairs and default, expression
    for value, result in pairs:
        if tur == value:
            return result
    return default[0]


def test_both_are_manual_only() -> None:
    for name in (FREEZE, RUN):
        assert set(_load(name)[True]) == {"workflow_dispatch"}


@pytest.mark.parametrize("name", [FREEZE, RUN])
def test_default_is_prova(name: str) -> None:
    tur = _load(name)[True]["workflow_dispatch"]["inputs"]["tur"]
    assert tur["default"] == "prova" and tur["type"] == "choice"


@pytest.mark.parametrize(("tur", "title", "kind"), [
    ("prova", "PROVA - koşu", "prova"), ("", "PROVA - koşu", "prova"), ("başka", "PROVA - koşu", "prova"),
    ("gercek", "GERÇEK - koşu", "gercek"), ("rapor", "RAPOR - koşu", "rapor"),
])
def test_run_name_shows_the_kind_and_matches_the_lock(tur: str, title: str, kind: str) -> None:
    data = _load(RUN)
    head, _sep, tail = data["run-name"].partition("}}")
    name = _evaluate(head + "}}", tur) + tail
    assert name == title
    assert lock.run_kind(name) == kind
    env_tur = _evaluate(data["env"]["TUR"], tur)
    # Gerçek artifact okuyan tür (gercek, rapor) hiçbir zaman PROVA adını almaz.
    assert env_tur == kind
    assert (env_tur in ("gercek", "rapor")) == (not name.startswith(lock.PROVA_PREFIX))


@pytest.mark.parametrize(("tur", "title"), [("prova", "PROVA - veri dondur"), ("gercek", "GERÇEK - veri dondur")])
def test_freeze_run_name(tur: str, title: str) -> None:
    head, _sep, tail = _load(FREEZE)["run-name"].partition("}}")
    assert _evaluate(head + "}}", tur) + tail == title


def test_no_database_and_minimal_secrets() -> None:
    assert "DATABASE_URL" not in _text(FREEZE) + _text(RUN)
    assert "secrets." not in _text(RUN)
    assert re.findall(r"secrets\.(\w+)", _text(FREEZE)) == ["EVDS_API_KEY"]
    steps = _load(FREEZE)["jobs"]["freeze"]["steps"]
    keyed = [step for step in steps if "EVDS_API_KEY" in str(step.get("env") or {})]
    assert len(keyed) == 1 and keyed[0]["if"] == "inputs.tur == 'gercek'"
    assert "--mode gercek" in keyed[0]["run"]
    prova = next(step for step in steps if "--mode prova" in str(step.get("run")))
    assert prova["if"] == "inputs.tur != 'gercek'" and "env" not in prova


def test_permissions_are_minimal() -> None:
    assert _load(FREEZE)["permissions"] == {"contents": "read"}
    assert _load(RUN)["permissions"] == {"contents": "read", "actions": "read"}


def test_confirmation_texts_are_ascii() -> None:
    from src.backtest import freeze

    assert "GERCEK DONDURMA" in Path(freeze.__file__).read_text(encoding="utf-8")
    assert "GERCEK KOSU" in Path(lock.__file__).read_text(encoding="utf-8")
    assert "GERCEK DONDURMA".isascii() and "GERCEK KOSU 123".isascii()


def test_inputs_never_go_inline_into_shell() -> None:
    for name in (FREEZE, RUN):
        for job in _load(name)["jobs"].values():
            for step in job["steps"]:
                assert "inputs." not in str(step.get("run") or ""), step


def test_job_order_and_conditions() -> None:
    jobs = _load(RUN)["jobs"]
    assert jobs["hukum"]["needs"] == "guard" and jobs["hukum"]["if"] == "inputs.tur != 'rapor'"
    assert jobs["bilgi"]["needs"] == "hukum"
    assert jobs["bilgi"]["if"] == "needs.hukum.result == 'success'"
    assert set(jobs["rapor"]["needs"]) == {"guard", "hukum", "bilgi"}
    condition = " ".join(jobs["rapor"]["if"].split())
    assert condition.startswith("always() &&")
    assert "(inputs.tur != 'rapor' && needs.hukum.result == 'success')" in condition
    assert "bilgi" not in condition  # bilgi düşse de rapor çalışır


@pytest.mark.parametrize("job", ["hukum", "bilgi"])
def test_calculation_jobs_upload_last_and_only_on_success(job: str) -> None:
    steps = _load(RUN)["jobs"][job]["steps"]
    assert "upload-artifact" in steps[-1]["uses"]
    assert all("upload-artifact" not in str(step.get("uses")) for step in steps[:-1])
    for step in steps:
        assert "always()" not in str(step.get("if", "")) and "failure()" not in str(step.get("if", ""))
        assert "continue-on-error" not in step
        assert "GITHUB_STEP_SUMMARY" not in str(step.get("run") or "")
        assert "--summary" not in str(step.get("run") or "")


def test_every_job_checks_the_lock() -> None:
    for name, job in _load(RUN)["jobs"].items():
        assert any("src.backtest.lock" in str(step.get("run")) for step in job["steps"]), name


def test_artifact_names_carry_the_attempt_and_kind_prefix() -> None:
    for _name, job in _load(RUN)["jobs"].items():
        for step in job["steps"]:
            if "upload-artifact" in str(step.get("uses")):
                artifact = step["with"]["name"]
                assert artifact.startswith("${{ steps.veri.outputs.prefix }}-"), artifact
                assert artifact.endswith("-a${{ github.run_attempt }}"), artifact
                assert step["with"]["retention-days"] == 90
    for step in _load(FREEZE)["jobs"]["freeze"]["steps"]:
        if "upload-artifact" in str(step.get("uses")):
            assert step["with"]["retention-days"] == 90


def test_hukum_artifact_prefix_matches_the_lock() -> None:
    """Gerçek önek 'backtest' + '-hukum-a' = kilidin aradığı ad."""
    assert lock.HUKUM_ARTIFACT == "backtest-hukum-a" and lock.ATTEMPT_ARTIFACT == "backtest-attempt-a"


def test_timeouts_and_full_history_checkout() -> None:
    jobs = _load(RUN)["jobs"]
    assert {name: job["timeout-minutes"] for name, job in jobs.items()} == {
        "guard": 15, "hukum": 240, "bilgi": 240, "rapor": 15}
    for job in jobs.values():
        assert job["steps"][0]["with"]["fetch-depth"] == 0
    assert _load(FREEZE)["jobs"]["freeze"]["timeout-minutes"] == 30
    assert _load(RUN)["concurrency"] == {"group": "backtest-run", "cancel-in-progress": False}


def test_run_workflow_never_names_the_real_frozen_artifact() -> None:
    """Artifact adı yalnız wf.py'den gelir; prova yolu 'prova-frozen' dışında ad bilmez."""
    steps = str(_load(RUN)["jobs"])
    assert "backtest-frozen" not in steps
    assert "frozen.json" not in steps


def test_wf_source_keeps_prova_away_from_real_data(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    for tur in ("prova", "", "GERCEK", "başka"):
        values = wf.source(tur, "123")
        assert (values["name"], values["prefix"], values["kind"]) == ("prova-frozen", "prova", "prova")
        assert values["expect"] == "backtest/prova_frozen.json"
    with pytest.raises(SystemExit):
        wf.source("prova", "")
    with pytest.raises(SystemExit, match="frozen.json yok"):
        wf.source("gercek", "")
    (tmp_path / "backtest").mkdir()
    (tmp_path / "backtest" / "frozen.json").write_text(
        '{"freeze_run_id": 7, "artifact": "backtest-frozen", "mode": "gercek"}', encoding="utf-8")
    assert wf.source("gercek", "")["name"] == "backtest-frozen"
    assert wf.source("gercek", "")["run_id"] == "7"
