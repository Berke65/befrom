"""v2 kod dondurma, gerçek git ile (docs/BACKTEST_V2.md §14; src/backtest/v2/lock_v2.py).

Geçici bir depoda gerçek commit'ler kurulur; lock_v2'nin git işlevleri (git_added_in, git_diff,
git_is_ancestor, git_head, git_commit_files) monkeypatch'siz, o deponun içinde çağrılır
(contextlib.chdir). tests/test_v2_lock.py aynı kuralları sahte git cevaplarıyla sınar.

Durumlar: doğru dondurma kabul; dondurma commit'inde ikinci dosya RET; dondurmadan sonra kod
değişmişse RET; kayıtlı izinli düzeltme kabul (izin dışı dosyayla RET); dondurma commit'i ata
değilse RET; frozen.json iki kez eklenmişse RET; birleştirme commit'i ve sığ geçmiş belirlenemez.
"""

from __future__ import annotations

import contextlib
import subprocess
from pathlib import Path

import pytest
from src.backtest.lock import Undetermined
from src.backtest.v2 import lock_v2 as L

FIX = [{"run_id": 1, "run_attempt": 1, "failed_commit": "x" * 40, "reason": "çökme", "error": "HATA: X"}]


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=befrom-test", "-c", "user.email=test@example.invalid", "-c", "core.autocrlf=false",
         *args],
        cwd=repo, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def write(repo: Path, path: str, text: str) -> None:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")


def commit(repo: Path, message: str, files: dict[str, str] | None = None, remove: tuple[str, ...] = ()) -> str:
    for path, text in (files or {}).items():
        write(repo, path, text)
    for path in remove:
        git(repo, "rm", "-q", path)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path) -> Path:
    """Dondurmadan önceki depo: v2 kodu, belge, test ve canlı kod."""
    root = tmp_path / "depo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    commit(root, "kod", {
        "src/backtest/v2/rules.py": "TOP_N = 5\n", "src/config.py": "X = 1\n",
        "docs/BACKTEST_V2.md": "ön kayıt\n", "tests/test_x.py": "def test_x(): pass\n",
        ".github/workflows/backtest_v2_run.yml": "name: v2\n",
    })
    return root


def freeze(repo: Path, extra: dict[str, str] | None = None) -> str:
    return commit(repo, "v2 dondurma", {L.FROZEN_FILE: '{"kind": "v2 donmuş veri kaydı"}\n', **(extra or {})})


def check(repo: Path, *, head: str | None = None, fixes: list[dict] | None = None) -> list[str]:
    """lock_v2._start'taki çağrının aynısı, gerçek git işlevleriyle."""
    with contextlib.chdir(repo):
        return L.check_code_freeze(L.git_added_in(), head or L.git_head(), fixes=fixes or [],
                                   diff_since=L.git_diff, is_ancestor=L.git_is_ancestor,
                                   commit_files=L.git_commit_files)


# --- git işlevleri ---------------------------------------------------------------------------


def test_git_functions_read_the_real_repository(repo):
    base = git(repo, "rev-parse", "HEAD")
    frozen = freeze(repo)
    later = commit(repo, "kayıt düzeltmesi", {L.FROZEN_FILE: '{"kind": "v2 donmuş veri kaydı", "n": 2}\n'})
    with contextlib.chdir(repo):
        assert L.git_head() == later
        assert L.git_added_in() == [frozen]
        assert L.git_commit_files(frozen) == {L.FROZEN_FILE}
        assert L.git_diff(frozen) == {L.FROZEN_FILE}
        assert L.git_diff(base) == {L.FROZEN_FILE}
        assert L.git_is_ancestor(frozen, later) is True
        assert L.git_is_ancestor(later, frozen) is False


# --- durumlar --------------------------------------------------------------------------------


def test_correct_freeze_is_accepted(repo):
    freeze(repo)
    assert check(repo) == []
    commit(repo, "kayıt güncellendi", {L.FROZEN_FILE: '{"kind": "v2 donmuş veri kaydı", "n": 2}\n'})
    assert check(repo) == []


@pytest.mark.parametrize("extra", ["src/backtest/v2/rules.py", "docs/BACKTEST_V2.md", "tests/test_x.py",
                                   "backtest/v2/fixes.json"])
