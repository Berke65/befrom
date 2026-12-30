"""Deneme kaydından ÖNCE düşen gerçek koşunun düzeltilmesi (D4c; docs/BACKTEST_V2.md §14 kod hatası
istisnası; src/backtest/v2/lock_v2.check_unrecorded_fix, src/backtest/v2/github_v2.py).

Geçici GERÇEK bir git deposu kurulur (dondurma, düzeltme, fixes.json gerçek commit'ler); kilidin git
işlevleri monkeypatch'siz o depoda çalışır. GitHub sahtedir: koşu listesi Run nesneleri, deneme ve
iş/adım listesi GitHub API'sinin JSON biçiminde (github_v2 ayrıştırıcısı da sınanır). Gerçek paket,
gerçek GitHub ve gerçek saat kullanılmaz; parametre özeti ve parmak izi sabit değerlerle değiştirilir.

Şartlar (hepsi gerekir): a) koşu ve deneme var, bu workflow'un, gerçek, bitmiş, failure; b) commit =
failed_commit; c) deneme kaydı yükleme adımı başarıyla bitmemiş, guard'dan sonraki iş başlamamış;
d) koşuda deneme kaydı artifact'ı yok; e) hiçbir koşuda hüküm yok; f) parametre, belge blob'u ve
parmak izi dondurma commit'indeki ve bugünkü frozen.json ile aynı; g) değişen dosyalar düzeltme
izninde. Yeni dondurma (frozen.json'ı değiştirmek ya da yeniden eklemek) RET kalır.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
import yaml
from src.backtest.github import ApiError
from src.backtest.lock import Artifact, Job, Run, Undetermined
from src.backtest.v2 import github_v2
from src.backtest.v2 import lock_v2 as L

ROOT = Path(__file__).resolve().parents[1]
V1_FREEZE = json.loads((ROOT / L.V1_LOCK_FILE).read_text(encoding="utf-8"))["freeze_commit"]
PARAMS, PRINT = "p" * 64, "r" * 64
OK_TIME = datetime(2027, 1, 15, 12, 0, tzinfo=L.TZ)
CURRENT = 990
WF_PATH = f"{L.RUN_WORKFLOW}@refs/heads/test/v2-plan"


# --- gerçek git deposu --------------------------------------------------------------------------


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=befrom-test", "-c", "user.email=test@example.invalid", "-c", "core.autocrlf=false",
         *args], cwd=repo, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def commit(repo: Path, message: str, files: dict[str, str] | None = None, remove: tuple[str, ...] = ()) -> str:
    for path, text in (files or {}).items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    for path in remove:
        git(repo, "rm", "-q", path)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def record_text(repo: Path, *, params: str = PARAMS, fingerprint: str = PRINT) -> str:
    v1 = json.loads((repo / L.V1_FROZEN_FILE).read_text(encoding="utf-8"))
    with contextlib.chdir(repo):
        blob = L.doc_blob()
    return json.dumps(L.build_record(v1, doc_blob=blob, params_sha256=params, fingerprint=fingerprint),
                      sort_keys=True, ensure_ascii=False, indent=2) + "\n"


def fixes_text(*entries: dict) -> str:
    return json.dumps({"fixes": list(entries)}, ensure_ascii=False, indent=2) + "\n"


def entry(run_id: int, failed_commit: str, attempt: int = 1, **changes) -> dict:
    made = {"run_id": run_id, "run_attempt": attempt, "failed_commit": failed_commit,
            "reason": "kayıttan önce çökme", "error": "HATA: KeyError · src/backtest/v2/run.py:170 (load)"}
    made.update(changes)
    return made


# --- sahte GitHub --------------------------------------------------------------------------------


def step(name: str, conclusion: str | None, status: str = "completed") -> dict:
    return {"name": name, "status": status, "conclusion": conclusion, "number": 1}


def guard_steps(upload: str | None = "skipped", upload_status: str = "completed") -> list[dict]:
    return [step("Set up job", "success"), step("Run actions/checkout@v7", "success"),
            step("Run actions/setup-python@v7", "success"), step("Bağımlılıklar (v2 sürümleri sabit)", "success"),
            step("Kilit (paket açılmadan önce)", "success"),
            step("Gerçek paketi indir (yalnız gerçek, kilitten sonra)", "success"),
            step("Sentetik paket (yalnız prova)", "skipped"),
            step("Paket doğrulama ve deneme kaydı", "failure"),
            step(L.ATTEMPT_UPLOAD_STEP, upload, upload_status), step("Complete job", "success")]


def raw_job(run_id: int, attempt: int, name: str, status: str, conclusion: str | None, steps: list[dict]) -> dict:
    return {"id": run_id * 10 + len(name), "run_id": run_id, "run_attempt": attempt, "name": name,
            "status": status, "conclusion": conclusion, "steps": steps}


def raw_detail(run_id: int, sha: str, attempt: int = 1, *, title: str = "GERÇEK - v2 koşu",
               status: str = "completed", conclusion: str | None = "failure", path: str = WF_PATH,
               jobs: list[dict] | None = None) -> dict:
    if jobs is None:
        jobs = [raw_job(run_id, attempt, "guard", "completed", "failure", guard_steps()),
                raw_job(run_id, attempt, "hukum", "completed", "skipped", []),
                raw_job(run_id, attempt, "rapor", "completed", "skipped", [])]
    return {"attempt": {"id": run_id, "run_attempt": attempt, "display_title": title, "head_sha": sha,
                        "path": path, "status": status, "conclusion": conclusion}, "jobs": jobs}


def job(name: str, conclusion: str | None = "success", status: str = "completed") -> Job:
    return Job(name, status, conclusion)


def run(run_id: int, sha: str, *, title: str = "GERÇEK - v2 koşu", status: str = "completed",
        conclusion: str | None = "failure", attempts: dict | None = None, artifacts: list | None = None,
        path: str = L.RUN_WORKFLOW) -> Run:
    attempts = {1: [job("guard", "failure"), job("hukum", "skipped"), job("rapor", "skipped")]} \
        if attempts is None else attempts
    return Run(id=run_id, title=title, head_sha=sha, status=status, conclusion=conclusion, run_attempt=max(attempts),
               attempts=attempts, artifacts=[] if artifacts is None else artifacts, path=path)


def source_run() -> Run:
    return run(L.SOURCE_RUN_ID, V1_FREEZE, title="GERÇEK - veri dondur", conclusion="success",
               attempts={1: [job("freeze")]}, artifacts=[Artifact(7, L.SOURCE_ARTIFACT, False)],
               path=L.SOURCE_WORKFLOW)


class FakeGitHub:
    """v1 Api arayüzü (runs, run, read_attempt) + github_v2'nin kullandığı get ve sayfalı okuma."""

    def __init__(self, runs: list[Run], details: dict | None = None, records: dict | None = None,
                 broken: str | None = None):
        self._runs = runs
        self.details = details or {}
        self.records = records or {}
        self.broken = broken
        self.detail_reads: list[tuple[int, int]] = []

    def runs(self, workflow_file: str) -> list[Run]:
        assert workflow_file == "backtest_v2_run.yml"
        return self._runs

    def run(self, run_id: int) -> Run:
        assert run_id == L.SOURCE_RUN_ID
        return source_run()

    def read_attempt(self, artifact: Artifact) -> dict:
        return self.records[artifact.id]

    def _key(self, path: str) -> tuple[int, int]:
        found = re.fullmatch(r"actions/runs/(\d+)/attempts/(\d+)(/jobs)?", path)
        assert found, path
        key = (int(found[1]), int(found[2]))
        if key not in self.details:
            raise ApiError("GitHub HTTP 404")
        return key

    def get(self, path: str) -> dict:
        if self.broken == "deneme":
            raise ApiError("GitHub HTTP 502")
        key = self._key(path)
        self.detail_reads.append(key)
        return self.details[key]["attempt"]

    def _pages(self, path: str, key: str) -> list[dict]:
        assert key == "jobs"
        if self.broken == "sayfa":
            raise ApiError("eksik sayfa: 2 / 3")
        return self.details[self._key(path.removesuffix("/jobs") + "/jobs")]["jobs"]


