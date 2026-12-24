"""Tek koşu kilidi, kod dondurma ve kod hatası istisnası (docs/BACKTEST.md §13, F3-e).

Saf kurallar (check_*) GitHub'dan okunmuş koşu kayıtlarıyla çalışır; okuma github.py'de.
Durum belirlenemezse (API hatası, eksik sayfa, okunamayan deneme kaydı) RET.

Koşu türü koşu adından: "PROVA - " ile başlayan prova, "RAPOR - " ile başlayan yalnız
rapor; diğer HER ad (türü belirlenemeyen dahil) gerçek sayılır. Prova koşuları kilide
girmez. Hüküm üretilmiş sayılır: prova olmayan bir koşunun herhangi bir denemesinde
"hukum" işi başarılı, YA DA o koşuda adı "backtest-hukum-" ile başlayan bir artifact var
(süresi dolmuş olsa da; iş sonradan düşmüş olsa da).
"""

from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

PROVA_PREFIX = "PROVA - "
RAPOR_PREFIX = "RAPOR - "
HUKUM_ARTIFACT = "backtest-hukum-a"
ATTEMPT_ARTIFACT = "backtest-attempt-a"
FROZEN_ARTIFACT = "backtest-frozen"
RUN_WORKFLOW = ".github/workflows/backtest_run.yml"
FREEZE_WORKFLOW = ".github/workflows/backtest_freeze.yml"
FROZEN_FILE = "backtest/frozen.json"
FIXES_FILE = "backtest/fixes.json"
LOCK_FILE = "backtest/LOCK.json"
FREEZE_ALLOWED = (FROZEN_FILE,)
FIX_ALLOWED = ("src/backtest/*", "tests/*", FIXES_FILE)
REPORT_ALLOWED = ("src/backtest/report.py", "tests/*", "docs/*", "ROADMAP.md", "README.md", LOCK_FILE)


class Undetermined(RuntimeError):
    """Durum okunamadı: güvenli taraf RET."""


def run_kind(title: str | None) -> str:
    text = title or ""
    if text.startswith(PROVA_PREFIX):
        return "prova"
    if text.startswith(RAPOR_PREFIX):
        return "rapor"
    return "gercek"


@dataclass(frozen=True)
class Job:
    name: str
    status: str
    conclusion: str | None


@dataclass(frozen=True)
class Artifact:
    id: int
    name: str
    expired: bool


@dataclass
class Run:
    id: int
    title: str
    head_sha: str
    status: str
    conclusion: str | None
    run_attempt: int
    attempts: dict[int, list[Job]] | None = None
    """Deneme numarası → işler. None: okunamadı."""
    artifacts: list[Artifact] | None = None
    path: str = RUN_WORKFLOW

    @property
    def kind(self) -> str:
        return run_kind(self.title)


@dataclass(frozen=True)
class AttemptRecord:
    run_id: int
    run_attempt: int
    commit: str
    data_sha256: str
    params_sha256: str
    fingerprint: str | None

    @classmethod
    def of(cls, document: dict) -> AttemptRecord:
        try:
            return cls(int(document["run_id"]), int(document["run_attempt"]), str(document["commit"]),
                       str(document["data_sha256"]), str(document["params_sha256"]), document.get("fingerprint"))
        except (KeyError, TypeError, ValueError) as exc:
            raise Undetermined("deneme kaydı okunamadı") from exc


@dataclass
class Decision:
    reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return not self.reasons


def _need(run: Run) -> tuple[dict[int, list[Job]], list[Artifact]]:
    if run.attempts is None or run.artifacts is None:
        raise Undetermined(f"koşu {run.id}: denemeler ya da artifact'lar okunamadı")
    missing = [n for n in range(1, run.run_attempt + 1) if n not in run.attempts]
    if missing:
        raise Undetermined(f"koşu {run.id}: {missing} numaralı denemelerin işleri okunamadı")
    return run.attempts, run.artifacts


