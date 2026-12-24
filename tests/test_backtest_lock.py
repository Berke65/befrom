"""F3-e tek koşu kilidi (docs/BACKTEST.md §13). Saf kurallar, sahte koşu kayıtlarıyla.

Kapsam: hüküm tespiti (iş durumu VE artifact, bütün denemeler), süren koşu (kendi koşusu
hariç), veri/parametre değişimi (b), bilgi/rapor işi kontrolü (a), prova/gerçek ayrımı (D),
kod hatası istisnası (A), yalnız rapor yolu ve belirlenemeyen durumda RET.
"""

from __future__ import annotations

import pytest
from src.backtest import lock as L

SHA1, SHA2 = "a" * 40, "b" * 40
DATA, PARAMS, FP = "d" * 64, "p" * 64, "f" * 64


def job(name: str, conclusion: str | None = "success", status: str = "completed") -> L.Job:
    return L.Job(name, status, conclusion)


def run(run_id: int, *, title: str = "GERÇEK - koşu", sha: str = SHA1, status: str = "completed",
        attempts: dict | None = None, artifacts: list[str] | None = None, expired: bool = False) -> L.Run:
    attempts = attempts if attempts is not None else {1: [job("guard"), job("hukum", "failure")]}
    return L.Run(
        id=run_id, title=title, head_sha=sha, status=status, conclusion=None, run_attempt=max(attempts),
        attempts=attempts,
        artifacts=[L.Artifact(index, name, expired) for index, name in enumerate(artifacts or [], start=1)],
    )


def record(run_id: int, attempt: int = 1, commit: str = SHA1, data: str = DATA, params: str = PARAMS,
           fp: str | None = FP) -> dict:
    return {"run_id": run_id, "run_attempt": attempt, "commit": commit, "data_sha256": data,
            "params_sha256": params, "fingerprint": fp}


def start(runs, current=None, mine=None, *, records=None, lock=False, fixes=(), diff=frozenset(),
          ancestor=True) -> L.Decision:
    current = current or L.Current(99, 1, SHA1, "gercek")
    mine = mine or L.AttemptRecord.of(record(current.run_id, current.run_attempt, current.head_sha))
    records = records or {}

    def read(artifact: L.Artifact) -> dict:
        if artifact.name not in records:
            raise L.Undetermined("okunamadı")
        return records[artifact.name]

    return L.check_start(runs, current, mine, lock_exists=lock, read_attempt=read, fixes=list(fixes),
                         diff_since=lambda _base: set(diff), is_ancestor=lambda _a, _b: ancestor)


# --- tür (D) -----------------------------------------------------------------------------


@pytest.mark.parametrize(("title", "kind"), [
    ("PROVA - koşu", "prova"), ("RAPOR - koşu", "rapor"), ("GERÇEK - koşu", "gercek"),
    ("", "gercek"), ("prova - koşu", "gercek"), ("PROVA-koşu", "gercek"), ("Geriye dönük test", "gercek"),
])
def test_unknown_kind_counts_as_real(title: str, kind: str) -> None:
    assert L.run_kind(title) == kind


def test_prova_runs_never_lock(tmp_path) -> None:
    prova = run(1, title="PROVA - koşu", attempts={1: [job("hukum")]}, artifacts=["prova-hukum-a1"])
    assert start([prova, run(99, status="in_progress")]).allowed


# --- hüküm tespiti (C) -------------------------------------------------------------------


def test_first_real_run_is_allowed() -> None:
    assert start([run(99, status="in_progress", attempts={1: [job("guard", None, "in_progress")]})]).allowed


def test_verdict_artifact_counts_even_if_the_job_failed() -> None:
    previous = run(5, attempts={1: [job("hukum", "failure")]}, artifacts=["backtest-hukum-a1"])
    decision = start([previous, run(99, status="in_progress")])
    assert not decision.allowed and "hüküm koşu 5" in decision.reasons[0]