# --- dünya ---------------------------------------------------------------------------------------


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Dondurulmuş gerçek depo; koşu 900 dondurma commit'inde deneme kaydından önce düştü."""
    from src.backtest.v2 import run as v2run

    repo = tmp_path / "depo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "backtest").mkdir()
    shutil.copy(ROOT / L.V1_FROZEN_FILE, repo / L.V1_FROZEN_FILE)
    shutil.copy(ROOT / L.V1_LOCK_FILE, repo / L.V1_LOCK_FILE)
    commit(repo, "kod", {"src/backtest/v2/run.py": "X = 1\n", "docs/BACKTEST_V2.md": "ön kayıt\n",
                         "tests/test_x.py": "def test_x(): pass\n", "src/config.py": "X = 1\n"})
    freeze = commit(repo, "v2 dondurma", {L.FROZEN_FILE: record_text(repo)})
    monkeypatch.chdir(repo)
    state = {"repo": repo, "freeze": freeze, "params": PARAMS, "print": PRINT, "runs": [run(900, freeze)],
             "details": {(900, 1): raw_detail(900, freeze)}, "records": {}, "broken": None}
    monkeypatch.setattr(v2run, "parameters_sha", lambda: state["params"])
    monkeypatch.setattr(v2run, "fingerprint", lambda: state["print"])

    def api(repo_name, token):
        head = git(repo, "rev-parse", "HEAD")
        current = run(CURRENT, head, status="in_progress", conclusion=None,
                      attempts={1: [job("guard", None, "in_progress")]})
        made = FakeGitHub([current, *state["runs"]], state["details"], state["records"], state["broken"])
        state["api"] = made
        return made

    monkeypatch.setattr(L, "_api", api)
    return state


