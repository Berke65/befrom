"""v2 tek koşu kilidi (docs/BACKTEST_V2.md §2.1, §14; src/backtest/v2/lock_v2.py).

Gerçek paket, gerçek GitHub ve gerçek saat kullanılmaz: koşu listesi sahte, saat dışarıdan
verilir, dosyalar geçici klasörde (gerçek backtest/v2/frozen.json bu dilimde yok, D5'te yazılır).
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from src.backtest.lock import Artifact, AttemptRecord, Job, Run, Undetermined
from src.backtest.v2 import lock_v2 as L

ROOT = Path(__file__).resolve().parents[1]
HEAD = "h" * 40
FREEZE = "f" * 40
V1_FREEZE = json.loads((ROOT / "backtest/LOCK.json").read_text(encoding="utf-8"))["freeze_commit"]
DOC = "d" * 40
PARAMS = "p" * 64
PRINT = "r" * 64
RUN_ID = 900
OK_TIME = datetime(2027, 1, 15, 12, 0, tzinfo=L.TZ)


def v1_frozen() -> dict:
    return json.loads((ROOT / L.V1_FROZEN_FILE).read_text(encoding="utf-8"))


def record(**changes) -> dict:
    document = L.build_record(v1_frozen(), doc_blob=DOC, params_sha256=PARAMS, fingerprint=PRINT)
    document.update(changes)
    return document


def job(name: str, conclusion: str | None = "success", status: str = "completed") -> Job:
    return Job(name, status, conclusion)


def run(run_id: int, *, title: str = "GERÇEK - v2 koşu", sha: str = HEAD, status: str = "completed",
        conclusion: str | None = "success", attempts: dict | None = None, artifacts: list | None = None) -> Run:
    attempts = {1: [job("guard"), job("hukum"), job("rapor")]} if attempts is None else attempts
    return Run(id=run_id, title=title, head_sha=sha, status=status, conclusion=conclusion,
               run_attempt=max(attempts), attempts=attempts, artifacts=[] if artifacts is None else artifacts,
               path=L.RUN_WORKFLOW)


def current_run(attempt: int = 1, jobs: list | None = None, artifacts: list | None = None, **kw) -> Run:
    attempts = {n: [job("guard"), job("hukum", "failure"), job("rapor", "skipped")] for n in range(1, attempt)}
    attempts[attempt] = jobs or [job("guard", None, "in_progress")]
    return run(RUN_ID, status="in_progress", conclusion=None, attempts=attempts, artifacts=artifacts, **kw)


def attempt_doc(run_id: int, attempt: int, *, commit: str = HEAD, data: str = L.BUNDLE_SHA, params: str = PARAMS,
                fingerprint: str | None = PRINT) -> dict:
    return {"kind": "gercek", "run_id": run_id, "run_attempt": attempt, "commit": commit, "data_sha256": data,
            "params_sha256": params, "fingerprint": fingerprint}


def source_run(*, expired: bool = False, missing: bool = False, **kw) -> Run:
    artifacts = [] if missing else [Artifact(7, L.SOURCE_ARTIFACT, expired)]
    base = dict(title="GERÇEK - veri dondur", sha=V1_FREEZE, attempts={1: [job("freeze")]}, artifacts=artifacts)
    base.update(kw)
    made = run(L.SOURCE_RUN_ID, **base)
    made.path = L.SOURCE_WORKFLOW
    return made


class FakeApi:
    def __init__(self, runs: list[Run], records: dict[int, dict] | None = None, source: Run | None = None):
        self._runs = runs
        self.records = records or {}
        self.source = source_run() if source is None else source
        self.reads: list[str] = []
        self.calls: list[str] = []

    def runs(self, workflow_file: str) -> list[Run]:
        assert workflow_file == "backtest_v2_run.yml"
        self.calls.append("runs")
        return self._runs

    def run(self, run_id: int) -> Run:
        assert run_id == L.SOURCE_RUN_ID
        self.calls.append("run")
        return self.source

    def read_attempt(self, artifact: Artifact) -> dict:
        self.reads.append(artifact.name)
        return self.records[artifact.id]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Her şey yolunda: gerçek koşunun guard'ı izin almalı. Testler tek şeyi bozar."""
    from src.backtest.v2 import run as v2run

    (tmp_path / "backtest/v2").mkdir(parents=True)
    shutil.copy(ROOT / L.V1_FROZEN_FILE, tmp_path / L.V1_FROZEN_FILE)
    shutil.copy(ROOT / L.V1_LOCK_FILE, tmp_path / L.V1_LOCK_FILE)
    (tmp_path / L.FROZEN_FILE).write_text(json.dumps(record()), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    state = {
        "api": FakeApi([current_run()]),
        "added": [FREEZE], "diff": {L.FROZEN_FILE}, "ancestor": True, "head": HEAD, "in_freeze": {L.FROZEN_FILE},
        "doc": DOC, "params": PARAMS, "print": PRINT,
        "env": {"TUR": "gercek", "ONAY": L.CONFIRMATION, "GITHUB_RUN_ID": str(RUN_ID), "GITHUB_RUN_ATTEMPT": "1",
                "GITHUB_SHA": HEAD, "GITHUB_REPOSITORY": "o/r", "GH_TOKEN": "t"},
    }
    monkeypatch.setattr(L, "_api", lambda repo, token: state["api"])
    monkeypatch.setattr(L, "git_added_in", lambda path=L.FROZEN_FILE: list(state["added"]))
    monkeypatch.setattr(L, "git_diff", lambda base, head="HEAD": set(state["diff"]))
    monkeypatch.setattr(L, "git_is_ancestor", lambda base, head: state["ancestor"])
    monkeypatch.setattr(L, "git_head", lambda: state["head"])
    monkeypatch.setattr(L, "git_commit_files", lambda sha: set(state["in_freeze"]))
    monkeypatch.setattr(L, "doc_blob", lambda path=L.DOC_FILE: state["doc"])
    monkeypatch.setattr(v2run, "parameters_sha", lambda: state["params"])
    monkeypatch.setattr(v2run, "fingerprint", lambda: state["print"])
    return state


def start(world, job_name: str = "guard", *, now: datetime = OK_TIME, out: Path | None = None,
          capsys=None) -> int:
    argv = ["--job", job_name] + (["--out", str(out)] if out else [])
    return L.main(argv, now=now, env=world["env"])


def reasons(capsys) -> str:
    return capsys.readouterr().out


# --- temel: her şey yolunda -----------------------------------------------------------------


def test_everything_in_order_allows_the_guard_and_writes_the_pre_record(world, tmp_path, capsys):
    assert start(world, out=tmp_path / "attempt") == 0, reasons(capsys)
    pre = json.loads((tmp_path / "attempt/pre.json").read_text(encoding="utf-8"))
    assert pre == {"kind": "gercek", "run_id": RUN_ID, "run_attempt": 1, "commit": HEAD,
                   "data_sha256": L.BUNDLE_SHA, "params_sha256": PARAMS, "fingerprint": PRINT,
                   "freeze_run_id": L.SOURCE_RUN_ID, "verified": False}
    assert not Path(L.LOCK_FILE).exists()


# --- onay metni -----------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "", None, "gercek v2 kosu 51931110484", "GERCEK V2 KOSU 51931110484 ", " GERCEK V2 KOSU 51931110484",
    "GERCEK V2 KOSU 51931110485", "GERCEK KOSU 51931110484", "GERÇEK V2 KOŞU 51931110484",
    "GERCEK V2 KOSU 51931110484\n",
])
def test_wrong_confirmation_never_starts(world, capsys, text):
    assert L.check_confirmation(text) != []
    world["env"]["ONAY"] = text
    if text is None:
        del world["env"]["ONAY"]
    assert start(world) == 1
    out = reasons(capsys)
    assert "RET: onay metni" in out
    assert world["api"].calls == []  # GitHub'a bile gidilmez