def hukum_artifacts(run: Run) -> list[Artifact]:
    _attempts, artifacts = _need(run)
    return [a for a in artifacts if a.name.startswith(HUKUM_ARTIFACT)]


def verdict_produced(run: Run) -> bool:
    attempts, _artifacts = _need(run)
    if hukum_artifacts(run):
        return True
    return any(job.name == "hukum" and job.conclusion == "success" for jobs in attempts.values() for job in jobs)


def counted(runs: list[Run]) -> list[Run]:
    """Kilide giren koşular: prova olmayanlar (gerçek, rapor ve türü belirlenemeyen)."""
    return [run for run in runs if run.kind != "prova"]


def attempt_records(runs: list[Run], read: Callable[[Artifact], dict]) -> list[AttemptRecord]:
    """Gerçek koşuların doğrulanmış deneme kayıtları. Okunamayan kayıt → Undetermined."""
    records = []
    for run in counted(runs):
        _attempts, artifacts = _need(run)
        for artifact in artifacts:
            if not artifact.name.startswith(ATTEMPT_ARTIFACT):
                continue
            if artifact.expired:
                raise Undetermined(f"koşu {run.id}: deneme kaydı '{artifact.name}' süresi dolmuş, okunamıyor")
            record = AttemptRecord.of(read(artifact))
            if record.run_id != run.id:
                raise Undetermined(f"koşu {run.id}: deneme kaydı başka koşuya ait")
            records.append(record)
    return sorted(records, key=lambda r: (r.run_id, r.run_attempt))


@dataclass(frozen=True)
class Current:
    run_id: int
    run_attempt: int
    head_sha: str
    kind: str


def _allowed(paths: set[str], patterns: tuple[str, ...]) -> list[str]:
    return sorted(p for p in paths if not any(fnmatch.fnmatchcase(p, pattern) for pattern in patterns))


def check_fix_exception(
    first: AttemptRecord,
    records: list[AttemptRecord],
    current: Current,
    mine: AttemptRecord,
    fixes: list[dict],
    diff_since: Callable[[str], set[str]],
    is_ancestor: Callable[[str, str], bool],
) -> list[str]:
    """A istisnası: hüküm yokken kod hatası düzeltmesi yeni commit'le, kayıtlıysa."""
    reasons = []
    for record in records:
        if record.commit == current.head_sha:
            continue
        entry = next((f for f in fixes if f.get("run_id") == record.run_id
                      and f.get("run_attempt") == record.run_attempt), None)
        if entry is None:
            reasons.append(f"koşu {record.run_id}/{record.run_attempt} başka commit'le yapılmış ve "
                           f"{FIXES_FILE}'da kaydı yok")
            continue
        if entry.get("failed_commit") != record.commit:
            reasons.append(f"{FIXES_FILE}: koşu {record.run_id} commit'i kayıtla uyuşmuyor")
        if not str(entry.get("reason") or "").strip() or not str(entry.get("error") or "").strip():
            reasons.append(f"{FIXES_FILE}: koşu {record.run_id} için gerekçe ya da hata satırı boş")
    if first.commit != current.head_sha:
        if not is_ancestor(first.commit, current.head_sha):
            reasons.append("ilk denemenin commit'i bugünkü commit'in atası değil")
        else:
            outside = _allowed(diff_since(first.commit), FIX_ALLOWED)
            if outside:
                reasons.append("düzeltme izin verilmeyen dosyalara dokunuyor (canlı kod ya da veri; karar "
                               f"kullanıcıda): {outside[:10]}")
        if mine.fingerprint is None or mine.fingerprint != first.fingerprint:
            reasons.append("kural parmak izi ilk doğrulanmış denemeyle aynı değil")
    return reasons