def fix(world, *entries: dict, files: dict[str, str] | None = None) -> str:
    number = git(world["repo"], "rev-list", "--count", "HEAD")
    changed = {"src/backtest/v2/run.py": f"X = 1  # düzeltme {number}\n", L.FIXES_FILE: fixes_text(*entries)}
    changed.update(files or {})
    return commit(world["repo"], "v2 kod düzeltmesi", changed)


def guard(world, capsys) -> tuple[int, str]:
    capsys.readouterr()
    head = git(world["repo"], "rev-parse", "HEAD")
    env = {"TUR": "gercek", "ONAY": L.CONFIRMATION, "GITHUB_RUN_ID": str(CURRENT), "GITHUB_RUN_ATTEMPT": "1",
           "GITHUB_SHA": head, "GITHUB_REPOSITORY": "o/r", "GH_TOKEN": "t"}
    code = L.main(["--job", "guard"], now=OK_TIME, env=env)
    return code, capsys.readouterr().out


def refused(world, capsys, *messages: str) -> str:
    code, out = guard(world, capsys)
    assert code == 1, out
    for message in messages:
        assert message in out, out
    return out


# --- kabul ---------------------------------------------------------------------------------------


def test_end_to_end_fix_after_a_failure_before_the_record_is_accepted(world, capsys):
    fix(world, entry(900, world["freeze"]))
    code, out = guard(world, capsys)
    assert code == 0, out
    assert "kilit: izin (guard)" in out
    assert world["api"].detail_reads == [(900, 1)]


def test_without_a_fix_the_same_code_reruns(world, capsys):
    """Düzeltme yokken aynı commit'le yeni koşu: kayıttan önce düşen koşu engel değil (teknik hata)."""
    code, out = guard(world, capsys)
    assert code == 0, out
    assert world["api"].detail_reads == []  # fixes.json yok: ek okuma yok


def test_two_failures_before_the_record_in_a_row_are_accepted(world, capsys):
    first = fix(world, entry(900, world["freeze"]))
    world["runs"].append(run(901, first))
    world["details"][(901, 1)] = raw_detail(901, first)
    fix(world, entry(900, world["freeze"]), entry(901, first))
    code, out = guard(world, capsys)
    assert code == 0, out


def test_rerun_of_the_same_run_failing_before_the_record_twice_is_accepted(world, capsys):
    freeze = world["freeze"]
    world["runs"] = [run(900, freeze, attempts={n: [job("guard", "failure"), job("hukum", "skipped")]
                                                for n in (1, 2)})]
    world["details"][(900, 2)] = raw_detail(900, freeze, 2)
    fix(world, entry(900, freeze), entry(900, freeze, 2))
    code, out = guard(world, capsys)
    assert code == 0, out


