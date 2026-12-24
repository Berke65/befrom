"""F3-e kod dondurma (G) ve kilit komut satırı: geçici git deposunda, ağ yok.

Dondurma commit'inden koşuya yalnız backtest/frozen.json değişebilir; kayıtlı düzeltme
(backtest/fixes.json) varsa yalnız src/backtest/** ve tests/** de değişebilir.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from src.backtest import lock as L


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()


def commit(repo: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path, monkeypatch) -> Path:
    git(tmp_path, "init", "-q")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _freeze_run(sha: str) -> L.Run:
    made = L.Run(id=7, title="GERÇEK - veri dondur", head_sha=sha, status="completed", conclusion="success",
                 run_attempt=1, attempts={1: [L.Job("dondur", "completed", "success")]},
                 artifacts=[L.Artifact(1, "backtest-frozen", False)], path=L.FREEZE_WORKFLOW)
    return made


def _check(base: str, head: str, fixes=()) -> L.Decision:
    return L.check_code_freeze(_freeze_run(base), {"freeze_commit": base, "freeze_run_id": 7}, head,
                               fixes=list(fixes), diff_since=lambda b: L.git_diff(b, head),
                               is_ancestor=L.git_is_ancestor)


def test_only_frozen_json_after_freeze_is_allowed(repo: Path) -> None:
    base = commit(repo, {"src/backtest/run.py": "a\n", "src/jobs/selection.py": "s\n"}, "kod")
    head = commit(repo, {"backtest/frozen.json": "{}\n"}, "veri")
    assert _check(base, head).allowed


def test_any_other_file_after_freeze_refuses(repo: Path) -> None:
    base = commit(repo, {"src/backtest/run.py": "a\n"}, "kod")
    commit(repo, {"backtest/frozen.json": "{}\n"}, "veri")
    head = commit(repo, {"ROADMAP.md": "not\n"}, "belge")
    decision = _check(base, head)
    assert not decision.allowed and "ROADMAP.md" in decision.reasons[0]


def test_recorded_fix_may_touch_backtest_code_but_not_live_code(repo: Path) -> None:
    base = commit(repo, {"src/backtest/run.py": "a\n", "src/jobs/selection.py": "s\n"}, "kod")
    commit(repo, {"backtest/frozen.json": "{}\n"}, "veri")
    fixed = commit(repo, {"src/backtest/run.py": "b\n", "backtest/fixes.json": "{}\n"}, "düzeltme")
    assert _check(base, fixed, fixes=[{"run_id": 1}]).allowed
    assert not _check(base, fixed).allowed  # kayıt yoksa istisna yok
    live = commit(repo, {"src/jobs/selection.py": "t\n"}, "canlı")
    assert not _check(base, live, fixes=[{"run_id": 1}]).allowed


def test_freeze_commit_must_be_an_ancestor(repo: Path) -> None:
    root = commit(repo, {"a.txt": "1\n"}, "kök")
    git(repo, "checkout", "-q", "-b", "yan")
    side = commit(repo, {"b.txt": "2\n"}, "yan")
    git(repo, "checkout", "-q", "-")
    head = commit(repo, {"backtest/frozen.json": "{}\n"}, "veri")
    assert L.git_is_ancestor(root, head)
    assert not _check(side, head).allowed


# --- komut satırı ------------------------------------------------------------------------


class FakeApi:
    def __init__(self, runs: list[L.Run], freeze: L.Run | None = None, records: dict | None = None) -> None:
        self._runs, self._freeze, self._records = runs, freeze, records or {}

    def runs(self, _workflow: str) -> list[L.Run]:
        return self._runs

    def run(self, _run_id: int) -> L.Run:
        if self._freeze is None:
            raise L.Undetermined("yok")
        return self._freeze

    def read_attempt(self, artifact: L.Artifact) -> dict:
        return self._records[artifact.name]


def _env(monkeypatch, sha: str, **extra: str) -> None:
    values = {"GITHUB_RUN_ID": "99", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_SHA": sha, "GITHUB_REPOSITORY": "o/r",
              "GH_TOKEN": "x", "TUR": "gercek", "ONAY": ""}
    values.update(extra)
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def _setup(repo: Path, monkeypatch, api: FakeApi) -> None:
    from src.backtest import github

    monkeypatch.setattr(github, "Api", lambda *_a: api)


def _attempt(repo: Path, sha: str) -> Path:
    path = repo / "attempt.json"
    path.write_text(json.dumps({"run_id": 99, "run_attempt": 1, "commit": sha, "data_sha256": "d",
                                "params_sha256": "p", "fingerprint": "f"}), encoding="utf-8")
    return path


def _real_repo(repo: Path) -> tuple[str, str]:
    base = commit(repo, {"src/backtest/run.py": "a\n"}, "kod")
    head = commit(repo, {"backtest/frozen.json": json.dumps({"freeze_run_id": 7, "freeze_commit": base}) + "\n"},
                  "veri")
    return base, head


def test_cli_guard_allows_a_clean_first_real_run(repo: Path, monkeypatch, capsys) -> None:
    base, head = _real_repo(repo)
    _env(monkeypatch, head, ONAY="GERCEK KOSU 7")
    current = L.Run(99, "GERÇEK - koşu", head, "in_progress", None, 1, {1: [L.Job("guard", "in_progress", None)]}, [])
    _setup(repo, monkeypatch, FakeApi([current], _freeze_run(base)))
    assert L.main(["--job", "guard", "--attempt", str(_attempt(repo, head))]) == 0
    assert "kilit: izin (guard)" in capsys.readouterr().out


@pytest.mark.parametrize("onay", ["", "GERÇEK KOŞU 7", "GERCEK KOSU 8", "gercek kosu 7"])
def test_cli_guard_needs_the_exact_ascii_confirmation(repo: Path, monkeypatch, onay: str) -> None:
    base, head = _real_repo(repo)
    _env(monkeypatch, head, ONAY=onay)
    _setup(repo, monkeypatch, FakeApi([], _freeze_run(base)))
    assert L.main(["--job", "guard", "--attempt", str(_attempt(repo, head))]) == 1


def test_cli_real_job_in_prova_kind_refuses(repo: Path, monkeypatch) -> None:
    _base, head = _real_repo(repo)
    _env(monkeypatch, head, TUR="prova", ONAY="GERCEK KOSU 7")
    _setup(repo, monkeypatch, FakeApi([]))
    assert L.main(["--job", "hukum", "--attempt", str(_attempt(repo, head))]) == 1


def test_cli_prova_lock_is_a_dry_run(repo: Path, monkeypatch, capsys) -> None:
    _base, head = _real_repo(repo)
    _env(monkeypatch, head, TUR="prova")
    verdict_run = L.Run(5, "GERÇEK - koşu", head, "completed", "success", 1, {1: [L.Job("hukum", "completed", "success")]}, [])
    _setup(repo, monkeypatch, FakeApi([verdict_run]))
    assert L.main(["--job", "prova"]) == 0
    assert "hüküm üretmiş: 1" in capsys.readouterr().out


def test_cli_hukum_needs_a_guard_record_in_this_run(repo: Path, monkeypatch, capsys) -> None:
    base, head = _real_repo(repo)
    _env(monkeypatch, head, ONAY="GERCEK KOSU 7")
    current = L.Run(99, "GERÇEK - koşu", head, "in_progress", None, 1, {1: [L.Job("guard", "completed", "success")]}, [])
    _setup(repo, monkeypatch, FakeApi([current], _freeze_run(base)))
    assert L.main(["--job", "hukum", "--attempt", str(_attempt(repo, head))]) == 1
    assert "guard" in capsys.readouterr().out


def test_cli_api_failure_refuses(repo: Path, monkeypatch, capsys) -> None:
    _base, head = _real_repo(repo)
    _env(monkeypatch, head, ONAY="GERCEK KOSU 7")
    from src.backtest import github

    class Broken:
        def runs(self, _w):
            raise github.ApiError("GitHub HTTP 502")

    monkeypatch.setattr(github, "Api", lambda *_a: Broken())
    assert L.main(["--job", "guard", "--attempt", str(_attempt(repo, head))]) == 1
    assert "durum belirlenemedi" in capsys.readouterr().out