def test_exact_confirmation_passes():
    assert L.CONFIRMATION == "GERCEK V2 KOSU 51931110484"
    assert L.check_confirmation("GERCEK V2 KOSU 51931110484") == []


@pytest.mark.parametrize("tur", ["prova", "rapor", "", "GERCEK"])
def test_real_job_in_a_non_real_kind_never_starts(world, capsys, tur):
    world["env"]["TUR"] = tur
    assert start(world) == 1
    assert "gerçek olmayan türde" in reasons(capsys)


# --- frozen.json --------------------------------------------------------------------------


def test_missing_frozen_record_never_starts(world, capsys):
    Path(L.FROZEN_FILE).unlink()
    assert start(world) == 1
    assert "backtest/v2/frozen.json yok" in reasons(capsys)
    assert world["api"].calls == []


@pytest.mark.parametrize("content", [b"", b"{", b"[]", b"\xff\xfe", b"null", b'"x"'])
def test_broken_frozen_record_never_starts(world, capsys, content):
    Path(L.FROZEN_FILE).write_bytes(content)
    assert start(world) == 1
    assert "frozen.json bozuk" in reasons(capsys)


def _flip(text: str) -> str:
    return ("0" if text[0] != "0" else "1") + text[1:]


@pytest.mark.parametrize(("change", "message"), [
    ({"bundle_sha256": _flip(L.BUNDLE_SHA)}, "'bundle_sha256' beklenenden farklı"),
    ({"freeze_run_id": 51935948748}, "'freeze_run_id' beklenenden farklı"),
    ({"artifact": "prova-frozen"}, "'artifact' beklenenden farklı"),
    ({"mode": "prova"}, "'mode' beklenenden farklı"),
    ({"cutoff": "2026-12-23"}, "'cutoff' beklenenden farklı"),
    ({"confirmation": "GERCEK KOSU 51931110484"}, "'confirmation' beklenenden farklı"),
    ({"kind": "F3-e donmuş veri"}, "'kind' beklenenden farklı"),
    ({"doc_blob": _flip(DOC)}, "belge (docs/BACKTEST_V2.md) dondurulandan farklı"),
    ({"params_sha256": _flip(PARAMS)}, "parametre özeti dondurulandan farklı"),
    ({"rules_fingerprint": _flip(PRINT)}, "kural parmak izi dondurulandan farklı"),
])
def test_any_digest_different_from_the_record_never_starts(world, capsys, change, message):
    Path(L.FROZEN_FILE).write_text(json.dumps(record(**change)), encoding="utf-8")
    assert start(world) == 1
    assert message in reasons(capsys)