def _verified_after(world) -> str:
    """900 kayıttan önce düştü, düzeltildi; 901 düzeltilmiş commit'le kaydı yükledi, hukum düştü."""
    first = fix(world, entry(900, world["freeze"]))
    world["runs"].append(run(901, first, attempts={1: [job("guard"), job("hukum", "failure"), job("rapor", "skipped")]},
                             artifacts=[Artifact(31, f"{L.ATTEMPT_ARTIFACT}1", False)]))
    world["records"][31] = {"kind": "gercek", "run_id": 901, "run_attempt": 1, "commit": first,
                            "data_sha256": L.BUNDLE_SHA, "params_sha256": PARAMS, "fingerprint": PRINT}
    return first


def test_failure_before_the_record_then_a_crash_after_the_record_follows_the_existing_rule(world, capsys):
    first = _verified_after(world)
    fix(world, entry(900, world["freeze"]), entry(901, first))
    code, out = guard(world, capsys)
    assert code == 0, out
    assert "önceki doğrulanmış deneme: 1; ilk: 901/1" in out


def test_failure_before_the_record_then_an_unrecorded_fix_of_a_verified_attempt_is_refused(world, capsys):
    _verified_after(world)
    fix(world, entry(900, world["freeze"]))
    refused(world, capsys, "koşu 901/1 başka commit'le yapılmış ve backtest/v2/fixes.json'da kaydı yok")


def test_verified_attempt_with_a_different_parameter_digest_is_still_refused(world, capsys):
    first = _verified_after(world)
    world["records"][31]["params_sha256"] = "q" * 64
    fix(world, entry(900, world["freeze"]), entry(901, first))
    refused(world, capsys, "parametre özeti ilk doğrulanmış denemeyle aynı değil")


# --- a) koşu ve deneme -----------------------------------------------------------------------------


def _accepted_fix(world) -> None:
    fix(world, entry(900, world["freeze"]))


def test_a_run_not_on_github_is_refused(world, capsys):
    world["runs"] = []
    world["details"] = {}
    _accepted_fix(world)
    refused(world, capsys, "koşu GitHub'da bu workflow'un koşuları arasında yok")


@pytest.mark.parametrize(("change", "message"), [
    ({"title": "PROVA - v2 koşu"}, "deneme bu workflow'un gerçek denemesi değil"),
    ({"path": ".github/workflows/backtest_freeze.yml@refs/heads/main"}, "deneme bu workflow'un gerçek denemesi değil"),
    ({"status": "in_progress", "conclusion": None}, "deneme bitmiş ve sonucu failure değil"),
    ({"conclusion": "cancelled"}, "deneme bitmiş ve sonucu failure değil"),
    ({"conclusion": "success"}, "deneme bitmiş ve sonucu failure değil"),
])
def test_a_attempt_that_is_not_a_finished_failed_real_attempt_of_this_workflow_is_refused(world, capsys, change,
                                                                                           message):
    world["details"][(900, 1)] = raw_detail(900, world["freeze"], **change)
    _accepted_fix(world)
    refused(world, capsys, message)


@pytest.mark.parametrize("change", [{"title": "PROVA - v2 koşu"}, {"path": L.SOURCE_WORKFLOW}])
def test_a_run_that_is_prova_or_of_another_workflow_is_refused(world, capsys, change):
    world["runs"] = [run(900, world["freeze"], **change)]
    _accepted_fix(world)
    refused(world, capsys, "koşu bu workflow'un gerçek koşusu değil")


def test_a_attempt_number_beyond_the_run_is_refused(world, capsys):
    fix(world, entry(900, world["freeze"], attempt=2))
    refused(world, capsys, "deneme numarası koşuda yok")


# --- b) commit ------------------------------------------------------------------------------------


def test_b_failed_commit_that_is_not_the_attempt_commit_is_refused(world, capsys):
    fix(world, entry(900, "b" * 40))
    refused(world, capsys, "denemenin commit'i kayıttaki failed_commit değil")


# --- c) iş ve adım listesi -------------------------------------------------------------------------