def check_start(
    runs: list[Run],
    current: Current,
    mine: AttemptRecord,
    *,
    lock_exists: bool,
    read_attempt: Callable[[Artifact], dict],
    fixes: list[dict],
    diff_since: Callable[[str], set[str]],
    is_ancestor: Callable[[str, str], bool],
) -> Decision:
    """Gerçek koşunun guard ve hukum işleri: hesap başlayabilir mi?"""
    decision = Decision()
    try:
        if lock_exists:
            decision.reasons.append(f"{LOCK_FILE} var: hüküm zaten üretildi")
        for run in counted(runs):
            if run.id != current.run_id and run.status != "completed":
                decision.reasons.append(f"süren başka bir koşu var: {run.id}")
            if verdict_produced(run):
                decision.reasons.append(f"hüküm koşu {run.id}'de üretildi")
        records = [r for r in attempt_records(runs, read_attempt)
                   if (r.run_id, r.run_attempt) != (current.run_id, current.run_attempt)]
        if records:
            first = records[0]
            if mine.data_sha256 != first.data_sha256:
                decision.reasons.append("veri özeti ilk doğrulanmış denemeyle (koşu "
                                        f"{first.run_id}/{first.run_attempt}) aynı değil")
            if mine.params_sha256 != first.params_sha256:
                decision.reasons.append("parametre özeti ilk doğrulanmış denemeyle aynı değil")
            decision.reasons += check_fix_exception(first, records, current, mine, fixes, diff_since, is_ancestor)
            decision.notes.append(f"önceki doğrulanmış deneme: {len(records)}; ilk: {first.run_id}/{first.run_attempt}")
    except Undetermined as exc:
        decision.reasons.append(f"durum belirlenemedi: {exc}")
    return decision


def check_after_verdict(runs: list[Run], current: Current, *, lock_exists: bool) -> Decision:
    """bilgi ve rapor işleri: hüküm BU koşuda ve aynı commit'le üretilmiş olmalı."""
    decision = Decision()
    try:
        if lock_exists:
            decision.reasons.append(f"{LOCK_FILE} var")
        mine = next((run for run in runs if run.id == current.run_id), None)
        if mine is None:
            raise Undetermined("bu koşu listede yok")
        if mine.kind != "gercek":
            decision.reasons.append("bu koşu gerçek koşu değil")
        if mine.head_sha != current.head_sha:
            decision.reasons.append("bu koşunun commit'i farklı")
        produced = hukum_artifacts(mine)
        if len(produced) != 1:
            decision.reasons.append(f"bu koşuda tam bir hüküm artifact'ı bekleniyordu, {len(produced)} var")
        elif produced[0].expired:
            decision.reasons.append("hüküm artifact'ının süresi dolmuş")
        for run in counted(runs):
            if run.id == current.run_id:
                continue
            if run.status != "completed":
                decision.reasons.append(f"süren başka bir koşu var: {run.id}")
            if verdict_produced(run):
                decision.reasons.append(f"hüküm başka bir koşuda ({run.id}) üretilmiş")
    except Undetermined as exc:
        decision.reasons.append(f"durum belirlenemedi: {exc}")
    return decision


def check_report_only(
    runs: list[Run],
    source_id: int,
    current: Current,
    *,
    diff_since: Callable[[str], set[str]],
    is_ancestor: Callable[[str, str], bool],
) -> Decision:
    """Yalnız rapor: kaynak koşunun hükmü okunur, hesap yapılmaz; değişiklik dar listede."""
    decision = Decision()
    try:
        source = next((run for run in runs if run.id == source_id), None)
        if source is None:
            raise Undetermined(f"kaynak koşu {source_id} bulunamadı")
        if source.kind != "gercek":
            decision.reasons.append("kaynak koşu gerçek koşu değil")
        if source.status != "completed":
            decision.reasons.append("kaynak koşu bitmemiş")
        produced = hukum_artifacts(source)
        if len(produced) != 1:
            decision.reasons.append(f"kaynak koşuda tam bir hüküm artifact'ı bekleniyordu, {len(produced)} var")
        elif produced[0].expired:
            decision.reasons.append("kaynak koşunun hüküm artifact'ının süresi dolmuş; karar kullanıcıda")
        if not is_ancestor(source.head_sha, current.head_sha):
            decision.reasons.append("kaynak koşunun commit'i bugünkü commit'in atası değil")
        else:
            outside = _allowed(diff_since(source.head_sha), REPORT_ALLOWED)
            if outside:
                decision.reasons.append(f"yalnız rapor yolunda izin verilmeyen değişiklik: {outside[:10]}")
    except Undetermined as exc:
        decision.reasons.append(f"durum belirlenemedi: {exc}")
    return decision