def test_one_file_digest_different_never_starts(world, capsys):
    files = dict(v1_frozen()["files"])
    name = sorted(files)[17]
    files[name] = _flip(files[name])
    Path(L.FROZEN_FILE).write_text(json.dumps(record(files=files)), encoding="utf-8")
    assert start(world) == 1
    assert "dosya özetleri v1 backtest/frozen.json ile aynı değil" in reasons(capsys)


@pytest.mark.parametrize("files", [{}, None, "x"])
def test_missing_file_digests_never_start(world, capsys, files):
    Path(L.FROZEN_FILE).write_text(json.dumps(record(files=files)), encoding="utf-8")
    assert start(world) == 1
    assert "115 geçerli dosya özeti yok" in reasons(capsys)


@pytest.mark.parametrize(("key", "value", "message"), [
    ("doc", _flip(DOC), "belge (docs/BACKTEST_V2.md) dondurulandan farklı"),
    ("params", _flip(PARAMS), "parametre özeti dondurulandan farklı"),
    ("print", _flip(PRINT), "kural parmak izi dondurulandan farklı"),
])
def test_today_differs_from_the_record_never_starts(world, capsys, key, value, message):
    world[key] = value
    assert start(world) == 1
    assert message in reasons(capsys)


def test_checkout_commit_must_be_the_run_commit(world, capsys):
    world["head"] = "e" * 40
    assert start(world) == 1
    assert "çalışma kopyasının commit'i" in reasons(capsys)


def test_record_is_built_from_the_v1_record_and_passes_its_own_check():
    built = record()
    assert built["files"] == v1_frozen()["files"] and len(built["files"]) == 115
    assert L.check_record(built, v1_frozen(), doc_blob=DOC, params_sha256=PARAMS, fingerprint=PRINT) == []
    broken = dict(v1_frozen(), bundle_sha256=_flip(L.BUNDLE_SHA))
    with pytest.raises(Undetermined):
        L.build_record(broken, doc_blob=DOC, params_sha256=PARAMS, fingerprint=PRINT)