def _jobs(world, guard_job: dict | None, *later: dict) -> None:
    world["details"][(900, 1)] = raw_detail(900, world["freeze"], jobs=[j for j in (guard_job, *later) if j])


def _guard(upload: str | None = "skipped", **kw) -> dict:
    return raw_job(900, 1, "guard", "completed", "failure", guard_steps(upload, **kw))


SKIPPED_HUKUM = raw_job(900, 1, "hukum", "completed", "skipped", [])


def test_c_record_upload_step_finished_successfully_is_refused(world, capsys):
    """Deneme kaydı yüklenmiş, sonra artifact silinmiş: kayıt yok sayılmaz."""
    _jobs(world, _guard("success"), SKIPPED_HUKUM)
    _accepted_fix(world)
    refused(world, capsys, "'Deneme kaydı' adımı başarıyla bitmiş")


@pytest.mark.parametrize(("status", "conclusion", "steps"), [
    ("in_progress", None, [step("Set up job", "success"), step("Kilit (paket açılmadan önce)", None, "in_progress")]),
    ("completed", "failure", [step("Set up job", "success"), step("Birimler (K1, K2, K3; hüküm ve tekrar)", "failure")]),
    ("completed", "cancelled", [step("Set up job", "success")]),
    ("completed", "skipped", [step("Set up job", "success")]),
])
def test_c_record_deleted_but_a_computing_job_started_is_refused(world, capsys, status, conclusion, steps):
    _jobs(world, _guard("failure"), raw_job(900, 1, "hukum", status, conclusion, steps))
    _accepted_fix(world)
    refused(world, capsys, "guard'dan sonraki 'hukum' işi başlamış")


def test_c_any_later_job_started_is_refused(world, capsys):
    _jobs(world, _guard(), SKIPPED_HUKUM, raw_job(900, 1, "rapor", "completed", "success", [step("x", "success")]))
    _accepted_fix(world)
    refused(world, capsys, "guard'dan sonraki 'rapor' işi başlamış")


@pytest.mark.parametrize(("jobs", "message"), [
    (lambda: [SKIPPED_HUKUM], "tam bir 'guard' işi bekleniyordu, 0 var"),
    (lambda: [_guard(), _guard(), SKIPPED_HUKUM], "tam bir 'guard' işi bekleniyordu, 2 var"),
    (lambda: [_guard()], "'hukum' işi listede yok"),
    (lambda: [raw_job(900, 1, "guard", "completed", "failure", guard_steps()[:5]), SKIPPED_HUKUM],
     "tam bir 'Deneme kaydı' adımı bekleniyordu, 0 var"),
    (lambda: [_guard(None, upload_status="in_progress"), SKIPPED_HUKUM], "'Deneme kaydı' adımı bitmemiş"),
])
def test_c_unreadable_or_ambiguous_job_list_is_refused(world, capsys, jobs, message):
    _jobs(world, None, *jobs())
    _accepted_fix(world)
    refused(world, capsys, "durum belirlenemedi", message)


def test_c_failed_upload_step_is_accepted(world, capsys):
    """Yükleme adımı düştüyse (attempt.json yazılmadı, if-no-files-found: error) ve kayıt yoksa kabul."""
    _jobs(world, _guard("failure"), SKIPPED_HUKUM)
    _accepted_fix(world)
    code, out = guard(world, capsys)
    assert code == 0, out


# --- API yanıtı eksik ------------------------------------------------------------------------------


@pytest.mark.parametrize("broken", ["deneme", "sayfa"])
def test_missing_api_answer_is_refused(world, capsys, broken):
    world["broken"] = broken
    _accepted_fix(world)
    refused(world, capsys, "doğrulanmış bir deneme değil", "durum belirlenemedi")


def test_attempt_not_found_on_the_api_is_refused(world, capsys):
    world["details"] = {}
    _accepted_fix(world)
    refused(world, capsys, "durum belirlenemedi (GitHub HTTP 404)")