def check_code_freeze(
    freeze_run: Run | None,
    frozen: dict,
    current_sha: str,
    *,
    fixes: list[dict],
    diff_since: Callable[[str], set[str]],
    is_ancestor: Callable[[str, str], bool],
) -> Decision:
    """Dondurmadan koşuya yalnız backtest/frozen.json değişebilir (kayıtlı A istisnası hariç)."""
    decision = Decision()
    try:
        if freeze_run is None:
            raise Undetermined("dondurma koşusu bulunamadı")
        if freeze_run.path != FREEZE_WORKFLOW:
            decision.reasons.append("frozen.json'daki koşu veri dondurma workflow'una ait değil")
        if freeze_run.kind != "gercek":
            decision.reasons.append("dondurma koşusu gerçek değil")
        if freeze_run.status != "completed" or freeze_run.conclusion != "success":
            decision.reasons.append("dondurma koşusu başarıyla bitmemiş")
        if freeze_run.head_sha != frozen.get("freeze_commit"):
            decision.reasons.append("dondurma koşusunun commit'i frozen.json'dakiyle aynı değil")
        _attempts, artifacts = _need(freeze_run)
        found = [a for a in artifacts if a.name == FROZEN_ARTIFACT]
        if len(found) != 1:
            decision.reasons.append(f"dondurma koşusunda tam bir '{FROZEN_ARTIFACT}' bekleniyordu")
        elif found[0].expired:
            decision.reasons.append("donmuş verinin süresi dolmuş: DUR, karar kullanıcıda")
        base = str(frozen.get("freeze_commit") or "")
        if not base or not is_ancestor(base, current_sha):
            decision.reasons.append("dondurma commit'i bugünkü commit'in atası değil")
        else:
            allowed = FREEZE_ALLOWED + (FIX_ALLOWED if fixes else ())
            outside = _allowed(diff_since(base), allowed)
            if outside:
                decision.reasons.append(f"dondurmadan sonra izin verilmeyen değişiklik: {outside[:10]}")
    except Undetermined as exc:
        decision.reasons.append(f"durum belirlenemedi: {exc}")
    return decision


# --- git ve dosyalar -----------------------------------------------------------------------


def git_diff(base: str, head: str = "HEAD") -> set[str]:
    out = subprocess.run(["git", "diff", "--name-only", base, head], capture_output=True, text=True, check=True)
    return {line.strip() for line in out.stdout.splitlines() if line.strip()}


def git_is_ancestor(base: str, head: str) -> bool:
    result = subprocess.run(["git", "merge-base", "--is-ancestor", base, head], capture_output=True)
    if result.returncode not in (0, 1):
        raise Undetermined("git merge-base çalışmadı")
    return result.returncode == 0


def read_fixes(path: Path = Path(FIXES_FILE)) -> list[dict]:
    if not path.is_file():
        return []
    document = json.loads(path.read_text(encoding="utf-8"))
    entries = document.get("fixes") if isinstance(document, dict) else None
    if not isinstance(entries, list):
        raise Undetermined(f"{FIXES_FILE} biçimi bozuk")
    return entries


# --- komut satırı ------------------------------------------------------------------------


def _say(text: str) -> None:
    print(text, flush=True)