def test_record_command_writes_once_and_never_overwrites(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(L, "_git", lambda *args: "")
    Path(L.FROZEN_FILE).unlink()
    assert L.main(["--job", "kayit"], env={}) == 0
    assert json.loads(Path(L.FROZEN_FILE).read_text(encoding="utf-8")) == record()
    before = Path(L.FROZEN_FILE).read_bytes()
    assert L.main(["--job", "kayit"], env={}) == 1
    assert "zaten var" in reasons(capsys)
    assert Path(L.FROZEN_FILE).read_bytes() == before


def test_record_command_refuses_an_uncommitted_document(world, monkeypatch, capsys):
    monkeypatch.setattr(L, "_git", lambda *args: " M docs/BACKTEST_V2.md\n")
    Path(L.FROZEN_FILE).unlink()
    assert L.main(["--job", "kayit"], env={}) == 1
    assert not Path(L.FROZEN_FILE).exists()


# --- hüküm verilmişse --------------------------------------------------------------------


def test_lock_file_means_verdict_produced(world, capsys):
    Path(L.LOCK_FILE).write_text("{}", encoding="utf-8")
    assert start(world) == 1
    assert "LOCK.json var: hüküm zaten üretildi" in reasons(capsys)


@pytest.mark.parametrize("job_name", ["guard", "hukum", "rapor"])
def test_the_committed_lock_of_run_53189032663_refuses_a_new_real_run(world, capsys, job_name):
    """D6: depodaki gerçek backtest/v2/LOCK.json (koşu 53189032663) varken, başka her şey yolunda
    olsa da yeni gerçek koşunun hesap yapan işleri ve rapor işi RET alır."""
    committed = ROOT / L.LOCK_FILE
    lock = json.loads(committed.read_text(encoding="utf-8"))
    assert lock["run_id"] == 53189032663 and lock["results_path"] == "backtest/v2/results/53189032663/"
    shutil.copy(committed, Path(L.LOCK_FILE))
    assert start(world, job_name) == 1
    assert "LOCK.json var: hüküm zaten üretildi" in reasons(capsys)


@pytest.mark.parametrize("artifacts", [
    [Artifact(3, "backtest-v2-hukum-a1", False)],
    [Artifact(3, "backtest-v2-hukum-a1", True)],  # süresi dolmuş olsa da
    [Artifact(3, "backtest-v2-hukum-a2", False)],
])
def test_second_real_run_after_a_verdict_artifact_is_refused(world, capsys, artifacts):
    earlier = run(800, attempts={1: [job("guard"), job("hukum", "failure"), job("rapor", "skipped")]},
                  artifacts=artifacts)
    world["api"] = FakeApi([current_run(), earlier])
    assert start(world) == 1
    assert "hüküm koşu 800'de üretildi" in reasons(capsys)


def test_second_real_run_after_a_successful_hukum_job_is_refused(world, capsys):
    earlier = run(800, attempts={1: [job("guard"), job("hukum"), job("rapor", "failure")]})
    world["api"] = FakeApi([current_run(), earlier])
    assert start(world) == 1
    assert "hüküm koşu 800'de üretildi" in reasons(capsys)


@pytest.mark.parametrize("title", ["RAPOR - v2 koşu", "GERÇEK - v2 koşu", "", "başka"])
def test_any_non_prova_run_with_a_verdict_counts(world, capsys, title):
    earlier = run(800, title=title, attempts={1: [job("guard"), job("hukum")]})
    world["api"] = FakeApi([current_run(), earlier])
    assert start(world) == 1


def test_a_prova_run_with_a_verdict_does_not_count(world, capsys):
    prova = run(800, title="PROVA - v2 koşu", attempts={1: [job("guard"), job("hukum")]},
                artifacts=[Artifact(3, "prova-v2-hukum-a1", False), Artifact(4, "backtest-v2-hukum-a1", False)])
    world["api"] = FakeApi([current_run(), prova])
    assert start(world) == 0, reasons(capsys)
    assert world["api"].reads == []


def test_rerun_all_jobs_after_a_verdict_is_refused(world, capsys):
    """GitHub "Re-run all jobs": aynı koşunun 2. denemesi; 1. denemede hukum başarılı."""
    world["env"]["GITHUB_RUN_ATTEMPT"] = "2"
    this = run(RUN_ID, status="in_progress", conclusion=None,
               attempts={1: [job("guard"), job("hukum"), job("rapor", "failure")],
                         2: [job("guard", None, "in_progress")]},
               artifacts=[Artifact(1, "backtest-v2-attempt-a1", False), Artifact(2, "backtest-v2-hukum-a1", False)])
    world["api"] = FakeApi([this], {1: attempt_doc(RUN_ID, 1)})
    assert start(world) == 1
    assert f"hüküm koşu {RUN_ID}'de üretildi" in reasons(capsys)


def test_rerun_of_the_report_job_after_a_verdict_is_allowed_and_computes_nothing():
    """"Re-run failed jobs" yalnız rapor işini koşar: hüküm bu koşuda, hesap yok."""
    this = run(RUN_ID, status="in_progress", conclusion=None,
               attempts={1: [job("guard"), job("hukum"), job("rapor", "failure")],
                         2: [job("rapor", None, "in_progress")]},
               artifacts=[Artifact(1, "backtest-v2-attempt-a1", False), Artifact(2, "backtest-v2-hukum-a1", False)])
    decision = L.check_after_verdict([this], L.Current(RUN_ID, 2, HEAD), lock_exists=False)
    assert decision.allowed, decision.reasons


@pytest.mark.parametrize(("artifacts", "message"), [
    ([], "tam bir hüküm artifact'ı bekleniyordu, 0 var"),
    ([Artifact(2, "backtest-v2-hukum-a1", True)], "süresi dolmuş"),
    ([Artifact(2, "backtest-v2-hukum-a1", False), Artifact(3, "backtest-v2-hukum-a2", False)], "2 var"),
])
def test_report_job_needs_exactly_one_live_verdict_in_this_run(artifacts, message):
    this = run(RUN_ID, artifacts=artifacts)
    decision = L.check_after_verdict([this], L.Current(RUN_ID, 1, HEAD), lock_exists=False)
    assert any(message in r for r in decision.reasons), decision.reasons


def test_report_job_refuses_another_run_with_a_verdict_or_the_lock_file():
    this = run(RUN_ID, artifacts=[Artifact(2, "backtest-v2-hukum-a1", False)])
    other = run(800, attempts={1: [job("hukum")]})
    decision = L.check_after_verdict([this, other], L.Current(RUN_ID, 1, HEAD), lock_exists=True)
    assert any("800" in r for r in decision.reasons) and any("LOCK.json" in r for r in decision.reasons)


# --- teknik hata ve yeniden koşma hakkı ----------------------------------------------------


def _failed_earlier(**doc) -> tuple[Run, dict]:
    earlier = run(800, conclusion="failure",
                  attempts={1: [job("guard"), job("hukum", "failure"), job("rapor", "skipped")]},
                  artifacts=[Artifact(11, "backtest-v2-attempt-a1", False)])
    return earlier, {11: attempt_doc(800, 1, **doc)}


def test_after_a_technical_failure_a_new_run_with_the_same_code_is_allowed(world, capsys):
    earlier, records = _failed_earlier()
    world["api"] = FakeApi([current_run(), earlier], records)
    assert start(world) == 0
    assert "not: önceki doğrulanmış deneme: 1; ilk: 800/1" in reasons(capsys)


@pytest.mark.parametrize(("doc", "message"), [
    ({"data": "0" * 64}, "paket özeti ilk doğrulanmış denemeyle"),
    ({"params": "0" * 64}, "parametre özeti ilk doğrulanmış denemeyle aynı değil"),
    ({"fingerprint": "0" * 64}, "kural parmak izi ilk doğrulanmış denemeyle aynı değil"),
    ({"fingerprint": None}, "kural parmak izi ilk doğrulanmış denemeyle aynı değil"),
])
def test_retry_with_a_different_digest_than_the_first_attempt_is_refused(world, capsys, doc, message):
    earlier, records = _failed_earlier(**doc)
    world["api"] = FakeApi([current_run(), earlier], records)
    assert start(world) == 1
    assert message in reasons(capsys)


def test_retry_on_a_new_commit_needs_a_fix_record(world, capsys):
    earlier, records = _failed_earlier(commit="a" * 40)
    world["api"] = FakeApi([current_run(), earlier], records)
    world["diff"] = {L.FROZEN_FILE, "src/backtest/v2/engine.py"}
    assert start(world) == 1
    out = reasons(capsys)
    assert "fixes.json'da kaydı yok" in out
    assert "dondurmadan sonra izin verilmeyen değişiklik" in out


def _fix(**changes) -> None:
    entry = {"run_id": 800, "run_attempt": 1, "failed_commit": "a" * 40, "reason": "çökme",
             "error": "HATA: KeyError · src/backtest/v2/engine.py:1 (x)"}
    entry.update(changes)
    Path(L.FIXES_FILE).write_text(json.dumps({"fixes": [entry]}), encoding="utf-8")


def test_recorded_fix_in_v2_code_is_accepted(world, capsys):
    earlier, records = _failed_earlier(commit="a" * 40)
    world["api"] = FakeApi([current_run(), earlier], records)
    world["diff"] = {L.FROZEN_FILE, "src/backtest/v2/engine.py", "tests/test_v2_engine.py", L.FIXES_FILE}
    _fix()
    assert start(world) == 0, reasons(capsys)


@pytest.mark.parametrize("path", ["src/jobs/runner.py", "src/backtest/engine.py", "docs/BACKTEST_V2.md",
                                  ".github/workflows/backtest_v2_run.yml", "data/assets.csv"])
def test_fix_touching_live_code_document_or_workflow_is_refused(world, capsys, path):
    earlier, records = _failed_earlier(commit="a" * 40)
    world["api"] = FakeApi([current_run(), earlier], records)
    world["diff"] = {L.FROZEN_FILE, "src/backtest/v2/engine.py", path, L.FIXES_FILE}
    _fix()
    assert start(world) == 1
    assert path in reasons(capsys)


@pytest.mark.parametrize(("changes", "message"), [
    ({"failed_commit": "b" * 40}, "commit'i kayıtla uyuşmuyor"),
    ({"reason": " "}, "gerekçe ya da hata satırı boş"),
    ({"error": ""}, "gerekçe ya da hata satırı boş"),
    ({"run_id": 801}, "doğrulanmış bir deneme değil"),
])
def test_incomplete_fix_record_is_refused(world, capsys, changes, message):
    earlier, records = _failed_earlier(commit="a" * 40)
    world["api"] = FakeApi([current_run(), earlier], records)
    world["diff"] = {L.FROZEN_FILE, "src/backtest/v2/engine.py", L.FIXES_FILE}
    _fix(**changes)
    assert start(world) == 1
    assert message in reasons(capsys)


def test_fix_record_without_any_failed_attempt_opens_nothing(world, capsys):
    world["diff"] = {L.FROZEN_FILE, "src/backtest/v2/engine.py", L.FIXES_FILE}
    _fix()
    assert start(world) == 1
    assert "doğrulanmış bir deneme değil" in reasons(capsys)


def test_broken_fix_file_is_undetermined(world, capsys):
    Path(L.FIXES_FILE).write_text("{bozuk", encoding="utf-8")
    assert start(world) == 1
    assert "durum belirlenemedi" in reasons(capsys)


def test_hukum_rerun_after_a_technical_failure_uses_the_guard_record_of_this_run(world, tmp_path, capsys):
    """"Re-run failed jobs": guard yeniden koşmaz, 1. denemenin kaydı kullanılır."""
    world["env"]["GITHUB_RUN_ATTEMPT"] = "2"
    this = run(RUN_ID, status="in_progress", conclusion=None,
               attempts={1: [job("guard"), job("hukum", "failure"), job("rapor", "skipped")],
                         2: [job("hukum", None, "in_progress")]},
               artifacts=[Artifact(1, "backtest-v2-attempt-a1", False)])
    world["api"] = FakeApi([this], {1: attempt_doc(RUN_ID, 1)})
    world["print"] = "x" * 64  # hukum parmak izini yeniden hesaplamaz; guard kaydınınkini alır
    assert start(world, "hukum", out=tmp_path / "a") == 0, reasons(capsys)
    assert json.loads((tmp_path / "a/pre.json").read_text(encoding="utf-8"))["fingerprint"] == PRINT


def test_hukum_without_a_guard_record_in_this_run_is_refused(world, capsys):
    other, records = _failed_earlier()
    world["api"] = FakeApi([current_run(jobs=[job("guard"), job("hukum", None, "in_progress")]), other], records)
    assert start(world, "hukum") == 1
    assert "bu koşuda doğrulanmış guard kaydı yok" in reasons(capsys)


def test_hukum_refuses_a_guard_record_with_another_fingerprint(world, capsys):
    this = current_run(jobs=[job("guard"), job("hukum", None, "in_progress")],
                       artifacts=[Artifact(1, "backtest-v2-attempt-a1", False)])
    world["api"] = FakeApi([this], {1: attempt_doc(RUN_ID, 1, fingerprint="0" * 64)})
    assert start(world, "hukum") == 1
    assert "guard kaydının kural parmak izi dondurulandan farklı" in reasons(capsys)


@pytest.mark.parametrize("doc", [{"commit": "a" * 40}, {"data": "0" * 64}, {"params": "0" * 64}])
def test_hukum_refuses_a_guard_record_of_another_commit_package_or_parameters(world, capsys, doc):
    this = current_run(jobs=[job("guard"), job("hukum", None, "in_progress")],
                       artifacts=[Artifact(1, "backtest-v2-attempt-a1", False)])
    world["api"] = FakeApi([this], {1: attempt_doc(RUN_ID, 1, **doc)})
    assert start(world, "hukum") == 1
    assert "bu koşuda doğrulanmış guard kaydı yok" in reasons(capsys)


def test_another_running_real_run_blocks(world, capsys):
    world["api"] = FakeApi([current_run(), run(801, status="in_progress", conclusion=None,
                                               attempts={1: [job("guard", None, "in_progress")]})])
    assert start(world) == 1
    assert "süren başka bir koşu var: 801" in reasons(capsys)


# --- son tarih ---------------------------------------------------------------------------


@pytest.mark.parametrize(("moment", "allowed"), [
    (datetime(2027, 2, 28, 0, 0, tzinfo=L.TZ), True),
    (datetime(2027, 2, 28, 23, 59, 59, tzinfo=L.TZ), True),
    (datetime(2027, 3, 1, 0, 0, tzinfo=L.TZ), False),
    (datetime(2027, 3, 1, 12, 0, tzinfo=L.TZ), False),
    (datetime(2027, 2, 28, 20, 59, tzinfo=UTC), True),  # TR 23:59
    (datetime(2027, 2, 28, 21, 0, tzinfo=UTC), False),  # TR 01.03 00:00
    (datetime(2028, 1, 1, tzinfo=L.TZ), False),
])
def test_deadline_day_and_the_day_after(world, capsys, moment, allowed):
    assert (L.check_deadline(L.today_tr(moment)) == []) is allowed
    code = start(world, now=moment)
    assert (code == 0) is allowed, reasons(capsys)
    if not allowed:
        assert "son tarih 28.02.2027 geçti: DUR, karar kullanıcıda" in reasons(capsys)


def test_deadline_applies_to_hukum_too(world, capsys):
    assert start(world, "hukum", now=datetime(2027, 3, 1, tzinfo=L.TZ)) == 1
    assert "son tarih" in reasons(capsys)


def test_naive_time_is_undetermined():
    with pytest.raises(Undetermined):
        L.today_tr(datetime(2027, 2, 28, 12, 0))
    assert L.check_deadline(date(2027, 2, 28)) == [] and L.check_deadline(date(2027, 3, 1)) != []


# --- paket bulunamazsa ---------------------------------------------------------------------


@pytest.mark.parametrize(("source", "message"), [
    (source_run(expired=True), "süresi dolmuş: DUR, karar kullanıcıda"),
    (source_run(missing=True), "paket bulunamadı"),
    (source_run(conclusion="failure"), "başarıyla bitmiş gerçek dondurma değil"),
    (source_run(title="PROVA - veri dondur"), "başarıyla bitmiş gerçek dondurma değil"),
    (source_run(sha="0" * 40), "v1 kilidindeki dondurma commit'i değil"),
])
def test_package_missing_or_expired_stops(world, capsys, source, message):
    world["api"] = FakeApi([current_run()], source=source)
    assert start(world) == 1
    assert message in reasons(capsys)


def test_source_run_not_readable_is_refused(world, capsys):
    from src.backtest.github import ApiError

    class Down(FakeApi):
        def run(self, run_id):
            raise ApiError("GitHub HTTP 404")

    world["api"] = Down([current_run()])
    assert start(world) == 1
    assert "RET: durum belirlenemedi (ApiError" in reasons(capsys)


# --- belirlenemeyen durum ------------------------------------------------------------------


def test_api_failure_is_refused(world, capsys):
    from src.backtest.github import ApiError

    class Down(FakeApi):
        def runs(self, workflow_file):
            raise ApiError("eksik sayfa: 3 / 4")

    world["api"] = Down([])
    assert start(world) == 1
    assert "durum belirlenemedi" in reasons(capsys)


def test_unreadable_attempts_or_records_are_refused(world, capsys):
    broken = run(800, artifacts=[Artifact(11, "backtest-v2-attempt-a1", True)],
                 attempts={1: [job("guard"), job("hukum", "failure")]})
    world["api"] = FakeApi([current_run(), broken])
    assert start(world) == 1
    assert "süresi dolmuş, okunamıyor" in reasons(capsys)
    missing = run(801, attempts={1: [job("guard")]})
    missing.run_attempt = 2
    world["api"] = FakeApi([current_run(), missing])
    assert start(world) == 1
    assert "denemelerin işleri okunamadı" in reasons(capsys)


def test_this_run_missing_from_the_list_is_refused(world, capsys):
    world["api"] = FakeApi([])
    assert start(world) == 1
    assert "bu koşu v2 koşu listesinde yok" in reasons(capsys)


def test_missing_run_environment_is_refused(world, capsys):
    del world["env"]["GITHUB_RUN_ID"]
    assert start(world) == 1
    assert "koşu bilgisi eksik" in reasons(capsys)


# --- kod dondurma --------------------------------------------------------------------------


@pytest.mark.parametrize(("added", "message"), [
    ([], "0 commit'te eklenmiş"), ([FREEZE, "e" * 40], "2 commit'te eklenmiş"),
])
def test_freeze_commit_must_be_unique(world, capsys, added, message):
    world["added"] = added
    assert start(world) == 1
    assert message in reasons(capsys)


def test_freeze_commit_must_be_an_ancestor(world, capsys):
    world["ancestor"] = False
    assert start(world) == 1
    assert "atası değil" in reasons(capsys)


@pytest.mark.parametrize("path", ["src/backtest/v2/rules.py", "docs/BACKTEST_V2.md", "ROADMAP.md",
                                  ".github/workflows/backtest_v2_run.yml", "src/config.py", "tests/test_x.py"])
def test_anything_but_the_record_changed_after_freezing_stops(world, capsys, path):
    world["diff"] = {L.FROZEN_FILE, path}
    assert start(world) == 1
    assert path in reasons(capsys)


@pytest.mark.parametrize("extra", ["src/backtest/v2/rules.py", "docs/BACKTEST_V2.md", "backtest/v2/fixes.json"])
def test_freeze_commit_with_a_second_file_stops(world, capsys, extra):
    """Dondurma commit'inin kendisi de yalnız frozen.json'ı değiştirir (gerçek git: test_v2_codefreeze_git)."""
    world["in_freeze"] = {L.FROZEN_FILE, extra}
    assert start(world) == 1
    text = reasons(capsys)
    assert "dondurma commit'i backtest/v2/frozen.json dışında da değişiklik içeriyor" in text and extra in text


def test_shallow_history_is_undetermined(monkeypatch):
    monkeypatch.setattr(L, "_git", lambda *args: "true\n")
    with pytest.raises(Undetermined):
        L.git_added_in()


# --- RAPOR ---------------------------------------------------------------------------------


def _source_with_verdict(**kw) -> Run:
    return run(800, sha="a" * 40, artifacts=[Artifact(2, "backtest-v2-hukum-a1", False)], **kw)


def test_report_only_reads_the_source_verdict_and_allows_narrow_changes():
    decision = L.check_report_only([_source_with_verdict()], 800, L.Current(RUN_ID, 1, HEAD),
                                   diff_since=lambda base: {"src/backtest/v2/report.py", "tests/test_v2_x.py",
                                                            "docs/BACKTEST_V2.md", "ROADMAP.md", L.LOCK_FILE},
                                   is_ancestor=lambda a, b: True)
    assert decision.allowed, decision.reasons


@pytest.mark.parametrize("path", ["src/backtest/v2/verdict.py", "src/backtest/v2/engine.py",
                                  ".github/workflows/backtest_v2_run.yml", "backtest/v2/frozen.json"])
def test_report_only_refuses_changes_outside_the_report(path):
    decision = L.check_report_only([_source_with_verdict()], 800, L.Current(RUN_ID, 1, HEAD),
                                   diff_since=lambda base: {path}, is_ancestor=lambda a, b: True)
    assert not decision.allowed and path in decision.reasons[0]


@pytest.mark.parametrize(("source", "message"), [
    (run(800, title="PROVA - v2 koşu", artifacts=[Artifact(2, "backtest-v2-hukum-a1", False)]), "gerçek koşu değil"),
    (run(800, artifacts=[]), "0 var"),
    (run(800, artifacts=[Artifact(2, "backtest-v2-hukum-a1", True)]), "süresi dolmuş"),
    (run(800, status="in_progress", artifacts=[Artifact(2, "backtest-v2-hukum-a1", False)]), "bitmemiş"),
])
def test_report_only_needs_a_finished_real_source_with_one_verdict(source, message):
    decision = L.check_report_only([source], 800, L.Current(RUN_ID, 1, HEAD), diff_since=lambda base: set(),
                                   is_ancestor=lambda a, b: True)
    assert any(message in r for r in decision.reasons), decision.reasons


def test_report_only_without_source_is_refused(world, capsys):
    world["api"] = FakeApi([current_run()])
    assert L.main(["--job", "raporonly"], env=world["env"]) == 1
    assert L.main(["--job", "raporonly", "--source-run", "5"], env=world["env"]) == 1
    assert "kaynak koşu 5 bulunamadı" in reasons(capsys)


# --- PROVA ---------------------------------------------------------------------------------


def test_prova_lock_never_refuses_and_never_reads_real_records_or_files(world, capsys):
    """Prova kilidi kuru çalışır: deneme kaydı indirilmez, kaynak paket koşusu sorulmaz,
    frozen.json, LOCK.json ve paket açılmaz; hüküm üretmiş koşu olsa da reddetmez."""
    produced = run(800, attempts={1: [job("guard"), job("hukum")]},
                   artifacts=[Artifact(11, "backtest-v2-attempt-a1", False), Artifact(2, "backtest-v2-hukum-a1", False)])
    world["api"] = FakeApi([current_run(title="PROVA - v2 koşu"), produced], {11: attempt_doc(800, 1)})
    Path(L.LOCK_FILE).write_text("{}", encoding="utf-8")
    before = {p: p.read_bytes() for p in Path("backtest").rglob("*") if p.is_file()}
    opened: list[str] = []
    watching = [True]

    def hook(event, args):
        if watching[0] and event == "open" and isinstance(args[0], (str, bytes, Path)):
            opened.append(str(args[0]))

    sys.addaudithook(hook)
    try:
        code = L.main(["--job", "prova"], env={**world["env"], "TUR": "prova", "ONAY": ""})
    finally:
        watching[0] = False
    assert code == 0
    assert "PROVA · kilit denemesi: 1 prova olmayan v2 koşusu okundu; hüküm üretmiş: 1" in reasons(capsys)
    assert world["api"].reads == [] and world["api"].calls == ["runs"]
    assert not [p for p in opened if "backtest" in p.replace("\\", "/")], opened
    assert {p: p.read_bytes() for p in Path("backtest").rglob("*") if p.is_file()} == before


# --- saf yardımcılar -----------------------------------------------------------------------


def test_verdict_produced_definition():
    assert L.verdict_produced(run(1, attempts={1: [job("hukum")]}))
    assert L.verdict_produced(run(1, attempts={1: [job("hukum", "failure")]},
                                  artifacts=[Artifact(1, "backtest-v2-hukum-a1", True)]))
    assert not L.verdict_produced(run(1, attempts={1: [job("hukum", "failure")]},
                                      artifacts=[Artifact(1, "backtest-hukum-a1", False)]))  # v1 adı sayılmaz
    assert not L.verdict_produced(run(1, attempts={1: [job("hukum", "cancelled")]}))


def test_attempt_record_of_another_run_is_undetermined():
    bad = run(800, artifacts=[Artifact(11, "backtest-v2-attempt-a1", False)])
    with pytest.raises(Undetermined):
        L.attempt_records([bad], lambda a: attempt_doc(801, 1))
    assert L.attempt_records([bad], lambda a: attempt_doc(800, 1)) == [
        AttemptRecord(800, 1, HEAD, L.BUNDLE_SHA, PARAMS, PRINT)]


def test_doc_blob_is_the_committed_blob():
    """git hash-object çalışma kopyasının satır sonundan bağımsızdır (core.autocrlf)."""
    import subprocess

    committed = subprocess.run(["git", "rev-parse", "HEAD:docs/BACKTEST_V2.md"], cwd=ROOT, capture_output=True,
                               text=True, check=True).stdout.strip()
    import os

    here = os.getcwd()
    os.chdir(ROOT)
    try:
        assert L.doc_blob() == committed
    finally:
        os.chdir(here)