def test_successful_hukum_job_counts_even_without_artifact() -> None:
    previous = run(5, attempts={1: [job("hukum", "success")]}, artifacts=[])
    assert not start([previous, run(99, status="in_progress")]).allowed


def test_verdict_in_an_earlier_attempt_is_seen() -> None:
    """Deneme 2'de hüküm, deneme 3 'Re-run all jobs': önceki denemelerin işleri de okunur."""
    attempts = {1: [job("hukum", "failure")], 2: [job("hukum", "success")], 3: [job("guard", None, "in_progress")]}
    current = L.Current(99, 3, SHA1, "gercek")
    decision = start([run(99, status="in_progress", attempts=attempts)], current)
    assert not decision.allowed


def test_expired_verdict_artifact_still_counts() -> None:
    previous = run(5, attempts={1: [job("hukum", "failure")]}, artifacts=["backtest-hukum-a1"], expired=True)
    assert not start([previous, run(99, status="in_progress")]).allowed


def test_rapor_and_unknown_titled_runs_are_checked_too() -> None:
    odd = run(5, title="Geriye dönük test - koşu", attempts={1: [job("hukum")]})
    assert not start([odd, run(99, status="in_progress")]).allowed


# --- süren koşu (a) ----------------------------------------------------------------------


def test_running_check_ignores_its_own_run() -> None:
    assert start([run(99, status="in_progress")]).allowed


def test_another_running_real_run_refuses() -> None:
    decision = start([run(98, status="queued", attempts={1: []}), run(99, status="in_progress")])
    assert "süren başka bir koşu var: 98" in decision.reasons


# --- belirlenemeyen ----------------------------------------------------------------------


def test_unreadable_attempts_refuse() -> None:
    broken = run(5)
    broken.attempts = None
    decision = start([broken, run(99, status="in_progress")])
    assert not decision.allowed and "belirlenemedi" in decision.reasons[0]


def test_missing_attempt_number_refuses() -> None:
    broken = run(5, attempts={1: [job("hukum", "failure")], 3: []})
    broken.run_attempt = 3
    assert not start([broken, run(99, status="in_progress")]).allowed


def test_expired_attempt_record_refuses() -> None:
    earlier = run(5, artifacts=["backtest-attempt-a1"], expired=True)
    decision = start([earlier, run(99, status="in_progress")])
    assert any("süresi dolmuş" in reason for reason in decision.reasons)


# --- veri ve parametre değişimi (b) ------------------------------------------------------


def _earlier(**kw) -> tuple[L.Run, dict]:
    return run(5, artifacts=["backtest-attempt-a1"]), {"backtest-attempt-a1": record(5, **kw)}


def test_same_data_params_commit_after_technical_failure_is_allowed() -> None:
    earlier, records = _earlier()
    assert start([earlier, run(99, status="in_progress")], records=records).allowed


def test_new_freeze_after_first_verified_attempt_refuses() -> None:
    earlier, records = _earlier(data="e" * 64)
    decision = start([earlier, run(99, status="in_progress")], records=records)
    assert any("veri özeti" in reason for reason in decision.reasons)


def test_changed_parameters_refuse() -> None:
    earlier, records = _earlier(params="q" * 64)
    decision = start([earlier, run(99, status="in_progress")], records=records)
    assert any("parametre özeti" in reason for reason in decision.reasons)


def test_own_attempt_record_is_not_the_first() -> None:
    mine = run(99, status="in_progress", artifacts=["backtest-attempt-a1"])
    assert start([mine], records={"backtest-attempt-a1": record(99, data="e" * 64)}).allowed


# --- kod hatası istisnası (A) ------------------------------------------------------------


FIX = {"run_id": 5, "run_attempt": 1, "failed_commit": SHA1, "error": "HATA: KeyError · src/backtest/run.py:10",
       "reason": "boş seri sözlük anahtarı"}