def main(argv: list[str] | None = None) -> int:
    import argparse

    from src.backtest import github

    parser = argparse.ArgumentParser(description="F3-e tek koşu kilidi")
    parser.add_argument("--job", choices=("guard", "hukum", "bilgi", "rapor", "raporonly", "prova"), required=True)
    parser.add_argument("--attempt", help="bu işin deneme kaydı (attempt.json)")
    parser.add_argument("--source-run", type=int)
    args = parser.parse_args(argv)
    env = os.environ
    repo, token = env.get("GITHUB_REPOSITORY", ""), env.get("GH_TOKEN", "")
    try:
        current = Current(int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_ATTEMPT"]), env["GITHUB_SHA"],
                          env.get("TUR", ""))
    except (KeyError, ValueError):
        _say("RET: koşu bilgisi eksik (GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, GITHUB_SHA)")
        return 1
    api = github.Api(repo, token)
    try:
        runs = api.runs(Path(RUN_WORKFLOW).name)
        if args.job == "prova":
            # Prova kilidi kuru çalıştırır: okur ve yazar, hiçbir zaman reddetmez, gerçek kayıt indirmez.
            real = counted(runs)
            _say(f"prova kilit denemesi: {len(real)} prova olmayan koşu okundu; "
                 f"hüküm üretmiş: {sum(verdict_produced(r) for r in real)}")
            return 0
        lock_exists = Path(LOCK_FILE).is_file()
        if args.job in ("bilgi", "rapor"):
            decision = check_after_verdict(runs, current, lock_exists=lock_exists)
        elif args.job == "raporonly":
            if args.source_run is None:
                _say("RET: kaynak koşu numarası yok")
                return 1
            decision = check_report_only(runs, args.source_run, current, diff_since=git_diff,
                                         is_ancestor=git_is_ancestor)
        else:
            if env.get("TUR") != "gercek":
                _say("RET: gerçek iş, gerçek olmayan türde başlatıldı")
                return 1
            frozen = json.loads(Path(FROZEN_FILE).read_text(encoding="utf-8"))
            if env.get("ONAY", "") != f"GERCEK KOSU {frozen.get('freeze_run_id')}":
                _say("RET: onay metni 'GERCEK KOSU <freeze_run_id>' değil")
                return 1
            fixes = read_fixes()
            mine = AttemptRecord.of(json.loads(Path(args.attempt).read_text(encoding="utf-8")))
            if (mine.run_id, mine.commit) != (current.run_id, current.head_sha):
                _say("RET: deneme kaydı bu koşuya ait değil")
                return 1
            if args.job == "hukum":
                # Guard bu koşunun bir denemesinde aynı veri ve parametreyle doğrulamış olmalı
                # (Re-run failed jobs guard'ı yeniden koşturmaz).
                records = [r for r in attempt_records(runs, api.read_attempt) if r.run_id == current.run_id]
                if not any(r.data_sha256 == mine.data_sha256 and r.params_sha256 == mine.params_sha256
                           and r.commit == mine.commit for r in records):
                    _say("RET: bu koşuda doğrulanmış deneme kaydı (guard) yok")
                    return 1
                guard = next(r for r in reversed(records) if r.commit == mine.commit)
                mine = AttemptRecord(mine.run_id, mine.run_attempt, mine.commit, mine.data_sha256,
                                     mine.params_sha256, guard.fingerprint)
            decision = check_start(runs, current, mine, lock_exists=lock_exists, read_attempt=api.read_attempt,
                                   fixes=fixes, diff_since=git_diff, is_ancestor=git_is_ancestor)
            freeze_run = api.run(int(frozen["freeze_run_id"]))
            freeze_decision = check_code_freeze(freeze_run, frozen, current.head_sha, fixes=fixes,
                                                diff_since=git_diff, is_ancestor=git_is_ancestor)
            decision.reasons += freeze_decision.reasons
    except (Undetermined, github.ApiError, OSError, ValueError, KeyError) as exc:
        _say(f"RET: durum belirlenemedi ({type(exc).__name__}: {exc})")
        return 1
    for note in decision.notes:
        _say(f"not: {note}")
    if not decision.allowed:
        for reason in decision.reasons:
            _say(f"RET: {reason}")
        return 1
    _say(f"kilit: izin ({args.job})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