@pytest.mark.parametrize("damage", [
    lambda d: d["attempt"].pop("conclusion"),
    lambda d: d["attempt"].update(head_sha="kısa"),
    lambda d: d["attempt"].update(run_attempt=2),
    lambda d: d["attempt"].pop("display_title"),
    lambda d: d["jobs"][0].pop("steps"),
    lambda d: d["jobs"][1].pop("steps"),
    lambda d: d["jobs"][1].update(steps=None),
    lambda d: d["jobs"][0]["steps"][8].pop("conclusion"),
    lambda d: d["jobs"][1].update(run_attempt=2),
    lambda d: d["jobs"][1].update(run_id=1),
])
def test_incomplete_api_answer_is_refused(world, capsys, damage):
    damage(world["details"][(900, 1)])
    _accepted_fix(world)
    refused(world, capsys, "durum belirlenemedi")


@pytest.mark.parametrize(("damage", "message"), [
    (lambda d: d["jobs"][1].pop("steps"), "'hukum' işinin adımları okunamadı"),
    (lambda d: d["jobs"][0].update(steps=["x"]), "'guard' işinin adımları okunamadı"),
    (lambda d: d["attempt"].update(id=901), "cevap başka bir denemeye ait"),
    (lambda d: d["jobs"][2].update(run_attempt=3), "iş başka bir denemeye ait"),
    (lambda d: d["attempt"].pop("conclusion"), "'conclusion' yok"),
    (lambda d: d["attempt"].update(status=None), "'status' okunamadı"),
    (lambda d: d["attempt"].update(head_sha="g" * 40), "commit okunamadı"),
])
def test_parser_refuses_each_incomplete_field(world, damage, message):
    raw = raw_detail(900, world["freeze"])
    assert github_v2.parse_attempt(raw["attempt"], raw["jobs"], 900, 1).path == L.RUN_WORKFLOW
    damage(raw)
    with pytest.raises(Undetermined, match=re.escape(message)):
        github_v2.parse_attempt(raw["attempt"], raw["jobs"], 900, 1)


# --- d) deneme kaydı artifact'ı ------------------------------------------------------------------


def _direct(world, runs: list[Run], **pinned) -> list[str]:
    """check_unrecorded_fix'in kendisi (kilit check_start'tan önce deneme kayıtlarını okur; süresi
    dolmuş kayıt orada da RET olur, bu yüzden d şartı doğrudan sınanır)."""
    values = {"frozen_at_freeze": {"params_sha256": PARAMS, "doc_blob": "b", "rules_fingerprint": PRINT},
              "frozen_now": {"params_sha256": PARAMS, "doc_blob": "b", "rules_fingerprint": PRINT},
              "doc_blob": "b", "params_sha256": PARAMS, "fingerprint": PRINT}
    values.update(pinned)
    api = FakeGitHub(runs, world["details"])
    return L.check_unrecorded_fix(entry(900, world["freeze"]), runs,
                                  lambda rid, n: github_v2.read_attempt_detail(api, rid, n), L.Pinned(**values))


def test_direct_check_accepts_the_clean_case(world):
    assert _direct(world, [run(900, world["freeze"])]) == []


@pytest.mark.parametrize(("artifact", "message"), [
    (Artifact(5, f"{L.ATTEMPT_ARTIFACT}1", True), "deneme kaydı artifact'ı süresi dolmuş"),
    (Artifact(5, f"{L.ATTEMPT_ARTIFACT}1", False), "deneme kaydı artifact'ı var"),
    (Artifact(5, f"{L.ATTEMPT_ARTIFACT}2", False), "deneme kaydı artifact'ı var"),
])
def test_d_any_attempt_record_artifact_in_the_run_is_refused(world, artifact, message):
    reasons = _direct(world, [run(900, world["freeze"], artifacts=[artifact])])
    assert any(message in r for r in reasons), reasons


def test_d_expired_or_unreadable_record_also_stops_the_lock(world, capsys):
    world["runs"] = [run(900, world["freeze"], artifacts=[Artifact(5, f"{L.ATTEMPT_ARTIFACT}1", True)])]
    _accepted_fix(world)
    refused(world, capsys, "süresi dolmuş, okunamıyor")


def test_d_unreadable_artifact_list_is_refused(world):
    broken = run(900, world["freeze"])
    broken.artifacts = None
    assert _direct(world, [broken]) == ["durum belirlenemedi (koşu 900: denemeler ya da artifact'lar okunamadı)"]


# --- e) hüküm --------------------------------------------------------------------------------------