def _fix_case(**kw) -> L.Decision:
    earlier, records = _earlier()
    current = L.Current(99, 1, SHA2, "gercek")
    mine = L.AttemptRecord.of(record(99, commit=SHA2))
    defaults = {"fixes": [FIX], "diff": {"src/backtest/run.py", "tests/test_x.py", "backtest/fixes.json",
                                         "backtest/frozen.json"}}
    defaults.update(kw)
    return start([earlier, run(99, sha=SHA2, status="in_progress")], current, mine, records=records, **defaults)


def test_recorded_fix_on_a_new_commit_is_allowed() -> None:
    decision = _fix_case(diff={"src/backtest/run.py", "tests/test_x.py", "backtest/fixes.json"})
    assert decision.allowed, decision.reasons


def test_new_commit_without_record_refuses() -> None:
    assert not _fix_case(fixes=[]).allowed


def test_fix_touching_live_code_refuses() -> None:
    decision = _fix_case(diff={"src/jobs/selection.py", "backtest/fixes.json"})
    assert any("canlı kod" in reason for reason in decision.reasons)


def test_fix_record_with_wrong_commit_or_empty_reason_refuses() -> None:
    assert not _fix_case(fixes=[{**FIX, "failed_commit": SHA2}], diff={"src/backtest/run.py"}).allowed
    assert not _fix_case(fixes=[{**FIX, "reason": " "}], diff={"src/backtest/run.py"}).allowed


def test_fix_changing_the_fingerprint_refuses() -> None:
    earlier, records = _earlier()
    current = L.Current(99, 1, SHA2, "gercek")
    mine = L.AttemptRecord.of(record(99, commit=SHA2, fp="0" * 64))
    decision = start([earlier, run(99, sha=SHA2, status="in_progress")], current, mine, records=records,
                     fixes=[FIX], diff={"src/backtest/run.py"})
    assert any("parmak izi" in reason for reason in decision.reasons)


def test_fix_after_a_verdict_is_never_allowed() -> None:
    earlier = run(5, attempts={1: [job("hukum", "failure")]}, artifacts=["backtest-attempt-a1", "backtest-hukum-a1"])
    decision = start([earlier, run(99, sha=SHA2, status="in_progress")], L.Current(99, 1, SHA2, "gercek"),
                     L.AttemptRecord.of(record(99, commit=SHA2)),
                     records={"backtest-attempt-a1": record(5)}, fixes=[FIX], diff={"src/backtest/run.py"})
    assert any("hüküm koşu 5" in reason for reason in decision.reasons)


def test_lock_file_refuses() -> None:
    assert not start([run(99, status="in_progress")], lock=True).allowed


# --- bilgi ve rapor işi (a) --------------------------------------------------------------


def after(runs, current=None) -> L.Decision:
    return L.check_after_verdict(runs, current or L.Current(99, 1, SHA1, "gercek"), lock_exists=False)


def test_bilgi_is_allowed_when_this_run_produced_the_verdict() -> None:
    this = run(99, status="in_progress", attempts={1: [job("guard"), job("hukum"), job("bilgi", None, "in_progress")]},
               artifacts=["backtest-attempt-a1", "backtest-hukum-a1"])
    assert after([this]).allowed


def test_bilgi_rerun_in_a_later_attempt_is_allowed() -> None:
    attempts = {1: [job("hukum"), job("bilgi", "failure")], 2: [job("bilgi", None, "in_progress")]}
    this = run(99, status="in_progress", attempts=attempts, artifacts=["backtest-hukum-a1"])
    assert after([this], L.Current(99, 2, SHA1, "gercek")).allowed


def test_bilgi_refuses_without_verdict_in_this_run() -> None:
    assert not after([run(99, status="in_progress", attempts={1: [job("hukum")]})]).allowed


