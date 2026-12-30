"""Push akışı: önce dalda test, yeşilse main.

- ci.yml yalnız test/** dallarında (ve çağrı/elle) koşar, hiçbir secret kullanmaz.
- Canlıya dokunan workflow'lar dal push'unda koşmaz.
- deploy_worker main'e her push'ta koşar; deploy yalnız (a) kapı "zaten test edildi"
  ya da (b) verify başarılı iken başlar. Koşul metni burada küçük bir çeviriyle
  gerçekten değerlendirilir.
- src/ci/gate.py yalnız aynı commit için ci.yml'nin tamamı başarılıysa "test edildi" der.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from src.ci.gate import find_tested_run, jobs_complete, run_counts

WORKFLOWS = Path(".github/workflows")
LIVE_ONLY = (
    "scan.yml", "backup.yml", "backtest_probe.yml", "diagnose_sources.yml",
    "backtest_freeze.yml", "backtest_run.yml", "backtest_v2_run.yml",
)


def _load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _on(data: dict) -> dict:
    return data[True]  # yaml 'on' → True


# --- tetikler ve secret'lar ----------------------------------------------------------


def test_ci_runs_only_on_test_branches_call_and_manual() -> None:
    triggers = _on(_load("ci.yml"))
    assert set(triggers) == {"push", "workflow_call", "workflow_dispatch"}
    assert triggers["push"] == {"branches": ["test/**"]}


def test_ci_uses_no_secret_and_no_live_database() -> None:
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    assert "secrets." not in text
    assert "secrets:" not in text
    data = _load("ci.yml")
    assert data["permissions"] == {"contents": "read"}
    env_names: set[str] = set()
    for job in data["jobs"].values():
        env_names |= set(job.get("env") or {})
        for step in job.get("steps", []):
            env_names |= set(step.get("env") or {})
    assert env_names <= {"TEST_DATABASE_URL", "PYTEST_CLOCK_SHIFT_DAYS"}
    for step in data["jobs"]["test"]["steps"]:
        url = (step.get("env") or {}).get("TEST_DATABASE_URL")
        if url:
            assert "@localhost:5432/" in url


def test_deploy_runs_on_every_main_push_and_by_hand() -> None:
    triggers = _on(_load("deploy_worker.yml"))
    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"] == {"branches": ["main"]}  # dosya filtresi yok


def test_deploy_verify_gets_no_secrets() -> None:
    data = _load("deploy_worker.yml")
    verify = data["jobs"]["verify"]
    assert verify["uses"] == "./.github/workflows/ci.yml"
    assert "secrets" not in verify
    gate = data["jobs"]["gate"]
    gate_text = yaml.safe_dump(gate)
    assert "secrets." not in gate_text
    assert data["permissions"] == {"contents": "read", "actions": "read"}


@pytest.mark.parametrize("name", LIVE_ONLY)
def test_live_workflows_never_run_on_push(name: str) -> None:
    assert set(_on(_load(name))) <= {"workflow_dispatch", "schedule"}


def test_worker_dispatches_jobs_from_main() -> None:
    source = Path("worker/src/dispatch.ts").read_text(encoding="utf-8")
    assert 'ref: "main"' in source


# --- deploy koşulu: metin gerçekten değerlendirilir -----------------------------------


def _evaluate(expression: str, ctx: dict[str, str], cancelled: bool = False) -> bool:
    body = expression.strip()
    if body.startswith("${{"):
        body = body[3:]
    if body.endswith("}}"):
        body = body[:-2]
    body = body.replace("!cancelled()", " (not cancelled) ")
    body = body.replace("&&", " and ").replace("||", " or ")
    assert "!" not in body.replace("!=", "")  # çevrilmemiş operatör kalmasın
    body = re.sub(r"needs\.[\w.]+", lambda m: repr(ctx.get(m.group(0), "")), body)
    assert "needs." not in body
    return bool(eval(body, {"__builtins__": {}}, {"cancelled": cancelled}))  # noqa: S307


def _deploy_if() -> str:
    return _load("deploy_worker.yml")["jobs"]["deploy"]["if"]


def _ctx(gate: str, tested: str, verify: str) -> dict[str, str]:
    return {
        "needs.gate.result": gate,
        "needs.gate.outputs.tested": tested,
        "needs.verify.result": verify,
    }


@pytest.mark.parametrize(
    ("gate", "tested", "verify", "cancelled", "deploys"),
    [
        ("success", "true", "skipped", False, True),  # (a) dalda test edildi
        ("success", "false", "success", False, True),  # (b) verify başarılı
        ("success", "false", "failure", False, False),
        ("success", "false", "cancelled", False, False),
        ("success", "false", "skipped", False, False),  # başka nedenle atlandı
        ("success", "", "skipped", False, False),
        ("failure", "", "skipped", False, False),
        ("cancelled", "", "skipped", False, False),
        ("failure", "true", "skipped", False, False),
        ("success", "true", "skipped", True, False),  # koşu iptal edildi
        ("success", "false", "success", True, False),
    ],
)
def test_deploy_starts_only_after_tested_gate_or_green_verify(
    gate: str, tested: str, verify: str, cancelled: bool, deploys: bool
) -> None:
    assert _evaluate(_deploy_if(), _ctx(gate, tested, verify), cancelled) is deploys


def test_deploy_needs_gate_and_verify() -> None:
    assert _load("deploy_worker.yml")["jobs"]["deploy"]["needs"] == ["gate", "verify"]


@pytest.mark.parametrize(("tested", "runs"), [("true", False), ("false", True), ("", True)])
def test_verify_is_skipped_only_when_the_gate_says_tested(tested: str, runs: bool) -> None:
    verify = _load("deploy_worker.yml")["jobs"]["verify"]
    assert verify["needs"] == "gate"
    assert _evaluate(verify["if"], {"needs.gate.outputs.tested": tested}) is runs


# --- kapı: hangi koşu sayılır ----------------------------------------------------------

SHA = "a" * 40


def _run(**changes) -> dict:
    run = {
        "id": 7,
        "head_sha": SHA,
        "head_branch": "test/ci-akisi",
        "path": ".github/workflows/ci.yml",
        "event": "push",
        "status": "completed",
        "conclusion": "success",
    }
    run.update(changes)
    return run


def _jobs(**conclusions: str) -> list[dict]:
    names = {"test": "success", "worker": "success", **conclusions}
    return [{"name": name, "status": "completed", "conclusion": value} for name, value in names.items()]


def test_a_full_green_ci_run_for_the_same_commit_counts() -> None:
    assert run_counts(_run(), SHA)
    assert run_counts(_run(path=".github/workflows/ci.yml@refs/heads/test/x"), SHA)
    assert run_counts(_run(event="workflow_dispatch"), SHA)
    assert find_tested_run([_run()], SHA, lambda run: _jobs())["id"] == 7


@pytest.mark.parametrize(
    "changes",
    [
        {"head_sha": "b" * 40},  # başka commit
        {"conclusion": "cancelled"},
        {"conclusion": "failure"},
        {"conclusion": None, "status": "in_progress"},  # yarım
        {"status": "queued", "conclusion": None},
        {"path": ".github/workflows/deploy_worker.yml"},  # başka workflow
        {"path": ".github/workflows/scan.yml"},
        {"event": "pull_request"},  # birleşme commit'ini test eder
        {"event": "schedule"},
    ],
)
def test_other_runs_do_not_count(changes: dict) -> None:
    assert not run_counts(_run(**changes), SHA)
    assert find_tested_run([_run(**changes)], SHA, lambda run: _jobs()) is None


def test_an_empty_sha_never_counts() -> None:
    assert not run_counts(_run(head_sha=""), "")


@pytest.mark.parametrize(
    "jobs",
    [
        [],
        _jobs(worker="skipped"),
        _jobs(test="cancelled"),
        _jobs(worker="failure"),
        [{"name": "test", "status": "completed", "conclusion": "success"}],  # worker yok
        [
            {"name": "test", "status": "completed", "conclusion": "success"},
            {"name": "worker", "status": "in_progress", "conclusion": None},
        ],
    ],
)
def test_a_run_counts_only_when_every_job_succeeded(jobs: list[dict]) -> None:
    assert not jobs_complete(jobs)
    assert find_tested_run([_run()], SHA, lambda run: jobs) is None


def test_the_first_countable_run_is_found_among_others() -> None:
    runs = [_run(id=1, conclusion="cancelled"), _run(id=2), _run(id=3)]
    jobs = {2: _jobs(worker="failure"), 3: _jobs()}
    assert find_tested_run(runs, SHA, lambda run: jobs[run["id"]])["id"] == 3


def test_gate_main_falls_back_to_full_test_and_never_prints_the_token(
    monkeypatch, tmp_path, capsys
) -> None:
    from src.ci import gate

    output = tmp_path / "out"
    monkeypatch.setenv("REPO", "owner/repo")
    monkeypatch.setenv("SHA", SHA)
    monkeypatch.setenv("GH_TOKEN", "ghs_SECRET123")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))

    def boom(url: str, token: str) -> dict:
        raise OSError(f"bağlantı yok {token}")

    monkeypatch.setattr(gate, "_get", boom)
    assert gate.main() == 0
    assert output.read_text(encoding="utf-8") == "tested=false\n"
    assert "ghs_SECRET123" not in capsys.readouterr().out


def test_gate_main_says_tested_for_a_full_green_run(monkeypatch, tmp_path) -> None:
    from src.ci import gate

    output = tmp_path / "out"
    monkeypatch.setenv("REPO", "owner/repo")
    monkeypatch.setenv("SHA", SHA)
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    seen: list[str] = []

    def fake(url: str, token: str) -> dict:
        seen.append(url)
        if "/jobs" in url:
            return {"jobs": _jobs()}
        return {"workflow_runs": [_run()]}

    monkeypatch.setattr(gate, "_get", fake)
    assert gate.main() == 0
    assert output.read_text(encoding="utf-8") == "tested=true\n"
    assert f"head_sha={SHA}" in seen[0]
    assert "/actions/workflows/ci.yml/runs" in seen[0]
    assert "/actions/runs/7/jobs?filter=latest" in seen[1]


def test_gate_main_without_inputs_runs_the_full_test(monkeypatch, tmp_path) -> None:
    from src.ci import gate

    output = tmp_path / "out"
    for name in ("REPO", "SHA", "GH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert gate.main() == 0
    assert output.read_text(encoding="utf-8") == "tested=false\n"