@pytest.mark.parametrize("other", [
    lambda: run(950, "c" * 40, artifacts=[Artifact(9, f"{L.HUKUM_ARTIFACT}a1", True)]),
    lambda: run(950, "c" * 40, attempts={1: [job("guard"), job("hukum"), job("rapor", "failure")]}),
])
def test_e_verdict_in_any_run_is_refused(world, capsys, other):
    reasons = _direct(world, [run(900, world["freeze"]), other()])
    assert reasons == ["hüküm üretilmiş (koşu [950])"]
    world["runs"].append(other())
    _accepted_fix(world)
    refused(world, capsys, "hüküm üretilmiş (koşu [950])")


# --- f) dondurulan değerler ---------------------------------------------------------------------


@pytest.mark.parametrize(("pinned", "message"), [
    ({"params_sha256": "q" * 64}, "parametre özeti dondurma commit'indeki frozen.json'dan farklı"),
    ({"doc_blob": "c"}, "belge blob'u dondurma commit'indeki frozen.json'dan farklı"),
    ({"fingerprint": "s" * 64}, "kural parmak izi dondurma commit'indeki frozen.json'dan farklı"),
    ({"fingerprint": None}, "kural parmak izi dondurma commit'indeki frozen.json'dan farklı"),
    ({"frozen_now": {"params_sha256": "q" * 64, "doc_blob": "b", "rules_fingerprint": PRINT}},
     "parametre özeti bugünkü frozen.json'dan farklı"),
])
def test_f_frozen_values_must_match(world, pinned, message):
    reasons = _direct(world, [run(900, world["freeze"])], **pinned)
    assert any(message in r for r in reasons), reasons


def test_f_frozen_record_at_the_freeze_commit_unreadable_is_refused(world):
    reasons = _direct(world, [run(900, world["freeze"])], frozen_at_freeze=None)
    assert reasons == ["durum belirlenemedi (dondurma commit'indeki frozen.json okunamadı)"]


def test_f_changed_parameters_with_a_rewritten_frozen_record_are_refused(world, capsys):
    """frozen.json dondurmadan sonra değişebilir; kayıt yeni parametreye göre yeniden yazılsa da
    karşılaştırma dondurma commit'indeki kayıtla yapılır (bugünkü kontrolleri geçse de RET)."""
    world["params"] = "q" * 64
    fix(world, entry(900, world["freeze"]), files={L.FROZEN_FILE: record_text(world["repo"], params="q" * 64)})
    out = refused(world, capsys, "parametre özeti dondurma commit'indeki frozen.json'dan farklı")
    assert "parametre özeti dondurulandan farklı" not in out  # bugünkü kayıtla uyumlu


def test_f_changed_fingerprint_is_refused(world, capsys):
    world["print"] = "s" * 64
    _accepted_fix(world)
    refused(world, capsys, "kural parmak izi dondurulandan farklı")  # bugünkü kayıt: erken RET
    fix(world, entry(900, world["freeze"]),
        files={L.FROZEN_FILE: record_text(world["repo"], fingerprint="s" * 64)})
    out = refused(world, capsys, "kural parmak izi dondurma commit'indeki frozen.json'dan farklı")
    assert "kural parmak izi dondurulandan farklı" not in out


def test_f_and_g_changed_document_is_refused(world, capsys):
    fix(world, entry(900, world["freeze"]), files={"docs/BACKTEST_V2.md": "ön kayıt\n- değişiklik\n"})
    refused(world, capsys, "belge (docs/BACKTEST_V2.md) dondurulandan farklı")  # bugünkü kayıt: erken RET
    fix(world, entry(900, world["freeze"]), files={L.FROZEN_FILE: record_text(world["repo"])})
    refused(world, capsys, "belge blob'u dondurma commit'indeki frozen.json'dan farklı",
            "dondurmadan sonra izin verilmeyen değişiklik", "docs/BACKTEST_V2.md")


def test_git_show_reads_the_freeze_commit(world):
    later = fix(world, entry(900, world["freeze"]), files={L.FROZEN_FILE: '{"kind": "x"}\n'})
    assert L.git_show_json(world["freeze"])["params_sha256"] == PARAMS
    assert L.git_show_json(later) == {"kind": "x"}
    with pytest.raises(Undetermined):
        L.git_show_json("0" * 40)