def test_bilgi_refuses_when_another_run_has_a_verdict() -> None:
    other = run(5, attempts={1: [job("hukum")]}, artifacts=["backtest-hukum-a1"])
    this = run(99, status="in_progress", attempts={1: [job("hukum")]}, artifacts=["backtest-hukum-a1"])
    assert not after([other, this]).allowed


def test_bilgi_refuses_on_a_different_commit_or_kind() -> None:
    this = run(99, status="in_progress", attempts={1: [job("hukum")]}, artifacts=["backtest-hukum-a1"])
    assert not after([this], L.Current(99, 1, SHA2, "gercek")).allowed
    this.title = "PROVA - koşu"
    assert not after([this]).allowed


# --- yalnız rapor ------------------------------------------------------------------------


def report_only(diff: set[str], *, source: L.Run | None = None, ancestor: bool = True) -> L.Decision:
    source = source or run(5, attempts={1: [job("hukum")]}, artifacts=["backtest-hukum-a1"])
    return L.check_report_only([source], 5, L.Current(99, 1, SHA2, "rapor"),
                               diff_since=lambda _b: diff, is_ancestor=lambda _a, _b: ancestor)


def test_report_only_allows_report_tests_results_lock_and_docs() -> None:
    assert report_only({"src/backtest/report.py", "tests/test_backtest_report.py", "backtest/LOCK.json",
                        "docs/BACKTEST.md", "docs/backtest/results/report.md", "ROADMAP.md"}).allowed


@pytest.mark.parametrize("path", ["src/backtest/verdict.py", "src/backtest/run.py", "src/config.py",
                                  "backtest/frozen.json", ".github/workflows/backtest_run.yml"])
def test_report_only_refuses_other_changes(path: str) -> None:
    assert not report_only({path}).allowed


def test_report_only_needs_a_real_source_with_one_verdict() -> None:
    assert not report_only(set(), source=run(5, attempts={1: [job("hukum", "failure")]})).allowed
    assert not report_only(set(), source=run(5, title="PROVA - koşu", artifacts=["backtest-hukum-a1"])).allowed
    assert not report_only(set(), ancestor=False).allowed


# --- kod dondurma (G, saf) ---------------------------------------------------------------


def freeze_run(**kw) -> L.Run:
    base = {"title": "GERÇEK - veri dondur", "sha": SHA1, "attempts": {1: [job("dondur")]},
            "artifacts": ["backtest-frozen"]}
    base.update(kw)
    made = run(7, **base)
    made.conclusion = "success"
    made.path = L.FREEZE_WORKFLOW
    return made


def code_freeze(diff: set[str], *, fixes=(), frozen_run: L.Run | None = None) -> L.Decision:
    return L.check_code_freeze(frozen_run or freeze_run(), {"freeze_commit": SHA1, "freeze_run_id": 7}, SHA2,
                               fixes=list(fixes), diff_since=lambda _b: diff, is_ancestor=lambda _a, _b: True)


def test_only_frozen_json_may_change_after_freeze() -> None:
    assert code_freeze({"backtest/frozen.json"}).allowed
    assert not code_freeze({"backtest/frozen.json", "src/backtest/verdict.py"}).allowed
    assert not code_freeze({"README.md"}).allowed


def test_recorded_fix_widens_the_freeze_to_backtest_code_only() -> None:
    assert code_freeze({"backtest/frozen.json", "src/backtest/run.py", "backtest/fixes.json"}, fixes=[FIX]).allowed
    assert not code_freeze({"src/evaluation/measure.py"}, fixes=[FIX]).allowed


def test_freeze_run_must_be_real_successful_and_unexpired() -> None:
    assert not code_freeze({"backtest/frozen.json"}, frozen_run=freeze_run(title="PROVA - veri dondur")).allowed
    assert not code_freeze({"backtest/frozen.json"}, frozen_run=freeze_run(sha=SHA2)).allowed
    expired = code_freeze({"backtest/frozen.json"}, frozen_run=freeze_run(expired=True))
    assert any("süresi dolmuş" in reason for reason in expired.reasons)