def test_second_file_in_the_freeze_commit_is_refused(repo, extra):
    freeze(repo, {extra: "değişti\n"})
    reasons = check(repo)
    assert len(reasons) == 1 and "dondurma commit'i backtest/v2/frozen.json dışında da" in reasons[0]
    assert extra in reasons[0]
    assert check(repo, fixes=FIX) == reasons  # kayıtlı düzeltme dondurma commit'ini açmaz


@pytest.mark.parametrize("path", ["src/backtest/v2/rules.py", "src/config.py", "docs/BACKTEST_V2.md",
                                  ".github/workflows/backtest_v2_run.yml", "tests/test_x.py", "ROADMAP.md"])
def test_code_changed_after_the_freeze_is_refused(repo, path):
    freeze(repo)
    commit(repo, "dondurmadan sonra", {path: "sonradan\n"})
    reasons = check(repo)
    assert len(reasons) == 1 and "dondurmadan sonra izin verilmeyen değişiklik" in reasons[0] and path in reasons[0]


def test_recorded_fix_is_accepted_and_a_wider_one_is_refused(repo):
    freeze(repo)
    commit(repo, "kod hatası düzeltmesi", {"src/backtest/v2/rules.py": "TOP_N = 5  # düzeltme\n",
                                           "tests/test_x.py": "def test_x(): assert True\n",
                                           L.FIXES_FILE: '{"fixes": []}\n'})
    assert check(repo, fixes=FIX) == []
    assert "src/backtest/v2/rules.py" in check(repo)[0]  # kayıt yoksa aynı değişiklik RET
    commit(repo, "canlı kod da", {"src/config.py": "X = 2\n"})
    reasons = check(repo, fixes=FIX)
    assert len(reasons) == 1 and "src/config.py" in reasons[0] and "rules.py" not in reasons[0]


def test_freeze_commit_that_is_not_an_ancestor_is_refused(repo):
    before = git(repo, "rev-parse", "HEAD")
    freeze(repo)
    git(repo, "branch", "yan", before)
    git(repo, "checkout", "-q", "yan")
    other = commit(repo, "yan dal", {"src/backtest/v2/rules.py": "TOP_N = 4\n"})
    git(repo, "checkout", "-q", "main")
    assert check(repo, head=other) == ["dondurma commit'i bugünkü commit'in atası değil"]
    assert check(repo) == []


def test_frozen_record_added_twice_is_refused(repo):
    first = freeze(repo)
    commit(repo, "kayıt silindi", remove=(L.FROZEN_FILE,))
    second = freeze(repo)
    with contextlib.chdir(repo):
        assert L.git_added_in() == [second, first]
    reasons = check(repo)
    assert reasons == [f"dondurma commit'i belirlenemedi: {L.FROZEN_FILE} 2 commit'te eklenmiş (tam bir tane olmalı)"]


def test_no_freeze_commit_is_refused(repo):
    assert check(repo) == [f"dondurma commit'i belirlenemedi: {L.FROZEN_FILE} 0 commit'te eklenmiş "
                           "(tam bir tane olmalı)"]


def test_merge_commit_as_freeze_is_undetermined(repo):
    git(repo, "checkout", "-q", "-b", "kayit")
    commit(repo, "kayıt dalda", {L.FROZEN_FILE: "{}\n"})
    git(repo, "checkout", "-q", "main")
    commit(repo, "ana dalda", {"README.md": "x\n"})
    git(repo, "merge", "-q", "--no-ff", "--no-edit", "kayit")
    with contextlib.chdir(repo):
        merge = L.git_head()
        assert len(git(repo, "rev-list", "--parents", "-n", "1", merge).split()) == 3
        with pytest.raises(Undetermined, match="tek ebeveyni yok"):
            L.git_commit_files(merge)
        with pytest.raises(Undetermined, match="tek ebeveyni yok"):
            L.git_commit_files(git(repo, "rev-list", "--max-parents=0", "HEAD"))  # kök commit


def test_shallow_clone_is_undetermined(repo, tmp_path):
    freeze(repo)
    commit(repo, "sonra", {L.FROZEN_FILE: "{}\n"})
    clone = tmp_path / "sig"
    git(tmp_path, "clone", "-q", "--depth", "1", repo.as_uri(), str(clone))
    with contextlib.chdir(clone), pytest.raises(Undetermined, match="sığ"):
        L.git_added_in()