# --- g) değişen dosyalar ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["src/config.py", "src/backtest/engine.py", ".github/workflows/backtest_v2_run.yml",
                                  "requirements-backtest-v2.txt", "ROADMAP.md"])
def test_g_fix_outside_the_allowed_files_is_refused(world, capsys, path):
    fix(world, entry(900, world["freeze"]), files={path: "değişti\n"})
    refused(world, capsys, "dondurmadan sonra izin verilmeyen değişiklik", path)


@pytest.mark.parametrize("changes", [{"reason": " "}, {"error": ""}])
def test_empty_reason_or_error_line_is_refused(world, capsys, changes):
    fix(world, entry(900, world["freeze"], **changes))
    refused(world, capsys, "gerekçe ya da hata satırı boş")


@pytest.mark.parametrize("changes", [{"run_id": "900"}, {"run_attempt": None}, {"run_attempt": True}])
def test_unreadable_run_number_in_the_fix_record_is_refused(world, capsys, changes):
    made = entry(900, world["freeze"])
    made.update(changes)
    fix(world, made)
    refused(world, capsys, "koşu ya da deneme numarası okunamadı")


# --- yeni dondurma yolu yok -----------------------------------------------------------------------


def test_refreeze_by_modifying_the_record_is_refused(world, capsys):
    """A: düzeltme + belgeye değişiklik kaydı + frozen.json yeni belge blob'uyla."""
    repo = world["repo"]
    commit(repo, "v2 kod düzeltmesi", {"src/backtest/v2/run.py": "X = 1  # düzeltme\n"})
    commit(repo, "belge: değişiklik kaydı", {"docs/BACKTEST_V2.md": "ön kayıt\n\n- 01.01.2027: yeni dondurma\n"})
    commit(repo, "yeni dondurma (değiştir)", {L.FROZEN_FILE: record_text(repo)})
    refused(world, capsys, "dondurmadan sonra izin verilmeyen değişiklik", "docs/BACKTEST_V2.md",
            "src/backtest/v2/run.py")
    commit(repo, "fixes.json da", {L.FIXES_FILE: fixes_text(entry(900, world["freeze"]))})
    refused(world, capsys, "dondurmadan sonra izin verilmeyen değişiklik", "docs/BACKTEST_V2.md")


def test_refreeze_by_removing_and_adding_the_record_is_refused(world, capsys):
    """B: frozen.json silinip yeniden eklendi (fixes.json olsa da)."""
    repo = world["repo"]
    commit(repo, "v2 kod düzeltmesi", {"src/backtest/v2/run.py": "X = 1  # düzeltme\n",
                                       L.FIXES_FILE: fixes_text(entry(900, world["freeze"]))})
    commit(repo, "kayıt silindi", remove=(L.FROZEN_FILE,))
    commit(repo, "yeni dondurma (ekle)", {L.FROZEN_FILE: record_text(repo)})
    refused(world, capsys, f"{L.FROZEN_FILE} 2 commit'te eklenmiş")


# --- workflow ile bağ ------------------------------------------------------------------------------


def test_workflow_names_match_the_lock():
    """Kilidin aradığı iş ve adım adları workflow'da tam bir kez var (workflow değişirse bu düşer)."""
    workflow = yaml.safe_load((ROOT / L.RUN_WORKFLOW).read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    assert jobs[L.GUARD_JOB]["name"] == L.GUARD_JOB and jobs[L.HUKUM_JOB]["name"] == L.HUKUM_JOB
    uploads = [s for s in jobs[L.GUARD_JOB]["steps"] if s.get("name") == L.ATTEMPT_UPLOAD_STEP]
    assert len(uploads) == 1 and uploads[0]["uses"].startswith("actions/upload-artifact@")
    assert uploads[0]["with"]["name"] == "${{ env.ONEK }}-attempt-a${{ github.run_attempt }}"
    assert jobs[L.HUKUM_JOB]["needs"] == L.GUARD_JOB
    assert set(jobs) == {"guard", "hukum", "rapor"}
    assert workflow["permissions"] == {"contents": "read", "actions": "read"}
