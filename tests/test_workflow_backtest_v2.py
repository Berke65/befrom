"""v2 koşu workflow'u (.github/workflows/backtest_v2_run.yml; docs/BACKTEST_V2.md §14). Yapı
denetimi; workflow koşturulmaz.

- Yalnız elle (workflow_dispatch); varsayılan PROVA; push ya da zamanla hiç koşmaz.
- İzinler en dar: contents:read + actions:read (başka koşunun artifact'ı ve koşu listesi).
- Hiçbir secret yok (DATABASE_URL, Telegram, healthchecks dahil); token yalnız github.token.
- Aynı anda tek koşu (concurrency, iptal yok); her işte süre sınırı.
- Kilit her işte, paket indirilmeden önce; gerçek paket yalnız gerçek kipte indirilir.
- Hukum'da yükleme son adım; artifact adları backtest-v2-<iş>-a<deneme> (provada prova-v2-).
- v1 modülleri, kilidi ve workflow'u kullanılmaz.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from src.backtest import lock as v1_lock
from src.backtest.v2 import lock_v2

WORKFLOW = Path(".github/workflows/backtest_v2_run.yml")


def _load() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _evaluate(expression: str, value: str, name: str = "tur") -> str:
    """`inputs.<ad> == 'x' && 'X' || ... || 'Z'` biçimini değerlendirir (yalnız bu biçim)."""
    body = expression.strip()
    body = body[3:-2].strip() if body.startswith("${{") else body
    pairs = re.findall(rf"inputs\.{name} == '(\w+)' && '([^']+)'", body)
    default = re.findall(r"\|\| '([^']+)'\s*$", body)
    assert pairs and default, expression
    for given, result in pairs:
        if value == given:
            return result
    return default[0]


def _steps(job: str) -> list[dict]:
    return _load()["jobs"][job]["steps"]


# --- tetik ve girdiler ---------------------------------------------------------------------


def test_manual_only() -> None:
    triggers = _load()[True]
    assert set(triggers) == {"workflow_dispatch"}


def test_default_is_prova_and_inputs_are_limited() -> None:
    inputs = _load()[True]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"tur", "onay", "prova_boyut", "kaynak_kosu"}
    assert inputs["tur"]["type"] == "choice" and inputs["tur"]["default"] == "prova"
    assert inputs["tur"]["options"] == ["prova", "gercek", "rapor"]
    assert inputs["onay"]["default"] == "" and inputs["kaynak_kosu"]["default"] == ""
    assert inputs["prova_boyut"]["default"] == "tam" and inputs["prova_boyut"]["options"] == ["tam", "kucuk"]
    assert lock_v2.CONFIRMATION in inputs["onay"]["description"]


@pytest.mark.parametrize(("tur", "title", "kind", "prefix"), [
    ("prova", "PROVA - v2 koşu", "prova", "prova-v2"), ("", "PROVA - v2 koşu", "prova", "prova-v2"),
    ("başka", "PROVA - v2 koşu", "prova", "prova-v2"), ("GERCEK", "PROVA - v2 koşu", "prova", "prova-v2"),
    ("gercek", "GERÇEK - v2 koşu", "gercek", "backtest-v2"), ("rapor", "RAPOR - v2 koşu", "rapor", "backtest-v2"),
])
def test_run_name_kind_and_artifact_prefix_agree_with_the_lock(tur, title, kind, prefix) -> None:
    data = _load()
    head, _sep, tail = data["run-name"].partition("}}")
    name = _evaluate(head + "}}", tur) + tail
    assert name == title and v1_lock.run_kind(name) == kind
    assert _evaluate(data["env"]["TUR"], tur) == kind
    assert _evaluate(data["env"]["ONEK"], tur) == prefix
    # Gerçek artifact okuyan tür hiçbir zaman PROVA adını almaz; prova artifact'ı kilide hiç girmez.
    assert (kind in ("gercek", "rapor")) == (not name.startswith(v1_lock.PROVA_PREFIX))
    assert (prefix + "-hukum-a1").startswith(lock_v2.HUKUM_ARTIFACT) == (kind != "prova")
    assert (prefix + "-attempt-a1").startswith(lock_v2.ATTEMPT_ARTIFACT) == (kind != "prova")


@pytest.mark.parametrize(("value", "size"), [("tam", "tam"), ("kucuk", "kucuk"), ("", "tam"), ("x", "tam")])
def test_prova_size_defaults_to_full(value, size) -> None:
    assert _evaluate(_load()["env"]["BOYUT"], value, "prova_boyut") == size


# --- izinler, secret, eşzamanlılık, süre ---------------------------------------------------


def test_permissions_are_minimal() -> None:
    data = _load()
    assert data["permissions"] == {"contents": "read", "actions": "read"}
    for job in data["jobs"].values():
        assert "permissions" not in job


@pytest.mark.parametrize("word", ["secrets.", "DATABASE_URL", "TELEGRAM", "HC_PING", "healthchecks", "hc-ping",
                                  "BACKUP_PASSPHRASE", "EVDS_API_KEY", "CLOUDFLARE", "WORKER_GITHUB_TOKEN",
                                  "BUDGET_TRY"])
def test_no_secret_is_given(word) -> None:
    assert word.lower() not in _text().lower()


def test_only_the_run_token_and_the_confirmation_reach_the_steps() -> None:
    data = _load()
    assert set(data["env"]) == {"TUR", "ONEK", "BOYUT", "KAYNAK"}
    for job in data["jobs"].values():
        assert "env" not in job
        for step in job["steps"]:
            env = step.get("env") or {}
            assert set(env) <= {"GH_TOKEN", "ONAY"}, step
            if "GH_TOKEN" in env:
                assert env["GH_TOKEN"] == "${{ github.token }}"
            if "ONAY" in env:
                assert env["ONAY"] == "${{ inputs.onay }}"
            token = (step.get("with") or {}).get("github-token")
            assert token in (None, "${{ github.token }}")


def test_one_run_at_a_time_and_never_cancelled() -> None:
    data = _load()
    assert data["concurrency"] == {"group": "backtest-v2-run", "cancel-in-progress": False}
    v1 = yaml.safe_load(Path(".github/workflows/backtest_run.yml").read_text(encoding="utf-8"))
    assert data["concurrency"]["group"] != v1["concurrency"]["group"]


def test_every_job_has_a_time_limit() -> None:
    limits = {name: job["timeout-minutes"] for name, job in _load()["jobs"].items()}
    assert limits == {"guard": 30, "hukum": 180, "rapor": 15}


# --- sıra ve kilit -------------------------------------------------------------------------


def test_job_order_and_conditions() -> None:
    jobs = _load()["jobs"]
    assert list(jobs) == ["guard", "hukum", "rapor"]
    assert jobs["hukum"]["name"] == lock_v2.HUKUM_JOB
    assert jobs["hukum"]["needs"] == "guard" and jobs["hukum"]["if"] == "inputs.tur != 'rapor'"
    assert set(jobs["rapor"]["needs"]) == {"guard", "hukum"}
    condition = " ".join(jobs["rapor"]["if"].split())
    assert condition.startswith("always() &&")
    assert "(inputs.tur != 'rapor' && needs.hukum.result == 'success')" in condition
    assert "(inputs.tur == 'rapor' && needs.guard.result == 'success')" in condition


@pytest.mark.parametrize("job", ["guard", "hukum", "rapor"])
def test_the_lock_runs_before_any_package_or_artifact_is_read(job) -> None:
    steps = _steps(job)
    lock = next(i for i, s in enumerate(steps) if "src.backtest.v2.lock_v2" in str(s.get("run")))
    reads = [i for i, s in enumerate(steps)
             if "download-artifact" in str(s.get("uses")) or "src.backtest.v2.run" in str(s.get("run"))]
    assert reads and min(reads) > lock


@pytest.mark.parametrize("job", ["guard", "hukum"])
def test_real_package_is_downloaded_only_in_the_real_kind(job) -> None:
    downloads = [s for s in _steps(job) if "download-artifact" in str(s.get("uses"))]
    assert len(downloads) == 1
    step = downloads[0]
    assert step["if"] == "env.TUR == 'gercek'"
    assert step["with"]["name"] == lock_v2.SOURCE_ARTIFACT
    assert int(step["with"]["run-id"]) == lock_v2.SOURCE_RUN_ID
    synthetic = [s for s in _steps(job) if "prova-data" in str(s.get("run"))]
    assert len(synthetic) == 1 and synthetic[0]["if"] == "env.TUR == 'prova'"


def test_real_lock_jobs_and_commands() -> None:
    guard = next(s for s in _steps("guard") if "lock_v2" in str(s.get("run")))["run"]
    assert "gercek) python -m src.backtest.v2.lock_v2 --job guard --out attempt" in guard
    assert "rapor) python -m src.backtest.v2.lock_v2 --job raporonly" in guard
    assert "*) python -m src.backtest.v2.lock_v2 --job prova" in guard
    hukum = next(s for s in _steps("hukum") if "lock_v2" in str(s.get("run")))["run"]
    assert "--job hukum --out attempt" in hukum and "--job prova" in hukum
    rapor = next(s for s in _steps("rapor") if "lock_v2" in str(s.get("run")))["run"]
    assert "gercek) python -m src.backtest.v2.lock_v2 --job rapor" in rapor
    for job in ("guard", "hukum"):
        attempt = next(s for s in _steps(job) if "v2.run attempt" in str(s.get("run")))["run"]
        assert "--kind gercek --data data/bundle --pre attempt/pre.json" in attempt


def test_real_units_use_no_size_or_expect_switch() -> None:
    for step in _steps("hukum"):
        for line in str(step.get("run") or "").splitlines():
            if "gercek)" in line and ("units" in line or "verdict" in line):
                assert "--size" not in line and "--expect" not in line, line


def test_hukum_uploads_last_and_only_on_success() -> None:
    steps = _steps("hukum")
    assert "upload-artifact" in steps[-1]["uses"]
    assert all("upload-artifact" not in str(step.get("uses")) for step in steps[:-1])
    for step in steps:
        assert "always()" not in str(step.get("if", "")) and "failure()" not in str(step.get("if", ""))
        assert "continue-on-error" not in step
        assert "GITHUB_STEP_SUMMARY" not in str(step.get("run") or "")
        assert "--summary" not in str(step.get("run") or "")


def test_no_step_continues_on_error() -> None:
    for job in _load()["jobs"].values():
        for step in job["steps"]:
            assert "continue-on-error" not in step


def test_artifact_names_carry_the_job_and_attempt() -> None:
    names = {}
    for job_name, job in _load()["jobs"].items():
        for step in job["steps"]:
            if "upload-artifact" in str(step.get("uses")):
                names[job_name] = step["with"]["name"]
                assert step["with"]["retention-days"] == 90
                assert step["with"]["if-no-files-found"] == "error"
    assert names == {
        "guard": "${{ env.ONEK }}-attempt-a${{ github.run_attempt }}",
        "hukum": "${{ env.ONEK }}-hukum-a${{ github.run_attempt }}",
        "rapor": "${{ env.ONEK }}-rapor-a${{ github.run_attempt }}",
    }


def test_report_reads_this_run_or_the_source_run() -> None:
    download = next(s for s in _steps("rapor") if "download-artifact" in str(s.get("uses")))
    assert download["with"]["pattern"] == "${{ env.ONEK }}-hukum-a*"
    assert download["with"]["run-id"] == "${{ env.TUR == 'rapor' && env.KAYNAK || github.run_id }}"


def test_inputs_never_go_inline_into_shell() -> None:
    for job in _load()["jobs"].values():
        for step in job["steps"]:
            assert "inputs." not in str(step.get("run") or ""), step
            assert "${{" not in str(step.get("run") or ""), step


def test_full_history_is_checked_out_for_the_code_freeze() -> None:
    for job in _load()["jobs"].values():
        checkout = job["steps"][0]
        assert checkout["uses"].startswith("actions/checkout@") and checkout["with"]["fetch-depth"] == 0


def test_v1_modules_and_files_are_not_used() -> None:
    text = _text()
    for v1 in ("src.backtest.run ", "src.backtest.lock ", "src.backtest.wf", "backtest/frozen.json",
               "backtest/LOCK.json", "backtest_run.yml", "backtest-hukum", "backtest-attempt"):
        assert v1 not in text, v1
    for line in text.splitlines():
        if "python -m " in line:
            assert re.search(r"python -m src\.backtest\.v2\.(run|lock_v2) ", line), line


# --- paket sürümleri (requirements-backtest-v2.txt) ----------------------------------------

PIN_COMMAND = "pip install -r requirements.txt -c requirements-backtest-v2.txt"


@pytest.mark.parametrize("job", ["guard", "hukum", "rapor"])
def test_every_job_installs_with_the_pinned_versions(job) -> None:
    installs = [s for s in _steps(job) if "pip install" in str(s.get("run"))]
    assert len(installs) == 1 and installs[0]["run"].strip() == PIN_COMMAND
    setup = next(s for s in _steps(job) if "setup-python" in str(s.get("uses")))
    assert setup["with"]["python-version"] == "3.12"
    assert "requirements-backtest-v2.txt" in setup["with"]["cache-dependency-path"]
    lock = next(i for i, s in enumerate(_steps(job)) if "src.backtest.v2.lock_v2" in str(s.get("run")))
    assert _steps(job).index(installs[0]) < lock


def test_no_other_pip_install_in_the_v2_workflow() -> None:
    lines = [line.strip() for line in _text().splitlines() if "pip install" in line]
    assert lines == [f"run: {PIN_COMMAND}"] * 3


def test_no_other_workflow_uses_the_v2_pins() -> None:
    for path in sorted(Path(".github/workflows").glob("*.yml")):
        if path != WORKFLOW:
            assert "requirements-backtest-v2" not in path.read_text(encoding="utf-8"), path


# --- gerçek paket yolu (v1 backtest_run.yml ile aynı indirme) ------------------------------


def _v1_data_download() -> dict:
    v1 = yaml.safe_load(Path(".github/workflows/backtest_run.yml").read_text(encoding="utf-8"))
    steps = [s for s in v1["jobs"]["guard"]["steps"] if "download-artifact" in str(s.get("uses"))]
    assert len(steps) == 1
    return steps[0]


def test_every_real_package_download_matches_the_v1_step() -> None:
    """§2.1: paket v1 dondurma koşusunun artifact'ı. v2 adımı v1 adımıyla aynı action sürümünü
    ve aynı klasörü (data) kullanır; ad ve koşu numarası sabit (v1'de wf.py çıktısı)."""
    v1 = _v1_data_download()
    real = [s for job in _load()["jobs"].values() for s in job["steps"]
            if "download-artifact" in str(s.get("uses")) and s.get("if") == "env.TUR == 'gercek'"]
    named = [s for job in _load()["jobs"].values() for s in job["steps"]
             if (s.get("with") or {}).get("name") == lock_v2.SOURCE_ARTIFACT]
    assert len(real) == 2 and real == named
    for step in real:
        assert step["uses"] == v1["uses"] == "actions/download-artifact@v7"
        assert step["with"]["path"] == v1["with"]["path"] == "data"
        assert step["with"]["name"] == "backtest-frozen" == lock_v2.SOURCE_ARTIFACT
        assert int(step["with"]["run-id"]) == 51931110484 == lock_v2.SOURCE_RUN_ID
        assert step["with"]["github-token"] == v1["with"]["github-token"]
        assert "pattern" not in step["with"]


def test_every_real_data_command_reads_data_bundle() -> None:
    """İndirme data/ altına; paket data/bundle (v1 ile aynı düzen). Her --kind gercek veri komutu
    --data data/bundle kullanır."""
    found = 0
    for job in _load()["jobs"].values():
        for step in job["steps"]:
            for line in str(step.get("run") or "").splitlines():
                if "--kind gercek" not in line:
                    continue
                command = re.search(r"src\.backtest\.v2\.run (\S+)", line)
                assert command, line
                if command.group(1) in ("attempt", "units", "verdict"):
                    assert re.search(r"--data data/bundle(\s|$)", line), line
                    assert line.count("--data ") == 1, line
                    found += 1
    assert found == 4  # guard attempt; hukum attempt, units, verdict
